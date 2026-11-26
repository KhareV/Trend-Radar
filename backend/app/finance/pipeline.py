"""P11 normalization: P10 documents -> events, entity links, claims and revisioned financial facts, atomically and idempotently.

Nothing here fetches anything. A document is read from the P10 store and its content-addressed blob, checked against the rights registry for
retention AND derived-data use, turned into an evidence view, and PLANNED (all parsing and matching happens outside any write lock, so adversarial text
cannot hold the database). The plan is then written inside ONE transaction together with its marker, after the rights and the document's state are
checked again: a failure leaves nothing half-written and a repeat is a no-op. Text is data; only the versioned rules in code change behaviour.
Revoking rights later withholds the derived records (``reconcile``) while keeping lawful audit metadata.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
import re
from typing import Callable, Iterator, Mapping

from sqlalchemy import select, update
from sqlalchemy.engine import Connection

from app.context import knowledge as K
from app.context.blobs import BlobError, BlobStore
from app.context.claims import CLAIM_RULE_VERSION, LinkType, claim_value, relation_between
from app.context.dedup import cluster_id
from app.context.documents import RefKind, SourceType, local_date
from app.context.entities import EntityLink, EntityResolver, LinkStatus, Mention, issuer_participants
from app.context.events import (RULE_VERSION, TAXONOMY_VERSION as EVENT_TAXONOMY, Detection, EventClocks, EventType, authority_of, classify_clocks, detect_events, effective_date_in,
                                occurred_date_in)
from app.context.extractors import EXTRACTOR_VERSION as CLAIM_EXTRACTOR, DeterministicExtractor, build_claim
from app.context.sources import META, TEXT, decide, source_by_id
from app.context.store import ContextStore, StoreBusy, _context_from, iso, parse_iso
from app.data.identity import IdentityRegistry
from app.data.rights import Decision, Operation, RightsRegistry
from app.finance import ratios as ratio_math
from app.finance.evidence import SpanError, digest, evidence_view
from app.finance.restatements import record_revision, withdraw_dropped
from app.finance.statements import CELL_LEVEL, EXTRACTOR_VERSION as STATEMENT_EXTRACTOR, extract_statement
from app.finance.taxonomy import LABEL_MAP_VERSION, TAXONOMY_VERSION as FIN_TAXONOMY, SectorClass
from app.finance.units import MULTIPLIER

# Bounded on purpose: each word is at most 40 characters and a name at most six words, so matching is linear in the input however it is crafted.
_GROUP = re.compile(r"([A-Z][A-Za-z0-9&.]{0,40}(?: [A-Z][A-Za-z0-9&.]{0,40}){0,5}) \((?:NSE|BSE): ?([A-Z0-9&-]{1,20})(?:[;,] ?ISIN: ?([A-Z0-9]{12}))?\)")
MAX_SCAN = 100_000          # characters of the evidence view searched for text-bound company mentions
MAX_TEXT_MENTIONS = 30
_ORDER_OCCURRENCE = re.compile(r"\borders? (?:worth|valued at) (?:Rs\.?|INR|₹)\s?([0-9][0-9,]*(?:\.[0-9]+)?) (crore|lakh|million)\b[^.]{0,80}?\bfrom ([A-Za-z][A-Za-z0-9 &-]{0,60})", re.I)


def _order_key(sentence: str) -> str | None:
    match = _ORDER_OCCURRENCE.search(sentence)
    if not match:
        return None
    counterparty = " ".join(match.group(3).lower().split()).rstrip(" .")
    return f"{claim_value(match.group(1), 'INR ' + match.group(2))}|{counterparty}"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class NormalizeResult:
    document_id: str
    status: str                    # NORMALIZED | UNCHANGED | SKIPPED | REJECTED | BUSY
    reasons: list[str] = field(default_factory=list)
    events: int = 0
    claims: int = 0
    facts: int = 0
    revisions: int = 0
    corroborations: int = 0
    unmapped_labels: int = 0
    withdrawn: int = 0


@dataclass
class WithholdResult:
    events: int = 0
    claims: int = 0
    facts: int = 0


@dataclass
class _Plan:
    view: str
    view_digest: str
    input_key: str
    declared: list[EntityLink]
    text_links: list[tuple[EntityLink, int, int]]          # (link, start, end) in the evidence view
    detections: list[Detection]
    extraction: object
    macro: dict
    statement: object | None = None
    statement_issuer: str | None = None
    statement_block: str | None = None


class Normalizer:
    def __init__(self, context: ContextStore, knowledge: K.KnowledgeStore, blobs: BlobStore, rights: RightsRegistry | Callable[[], RightsRegistry], identity: IdentityRegistry, *,
                 sector_classes: Mapping[str, SectorClass] | None = None, official_domains: Mapping[str, frozenset[str]] | None = None,
                 clock: Callable[[], datetime] = utc_now):
        self.context, self.knowledge, self.blobs, self.identity = context, knowledge, blobs, identity
        self._rights = rights if callable(rights) else (lambda: rights)
        self.sector_classes = dict(sector_classes or {})
        self.resolver = EntityResolver(identity, official_domains)
        self.clock = clock
        self.extractor = DeterministicExtractor()

    @property
    def registry(self) -> RightsRegistry:
        return self._rights()

    @contextmanager
    def _tx(self) -> Iterator[Connection]:
        conn = self.knowledge.begin()
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _allowed(self, source, operation: Operation, field_: str, at: datetime) -> tuple[bool, str]:
        decision = decide(self.registry, source, operation, field_, at)
        return decision.decision is Decision.ALLOW, decision.reason

    def _eligibility(self, doc: dict | None, now: datetime) -> tuple[str | None, str | None]:
        """(status, reason) when a document may NOT be normalized now, else (None, None). Used before planning and again inside the write transaction."""
        if doc is None:
            return "REJECTED", "DOCUMENT_NOT_FOUND"
        source = source_by_id(doc["source_id"])
        if source is None:
            return "REJECTED", "UNKNOWN_SOURCE"
        if doc["state"] not in ("RETAINED", "SUPERSEDED") or doc["text_state"] != "HELD":
            return "SKIPPED", f"STATE_{doc['state']}"
        for operation, field_ in ((Operation.RETAIN, META), (Operation.RETAIN, TEXT), (Operation.DERIVED_DATA, TEXT)):
            ok, reason = self._allowed(source, operation, field_, now)
            if not ok:
                return "REJECTED", f"RIGHTS_{operation.value.upper()}_{reason}"
        due = parse_iso(doc["retention_until"])
        if due is not None and due <= now:
            return "REJECTED", "RETENTION_ELAPSED"
        return None, None

    # ---- one document ----------------------------------------------------------------------------------
    def normalize_document(self, document_id: str) -> NormalizeResult:
        self.knowledge.require_active()
        now = self.clock()
        doc = self.context.get(document_id)
        status, reason = self._eligibility(doc, now)
        if status:
            return self._mark(document_id, status, reason, now)
        try:
            body = self.blobs.get(doc["content_hash"]) if doc["content_hash"] else None
            if body is None:
                return self._mark(document_id, "REJECTED", "TEXT_NOT_AVAILABLE", now)
            view = evidence_view(body, doc["mime"] or "")
        except SpanError as exc:
            return self._mark(document_id, "REJECTED", exc.code, now)
        except BlobError:
            return self._mark(document_id, "REJECTED", "TEXT_INTEGRITY_FAILED", now)       # the stored bytes no longer match their hash: nothing is derived from them
        plan = self._plan(doc, view)
        result = NormalizeResult(document_id, "NORMALIZED")
        with self._tx() as conn:
            existing = self.knowledge.one(conn, K.marker, document_id=document_id)
            if existing is not None and existing["input_key"] == plan.input_key and existing["status"] in ("NORMALIZED", "UNCHANGED"):
                return NormalizeResult(document_id, "UNCHANGED")
            recheck_status, recheck_reason = self._eligibility(self.context.get(document_id), self.clock())      # rights, state or retention may have changed while planning
            if recheck_status:
                return NormalizeResult(document_id, "REJECTED", [f"{recheck_reason}_DURING_READ"])
            self._write(conn, doc, plan, now, result)
            self._write_marker(conn, document_id, plan.input_key, "NORMALIZED", result, now)
        return result

    def normalize_pending(self) -> list[NormalizeResult]:
        self.knowledge.require_active()                                              # a disabled layer is an error, not a per-document rejection
        with self.context.engine.connect() as conn:
            from app.context.store import document as doc_table
            ids = [row[0] for row in conn.execute(select(doc_table.c.document_id).where(doc_table.c.state.in_(("RETAINED", "SUPERSEDED")), doc_table.c.text_state == "HELD")
                                                  .order_by(doc_table.c.available_at, doc_table.c.document_id))]
        out: list[NormalizeResult] = []
        for document_id in ids:
            try:
                out.append(self.normalize_document(document_id))
            except StoreBusy:
                out.append(NormalizeResult(document_id, "BUSY", ["STORE_BUSY"]))
            except (KeyboardInterrupt, SystemExit):
                raise
            except Exception as exc:                                                # one poisonous document must never block the ones behind it
                out.append(self._mark(document_id, "REJECTED", f"EXTRACTION_ERROR_{type(exc).__name__}", self.clock()))
        return out

    # ---- markers ---------------------------------------------------------------------------------------
    def _mark(self, document_id: str, status: str, reason: str, now: datetime) -> NormalizeResult:
        with self._tx() as conn:
            self.knowledge.insert(conn, K.rejection, {"document_id": document_id, "reasons_json": K.KnowledgeStore.dumps([reason]), "at": iso(now)})
        return NormalizeResult(document_id, status, [reason])

    def _write_marker(self, conn: Connection, document_id: str, input_key: str, status: str, result: NormalizeResult, now: datetime) -> None:
        counts = {"events": result.events, "claims": result.claims, "facts": result.facts, "revisions": result.revisions, "corroborations": result.corroborations}
        conn.execute(K.marker.delete().where(K.marker.c.document_id == document_id))
        conn.execute(K.marker.insert().values(document_id=document_id, input_key=input_key, status=status, counts_json=K.KnowledgeStore.dumps(counts), at=iso(now)))

    # ---- planning (no database writes, no locks held) ----------------------------------------------------
    def _plan(self, doc: dict, view: str) -> _Plan:
        source_type = SourceType(doc["source_type"])
        published_at, available_at = parse_iso(doc["published_at"]), parse_iso(doc["available_at"])
        view_digest = digest(view)
        input_key = sha256("\x1f".join((doc["fingerprint"] or doc["content_hash"], view_digest, CLAIM_EXTRACTOR, RULE_VERSION, EVENT_TAXONOMY, STATEMENT_EXTRACTOR, FIN_TAXONOMY,
                                        LABEL_MAP_VERSION, CLAIM_RULE_VERSION)).encode()).hexdigest()
        reference = parse_event_date(doc["event_date"]) or (local_date(published_at) if published_at else None)
        declared, text_links = self._entity_links(doc, view, source_type, available_at, reference)
        detections = detect_events(view, source_type)
        if source_type is SourceType.FINANCIAL_STATEMENT:
            context = _context_from(source_type, json.loads(doc["context_json"]))
            kind = EventType.ANNUAL_RESULTS if context.period_type.value == "ANNUAL" else EventType.QUARTERLY_RESULTS
            detections = [Detection(kind, 0, min(len(view), 600))]            # a statement IS a results event; the table text is not scanned for prose rules
        macro = json.loads(doc["context_json"]) if source_type is SourceType.OFFICIAL_MACRO else {}
        extraction = self.extractor.extract(view, detections, source_type, macro_series=macro.get("series_id"),
                                            reference_period=f"{macro['reference_period']} [{macro['release_vintage']}]" if macro else None)
        plan = _Plan(view, view_digest, input_key, declared, text_links, detections, extraction, macro)
        if source_type is SourceType.FINANCIAL_STATEMENT:
            self._plan_statement(plan, doc, view, source_type, published_at, available_at)
        return plan

    def _plan_statement(self, plan: _Plan, doc: dict, view: str, source_type: SourceType, published_at: datetime | None, available_at: datetime) -> None:
        issuers = {link.issuer_id for link in plan.declared if link.status is LinkStatus.RESOLVED}
        blocked = [link for link in plan.declared + [t[0] for t in plan.text_links] if link.status in (LinkStatus.CONFLICTED, LinkStatus.AMBIGUOUS)]
        if len(issuers) != 1:
            plan.statement_block = "ISSUER_NOT_UNIQUELY_RESOLVED"                    # facts need ONE issuer established from the identifiers the source DECLARED
        elif blocked:
            plan.statement_block = "ISSUER_LINK_CONFLICT"                            # any conflicting or ambiguous company reference blocks the figures
        elif any(link.provisional for link in plan.declared if link.issuer_id in issuers):
            plan.statement_block = "IDENTITY_PROVISIONAL"
        if plan.statement_block:
            return
        plan.statement_issuer = next(iter(issuers))
        context = _context_from(source_type, json.loads(doc["context_json"]))
        source = source_by_id(doc["source_id"])
        derive = self._allowed(source, Operation.INTERNAL_CALCULATION, TEXT, self.clock())[0]
        reference_date = local_date(published_at or available_at)
        plan.statement = extract_statement(view, context, self.sector_classes.get(plan.statement_issuer, SectorClass.UNKNOWN), reference_date=reference_date, allow_derived=derive)

    def _entity_links(self, doc: dict, view: str, source_type: SourceType, available_at: datetime, reference: date | None) -> tuple[list[EntityLink], list[tuple[EntityLink, int, int]]]:
        declared: list[EntityLink] = []
        seen: set[tuple] = set()
        host = (re.match(r"https://([^/]+)/", doc["source_url"] or "") or [None, None])[1]
        for item in json.loads(doc["issuer_links_json"])[:20]:
            kind = RefKind(item["ref_kind"])
            mention = Mention(name=item["ref_value"], source_domain=host) if kind is RefKind.COMPANY_NAME else Mention(identifiers=((kind, item["ref_value"]),))
            key = (mention.name, mention.identifiers)
            if key not in seen:
                seen.add(key)
                declared.append(self.resolver.resolve(mention, available_at=available_at, reference=reference))
        text_links: list[tuple[EntityLink, int, int]] = []
        if source_type is not SourceType.FINANCIAL_STATEMENT:                      # a table row naming a peer or subsidiary is not a statement about that company
            for match in _GROUP.finditer(view[:MAX_SCAN]):
                if len(text_links) >= MAX_TEXT_MENTIONS:
                    break
                venue = RefKind.BSE_CODE if match.group(0).find("(BSE:") >= 0 else RefKind.NSE_SYMBOL
                identifiers = [(venue, match.group(2))] + ([(RefKind.ISIN, match.group(3))] if match.group(3) else [])
                mention = Mention(name=match.group(1), identifiers=tuple(identifiers))
                text_links.append((self.resolver.resolve(mention, available_at=available_at, reference=reference), match.start(), match.end()))
        return declared, text_links

    # ---- writing -----------------------------------------------------------------------------------------
    def _store_links(self, conn: Connection, owner_kind: str, owner_id: str, links: list[EntityLink]) -> None:
        for link in links:
            link_id = "lnk_" + sha256(f"{owner_kind}\x1f{owner_id}\x1f{link.mention}\x1f{link.status.value}\x1f{link.issuer_id}\x1f{link.basis}".encode()).hexdigest()[:24]
            self.knowledge.insert(conn, K.entity_link, {"link_id": link_id, "owner_kind": owner_kind, "owner_id": owner_id, "mention": link.mention, "status": link.status.value,
                                                         "issuer_id": link.issuer_id, "instrument_ids_json": K.KnowledgeStore.dumps(list(link.instrument_ids)),
                                                         "listing_ids_json": K.KnowledgeStore.dumps(list(link.listing_ids)), "basis": link.basis, "valid_at": iso(link.valid_at),
                                                         "candidates_json": K.KnowledgeStore.dumps(list(link.candidates)), "role": link.role})

    def _write(self, conn: Connection, doc: dict, plan: _Plan, now: datetime, result: NormalizeResult) -> None:
        source_type = SourceType(doc["source_type"])
        published_at, available_at = parse_iso(doc["published_at"]), parse_iso(doc["available_at"])
        all_links = plan.declared + [t[0] for t in plan.text_links]
        self._store_links(conn, "DOC", doc["document_id"], all_links)                 # once per document, however many events it yields
        self._events_and_claims(conn, doc, plan, source_type, published_at, available_at, now, result)
        if source_type is SourceType.FINANCIAL_STATEMENT:
            self._facts(conn, doc, plan, published_at, available_at, now, result)

    def _events_and_claims(self, conn: Connection, doc: dict, plan: _Plan, source_type: SourceType, published_at: datetime | None, available_at: datetime, now: datetime,
                           result: NormalizeResult) -> None:
        view = plan.view
        declared_issuers = tuple(sorted({l.issuer_id for l in plan.declared if l.status is LinkStatus.RESOLVED}))
        prior_doc = doc["revision_of"]
        prior_events = [dict(r) for r in conn.execute(select(K.event).where(K.event.c.document_id == prior_doc, K.event.c.status == "ACTIVE")).mappings()] if prior_doc else []
        by_type: dict[str, tuple[str, date | None, str | None]] = {}
        seen_types: set[str] = set()
        for detection in plan.detections:
            sentence = view[detection.start:detection.end]
            participants = tuple(sorted(set(declared_issuers) | {l.issuer_id for l, start, end in plan.text_links if l.status is LinkStatus.RESOLVED and start < detection.end and end > detection.start}))
            event_id = "evt_" + sha256(f"{doc['document_id']}\x1f{detection.event_type.value}".encode()).hexdigest()[:24]
            occurred = parse_event_date(doc["event_date"]) or occurred_date_in(sentence)
            clocks = EventClocks(occurred, effective_date_in(sentence), published_at, None, parse_iso(doc["retrieved_at"]), parse_iso(doc["first_seen_at"]), available_at)
            state, flags, pit = classify_clocks(clocks)
            fallback = local_date(published_at or available_at)
            order_key = _order_key(sentence) if detection.event_type is EventType.ORDER_WIN else None
            solo = detection.event_type is EventType.UNKNOWN or not participants or (detection.event_type is EventType.ORDER_WIN and order_key is None)
            cid = ("cl_" + sha256(f"{doc['document_id']}\x1f{detection.event_type.value}".encode()).hexdigest()[:24] if solo else
                   cluster_id(detection.event_type.value + (":" + order_key if order_key else ""), participants, occurred, fallback))
            self.knowledge.insert(conn, K.cluster, {"cluster_id": cid, "event_type": detection.event_type.value, "issuer_ids_json": K.KnowledgeStore.dumps(list(participants)),
                                                    "event_date": (occurred or fallback).isoformat(), "created_at": iso(now)})
            predecessor = next((p for p in prior_events if p["event_type"] == detection.event_type.value), None)
            self.knowledge.insert(conn, K.event, {
                "event_id": event_id, "cluster_id": cid, "event_type": detection.event_type.value, "taxonomy_version": EVENT_TAXONOMY, "rule_version": RULE_VERSION, "status": "ACTIVE",
                "document_id": doc["document_id"], "source_id": doc["source_id"], "source_authority": int(authority_of(source_type)), "issuer_ids_json": K.KnowledgeStore.dumps(list(participants)),
                "occurred_date": occurred.isoformat() if occurred else None, "effective_date": clocks.effective_date.isoformat() if clocks.effective_date else None,
                "published_at": iso(published_at), "disseminated_at": None, "retrieved_at": doc["retrieved_at"], "first_seen_at": doc["first_seen_at"], "available_at": doc["available_at"],
                "time_state": state, "time_flags_json": K.KnowledgeStore.dumps(flags), "pit_eligible": 1 if pit else 0, "revision_no": doc["revision_no"],
                "supersedes_event_id": predecessor["event_id"] if predecessor else None, "withheld_at": None, "withheld_reason": None, "status_at": None})
            if predecessor:
                conn.execute(update(K.event).where(K.event.c.event_id == predecessor["event_id"]).values(status="SUPERSEDED", status_at=iso(available_at)))
            seen_types.add(detection.event_type.value)
            by_type[detection.event_type.value] = (event_id, occurred, order_key)
            result.events += 1
        for stale in prior_events:                                               # a correction that no longer reports an event withdraws it
            if stale["event_type"] not in seen_types:
                conn.execute(update(K.event).where(K.event.c.event_id == stale["event_id"]).values(status="WITHDRAWN", status_at=iso(available_at)))
        self._claims(conn, doc, plan, source_type, declared_issuers, by_type, available_at, now, result)

    def _claims(self, conn: Connection, doc: dict, plan: _Plan, source_type: SourceType, declared_issuers: tuple[str, ...], by_type: dict, available_at: datetime, now: datetime,
                result: NormalizeResult) -> None:
        view = plan.view
        for reason in plan.extraction.rejections:
            self.knowledge.insert(conn, K.rejection, {"document_id": doc["document_id"], "reasons_json": K.KnowledgeStore.dumps([reason]), "at": iso(now)})
        prior_doc = doc["revision_of"]
        prior_claims = [dict(r) for r in conn.execute(select(K.claim).where(K.claim.c.document_id == prior_doc, K.claim.c.status == "ACTIVE")).mappings()] if prior_doc else []
        kept_keys: set[str] = set()
        for detected in plan.extraction.claims[:200]:
            if detected.relation == "NET_PROFIT_DIRECTION" and not self._allowed(source_by_id(doc["source_id"]), Operation.INTERNAL_CALCULATION, TEXT, now)[0]:
                continue
            subject = plan.macro["series_id"] if plan.macro else (declared_issuers[0] if len(declared_issuers) == 1 else "UNATTRIBUTED")   # only a DECLARED, unique issuer can be the claimant
            event_id, occurred, order_key = by_type.get(detected.event_type, (None, None, None))
            claim, reason = build_claim(detected, view=view, subject=subject, document_id=doc["document_id"], document_hash=doc["content_hash"], source_type=source_type,
                                        method=CLAIM_EXTRACTOR, anchor=(f"{occurred.isoformat()}|{order_key}" if occurred and order_key else None)
                                        if detected.event_type == EventType.ORDER_WIN.value else (occurred.isoformat() if occurred else None))
            if claim is None:
                self.knowledge.insert(conn, K.rejection, {"document_id": doc["document_id"], "reasons_json": K.KnowledgeStore.dumps([reason or "CLAIM_REJECTED"]), "at": iso(now)})
                continue
            predecessor = next((p for p in prior_claims if p["claim_key"] == claim.claim_key), None)
            inserted = self.knowledge.insert(conn, K.claim, {
                "claim_id": claim.claim_id, "event_id": event_id, "document_id": doc["document_id"], "document_hash": doc["content_hash"], "span_start": claim.span.start,
                "span_end": claim.span.end, "span_digest": claim.span.span_digest, "view_digest": claim.span.view_digest, "subject": claim.subject, "relation": claim.relation,
                "object": claim.object, "unit": claim.unit, "time_window": claim.time_window, "verification_state": claim.verification.value, "status": "ACTIVE",
                "supersedes_claim_id": predecessor["claim_id"] if predecessor else None, "extraction_method": claim.extraction_method, "rule_version": CLAIM_RULE_VERSION,
                "first_known_at": iso(available_at), "created_at": iso(now), "claim_key": claim.claim_key, "withheld_at": None, "withheld_reason": None, "status_at": None})
            if not inserted:
                continue
            result.claims += 1
            kept_keys.add(claim.claim_key)
            if predecessor:
                conn.execute(update(K.claim).where(K.claim.c.claim_id == predecessor["claim_id"]).values(status="SUPERSEDED", status_at=iso(available_at)))
                self.knowledge.insert(conn, K.claim_link, {"claim_id": claim.claim_id, "other_claim_id": predecessor["claim_id"], "link_type": LinkType.SUPERSEDES.value})
            self._relate(conn, claim)
            if detected.counterparty:
                reference = parse_event_date(doc["event_date"]) or (local_date(parse_iso(doc["published_at"])) if doc["published_at"] else None)
                self._store_links(conn, "CLAIM", claim.claim_id, [self.resolver.resolve(Mention(name=detected.counterparty, role="COUNTERPARTY"), available_at=available_at, reference=reference)])
        for old in prior_claims:
            if old["claim_key"] not in kept_keys:
                conn.execute(update(K.claim).where(K.claim.c.claim_id == old["claim_id"]).values(status="WITHDRAWN", status_at=iso(available_at)))   # the correction no longer states it

    def _relate(self, conn: Connection, claim) -> None:
        """Link this claim to the active claims about the SAME occurrence in OTHER documents: equal values (in comparable units) corroborate, different values
        contradict. A claim with no anchor to one occurrence, or with no attributable subject, is never related to anything."""
        if claim.anchor is None or claim.subject.startswith("UNATTRIBUTED"):
            return
        for row in conn.execute(select(K.claim).where(K.claim.c.claim_key == claim.claim_key, K.claim.c.document_id != claim.document_id, K.claim.c.status == "ACTIVE",
                                                      K.claim.c.withheld_at.is_(None))).mappings().all():
            kind = relation_between(row["object"], row["unit"], claim.object, claim.unit)
            if kind is None:
                continue
            for a, b in ((claim.claim_id, row["claim_id"]), (row["claim_id"], claim.claim_id)):
                self.knowledge.insert(conn, K.claim_link, {"claim_id": a, "other_claim_id": b, "link_type": kind})

    # ---- financial facts -------------------------------------------------------------------------------
    def _facts(self, conn: Connection, doc: dict, plan: _Plan, published_at: datetime | None, available_at: datetime, now: datetime, result: NormalizeResult) -> None:
        if plan.statement_block:
            self.knowledge.insert(conn, K.rejection, {"document_id": doc["document_id"], "reasons_json": K.KnowledgeStore.dumps([plan.statement_block]), "at": iso(now)})
            result.reasons.append(plan.statement_block)
            return
        extraction = plan.statement
        result.unmapped_labels = len(extraction.unmapped_labels)
        if extraction.rejections:
            self.knowledge.insert(conn, K.rejection, {"document_id": doc["document_id"], "reasons_json": K.KnowledgeStore.dumps(sorted(extraction.rejections)), "at": iso(now)})
            result.reasons.extend(extraction.rejections)
        issuer = plan.statement_issuer
        sector = self.sector_classes.get(issuer, SectorClass.UNKNOWN)
        kept: set[str] = set()
        from app.finance.facts import fact_id
        for candidate in extraction.candidates:
            outcome = record_revision(conn, self.knowledge, candidate, issuer_id=issuer, sector=sector, document=doc, first_known_at=available_at,
                                      filing_published_at=published_at, pit_eligible=published_at is not None, now=now, view_digest=plan.view_digest)
            kept.add(fact_id(issuer, candidate.concept, candidate.period, candidate.consolidation))
            result.facts += 1
            result.revisions += outcome.kind in ("NEW_FACT", "NEW_REVISION")
            result.corroborations += outcome.kind in ("CORROBORATION", "NOTE")
            if outcome.kind == "OUT_OF_ORDER":
                result.reasons.append("OUT_OF_ORDER_DOCUMENT")
        self._balance_check(conn, doc, extraction.candidates, now)
        if doc["revision_of"] and not extraction.rejections and not extraction.unmapped_labels:
            result.withdrawn += withdraw_dropped(conn, self.knowledge, prior_document_id=doc["revision_of"], document_id=doc["document_id"], kept_fact_ids=kept, at=available_at)

    def _balance_check(self, conn: Connection, doc: dict, candidates, now: datetime) -> None:
        """Assets must equal liabilities plus equity (within half a unit of the reporting scale) wherever all three are reported at one date; a violation is recorded
        and the ratios endpoint will refuse balance-based ratios for that date."""
        by_date: dict[str, dict[str, Decimal]] = {}
        scale = None
        for c in candidates:
            if c.consolidation == "STANDALONE" and c.value_state == "REPORTED" and c.concept in ("total_assets", "total_liabilities", "total_equity") and c.scale is not None:
                by_date.setdefault(c.period.key(), {})[c.concept] = Decimal(c.value_base)
                scale = c.scale
        for key, parts in by_date.items():
            if len(parts) == 3 and ratio_math.balance_identity(parts["total_assets"], parts["total_liabilities"], parts["total_equity"], tolerance=Decimal("0.5") * MULTIPLIER[scale]) == "VIOLATED":
                self.knowledge.insert(conn, K.rejection, {"document_id": doc["document_id"], "reasons_json": K.KnowledgeStore.dumps(["BALANCE_IDENTITY_VIOLATED"]), "at": iso(now)})

    # ---- rights: withhold derived records --------------------------------------------------------------
    def reconcile(self, now: datetime | None = None) -> WithholdResult:
        """Clears restricted content from derived records whose source is revoked, whose derived-data or retain right is withdrawn, or whose text is purged or past
        retention (a derived record must be able to point at its evidence). Metadata stays; idempotent."""
        now = now or self.clock()
        out = WithholdResult()
        with self._tx() as conn:
            docs: dict[str, tuple[bool, str]] = {}

            def blocked(document_id: str) -> tuple[bool, str]:
                if document_id not in docs:
                    row = self.context.get(document_id)
                    source = source_by_id(row["source_id"]) if row else None
                    if row is None or source is None or row["state"] == "REVOKED":
                        docs[document_id] = (True, "SOURCE_REVOKED")
                    elif row["text_state"] != "HELD":
                        docs[document_id] = (True, "TEXT_PURGED")
                    elif (parse_iso(row["retention_until"]) or datetime.max.replace(tzinfo=timezone.utc)) <= now:
                        docs[document_id] = (True, "RETENTION_ELAPSED")
                    else:
                        reason = next((r for ok, r in (self._allowed(source, Operation.RETAIN, META, now), self._allowed(source, Operation.RETAIN, TEXT, now),
                                                       self._allowed(source, Operation.DERIVED_DATA, TEXT, now)) if not ok), None)
                        docs[document_id] = (reason is not None, f"RIGHTS_{reason}" if reason else "")
                return docs[document_id]

            for row in conn.execute(select(K.event.c.event_id, K.event.c.document_id).where(K.event.c.withheld_at.is_(None))).all():
                hit, reason = blocked(row[1])
                if hit:
                    conn.execute(update(K.event).where(K.event.c.event_id == row[0]).values(withheld_at=iso(now), withheld_reason=reason[:40]))
                    out.events += 1
            for row in conn.execute(select(K.claim.c.claim_id, K.claim.c.document_id, K.claim.c.relation).where(K.claim.c.withheld_at.is_(None))).all():
                hit, reason = blocked(row[1])
                if not hit and row[2] == "NET_PROFIT_DIRECTION":
                    doc = self.context.get(row[1])
                    source = source_by_id(doc["source_id"]) if doc else None
                    if source is None or not self._allowed(source, Operation.INTERNAL_CALCULATION, TEXT, now)[0]:
                        hit, reason = True, "RIGHTS_INTERNAL_CALCULATION"
                if hit:
                    conn.execute(update(K.claim).where(K.claim.c.claim_id == row[0]).values(withheld_at=iso(now), withheld_reason=reason[:40], object=None, time_window=None, span_start=None,
                                                                                            span_end=None, span_digest=None, view_digest=None))
                    conn.execute(K.claim_link.delete().where((K.claim_link.c.claim_id == row[0]) | (K.claim_link.c.other_claim_id == row[0])))
                    conn.execute(update(K.entity_link).where(K.entity_link.c.owner_kind == "CLAIM", K.entity_link.c.owner_id == row[0]).values(mention=""))
                    out.claims += 1
            for row in conn.execute(select(K.fact.c.revision_id, K.fact.c.document_id, K.fact.c.derivation).where(K.fact.c.withheld_at.is_(None))).all():
                hit, reason = blocked(row[1])
                if not hit and row[2] == "DERIVED":
                    doc = self.context.get(row[1])
                    source = source_by_id(doc["source_id"]) if doc else None
                    allowed = self._allowed(source, Operation.INTERNAL_CALCULATION, TEXT, now)[0] if source else False
                    if not allowed:
                        hit, reason = True, "RIGHTS_INTERNAL_CALCULATION"
                if hit:
                    conn.execute(update(K.fact).where(K.fact.c.revision_id == row[0]).values(withheld_at=iso(now), withheld_reason=reason[:40], value_reported=None, value_base=None,
                                                                                            raw_label=None, derivation_json="[]", span_start=None, span_end=None, span_digest=None, view_digest=None))
                    conn.execute(K.fact_source.delete().where(K.fact_source.c.revision_id == row[0]))
                    out.facts += 1
            for document_id, (hit, _) in docs.items():
                if hit:                                                          # company names printed in a document are content too
                    conn.execute(update(K.entity_link).where(K.entity_link.c.owner_kind == "DOC", K.entity_link.c.owner_id == document_id).values(mention=""))
        return out


def parse_event_date(value) -> "date | None":
    if value is None:
        return None
    return value if isinstance(value, date) else date.fromisoformat(str(value))
