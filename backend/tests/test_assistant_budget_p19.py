"""P19 budgets, provider faults and operational store: atomic reservation/settlement, caps, rate/concurrency, crash and timeout charging, no external requests."""
from __future__ import annotations

import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from app.ai import budget, evidence as ev, policy, providers
from app.ai.contracts import ModelInput
from app.ai.store import AssistantStore, StoreError
from tests.p19_fixtures import URL, claims, no_network, world  # noqa: F401

PRICE_IN, PRICE_OUT = 400, 1200          # SYNTHETIC micro-units per 1k tokens; not a real provider price


class Priced(providers.MockProvider):
    provider_id = "synthetic_priced"
    locality = "LOCAL_SIMULATED"
    model_version = "synthetic-priced-1"
    price_in_per_1k, price_out_per_1k = PRICE_IN, PRICE_OUT


def use(monkeypatch, provider_cls=Priced, **policy_changes):
    monkeypatch.setattr(providers, "factory", lambda mode: provider_cls() if mode == "MOCK" else None)
    if policy_changes:
        monkeypatch.setattr(budget, "POLICY", replace(budget.POLICY, **policy_changes))


def usage(w):
    return w.client.get(URL + "/usage").json()


def last(w, kind="ANSWER"):
    return next(r for r in usage(w)["recent"] if r["kind"] == kind)


def baseline_ids(w):
    return {c["claim_id"] for c in claims(w.ask("Investigate NSE:AAA", "INVESTIGATE", ai=False)[1])}


# ---------------------------------------------------------------- positive synthetic costs
def test_a_positive_cost_is_reserved_then_settled_to_the_actual_and_never_above_the_reservation(world, monkeypatch):
    use(monkeypatch)
    ans = world.ask("Investigate NSE:AAA", "INVESTIGATE")[1]
    row, u = last(world), usage(world)
    ceiling = budget.price(budget.POLICY.max_input_tokens, budget.POLICY.max_output_tokens, PRICE_IN, PRICE_OUT)
    assert ans["ai"]["mode"] == "MOCK" and ans["ai"]["model_version"] == "synthetic-priced-1" and ans["ai"]["fallback"] is None
    assert row["status"] == "COMPLETED" and 0 < row["cost_micros"] <= ceiling
    assert row["cost_micros"] == budget.price(row["input_tokens"], row["output_tokens"], PRICE_IN, PRICE_OUT) and row["input_tokens"] > 0 and row["output_tokens"] > 0
    assert (u["spend"]["day_spent"], u["spend"]["day_reserved"], u["spend"]["month_spent"]) == (row["cost_micros"], 0, row["cost_micros"])
    assert row["prompt_version"] == "P19_PROMPT_V1" and row["policy_version"] == "P19_POLICY_V1" and row["planner_version"] == "P19_PLANNER_RULES_V1" and row["provider_id"] == "synthetic_priced"
    assert row["claims"] == len(claims(ans)) and row["tool_calls"] >= 1


def test_the_deterministic_mock_is_free(world):
    world.ask("Investigate NSE:AAA", "INVESTIGATE")
    row = last(world)
    assert row["cost_micros"] == 0 and row["provider_id"] == "mock_deterministic" and usage(world)["spend"]["day_spent"] == 0


def test_daily_cap_exhaustion_degrades_to_the_free_evidence_answer_with_an_explicit_reason(world, monkeypatch):
    ceiling = budget.price(budget.POLICY.max_input_tokens, budget.POLICY.max_output_tokens, PRICE_IN, PRICE_OUT)
    use(monkeypatch, daily_spend_cap_micros=ceiling + 100)
    first = world.ask("Investigate NSE:AAA", "INVESTIGATE")[1]
    assert first["ai"]["fallback"] is None
    second = world.ask("Investigate NSE:AAA", "INVESTIGATE")[1]
    assert second["ai"] == {"mode": "NO_AI", "consented": True, "fallback": "BUDGET_EXHAUSTED", "provider_id": "none", "model_version": None}
    assert claims(second) and all(c["template_id"] is None for c in claims(second)) and second["state"] in ("ANSWERED", "PARTIAL")
    row = last(world)
    assert row["status"] == "FALLBACK" and row["cost_micros"] == 0
    assert usage(world)["spend"]["day_spent"] <= ceiling + 100


