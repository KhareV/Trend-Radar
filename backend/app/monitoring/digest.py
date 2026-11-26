"""'What changed since last session': one deterministic, source-labelled list, never advice.

Every item says what changed, its source, when it became available and why it concerns the watchlist; verified facts, unverified reports, hypotheses and
technical observations are different classes and are never blended. A section whose provider is disabled, blocked or empty says so instead of vanishing.
"""
from __future__ import annotations

import json
from datetime import datetime

from app.context import service as context_service
from app.context.store import parse_iso
from app.finance import service as finance
from app.monitoring import catalysts as catalyst_calendar
from app.monitoring.store import digest as fingerprint, iso
from app.monitoring.technical import Observation, observe
from app.serving.service import ServingError, configured_store

DISCLOSURE = "Descriptive changes in published data. Not a recommendation, forecast or probability."
PAGES = 3


def _item(kind, evidence_class, subject, headline, what, source, available_at, relevance, key_parts, **extra) -> dict:
    return {"kind": kind, "evidence_class": evidence_class, "subject": subject, "headline": headline, "what_changed": what, "source": source, "available_at": available_at,
            "relevance": relevance, "dedupe_key": fingerprint([kind, subject, *key_parts]), **extra}


def _technical(obs: Observation, since: datetime, relevance: str) -> tuple[list[dict], list[dict]]:
    items, blocked = [], []
    if parse_iso(obs.published_at) <= since:
        return items, blocked
    src = {"scan_run_id": obs.scan_run_id, "baseline": obs.baseline, "session_date": obs.session_date, "method_version": obs.method_version}
    if obs.issuer_id is None:
        blocked.append({"subject": obs.listing_id, "reason": "IDENTITY_UNRESOLVED", "scope": "context"})
    if obs.state != "AVAILABLE" or obs.method_changed or not obs.in_baseline:
        why = "METHOD_CHANGED" if obs.method_changed else "LISTING_NOT_IN_BASELINE" if obs.state == "AVAILABLE" and not obs.in_baseline else (obs.reason or "NO_PRIOR_GENERATION")
        blocked.append({"subject": obs.listing_id, "reason": why, "scope": "technical"})
        return items, blocked
    degraded = {f for f, (b, a) in obs.factors.items() if "VALID" != a or "VALID" != b}
    if obs.score_now is not None and obs.score_before is not None and obs.score_now != obs.score_before and not degraded:
        items.append(_item("SCORE_CHANGE", "TECHNICAL_OBSERVATION", obs.listing_id, f"composite score {obs.score_before:g} to {obs.score_now:g} ({obs.score_now - obs.score_before:+g})",
                           {"before": obs.score_before, "now": obs.score_now}, src, obs.published_at, relevance, [obs.session_date, obs.method_version]))
    elif degraded:
        blocked.append({"subject": obs.listing_id, "reason": "FACTOR_NOT_VALID", "scope": "technical", "factors": sorted(degraded)})
    if not obs.cohort_changed and obs.rank_now is not None and obs.rank_before is not None and obs.rank_now != obs.rank_before:
        items.append(_item("RANK_CHANGE", "TECHNICAL_OBSERVATION", obs.listing_id, f"composite rank {obs.rank_before} to {obs.rank_now}", {"before": obs.rank_before, "now": obs.rank_now},
                           src, obs.published_at, relevance, [obs.session_date, obs.method_version]))
    elif obs.cohort_changed:
        blocked.append({"subject": obs.listing_id, "reason": "COHORT_CHANGED_RANKS_NOT_COMPARED", "scope": "technical"})
    for criterion, (before, after) in sorted(obs.rules.items()):
        items.append(_item("RULE_TRANSITION", "TECHNICAL_OBSERVATION", obs.listing_id, f"setup criterion {criterion}: {before} to {after}", {"criterion": criterion, "before": before, "after": after},
                           src, obs.published_at, relevance, [obs.session_date, criterion]))
    for factor, (before, after) in sorted(obs.factors.items()):
        items.append(_item("FACTOR_STATUS", "DATA_HEALTH", obs.listing_id, f"factor {factor} data status {before} to {after}", {"factor": factor, "before": before, "after": after},
                           src, obs.published_at, relevance, [obs.session_date, factor]))
    return items, blocked


