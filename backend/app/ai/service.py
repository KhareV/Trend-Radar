"""Orchestration: capabilities, plan, answer, usage, session deletion and citation reads.

The answer path is: reserve budget -> execute the PINNED plan through the tool gateway -> (optionally) let the provider select retrieved evidence -> render claims
on the server -> verify against the retrieved catalog -> FINAL fresh authorization (the plan's tools are re-run with current rights) -> serialize -> settle.
Anything restricted that was revoked during generation is therefore withheld before a byte leaves the server.
"""
from __future__ import annotations

import logging
import json
import time
from datetime import datetime, timezone

from pydantic import ValidationError
from concurrent.futures import TimeoutError as FutureTimeout
from app.ai.workers import TOOL_WORKERS, WorkerCapacity

from app.ai import budget, evidence as ev, planner, policy, providers, tools, authorization as rights_auth
from app.ai.contracts import (API, BUDGET_VERSION, DISCLOSURES, OPTIONAL_TOOLS, PLANNER_VERSION, POLICY_VERSION, PROMPT_VERSION, RENDERER_VERSION, AiStatus, AnswerResponse, CapabilitiesResponse,
                              CitationResponse, CoverageEntry, DeleteResponse, EvidenceAnswer, ModeStatus, ModelSelection, PlanPins, PlanResponse, ProviderStatus, ResearchPlan, ResearchRequest,
                              SpendView, ToolStatus, UnavailableItem, UsageRecord, UsageResponse)
from app.ai.store import AssistantStore, StoreError, configured_store, iso, new_id, parse

log = logging.getLogger("trendradar.assistant")
VERSIONS = {"prompt": PROMPT_VERSION, "policy": POLICY_VERSION, "planner": PLANNER_VERSION, "renderer": RENDERER_VERSION, "budget": BUDGET_VERSION}
MESSAGES = {
    "PHASE_NOT_ACCEPTED": "The prerequisite phase for this capability is not accepted.", "CAPABILITY_DISABLED": "This optional capability is not enabled.",
    "CONSENT_REQUIRED": "This read needs your explicit consent for this request.", "IDENTITY_UNRESOLVED": "The security or issuer identity could not be resolved; nothing was guessed.",
    "GENERATION_NOT_KNOWN_AT_CUTOFF": "No verified generation was published by the requested cutoff.", "NO_PUBLISHED_GENERATION": "No verified published generation is available.",
    "STORE_UNAVAILABLE": "The underlying fixture store is not available.", "FIXTURE_WORKSPACE_UNCONFIGURED": "No server-bound fixture workspace is configured.",
    "SOURCE_COVERAGE_AS_OF_UNAVAILABLE":"Source-wide operational totals have no historical snapshot contract; they are withheld rather than backdated. Issuer document reads remain as-of filtered.",
    "AUTHORITY_CHANGED_DURING_AUTHORIZATION":"Current source rights or capability permissions changed during final authorization; evidence was withheld.",
    "RETRIEVAL_EXHAUSTED": "The shared retrieval and final-authorization budget was exhausted; unconfirmed evidence is withheld.", "WORKER_CAPACITY_EXHAUSTED": "Read workers are still busy; retry after they finish.", "TOOL_TIMEOUT": "The read exceeded its time limit.",
    "RESULT_INVALIDATED_OR_WITHHELD": "The stored result is invalidated or withheld under current rights.", "NO_STORED_TEST_RESULT": "No evaluated stored result exists for that identifier.",
    "RESULT_NOT_AVAILABLE_AT_CUTOFF": "The stored result was not available at the cutoff.", "WITHHELD_INPUTS": "Some inputs were withheld by current rights or integrity checks.",
}


class AssistantError(ValueError):
    def __init__(self, code: str, status: int):
        super().__init__(code)
        self.code, self.status = code, status


def _store() -> AssistantStore:
    try:
        store = configured_store()
        store.require_active()
        return store
    except StoreError as exc:
        raise AssistantError(exc.code, exc.status) from exc


def _modes() -> tuple[str, str]:
    mode = policy.provider_mode()
    return mode, ("mock_deterministic" if mode == "MOCK" else "none")