def test_monthly_cap_exhaustion_is_enforced_independently(world, monkeypatch):
    use(monkeypatch, monthly_spend_cap_micros=1)
    ans = world.ask("Investigate NSE:AAA", "INVESTIGATE")[1]
    assert ans["ai"]["fallback"] == "BUDGET_EXHAUSTED" and claims(ans) and usage(world)["spend"]["month_spent"] == 0


def test_deleting_sessions_or_reopening_the_store_never_resets_spend_or_rate_counters(world, monkeypatch):
    use(monkeypatch, requests_per_minute=6)
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    world.answer(plan)
    spent = usage(world)["spend"]["day_spent"]
    assert spent > 0
    world.client.delete(URL + f"/sessions/{plan['session_id']}")
    world.store.wipe_sessions()
    assert usage(world)["spend"]["day_spent"] == spent
    fresh = AssistantStore(world.store.path)
    assert budget.summary(fresh)["totals"]["day"][1] == spent
    for _ in range(4):
        world.plan("Investigate NSE:AAA", "INVESTIGATE")
        world.store.wipe_sessions()
    assert world.plan("Investigate NSE:AAA", "INVESTIGATE", status=429)["detail"]["code"] == "RATE_LIMITED"       # the limit survived every deletion


def test_budgets_use_the_trusted_server_clock_never_the_request_as_of(world, monkeypatch):
    use(monkeypatch)
    day = lambda: policy.now().strftime("%Y-%m-%d")
    before = day()
    world.ask("Investigate NSE:AAA", "INVESTIGATE", as_of="2026-10-01T00:00:00Z")
    u = usage(world)
    after = day()
    today = u["spend"]["day"]
    assert today in {before, after} and u["spend"]["day_spent"] > 0                    # the trusted day, exact even if UTC midnight falls inside this test
    monkeypatch.setattr(policy, "now", lambda: datetime.now(timezone.utc) + timedelta(days=1))
    assert usage(world)["spend"]["day_spent"] == 0 and usage(world)["spend"]["day"] != today                  # a new trusted day, a new daily bucket


# ---------------------------------------------------------------- races and idempotency
def test_concurrent_reservations_cannot_overspend_a_cap(world, monkeypatch):
    monkeypatch.setattr(budget, "POLICY", replace(budget.POLICY, daily_spend_cap_micros=1000, monthly_spend_cap_micros=10_000, max_in_flight=100, requests_per_minute=1000))
    granted, exhausted = [], []

    def attempt(_):
        r = budget.reserve(world.store, "ANSWER", 300, ai_mode="MOCK", provider_id="synthetic_priced")
        (exhausted if r.budget_exhausted else granted).append(r)

    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(attempt, range(24)))
    assert len(granted) == 3 and len(exhausted) == 21 and all(r.reserved_micros == 0 for r in exhausted)       # floor(1000/300) = 3, never 4
    totals = budget.summary(world.store)["totals"]["day"]
    assert totals[2] == 900 and totals[1] == 0
    for r in granted:
        budget.settle(world.store, r.usage_id, budget.Outcome("COMPLETED", cost_micros=300))
    assert budget.summary(world.store)["totals"]["day"][1:] == (900, 0)


