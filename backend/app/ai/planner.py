"""Deterministic rule planner: a question + context become an inspectable, typed, bounded, PINNED plan. No model is consulted.

Only allow-listed tools can appear; arguments are explicit and typed; source and note text never influence a tool argument (only identifiers that resolve
against the pinned published generation can). Identities that do not resolve stay unresolved: a ticker is never guessed. The plan is compiled and pinned
HERE, on the server; execution accepts only the opaque session/plan identifiers.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select

from app.ai import budget, policy, tools
from app.ai.contracts import (OPTIONAL_TOOLS, PLANNER_VERSION, CapabilityRef, Eligibility, PlanPins, PlanPreferences, ResearchPlan, ResearchRequest, ResolvedIdentity,
                              RightRequirement, StepLimits)
from app.ai.contracts import (AlertsArgs, AlertsStep, CoverageArgs, CoverageStep, EventEvidenceStep, IssuerFinancialsStep, IssuerScopedArgs, PublicSourcesArgs, PublicSourcesStep,
                              RelationshipsArgs, RelationshipsStep, SearchScreenArgs, SearchScreenStep, StockEvidenceArgs, StockEvidenceStep, StoredResearchArgs, StoredResearchStep,
                              EventStudyStep)
from app.finance import service as finance
from app.scans.generations import GenerationPin, publications
from app.screening.ast import Screen
from app.serving.service import ServingError, configured_store as generation_store, verified

_TOKEN = re.compile(r"(?<![A-Za-z0-9_:&.\-])([A-Z][A-Z0-9&\-]{1,19}|[A-Z]{2,10}:[A-Z0-9&.\-]{1,30})(?![A-Za-z0-9_:&\-])")
_EXPERIMENT = re.compile(r"\bexp_[0-9a-f]{24}\b")
_THRESHOLD = re.compile(r"(?i)\b(?:composite(?:[_ ]score)?|score)\s+(?:above|over|at least|>=|greater than)\s+(\d+(?:\.\d+)?)\b")
_RIGHT_FIELD = {"retain": "text", "display": "excerpt", "internal_calculation": "text", "derived_data": "text", "historical_research": "metadata", "third_party_ai": "text"}
MAX_ISSUER_SCOPED = 2


class PlanError(ValueError):
    def __init__(self, code: str, status: int = 422):
        super().__init__(code)
        self.code, self.status = code, status


@dataclass
class Compiled:
    plan: ResearchPlan
    pins: PlanPins
    cutoff: datetime
    plan_hash: str
    notes_received: bool


def data_now() -> datetime:
    """The data-plane clock used by the accepted P11/P12 readers; the future-cutoff rule is evaluated against it."""
    return finance.now()


def resolve_cutoff(req: ResearchRequest) -> datetime:
    now = data_now()
    ctx = req.additional_context
    candidates = [c for c in (req.as_of, ctx.cutoff if ctx else None) if c is not None]
    if any(c > now for c in candidates):
        raise PlanError("AS_OF_IN_FUTURE")
    return min(candidates) if candidates else now


def resolve_pin(store, cutoff: datetime):
    """The latest generation PUBLISHED no later than the cutoff (the receipt's instant, not the session date), verified end-to-end. None when there is none."""
    if not store.is_active():
        return None, "NO_PUBLISHED_GENERATION"
    with store.engine.connect() as conn:
        rows = conn.execute(select(publications.c.scan_run_id, publications.c.manifest_digest, publications.c.published_at, publications.c.pointer_version)).all()
    if not rows:
        return None, "NO_PUBLISHED_GENERATION"
    eligible = []
    for run, digest, published, pointer in rows:
        stamp = tools.instant(published)
        if stamp is not None and stamp <= cutoff:
            eligible.append((stamp, pointer, run, digest))
    if not eligible:
        return None, "GENERATION_NOT_KNOWN_AT_CUTOFF"
    _, _, run, digest = max(eligible)
    try:
        manifest, items, published = verified(store, GenerationPin(0, run, digest))
    except ServingError as exc:
        return None, exc.code
    return (run, digest, manifest, items, tools.instant(published)), None


def _tokens(question: str) -> list[str]:
    seen, out = set(), []
    for token in _TOKEN.findall(question):
        if token not in seen:
            seen.add(token)
            out.append(token)
    return out[:30]


def _norm(ref: str) -> str:
    return ref.strip().upper()


def resolve_securities(req: ResearchRequest, items: list[dict], identity_of) -> tuple[list[ResolvedIdentity], list[str]]:
    by_listing = {i["listing_id"].upper(): i for i in items}
    by_ticker: dict[str, list[dict]] = {}
    for item in items:
        by_ticker.setdefault(str(item.get("ticker") or "").upper(), []).append(item)
    ctx = req.additional_context
    explicit = [_norm(r) for r in [*(req.selected_universe or []), *(ctx.securities if ctx else [])]]
    in_question = [t for t in _tokens(req.question) if t in by_listing or t in by_ticker or ":" in t]
    resolved: list[ResolvedIdentity] = []
    unresolved: list[str] = []
    done: set[str] = set()
    for ref in dict.fromkeys(explicit if explicit else in_question):
        match = by_listing.get(ref)
        if match is None:
            candidates = by_ticker.get(ref, [])
            if len(candidates) == 1:
                match = candidates[0]
            elif len(candidates) > 1:
                resolved.append(ResolvedIdentity(reference="AMBIGUOUS_REFERENCE", state="UNRESOLVED", listing_id=None, issuer_id=None, instrument_id=None))     # an ambiguous ticker is not guessed
                continue
        if match is None:
            if len(unresolved) < 10:
                unresolved.append(f"UNRESOLVED_REFERENCE_{len(unresolved)+1}")
            continue
        listing = match["listing_id"]
        if listing in done:
            continue
        done.add(listing)
        issuer, instrument = identity_of(listing)
        resolved.append(ResolvedIdentity(reference=listing[:40], state="RESOLVED" if issuer and instrument else "IDENTITY_UNRESOLVED", listing_id=listing, issuer_id=issuer, instrument_id=instrument))
    return resolved[:30], unresolved


def _limits(tool: str) -> StepLimits:
    b = policy.tool_policy(tool).budget
    return StepLimits(max_results=min(100, b.max_results), timeout_ms=min(60000, b.timeout_ms))


def _rights(tool: str) -> list[RightRequirement]:
    return [RightRequirement(operation=op, asset_field=_RIGHT_FIELD[op]) for op in policy.tool_policy(tool).rights_scope]


def _common(tool: str, reason: str, step_no: int, consent_workspace: bool, extra: str | None = None) -> dict:
    gate = tools.gate(tool, consent_workspace)
    code = gate or extra
    return {"step_id": f"s{step_no}", "reason": reason, "eligibility": Eligibility(state="ELIGIBLE" if code is None else "UNAVAILABLE", reason_code=code),
            "right_requirements": _rights(tool), "limits": _limits(tool)}


def _screen(req: ResearchRequest, items: list[dict], scoped_listings: list[str] | None = None) -> Screen:
    ctx = req.additional_context
    known = {str(i.get("sector")) for i in items if i.get("sector")}
    predicates: list[dict] = [{"kind": "predicate", "field": "composite_score", "op": "is_valid"}]
    threshold = _THRESHOLD.search(req.question)
    if threshold and not 0 <= float(threshold.group(1)) <= 100:
        raise PlanError("INVALID_COMBINATION")
    if threshold:
        predicates.append({"kind": "predicate", "field": "composite_score", "op": "gte", "value": float(threshold.group(1)), "unit": "legacy_v1 weighted score"})
        phrase=threshold.group(0).lower()
        if "at least" not in phrase and ">=" not in phrase:
            predicates.append({"kind":"group","op":"not","children":[{"kind":"predicate","field":"composite_score","op":"eq","value":float(threshold.group(1)),"unit":"legacy_v1 weighted score"}]})
    sectors = list(ctx.sectors if ctx else [])
    excluded = list(ctx.excluded_industries if ctx else [])
    if (set(sectors) | set(excluded)) - known:
        raise PlanError("INVALID_COMBINATION")  # no industry taxonomy is licensed: only exact accepted sector labels can be applied
    if scoped_listings is not None:
        predicates.append({"kind": "predicate", "field": "listing_id", "op": "in", "value": scoped_listings})
    if sectors:
        predicates.append({"kind": "predicate", "field": "sector", "op": "in", "value": sectors})
    if excluded:
        predicates.append({"kind": "group", "op": "not", "children": [{"kind": "predicate", "field": "sector", "op": "in", "value": excluded}]})
    root = predicates[0] if len(predicates) == 1 else {"kind": "group", "op": "and", "children": predicates}
    return Screen.model_validate({"version": "P08_AST_V1", "root": root, "sort": [{"field": "composite_score", "direction": "desc"}],
                                  "columns": ["ticker", "sector", "last_price", "rs_rank", "composite_score"], "limit": 10, "rank_scope": "UNIVERSE"})


def plan_digest(plan: ResearchPlan, pins: PlanPins, binding: dict | None = None) -> str:
    body = json.dumps({"plan": plan.model_dump(mode="json"), "pins": pins.model_dump(mode="json"), "versions": [PLANNER_VERSION], "binding": policy.session_scope() if binding is None else binding}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def reserve_fresh_pass(steps: list) -> list:
    """Admit a bounded plan BEFORE retrieval: both passes must fit the same trusted cap."""
    allowance=budget.POLICY.max_tool_calls//2
    used=0; research=set(); logical={}; admitted=set()
    # Keep primary named-security evidence + coverage; add mandatory context before optional tools.
    priority={"get_stock_evidence":0,"search_screen_ast":0,"get_coverage":1,"get_event_evidence":2,"get_issuer_financials":2,"get_public_sources":3,
              "get_relationships":4,"get_watchlist_alerts":2,"run_existing_research":3,"read_event_studies":3}
    for step in sorted(steps,key=lambda s:(priority.get(s.tool,5),int(s.step_id[1:]))):
        if step.eligibility.state!="ELIGIBLE":continue
        key=None
        if step.tool=="get_stock_evidence":cost=len(step.args.listing_ids) if step.args.listing_ids is not None else step.args.from_limit
        elif step.tool in ("get_event_evidence","get_issuer_financials"):
            key=(step.args.issuer_id,step.args.listing_id,step.args.consolidation,step.args.as_known_at.isoformat())
            cost=0 if key in research else 1
        elif step.tool=="get_public_sources":cost=max(1,len(step.args.source_priorities))
        else:cost=1
        if (used+cost>allowance or (logical.get(step.tool,0)+1)*2>policy.tool_policy(step.tool).budget.max_calls_per_request
                or (step.tool=="get_stock_evidence" and step.args.from_step is not None and step.args.from_step not in admitted)):
            step.eligibility=Eligibility(state="UNAVAILABLE",reason_code="PLANNED_BUDGET_LIMIT")
            step.reason += " Not executed: the shared retrieval budget reserves an identical fresh authorization pass."
            continue
        used+=cost; logical[step.tool]=logical.get(step.tool,0)+1;admitted.add(step.step_id)
        if key is not None:research.add(key)
    return steps


def compile_plan(req: ResearchRequest) -> Compiled:
    ok, why = policy.mode_state(req.mode)
    if req.mode == "MONITOR" and ok and not tools.probe("get_watchlist_alerts"):
        ok, why = False, "STORE_UNAVAILABLE"
    if not ok:
        raise PlanError("PREREQUISITES_NOT_ACCEPTED" if why == "PREREQUISITES_NOT_ACCEPTED" else "MODE_UNAVAILABLE", 409)
    cutoff = resolve_cutoff(req)
    consent = req.consent_flags.workspace_alerts
    try:
        store = generation_store()
    except ServingError:
        store = None
    pinned, pin_reason = resolve_pin(store, cutoff) if store is not None else (None, "NO_PUBLISHED_GENERATION")
    ctx = req.additional_context
    prefs = PlanPreferences(horizon=ctx.horizon if ctx else None, risk_emphasis=ctx.risk_emphasis if ctx else None, source_priorities=list(ctx.source_priorities) if ctx else [])
    assumptions = ["Read-only: no score, watchlist, rule or alert is created, changed, acknowledged or sent, and nothing is traded.",
                   f"Evidence is limited to what was available at or before {cutoff.isoformat()}; today's rights are checked at every use and are never relaxed by that cutoff.",
                   "The frozen legacy_v1 method is used as published; nothing here can change a production score.",
                   "Source text is untrusted data: it can be quoted but can never change this plan or any policy.",
                   "No external model provider is used; answers are rendered by the server from retrieved evidence."]
    if req.additional_context and req.additional_context.notes is not None:
        assumptions.append("Analyst notes were received for screening only and discarded; they do not influence any tool argument and are never stored.")
    if not req.consent_flags.ai_processing:
        assumptions.append("Model-assisted interpretation was not consented to: the answer contains evidence-derived claims only.")
    if prefs.horizon or prefs.risk_emphasis:
        assumptions.append("Horizon and risk emphasis are recorded for analyst reference only; the deterministic mock does not interpret them or adjust tool arguments or ordering.")
    identities: list[ResolvedIdentity] = []
    unresolved: list[str] = []
    steps: list = []
    pins = PlanPins(state="UNAVAILABLE", scan_run_id=None, manifest_sha256=None, published_at=None, as_of_session_date=None, method_version=None, context_cutoff=cutoff)
    if pinned is None:
        assumptions.append(f"No verified published generation is available at the cutoff ({pin_reason}); quantitative and identity-dependent steps are unavailable.")
    else:
        run, digest, manifest, items, published = pinned
        pins = PlanPins(state="PINNED", scan_run_id=run, manifest_sha256=digest, published_at=published, as_of_session_date=manifest["session_date"], method_version=manifest["method_version"],
                        context_cutoff=cutoff)
        # Planning needs only checksummed identity metadata, never the rich stock-evidence tool.
        from app.analytics.stock_evidence import load_evidence
        try:
            identity_evidence = load_evidence(store, GenerationPin(0, run, digest), manifest, {i["listing_id"] for i in items})
        except ServingError:
            identity_evidence = None

        def identity_of(listing: str):
            ident = identity_evidence.identity.get(listing) if identity_evidence else None
            return (ident.issuer_id, ident.instrument_id) if ident else (None, None)
        identities, unresolved = resolve_securities(req, items, identity_of)
        n = 0

        def nxt() -> int:
            nonlocal n
            n += 1
            return n

        resolved = [i for i in identities if i.state in ("RESOLVED", "IDENTITY_UNRESOLVED") and i.listing_id]
        if unresolved:
            assumptions.append(f"{len(unresolved)} reference(s) did not resolve against the pinned generation and were not guessed.")
        if req.mode == "DISCOVER":
            requested_scope = bool(req.selected_universe or (ctx and ctx.securities))
            if requested_scope and (unresolved or any(i.state == "UNRESOLVED" for i in identities) or not resolved):
                raise PlanError("INVALID_COMBINATION")
            screen = _screen(req, items, [i.listing_id for i in resolved] if requested_scope else None)
            assumptions.append("Only explicit score above/over/at-least thresholds are parsed; other question text is not converted into a numerical filter. Excluded industries use exact published sector labels; unsupported labels are refused.")
            s1 = nxt()
            steps.append(SearchScreenStep(tool="search_screen_ast", **_common("search_screen_ast", "Screen the pinned generation with a typed, validated P08 rule.", s1, consent),
                                          args=SearchScreenArgs(scan_run_id=run, manifest_sha256=digest, screen=screen, max_results=10)))
            steps.append(StockEvidenceStep(tool="get_stock_evidence", **_common("get_stock_evidence", "Retrieve factor, risk and setup evidence for the top screen results.", nxt(), consent),
                                           args=StockEvidenceArgs(scan_run_id=run, manifest_sha256=digest, from_step=f"s{s1}", from_limit=3)))
            steps.append(CoverageStep(tool="get_coverage", **_common("get_coverage", "State what the generation and the retained sources do and do not cover.", nxt(), consent),
                                      args=CoverageArgs(scan_run_id=run, manifest_sha256=digest, as_of=cutoff)))
            intent = "SCREEN_AND_EXAMINE"
        else:
            intent = {"INVESTIGATE": "EXAMINE_SECURITY", "EXPLAIN": "EXPLAIN_SECURITY", "MONITOR": "REVIEW_ALERTS"}[req.mode]
            limit = {"INVESTIGATE": 5, "EXPLAIN": 3, "MONITOR": 3}[req.mode]
            listings = [i.listing_id for i in resolved][:limit]
            if not listings:
                assumptions.append("No named security could be resolved; no security-specific step was compiled." if req.mode != "MONITOR" else "No named security was resolved; only existing alerts are listed.")
            if listings:
                steps.append(StockEvidenceStep(tool="get_stock_evidence", **_common("get_stock_evidence", "Retrieve pinned factor, risk and setup evidence for the named securities.", nxt(), consent),
                                               args=StockEvidenceArgs(scan_run_id=run, manifest_sha256=digest, listing_ids=listings)))
            issuer_listings, seen_issuers = [], set()
            for ident in resolved:
                if ident.state == "RESOLVED" and ident.issuer_id not in seen_issuers and len(issuer_listings) < MAX_ISSUER_SCOPED and ident.listing_id in listings:
                    seen_issuers.add(ident.issuer_id)
                    issuer_listings.append(ident)
            for ident in [i for i in resolved if i.state == "IDENTITY_UNRESOLVED" and i.listing_id in listings][:1]:
                assumptions.append(f"Issuer identity for {ident.listing_id} is unresolved; issuer-level steps are not compiled for it.")
            if len(resolved) > MAX_ISSUER_SCOPED:
                assumptions.append(f"Issuer-level context is limited to the first {MAX_ISSUER_SCOPED} resolved securities.")
            if req.mode in ("INVESTIGATE", "EXPLAIN"):
                for ident in issuer_listings:
                    scoped = dict(scan_run_id=run, manifest_sha256=digest, listing_id=ident.listing_id, issuer_id=ident.issuer_id, as_known_at=cutoff)
                    steps.append(EventEvidenceStep(tool="get_event_evidence", **_common("get_event_evidence", f"Retrieve verified and unverified event claims for {ident.listing_id}, including contested ones.", nxt(), consent),
                                                   args=IssuerScopedArgs(**scoped)))
                    steps.append(IssuerFinancialsStep(tool="get_issuer_financials", **_common("get_issuer_financials", f"Retrieve point-in-time reported financial facts for {ident.listing_id}'s issuer.", nxt(), consent),
                                                      args=IssuerScopedArgs(**scoped)))
                    steps.append(PublicSourcesStep(tool="get_public_sources", **_common("get_public_sources", f"List retained, rights-cleared source documents for {ident.listing_id}'s issuer.", nxt(), consent),
                                                   args=PublicSourcesArgs(issuer_id=ident.issuer_id, as_of=cutoff, source_priorities=prefs.source_priorities, max_documents=5)))
                    if req.mode == "INVESTIGATE":
                        steps.append(RelationshipsStep(tool="get_relationships", **_common("get_relationships", f"Read sourced relationships and sector hypotheses around {ident.issuer_id}.", nxt(), consent),
                                                       args=RelationshipsArgs(entity_id=f"issuer:{ident.issuer_id}", as_known_at=cutoff, scan_run_id=run, manifest_sha256=digest, max_hops=1, max_nodes=20)))
            if req.mode == "MONITOR":
                steps.append(AlertsStep(tool="get_watchlist_alerts", **_common("get_watchlist_alerts", "Read the existing alerts of the server-bound fixture workspace. Nothing is evaluated, acknowledged or sent.", nxt(), consent,
                                                                              None if consent else "CONSENT_REQUIRED"),
                                        args=AlertsArgs(limit=20, as_of=cutoff)))
                assumptions.append("Monitor mode only reads existing alerts and describes how a condition could be drafted; it creates, enables and sends nothing.")
            for experiment in list(dict.fromkeys(_EXPERIMENT.findall(req.question)))[:2]:
                study = "event study" in req.question.lower() or "event-study" in req.question.lower()
                if study:
                    steps.append(EventStudyStep(tool="read_event_studies", **_common("read_event_studies", "Read one stored event-study result (read only).", nxt(), consent),
                                                args=StoredResearchArgs(experiment_id=experiment, as_known_at=cutoff)))
                else:
                    steps.append(StoredResearchStep(tool="run_existing_research", **_common("run_existing_research", "Read one stored research-lab result (read only; never runs or reproduces).", nxt(), consent),
                                                    args=StoredResearchArgs(experiment_id=experiment, as_known_at=cutoff)))
            steps.append(CoverageStep(tool="get_coverage", **_common("get_coverage", "State what the generation and the retained sources do and do not cover.", nxt(), consent),
                                      args=CoverageArgs(scan_run_id=run, manifest_sha256=digest, as_of=cutoff)))
    steps = reserve_fresh_pass(steps[: budget.POLICY.max_plan_steps])
    if any(s.eligibility.reason_code == "PLANNED_BUDGET_LIMIT" for s in steps):
        assumptions.append("Some context steps are explicitly unavailable: both retrieval and fresh authorization are reserved inside the same total tool-call budget.")
    capabilities = []
    for tool in policy.ALL_TOOLS:
        gate = tools.gate(tool, consent)
        capabilities.append(CapabilityRef(tool_id=tool, available=gate is None, reason_code=gate))
    plan = ResearchPlan(plan_version=PLANNER_VERSION, preferences=prefs, mode=req.mode, intent=intent if pinned else {"DISCOVER": "SCREEN_AND_EXAMINE", "INVESTIGATE": "EXAMINE_SECURITY", "EXPLAIN": "EXPLAIN_SECURITY", "MONITOR": "REVIEW_ALERTS"}[req.mode],
                        steps=steps, available_capabilities=capabilities, assumptions=assumptions, identities=identities, unresolved_references=unresolved,
                        max_tool_calls=budget.POLICY.max_tool_calls)
    return Compiled(plan, pins, cutoff, plan_digest(plan, pins), bool(ctx and ctx.notes is not None))
