"""P19 tool gateway: exact read-only allow-list, per-phase capability gates, optional P13/P14/P16/P17 tools, purity, degraded states."""
from __future__ import annotations

import ast
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.ai import evidence as ev, planner, policy, tools
from app.ai.contracts import (BASE_TOOLS, OPTIONAL_TOOLS, CapabilitiesResponse, CoverageArgs, CoverageStep, Eligibility, RelationshipsArgs, RelationshipsStep, ResearchPlan, RightRequirement,
                              StepLimits, StoredResearchArgs, StoredResearchStep)
from app.ai.service import execute
from tests.p19_fixtures import SOURCE_STATE, URL, claims, digest_files, no_network, world  # noqa: F401
from tests.p19_world import make_world

UTC = timezone.utc
FORBIDDEN_NAMES = {"run_test", "reproduce", "evaluate_workspace", "reserve_test", "append_many", "stage_payload", "create_run", "ingest_and_normalize", "normalize_document", "set_rules", "put_rules",
                   "set_consent", "put_consent", "deliver", "erase", "unsubscribe", "run_full_scan", "urlopen", "executescript", "popen", "system", "eval", "exec", "__import__", "open_for_write",
                   "write_text", "write_bytes", "unlink", "rmtree", "send", "sendmail", "post", "put", "patch"}
LAB_MUTATORS = {"register", "lock", "search"}           # forbidden only as attribute calls on the lab / study services


def step_common(tool, reason="test"):
    return dict(step_id="s1", reason=reason, eligibility=Eligibility(state="ELIGIBLE"), right_requirements=[RightRequirement(operation="display", asset_field="excerpt")], limits=StepLimits(max_results=10, timeout_ms=5000))


def cutoff_of(plan):
    return datetime.fromisoformat(plan["pins"]["context_cutoff"].replace("Z", "+00:00"))


def test_the_allow_list_is_exactly_ten_read_only_tools():
    assert set(tools.TOOLS) == set(BASE_TOOLS) | set(OPTIONAL_TOOLS) and len(tools.TOOLS) == 10
    assert tuple(policy.ALL_TOOLS) == BASE_TOOLS + tuple(OPTIONAL_TOOLS) == ("search_screen_ast", "get_stock_evidence", "get_issuer_financials", "get_event_evidence", "get_public_sources", "get_coverage",
                                                                             "get_relationships", "get_watchlist_alerts", "run_existing_research", "read_event_studies")
    assert OPTIONAL_TOOLS == {"get_relationships": "P13", "get_watchlist_alerts": "P14", "run_existing_research": "P16", "read_event_studies": "P17"}
    for tool in policy.ALL_TOOLS:
        p = policy.tool_policy(tool)
        assert p.read_only is True and p.rights_scope and p.budget.max_calls_per_request >= 1 and p.required_phase in policy.ACCEPTED_PHASES