def test_concurrent_answers_over_http_respect_concurrency_and_the_spend_cap(world, monkeypatch):
    use(monkeypatch, daily_spend_cap_micros=9000, max_in_flight=4, requests_per_minute=1000)
    plans = [world.plan("Investigate NSE:AAA", "INVESTIGATE") for _ in range(10)]
    statuses = []

    def go(plan):
        r = world.client.post(URL + "/answer", json={"session_id": plan["session_id"], "plan_id": plan["plan_id"]})
        statuses.append((r.status_code, r.json().get("ai", {}).get("fallback") if r.status_code == 200 else r.json()["detail"]["code"]))

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(go, plans))
    assert {s for s, _ in statuses} <= {200, 429} and all(code == "CONCURRENCY_LIMITED" for s, code in statuses if s == 429)
    u = usage(world)
    assert u["spend"]["day_spent"] + u["spend"]["day_reserved"] <= 9000 and u["in_flight"] == 0
    assert sum(1 for s, _ in statuses if s == 200) >= 1


def test_concurrency_limit_releases_when_a_request_settles(world, monkeypatch):
    monkeypatch.setattr(budget, "POLICY", replace(budget.POLICY, max_in_flight=2, requests_per_minute=1000))
    a, b = (budget.reserve(world.store, "ANSWER", 0, ai_mode="MOCK", provider_id="x") for _ in range(2))
    with pytest.raises(StoreError) as exc:
        budget.reserve(world.store, "ANSWER", 0, ai_mode="MOCK", provider_id="x")
    assert (exc.value.code, exc.value.status) == ("CONCURRENCY_LIMITED", 429)
    budget.settle(world.store, a.usage_id, budget.Outcome("COMPLETED"))
    budget.reserve(world.store, "ANSWER", 0, ai_mode="MOCK", provider_id="x")
    with pytest.raises(StoreError, match="CONCURRENCY_LIMITED"):
        budget.reserve(world.store, "PLAN", 0, ai_mode="MOCK", provider_id="x")  # all admitted work shares the limit
    del b


def test_settlement_is_idempotent_and_capped_by_the_reservation(world):
    r = budget.reserve(world.store, "ANSWER", 500, ai_mode="MOCK", provider_id="x")
    first = budget.settle(world.store, r.usage_id, budget.Outcome("COMPLETED", cost_micros=10**9, claims=3))
    assert first["cost_micros"] == 500 and first["status"] == "COMPLETED"                          # a settlement can never exceed what the cap admitted
    for outcome in (budget.Outcome("FAILED", cost_micros=1), budget.Outcome("COMPLETED", cost_micros=499), budget.Outcome("REFUSED")):
        again = budget.settle(world.store, r.usage_id, outcome)
        assert again == first
    assert budget.summary(world.store)["totals"]["day"][1] == 500