# ------------------------------------------------------------------ capabilities
def capabilities() -> CapabilitiesResponse:
    mode, provider_id = _modes()
    statuses = []
    for tool in policy.ALL_TOOLS:
        ok, state = policy.tool_state(tool)
        if ok and not tools.probe(tool):
            ok, state = False, "STORE_UNAVAILABLE"
        statuses.append(ToolStatus(policy=policy.tool_policy(tool), available=ok, state=state))
    modes = []
    for m in ("DISCOVER", "INVESTIGATE", "EXPLAIN", "MONITOR"):
        ok, why = policy.mode_state(m)
        if m == "MONITOR" and ok and not tools.probe("get_watchlist_alerts"):
            ok, why = False, "STORE_UNAVAILABLE"
        modes.append(ModeStatus(mode=m, available=ok, reason_code=why))
    return CapabilitiesResponse(
        schema_version=API, state="ENABLED_FIXTURE", rights_mode="SYNTHETIC_ONLY", ai_mode=mode,
        provider=ProviderStatus(provider_id=provider_id, locality="LOCAL_DETERMINISTIC" if mode == "MOCK" else "NONE", model_version=providers.MockProvider.model_version if mode == "MOCK" else None,
                                external_adapters={name: "DISABLED_UNCONFIGURED" for name in providers.EXTERNAL_ADAPTERS}, external_activation=policy.evaluate_activation(),
                                requested_provider_ignored=policy.requested_provider_ignored()),
        modes=modes, tools=statuses, limits=budget.limits_view(), versions=VERSIONS, authentication="NOT_PRODUCTION_AUTHENTICATION_SINGLE_USER_DISPOSABLE_FIXTURE",
        privacy={"stored": ["opaque session id", "compiled plan (pins, identifiers, cutoffs)", "usage counters and statuses"],
                 "never_stored_or_logged": ["questions", "analyst notes", "prompts", "source text and quotes", "answers", "credentials", "workspace keys"]},
        disclosures=list(DISCLOSURES)+[f"Serialized API responses are limited to {budget.POLICY.max_response_bytes} bytes; token limits use the local synthetic UTF-8 size estimate, not a live provider tokenizer.", "One planned retrieval and a fresh authorization pass share the same total tool-call and deadline budget."])


# ------------------------------------------------------------------ plan
def create_plan(req: ResearchRequest) -> PlanResponse:
    store = _store()
    mode, provider_id = _modes()
    consented = req.consent_flags.ai_processing and mode == "MOCK"
    try:
        reservation = budget.reserve(store, "PLAN", 0, ai_mode="MOCK" if consented else "NO_AI", provider_id=provider_id if consented else "none")
    except StoreError as exc:
        raise AssistantError(exc.code, exc.status) from exc
    try:
        binding=policy.session_scope()
        try:
            planned = TOOL_WORKERS.submit(planner.compile_plan,req)
        except WorkerCapacity as exc:
            raise AssistantError("CONCURRENCY_LIMITED",429) from exc
        try:
            compiled = planned.result(timeout=budget.POLICY.total_timeout_ms/1000)
        except FutureTimeout as exc:
            planned.cancel()
            raise AssistantError("REQUEST_TIMEOUT",503) from exc
        if binding!=policy.session_scope():
            raise AssistantError("CAPABILITY_SCOPE_CHANGED",409)
        compiled.plan_hash=planner.plan_digest(compiled.plan,compiled.pins,binding)
        plan_id = new_id("pln", 16)
        stored = {"plan": compiled.plan.model_dump(mode="json"), "pins": compiled.pins.model_dump(mode="json"), "binding":binding}
        session_id, created, expires = store.create_session(plan_id=plan_id, plan_hash=compiled.plan_hash, plan=stored, mode=req.mode, retain=req.consent_flags.retain_session,
                                                            ai_consented=consented, workspace_consented=req.consent_flags.workspace_alerts, context_cutoff=compiled.cutoff,
                                                            ttl_seconds=budget.POLICY.session_ttl_seconds, max_sessions=budget.POLICY.max_sessions)
    except planner.PlanError as exc:
        budget.settle(store, reservation.usage_id, budget.Outcome("REFUSED"))
        raise AssistantError(exc.code, exc.status) from exc
    except StoreError as exc:
        budget.settle(store, reservation.usage_id, budget.Outcome("REFUSED"))
        raise AssistantError(exc.code, exc.status) from exc
    except BaseException as exc:
        budget.settle(store, reservation.usage_id, budget.Outcome("FAILED"))
        log.error("assistant plan failure: %s", type(exc).__name__)
        raise
    budget.settle(store, reservation.usage_id, budget.Outcome("COMPLETED", tool_calls=0))
    return PlanResponse(schema_version=API, session_id=session_id, plan_id=plan_id, plan_hash=compiled.plan_hash, created_at=created, expires_at=expires, retain_session=req.consent_flags.retain_session,
                        ai_mode="MOCK" if consented else "NO_AI", ai_consented=consented, plan=compiled.plan, pins=compiled.pins, notes_received=compiled.notes_received, versions=VERSIONS,
                        disclosures=list(DISCLOSURES))