def test_no_write_exec_network_or_file_primitive_is_reachable_from_the_gateway_or_its_siblings():
    root = Path(__file__).resolve().parents[1] / "app" / "ai"
    offenders = []
    for path in sorted(root.glob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
            if path.name in ("tools.py", "evidence.py", "planner.py", "providers.py", "policy.py", "safety.py") and name in FORBIDDEN_NAMES:
                offenders.append((path.name, name, node.lineno))
            if path.name == "tools.py" and isinstance(node, ast.Attribute) and node.attr in LAB_MUTATORS and isinstance(node.value, ast.Name) and node.value.id in ("lab_service", "study_service", "lab"):
                offenders.append((path.name, node.attr, node.lineno))
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                modules = [a.name for a in node.names] + ([node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
                bad = [m for m in modules if m and m.split(".")[0] in ("httpx", "requests", "urllib", "urllib3", "http", "socket", "aiohttp", "openai", "anthropic", "boto3", "subprocess", "ssl", "ftplib",
                                                                       "smtplib", "websockets", "grpc", "google", "azure")]
                if bad:
                    offenders.append((path.name, "import", bad))
    assert offenders == []


def test_credentials_are_never_read_by_the_package():
    root = Path(__file__).resolve().parents[1] / "app" / "ai"
    allowed = {"AI_ENABLED", "TR_ASSISTANT_FIXTURE_MODE", "TR_ASSISTANT_PROVIDER", "TR_ASSISTANT_OPTIONAL", "TR_ASSISTANT_FIXTURE_WORKSPACE", "TR_ASSISTANT_DB_PATH", "TR_EVENT_STUDIES_FIXTURE_MODE"}
    seen = set()
    for path in root.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, (ast.Attribute, ast.Name)) and getattr(node.func, "attr", getattr(node.func, "id", "")) in ("getenv", "get", "environ"):
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and node.args[0].value.isupper():
                    seen.add(node.args[0].value)
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "environ" and isinstance(node.slice, ast.Constant):
                seen.add(node.slice.value)
    assert seen <= allowed, seen - allowed
    assert not any(any(k in name for k in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")) for name in seen)


# ---------------------------------------------------------------- per-phase capability gates
@pytest.mark.parametrize("missing", ["P08", "P09", "P11", "P12"])
def test_each_mandatory_prerequisite_gates_the_whole_feature(world, monkeypatch, missing):
    monkeypatch.setattr(policy, "ACCEPTED_PHASES", {k: v for k, v in policy.ACCEPTED_PHASES.items() if k != missing})
    cap = CapabilitiesResponse.model_validate(world.client.get(URL + "/capabilities").json())
    assert all(not m.available and m.reason_code == "PREREQUISITES_NOT_ACCEPTED" for m in cap.modes) and all(not t.available for t in cap.tools)
    r = world.client.post(URL + "/plan", json=world.body("Investigate NSE:AAA"))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "PREREQUISITES_NOT_ACCEPTED"


@pytest.mark.parametrize("phase,tool", [("P13", "get_relationships"), ("P14", "get_watchlist_alerts"), ("P16", "run_existing_research"), ("P17", "read_event_studies")])
def test_each_optional_capability_needs_its_phase_and_its_own_independent_gate(world, monkeypatch, phase, tool):
    def state():
        return {t.policy.tool_id: (t.available, t.state) for t in CapabilitiesResponse.model_validate(world.client.get(URL + "/capabilities").json()).tools}[tool]

    monkeypatch.setenv("TR_ASSISTANT_OPTIONAL", phase)
    probed = state()
    assert probed in ((True, "AVAILABLE"), (False, "STORE_UNAVAILABLE"))                         # P16/P17 stores are not configured in this world
    monkeypatch.setenv("TR_ASSISTANT_OPTIONAL", "")
    assert state() == (False, "CAPABILITY_DISABLED")                                              # an accepted phase is not an enabled capability
    monkeypatch.setenv("TR_ASSISTANT_OPTIONAL", phase)
    monkeypatch.setattr(policy, "ACCEPTED_PHASES", {k: v for k, v in policy.ACCEPTED_PHASES.items() if k != phase})
    assert state() == (False, "PHASE_NOT_ACCEPTED")                                               # an enabled capability of a non-accepted phase
    assert tools.gate(tool, True) == "PHASE_NOT_ACCEPTED"


def test_a_disabled_optional_tool_never_reaches_the_underlying_service(world, monkeypatch):
    from app.context import relationship_service
    from app.monitoring import engine
    def forbidden(*a, **k):
        raise AssertionError("underlying service must not be called while the capability is off")
    monkeypatch.setattr(relationship_service, "explore", forbidden)
    monkeypatch.setattr(engine, "list_alerts", forbidden)
    monkeypatch.setenv("TR_ASSISTANT_OPTIONAL", "")
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    rel = next(s for s in plan["plan"]["steps"] if s["tool"] == "get_relationships")
    assert rel["eligibility"] == {"state": "UNAVAILABLE", "reason_code": "CAPABILITY_DISABLED"}
    ans = world.answer(plan)
    assert next(e for e in ans["answer"]["coverage"] if e["tool"] == "get_relationships")["state"] == "DISABLED"
    assert {u["tool"] for u in ans["unavailable"]} >= {"get_relationships", "get_watchlist_alerts", "run_existing_research", "read_event_studies"} and claims(ans)


def test_p17_absent_the_base_copilot_still_answers_every_base_mode(world):
    assert policy.optional_enabled() == {"P13", "P14"} and "P17" not in policy.optional_enabled()
    for question, mode in (("show strong names", "DISCOVER"), ("Investigate NSE:AAA", "INVESTIGATE"), ("Explain NSE:AAA", "EXPLAIN")):
        ans = world.ask(question, mode)[1]
        assert claims(ans) and ans["state"] in ("ANSWERED", "PARTIAL")
    study = world.plan("show the event study exp_" + "0" * 24 + " for NSE:AAA", "INVESTIGATE")
    step = next(s for s in study["plan"]["steps"] if s["tool"] == "read_event_studies")
    assert step["eligibility"]["state"] == "UNAVAILABLE" and step["eligibility"]["reason_code"] == "CAPABILITY_DISABLED"
    ans = world.answer(study)
    assert claims(ans) and any(u["tool"] == "read_event_studies" for u in ans["unavailable"])


# ---------------------------------------------------------------- optional tools, positive paths
def test_p13_relationships_are_sourced_or_labelled_hypotheses_with_counter_channels(world):
    plan, ans = world.ask("Investigate NSE:AAA", "INVESTIGATE")
    rel = [c for c in claims(ans) if c["source_refs"][0]["tool"] == "get_relationships"]
    assert rel and rel[0]["claim_type"] == "VERIFIED_SOURCE" and rel[0]["source_refs"][0]["quote"] and "magnitude is unestimated" in rel[0]["text"]
    assert any("not causation" in x for x in rel[0]["limitations"])
    step = RelationshipsStep(tool="get_relationships", **step_common("get_relationships"), args=RelationshipsArgs(entity_id="sector:TECH", as_known_at=cutoff_of(plan), scan_run_id=plan["pins"]["scan_run_id"],
                                                                                                                  manifest_sha256=plan["pins"]["manifest_sha256"], max_hops=1, max_nodes=20))
    ctx, catalog, coverage = execute(ResearchPlan.model_validate({**plan["plan"], "steps": [step.model_dump(mode="json")]}), cutoff_of(plan), False)
    hypotheses = [i for i in catalog.values() if i.direct_type == "RESEARCH_HYPOTHESIS"]
    assert hypotheses and all(i.kind == "RELATIONSHIP" and i.limitations and i.meta["counter"] for i in hypotheses)
    selection = ev.deterministic_selection(catalog, max_claims=30, include_templates=True, mode="INVESTIGATE", coverage_incomplete=False)
    rendered = ev.compose(catalog, selection, checked_at=cutoff_of(plan), processing="LOCAL_DETERMINISTIC")
    channel = [c for c in rendered if c.template_id == "HYPOTHESIS_CHANNEL"]
    assert channel and channel[0].claim_type == "RESEARCH_HYPOTHESIS" and channel[0].text.startswith("Unverified hypothesis") and "no magnitude estimated" in channel[0].text


def test_p14_alert_tool_is_read_only_and_cannot_evaluate_acknowledge_or_deliver(world, monkeypatch):
    from app.monitoring import delivery, engine
    def forbidden(*a, **k):
        raise AssertionError("a mutating monitoring function was reached")
    for name in ("evaluate_workspace", "act", "set_rules"):
        monkeypatch.setattr(engine, name, forbidden)
    monkeypatch.setattr(delivery, "process", forbidden)
    monkeypatch.setattr(delivery, "set_consent", forbidden)
    before = digest_files(world.root, "monitor.db")
    plan, ans = world.ask("what alerts are open for NSE:AAA", "MONITOR", workspace=True)
    assert any(c["source_refs"][0]["tool"] == "get_watchlist_alerts" for c in claims(ans)) and digest_files(world.root, "monitor.db") == before
    drafts = [c for c in claims(ans) if c["template_id"] == "MONITOR_DRAFT"]
    assert drafts and all("has not created, enabled or sent any rule or alert" in c["text"] and c["claim_type"] == "RESEARCH_HYPOTHESIS" for c in drafts)
    assert any("creates, enables and sends nothing" in a for a in plan["plan"]["assumptions"])


def test_the_fixture_workspace_binding_is_server_side_and_required(world, monkeypatch):
    monkeypatch.delenv("TR_ASSISTANT_FIXTURE_WORKSPACE")
    cap = CapabilitiesResponse.model_validate(world.client.get(URL + "/capabilities").json())
    assert {t.policy.tool_id: t.state for t in cap.tools}["get_watchlist_alerts"] == "FIXTURE_WORKSPACE_UNCONFIGURED"
    assert {m.mode: m.available for m in cap.modes}["MONITOR"] is False
    monkeypatch.setenv("TR_ASSISTANT_FIXTURE_WORKSPACE", "too-short")
    assert policy.fixture_workspace() is None


def lab_pair(tmp_path, monkeypatch):
    from tests import p16_world as P16
    from app.research.lab import service as S
    w = P16.lab_world(tmp_path / "p16")
    lab = P16.lab_store(tmp_path / "p16lab", w.clock)
    eid = P16.run_all(S, w, lab, parameter_grid={"top_n": [2]})
    return w, lab, eid, S


def test_p16_stored_result_is_read_without_registering_locking_testing_or_reproducing(world, tmp_path, monkeypatch):
    w16, lab, eid, S = lab_pair(tmp_path, monkeypatch)
    monkeypatch.setattr(tools, "_lab_readers", lambda: (lab, w16.store))
    monkeypatch.setenv("TR_ASSISTANT_OPTIONAL", "P13,P14,P16")
    # a locked, selected-but-untested experiment: reading must not consume the single-use test window
    records_before = [(r["kind"], r["key"]) for r in lab.records(eid)]
    plan = world.plan(f"Investigate NSE:AAA and show stored research {eid}", "INVESTIGATE")
    step = next(s for s in plan["plan"]["steps"] if s["tool"] == "run_existing_research")
    assert step["eligibility"]["state"] == "ELIGIBLE" and step["args"]["experiment_id"] == eid
    ans = world.answer(plan)
    assert next(e for e in ans["answer"]["coverage"] if e["tool"] == "run_existing_research")["reason_code"] == "NO_STORED_TEST_RESULT"
    assert [(r["kind"], r["key"]) for r in lab.records(eid)] == records_before and not lab.records(eid, "TEST_STARTED")
    S.run_test(lab, w16.store, eid)                                           # the owner (not the assistant) evaluates the test
    files = digest_files(tmp_path / "p16lab", "lab.sqlite", "lab.sqlite.checkpoint.json")
    count = len(lab.records(eid))
    ans = world.answer(world.plan(f"Investigate NSE:AAA and show stored research {eid}", "INVESTIGATE"))
    research = [c for c in claims(ans) if c["source_refs"][0]["tool"] == "run_existing_research" and c["source_refs"][0]["record_id"] == eid]
    assert any(c["side"]=="CONTRADICTING" and c["source_refs"][0]["tool"]=="run_existing_research" for c in claims(ans))
    assert len(research) == 1 and research[0]["claim_type"] == "QUANT_MEASUREMENT" and research[0]["scope"]["kind"] == "STUDY"
    assert research[0]["numeric"]["unit"].startswith("total_return") and research[0]["numeric"]["period_type"] == "TEST_WINDOW" and research[0]["numeric"]["period_start"]
    assert "SYNTHETIC_EXAMPLE" in research[0]["scope"]["note"] and any("not evidence of predictive power" in x for x in research[0]["limitations"])
    blob = research[0]["text"].lower()
    assert not any(word in blob for word in ("predict", "significant", "outperform", "alpha", "profit", "will "))
    assert digest_files(tmp_path / "p16lab", "lab.sqlite", "lab.sqlite.checkpoint.json") == files and len(lab.records(eid)) == count
    assert not lab.records(eid, "LOCK")[0]["payload"].get("reproduced")
    # availability at the cutoff
    from app.ai.tools import ToolContext, ToolFailure
    args = StoredResearchArgs(experiment_id=eid, as_known_at=datetime(2026, 1, 1, tzinfo=UTC))
    ctx = ToolContext(cutoff=args.as_known_at, workspace_consent=False, max_calls=5, deadline=time.monotonic() + 30)
    with pytest.raises(ToolFailure) as exc:
        tools.run_existing_research(ctx, StoredResearchStep(tool="run_existing_research", **step_common("run_existing_research"), args=args))
    assert exc.value.code == "RESULT_NOT_AVAILABLE_AT_CUTOFF"
    # the P16 reader refuses a foreign or unknown id with typed codes, never an exception text
    for bad in ("exp_" + "0" * 24,):
        ctx = ToolContext(cutoff=datetime.now(UTC), workspace_consent=False, max_calls=5, deadline=time.monotonic() + 30)
        with pytest.raises(ToolFailure) as exc:
            tools.run_existing_research(ctx, StoredResearchStep(tool="run_existing_research", **step_common("x"), args=StoredResearchArgs(experiment_id=bad, as_known_at=datetime.now(UTC))))
        assert exc.value.state == "UNAVAILABLE" and exc.value.code == "EXPERIMENT_NOT_FOUND"
    # a rights withdrawal makes the stored result unavailable at once
    from app.research.lab import service as lab_service
    monkeypatch.setattr(lab_service, "current_release_allowed", lambda *a, **k: False)
    ans = world.answer(world.plan(f"Investigate NSE:AAA and show stored research {eid}", "INVESTIGATE"))
    assert next(e for e in ans["answer"]["coverage"] if e["tool"] == "run_existing_research")["state"] == "RIGHTS_WITHHELD"
    assert not any(c["source_refs"][0]["tool"] == "run_existing_research" for c in claims(ans))


def test_p17_stored_event_study_is_read_only_and_a_p16_id_is_not_a_study(world, tmp_path, monkeypatch):
    from tests import p17_world as P17
    from app.research.event_study import service as S
    from app.finance.service import EvidenceAccess
    w17 = P17.study_world(tmp_path / "p17")
    lab_dir = tmp_path / "p17" / "p17-lab"
    monkeypatch.setattr(S, "current_evidence_provider", lambda archive: w17.current_evidence())
    monkeypatch.setattr(S, "source_export_provider", lambda archive, expected: S.evidence_export_allowed(EvidenceAccess(w17.sourceenv.store, w17.sourceenv.blobs, w17.sourceenv.registry, w17.clock()),
                                                                                                         w17.current_evidence(), expected))
    sid = S.register(w17.lab, w17.archive, w17.spec)["study_id"]
    S.lock(w17.lab, w17.archive, sid)
    v = S.search(w17.lab, w17.archive, sid)
    monkeypatch.setattr(tools, "_lab_readers", lambda: (w17.lab, w17.archive))
    monkeypatch.setenv("TR_ASSISTANT_OPTIONAL", "P13,P14,P16,P17")
    monkeypatch.setenv("TR_EVENT_STUDIES_FIXTURE_MODE", "1")
    question = f"Investigate NSE:AAA with the event study {sid}"
    ans = world.answer(world.plan(question, "INVESTIGATE"))
    assert next(e for e in ans["answer"]["coverage"] if e["tool"] == "read_event_studies")["reason_code"] == "NO_STORED_TEST_RESULT"
    assert not w17.lab.records(sid, "TEST_STARTED")                              # the assistant did not consume the locked test window
    assert v["selection"]["selected"], "the controlled fixture must exercise a successful stored-result read"
    S.run_test(w17.lab, w17.archive, sid)
    files = digest_files(lab_dir, "lab.sqlite", "lab.sqlite.checkpoint.json")
    count = len(w17.lab.records(sid))
    ans = world.answer(world.plan(question, "INVESTIGATE"))
    study = [c for c in claims(ans) if c["source_refs"][0]["tool"] == "read_event_studies"]
    assert len(study) == 1 and study[0]["claim_type"] == "QUANT_MEASUREMENT" and study[0]["scope"]["basis"] == "P17_V1"
    assert any("no causal, predictive or investable effect" in x for x in study[0]["limitations"])
    assert not any(word in study[0]["text"].lower() for word in ("predict", "caus", "abnormal return", "significant", "alpha"))
    assert len(w17.lab.records(sid)) == count and digest_files(lab_dir, "lab.sqlite", "lab.sqlite.checkpoint.json") == files
    # a P16 tool pointed at a P17 study (and vice versa) is a typed unavailable, never a mutation
    from app.ai.tools import ToolContext, ToolFailure
    ctx = ToolContext(cutoff=datetime.now(UTC), workspace_consent=False, max_calls=5, deadline=time.monotonic() + 30)
    with pytest.raises(ToolFailure) as exc:
        tools.run_existing_research(ctx, StoredResearchStep(tool="run_existing_research", **step_common("x"), args=StoredResearchArgs(experiment_id=sid, as_known_at=datetime.now(UTC))))
    assert exc.value.state in ("UNAVAILABLE", "ERROR")


# ---------------------------------------------------------------- degraded states
def test_offline_stores_are_typed_unavailable_never_a_crash(world, monkeypatch):
    plan = world.plan("Investigate NSE:AAA", "INVESTIGATE")
    monkeypatch.setenv("TR_CONTEXT_DB_PATH", str(world.root / "missing.db"))
    ans = world.answer(plan)
    states = {e["tool"]: e for e in ans["answer"]["coverage"]}
    # P09 remains readable, but this fixture has incomplete risk coverage; the
    # assistant must preserve that PARTIAL state even when the context DB is down.
    assert states["get_stock_evidence"]["state"] == "PARTIAL" and states["get_issuer_financials"]["state"] in ("UNAVAILABLE", "ERROR") and ans["state"] == "PARTIAL"
    assert any("Risk coverage for" in c["text"] for c in claims(ans))
    assert all(u["reason_code"].replace("_", "").isalnum() for u in ans["unavailable"]) and any(c["source_refs"][0]["tool"] == "get_stock_evidence" for c in claims(ans))
    monkeypatch.setenv("TR_SERVING_FIXTURE_MODE", "0")                           # the generation store becomes rights-blocked/offline after planning
    ans = world.answer(plan)
    assert ans["state"] in ("NO_EVIDENCE", "WITHHELD") and claims(ans) == [] and "Traceback" not in str(ans)


def test_a_slow_tool_is_cut_off_at_its_step_timeout(world, monkeypatch):
    plan = world.plan("show strong names", "DISCOVER")
    body = plan["plan"]
    body["steps"] = [s for s in body["steps"] if s["tool"] == "get_coverage"]
    body["steps"][0]["limits"]["timeout_ms"] = 100
    slow = lambda ctx, step: (time.sleep(0.6), tools.ToolResult(step.tool, step.step_id, state="AVAILABLE"))[1]
    monkeypatch.setitem(tools.TOOLS, "get_coverage", slow)
    ctx, catalog, coverage = execute(ResearchPlan.model_validate(body), cutoff_of(plan), False)
    assert coverage[0].state == "ERROR" and coverage[0].reason_code == "TOOL_TIMEOUT" and catalog == {}


def test_no_url_and_no_credential_ever_appears_in_a_response(world):
    outputs = []
    plan, ans = world.ask("Investigate NSE:AAA", "INVESTIGATE")
    outputs += [plan, ans, world.client.get(URL + "/capabilities").json(), world.client.get(URL + "/usage").json()]
    text = str(outputs)
    assert "http://" not in text and "https://" not in text and "source_url" not in text
    from tests.p14_fixture import KEY, OTHER_KEY
    assert KEY not in text and OTHER_KEY not in text


def test_the_assistant_changes_no_source_state_for_any_mode(world):
    before = digest_files(world.root, *SOURCE_STATE)
    for question, mode, workspace in (("show strong names", "DISCOVER", False), ("Investigate NSE:AAA", "INVESTIGATE", False), ("Explain NSE:AAA", "EXPLAIN", False), ("alerts", "MONITOR", True)):
        world.ask(question, mode, workspace=workspace)
    assert digest_files(world.root, *SOURCE_STATE) == before