def test_a_crashed_or_hung_request_is_charged_in_full_when_its_reservation_expires(world, monkeypatch):
    # One fixed mid-day instant (the trusted clock is injected, not the host clock) so the day bucket cannot roll over between reserve, expiry and the check.
    start = datetime(2026, 11, 4, 10, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(policy, "now", lambda: start)
    r = budget.reserve(world.store, "ANSWER", 700, ai_mode="MOCK", provider_id="x")
    assert budget.summary(world.store)["totals"]["day"][2] == 700
    monkeypatch.setattr(policy, "now", lambda: start + timedelta(seconds=budget.reservation_seconds() + 1))
    summary = budget.summary(world.store)
    row = next(x for x in summary["rows"] if x["usage_id"] == r.usage_id)
    assert row["status"] == "EXPIRED_CHARGED" and row["cost_micros"] == 700 and summary["in_flight"] == 0
    assert summary["totals"]["day"][0] == "2026-11-04" and summary["totals"]["day"][1] == 700           # unconditional: the expired reservation is charged to its own day
    late = budget.settle(world.store, r.usage_id, budget.Outcome("COMPLETED", cost_micros=0))
    assert late["status"] == "EXPIRED_CHARGED" and late["cost_micros"] == 700                          # a late settlement cannot refund a crash


def test_an_unexpected_failure_inside_the_pipeline_is_settled_and_charged_not_leaked(world, monkeypatch):
    use(monkeypatch)
    from app.ai import service
    monkeypatch.setattr(service.ev, "compose", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom with secret-looking-text")))
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    r = world.client.post(URL + "/answer", json={"session_id": plan["session_id"], "plan_id": plan["plan_id"]})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "ASSISTANT_INTERNAL_ERROR" and "boom" not in r.text
    row = last(world)
    assert row["status"] == "FAILED" and row["cost_micros"] == budget.price(budget.POLICY.max_input_tokens, budget.POLICY.max_output_tokens, PRICE_IN, PRICE_OUT)
    assert usage(world)["in_flight"] == 0


# ---------------------------------------------------------------- fake provider faults (no external request is possible)
class Fault(providers.MockProvider):
    locality = "LOCAL_SIMULATED"
    provider_id = "fault_simulator"
    model_version = "fault-1"
    price_in_per_1k, price_out_per_1k = PRICE_IN, PRICE_OUT
    behaviour = "ok"
    payload = None
    tokens = (200, 100)

    def complete(self, model_input: ModelInput):
        if self.behaviour == "429":
            raise providers.ProviderRateLimited()
        if self.behaviour == "500":
            raise providers.ProviderError()
        if self.behaviour == "timeout":
            raise providers.ProviderTimeout()
        if self.behaviour == "boom":
            raise RuntimeError("unexpected simulator failure")
        if self.behaviour == "sleep":
            time.sleep(0.5)
            return super().complete(model_input)
        return providers.ProviderResult(self.payload(model_input) if callable(self.payload) else self.payload, *self.tokens)


def fault(**kw):
    if callable(kw.get("payload")):
        kw["payload"] = staticmethod(kw["payload"])
    return type("F", (Fault,), kw)


@pytest.mark.parametrize("kind,code,charged", [("429", "PROVIDER_RATE_LIMITED", "none"), ("500", "PROVIDER_ERROR", "none"), ("boom", "PROVIDER_ERROR", "none"), ("timeout", "PROVIDER_TIMEOUT", "full"), ("sleep", "PROVIDER_TIMEOUT", "full")])
def test_provider_unavailability_degrades_safely_without_a_second_attempt_or_an_external_call(world, monkeypatch, no_network, kind, code, charged):
    use(monkeypatch, provider_cls=fault(behaviour=kind), provider_timeout_ms=60)
    expected = baseline_ids(world)
    calls = []
    original = providers.call_with_timeout
    monkeypatch.setattr(providers, "call_with_timeout", lambda *a, **k: calls.append(1) or original(*a, **k))
    ans = world.ask("Investigate NSE:AAA", "INVESTIGATE")[1]
    assert len(calls) == 1 and budget.POLICY.automatic_retries == 0                                    # zero automatic retries
    assert ans["ai"]["fallback"] == code and ans["ai"]["mode"] == "NO_AI" and ans["answer"]["model_version"] is None
    assert {c["claim_id"] for c in claims(ans)} == expected                                            # the safe fallback is the deterministic evidence answer
    row = last(world)
    ceiling = budget.price(budget.POLICY.max_input_tokens, budget.POLICY.max_output_tokens, PRICE_IN, PRICE_OUT)
    assert row["status"] == "FALLBACK" and row["cost_micros"] == (ceiling if charged == "full" else 0)
    assert usage(world)["in_flight"] == 0 and no_network == []


def valid(view):
    first = view.evidence[0]
    return {"selections": [{"evidence_id": first.evidence_id, "claim_type": first.allowed_types[0]}], "templates": []}


@pytest.mark.parametrize("name,payload", [
    ("not json object", "I recommend buying AAA."), ("list", []), ("none", None), ("empty object", {}),
    ("free text field", lambda v: {**valid(v), "answer": "AAA will double"}),
    ("free text in selection", lambda v: {"selections": [{"evidence_id": v.evidence[0].evidence_id, "claim_type": v.evidence[0].allowed_types[0], "text": "invented"}], "templates": []}),
    ("fabricated evidence id", {"selections": [{"evidence_id": "ev_" + "0" * 24, "claim_type": "VERIFIED_SOURCE"}], "templates": []}),
    ("malformed evidence id", {"selections": [{"evidence_id": "doc_1; DROP", "claim_type": "VERIFIED_SOURCE"}], "templates": []}),
    ("wrong claim type", lambda v: {"selections": [{"evidence_id": v.evidence[0].evidence_id, "claim_type": "RESEARCH_HYPOTHESIS"}], "templates": []}),
    ("promoted to verified", lambda v: {"selections": [{"evidence_id": next(x for x in v.evidence if x.allowed_types == ["QUANT_MEASUREMENT"]).evidence_id, "claim_type": "VERIFIED_SOURCE"}], "templates": []}),
    ("duplicate selection", lambda v: {"selections": [{"evidence_id": v.evidence[0].evidence_id, "claim_type": v.evidence[0].allowed_types[0]}] * 2, "templates": []}),
    ("unknown template", lambda v: {"selections": [], "templates": [{"template_id": "WRITE_ANYTHING", "claim_type": "MODEL_INFERENCE", "evidence_ids": [v.evidence[0].evidence_id]}]}),
    ("template rule unmet", lambda v: {"selections": [], "templates": [{"template_id": "CONTRADICTION_NOTE", "claim_type": "MODEL_INFERENCE", "evidence_ids": [v.evidence[0].evidence_id]}]}),
    ("template type mismatch", lambda v: {"selections": [], "templates": [{"template_id": "COVERAGE_GAP_NOTE", "claim_type": "RESEARCH_HYPOTHESIS", "evidence_ids": [next(x for x in v.evidence if x.role == "COVERAGE").evidence_id]}]}),
    ("too many claims", lambda v: {"selections": [{"evidence_id": x.evidence_id, "claim_type": x.allowed_types[0]} for x in v.evidence] * 2, "templates": []}),
    ("extra top-level key", lambda v: {**valid(v), "tool_calls": [{"tool": "get_watchlist_alerts"}]}),
])
def test_invalid_structured_model_output_is_rejected_and_replaced_by_the_deterministic_answer(world, monkeypatch, name, payload):
    use(monkeypatch, provider_cls=fault(payload=payload))
    expected = baseline_ids(world)
    ans = world.ask("Investigate NSE:AAA", "INVESTIGATE")[1]
    assert ans["ai"]["fallback"] == "INVALID_MODEL_OUTPUT" and ans["answer"]["model_version"] is None, name
    assert {c["claim_id"] for c in claims(ans)} == expected
    blob = str(ans)
    for forbidden in ("AAA will double", "I recommend", "invented", "WRITE_ANYTHING", "ev_" + "0" * 24):
        assert forbidden not in blob
    row = last(world)
    assert row["status"] == "FALLBACK" and row["claims"] == len(expected)
    assert row["input_tokens"] >= 200 and row["output_tokens"] >= 100
    assert row["cost_micros"] == budget.price(row["input_tokens"], row["output_tokens"], PRICE_IN, PRICE_OUT)  # server-measured size can raise a dishonest provider count
    assert row["cost_micros"] <= budget.price(budget.POLICY.max_input_tokens,budget.POLICY.max_output_tokens,PRICE_IN,PRICE_OUT)


def test_output_above_the_token_cap_is_invalid_and_charged_up_to_the_reservation(world, monkeypatch):
    use(monkeypatch, provider_cls=fault(payload=valid, tokens=(100, 10**6)))
    ans = world.ask("Investigate NSE:AAA", "INVESTIGATE")[1]
    ceiling = budget.price(budget.POLICY.max_input_tokens, budget.POLICY.max_output_tokens, PRICE_IN, PRICE_OUT)
    assert ans["ai"]["fallback"] == "INVALID_MODEL_OUTPUT" and last(world)["cost_micros"] == ceiling


def test_a_valid_selection_from_a_simulated_provider_is_rendered_by_the_server_not_by_the_provider(world, monkeypatch):
    use(monkeypatch, provider_cls=fault(payload=valid))
    ans = world.ask("Investigate NSE:AAA", "INVESTIGATE")[1]
    assert ans["ai"]["fallback"] is None and claims(ans) and ans["answer"]["model_version"] == "fault-1"
    assert any(c["side"] == "CONTRADICTING" for c in claims(ans))  # trusted renderer completes available counterevidence
    assert claims(ans)[0]["rights"]["processing"] == "LOCAL_SIMULATED"


def test_a_provider_declaring_an_external_locality_is_refused_whatever_the_environment_says(world, monkeypatch):
    class External(providers.MockProvider):
        provider_id, locality = "external_openai_like", "EXTERNAL"

    use(monkeypatch, provider_cls=External)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-" + "ab" * 16)
    monkeypatch.setenv("AI_PROVIDER", "openai")
    ans = world.ask("Investigate NSE:AAA", "INVESTIGATE")[1]
    assert ans["ai"]["fallback"] == "PROVIDER_DISABLED" and ans["ai"]["mode"] == "NO_AI" and claims(ans)
    assert all(a.configured() is False for a in providers.EXTERNAL_ADAPTERS.values())
    with pytest.raises(providers.ProviderDisabled):
        providers.EXTERNAL_ADAPTERS["openai"].complete(None)
    full_approval = {"signed_owner_deployment_approval": "sig", "rights": ["third_party_ai"], "credentials_reference": "vault://x", "privacy_assessment": "pia-1", "jurisdiction": "IN", "budget": 1}
    assert policy.evaluate_activation(full_approval).state == "BLOCKED" and policy.evaluate_activation().bypassable_by_environment_or_client is False


def test_the_provider_view_would_withhold_every_item_that_lacks_a_current_third_party_ai_right(world):
    from app.ai.service import execute, ResearchPlan
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    p = ResearchPlan.model_validate(plan["plan"])
    cutoff = datetime.fromisoformat(plan["pins"]["context_cutoff"].replace("Z", "+00:00"))
    _, catalog, _ = execute(p, cutoff, False)
    local = ev.provider_view(catalog, mode="INVESTIGATE", locality="LOCAL_DETERMINISTIC", max_claims=30, max_input_tokens=6000, max_output_tokens=1500, prompt_version="P")
    external = ev.provider_view(catalog, mode="INVESTIGATE", locality="EXTERNAL", max_claims=30, max_input_tokens=6000, max_output_tokens=1500, prompt_version="P")
    assert len(local.evidence) == len(catalog) and external.evidence == [] and all(v.quote is None for v in local.evidence)       # default deny: no grant exists, nothing would leave
    # even with an explicit grant, quotes are only added for simulated local providers; an external view carries identifiers and kinds, and only granted items
    granted = {k: v for k, v in catalog.items() if v.tool == "get_public_sources"}
    for item in granted.values():
        item.ai_third_party = True
    only = ev.provider_view(catalog, mode="INVESTIGATE", locality="EXTERNAL", max_claims=30, max_input_tokens=6000, max_output_tokens=1500, prompt_version="P")
    assert {v.evidence_id for v in only.evidence} == set(granted) and all(v.quote is None for v in only.evidence)


def test_the_model_input_is_bounded_by_the_input_token_cap(world):
    from app.ai.service import execute, ResearchPlan
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    cutoff = datetime.fromisoformat(plan["pins"]["context_cutoff"].replace("Z", "+00:00"))
    _, catalog, _ = execute(ResearchPlan.model_validate(plan["plan"]), cutoff, False)
    small = ev.provider_view(catalog, mode="INVESTIGATE", locality="LOCAL_DETERMINISTIC", max_claims=30, max_input_tokens=120, max_output_tokens=50, prompt_version="P")
    assert 0 < len(small.evidence) < len(catalog)


# ---------------------------------------------------------------- request-scoped bounds
def test_rate_limit_is_enforced_on_the_trusted_clock_and_recovers(world, monkeypatch):
    monkeypatch.setattr(budget, "POLICY", replace(budget.POLICY, requests_per_minute=3))
    for _ in range(3):
        world.plan("Investigate NSE:AAA", "INVESTIGATE")
    r = world.client.post(URL + "/plan", json=world.body("Investigate NSE:AAA"))
    assert r.status_code == 429 and r.json()["detail"]["code"] == "RATE_LIMITED" and r.headers["cache-control"] == "no-store"
    monkeypatch.setattr(policy, "now", lambda: datetime.now(timezone.utc) + timedelta(seconds=61))
    assert world.client.post(URL + "/plan", json=world.body("Investigate NSE:AAA")).status_code == 200


def test_tool_call_and_claim_budgets_bound_retrieval_and_output(world, monkeypatch):
    use(monkeypatch, max_tool_calls=2, max_claims=5)
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    assert plan["plan"]["max_tool_calls"] == 2
    ans = world.answer(plan)
    assert len(claims(ans)) <= 5
    states = {e["tool"]: (e["state"], e["reason_code"]) for e in ans["answer"]["coverage"]}
    assert any(code == "PLANNED_BUDGET_LIMIT" for _, code in states.values()) and ans["state"] in ("PARTIAL", "WITHHELD")
    assert last(world)["tool_calls"] <= 2


def test_a_plan_cannot_recurse_or_reference_a_later_step(world):
    from app.ai.service import execute, ResearchPlan
    plan = world.plan("show strong names", "DISCOVER")
    body = plan["plan"]
    body["steps"][1]["args"]["from_step"] = "s2"                                  # itself
    cutoff = datetime.fromisoformat(plan["pins"]["context_cutoff"].replace("Z", "+00:00"))
    ctx, catalog, coverage = execute(ResearchPlan.model_validate(body), cutoff, False)
    assert next(c for c in coverage if c.step_id == "s2").reason_code == "SELECTOR_UNAVAILABLE" and ctx.calls <= 3
    body["steps"][1]["args"]["from_step"] = "s3"                                  # later step: not yet executed
    _, _, coverage = execute(ResearchPlan.model_validate(body), cutoff, False)
    assert next(c for c in coverage if c.step_id == "s2").reason_code == "SELECTOR_UNAVAILABLE"


def test_an_altered_stored_plan_is_never_executed(world):
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    with sqlite3.connect(world.store.path) as conn:
        text = conn.execute("SELECT plan_json FROM tr_assistant_session").fetchone()[0]
        conn.execute("UPDATE tr_assistant_session SET plan_json = ?", (text.replace("get_coverage", "get_stock_evidence", 1).replace("NSE:AAA", "NSE:BBB"),))
    r = world.client.post(URL + "/answer", json={"session_id": plan["session_id"], "plan_id": plan["plan_id"]})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "STORE_TAMPERED"


def test_optional_gates_are_rechecked_at_execution_not_trusted_from_the_stored_plan(world, monkeypatch):
    plan = world.plan("what alerts are open", "MONITOR", workspace=True)
    assert next(s for s in plan["plan"]["steps"] if s["tool"] == "get_watchlist_alerts")["eligibility"]["state"] == "ELIGIBLE"
    monkeypatch.setenv("TR_ASSISTANT_OPTIONAL", "P13")                           # P14 withdrawn after planning
    r = world.client.post(URL + "/answer", json={"session_id": plan["session_id"], "plan_id": plan["plan_id"]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "CAPABILITY_SCOPE_CHANGED"
    plan2 = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    monkeypatch.setenv("TR_ASSISTANT_OPTIONAL", "")
    denied = world.answer(plan2,status=409)
    assert denied["detail"]["code"] == "CAPABILITY_SCOPE_CHANGED"  # no old-scope operation is honoured
    monkeypatch.setattr(policy, "ACCEPTED_PHASES", {k: v for k, v in policy.ACCEPTED_PHASES.items() if k != "P12"})
    assert world.client.post(URL + "/plan", json=world.body("Investigate NSE:AAA")).status_code == 409


# ---------------------------------------------------------------- operational store: upgrade / downgrade / rollback
def tables(path):
    with sqlite3.connect(path) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def test_upgrade_is_atomic_idempotent_and_rolls_back_on_failure(tmp_path):
    path = tmp_path / "a.sqlite"
    def boom(stage):
        raise RuntimeError("fault at " + stage)
    with pytest.raises(RuntimeError):
        AssistantStore(path, fault=boom).upgrade()
    assert tables(path) == set()                                                      # nothing half-created
    store = AssistantStore(path)
    assert store.state() == "NOT_INITIALISED"
    with pytest.raises(StoreError):
        store.require_active()
    store.upgrade(); store.upgrade()
    assert tables(path) == {"tr_assistant_state", "tr_assistant_session", "tr_assistant_usage"} and store.state() == "ACTIVE"
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM tr_assistant_state").fetchone()[0] == 1       # a repeated upgrade appends nothing


def test_downgrade_is_logical_keeps_rows_and_closes_the_readers(world):
    world.ask("Investigate NSE:AAA", "INVESTIGATE")
    world.store.downgrade()
    assert world.store.state() == "DISABLED"
    r = world.client.get(URL + "/usage")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "STORE_UNAVAILABLE"
    assert world.client.post(URL + "/plan", json=world.body("Investigate NSE:AAA")).status_code == 503
    with sqlite3.connect(world.store.path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM tr_assistant_usage").fetchone()[0] == 2        # nothing was dropped
    world.store.upgrade()
    assert usage(world)["spend"]["day"] and len(usage(world)["recent"]) == 2                     # the rollback is reversible and the history is intact
    assert world.client.get("/api/v2/assistant/capabilities").status_code == 200


def test_sessions_can_be_wiped_for_rollback_without_touching_usage(world):
    world.plan("Investigate NSE:AAA"); world.plan("Investigate NSE:AAA")
    assert world.store.wipe_sessions() == 2 and usage(world)["active_sessions"] == 0 and len(usage(world)["recent"]) == 2


def test_usage_history_is_append_only_and_settled_rows_are_immutable(world):
    world.ask("Investigate NSE:AAA", "INVESTIGATE")
    with sqlite3.connect(world.store.path) as conn:
        for sql in ("DELETE FROM tr_assistant_usage", "UPDATE tr_assistant_usage SET cost_micros = 0", "UPDATE tr_assistant_usage SET day = '2020-01-01'", "DELETE FROM tr_assistant_state",
                    "UPDATE tr_assistant_state SET active = 0"):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(sql)


def test_a_tampered_store_is_refused(world):
    with sqlite3.connect(world.store.path) as conn:
        conn.execute("DROP TRIGGER tr_p19_usage_no_delete")
    r = world.client.get(URL + "/usage")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "STORE_TAMPERED"


def test_foreign_tables_block_the_upgrade_and_nothing_migrates_at_import_or_startup(tmp_path, monkeypatch):
    path = tmp_path / "foreign.sqlite"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE scan_results (id INTEGER)")
    with pytest.raises(StoreError) as exc:
        AssistantStore(path).upgrade()
    assert exc.value.code == "FOREIGN_TABLES_PRESENT" and tables(path) == {"scan_results"}
    from app.ai.store import configured_store
    missing = tmp_path / "never-created.sqlite"
    monkeypatch.setenv("TR_ASSISTANT_DB_PATH", str(missing))
    with pytest.raises(StoreError):
        configured_store()
    assert not missing.exists()                                                       # resolving the store never creates or migrates it
    for bad in ("relative.sqlite", str(tmp_path / "public" / "x.sqlite")):
        monkeypatch.setenv("TR_ASSISTANT_DB_PATH", bad)
        with pytest.raises(StoreError):
            configured_store()
