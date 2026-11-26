"""Revision bookkeeping and point-in-time ("as known") reconstruction for financial facts.

* A figure never overwrites an earlier one. A document that states the same fact differently adds revision n+1 linked to n; one that
  repeats it adds only a corroborating source row.
* ``as_known(t)`` returns, per fact, the latest revision whose ``first_known_at`` is not after ``t``. A later restatement of the same quarter is
  invisible to an earlier ``t`` even though it describes the same period.
* ``first_known_at`` is the document's availability to THIS system (P10 ``available_at``); the filing's own publication time is stored apart.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from sqlalchemy import and_, select
from sqlalchemy.engine import Connection

from app.context import knowledge as K
from app.context.store import document as source_document
from app.context.store import iso
from app.finance.facts import fact_id, revision_id
from app.finance.statements import FactCandidate
from app.data.identity import require_utc
from app.finance.taxonomy import LABEL_MAP_VERSION, TAXONOMY_VERSION, SectorClass


AUDIT_RANK = {"NOT_STATED": 0, "UNAUDITED": 1, "LIMITED_REVIEW": 2, "AUDITED": 3}
PRESENT = ("REPORTED", "DERIVED")


@dataclass(frozen=True)
class Outcome:
    kind: str                       # NEW_FACT | NEW_REVISION | CORROBORATION | NOTE | OUT_OF_ORDER | UNCHANGED
    revision_id: str


def _same_value(row: dict, cand: FactCandidate) -> bool:
    return (row["value_state"] == cand.value_state and row["value_base"] == cand.value_base and row["currency"] == cand.currency and row["derivation"] == cand.derivation)


def _decide(latest: dict | None, cand: FactCandidate, first_known_at: datetime, withdrawn: bool = False) -> str:
    if latest is None:
        return "NEW"
    if iso(first_known_at) < latest["first_known_at"]:
        return "OUT_OF_ORDER"                  # this document became available BEFORE a revision already stored: it cannot be placed after it
    if withdrawn and cand.value_state in PRESENT:
        return "REVISION"                      # a reinstated figure is new knowledge even when its amount matches the withdrawn vintage
    if cand.value_state in ("NOT_REPORTED", "NOT_APPLICABLE") and latest["value_state"] in PRESENT:
        return "NOTE"                          # a dash says "not presented in this document", not "retracted"; a retraction is a correction that drops the row
    if _same_value(latest, cand):
        return "REVISION" if AUDIT_RANK[cand.audit_status] > AUDIT_RANK[latest["audit_status"]] else "CORROBORATE"      # a stronger audit status is news; a weaker one is not
    return "REVISION"


def record_revision(conn: Connection, store: K.KnowledgeStore, cand: FactCandidate, *, issuer_id: str, sector: SectorClass, document: dict,
                    first_known_at: datetime, filing_published_at: datetime | None, pit_eligible: bool, now: datetime, view_digest: str | None) -> Outcome:
    fid = fact_id(issuer_id, cand.concept, cand.period, cand.consolidation)
    latest = store.latest_revision(conn, fid)
    span = cand.span
    withdrawn = bool(latest and conn.execute(select(K.fact_withdrawal.c.fact_id).where(
        K.fact_withdrawal.c.fact_id == fid, K.fact_withdrawal.c.withdrawn_at >= latest["first_known_at"],
        K.fact_withdrawal.c.withdrawn_at <= iso(first_known_at)).limit(1)).first())
    decision = _decide(latest, cand, first_known_at, withdrawn)
    if decision in ("CORROBORATE", "NOTE", "OUT_OF_ORDER"):
        if latest["document_id"] == document["document_id"]:
            return Outcome("UNCHANGED", latest["revision_id"])
        store.insert(conn, K.fact_source, {"revision_id": latest["revision_id"], "document_id": document["document_id"], "document_hash": document["content_hash"],
                                           "span_start": span.start if span else None, "span_end": span.end if span else None,
                                           "span_digest": span.span_digest if span else None, "observed_at": iso(now)})
        return Outcome({"CORROBORATE": "CORROBORATION", "NOTE": "NOTE", "OUT_OF_ORDER": "OUT_OF_ORDER"}[decision], latest["revision_id"])
    number = 1 if latest is None else latest["revision_no"] + 1
    rid = revision_id(fid, number)
    store.insert(conn, K.fact, {
        "revision_id": rid, "fact_id": fid, "revision_no": number, "issuer_id": issuer_id, "concept": cand.concept, "taxonomy_version": TAXONOMY_VERSION,
        "label_map_version": LABEL_MAP_VERSION, "period_start": cand.period.start.isoformat(), "period_end": cand.period.end.isoformat(), "period_type": cand.period.period_type.value,
        "consolidation": cand.consolidation, "sector_class": sector.value, "currency": cand.currency, "scale": cand.scale.value if cand.scale else None, "value_state": cand.value_state,
        "value_reported": cand.value_reported, "value_base": cand.value_base, "raw_label": cand.raw_label, "audit_status": cand.audit_status, "derivation": cand.derivation,
        "derivation_json": K.KnowledgeStore.dumps([list(item) for item in cand.derivation_inputs]), "extraction_method": "STATEMENT_FIXTURE_PARSER_V1",
        "document_id": document["document_id"], "source_item_id": document["source_item_id"], "source_id": document["source_id"], "document_revision": document["revision_no"],
        "document_hash": document["content_hash"], "span_start": span.start if span else None, "span_end": span.end if span else None,
        "span_digest": span.span_digest if span else None, "view_digest": view_digest, "filing_published_at": iso(filing_published_at), "first_known_at": iso(first_known_at),
        "pit_eligible": 1 if pit_eligible else 0, "supersedes_revision_id": latest["revision_id"] if latest else None, "created_at": iso(now)})
    return Outcome("NEW_FACT" if latest is None else "NEW_REVISION", rid)


def withdraw_dropped(conn: Connection, store: K.KnowledgeStore, *, prior_document_id: str, document_id: str, kept_fact_ids: set[str], at: datetime) -> int:
    """A corrected document that no longer states a figure retracts it. The revision stays (history is never rewritten); a withdrawal row says from when it is no longer in force."""
    count = 0
    prior: dict[str, dict] = {}
    ancestor, visited = prior_document_id, set()
    while ancestor and ancestor not in visited:
        visited.add(ancestor)
        for row in conn.execute(select(K.fact).where(K.fact.c.document_id == ancestor)).mappings():
            prior[row["revision_id"]] = dict(row)
        for row in conn.execute(select(K.fact).join(K.fact_source, K.fact.c.revision_id == K.fact_source.c.revision_id)
                                .where(K.fact_source.c.document_id == ancestor)).mappings():
            prior[row["revision_id"]] = dict(row)
        ancestor = conn.execute(select(source_document.c.revision_of).where(source_document.c.document_id == ancestor)).scalar_one_or_none()
    for row in prior.values():
        if row["fact_id"] in kept_fact_ids:
            continue
        latest = store.latest_revision(conn, row["fact_id"])
        if latest is not None and latest["revision_id"] == row["revision_id"]:
            count += store.insert(conn, K.fact_withdrawal, {"fact_id": row["fact_id"], "revision_id": row["revision_id"], "document_id": document_id, "withdrawn_at": iso(at)})
    return count


def as_known_rows(conn: Connection, *, at: datetime, issuer_id: str | None = None, concept: str | None = None, period_end: str | None = None,
                  consolidation: str | None = None, pit_only: bool = False) -> list[dict]:
    """The latest revision of each matching fact that was known by ``at`` and not withdrawn by then. Later vintages of the same period are excluded."""
    require_utc(at)
    clauses = [K.fact.c.first_known_at <= iso(at)]
    for column, value in (("issuer_id", issuer_id), ("concept", concept), ("period_end", period_end), ("consolidation", consolidation)):
        if value is not None:
            clauses.append(K.fact.c[column] == value)
    rows = [dict(r) for r in conn.execute(select(K.fact).where(and_(*clauses)).order_by(K.fact.c.fact_id, K.fact.c.first_known_at, K.fact.c.revision_no)).mappings()]
    latest: dict[str, dict] = {}
    for row in rows:
        latest[row["fact_id"]] = row                      # ordered ascending: the last one per fact wins
    chosen = list(latest.values())
    if chosen:
        withdrawals: dict[str, str] = {}
        for fid, when in conn.execute(select(K.fact_withdrawal.c.fact_id, K.fact_withdrawal.c.withdrawn_at).where(K.fact_withdrawal.c.fact_id.in_(list(latest)), K.fact_withdrawal.c.withdrawn_at <= iso(at))):
            withdrawals[fid] = max(when, withdrawals.get(fid, ""))
        chosen = [row for row in chosen if row["fact_id"] not in withdrawals or withdrawals[row["fact_id"]] < row["first_known_at"]]
    # PIT eligibility is judged on the revision actually in force at ``at``; an older, eligible vintage is never substituted for an ineligible newer one.
    return [row for row in chosen if row["pit_eligible"] == 1] if pit_only else chosen


def history(conn: Connection, fid: str) -> list[dict]:
    return [dict(r) for r in conn.execute(select(K.fact).where(K.fact.c.fact_id == fid).order_by(K.fact.c.first_known_at, K.fact.c.revision_no)).mappings()]


def withdrawals_of(conn: Connection, fid: str) -> list[dict]:
    return [dict(r) for r in conn.execute(select(K.fact_withdrawal).where(K.fact_withdrawal.c.fact_id == fid).order_by(K.fact_withdrawal.c.withdrawn_at)).mappings()]
