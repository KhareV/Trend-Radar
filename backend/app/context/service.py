"""Read-side service for P10: truthful source readiness, coverage and rights-filtered document metadata.

Everything is evaluated at request time against the live rights registry, so a revocation recorded after ingestion
removes display immediately. Nothing here calls a provider, and no body text is ever returned.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import create_engine, inspect
from sqlalchemy.pool import NullPool

from app.context import store as S
from app.context.adapters import EnvCredentialProvider
from app.context.contracts import API
from app.context.sources import CATALOG, EXCERPT, META, TEXT, Mode, SourceDefinition, mode_of, rights_matrix, fixture_registry, source_by_id, decide
from app.data.rights import Decision, Operation, RightsRegistry

MAX_LIMIT = 100
LEGACY_TABLES = {"daily_prices", "scan_results", "fundamentals_cache", "scan_log"}


class ContextError(ValueError):
    def __init__(self, code: str, status: int = 422):
        self.code = code
        self.status = status
        super().__init__(code)


def fixture_mode() -> bool:
    return os.getenv("TR_CONTEXT_FIXTURE_MODE") == "1"


# The registry used by the HTTP layer. It ships fixture-only grants for synthetic sources and nothing for any real
# source; tests replace the provider to exercise revocation.
registry_provider: Callable[[], RightsRegistry] = fixture_registry


def configured_store() -> S.ContextStore:
    if not fixture_mode():
        raise ContextError("CONTEXT_DISABLED", 403)
    db = os.getenv("TR_CONTEXT_DB_PATH")
    if not db or not Path(db).is_absolute():
        raise ContextError("CONTEXT_STORE_UNCONFIGURED", 503)
    if "public" in Path(db).resolve().parts or not Path(db).is_file():
        raise ContextError("CONTEXT_STORE_UNAVAILABLE", 503)
    engine = create_engine(f"sqlite:///{db}", poolclass=NullPool)
    try:
        foreign = S.foreign_tables(engine)
    except Exception as exc:                                         # a corrupt or non-SQLite file is an unavailable store, not an untyped 500
        engine.dispose()
        raise ContextError("CONTEXT_STORE_UNAVAILABLE", 503) from exc
    if foreign:                                     # a context transaction must never be able to block v1 writers or P03 generations
        engine.dispose()
        raise ContextError("CONTEXT_STORE_UNAVAILABLE", 503)
    return S.ContextStore(engine)


def now() -> datetime:
    """The request clock; replaceable in tests so point-in-time behaviour is deterministic."""
    return datetime.now(timezone.utc)


def _dt(value: str | None) -> datetime | None:
    return S.parse_iso(value)


def _rate(source: SourceDefinition) -> str:
    return "UNKNOWN" if source.rate_limit is None else f"{source.rate_limit.requests_per_minute}/min (burst {source.rate_limit.burst})"


def _attempt(row: dict | None) -> dict | None:
    if row is None:
        return None
    keys = ("status", "mode", "error_class", "pages", "processed", "ingested", "unchanged", "duplicates", "superseded", "quarantined", "skipped_rights")
    return {**{key: row[key] for key in keys}, "started_at": _dt(row["started_at"]), "finished_at": _dt(row["finished_at"])}


def sources(store: S.ContextStore, registry: RightsRegistry, now: datetime, credentials=None) -> dict:
    credentials = credentials or EnvCredentialProvider()
    state = store.state()
    out = []
    for source in CATALOG:
        credential = "NOT_REQUIRED"
        present = True
        if source.credentials_required:
            present = credentials.get(source) is not None
            credential = "CONFIGURED" if present else "MISSING"
        mode, reason = mode_of(registry, source, now, fixture_mode=fixture_mode(), credential_present=present)
        readable = decide(registry, source, Operation.DISPLAY, META, now).decision is Decision.ALLOW and decide(registry, source, Operation.RETAIN, META, now).decision is Decision.ALLOW
        if state == "ACTIVE" and readable:
            cov = store.coverage(source.source_id)
            attempt = _attempt(store.last_attempt(source.source_id))
        else:
            cov = {"states": {}, "earliest_published_at": None, "latest_published_at": None, "last_seen_at": None, "unresolved": 0, "quarantined": 0,
                   "quarantine_reasons": {}, "last_complete_at": None, "checkpoint_pending": False}
            attempt = None
        out.append({
            "source_id": source.source_id, "display_name": source.display_name, "operator": source.operator, "synthetic": source.synthetic,
            "source_types": [t.value for t in source.source_types], "mode": mode.value, "mode_reason": reason, "credential_state": credential,
            "access_route": source.access_route, "reference_url": source.reference_url, "auth_mode": source.auth_mode,
            "historical_depth": source.historical_depth, "rate_limit": _rate(source), "rate_limit_status": source.rate_limit_status,
            "cost_category": source.cost_category, "attribution": source.attribution, "owner_gate": source.owner_gate,
            "default_retention_days": source.default_retention_days, "notes": source.notes, "rights": rights_matrix(registry, source, now),
            "last_attempt": attempt, "coverage_withheld": state == "ACTIVE" and not readable,
            "coverage": {"documents": cov["states"], "withheld_tombstones": cov["states"].get("REVOKED", 0), "quarantined": cov["quarantined"],
                         "quarantine_reasons": cov["quarantine_reasons"], "unresolved_issuer": cov["unresolved"],
                         "earliest_published_at": _dt(cov["earliest_published_at"]), "latest_published_at": _dt(cov["latest_published_at"]),
                         "last_seen_at": _dt(cov["last_seen_at"]), "last_complete_at": _dt(cov["last_complete_at"]), "checkpoint_pending": cov["checkpoint_pending"]},
        })
    return {"schema_version": API, "rights_mode": "SYNTHETIC_ONLY", "store_state": state, "generated_at": now, "sources": out,
            "statement": "Discovery is not authorisation. Every real candidate is blocked until the owner records a reviewed agreement; only synthetic fixtures can run, and no real provider is contacted."}


def _context(row: dict) -> dict:
    return json.loads(row["context_json"])


def documents(store: S.ContextStore, registry: RightsRegistry, now: datetime, *, source_id: str | None, source_type: str | None, issuer_id: str | None,
              limit: int, cursor: str | None, as_of: datetime | None) -> dict:
    if store.state() != "ACTIVE":
        raise ContextError("CONTEXT_STORE_NOT_ACTIVE", 503)
    if not 1 <= limit <= MAX_LIMIT:
        raise ContextError("INVALID_LIMIT")
    if source_id is not None and source_by_id(source_id) is None:
        raise ContextError("UNKNOWN_SOURCE", 404)
    if as_of is not None:
        if as_of.tzinfo is None or as_of.utcoffset() != timezone.utc.utcoffset(None):
            raise ContextError("INVALID_AS_OF")
        if as_of > now:
            raise ContextError("AS_OF_IN_FUTURE")
    effective = as_of or now
    try:
        readable = {s.source_id for s in CATALOG if decide(registry, s, Operation.DISPLAY, META, now).decision is Decision.ALLOW
                    and decide(registry, s, Operation.RETAIN, META, now).decision is Decision.ALLOW}                    # counts follow the same rights as the rows
        rows, token, total, tombstones = store.page(source_id=source_id, source_type=source_type, issuer_id=issuer_id, limit=limit, cursor=cursor, available_by=effective, allowed_sources=readable)
    except ValueError as exc:
        raise ContextError("INVALID_CURSOR") from exc
    shown, on_page = [], 0
    for row in rows:
        flags = json.loads(row["flags_json"])
        state = row["state"]
        replaced_at = _dt(row["superseded_at"])
        if state == "SUPERSEDED" and replaced_at is not None and replaced_at > effective:
            state = "DUPLICATE" if row["duplicate_of"] else "RETAINED" if row["text_state"] == "HELD" else "METADATA_ONLY"      # as of that time its replacement did not yet exist
            flags.append("SUPERSEDED_AFTER_AS_OF")
        history = json.loads(row["links_history_json"] or "[]")
        believed = [entry for entry in history if _dt(entry["at"]) <= effective]
        links = believed[-1]["links"] if believed else json.loads(row["issuer_links_json"])
        if believed and believed[-1]["links"] != json.loads(row["issuer_links_json"]):
            flags.append("LINKS_UPDATED_AFTER_AS_OF")                                 # identity knowledge gained after as_of is not shown
        source = source_by_id(row["source_id"])
        # Display AND retention are checked at read time: nothing waits for a reconcile job to stop being served.
        if (source is None or decide(registry, source, Operation.DISPLAY, META, now).decision is not Decision.ALLOW
                or decide(registry, source, Operation.RETAIN, META, now).decision is not Decision.ALLOW):
            on_page += 1
            continue
        text_dec = decide(registry, source, Operation.RETAIN, TEXT, now)
        due = _dt(row["retention_until"])
        elapsed = (due is not None and due <= now) or text_dec.reason in ("EXPIRED", "RETENTION_EXPIRED")
        text_state = row["text_state"]
        if text_state == "HELD" and (text_dec.decision is not Decision.ALLOW or elapsed):
            text_state = "PURGED_EXPIRED" if elapsed else "PURGED_REVOKED"       # the stored text is due for purge and is no longer served
            if state == "RETAINED":
                state = "EXPIRED" if elapsed else "METADATA_ONLY"
            flags.append("PURGE_PENDING")
        excerpt_ok = decide(registry, source, Operation.DISPLAY, EXCERPT, now).decision is Decision.ALLOW and text_state == "HELD"
        shown.append({
            "document_id": row["document_id"], "source_id": row["source_id"], "source_item_id": row["source_item_id"], "revision_no": row["revision_no"],
            "source_type": row["source_type"], "state": state, "text_state": text_state, "title": row["title"], "source_url": row["source_url"],
            "language": row["language"], "mime": row["mime"], "content_hash": row["content_hash"], "size_bytes": row["size_bytes"], "event_date": row["event_date"],
            "published_at": _dt(row["published_at"]), "retrieved_at": _dt(row["retrieved_at"]), "first_seen_at": _dt(row["first_seen_at"]),
            "available_at": _dt(row["available_at"]), "retention_until": _dt(row["retention_until"]), "revision_of": row["revision_of"],
            "duplicate_of": row["duplicate_of"],
            "excerpt": row["excerpt"] if excerpt_ok else None,
            "context": _context(row), "issuer_links": links, "flags": flags,
            "rights_mode": row["rights_mode"], "rights_id": row["rights_id"], "display_allowed": {"metadata": True, "excerpt": excerpt_ok}})
    return {"schema_version": API, "rights_mode": "SYNTHETIC_ONLY", "as_of": effective, "generated_at": now, "total": total, "withheld": tombstones, "withheld_on_page": on_page,
            "next_cursor": token, "documents": shown}
