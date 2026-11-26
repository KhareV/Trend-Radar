"""Restartable, rights-gated ingestion of untrusted provider items; reconciliation, expiry and blob collection.

Nothing here runs on a timer. ``IngestRunner.run`` is invoked explicitly (by a test or an operator command), and it
cannot reach a real provider: the only adapters that exist are in-memory fixtures. Every page is committed atomically
with its checkpoint, so a crash replays at most one page, and replay is idempotent. One bad item is quarantined and
never stops the page; one failing source never touches another source, a P03 generation or the legacy v1 tables.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import unicodedata
from typing import Callable, Iterator
from threading import Lock
from app.ops.resilience import ProviderGuard

from sqlalchemy import select, update

from app.context import store as S
from app.context.adapters import (CredentialProvider, FetchFailed, NoCredentials, Page, PageRequest, ProviderAdapter, RawItem, ResilientFetcher)
from app.context.blobs import BlobStore
from app.context.documents import DocumentState, IssuerLink, RefKind, Resolution, SourceDocument, TextState, local_date
from app.context.identity_link import link_flags, resolve_refs
from app.context.quarantine import Resolver, fixture_resolver, inspect_item
from app.context.sources import DATASET, EXCERPT, META, TEXT, Mode, SourceDefinition, decide, mode_of, rights_matrix, source_by_id
from app.data.identity import IdentityRegistry
from app.data.rights import Decision, Operation, RightsRegistry

EXCERPT_CHARS = 280
STALE_ATTEMPT = timedelta(hours=1)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class RunResult:
    source_id: str
    status: str                       # SUCCEEDED | NOT_MODIFIED | PARTIAL | FAILED | BLOCKED | RIGHTS_REVOKED | ALREADY_RUNNING | REJECTED
    mode: str | None = None
    attempt_id: int | None = None
    pages: int = 0
    processed: int = 0
    ingested: int = 0
    unchanged: int = 0
    duplicates: int = 0
    superseded: int = 0
    quarantined: int = 0
    skipped_rights: int = 0
    error_class: str | None = None
    next_checkpoint: str | None = None
    reason: str | None = None

    def counts(self) -> dict:
        return {key: getattr(self, key) for key in ("pages", "processed", "ingested", "unchanged", "duplicates", "superseded", "quarantined", "skipped_rights")}


@dataclass
class ReconcileResult:
    revoked: int = 0
    text_purged: int = 0
    expired: int = 0
    blobs_deleted: int = 0


class IngestRunner:
    def __init__(self, store: S.ContextStore, blobs: BlobStore, rights: RightsRegistry | Callable[[], RightsRegistry], *,
                 identity: IdentityRegistry | None = None, credentials: CredentialProvider | None = None, resolver: Resolver = fixture_resolver,
                 clock: Callable[[], datetime] = utc_now, fixture_mode: bool = False, sleep: Callable[[float], None] | None = None,
                 max_attempts: int = 3, timeout_seconds: float = 5.0, min_interval_seconds: float = 0.0):
        self.store = store
        self.blobs = blobs
        self._rights = rights if callable(rights) else (lambda: rights)
        self.identity = identity
        self.credentials = credentials or NoCredentials()
        self.resolver = resolver
        self.clock = clock
        self.fixture_mode = fixture_mode
        self.sleep = sleep
        self.fetch_options = dict(max_attempts=max_attempts, timeout_seconds=timeout_seconds, min_interval_seconds=min_interval_seconds)
        self._provider_guards = {}
        self._provider_guard_lock = Lock()

    # ---- helpers -------------------------------------------------------------------------------------
    @property
    def registry(self) -> RightsRegistry:
        return self._rights()                 # evaluated at every use, so a late revocation is seen immediately

    @contextmanager
    def _tx(self) -> Iterator:
        conn = self.store.begin()
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _allowed(self, source: SourceDefinition, operation: Operation, field_: str, at: datetime):
        decision = decide(self.registry, source, operation, field_, at)
        return decision.decision is Decision.ALLOW, decision

    def _retention_until(self, source: SourceDefinition, now: datetime, rights_id: str | None) -> datetime | None:
        limits = []
        if source.default_retention_days is not None:
            limits.append(now + timedelta(days=source.default_retention_days))
        if rights_id:
            limits.extend(r.retention_until for r in self.registry.records if r.rights_id == rights_id and r.retention_until is not None)
        return min(limits) if limits else None

    def _take_slot(self, source_id: str, now: datetime, mode: Mode) -> "int | RunResult":
        """The single-runner slot for a source: refuse a live attempt, take over a stale one, record this attempt."""
        with self._tx() as conn:
            running = conn.execute(select(S.attempt.c.attempt_id, S.attempt.c.started_at).where(S.attempt.c.source_id == source_id, S.attempt.c.status == "RUNNING")).first()
            if running is not None:
                if S.parse_iso(running[1]) + STALE_ATTEMPT > now:
                    return RunResult(source_id, "ALREADY_RUNNING", mode=mode.value)
                conn.execute(update(S.attempt).where(S.attempt.c.attempt_id == running[0]).values(status="INTERRUPTED", finished_at=S.iso(now), error_class="STALE_ATTEMPT"))
            status = "RUNNING" if mode is Mode.SYNTHETIC_ONLY else "BLOCKED"
            return conn.execute(S.attempt.insert().values(source_id=source_id, started_at=S.iso(now), status=status, mode=mode.value, finished_at=None if status == "RUNNING" else S.iso(now),
                                                         error_class=None if status == "RUNNING" else mode.value, pages=0, processed=0, ingested=0, unchanged=0, duplicates=0,
                                                         superseded=0, quarantined=0, skipped_rights=0)).inserted_primary_key[0]

    # ---- run -----------------------------------------------------------------------------------------
    def run(self, source_id: str, adapter: ProviderAdapter | None, *, max_pages: int = 20) -> RunResult:
        source = source_by_id(source_id)
        if source is None:
            return RunResult(source_id, "REJECTED", error_class="UNKNOWN_SOURCE")
        self.store.require_active()
        now = self.clock()
        credential = self.credentials.get(source) if source.credentials_required else None
        mode, why = mode_of(self.registry, source, now, fixture_mode=self.fixture_mode, credential_present=credential is not None)
        if adapter is None and mode is Mode.SYNTHETIC_ONLY:
            mode, why = Mode.UNCONFIGURED, "No adapter was supplied."
        result = RunResult(source_id, "RUNNING", mode=mode.value)

        try:
            slot = self._take_slot(source_id, now, mode)
        except S.StoreBusy:
            return RunResult(source_id, "ALREADY_RUNNING", mode=mode.value, error_class="STORE_BUSY")
        if isinstance(slot, RunResult):
            return slot
        result.attempt_id = slot
        if mode is not Mode.SYNTHETIC_ONLY:
            result.status, result.error_class, result.reason = "BLOCKED", mode.value, why     # no adapter call, no request, no credential read beyond presence
            return result

        try:
            self._pages(source, adapter, credential, result, max_pages)
        except FetchFailed as exc:
            result.status, result.error_class = "RIGHTS_REVOKED" if exc.error_class == "INGEST_DENIED" else "FAILED", exc.error_class
        except Exception as exc:                                              # a defect in this run must not escape to the caller's scan work
            result.status, result.error_class = "FAILED", type(exc).__name__
        self._finish(result)
        return result

    def _pages(self, source: SourceDefinition, adapter: ProviderAdapter, credential, result: RunResult, max_pages: int) -> None:
        with self._provider_guard_lock:
            # Source definitions are a fixed allowlist, not arbitrary request IDs.
            guard = self._provider_guards.setdefault(source.source_id, ProviderGuard())
        fetcher = ResilientFetcher(adapter, sleep=self.sleep, guard=guard,
                                   authorize=lambda: self._may_fetch(source, self.clock()), **self.fetch_options)
        with self.store.engine.connect() as conn:
            checkpoint = self.store.get_checkpoint(conn, source.source_id)
        cursor = checkpoint["cursor"] if checkpoint else None
        resumed = cursor is not None
        etag = checkpoint["etag"] if checkpoint else None
        last_modified = checkpoint["last_modified"] if checkpoint else None
        seen = {cursor}
        for _ in range(max_pages):
            now = self.clock()
            if not self._may_fetch(source, now):
                result.status, result.error_class = "RIGHTS_REVOKED", "INGEST_DENIED"
                return
            request = PageRequest(cursor, etag if cursor is None else None, last_modified if cursor is None else None, source.max_page_size, 0.0, credential)
            page = fetcher.fetch(request)
            result.pages += 1
            if page.not_modified:
                if cursor is not None or result.pages != 1:
                    raise FetchFailed("PROTOCOL_ERROR", 1)
                with self._tx() as conn:
                    self.store.put_checkpoint(conn, source.source_id, cursor=None, etag=page.etag or etag, last_modified=page.last_modified or last_modified, at=now, complete=True)
                result.status = "NOT_MODIFIED"
                return
            if len(page.items) > source.max_page_size:
                raise FetchFailed("PAGE_SIZE_EXCEEDED", 1)
            nxt = page.next_cursor
            if nxt is not None and (len(nxt) > 256 or not nxt.isprintable() or nxt in seen):
                raise FetchFailed("PAGINATION_LOOP" if nxt in seen else "CURSOR_INVALID", 1)
            if result.pages == 1 and not resumed:
                etag, last_modified = page.etag, page.last_modified
            if not self._may_fetch(source, self.clock()):                              # revoked while the request was in flight
                result.status, result.error_class = "RIGHTS_REVOKED", "INGEST_DENIED"
                return
            self._commit_page(source, page, result, next_cursor=nxt, etag=etag, last_modified=last_modified)
            if result.skipped_rights or result.quarantined:
                etag = last_modified = None            # something was left out: never let a conditional "not modified" hide it from the next pass
            if nxt is None:
                result.status = "SUCCEEDED"
                return
            seen.add(nxt)
            cursor = nxt
        result.status = "PARTIAL"                                                  # page budget used; the checkpoint resumes from here

    def _may_fetch(self, source: SourceDefinition, at: datetime) -> bool:
        """Both the right to ingest and the right to retain metadata are needed before anything is requested or looked at."""
        return self._allowed(source, Operation.INGEST, META, at)[0] and self._allowed(source, Operation.RETAIN, META, at)[0]

    def _commit_page(self, source: SourceDefinition, page: Page, result: RunResult, *, next_cursor: str | None, etag: str | None, last_modified: str | None) -> None:
        now = self.clock()
        snapshot = {"matrix": rights_matrix(self.registry, source, now), "evaluated_at": S.iso(now)}
        blobs_written: list[str] = []
        try:
            self._commit_items(source, page, result, now, snapshot, blobs_written, next_cursor, etag, last_modified)
        except BaseException:
            self._drop_unreferenced(blobs_written)       # the page rolled back: blobs written for it must not linger
            raise
        result.next_checkpoint = next_cursor

    def _commit_items(self, source, page, result, now, snapshot, blobs_written, next_cursor, etag, last_modified) -> None:
        with self._tx() as conn:
            holder = conn.execute(select(S.attempt.c.status).where(S.attempt.c.attempt_id == result.attempt_id)).scalar()
            if holder != "RUNNING":
                raise FetchFailed("ATTEMPT_SUPERSEDED", 1)      # a stale takeover happened: this runner may no longer write
            for index, item in enumerate(page.items):
                savepoint = f"item_{index}"
                conn.exec_driver_sql(f"SAVEPOINT {savepoint}")
                mark = len(blobs_written)
                item_now = self.clock()                                      # rights are judged at THIS item's time, so a mid-page revocation stops the rest of the page
                try:
                    outcome = self._process(conn, source, item, item_now, result, snapshot, blobs_written)
                    conn.exec_driver_sql(f"RELEASE {savepoint}")
                except Exception:
                    conn.exec_driver_sql(f"ROLLBACK TO {savepoint}")
                    conn.exec_driver_sql(f"RELEASE {savepoint}")
                    for digest in blobs_written[mark:]:          # still inside the write lock, so the reference check is exact
                        if not self.store.hash_in_use(conn, digest):
                            self.blobs.delete(digest)
                    del blobs_written[mark:]
                    self.store.quarantine_item(conn, source_id=source.source_id, source_item_id=str(item.source_item_id), content_hash=None,
                                               reasons=["ITEM_PROCESSING_ERROR"], flags=[], at=now, attempt_id=result.attempt_id)
                    outcome = "quarantined"
                result.processed += 1
                if outcome == "ingested":
                    result.ingested += 1
                elif outcome == "revised":
                    result.ingested += 1
                    result.superseded += 1
                elif outcome == "duplicate":
                    result.duplicates += 1
                elif outcome in ("unchanged", "quarantined", "skipped_rights"):
                    setattr(result, outcome, getattr(result, outcome) + 1)
            complete = next_cursor is None
            left_out = bool(result.skipped_rights or result.quarantined)         # validators are only kept for a pass that left nothing out
            self.store.put_checkpoint(conn, source.source_id, cursor=next_cursor, etag=None if left_out else etag, last_modified=None if left_out else last_modified, at=now, complete=complete)
            conn.execute(update(S.attempt).where(S.attempt.c.attempt_id == result.attempt_id).values(
                pages=result.pages, processed=result.processed, ingested=result.ingested, unchanged=result.unchanged, duplicates=result.duplicates,
                superseded=result.superseded, quarantined=result.quarantined, skipped_rights=result.skipped_rights, next_checkpoint=next_cursor))

    # ---- one item ------------------------------------------------------------------------------------
    def _process(self, conn, source: SourceDefinition, item: RawItem, now: datetime, result: RunResult, snapshot: dict, blobs_written: list[str]) -> str:
        if not self._may_fetch(source, now):
            return "skipped_rights"                                                # without both grants nothing is inspected, quarantined or stored
        verdict = inspect_item(item, source, now=now, resolver=self.resolver)
        if not verdict.ok:
            self.store.quarantine_item(conn, source_id=source.source_id, source_item_id=str(item.source_item_id), content_hash=sha256(item.body).hexdigest() if isinstance(item.body, bytes) else None,
                                       reasons=list(verdict.reasons), flags=list(verdict.flags), at=now, attempt_id=result.attempt_id)
            return "quarantined"
        ingest_ok, _ = self._allowed(source, Operation.INGEST, META, now)
        retain_ok, retain = self._allowed(source, Operation.RETAIN, META, now)
        if not (ingest_ok and retain_ok):
            return "skipped_rights"                                                # nothing at all is stored without a grant
        text_ok = self._allowed(source, Operation.RETAIN, TEXT, now)[0]
        excerpt_ok = self._allowed(source, Operation.DISPLAY, EXCERPT, now)[0]
        digest = verdict.content_hash
        latest = self.store.latest(conn, source.source_id, item.source_item_id)
        semantic, fingerprint = S.keys(digest, S._context_dict(verdict.context), [(kind.value, value) for kind, value in verdict.refs], item.title, S.iso(verdict.published_at), verdict.event_date)

        if latest is not None and latest["fingerprint"] == fingerprint and latest["state"] != DocumentState.REVOKED.value:    # an expired document is not re-retained by merely seeing it again
            self.store.set_fields(conn, latest["document_id"], last_seen_at=S.iso(now))
            return "unchanged"
        # Same bytes with a changed declared context, publication time, title or references is a metadata correction: a new revision, never "unchanged".
        revision_no = 1 if latest is None else latest["revision_no"] + 1
        revision_of = None if latest is None else latest["document_id"]
        flags = list(verdict.flags)
        pending_target = None
        named = None
        to_supersede: list[dict] = []
        if latest is not None and latest["state"] in (DocumentState.RETAINED.value, DocumentState.METADATA_ONLY.value, DocumentState.EXPIRED.value, DocumentState.DUPLICATE.value):
            to_supersede.append(latest)
        if item.revision_of_item_id == item.source_item_id:
            flags.append("REVISION_TARGET_SELF")                                  # an item cannot correct itself; recorded, not acted on
        elif item.revision_of_item_id:
            named = self.store.latest(conn, source.source_id, item.revision_of_item_id)
            if named is not None and named["state"] == DocumentState.REVOKED.value:
                flags.append("REVISION_TARGET_WITHDRAWN")                         # never reference a document whose rights were withdrawn
                named = None
            elif named is None:
                flags.append("REVISION_TARGET_UNKNOWN")                           # a correction of something we never held is recorded, then linked if the target arrives later
                pending_target = item.revision_of_item_id
            else:
                if revision_of is None:
                    revision_of = named["document_id"]
                if named["state"] in (DocumentState.RETAINED.value, DocumentState.METADATA_ONLY.value, DocumentState.DUPLICATE.value) and not any(r["document_id"] == named["document_id"] for r in to_supersede):
                    to_supersede.append(named)
                for rival in conn.execute(select(S.document).where(S.document.c.source_id == source.source_id, S.document.c.revision_of == named["document_id"],
                                                                   S.document.c.source_item_id != item.source_item_id,
                                                                   S.document.c.state.in_(("RETAINED", "METADATA_ONLY")))).mappings().all():
                    if not any(r["document_id"] == rival["document_id"] for r in to_supersede):
                        to_supersede.append(dict(rival))                          # competing corrections: the most recently seen is the head
                    flags.append("COMPETING_CORRECTION")
        exclude = {item.source_item_id} | ({item.revision_of_item_id} if item.revision_of_item_id else set())
        canonical = self.store.by_semantic(conn, source.source_id, semantic, exclude)
        duplicate_of = canonical["document_id"] if canonical is not None else None

        # Identity validity is judged on the exchange-local date, never the UTC date of the instant.
        links = resolve_refs(self.identity, verdict.refs, on=(verdict.event_date or local_date(verdict.published_at or now)), known_at=now)
        flags.extend(link_flags(links))

        if duplicate_of is not None:
            state = DocumentState.DUPLICATE
            text_state = TextState.HELD if canonical["text_state"] == TextState.HELD.value and text_ok else TextState.NOT_RETAINED_RIGHTS
            excerpt = None
        elif text_ok:
            stored = self.blobs.put(bytes(item.body))
            if stored != digest:
                raise ValueError("blob digest mismatch")
            blobs_written.append(stored)
            state, text_state = DocumentState.RETAINED, TextState.HELD
            excerpt = verdict.text[:EXCERPT_CHARS] if excerpt_ok and verdict.text else None
        else:
            state, text_state, excerpt = DocumentState.METADATA_ONLY, TextState.NOT_RETAINED_RIGHTS, None
        if excerpt is not None:
            excerpt = "".join(char for char in excerpt if (char.isprintable() or char == " ") and unicodedata.category(char) != "Cf").strip() or None

        doc = SourceDocument(
            source_id=source.source_id, source_item_id=item.source_item_id, revision_no=revision_no, source_type=verdict.source_type,
            retrieved_at=now, first_seen_at=now, available_at=max(now, verdict.published_at or now), rights_id=retain.rights_id or "UNKNOWN", state=state, text_state=text_state,
            context=verdict.context, source_url=item.url, title=item.title, content_hash=digest, size_bytes=len(item.body), mime=verdict.mime,
            language=verdict.language, issuer_links=links, event_date=verdict.event_date, published_at=verdict.published_at,
            retention_until=self._retention_until(source, now, retain.rights_id), revision_of=revision_of, duplicate_of=duplicate_of,
            excerpt=excerpt, flags=tuple(dict.fromkeys(flags)))
        if not self.store.insert(conn, S.document_row(doc, last_seen_at=now, rights=snapshot, fingerprint=fingerprint, semantic_key=semantic, revision_target_item=pending_target)):
            return "unchanged"                                                     # a concurrent writer already stored this revision
        for older in to_supersede:
            self.store.supersede(conn, older, doc.document_id, S.iso(doc.available_at))
        if latest is None and revision_of is None:
            self._link_late_corrections(conn, source.source_id, item.source_item_id, doc.document_id, S.iso(doc.available_at))
        if duplicate_of is not None:
            return "duplicate"
        return "revised" if revision_of is not None else "ingested"

    def _link_late_corrections(self, conn, source_id: str, item_id: str, new_document_id: str, new_available_at: str) -> None:
        """Corrections that arrived before the item they correct are linked now. Each correcting ITEM contributes its latest revision; the most
        recently seen head wins, earlier heads are superseded by it, and the late-arriving original is superseded from the moment it became available."""
        rows = [dict(r) for r in conn.execute(select(S.document).where(S.document.c.source_id == source_id, S.document.c.revision_target_item == item_id,
                                                                       S.document.c.state != DocumentState.REVOKED.value).order_by(S.document.c.source_item_id, S.document.c.revision_no)).mappings()]
        if not rows:
            return
        heads: dict[str, dict] = {}
        for row in rows:
            heads[row["source_item_id"]] = row
        ordered = sorted(heads.values(), key=lambda r: (r["first_seen_at"], r["document_id"]))
        head = ordered[-1]
        for row in rows:
            flags = (set(json.loads(row["flags_json"])) | {"REVISION_LINKED_LATE"}) - {"REVISION_TARGET_UNKNOWN"}
            if heads[row["source_item_id"]] is not head and row is heads[row["source_item_id"]]:
                flags.add("COMPETING_CORRECTION")
            values = dict(revision_target_item=None, flags_json=json.dumps(sorted(flags)))
            if row is heads[row["source_item_id"]] and row["revision_of"] is None:
                values["revision_of"] = new_document_id
            self.store.set_fields(conn, row["document_id"], **values)
        for older in ordered[:-1]:
            if older["state"] in (DocumentState.RETAINED.value, DocumentState.METADATA_ONLY.value, DocumentState.DUPLICATE.value):
                self.store.supersede(conn, older, head["document_id"], head["available_at"])
        original = dict(conn.execute(select(S.document).where(S.document.c.document_id == new_document_id)).mappings().one())
        self.store.supersede(conn, original, head["document_id"], new_available_at)

    def _finish(self, result: RunResult) -> None:
        from app.ops.telemetry import METRICS
        if result.status == "FAILED":
            METRICS.event("provider_failed")
        if result.quarantined:
            METRICS.event("quarantine")
        now = self.clock()
        final = {"SUCCEEDED": "SUCCEEDED", "NOT_MODIFIED": "SUCCEEDED", "PARTIAL": "PARTIAL"}.get(result.status, result.status)
        with self._tx() as conn:
            conn.execute(update(S.attempt).where(S.attempt.c.attempt_id == result.attempt_id, S.attempt.c.status == "RUNNING").values(
                status=final, finished_at=S.iso(now), error_class=result.error_class, pages=result.pages, processed=result.processed,
                ingested=result.ingested, unchanged=result.unchanged, duplicates=result.duplicates, superseded=result.superseded,
                quarantined=result.quarantined, skipped_rights=result.skipped_rights, next_checkpoint=result.next_checkpoint))

    # ---- rights reconciliation, expiry, collection -----------------------------------------------------
    def reconcile(self, now: datetime | None = None, *, source_id: str | None = None) -> ReconcileResult:
        """Applies revocation and retention to what is already stored. Idempotent; safe to run repeatedly."""
        now = now or self.clock()
        result = ReconcileResult()
        purged: set[str] = set()
        affected: set[str] = set()
        with self._tx() as conn:
            rows = [dict(row) for row in conn.execute(select(S.document).where(S.document.c.state != DocumentState.REVOKED.value)).mappings()
                    if source_id is None or row["source_id"] == source_id]
            for row in rows:
                source = source_by_id(row["source_id"])
                meta_ok = source is not None and self._allowed(source, Operation.RETAIN, META, now)[0]
                if not meta_ok:
                    meta_reason = "UNKNOWN_SOURCE" if source is None else decide(self.registry, source, Operation.RETAIN, META, now).reason
                    flags = [f for f in json.loads(row["flags_json"]) if f in ("ISSUER_UNRESOLVED", "MULTI_ISSUER", "STATEMENT_CONTEXT_INCOMPLETE")]    # nothing derived from the content survives
                    flags.append("METADATA_RETENTION_ENDED" if meta_reason in ("EXPIRED", "RETENTION_EXPIRED") else "RIGHTS_WITHDRAWN")
                    if row["text_state"] == TextState.HELD.value and row["content_hash"]:
                        purged.add(row["content_hash"])
                    self.store.delete_links(conn, row["document_id"])
                    self.store.set_fields(conn, row["document_id"], state=DocumentState.REVOKED.value, text_state=TextState.PURGED_REVOKED.value, revoked_at=S.iso(self._revocation_instant(source, now)),
                                          title=None, source_url=None, excerpt=None, content_hash=None, mime=None, size_bytes=None, language=None,
                                          issuer_links_json="[]", links_history_json="[]", context_json="{}", fingerprint=None, semantic_key=None, revision_target_item=None, superseded_by=None, superseded_at=None, revision_of=None, duplicate_of=None, retention_until=None, flags_json=json.dumps(sorted(set(flags))))
                    result.revoked += 1
                    affected.add(row["source_id"])
                    continue
                if row["text_state"] != TextState.HELD.value:
                    continue
                text_dec = decide(self.registry, source, Operation.RETAIN, TEXT, now)
                due = S.parse_iso(row["retention_until"])
                expired = (due is not None and due <= now) or text_dec.reason in ("EXPIRED", "RETENTION_EXPIRED")
                if text_dec.decision is Decision.ALLOW and not expired:
                    continue
                purged.add(row["content_hash"])
                values: dict = {"excerpt": None}
                if expired:
                    values["text_state"] = TextState.PURGED_EXPIRED.value
                    if row["state"] == DocumentState.RETAINED.value:
                        values["state"] = DocumentState.EXPIRED.value
                    result.expired += 1
                else:
                    values["text_state"] = TextState.PURGED_REVOKED.value
                    if row["state"] == DocumentState.RETAINED.value:
                        values["state"] = DocumentState.METADATA_ONLY.value
                    result.text_purged += 1
                self.store.set_fields(conn, row["document_id"], **values)
                if not expired:
                    affected.add(row["source_id"])
            for (touched,) in conn.execute(select(S.quarantine.c.source_id).distinct()).all():
                known = source_by_id(touched)                     # observations from a source whose rights are withdrawn (or that is unknown) go too,
                if source_id not in (None, touched):              # whether or not any document of it was stored
                    continue
                if known is None or not (self._allowed(known, Operation.INGEST, META, now)[0] and self._allowed(known, Operation.RETAIN, META, now)[0]):
                    self.store.purge_quarantine(conn, touched)
            for touched in sorted(affected):                                      # a fresh full fetch is needed once rights change: forget the conditional validators
                conn.execute(S.checkpoint.update().where(S.checkpoint.c.source_id == touched).values(etag=None, last_modified=None))
        result.blobs_deleted = self._drop_unreferenced(purged)
        result.blobs_deleted += self.gc_blobs()            # leftovers from interrupted writes go in the same pass
        return result

    def _revocation_instant(self, source: SourceDefinition | None, now: datetime) -> datetime:
        """When the rights were actually withdrawn if the record says so, else the time reconciliation noticed."""
        if source is None:
            return now
        rights_id = decide(self.registry, source, Operation.RETAIN, META, now).rights_id
        record = next((r for r in self.registry.records if r.rights_id == rights_id), None)
        return record.revoked_at if record is not None and record.revoked_at is not None and record.revoked_at <= now else now

    def relink(self, now: datetime | None = None) -> int:
        """Re-resolves references that were unmatched when ingested, against the registry as known now. Records when it ran; never guesses."""
        self.store.require_active()
        if self.identity is None:
            raise RuntimeError("relink needs an identity registry; none is configured")        # never stamp a resolution attempt that could not have happened
        now = now or self.clock()
        changed = 0
        with self._tx() as conn:
            for row in [dict(r) for r in conn.execute(select(S.document).where(S.document.c.state != DocumentState.REVOKED.value)).mappings()]:
                links = json.loads(row["issuer_links_json"])
                if all(link["resolution"] in ("RESOLVED", "PROVISIONAL") or link["ref_kind"] == "COMPANY_NAME" for link in links) and links:
                    continue
                refs = tuple((RefKind(link["ref_kind"]), link["ref_value"]) for link in links)
                published = S.parse_iso(row["published_at"])
                on = date.fromisoformat(row["event_date"]) if row["event_date"] else local_date(published or S.parse_iso(row["first_seen_at"]))
                resolved = {(link.ref_kind, link.ref_value): link for link in resolve_refs(self.identity, refs, on=on, known_at=now)}
                kept = {(item["ref_kind"], item["ref_value"]): item for item in links if item["resolution"] in ("RESOLVED", "PROVISIONAL")}
                fresh = tuple(resolved[key] for key in resolved)                      # an identity already established is never downgraded by a later pass
                payload = [kept.get((link.ref_kind.value, link.ref_value)) or S.link_dict(link) for link in fresh]
                fresh = tuple(IssuerLink(RefKind(item["ref_kind"]), item["ref_value"], Resolution(item["resolution"]), item["issuer_id"], item["instrument_id"], item["listing_id"], item["note"]) for item in payload)
                if payload == links:
                    continue
                flags = (set(json.loads(row["flags_json"])) - {"ISSUER_UNRESOLVED", "ISSUER_PARTIALLY_RESOLVED", "MULTI_ISSUER"}) | set(link_flags(fresh))
                history = json.loads(row["links_history_json"] or "[]") + [{"at": S.iso(now), "links": payload}]
                self.store.close_links(conn, row["document_id"], S.iso(now))              # versioned: earlier as_of views keep what was believed then
                self.store.write_links(conn, row["document_id"], payload, S.iso(now))
                self.store.set_fields(conn, row["document_id"], issuer_links_json=json.dumps(payload), flags_json=json.dumps(sorted(flags)), links_resolved_at=S.iso(now),
                                      links_history_json=json.dumps(history))
                changed += 1
        return changed

    def _drop_unreferenced(self, digests) -> int:
        """Deletes blobs no document references, deciding under the write lock so a concurrent ingest cannot be left holding a deleted blob."""
        removed = 0
        if not digests:
            return 0
        with self._tx() as conn:
            for digest in set(digests):
                if not self.store.hash_in_use(conn, digest) and self.blobs.delete(digest):
                    removed += 1
        return removed

    def gc_blobs(self) -> int:
        """Removes blobs no document references (crash leftovers). Atomic with respect to ingestion: runs under the write lock."""
        removed = 0
        with self._tx() as conn:
            referenced = {row[0] for row in conn.execute(select(S.document.c.content_hash).where(S.document.c.text_state == "HELD", S.document.c.content_hash.is_not(None)))}
            for digest in self.blobs.hashes() - referenced:
                if self.blobs.delete(digest):
                    removed += 1
            removed += self.blobs.delete_temporaries()
        return removed