# ------------------------------------------------------------------ execution helpers
def _load(store: AssistantStore, session_id: str, plan_id: str | None) -> tuple[dict, ResearchPlan, PlanPins]:
    try:
        row = store.get_session(session_id)
    except StoreError as exc:
        raise AssistantError(exc.code, exc.status) from exc
    if plan_id is not None and row["plan_id"] != plan_id:
        raise AssistantError("PLAN_MISMATCH", 409)
    try:
        import json
        stored = json.loads(row["plan_json"])
        plan, pins = ResearchPlan.model_validate(stored["plan"]), PlanPins.model_validate(stored["pins"])
    except (ValueError, KeyError, TypeError, ValidationError) as exc:
        raise AssistantError("STORE_TAMPERED", 503) from exc
    if not isinstance(stored.get("binding"),dict) or planner.plan_digest(plan, pins,stored["binding"]) != row["plan_hash"]:
        raise AssistantError("STORE_TAMPERED", 503)             # a pinned plan whose bytes changed is never executed
    current=policy.session_scope()
    if stored["binding"] != current:
        code="WORKSPACE_REBOUND" if stored["binding"].get("workspace_hash") != current["workspace_hash"] else "CAPABILITY_SCOPE_CHANGED"
        try:
            refusal=budget.reserve(store,"CITATION" if plan_id is None else "ANSWER",0,ai_mode="NO_AI",provider_id="none")
            budget.settle(store,refusal.usage_id,budget.Outcome("REFUSED"))
        except StoreError:
            pass
        if not row["retain"]:
            try:store.delete_session(session_id)
            except StoreError:pass
        raise AssistantError(code,409)
    row["_binding"]=stored["binding"]
    return row, plan, pins


def execute(plan: ResearchPlan, cutoff: datetime, workspace_consent: bool, *, shared_context: tools.ToolContext | None = None, binding: dict | None = None) -> tuple[tools.ToolContext, dict[str, tools.Evidence], list[CoverageEntry]]:
    ctx = shared_context or tools.ToolContext(cutoff=cutoff, workspace_consent=workspace_consent, max_calls=min(plan.max_tool_calls, budget.POLICY.max_tool_calls),
                                              deadline=time.monotonic() + budget.POLICY.total_timeout_ms / 1000,bound_workspace_hash=binding.get("workspace_hash") if binding else None)
    if shared_context is not None:
        ctx.memo, ctx.results = {}, {}  # fresh authorization must not reuse initial rights/data, but shares its total call/time budget
    catalog: dict[str, tools.Evidence] = {}
    coverage: list[CoverageEntry] = []
    steps = plan.steps[: budget.POLICY.max_plan_steps]
    for step in steps:
        if time.monotonic() > ctx.deadline:
            coverage.append(CoverageEntry(tool=step.tool, step_id=step.step_id, state="NOT_RUN", reason_code="REQUEST_TIMEOUT", visible=0, withheld=0))
            continue
        result = tools.run_step(ctx, step)
        for item in result.items:
            item.step_id = step.step_id
            catalog.setdefault(item.evidence_id, item)
        coverage.append(CoverageEntry(tool=step.tool, step_id=step.step_id, state=result.state, reason_code=result.reason_code, visible=min(result.visible, 10_000), withheld=result.withheld,
                                      truncated=result.truncated, stale=result.stale))
    return ctx, catalog, coverage


