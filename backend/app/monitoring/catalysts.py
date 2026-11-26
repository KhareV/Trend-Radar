"""Source-aware catalyst calendar built ONLY from P11 event revisions that were published before they occurred (``OCCURRED_AFTER_AVAILABLE``).

A date is never inferred from an unrelated source and never invented: with no scheduled event there is no catalyst. The context vocabulary stores no time of
day or timezone, so every catalyst carries an exchange-local DATE, ``scheduled_at = null`` and explicit ``NOT_STATED`` timezone/time-of-day states.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.context import knowledge as K
from app.context.dedup import primary_member
from app.context.store import parse_iso
from app.finance import service as finance

EXCHANGE_ZONE = ZoneInfo("Asia/Kolkata")
CONFIDENCE_RANK = {"UNVERIFIED": 0, "ESTIMATED": 1, "CONFIRMED": 2}
NOTE = "A catalyst is a dated source statement, not a forecast of the outcome. Dates are exchange-local; no time of day or timezone is stated by the source."


def _local_day(at: datetime) -> date:
    return at.astimezone(EXCHANGE_ZONE).date()


def _category(access, row: dict) -> str | None:
    doc = access.document(row["document_id"]) or None
    base = access.context.get(row["document_id"])
    try:
        return (json.loads(base["context_json"]) or {}).get("announcement_category") if base else None
    except (ValueError, TypeError):
        return None


def build(*, at: datetime, issuer_ids: set[str] | None = None) -> tuple[list[dict], dict]:
    """(catalysts visible to the caller at ``at``, metadata). Rights are the P11 reader's: a withheld event is counted, never described."""
    context, knowledge, blobs = finance.configured()
    access = finance.EvidenceAccess(context, blobs, finance.registry_provider(), finance.now())
    visible, groups, withheld = finance._visible_events(knowledge, access, at, None)
    # An UNKNOWN-type event carries a date but no recognised meaning: it is not a calendar entry (nothing is invented about what it announces).
    flagged = [r for r in visible if "OCCURRED_AFTER_AVAILABLE" in json.loads(r["time_flags_json"]) and r["occurred_date"] and r["event_type"] != "UNKNOWN"]
    by_id = {r["event_id"]: r for r in flagged}
    successors = {r["supersedes_event_id"]: r for r in flagged if r["supersedes_event_id"] in by_id}
    heads = [r for r in flagged if r["event_id"] not in successors]
    claims_by_event: dict[str, list[str]] = {}
    with knowledge.engine.connect() as conn:
        for row in conn.execute(select(K.claim.c.claim_id, K.claim.c.event_id, K.claim.c.first_known_at)).mappings():
            if row["event_id"] and parse_iso(row["first_known_at"]) <= at:
                claims_by_event.setdefault(row["event_id"], []).append(row["claim_id"])
    clusters: dict[str, list[dict]] = {}
    for head in heads:
        clusters.setdefault(head["cluster_id"], []).append(head)
    today = _local_day(at)
    out = []
    for cluster_id, members in sorted(clusters.items()):
        live = [m for m in members if m["status"] == "ACTIVE"]
        primary = primary_member(live) if live else None
        head = primary or sorted(members, key=lambda m: (m["available_at"], m["event_id"]))[-1]
        issuers = json.loads(head["issuer_ids_json"])
        if issuer_ids is not None and not set(issuers) & issuer_ids:
            continue
        chain, cursor = [], head
        while cursor["supersedes_event_id"] in by_id:                        # ancestors, newest first
            cursor = by_id[cursor["supersedes_event_id"]]
            chain.append(cursor)
        root = chain[-1] if chain else head
        previous = chain[0] if chain else None
        category = _category(access, head)
        if head["status"] == "WITHDRAWN" or (not live and any(m["status"] == "WITHDRAWN" for m in members)):
            state, why = "CANCELLED", "SOURCE_WITHDRAWN"                  # a correction that no longer states the event is how the context layer represents cancellation
        elif head["status"] == "SUPERSEDED":
            state, why = "SUPERSEDED", "REPLACED_BY_A_REVISION_NOT_VISIBLE_HERE"
        elif previous is not None and previous["occurred_date"] != head["occurred_date"]:
            state, why = "RESCHEDULED", "SOURCE_REVISION_CHANGED_THE_DATE"
        elif head["source_authority"] < 3:
            state, why = "UNVERIFIED", "ONLY_UNOFFICIAL_REPORTS"
        elif category == "TENTATIVE":
            state, why = "ESTIMATED", "SOURCE_LABELS_THE_DATE_TENTATIVE"
        else:
            state, why = "CONFIRMED", "OFFICIAL_SOURCE_STATES_THE_DATE"
        scheduled = date.fromisoformat(head["occurred_date"])
        known_at = head["available_at"]
        if state == "CANCELLED":                                          # the cancellation became known when the withdrawing revision did, not when the date was first announced
            known_at = max([m["status_at"] for m in members if m["status"] == "WITHDRAWN" and m["status_at"]] + [head["status_at"] or head["available_at"]])
        confidence = {"CANCELLED": "NOT_APPLICABLE", "SUPERSEDED": "NOT_APPLICABLE", "UNVERIFIED": "UNVERIFIED", "ESTIMATED": "ESTIMATED"}.get(state, "CONFIRMED")
        if state == "RESCHEDULED":                                           # the revised date keeps the confidence of the source that revised it
            confidence = "CONFIRMED" if head["source_authority"] >= 3 and category != "TENTATIVE" else "ESTIMATED" if head["source_authority"] >= 3 else "UNVERIFIED"
        out.append({
            "catalyst_id": root["event_id"], "event_id": head["event_id"], "cluster_id": cluster_id, "event_type": head["event_type"], "issuer_ids": issuers,
            "scheduled_date": scheduled.isoformat(), "scheduled_at": None, "date_precision": "DATE", "timezone": "NOT_STATED", "time_of_day": "NOT_STATED",
            "market_session": "EXCHANGE_LOCAL_DATE", "date_confidence": confidence, "state": state, "state_reason": why,
            "lifecycle": "UPCOMING" if scheduled >= today else "DATE_PASSED", "days_until": (scheduled - today).days,
            "previous_date": previous["occurred_date"] if state == "RESCHEDULED" and previous else None, "revision_no": head["revision_no"],
            "supersedes_event_id": head["supersedes_event_id"], "corroborating_reports": max(0, len(live) - 1),
            "source": {"source_id": head["source_id"], "authority": head["source_authority"], "document_id": head["document_id"]},
            "source_claim_ids": sorted(claims_by_event.get(head["event_id"], [])), "published_at": head["published_at"], "available_at": known_at, "first_available_at": head["available_at"],
            "pit_eligible": False, "note": NOTE})
    out.sort(key=lambda c: (c["scheduled_date"], c["catalyst_id"]))
    return out, {"withheld": withheld, "as_of": at}


def meets(catalyst: dict, minimum: str) -> bool:
    return CONFIDENCE_RANK.get(catalyst["date_confidence"], -1) >= CONFIDENCE_RANK[minimum] and catalyst["state"] in ("CONFIRMED", "ESTIMATED", "RESCHEDULED")
