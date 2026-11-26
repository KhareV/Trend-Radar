"""Read side for P11: events, claims and financial facts, served only when their evidence is accessible and every right is currently granted.

Display, retention, derived-data and excerpt rights are evaluated per request against the live registry, and each fact/claim's evidence span is
re-verified against the stored document, so a revocation, an expired text or a tampered blob removes the record from the answer at once.
``as_known_at`` and ``as_of`` reconstruct what was available then; they never relax today's rights (policy L3).
"""
from __future__ import annotations

import json
import os
from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Callable

from sqlalchemy import select

from app.context import knowledge as K
from app.context import service as context_service
from app.context.blobs import BlobError, LocalBlobStore
from app.context.claims import LinkType, Verification
from app.context.dedup import count_by_issuer, primary_member
from app.context.events import TAXONOMY_VERSION as EVENT_TAXONOMY
from app.context.sources import META, EXCERPT, TEXT, decide, source_by_id
from app.context.store import ContextStore, iso, parse_iso
from app.data.rights import Decision, Operation, RightsRegistry
from app.finance.contracts import API
from app.finance.evidence import Span, SpanError, evidence_view, validate_span
from app.finance.restatements import as_known_rows, history, withdrawals_of
from app.finance.rights import fixture_registry_with_derived
from app.data.identity import require_utc
from app.finance import ratios as ratio_math
from app.finance.taxonomy import CONCEPTS, TAXONOMY_VERSION, SectorClass
from app.finance.units import MULTIPLIER, Scale

MAX_LIMIT = 100


class FinanceError(ValueError):
    def __init__(self, code: str, status: int = 422):
        super().__init__(code)
        self.code, self.status = code, status


registry_provider: Callable[[], RightsRegistry] = fixture_registry_with_derived


def now() -> datetime:
    return datetime.now(timezone.utc)


def configured() -> tuple[ContextStore, K.KnowledgeStore, LocalBlobStore]:
    store = context_service.configured_store()                       # default-deny, dedicated file, no foreign tables
    knowledge = K.KnowledgeStore(store.engine)
    root = os.getenv("TR_CONTEXT_BLOB_ROOT")
    if not root or not Path(root).is_absolute() or "public" in Path(root).resolve().parts or not Path(root).is_dir():
        raise FinanceError("BLOBS_UNCONFIGURED", 503)
    if store.state() != "ACTIVE" or knowledge.state() != "ACTIVE":
        raise FinanceError("KNOWLEDGE_NOT_ACTIVE", 503)
    return store, knowledge, LocalBlobStore(Path(root))


@dataclass
class DocAccess:
    row: dict
    view: str


class EvidenceAccess:
    """Per-request, cached check that a document's evidence may be shown now."""

    def __init__(self, context: ContextStore, blobs: LocalBlobStore, registry: RightsRegistry, at: datetime):
        self.context, self.blobs, self.registry, self.at = context, blobs, registry, at
        self._docs: dict[str, DocAccess | None] = {}
        self._meta: dict[str, bool] = {}

    def _allowed(self, source, operation: Operation, field: str) -> bool:
        return decide(self.registry, source, operation, field, self.at).decision is Decision.ALLOW

    def metadata_ok(self, document_id: str) -> bool:
        """Derived metadata (an event's existence, its clocks) needs retain + display + derived-data rights, not the text."""
        if document_id not in self._meta:
            row = self.context.get(document_id)
            source = source_by_id(row["source_id"]) if row else None
            self._meta[document_id] = bool(row and source and row["state"] != "REVOKED" and self._allowed(source, Operation.RETAIN, META)
                                           and self._allowed(source, Operation.DISPLAY, META) and self._allowed(source, Operation.DERIVED_DATA, TEXT))
        return self._meta[document_id]

    def calculation_ok(self, document_id: str) -> bool:
        row = self.context.get(document_id)
        source = source_by_id(row["source_id"]) if row else None
        return bool(source and self._allowed(source, Operation.INTERNAL_CALCULATION, TEXT))

    def document(self, document_id: str) -> DocAccess | None:
        if document_id not in self._docs:
            self._docs[document_id] = self._load(document_id)
        return self._docs[document_id]

    def _load(self, document_id: str) -> DocAccess | None:
        if not self.metadata_ok(document_id):
            return None
        row = self.context.get(document_id)
        source = source_by_id(row["source_id"])
        due = parse_iso(row["retention_until"])
        if (row["text_state"] != "HELD" or (due is not None and due <= self.at) or not self._allowed(source, Operation.RETAIN, TEXT)
                or not self._allowed(source, Operation.DISPLAY, EXCERPT) or not row["content_hash"]):
            return None
        try:
            body = self.blobs.get(row["content_hash"])
            return None if body is None else DocAccess(row, evidence_view(body, row["mime"] or ""))
        except (BlobError, SpanError):
            return None

    def evidence(self, document_id: str, start: int | None, end: int | None, span_digest: str | None, view_digest: str | None) -> dict | None:
        access = self.document(document_id)
        if access is None or start is None or end is None or not span_digest or not view_digest:
            return None
        try:
            passage = validate_span(access.view, Span(start, end, span_digest, view_digest))
        except SpanError:
            return None
        row = access.row
        return {"document_id": document_id, "source_id": row["source_id"], "source_item_id": row["source_item_id"], "document_revision": row["revision_no"],
                "document_hash": row["content_hash"], "span_start": start, "span_end": end, "span_digest": span_digest, "passage": passage}