def _unavailable(plan: ResearchPlan, coverage: list[CoverageEntry]) -> list[UnavailableItem]:
    out: list[UnavailableItem] = []
    for entry in coverage:
        if entry.state in ("UNAVAILABLE", "DISABLED", "RIGHTS_WITHHELD", "ERROR", "NOT_RUN", "NOT_CONNECTED") or entry.reason_code in ("RETRIEVAL_EXHAUSTED","SOURCE_COVERAGE_AS_OF_UNAVAILABLE"):
            code = entry.reason_code or entry.state
            out.append(UnavailableItem(tool=entry.tool, step_id=entry.step_id, reason_code=code[:64], message=MESSAGES.get(code, "No authorised evidence is available from this read.")))
    planned = {s.tool for s in plan.steps}
    for tool in OPTIONAL_TOOLS:
        if tool not in planned:
            reason = tools.gate(tool, False)
            if reason in ("PHASE_NOT_ACCEPTED", "CAPABILITY_DISABLED", "STORE_UNAVAILABLE"):
                out.append(UnavailableItem(tool=tool, step_id=None, reason_code=reason, message=MESSAGES.get(reason, "Not available.")))
    return out[:40]


def _fallback_selection(catalog, mode: str, coverage_incomplete: bool) -> ModelSelection:
    return ev.deterministic_selection(catalog, max_claims=budget.POLICY.max_claims, include_templates=False, mode=mode, coverage_incomplete=coverage_incomplete)


def result_seen(in_tokens: int, out_tokens: int) -> bool:
    return in_tokens > 0 or out_tokens > 0