def _pages(reader, field, **kwargs) -> tuple[list[dict], int, bool]:
    rows, cursor, withheld = [], None, 0
    for _ in range(PAGES):
        page = reader(**kwargs, limit=100, cursor=cursor)
        rows.extend(page[field])
        withheld = max(withheld, page["withheld"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    return rows, withheld, cursor is not None


def build(*, watchlists: list[dict], since: datetime, now: datetime, include_context: bool = True) -> dict:
    sections: dict[str, dict] = {}
    items: list[dict] = []
    blocked: list[dict] = []
    listings = sorted({l for w in watchlists for l in w["listing_ids"]})
    lists_of = {l: sorted(w["watchlist_id"] for w in watchlists if l in w["listing_ids"]) for l in listings}
    observations: dict[str, Observation] = {}
    try:
        store = configured_store()
        pin = store.pin()
        if pin.scan_run_id is None:
            raise ServingError("NO_DATA", 404)
        for listing in listings:
            try:
                observations[listing] = observe(store, listing, pin.scan_run_id, pin.manifest_digest)
            except ServingError as exc:
                blocked.append({"subject": listing, "reason": exc.code, "scope": "technical"})
        sections["technical"] = {"state": "AVAILABLE" if observations else "UNAVAILABLE", "reason": None if observations else "NO_LISTING_IN_GENERATION"}
    except ServingError as exc:
        sections["technical"] = {"state": "UNAVAILABLE", "reason": exc.code}
    for listing, obs in observations.items():
        got, stuck = _technical(obs, since, f"{listing} is on watchlist {', '.join(lists_of[listing])}.")
        items.extend(got)
        blocked.extend(stuck)
    issuers = {obs.issuer_id: [l for l, o in observations.items() if o.issuer_id == obs.issuer_id] for obs in observations.values() if obs.issuer_id}
    context_sections = ("events", "catalysts", "financials", "relationships")
    if not include_context:
        for name in context_sections:
            sections[name] = {"state": "NOT_REQUESTED", "reason": "CALLER_DISABLED_CONTEXT"}
    else:
        try:
            catalysts, meta = catalyst_calendar.build(at=now, issuer_ids=set(issuers))
            for c in catalysts:
                if parse_iso(c["available_at"]) <= since:
                    continue
                issuer = c["issuer_ids"][0] if c["issuer_ids"] else None
                relevance = f"issuer {issuer} ({', '.join(issuers.get(issuer, []))}) is on watchlist {', '.join(sorted({w for l in issuers.get(issuer, []) for w in lists_of[l]}))}."
                official = c["source"]["authority"] >= 3
                cls = "VERIFIED_FACT" if c["state"] in ("CONFIRMED", "RESCHEDULED") and c["date_confidence"] == "CONFIRMED" else "UNVERIFIED_REPORT" if c["state"] == "UNVERIFIED" else ("VERIFIED_FACT" if official else "UNVERIFIED_REPORT") if c["state"] == "CANCELLED" else "ESTIMATE"
                items.append(_item("CATALYST", cls, issuer or "unknown", f"{c['event_type'].replace('_', ' ').lower()} catalyst {c['state'].lower()}: {c['scheduled_date']}"
                                   + (f" (was {c['previous_date']})" if c["previous_date"] else ""), {"state": c["state"], "scheduled_date": c["scheduled_date"], "previous_date": c["previous_date"],
                                                                                                  "date_confidence": c["date_confidence"], "timezone": c["timezone"]},
                                   {"source_id": c["source"]["source_id"], "document_id": c["source"]["document_id"], "event_id": c["event_id"]}, c["available_at"], relevance,
                                   [c["catalyst_id"], c["state"], c["scheduled_date"]]))
            sections["catalysts"] = {"state": "AVAILABLE" if catalysts else "EMPTY", "reason": None if catalysts else "NO_SCHEDULED_EVENTS_VISIBLE", "withheld": meta["withheld"]}
            seen_clusters: set[str] = set()
            event_total = withheld_total = 0
            for issuer, ls in sorted(issuers.items()):
                events, withheld, truncated = _pages(finance.events, "events", issuer_id=issuer, event_type=None, as_of=now, primary_only=True)
                withheld_total += withheld
                for event in events:
                    cluster = event["cluster"]["cluster_id"]
                    if cluster in seen_clusters or event["available_at"] <= since:
                        continue
                    if "OCCURRED_AFTER_AVAILABLE" in event["time_flags"] or event["event_type"] == "UNKNOWN":
                        continue                                          # scheduled events are catalysts, already listed; an unrecognised event says nothing to report
                    seen_clusters.add(cluster)
                    event_total += 1
                    verified = event["source_authority"] >= 3 and event["pit_eligible"] and event["status"] == "ACTIVE"
                    cls = "VERIFIED_FACT" if verified else "UNVERIFIED_REPORT"
                    if event["status"] != "ACTIVE":
                        cls = "RETRACTION" if event["status"] == "WITHDRAWN" else "REVISION"
                    relevance = f"issuer {issuer} ({', '.join(ls)}) is on watchlist {', '.join(sorted({w for l in ls for w in lists_of[l]}))}."
                    contested = event["cluster"]["contested"]
                    items.append(_item("EVENT", cls, issuer, f"{event['event_type'].replace('_', ' ').lower()} event "
                                       + ("available" if event["status"] == "ACTIVE" else event["status"].lower()) + (" (contradicting claims exist)" if contested else ""),
                                       {"event_type": event["event_type"], "occurred_date": event["occurred_date"], "reports_in_cluster": event["cluster"]["size"], "contested": contested,
                                        "status": event["status"]},
                                       {"source_id": event["source_id"], "document_id": event["document_id"], "event_id": event["event_id"], "authority": event["source_authority"]},
                                       iso(event["available_at"]), relevance, [cluster, event["revision_no"], event["status"]], contested=contested))
            sections["events"] = {"state": "AVAILABLE" if event_total else "EMPTY", "reason": None if event_total else "NO_NEW_EVENTS_VISIBLE", "withheld": withheld_total}
            fact_total = fact_withheld = 0
            for issuer, ls in sorted(issuers.items()):
                facts, withheld, _ = _pages(finance.facts, "facts", issuer_id=issuer, concept=None, period_end=None, consolidation=None, as_known_at=now, pit_only=True)
                fact_withheld += withheld
                for fact in facts:
                    if fact["first_known_at"] <= since:
                        continue
                    fact_total += 1
                    restated = fact["revision_no"] > 1
                    items.append(_item("FINANCIAL_FACT", "VERIFIED_FACT", issuer, f"{fact['concept_label']} for period ending {fact['period_end']} "
                                       + ("restated" if restated else "newly available") + f": {fact['value_reported'] if fact['value_state'] == 'REPORTED' else fact['value_state'].lower()}",
                                       {"concept": fact["concept"], "period_end": fact["period_end"], "revision_no": fact["revision_no"], "consolidation": fact["consolidation"],
                                        "value_state": fact["value_state"], "audit_status": fact["audit_status"]},
                                       {"document_id": fact["evidence"]["document_id"], "source_id": fact["evidence"]["source_id"], "revision_id": fact["revision_id"]}, iso(fact["first_known_at"]),
                                       f"issuer {issuer} ({', '.join(ls)}) is on a watchlist.", [fact["fact_id"], fact["revision_no"]]))
            sections["financials"] = {"state": "AVAILABLE" if fact_total else "EMPTY", "reason": None if fact_total else "NO_NEW_FACT_REVISIONS_VISIBLE", "withheld": fact_withheld}
        except (finance.FinanceError, context_service.ContextError) as exc:
            for name in ("events", "catalysts", "financials"):
                sections.setdefault(name, {"state": "UNAVAILABLE", "reason": exc.code})
        sections.update(_relationships(issuers, since, now, lists_of, items))
    unique, seen = [], set()
    for item in sorted(items, key=lambda i: (parse_iso(str(i["available_at"])), i["dedupe_key"]), reverse=True):
        if item["dedupe_key"] not in seen:                                  # syndication, repeat retrieval and identical observations collapse to one item
            seen.add(item["dedupe_key"])
            unique.append(item)
    classes: dict[str, int] = {}
    for item in unique:
        classes[item["evidence_class"]] = classes.get(item["evidence_class"], 0) + 1
    return {"schema_version": "P14_V1", "since": iso(since), "generated_at": iso(now), "items": unique, "classes": classes, "sections": sections, "blocked": blocked,
            "disclosure": DISCLOSURE, "state": "CHANGES" if unique else "NO_CHANGES"}


def _relationships(issuers: dict, since: datetime, now: datetime, lists_of: dict, items: list[dict]) -> dict:
    from app.context import relationship_service as rel
    seen, error = 0, None
    try:
        for issuer, ls in sorted(issuers.items()):
            body = rel.explore(entity_id=f"issuer:{issuer}", max_hops=1, max_nodes=30)
            for edge in body["edges"]:
                available = parse_iso(str(edge["available_at"]))      # the relationship service serialises instants as ISO text (R-P21-14: a str/datetime comparison made every context digest a 503)
                if available <= since:
                    continue
                seen += 1
                verified = edge["relationship_class"] == "VERIFIED_ISSUER" and edge["verification_state"] == "CONFIRMED_FILING_FACT" and not edge["conflict_withheld"] and not edge["conflicts_with"]
                cls = "VERIFIED_FACT" if verified else "CONTESTED" if edge["relationship_class"] == "VERIFIED_ISSUER" else "HYPOTHESIS"
                items.append(_item("RELATIONSHIP", cls, issuer, f"{edge['type'].replace('_', ' ').lower()} relationship {edge['from_entity']} to {edge['to_entity']} "
                                   + ("sourced" if verified else "contested" if cls == "CONTESTED" else "is a general sector hypothesis, not a company exposure"),
                                   {"edge_id": edge["edge_id"], "revision_no": edge["revision_no"], "class": edge["relationship_class"], "magnitude": "UNESTIMATED"},
                                   {"edge_id": edge["edge_id"], "claims": edge["source_claim_ids"]}, iso(available), f"issuer {issuer} ({', '.join(ls)}) is on a watchlist.",
                                   [edge["edge_id"], edge["revision_no"]]))
    except (rel.RelationshipError, finance.FinanceError, context_service.ContextError, ValueError, TypeError, RuntimeError) as exc:
        error = getattr(exc, "code", "RELATIONSHIPS_UNAVAILABLE")
    return {"relationships": {"state": "UNAVAILABLE", "reason": error} if error else {"state": "AVAILABLE" if seen else "EMPTY", "reason": None if seen else "NO_NEW_RELATIONSHIPS_VISIBLE"}}