def _cursor(parts: list) -> str:
    return urlsafe_b64encode(json.dumps(parts).encode()).decode().rstrip("=")


def _read_cursor(cursor: str, arity: int) -> list:
    try:
        parts = json.loads(urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if not isinstance(parts, list) or len(parts) != arity or not all(isinstance(p, str) and len(p) <= 80 for p in parts):
            raise ValueError
        return parts
    except Exception as exc:
        raise FinanceError("INVALID_CURSOR") from exc


PRESENT = ("REPORTED", "DERIVED")


def _fact_view(row: dict, evidence: dict, latest_known: bool, withdrawn_at: datetime | None = None) -> dict:
    return {"revision_id": row["revision_id"], "fact_id": row["fact_id"], "revision_no": row["revision_no"], "issuer_id": row["issuer_id"], "concept": row["concept"],
            "concept_label": CONCEPTS[row["concept"]].label, "taxonomy_version": row["taxonomy_version"], "period_start": row["period_start"], "period_end": row["period_end"],
            "period_type": row["period_type"], "consolidation": row["consolidation"], "sector_class": row["sector_class"], "currency": row["currency"], "scale": row["scale"],
            "value_state": row["value_state"], "value_reported": row["value_reported"], "value_base": row["value_base"], "raw_label": row["raw_label"],
            "audit_status": row["audit_status"], "derivation": row["derivation"], "derivation_inputs": json.loads(row["derivation_json"]),
            "first_known_at": parse_iso(row["first_known_at"]), "filing_published_at": parse_iso(row["filing_published_at"]), "pit_eligible": bool(row["pit_eligible"]),
            "supersedes_revision_id": row["supersedes_revision_id"], "latest_known": latest_known, "withdrawn_at": withdrawn_at, "evidence": evidence}


def _utc(value: datetime | None, current: datetime, code: str) -> datetime:
    if value is None:
        return current
    if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(None):
        raise FinanceError(code)
    if value > current:
        raise FinanceError(code.replace("INVALID", "IN_FUTURE") if "INVALID" in code else code)
    return value


def _key(row: dict) -> tuple:
    return (row["issuer_id"], row["concept"], row["period_start"], row["period_end"], row["period_type"], row["consolidation"])


def _derivation_current(row: dict, index: dict[tuple, dict]) -> bool:
    """A derived figure is served only while every input it was computed from is still the latest known value of that input."""
    if row["derivation"] != "DERIVED":
        return True
    for concept, base in json.loads(row["derivation_json"]):
        other = index.get((row["issuer_id"], concept, row["period_start"], row["period_end"], row["period_type"], row["consolidation"]))
        if other is None or other["value_state"] not in PRESENT or other["value_base"] != base:
            return False
    return True


def facts(*, issuer_id: str | None, concept: str | None, period_end: date | None, consolidation: str | None, as_known_at: datetime | None, pit_only: bool,
          limit: int, cursor: str | None) -> dict:
    context, knowledge, blobs = configured()
    current = now()
    if not 1 <= limit <= MAX_LIMIT:
        raise FinanceError("INVALID_LIMIT")
    if concept is not None and concept not in CONCEPTS:
        raise FinanceError("UNKNOWN_CONCEPT")
    if consolidation is not None and consolidation not in ("CONSOLIDATED", "STANDALONE"):
        raise FinanceError("INVALID_CONSOLIDATION")
    at = _utc(as_known_at, current, "INVALID_AS_KNOWN_AT")
    last = _read_cursor(cursor, 3) if cursor else None
    access = EvidenceAccess(context, blobs, registry_provider(), current)
    with knowledge.engine.connect() as conn:
        rows = as_known_rows(conn, at=at, issuer_id=issuer_id, concept=concept, period_end=period_end.isoformat() if period_end else None, consolidation=consolidation, pit_only=pit_only)
        index = {_key(r): r for r in as_known_rows(conn, at=at, issuer_id=issuer_id)}
    rows = [r for r in rows if r["withheld_at"] is None]
    rows.sort(key=lambda r: (99999999 - int(r["period_end"].replace("-", "")), r["concept"], r["fact_id"]))
    visible, withheld = [], 0
    for row in rows:
        evidence = access.evidence(row["document_id"], row["span_start"], row["span_end"], row["span_digest"], row["view_digest"])
        if evidence is None or not _derivation_current(row, index) or (row["derivation"] == "DERIVED" and not access.calculation_ok(row["document_id"])):
            withheld += 1
        else:
            visible.append((row, evidence))
    keys = [(f"{99999999 - int(r['period_end'].replace('-', '')):08d}", r["concept"], r["fact_id"]) for r, _ in visible]
    start = next((i for i, k in enumerate(keys) if list(k) > last), len(keys)) if last else 0
    page = visible[start:start + limit]
    more = start + limit < len(visible)
    token = _cursor(list(keys[start + limit - 1])) if more and page else None
    return {"schema_version": API, "rights_mode": "SYNTHETIC_ONLY", "as_known_at": at, "generated_at": current, "taxonomy_version": TAXONOMY_VERSION, "total": len(visible),
            "withheld": withheld, "next_cursor": token, "facts": [_fact_view(r, e, True) for r, e in page]}


def fact_history(fact_id: str, *, as_known_at: datetime | None) -> dict:
    context, knowledge, blobs = configured()
    current = now()
    at = _utc(as_known_at, current, "INVALID_AS_KNOWN_AT")
    access = EvidenceAccess(context, blobs, registry_provider(), current)
    with knowledge.engine.connect() as conn:
        rows = [r for r in history(conn, fact_id) if parse_iso(r["first_known_at"]) <= at]
        withdrawn = {w["revision_id"]: parse_iso(w["withdrawn_at"]) for w in withdrawals_of(conn, fact_id) if parse_iso(w["withdrawn_at"]) <= at}
    if not rows:
        raise FinanceError("FACT_NOT_FOUND", 404)
    out, withheld = [], 0
    for index, row in enumerate(rows):
        evidence = (access.evidence(row["document_id"], row["span_start"], row["span_end"], row["span_digest"], row["view_digest"])
                    if row["withheld_at"] is None and (row["derivation"] != "DERIVED" or access.calculation_ok(row["document_id"])) else None)
        if evidence is None:
            withheld += 1
        else:
            out.append(_fact_view(row, evidence, index == len(rows) - 1 and row["revision_id"] not in withdrawn, withdrawn.get(row["revision_id"])))
    if not out:
        raise FinanceError("FACT_NOT_FOUND", 404)                        # a fact whose every revision is withheld is indistinguishable from one that never existed
    return {"schema_version": API, "rights_mode": "SYNTHETIC_ONLY", "fact_id": fact_id, "as_known_at": at, "generated_at": current, "withheld": withheld, "revisions": out}


def ratios(*, issuer_id: str, period_end: date, consolidation: str, as_known_at: datetime | None) -> dict:
    """Derived ratios computed from STORED facts known at ``as_known_at``, each with its inputs, its definition and a reason when it is not available."""
    context, knowledge, blobs = configured()
    current = now()
    if consolidation not in ("CONSOLIDATED", "STANDALONE"):
        raise FinanceError("INVALID_CONSOLIDATION")
    at = _utc(as_known_at, current, "INVALID_AS_KNOWN_AT")
    access = EvidenceAccess(context, blobs, registry_provider(), current)
    with knowledge.engine.connect() as conn:
        rows = [r for r in as_known_rows(conn, at=at, issuer_id=issuer_id, period_end=period_end.isoformat(), consolidation=consolidation) if r["withheld_at"] is None]
        index = {_key(r): r for r in as_known_rows(conn, at=at, issuer_id=issuer_id)}
    usable = [r for r in rows if r["value_state"] in PRESENT and _derivation_current(r, index)
              and access.calculation_ok(r["document_id"])
              and access.evidence(r["document_id"], r["span_start"], r["span_end"], r["span_digest"], r["view_digest"]) is not None]
    if not usable:
        raise FinanceError("NO_FACTS_FOR_PERIOD", 404)
    sector = SectorClass(usable[0]["sector_class"])
    by = {}
    for r in usable:
        by.setdefault((r["concept"], r["period_type"]), r)
    point = lambda concept: by.get((concept, "POINT"))
    annual = lambda concept: by.get((concept, "ANNUAL")) or next((r for (c, _), r in by.items() if c == concept), None)
    dec = lambda r: Decimal(r["value_base"]) if r is not None else None
    assets, liabilities, equity = point("total_assets"), point("total_liabilities"), point("total_equity")
    scale = Scale(next((r["scale"] for r in (assets, liabilities, equity) if r and r["scale"]), "UNITS"))
    balance_currencies = {r["currency"] for r in (assets, liabilities, equity) if r is not None}
    identity = ("UNSUPPORTED" if consolidation == "CONSOLIDATED" or len(balance_currencies) > 1 else
                ratio_math.balance_identity(dec(assets), dec(liabilities), dec(equity), tolerance=Decimal("0.5") * MULTIPLIER[scale]))
    def view(ratio_id: str, label: str, definition: str, measure: ratio_math.Measure, used: list[dict | None]) -> dict:
        refused = ratio_id in ("debt_to_equity", "roe", "roce") and identity == "VIOLATED"
        mixed_currency = len({r["currency"] for r in used if r is not None and r["currency"] is not None}) > 1
        value = None if refused or mixed_currency or measure.value is None else format(measure.value.quantize(Decimal("0.000001")), "f")
        return {"ratio_id": ratio_id, "label": label, "definition": definition, "value": value, "reason": "CURRENCY_MISMATCH" if mixed_currency else "BALANCE_IDENTITY_VIOLATED" if refused else (measure.reason if measure.value is None else None),
                "inputs": [{"concept": r["concept"], "revision_id": r["revision_id"], "period_type": r["period_type"], "value_base": r["value_base"]} for r in used if r is not None]}
    profit, ebit, borrowings, current_liabilities = annual("net_profit_attributable"), annual("ebit"), point("borrowings"), point("current_liabilities")
    out = [
        view("debt_to_equity", CONCEPTS["debt_to_equity"].label, CONCEPTS["debt_to_equity"].definition, ratio_math.debt_to_equity(dec(borrowings), dec(equity), sector), [borrowings, equity]),
        view("roe", CONCEPTS["roe"].label, CONCEPTS["roe"].definition, ratio_math.roe(dec(profit), dec(equity), sector, annual=bool(profit and profit["period_type"] == "ANNUAL")), [profit, equity]),
        view("roce", CONCEPTS["roce"].label, CONCEPTS["roce"].definition, ratio_math.roce(dec(ebit), dec(assets), dec(current_liabilities), sector, annual=bool(ebit and ebit["period_type"] == "ANNUAL")),
             [ebit, assets, current_liabilities]),
    ]
    return {"schema_version": API, "rights_mode": "SYNTHETIC_ONLY", "issuer_id": issuer_id, "period_end": period_end, "consolidation": consolidation, "sector_class": sector.value,
            "as_known_at": at, "generated_at": current, "balance_identity": identity, "ratios": out}


# ---- events ---------------------------------------------------------------------------------------------------
def _status_as_of(row: dict, as_of: datetime) -> str:
    """A later supersession or withdrawal is knowledge from the future: an as-of view still sees the record as it stood then."""
    changed = parse_iso(row.get("status_at"))
    return "ACTIVE" if row["status"] != "ACTIVE" and changed is not None and changed > as_of else row["status"]


def _served_claim_state(claim: dict, contradictors: list[dict], as_of: datetime) -> str:
    stored = claim["verification_state"]
    if _status_as_of(claim, as_of) == "WITHDRAWN":
        return Verification.WITHDRAWN.value
    if not contradictors:
        return stored
    if stored == Verification.CONFIRMED_FILING_FACT.value and not any(c["verification_state"] == Verification.CONFIRMED_FILING_FACT.value for c in contradictors):
        return stored                                   # a confirmed filing fact is not downgraded by an unverified report that disagrees; the link is still shown
    return Verification.CONTESTED.value


def _claims_of(conn, access: EvidenceAccess, event_id: str, as_of: datetime) -> list[dict]:
    """The claims of one event whose evidence may be shown now, with contradictions limited to claims that already existed, are still in force AND are themselves showable."""
    out = []
    for c in [dict(r) for r in conn.execute(select(K.claim).where(K.claim.c.event_id == event_id, K.claim.c.withheld_at.is_(None))).mappings()]:
        if parse_iso(c["first_known_at"]) > as_of:
            continue
        if c["relation"] == "NET_PROFIT_DIRECTION" and not access.calculation_ok(c["document_id"]):
            continue
        evidence = access.evidence(c["document_id"], c["span_start"], c["span_end"], c["span_digest"], c["view_digest"])
        if evidence is None:
            continue
        links = conn.execute(select(K.claim_link).where(K.claim_link.c.claim_id == c["claim_id"])).mappings().all()
        others = {o["claim_id"]: dict(o) for o in conn.execute(select(K.claim).where(K.claim.c.claim_id.in_({l["other_claim_id"] for l in links}))).mappings()} if links else {}
        known = {cid: o for cid, o in others.items() if parse_iso(o["first_known_at"]) <= as_of and o["withheld_at"] is None and _status_as_of(o, as_of) == "ACTIVE"
                 and (o["relation"] != "NET_PROFIT_DIRECTION" or access.calculation_ok(o["document_id"]))
                 and access.evidence(o["document_id"], o["span_start"], o["span_end"], o["span_digest"], o["view_digest"]) is not None}
        contra = [known[l["other_claim_id"]] for l in links if l["link_type"] == LinkType.CONTRADICTS.value and l["other_claim_id"] in known]
        corro = [l["other_claim_id"] for l in links if l["link_type"] == LinkType.CORROBORATES.value and l["other_claim_id"] in known]
        out.append({"claim_id": c["claim_id"], "event_id": c["event_id"], "subject": c["subject"], "relation": c["relation"], "object": c["object"], "unit": c["unit"],
                    "time_window": c["time_window"], "verification_state": _served_claim_state(c, contra, as_of), "status": _status_as_of(c, as_of), "supersedes_claim_id": c["supersedes_claim_id"],
                    "contradicted_by": sorted(o["claim_id"] for o in contra), "corroborated_by": sorted(corro), "first_known_at": parse_iso(c["first_known_at"]),
                    "extraction_method": c["extraction_method"], "evidence": evidence})
    return out


def _event_view(conn, access: EvidenceAccess, row: dict, groups: dict[str, list[dict]], as_of: datetime, contested: dict[str, bool]) -> dict:
    members = groups.get(row["cluster_id"]) or [row]
    primary = primary_member(members) or row
    claims = _claims_of(conn, access, row["event_id"], as_of)
    if row["cluster_id"] not in contested:                                   # contested is a property of the WHOLE cluster, not of the event asked about
        flag = False
        for member in members:
            flag = flag or any(c["contradicted_by"] for c in (claims if member["event_id"] == row["event_id"] else _claims_of(conn, access, member["event_id"], as_of)))
        contested[row["cluster_id"]] = flag
    shown = access.document(row["document_id"]) is not None                   # printed company names are text from the document: shown only where the passage may be
    entities = [{"mention": e["mention"] if shown and e["mention"] else (e["issuer_id"] or "withheld"), "status": e["status"], "issuer_id": e["issuer_id"],
                 "instrument_ids": json.loads(e["instrument_ids_json"]), "listing_ids": json.loads(e["listing_ids_json"]), "basis": e["basis"], "valid_at": parse_iso(e["valid_at"]),
                 "candidates": json.loads(e["candidates_json"]), "role": e["role"]}
                for e in conn.execute(select(K.entity_link).where(K.entity_link.c.owner_kind == "DOC", K.entity_link.c.owner_id == row["document_id"])).mappings()
                if parse_iso(e["valid_at"]) <= as_of]
    return {"event_id": row["event_id"], "event_type": row["event_type"], "taxonomy_version": row["taxonomy_version"], "status": _status_as_of(row, as_of),
            "issuer_ids": json.loads(row["issuer_ids_json"]), "occurred_date": row["occurred_date"], "effective_date": row["effective_date"],
            "published_at": parse_iso(row["published_at"]), "disseminated_at": parse_iso(row["disseminated_at"]), "retrieved_at": parse_iso(row["retrieved_at"]),
            "first_seen_at": parse_iso(row["first_seen_at"]), "available_at": parse_iso(row["available_at"]), "time_state": row["time_state"],
            "time_flags": json.loads(row["time_flags_json"]), "pit_eligible": bool(row["pit_eligible"]), "document_id": row["document_id"], "source_id": row["source_id"],
            "source_authority": row["source_authority"], "revision_no": row["revision_no"], "supersedes_event_id": row["supersedes_event_id"],
            "cluster": {"cluster_id": row["cluster_id"], "size": len(members), "primary_event_id": primary["event_id"], "contested": contested[row["cluster_id"]]},
            "entities": entities, "claims": claims}


def _visible_events(knowledge: K.KnowledgeStore, access: EvidenceAccess, at: datetime, event_type: str | None) -> tuple[list[dict], dict[str, list[dict]], int]:
    with knowledge.engine.connect() as conn:
        query = select(K.event).where(K.event.c.available_at <= iso(at))
        if event_type:
            query = query.where(K.event.c.event_type == event_type)
        rows = [dict(r) for r in conn.execute(query.order_by(K.event.c.available_at.desc(), K.event.c.event_id)).mappings()]
    visible, withheld = [], 0
    for row in rows:
        if row["withheld_at"] is not None or not access.metadata_ok(row["document_id"]):
            withheld += 1
        else:
            visible.append({**row, "status": _status_as_of(row, at)})
    groups: dict[str, list[dict]] = {}
    for row in visible:
        if row["status"] == "ACTIVE":
            groups.setdefault(row["cluster_id"], []).append(row)              # only members in force count toward the cluster
    return visible, groups, withheld


def events(*, issuer_id: str | None, event_type: str | None, as_of: datetime | None, primary_only: bool, limit: int, cursor: str | None) -> dict:
    context, knowledge, blobs = configured()
    current = now()
    if not 1 <= limit <= MAX_LIMIT:
        raise FinanceError("INVALID_LIMIT")
    from app.context.events import EventType
    if event_type is not None and event_type not in {t.value for t in EventType}:
        raise FinanceError("INVALID_EVENT_TYPE")
    at = _utc(as_of, current, "INVALID_AS_OF")
    last = _read_cursor(cursor, 2) if cursor else None
    access = EvidenceAccess(context, blobs, registry_provider(), current)
    visible, groups, withheld = _visible_events(knowledge, access, at, event_type)
    chosen = [r for r in visible if issuer_id is None or issuer_id in json.loads(r["issuer_ids_json"])]
    if primary_only:
        chosen = [r for r in chosen if (primary_member(groups.get(r["cluster_id"]) or [r]) or r)["event_id"] == r["event_id"]]
    keys = [(r["available_at"], r["event_id"]) for r in chosen]
    start = next((i for i, k in enumerate(keys) if (k[0] < last[0]) or (k[0] == last[0] and k[1] > last[1])), len(keys)) if last else 0
    page_rows = chosen[start:start + limit]
    token = _cursor(list(keys[start + limit - 1])) if start + limit < len(chosen) and page_rows else None
    views, contested = [], {}
    with knowledge.engine.connect() as conn:
        for row in page_rows:
            try:
                views.append(_event_view(conn, access, row, groups, at, contested))
            except (ValueError, KeyError, TypeError):                          # a corrupt row is withheld, not a server error
                withheld += 1
    counts = count_by_issuer([{"cluster_id": r["cluster_id"], "issuer_ids_json": r["issuer_ids_json"]} for r in chosen])
    return {"schema_version": API, "rights_mode": "SYNTHETIC_ONLY", "as_of": at, "generated_at": current, "taxonomy_version": EVENT_TAXONOMY, "total": len(chosen),
            "withheld": withheld, "cluster_total": len({r["cluster_id"] for r in chosen}), "issuer_event_counts": counts, "next_cursor": token, "events": views}


def event_detail(event_id: str) -> dict:
    context, knowledge, blobs = configured()
    current = now()
    access = EvidenceAccess(context, blobs, registry_provider(), current)
    visible, groups, _ = _visible_events(knowledge, access, current, None)
    row = next((r for r in visible if r["event_id"] == event_id), None)
    if row is None:
        raise FinanceError("EVENT_NOT_FOUND", 404)                       # withheld and absent look the same
    with knowledge.engine.connect() as conn:
        try:
            view = _event_view(conn, access, row, groups, current, {})
        except (ValueError, KeyError, TypeError) as exc:
            raise FinanceError("EVENT_NOT_FOUND", 404) from exc
    members = sorted((r["event_id"] for r in visible if r["cluster_id"] == row["cluster_id"]))   # only members this caller may see
    return {"schema_version": API, "rights_mode": "SYNTHETIC_ONLY", "generated_at": current, "event": view, "cluster_members": members}
