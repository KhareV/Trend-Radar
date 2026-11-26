"""Bounded P12 composition over canonical P09/P11 readers, with current rights rechecks."""
import json
from datetime import datetime
from app.context.quarantine import check_url
from app.context.sources import source_by_id
from app.analytics.stock_evidence import evidence
from app.analytics.evidence_contracts import StockEvidenceEnvelope
from app.finance import service as finance
from app.serving.service import configured_store, ServingError
from app.research.metrics import derive
from app.finance.evidence import digest as view_digest

MAX_PAGES = 10


def _collect(reader, field, **kwargs):
    result, cursor, withheld = [], None, 0
    for _ in range(MAX_PAGES):
        page = reader(**kwargs, limit=100, cursor=cursor)
        result.extend(page[field])
        withheld = max(withheld, page["withheld"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    return result, {"state": "PARTIAL" if cursor or withheld else "AVAILABLE" if result else "UNAVAILABLE", "visible": len(result),
                    "withheld": withheld, "truncated": cursor is not None, "reason": "BOUNDED_RESULT" if cursor else "WITHHELD_INPUTS" if withheld else None if result else "NO_VISIBLE_RECORDS"}


def _context(issuer_id, scope, at):
    facts, fc = _collect(finance.facts, "facts", issuer_id=issuer_id, concept=None, period_end=None, consolidation=scope, as_known_at=at, pit_only=True)
    events, ec = _collect(finance.events, "events", issuer_id=issuer_id, event_type=None, as_of=at, primary_only=False)
    for event in events:
        event["claims"] = [claim for claim in event["claims"] if claim["first_known_at"] <= at and claim["subject"] == issuer_id]
    return facts, events, fc, ec


def research(*, issuer_id: str, listing_id: str, scan_run_id: str, manifest_sha256: str,
             as_known_at: datetime | None, consolidation: str, compare_run_id: str | None = None, compare_manifest_sha256: str | None = None):
    current = finance.now()
    at = finance._utc(as_known_at, current, "INVALID_AS_KNOWN_AT")
    if consolidation not in ("CONSOLIDATED", "STANDALONE"):
        raise finance.FinanceError("INVALID_CONSOLIDATION")
    technical = StockEvidenceEnvelope.model_validate(evidence(configured_store(), listing_id, scan_run_id, manifest_sha256, compare_run_id, compare_manifest_sha256)).model_dump()
    if as_known_at is None:
        at = technical["published_at"]
    ident = technical["data"]["identity"]
    if ident["issuer_id"] != issuer_id or not ident["instrument_id"]:
        raise finance.FinanceError("ISSUER_LISTING_IDENTITY_MISMATCH", 422)
    if technical["published_at"] > at:
        raise finance.FinanceError("GENERATION_NOT_KNOWN_AT_CUTOFF", 422)
    baseline_pin = technical["data"]["transitions"].get("baseline")
    if baseline_pin is not None:
        baseline = StockEvidenceEnvelope.model_validate(evidence(configured_store(), listing_id,
            baseline_pin["scan_run_id"], baseline_pin["manifest_sha256"])).model_dump()
        if baseline["published_at"] > at:
            raise finance.FinanceError("BASELINE_NOT_KNOWN_AT_CUTOFF", 422)
        if baseline["data"]["identity"]["issuer_id"] != issuer_id or baseline["data"]["identity"]["instrument_id"] != ident["instrument_id"]:
            raise finance.FinanceError("BASELINE_IDENTITY_MISMATCH", 422)
    facts, events, fc, ec = _context(issuer_id, consolidation, at)
    context, _, blobs = finance.configured()
    access = finance.EvidenceAccess(context, blobs, finance.registry_provider(), current)
    # Entity mention strings are document text even when an event has no claim.
    # Remember the document vintage that justified each visible mention.
    entity_mentions = {}
    for event in events:
        entity_mentions.setdefault(event["document_id"], set()).update(
            entity["mention"] for entity in event["entities"]
            if entity["mention"] not in (entity.get("issuer_id"), "withheld"))
    entity_docs = {doc for doc, mentions in entity_mentions.items() if mentions}
    entity_hashes = {doc: (context.get(doc) or {}).get("content_hash") for doc in entity_docs}
    docs = {f["evidence"]["document_id"] for f in facts}
    computed_claim_docs = {claim["evidence"]["document_id"] for event in events for claim in event["claims"]
                           if claim["relation"] == "NET_PROFIT_DIRECTION"}
    calculation_inputs = docs | computed_claim_docs
    calculation_docs = {doc for doc in calculation_inputs if access.calculation_ok(doc)}
    metrics = derive(facts, calculation_docs)
    why, supporting, contradicting = [], [], []
    for event in sorted(events, key=lambda e: (e["available_at"], e["event_id"])):
        if not event["pit_eligible"]:
            continue
        for claim in event["claims"]:
            item = {"kind": "VERIFIED_EVENT", "description": f"{event['event_type']}: {claim['relation']}",
                    "source_refs": [event["event_id"], claim["claim_id"], claim["evidence"]["document_id"]],
                    "available_at": max(event["available_at"], claim["first_known_at"]), "verification_state": claim["verification_state"], "quant_method_id": None}
            if event["status"] == "ACTIVE" and claim["status"] == "ACTIVE" and claim["verification_state"] == "CONFIRMED_FILING_FACT" and not claim["contradicted_by"]:
                why.append(item)
            elif event["status"] != "ACTIVE" or claim["status"] != "ACTIVE" or claim["verification_state"] in ("CONTESTED", "WITHDRAWN") or claim["contradicted_by"]:
                contradicting.append({**item, "kind": "COUNTEREVIDENCE"})
            else:
                why.append({**item, "kind": "UNVERIFIED_CLAIM"})
    moves = technical["data"]["transitions"]
    if moves["state"] == "AVAILABLE" and moves["comparable"]:
        for change in moves["factor_changes"]:
            if change["change"] is not None and change["change"] != 0:
                item = {"kind": "TECHNICAL_OBSERVATION", "description": f"{change['factor_id']} score changed by {change['change']} points between the pinned generations.",
                        "source_refs": [scan_run_id, baseline_pin["scan_run_id"]], "available_at": technical["published_at"], "verification_state": "OBSERVED_QUANTITATIVE_FACT", "quant_method_id": technical["method_version"]}
                why.append(item)
                (supporting if change["change"] > 0 else contradicting).append(item)
    # Re-read without cached rights decisions. Any concurrent rights/revision change fails closed.
    final_facts, final_events, final_fc, final_ec = _context(issuer_id, consolidation, at)
    final_context, _, final_blobs = finance.configured()
    final_access = finance.EvidenceAccess(final_context, final_blobs, finance.registry_provider(), finance.now())
    passage_docs = docs | {
        claim["evidence"]["document_id"] for event in events for claim in event["claims"]
    }
    event_docs = {event["document_id"] for event in events}
    # The second reader can see one rights snapshot while this final access sees a
    # newer one. Every passage and event clock must still be displayable now.
    passages = [f["evidence"] for f in facts] + [claim["evidence"] for event in events for claim in event["claims"]]
    def passage_still_valid(served):
        final_doc = final_access.document(served["document_id"])
        if final_doc is None:
            return False
        final_span = final_access.evidence(served["document_id"], served["span_start"], served["span_end"],
                                          served["span_digest"], view_digest(final_doc.view))
        return final_span == served
    def entity_mentions_still_valid(doc):
        final_doc = final_access.document(doc)
        if final_doc is None or final_doc.row["content_hash"] != entity_hashes[doc]:
            return False
        # P11 derives declared mentions from P10 document references and
        # printed mentions from the body. A served mention must still be
        # supported by either current rights-cleared source, including after a
        # document vintage changes between the two P11 reads.
        compact_view = "".join(final_doc.view.split())
        declared = {ref["ref_value"] if ref["ref_kind"] == "COMPANY_NAME" else f'{ref["ref_kind"]}:{ref["ref_value"]}'
                    for ref in json.loads(final_doc.row["issuer_links_json"])}
        return all(mention in declared or "".join(mention.split()) in compact_view for mention in entity_mentions[doc])
    access_changed = (any(not final_access.metadata_ok(doc) for doc in event_docs)
                      or any(not passage_still_valid(served) for served in passages)
                      or any(not entity_mentions_still_valid(doc) for doc in entity_docs))
    if ((facts, events, fc, ec) != (final_facts, final_events, final_fc, final_ec)
            or calculation_docs != {doc for doc in calculation_inputs if final_access.calculation_ok(doc)}
            or access_changed):
        raise finance.FinanceError("RESEARCH_CHANGED_RETRY", 503)
    final_technical = StockEvidenceEnvelope.model_validate(evidence(configured_store(), listing_id, scan_run_id, manifest_sha256,
                                                                    compare_run_id, compare_manifest_sha256)).model_dump()
    if final_technical != technical:
        raise finance.FinanceError("RESEARCH_CHANGED_RETRY", 503)
    source_links = {}
    for event in events:
        row = final_context.get(event["document_id"])
        source = source_by_id(row["source_id"]) if row else None
        url = row.get("source_url") if row else None
        # Reuse P10's URL policy, without resolving/fetching hosts during a read.
        problems = check_url(url, source.allowed_hosts, lambda host: []) if source and url else ["NO_URL"]
        source_links[event["event_id"]] = url if final_access.metadata_ok(event["document_id"]) and set(problems) <= {"URL_UNRESOLVABLE"} else None
    missing = {"state": "NOT_CONNECTED", "visible": 0, "withheld": 0, "truncated": False, "reason": "NO_STRUCTURED_SOURCE_BACKED_RECORDS"}
    return {"schema_version": "P12_V1", "rights_mode": "SYNTHETIC_ONLY", "issuer_id": issuer_id, "listing_id": listing_id,
            "instrument_id": ident["instrument_id"], "as_known_at": at, "generated_at": current, "consolidation": consolidation,
            "technical": technical, "facts": facts, "events": events, "source_links": source_links, "derived_metrics": metrics,
            "why_now": sorted(why, key=lambda i: i["available_at"], reverse=True), "supporting": supporting, "contradicting": contradicting,
            "coverage": {"financials": fc, "events": ec, "governance": missing, "ownership": missing,
                         "technical": {"state": "AVAILABLE", "visible": 1, "withheld": 0, "truncated": False, "reason": None}},
            "limitations": ["Synthetic fixtures only; no licensed real source is connected.",
                            "Event and price observations around the same period do not establish causation.",
                            "An explicit context cutoff after generation publication may include later-known events; those events do not explain earlier price moves.",
                            "Supporting and contradicting evidence are descriptive; these panels are not trade recommendations.",
                            "Valuation requires compatible source-backed shares, cash and raw prices; none are inferred.",
                            "Operating profit is not inferred from EBIT. ROE and ROCE use closing balances and annual periods only.",
                            "Prior source vintages are available only where retained in the P11 revision history.",
                            "Context is private and no-store; public/offline snapshots do not include this research view."]}
