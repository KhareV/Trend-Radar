"""P19 API contract: default-off gate before body parsing, strict request shapes, secret refusal without echo, sessions, transport bounds, OpenAPI."""
from __future__ import annotations

import base64
import json
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.ai import budget, policy
from app.ai.contracts import AnswerResponse, CapabilitiesResponse, PlanResponse, UsageResponse
from tests.p14_fixture import KEY
from tests.p19_fixtures import SOURCE_STATE, URL, claims, digest_files, no_network, world  # noqa: F401
from tests.p19_world import make_app

ROUTES = (("GET", "/capabilities"), ("POST", "/plan"), ("POST", "/answer"), ("GET", "/usage"), ("DELETE", "/sessions/ses_" + "a" * 32), ("GET", "/sessions/ses_" + "a" * 32 + "/citations/ev_" + "b" * 24))


def disabled_client(monkeypatch, **env):
    for name in ("AI_ENABLED", "TR_ASSISTANT_FIXTURE_MODE", "TR_ASSISTANT_DB_PATH"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return TestClient(make_app())


@pytest.mark.parametrize("env", [{}, {"AI_ENABLED": "true"}, {"TR_ASSISTANT_FIXTURE_MODE": "1"}, {"AI_ENABLED": "false", "TR_ASSISTANT_FIXTURE_MODE": "1"},
                                 {"AI_ENABLED": "true", "TR_ASSISTANT_FIXTURE_MODE": "0"}, {"AI_ENABLED": "no", "TR_ASSISTANT_FIXTURE_MODE": "true"}])
def test_every_route_is_refused_before_the_body_is_read_when_either_switch_is_off(monkeypatch, env):
    client = disabled_client(monkeypatch, **env)
    for method, path in ROUTES:
        r = client.request(method, URL + path, content=b"{not json" if method == "POST" else None, headers={"content-type": "application/json"})
        assert r.status_code == 403 and r.json() == {"detail": {"schema_version": "P19_V1", "code": "ASSISTANT_DISABLED"}} and r.headers["cache-control"] == "no-store", (method, path)
    # not even a missing length / wrong content type / oversize body changes the answer: the gate runs first
    assert client.post(URL + "/plan", content=b"x" * 100_000, headers={"content-type": "text/plain"}).status_code == 403


def test_provider_keys_and_provider_names_never_activate_anything(world, monkeypatch, no_network):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "AZURE_OPENAI_API_KEY", "GOOGLE_API_KEY", "AI_API_KEY"):
        monkeypatch.setenv(name, "sk-test-" + "x1" * 20)
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("TR_ASSISTANT_PROVIDER", "openai")
    cap = world.client.get(URL + "/capabilities").json()
    assert cap["ai_mode"] == "NO_AI" and cap["provider"]["provider_id"] == "none" and cap["provider"]["requested_provider_ignored"] is True
    assert set(cap["provider"]["external_adapters"].values()) == {"DISABLED_UNCONFIGURED"}
    act = cap["provider"]["external_activation"]
    assert act["state"] == "BLOCKED" and act["bypassable_by_environment_or_client"] is False and any("signed owner deployment approval" in x for x in act["required_for_future_activation"])
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE", ai=True)
    assert plan["ai_mode"] == "NO_AI" and plan["ai_consented"] is False
    ans = world.answer(plan)
    assert ans["ai"]["mode"] == "NO_AI" and ans["ai"]["fallback"] == "NO_AI_MODE" and ans["answer"]["model_version"] is None and ans["ai"]["model_version"] is None
    # a client flag cannot open it either: consent is a request preference, never an authorisation
    r = world.client.post(URL + "/plan", json={**world.body("Investigate NSE:AAA"), "provider": "openai", "api_key": "x"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "INVALID_REQUEST"
    assert no_network == []


def test_capabilities_lists_exactly_the_ten_read_only_tools_and_the_four_modes(world):
    cap = CapabilitiesResponse.model_validate(world.client.get(URL + "/capabilities").json())
    assert [t.policy.tool_id for t in cap.tools] == ["search_screen_ast", "get_stock_evidence", "get_issuer_financials", "get_event_evidence", "get_public_sources", "get_coverage",
                                                     "get_relationships", "get_watchlist_alerts", "run_existing_research", "read_event_studies"]
    assert all(t.policy.read_only is True for t in cap.tools)
    assert [m.mode for m in cap.modes] == ["DISCOVER", "INVESTIGATE", "EXPLAIN", "MONITOR"]
    state = {t.policy.tool_id: (t.available, t.state) for t in cap.tools}
    assert state["get_relationships"] == (True, "AVAILABLE") and state["get_watchlist_alerts"] == (True, "AVAILABLE")
    assert state["run_existing_research"] == (False, "CAPABILITY_DISABLED") and state["read_event_studies"] == (False, "CAPABILITY_DISABLED")
    alerts = next(t for t in cap.tools if t.policy.tool_id == "get_watchlist_alerts").policy
    assert alerts.tenant_scope == "SERVER_BOUND_FIXTURE_WORKSPACE" and alerts.required_phase == "P14"
    assert cap.authentication == "NOT_PRODUCTION_AUTHENTICATION_SINGLE_USER_DISPOSABLE_FIXTURE" and cap.rights_mode == "SYNTHETIC_ONLY"
    assert cap.limits.automatic_retries == 0 and cap.limits.spend_unit == "SYNTHETIC_MICRO_UNITS"


def test_the_fixture_workspace_key_is_never_exposed(world):
    for path in ("/capabilities", "/usage"):
        assert KEY not in world.client.get(URL + path).text


GOOD = {"question": "Investigate NSE:AAA", "mode": "INVESTIGATE"}


@pytest.mark.parametrize("patch,code", [
    ({"mode": "investigate"}, "INVALID_REQUEST"), ({"mode": "TRADE"}, "INVALID_REQUEST"), ({"question": "ab"}, "INVALID_REQUEST"), ({"question": "x" * 1001}, "INVALID_REQUEST"),
    ({"question": "   "}, "INVALID_REQUEST"), ({"question": 5}, "INVALID_REQUEST"),
    ({"as_of": "2026-11-01T12:00:00"}, "INVALID_REQUEST"), ({"as_of": "2026-11-01"}, "INVALID_REQUEST"), ({"as_of": 1793600000}, "INVALID_REQUEST"), ({"as_of": "not a date"}, "INVALID_REQUEST"),
    ({"as_of": "2999-01-01T00:00:00Z"}, "AS_OF_IN_FUTURE"), ({"additional_context": {"cutoff": "2999-01-01T00:00:00Z"}}, "AS_OF_IN_FUTURE"),
    ({"additional_context": {"cutoff": "2026-11-01T00:00:00Z"}, "as_of": "2026-10-01T00:00:00Z"}, "INVALID_COMBINATION"),
    ({"additional_context": {"sectors": ["Technology"]}}, "INVALID_COMBINATION"),
    ({"additional_context": {"sectors": ["Tech"], "excluded_industries": ["Tech"]}, "mode": "DISCOVER"}, "INVALID_COMBINATION"),
    ({"mode": "EXPLAIN", "selected_universe": ["A", "B", "C", "D"]}, "INVALID_COMBINATION"), ({"selected_universe": ["A"] * 26}, "INVALID_REQUEST"),
    ({"selected_universe": ["NSE:AAA; DROP TABLE x"]}, "INVALID_REQUEST"), ({"selected_universe": ["../../etc/passwd"]}, "INVALID_REQUEST"),
    ({"additional_context": {"horizon": "FOREVER"}}, "INVALID_REQUEST"), ({"additional_context": {"risk_emphasis": "YOLO"}}, "INVALID_REQUEST"),
    ({"additional_context": {"source_priorities": ["TWITTER"]}}, "INVALID_REQUEST"), ({"additional_context": {"notes": "n" * 1001}}, "INVALID_REQUEST"),
    ({"additional_context": {"securities": ["x"] * 26}}, "INVALID_REQUEST"), ({"additional_context": {"unknown": 1}}, "INVALID_REQUEST"),
    ({"consent_flags": {"ai_processing": "yes"}}, "INVALID_REQUEST"), ({"consent_flags": {"ai_processing": 1}}, "INVALID_REQUEST"), ({"consent_flags": {"root": True}}, "INVALID_REQUEST"),
    ({"workspace_id": "w1"}, "INVALID_REQUEST"), ({"workspace_key": KEY}, "INVALID_REQUEST"), ({"tools": ["get_coverage"]}, "INVALID_REQUEST"), ({"steps": []}, "INVALID_REQUEST"),
    ({"rights": {"third_party_ai": True}}, "INVALID_REQUEST"), ({"sql": "select 1"}, "INVALID_REQUEST"), ({"url": "http://example.com"}, "INVALID_REQUEST"),
])
def test_strict_request_validation_with_generic_errors_that_never_echo_input(world, patch, code):
    body = {**GOOD, **patch}
    r = world.client.post(URL + "/plan", json=body)
    assert r.status_code == 422 and r.json() == {"detail": {"schema_version": "P19_V1", "code": code}} and r.headers["cache-control"] == "no-store", r.text
    assert "input" not in r.text and "loc" not in r.text


def test_valid_aware_instants_in_any_offset_are_normalised_to_utc(world):
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE", as_of="2026-11-04T05:00:00+05:30")
    assert plan["pins"]["context_cutoff"].startswith("2026-11-03T23:30:00")
    assert world.plan("Investigate NSE:AAA", "INVESTIGATE", as_of="2026-11-04T05:00:00.5Z")["pins"]["context_cutoff"].startswith("2026-11-04T05:00:00.5")


@pytest.mark.parametrize("headers,content,code,status", [
    ({"content-type": "application/json"}, b"x" * 20_000, "BODY_TOO_LARGE", 413),
    ({"content-type": "text/plain"}, b"{}", "JSON_REQUIRED", 415),
    ({"content-type": "application/x-www-form-urlencoded"}, b"a=b", "JSON_REQUIRED", 415),
    ({"content-type": "application/json", "content-length": "12abc"}, b"{}", "BAD_CONTENT_LENGTH", 400),
    ({"content-type": "application/json", "transfer-encoding": "chunked"}, iter([b"{}"]), "LENGTH_REQUIRED", 411),
])
def test_transport_bounds(world, headers, content, code, status):
    r = world.client.post(URL + "/plan", content=content, headers=headers)
    assert (r.status_code, r.json()["detail"]["code"]) == (status, code) and r.headers["cache-control"] == "no-store"


def test_malformed_json_is_a_generic_422_when_enabled(world):
    r = world.client.post(URL + "/plan", content=b'{"question": "x", ', headers={"content-type": "application/json"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "INVALID_REQUEST" and "question" not in r.text


SECRETS = [
    "my key is sk-live_abcdefghijklmnop1234", "Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345", "use token=abcd1234efgh5678 now", "AKIAABCDEFGHIJKLMNOP",
    "-----BEGIN RSA PRIVATE KEY----- MIIEow", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop", f"workspace key {KEY}", "X-TR-Workspace: whatever",
    base64.b64encode(b"api_key=supersecretvalue123").decode(), "api%5Fkey%3Dsupersecretvalue123", "https://user:pass1234@host.example/path", "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
    "password: hunter2hunter2", "secret = 0123456789abcdef", "Zk9Qw3Lm7Xv2Bn8Ty5Rc1Hd4Jf6Gs0Pa",
]
PERSONAL = ["email me at analyst@example.com", "my PAN is ABCDE1234F", "call +91 98765 43210 about it", "reach me on 9876543210 please"]


@pytest.mark.parametrize("secret", SECRETS)
@pytest.mark.parametrize("field", ["question", "notes"])
def test_secrets_in_the_question_or_context_are_refused_without_echo_log_or_storage(world, caplog, secret, field):
    caplog.set_level(logging.DEBUG)
    before = digest_files(world.root, *SOURCE_STATE)
    body = {**GOOD, "question": f"Investigate NSE:AAA {secret}"} if field == "question" else {**GOOD, "additional_context": {"notes": secret}}
    r = world.client.post(URL + "/plan", json=body)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "SECRET_DETECTED", r.text
    assert secret not in r.text and secret[:12] not in r.text
    assert secret not in caplog.text and secret[:12] not in caplog.text
    assert secret.encode() not in (world.root / "assistant.sqlite").read_bytes()
    assert world.client.get(URL + "/usage").json()["recent"] == []                # a refused request leaves no usage row and no session
    assert digest_files(world.root, *SOURCE_STATE) == before


@pytest.mark.parametrize("text", PERSONAL)
def test_personal_data_in_the_question_or_notes_is_refused_without_echo(world, caplog, text):
    caplog.set_level(logging.DEBUG)
    for body in ({**GOOD, "question": f"Investigate NSE:AAA {text}"}, {**GOOD, "additional_context": {"notes": text}}):
        r = world.client.post(URL + "/plan", json=body)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "PERSONAL_DATA_DETECTED" and text not in r.text and text not in caplog.text


def test_analyst_notes_are_used_for_nothing_and_never_persisted_or_echoed(world, caplog):
    caplog.set_level(logging.DEBUG)
    note = "prefer defensive balance sheets zebra-marker-7731"
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE", additional_context={"notes": note, "horizon": "LONG", "risk_emphasis": "LOW"})
    ans = world.answer(plan)
    assert plan["notes_received"] is True
    for payload in (json.dumps(plan), json.dumps(ans), caplog.text, world.client.get(URL + "/usage").text):
        assert "zebra-marker-7731" not in payload
    assert b"zebra-marker-7731" not in (world.root / "assistant.sqlite").read_bytes()
    assert any("discarded" in a for a in plan["plan"]["assumptions"])
    assert plan["plan"]["preferences"] == {"horizon": "LONG", "risk_emphasis": "LOW", "source_priorities": []}
    # the question text itself is not stored either
    assert b"Investigate NSE:AAA" not in (world.root / "assistant.sqlite").read_bytes()


def test_session_lifecycle_is_bearer_scoped_bounded_and_deletable(world, monkeypatch):
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    assert plan["session_id"].startswith("ses_") and plan["plan_id"].startswith("pln_") and len(plan["plan_hash"]) == 64
    created, expires = (datetime.fromisoformat(plan[k].replace("Z", "+00:00")) for k in ("created_at", "expires_at"))
    assert expires - created == timedelta(seconds=budget.POLICY.session_ttl_seconds)
    r = world.client.post(URL + "/answer", json={"session_id": plan["session_id"], "plan_id": "pln_" + "0" * 32})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "PLAN_MISMATCH"
    r = world.client.post(URL + "/answer", json={"session_id": "ses_" + "0" * 32, "plan_id": plan["plan_id"]})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "SESSION_NOT_FOUND"
    r = world.client.post(URL + "/answer", json={"session_id": plan["session_id"], "plan_id": plan["plan_id"], "steps": [{"tool": "get_coverage"}]})
    assert r.status_code == 422                                                       # nothing about execution is client-controllable
    world.answer(plan)
    assert world.client.delete(URL + f"/sessions/{plan['session_id']}").json() == {"schema_version": "P19_V1", "deleted": True, "spend_counters_reset": False}
    assert world.client.delete(URL + f"/sessions/{plan['session_id']}").json()["deleted"] is False
    assert world.client.post(URL + "/answer", json={"session_id": plan["session_id"], "plan_id": plan["plan_id"]}).status_code == 404
    assert world.client.delete(URL + "/sessions/not-a-session").status_code == 422
    # expiry follows the trusted server clock
    plan2 = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    monkeypatch.setattr(policy, "now", lambda: datetime.now(timezone.utc) + timedelta(seconds=budget.POLICY.session_ttl_seconds + 5))
    r = world.client.post(URL + "/answer", json={"session_id": plan2["session_id"], "plan_id": plan2["plan_id"]})
    assert r.status_code == 410 and r.json()["detail"]["code"] == "SESSION_EXPIRED"


def test_retention_opt_out_deletes_the_compiled_plan_after_the_single_answer(world):
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE", retain=False)
    assert plan["retain_session"] is False
    world.answer(plan)
    assert world.client.post(URL + "/answer", json={"session_id": plan["session_id"], "plan_id": plan["plan_id"]}).status_code == 404
    assert world.client.get(URL + "/usage").json()["active_sessions"] == 0


def test_a_session_can_only_be_answered_a_bounded_number_of_times(world):
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    for _ in range(budget.POLICY.max_answers_per_session):
        world.answer(plan)
    assert world.answer(plan, status=409)["detail"]["code"] == "ALREADY_ANSWERED"


def test_session_count_is_bounded_and_deleting_sessions_does_not_reset_usage(world, monkeypatch):
    monkeypatch.setattr(budget, "POLICY", replace(budget.POLICY, max_sessions=2))
    a, b = world.plan("Investigate NSE:AAA"), world.plan("Investigate NSE:AAA")
    assert world.plan("Investigate NSE:AAA", status=429)["detail"]["code"] == "SESSION_LIMIT"
    world.client.delete(URL + f"/sessions/{a['session_id']}")
    world.plan("Investigate NSE:AAA")
    usage = world.client.get(URL + "/usage").json()
    assert usage["requests_last_minute"] >= 4 and usage["active_sessions"] == 2


def test_monitor_mode_is_disabled_without_p14_and_never_downgraded(tmp_path, monkeypatch):
    from tests.p19_world import make_world
    w = make_world(tmp_path, monkeypatch, optional="P13")
    cap = CapabilitiesResponse.model_validate(w.client.get(URL + "/capabilities").json())
    assert {m.mode: (m.available, m.reason_code) for m in cap.modes}["MONITOR"] == (False, "CAPABILITY_DISABLED")
    r = w.client.post(URL + "/plan", json=w.body("what alerts exist", "MONITOR", workspace=True))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "MODE_UNAVAILABLE"
    assert w.client.post(URL + "/plan", json=w.body("Investigate NSE:AAA")).status_code == 200            # the other modes are unaffected


def test_existing_workstation_routes_are_unaffected_by_the_assistant(world, monkeypatch, tmp_path):
    from app.main import app
    client = ops_client(app, tmp_path, monkeypatch)
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/api/v2/serving/status").status_code in (200, 403, 404, 503)
    monkeypatch.delenv("AI_ENABLED")
    assert client.get("/health").status_code == 200
    assert TestClient(make_app()).get(URL + "/capabilities").status_code == 403


def test_openapi_documents_every_route_with_typed_success_and_error_schemas(world):
    spec = world.app.openapi()
    assert spec["openapi"].startswith("3.1")
    paths = {p: set(v) for p, v in spec["paths"].items() if p.startswith(URL)}
    assert paths == {URL + "/capabilities": {"get"}, URL + "/plan": {"post"}, URL + "/answer": {"post"}, URL + "/usage": {"get"}, URL + "/sessions/{session_id}": {"delete"},
                     URL + "/sessions/{session_id}/citations/{evidence_id}": {"get"}}
    plan = spec["paths"][URL + "/plan"]["post"]
    assert plan["requestBody"]["content"]["application/json"]["schema"]["$ref"].endswith("/ResearchRequest")
    assert plan["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/PlanResponse")
    assert all(code in plan["responses"] for code in ("403", "411", "413", "415", "422", "429", "503"))
    schemas = spec["components"]["schemas"]
    assert {"ResearchRequest", "PlanResponse", "AnswerResponse", "AnswerRequest", "CapabilitiesResponse", "UsageResponse", "DeleteResponse", "CitationResponse"} <= set(schemas)
    assert "additionalProperties" in schemas["ResearchRequest"] and schemas["ResearchRequest"]["additionalProperties"] is False


def test_main_application_mounts_the_router_with_the_same_gate_if_the_primary_has_wired_it(monkeypatch, tmp_path):
    from app.main import app
    assert URL + "/plan" in app.openapi()["paths"], "assistant router must be mounted"
    for name in ("AI_ENABLED", "TR_ASSISTANT_FIXTURE_MODE"):
        monkeypatch.delenv(name, raising=False)
    r = ops_client(app, tmp_path, monkeypatch).post(URL + "/plan", content=b"{broken", headers={"content-type": "application/json"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "ASSISTANT_DISABLED"


def test_usage_and_plan_and_answer_responses_validate_against_their_contracts(world):
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    PlanResponse.model_validate(plan)
    ans = AnswerResponse.model_validate(world.answer(plan))
    usage = UsageResponse.model_validate(world.client.get(URL + "/usage").json())
    assert usage.stores_prompts_or_source_text is False and {r.kind for r in usage.recent} == {"PLAN", "ANSWER"}
    assert ans.versions["budget"] == "P19_BUDGET_V1"
    dumped = json.dumps(usage.model_dump(mode="json"))
    assert "Investigate" not in dumped and all(c.text not in dumped for c in ans.answer.claims)      # usage holds identifiers, versions and counts only


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
