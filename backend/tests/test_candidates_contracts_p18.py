"""P18 contracts, capability boundary, API default-deny/bounds and architectural isolation."""
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.research.candidates import capabilities as CAP, service as S
from app.research.candidates.contracts import CandidateError, CandidateSpec, enumerate_trials, spec_hash
from tests import p18_synth as SY

BACKEND = Path(__file__).resolve().parents[1]
MODELS = ["/models", "/models/mdl_" + "a" * 24]
STUDIES = ["/capabilities", "/studies", "/studies/exp_" + "a" * 24, "/studies/exp_" + "a" * 24 + "/export"]


@pytest.mark.parametrize("path", STUDIES + MODELS)
def test_disabled_p18_denies_every_route_before_touching_data(monkeypatch, path, tmp_path):
    monkeypatch.delenv("TR_CANDIDATE_MODELS_FIXTURE_MODE", raising=False)
    r = ops_client(app, tmp_path, monkeypatch).get("/api/v2/candidates" + path)
    assert r.status_code == 403 and r.headers["cache-control"] == "no-store" and "CANDIDATE_MODELS_DISABLED" in r.text
    post = ops_client(app, tmp_path, monkeypatch).post("/api/v2/candidates/studies", content="not json", headers={"content-type": "text/plain"})
    assert post.status_code == 403


@pytest.mark.parametrize("mutate", [lambda s: s["candidates"].extend(s["candidates"] * 3), lambda s: s.__setitem__("search_budget", 25), lambda s: s["target"].__setitem__("horizon_sessions", 100),
                                    lambda s: s.setdefault("uncertainty", {}).__setitem__("domain", "SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS"), lambda s: s["features"].__setitem__("names", ["not_a_factor"]),
                                    lambda s: s["candidates"][1].__setitem__("ridge_alphas", [1e6]), lambda s: s["candidates"][0].__setitem__("vol_lookbacks", [20]),
                                    lambda s: s["negative_control"].__setitem__("draws", 5), lambda s: s["sensitivity"].__setitem__("horizons", [5]),
                                    lambda s: s["baseline"].__setitem__("legacy", "NONE") or s["adoption"].__setitem__("require_legacy_comparison", True),
                                    lambda s: s["candidates"].append({"candidate_id": "ev", "method": "RIDGE_RANK_EVENT", "ridge_alphas": [1.0], "event_lookback_sessions": 5}),
                                    lambda s: s.__setitem__("unknown_field", 1), lambda s: s.__setitem__("title", "x" * 121), lambda s: s["adoption"].__setitem__("min_ic_margin", float("nan"))])
def test_candidate_specifications_are_strictly_bounded(mutate):
    spec = SY.make_spec(legacy=True)
    mutate(spec)
    with pytest.raises((ValidationError, ValueError)):
        CandidateSpec.model_validate(spec)


def test_spec_hash_changes_with_every_preregistered_assumption_and_trials_are_content_addressed():
    base = CandidateSpec.model_validate(SY.make_spec())
    for path, value in ((("adoption", "min_ic_margin"), 0.03), (("target", "horizon_sessions"), 6), (("features", "clip_c"), 2.5), (("negative_control", "seed"), 12)):
        raw = SY.make_spec()
        raw[path[0]][path[1]] = value
        assert spec_hash(CandidateSpec.model_validate(raw)) != spec_hash(base)
    trials = enumerate_trials(base)
    assert len({t["trial_id"] for t in trials}) == len(trials) == 4 and trials == enumerate_trials(CandidateSpec.model_validate(SY.make_spec()))


def test_openapi_documents_typed_bounded_contracts_and_all_p18_routes():
    schema = app.openapi()
    paths = [p for p in schema["paths"] if p.startswith("/api/v2/candidates")]
    assert len(paths) == 14 and "/api/v2/candidates/studies/{eid}/test" in paths and "/api/v2/candidates/models/{mid}/kill" in paths
    spec = schema["components"]["schemas"]["CandidateSpec"]
    assert spec["additionalProperties"] is False and spec["properties"]["candidates"]["maxItems"] == 6 and spec["properties"]["search_budget"]["maximum"] == 24
    assert schema["components"]["schemas"]["Confirm"]["properties"]["confirm_single_use"]["const"] is True