def answer(session_id: str, plan_id: str) -> AnswerResponse:
    store = _store()
    row, plan, pins = _load(store, session_id, plan_id)
    if row["answers"] >= budget.POLICY.max_answers_per_session:
        raise AssistantError("ALREADY_ANSWERED", 409)
    ok, _ = policy.mode_state(plan.mode)
    if not ok:
        raise AssistantError("MODE_UNAVAILABLE", 409)           # e.g. P14 disabled after planning: Monitor never silently runs
    cutoff = parse(row["context_cutoff"])
    mode_cfg, _ = _modes()
    provider = providers.factory(mode_cfg) if row["ai_consented"] and mode_cfg == "MOCK" else None
    fallback = None if provider is not None else ("NO_CONSENT" if not row["ai_consented"] and mode_cfg == "MOCK" else "NO_AI_MODE")
    if provider is not None and provider.locality not in ("LOCAL_DETERMINISTIC", "LOCAL_SIMULATED"):
        provider, fallback = None, "PROVIDER_DISABLED"          # an external-locality provider can never be used in this phase
    p = budget.POLICY
    estimate = budget.price(p.max_input_tokens, p.max_output_tokens, provider.price_in_per_1k, provider.price_out_per_1k) if provider is not None else 0
    try:
        reservation = budget.reserve(store, "ANSWER", estimate, ai_mode="MOCK" if provider is not None else "NO_AI", provider_id=provider.provider_id if provider is not None else "none")
    except StoreError as exc:
        raise AssistantError(exc.code, exc.status) from exc
    if provider is not None and reservation.budget_exhausted:
        provider, fallback = None, "BUDGET_EXHAUSTED"
    cost, in_tokens, out_tokens, started, model_version = 0, 0, 0, False, None
    claimed = False
    try:
        try:
            store.claim_answer(session_id, 1 if not row["retain"] else p.max_answers_per_session)
            claimed = True
        except StoreError as exc:
            raise AssistantError(exc.code, exc.status) from exc
        ctx, catalog, coverage = execute(plan, cutoff, bool(row["workspace_consented"]),binding=row["_binding"])
        incomplete = any(c.state != "AVAILABLE" for c in coverage) or any(c.truncated for c in coverage)
        selection: ModelSelection | None = None
        processing = "LOCAL_DETERMINISTIC"
        if provider is not None:
            processing = "LOCAL_SIMULATED" if provider.locality == "LOCAL_SIMULATED" else "LOCAL_DETERMINISTIC"
            view = ev.provider_view(catalog, mode=plan.mode, locality=provider.locality, max_claims=p.max_claims, max_input_tokens=p.max_input_tokens, max_output_tokens=p.max_output_tokens,
                                    prompt_version=PROMPT_VERSION, coverage_incomplete=incomplete)
            returned=False
            try:
                known_input = budget.estimate_tokens(view.model_dump_json())
                if known_input > p.max_input_tokens:
                    raise ev.SelectionInvalid("INPUT_TOKEN_CAP_EXCEEDED")
                started=True
                result = providers.call_with_timeout(provider, view, min(p.provider_timeout_ms, max(1, int((ctx.deadline-time.monotonic())*1000))))
                returned=True
                cost=reservation.reserved_micros
                in_tokens=known_input
                in_tokens=max(known_input,max(0,int(result.input_tokens)))
                out_tokens=max(0,int(result.output_tokens))
                try:
                    known_output = budget.estimate_tokens(json.dumps(result.output, ensure_ascii=False, separators=(",", ":"),allow_nan=False))
                except (TypeError,ValueError,RecursionError) as exc:
                    cost=reservation.reserved_micros
                    raise ev.SelectionInvalid("UNSERIALIZABLE_MODEL_OUTPUT") from exc
                out_tokens=max(out_tokens,known_output)
                cost = budget.price(in_tokens, out_tokens, provider.price_in_per_1k, provider.price_out_per_1k)
                if out_tokens > p.max_output_tokens or in_tokens > p.max_input_tokens:
                    cost=reservation.reserved_micros
                    raise ev.SelectionInvalid("OUTPUT_TOKEN_CAP_EXCEEDED")
                selection = ModelSelection.model_validate(result.output)
                ev.validate_selection(selection, catalog, offered={v.evidence_id for v in view.evidence}, max_claims=p.max_claims,mode=plan.mode)
                model_version = provider.model_version
            except providers.ProviderRateLimited:
                selection, fallback, cost = None, "INVALID_MODEL_OUTPUT" if returned else "PROVIDER_RATE_LIMITED", reservation.reserved_micros if returned else 0              # refused before any work: nothing to charge
            except providers.ProviderTimeout:
                selection, fallback, cost = None, "PROVIDER_TIMEOUT", reservation.reserved_micros   # the call may have completed: the whole reservation is charged
            except providers.ProviderError:
                selection, fallback, cost = None, "INVALID_MODEL_OUTPUT" if returned else "PROVIDER_ERROR", reservation.reserved_micros if returned else 0
            except (ValidationError, ev.SelectionInvalid, ValueError, TypeError, KeyError) as exc:
                if isinstance(exc, ev.SelectionInvalid) or result_seen(in_tokens, out_tokens):
                    selection, fallback = None, "INVALID_MODEL_OUTPUT"
                else:                                               # the provider itself raised before returning anything
                    selection, fallback, cost = None, "INVALID_MODEL_OUTPUT" if returned else "PROVIDER_ERROR", reservation.reserved_micros if returned else 0
            except Exception:                                       # noqa: BLE001 - any provider-side failure is a safe fallback, never a 5xx
                selection, fallback, cost = None, "INVALID_MODEL_OUTPUT" if returned else "PROVIDER_ERROR", reservation.reserved_micros if returned else 0
        if selection is None:
            selection = _fallback_selection(catalog, plan.mode, incomplete)
            model_version = None
        selection, counter_limited = ev.preserve_counterevidence(selection, catalog, max_claims=p.max_claims)
        if counter_limited:
            coverage = [c.model_copy(update={"state":"PARTIAL", "reason_code":"COUNTEREVIDENCE_LIMIT"}) if c.state == "AVAILABLE" else c for c in coverage]
        checked = planner.data_now()
        claims = ev.compose(catalog, selection, checked_at=checked, processing=processing)
        answer_body = EvidenceAnswer(claims=claims, coverage=coverage, contradictions=ev.contradictions_of(claims, catalog), model_version=model_version)
        problems = ev.validate_answer(answer_body, catalog)
        if problems:                                            # defence in depth: an underivable claim is dropped, never returned
            bad = {p_.split(":")[0] for p_ in problems}
            claims = [c for c in claims if c.claim_id not in bad]
        claims_before = len(claims)
        # ---- FINAL fresh authorization, after composing and before serialization: re-run the pinned plan against CURRENT rights.
        authority_before = rights_auth.snapshot(plan,ctx.deadline)
        _, fresh, fresh_coverage = execute(plan, cutoff, bool(row["workspace_consented"]), shared_context=ctx)
        authority_after = rights_auth.snapshot(plan,ctx.deadline)
        stable_authority = authority_before is not None and authority_before == authority_after and tools.retention_current(list(fresh.values()))
        final_at = planner.data_now()
        kept = [c for c in claims if stable_authority and all(r.evidence_id in fresh and fresh[r.evidence_id].content_hash == catalog[r.evidence_id].content_hash for r in c.source_refs)]
        # If counterevidence disappeared, withhold the entire affected subject rather than showing a one-sided remnant.
        lost_counter_groups = {ev.group_key(i) for eid, i in catalog.items() if i.side == "CONTRADICTING" and (eid not in fresh or fresh[eid].content_hash != i.content_hash)}
        kept = [c for c in kept if not any(ev.group_key(catalog[r.evidence_id]) in lost_counter_groups for r in c.source_refs)]
        kept = [c.model_copy(update={"rights": c.rights.model_copy(update={"checked_at": min((fresh[r.evidence_id].read_at or final_at) for r in c.source_refs)})}) for c in kept]
        authorization = "PASSED" if claims_before > 0 and len(kept) == claims_before else ("WITHHELD" if not kept else "REDUCED")
        kept_ids = {c.claim_id for c in kept}
        contradictions = [c for c in ev.contradictions_of(claims, catalog) if all(cid in kept_ids for cid in c.claim_ids)]
        coverage_out = [fresh_entry if fresh_entry.state not in ("AVAILABLE", "PARTIAL") or fresh_entry.reason_code == "RETRIEVAL_EXHAUSTED" else original for original, fresh_entry in zip(coverage, fresh_coverage)]
        if not stable_authority:
            coverage_out = [e.model_copy(update={"state":"RIGHTS_WITHHELD","reason_code":"AUTHORITY_CHANGED_DURING_AUTHORIZATION"}) if e.state in ("AVAILABLE","PARTIAL") else e for e in coverage_out]
        if authorization != "PASSED":
            lost_steps = {catalog[r.evidence_id].step_id for c in claims if c.claim_id not in kept_ids for r in c.source_refs if r.evidence_id in catalog}
            fresh_by_step = {e.step_id:e for e in fresh_coverage}
            coverage_out = [e.model_copy(update={"state": "PARTIAL", "reason_code": "RETRIEVAL_EXHAUSTED"}) if e.step_id in lost_steps and fresh_by_step[e.step_id].reason_code == "RETRIEVAL_EXHAUSTED" else
                            e.model_copy(update={"state": "RIGHTS_WITHHELD", "reason_code": "REVOKED_DURING_GENERATION"}) if e.step_id in lost_steps and e.state in ("AVAILABLE", "PARTIAL") else e for e in coverage_out]
        final = EvidenceAnswer(claims=kept, coverage=coverage_out, contradictions=contradictions, model_version=model_version)
        if kept:
            state = "ANSWERED" if all(c.state == "AVAILABLE" for c in coverage_out) else "PARTIAL"
        else:
            state = "WITHHELD" if ((claims_before > 0 and authorization == "WITHHELD") or any(c.state == "RIGHTS_WITHHELD" for c in coverage_out)) else "NO_EVIDENCE"
        cited = sorted({r.evidence_id for c in kept for r in c.source_refs})
        if not policy.feature_enabled():
            raise AssistantError("ASSISTANT_DISABLED", 403)
        response = AnswerResponse(
            schema_version=API, session_id=session_id, plan_id=plan_id, plan_hash=row["plan_hash"], state=state, generated_at=final_at, context_cutoff=cutoff, pins=pins,
            ai=AiStatus(mode="MOCK" if provider is not None and fallback is None else "NO_AI", consented=bool(row["ai_consented"]), fallback=fallback, provider_id=provider.provider_id if provider is not None else "none",
                        model_version=model_version), answer=final, unavailable=_unavailable(plan, coverage_out), disclosures=list(DISCLOSURES), usage_id=reservation.usage_id, versions=VERSIONS,
            cited_evidence=len(cited), final_authorization=authorization)
        if len(response.model_dump_json().encode("utf-8")) > p.max_response_bytes:
            raise AssistantError("INVALID_RESPONSE_CONTRACT", 503)
        object.__setattr__(response,"_p19_plan",plan)
        object.__setattr__(response,"_p19_authority",authority_after)
        object.__setattr__(response,"_p19_deadline",ctx.deadline)
        object.__setattr__(response,"_p19_evidence",[fresh[r.evidence_id] for c in kept for r in c.source_refs])
        _prepare_response(response,lambda:_load(store,session_id,plan_id))
        if row["retain"]:
            store.record_answer(session_id,cited)
        else:
            store.delete_session(session_id)
    except BaseException as exc:
        if not row["retain"] and claimed:
            try:store.delete_session(session_id)
            except StoreError:pass
        # An unexpected failure after the provider may have run is charged in full: a crash cannot be used to dodge a cap.
        try:
            budget.settle(store, reservation.usage_id, budget.Outcome("FAILED", cost_micros=reservation.reserved_micros if started else cost))
        except StoreError:
            pass  # audit remains RESERVED/expired-charged, never a false COMPLETED record
        log.error("assistant answer failure: %s", type(exc).__name__)
        if isinstance(exc,StoreError):
            raise AssistantError(exc.code,exc.status) from exc
        raise
    budget.settle(store, reservation.usage_id, budget.Outcome("FALLBACK" if fallback in ("PROVIDER_RATE_LIMITED", "PROVIDER_ERROR", "PROVIDER_TIMEOUT", "INVALID_MODEL_OUTPUT", "PROVIDER_DISABLED", "BUDGET_EXHAUSTED") else "COMPLETED",
                                                           cost_micros=cost, tool_calls=ctx.calls, evidence_items=len(catalog), claims=len(kept), input_tokens=in_tokens, output_tokens=out_tokens,
                                                           model_version=model_version))
    return response