def test_enabled_api_enforces_content_type_size_and_id_shapes(monkeypatch, tmp_path):
    monkeypatch.setenv("TR_CANDIDATE_MODELS_FIXTURE_MODE", "1")
    c = ops_client(app, tmp_path, monkeypatch)
    assert c.post("/api/v2/candidates/studies", content="{}", headers={"content-type": "text/plain"}).status_code == 415
    assert c.post("/api/v2/candidates/studies", json={"title": "x" * 300000}).status_code in (413, 422)
    for bad in ("/studies/not-an-id", "/studies/exp_" + "g" * 24, "/models/mdl_short", "/models/mdl_" + "a" * 24 + "/infer"):
        r = c.get("/api/v2/candidates" + bad) if not bad.endswith("/infer") else c.post("/api/v2/candidates" + bad, json={"session": "tomorrow"})
        assert r.status_code == 422 and r.json()["detail"] == {"schema_version": "P18_V1", "code": "INVALID_QUERY"} and r.headers["cache-control"] == "no-store"
    assert c.post("/api/v2/candidates/studies/exp_" + "a" * 24 + "/test", json={"confirm_single_use": False}).status_code == 422
    assert c.post("/api/v2/candidates/models/mdl_" + "a" * 24 + "/kill", json={"reason": "<script>"}).status_code == 422


def test_unconfigured_stores_fail_closed_with_typed_no_store_errors(monkeypatch, tmp_path):
    monkeypatch.setenv("TR_CANDIDATE_MODELS_FIXTURE_MODE", "1")
    monkeypatch.delenv("TR_LAB_FIXTURE_MODE", raising=False)
    r = ops_client(app, tmp_path, monkeypatch).get("/api/v2/candidates/studies")
    assert r.status_code in (403, 503) and r.headers["cache-control"] == "no-store" and "Traceback" not in r.text and r.json()["detail"]["schema_version"] == "P18_V1"


# ------------------------------------------------------------------------------------------------ capability boundary
def register(tmp_path, text):
    path = tmp_path / "PROGRESS.md"
    path.write_text(text)
    return str(path)


ROW = "| {p} | x | y | — | {status} | {owner} | z | b |\n"


def test_core_pipeline_needs_neither_p17_nor_p19_nor_any_contextual_dataset(tmp_path, monkeypatch):
    monkeypatch.setenv("TR_P18_PROGRESS_REGISTER", register(tmp_path, ROW.format(p="P16", status="OWNER_ACCEPTED (x)", owner="YES")))
    rep = CAP.report(synthetic_only=True, has_event_archive=False)
    assert rep["CORE_NON_EVENT"]["state"] == "AVAILABLE" and rep["CORE_NON_EVENT"]["depends_on_event_or_ai"] is False
    assert rep["EVENT_CONDITIONED"]["state"] == "BLOCKED" and "P17_PHASE_ROW_MISSING" in rep["EVENT_CONDITIONED"]["reasons"]
    out = SY.run_pipeline(SY.make_spec(), seed=1, signal=0.5)                       # the whole search/selection/test path ran with P17 absent
    assert out["state"] in ("REJECTED", "BLOCKED", "UNVERIFIED_SHADOW_ONLY")


def test_event_conditioned_candidates_hard_fail_without_p17_acceptance_and_the_rights_gate(tmp_path, monkeypatch):
    monkeypatch.setenv("TR_P18_PROGRESS_REGISTER", register(tmp_path, ROW.format(p="P17", status="IMPLEMENTED, INDEPENDENTLY VERIFIED, AWAITING_OWNER_ACCEPTANCE", owner="NO")))
    c = CAP.capability("EVENT_CONDITIONED", synthetic_only=True, has_event_archive=True)
    assert c["state"] == "BLOCKED" and "P17_PHASE_NOT_OWNER_ACCEPTED" in c["reasons"] and "OPTIONAL_FIXTURE_MODE_OFF" in c["reasons"]
    monkeypatch.setenv("TR_P18_PROGRESS_REGISTER", register(tmp_path, ROW.format(p="P17", status="OWNER_ACCEPTED (x)", owner="YES for technical")))
    assert CAP.capability("EVENT_CONDITIONED", synthetic_only=True, has_event_archive=True)["reasons"] == ["OPTIONAL_FIXTURE_MODE_OFF"]
    assert "REAL_OR_LICENSED_EVENT_RESEARCH_RIGHTS_NOT_AUTHORISED" in CAP.capability("EVENT_CONDITIONED", synthetic_only=False, has_event_archive=True)["reasons"]
    monkeypatch.setenv("TR_P18_OPTIONAL_FIXTURE_MODE", "1")
    assert CAP.capability("EVENT_CONDITIONED", synthetic_only=True, has_event_archive=True) == {"capability": "EVENT_CONDITIONED", "state": "AVAILABLE_SYNTHETIC_ONLY", "reasons": [], "requires": ["P17"]}
    assert CAP.capability("EVENT_CONDITIONED", synthetic_only=False, has_event_archive=True)["state"] == "BLOCKED"            # real or licensed data never opens the gate
    with pytest.raises(CandidateError) as raised:
        CAP.require(["EVENT_CONDITIONED"], synthetic_only=True, has_event_archive=False)
    assert raised.value.code == "OPTIONAL_CAPABILITY_BLOCKED" and "EVENT_EVIDENCE_ARCHIVE_UNAVAILABLE" in raised.value.detail