# ------------------------------------------------------------------ usage, deletion, citations
def usage() -> UsageResponse:
    store = _store()
    s = budget.summary(store)
    day, month = s["totals"]["day"], s["totals"]["month"]
    p = s["policy"]
    rows = [UsageRecord(usage_id=r["usage_id"], kind=r["kind"], status=r["status"], ai_mode=r["ai_mode"], provider_id=r["provider_id"], model_version=r["model_version"], prompt_version=r["prompt_version"],
                        policy_version=r["policy_version"], planner_version=r["planner_version"], tool_calls=r["tool_calls"], evidence_items=r["evidence_items"], claims=r["claims"],
                        input_tokens=r["input_tokens"], output_tokens=r["output_tokens"], cost_micros=r["cost_micros"], at=parse(r["created_at"])) for r in s["rows"]]
    return UsageResponse(schema_version=API, budget_version=p.version, spend=SpendView(unit="SYNTHETIC_MICRO_UNITS", day=day[0], month=month[0], day_spent=day[1], day_reserved=day[2], day_cap=p.daily_spend_cap_micros,
                                                                                         month_spent=month[1], month_reserved=month[2], month_cap=p.monthly_spend_cap_micros),
                         requests_last_minute=s["last_minute"], in_flight=s["in_flight"], active_sessions=store.active_sessions(), recent=rows, stores_prompts_or_source_text=False)


def delete_session(session_id: str) -> DeleteResponse:
    store = _store()
    try:
        deleted = store.delete_session(session_id)
    except StoreError as exc:
        raise AssistantError(exc.code, exc.status) from exc
    return DeleteResponse(schema_version=API, deleted=deleted, spend_counters_reset=False)


def citation(session_id: str, evidence_id: str) -> CitationResponse:
    import json
    store = _store()
    row, plan, _ = _load(store, session_id, None)
    if evidence_id not in json.loads(row["cited_json"]):
        raise AssistantError("CITATION_NOT_FOUND", 404)
    try:
        reservation = budget.reserve(store, "CITATION", 0, ai_mode="NO_AI", provider_id="none")
    except StoreError as exc:
        raise AssistantError(exc.code, exc.status) from exc
    try:
        deadline=time.monotonic()+budget.POLICY.total_timeout_ms/1000
        authority_before=rights_auth.snapshot(plan,deadline)
        shared=tools.ToolContext(cutoff=parse(row["context_cutoff"]),workspace_consent=bool(row["workspace_consented"]),max_calls=min(plan.max_tool_calls,budget.POLICY.max_tool_calls),deadline=deadline,bound_workspace_hash=row["_binding"]["workspace_hash"])
        ctx, fresh, _ = execute(plan, parse(row["context_cutoff"]), bool(row["workspace_consented"]),shared_context=shared)
        authority_after=rights_auth.snapshot(plan,deadline)
        if authority_before is None or authority_before != authority_after:
            raise AssistantError("CITATION_NOT_FOUND",404)
        if not policy.feature_enabled():
            raise AssistantError("ASSISTANT_DISABLED", 403)
        item = fresh.get(evidence_id)
        if item is None:
            raise AssistantError("CITATION_NOT_FOUND", 404)           # no longer retrievable or no longer authorised: indistinguishable from absent
        result = CitationResponse(schema_version=API, session_id=session_id, checked_at=item.read_at or planner.data_now(), source_ref=ev.source_ref(item),
                                  rights=ev.rights_statement(item.read_at or planner.data_now(), "LOCAL_DETERMINISTIC"))
        object.__setattr__(result,"_p19_plan",plan)
        object.__setattr__(result,"_p19_authority",authority_after)
        object.__setattr__(result,"_p19_deadline",deadline)
        object.__setattr__(result,"_p19_evidence",[item])
        _prepare_response(result,lambda:_load(store,session_id,None))
    except BaseException:
        budget.settle(store, reservation.usage_id, budget.Outcome("FAILED"))
        raise
    budget.settle(store, reservation.usage_id, budget.Outcome("COMPLETED", tool_calls=ctx.calls, evidence_items=1))
    return result