def test_relationship_conditioned_candidates_stay_blocked_without_p13_p17_rights_and_a_pit_relationship_archive(tmp_path, monkeypatch):
    both = ROW.format(p="P13", status="OWNER_ACCEPTED (x)", owner="YES") + ROW.format(p="P17", status="OWNER_ACCEPTED (x)", owner="YES")
    monkeypatch.setenv("TR_P18_PROGRESS_REGISTER", register(tmp_path, both))
    monkeypatch.setenv("TR_P18_OPTIONAL_FIXTURE_MODE", "1")
    c = CAP.capability("RELATIONSHIP_CONDITIONED", synthetic_only=True, has_relationship_archive=False)
    assert c["state"] == "BLOCKED" and c["reasons"] == ["POINT_IN_TIME_RELATIONSHIP_ARCHIVE_UNAVAILABLE"]
    monkeypatch.setenv("TR_P18_PROGRESS_REGISTER", register(tmp_path, ROW.format(p="P17", status="OWNER_ACCEPTED (x)", owner="YES")))
    assert "P13_PHASE_ROW_MISSING" in CAP.capability("RELATIONSHIP_CONDITIONED", synthetic_only=True)["reasons"]
    assert CAP.phase_status("P99")["accepted"] is False


def test_the_real_phase_register_records_the_accepted_prerequisites_and_p18():
    assert all(CAP.phase_status(p)["accepted"] for p in ("P13", "P16", "P17", "P18"))
    assert not CAP.phase_status("P99")["accepted"]


# ------------------------------------------------------------------------------------------------ isolation
def test_the_core_non_event_pipeline_never_imports_event_ai_or_relationship_code():
    code = (f"import sys; sys.path.insert(0, {str(BACKEND)!r}); import app.research.candidates.service, app.research.candidates.diagnostics, app.research.candidates.monitor, app.research.candidates.panel; "
            "bad=[m for m in sys.modules if m.startswith(('app.research.event_study','app.context','app.finance','app.ai','openai','anthropic','langchain'))]; "
            "print(bad); sys.exit(1 if bad else 0)")
    run = subprocess.run([sys.executable, "-I", "-c", code], cwd=BACKEND, env={"PATH": ""}, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr


def test_nothing_outside_the_experimental_namespace_imports_candidate_code_and_legacy_v1_is_frozen():
    allowed = {"api/candidate_routes.py", "main.py"}
    offenders = []
    for path in (BACKEND / "app").rglob("*.py"):
        rel = path.relative_to(BACKEND / "app").as_posix()
        if rel.startswith("research/candidates/") or rel in allowed:
            continue
        if rel == "ops/recovery.py":
            # P20 must verify the native kill-log checkpoint during recovery.
            # This exception permits its reader, never candidate inference.
            import ast
            imports = [n for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.ImportFrom) and n.module and "research.candidates" in n.module]
            assert len(imports) == 1 and imports[0].module == "app.research.candidates.monitor"
            assert [n.name for n in imports[0].names] == ["OpsStore"]
            assert path.read_text().count("research.candidates") == 1
            continue
        if "research.candidates" in path.read_text():
            offenders.append(rel)
    assert offenders == []
    from app.quant.methods import verify_legacy_source
    verify_legacy_source()                                                              # raises if the frozen legacy_v1 source/config hash changed


def test_p18_never_writes_or_ranks_production_scores():
    for path in (BACKEND / "app" / "research" / "candidates").glob("*.py"):
        text = path.read_text()
        assert "composite_score\"] =" not in text and "stage_payload" not in text and "publish(" not in text and "legacy_weights" not in text


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