def response_authorized(model) -> bool:
    """A final metadata-only epoch check after serialization, immediately before serving."""
    plan=getattr(model,"_p19_plan",None)
    if plan is None:
        return True
    if isinstance(model,AnswerResponse) and not model.answer.claims:
        return True
    expected=getattr(model,"_p19_authority",None)
    return expected is not None and rights_auth.snapshot(plan,getattr(model,"_p19_deadline",time.monotonic())) == expected and tools.retention_current(getattr(model,"_p19_evidence",[]))


def _prepare_response(model,session_check):
    """Commit only a fully serialized, currently authorized generation, not a delivery receipt."""
    content=model.model_dump_json().encode("utf-8")
    if len(content)>budget.POLICY.max_response_bytes:
        raise AssistantError("INVALID_RESPONSE_CONTRACT",503)
    if not policy.feature_enabled():
        raise AssistantError("ASSISTANT_DISABLED",403)
    if not response_authorized(model):
        raise AssistantError("INVALID_RESPONSE_CONTRACT",503)
    session_check()  # deletion, expiry and re-binding remain effective until the final generation check
    object.__setattr__(model,"_p19_prepared_bytes",content)


__all__ = ["AssistantError", "answer", "capabilities", "citation", "create_plan", "delete_session", "usage", "timezone", "iso"]
