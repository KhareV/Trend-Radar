"""P18 end-to-end lifecycle over the P16 registry and the P15 archive: register -> lock -> search -> selection -> locked test -> models, shadow, drift, kill switch, rights, OOS ledger."""
import copy
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.research.candidates import models as M, monitor as OPS, service as S
from app.research.candidates.contracts import CandidateError
from app.research.lab import service as LS
from app.research.lab.contracts import LabError
from tests import p18_world as PW


@pytest.fixture(scope="module")
def adopted(tmp_path_factory):
    w = PW.candidate_world(tmp_path_factory.mktemp("p18life"), signal=0.0, reversal=0.8, saved_every=5, saved_from=250)
    v = S.register(w.lab, w.archive, w.spec_dict())
    eid = v["study_id"]
    S.lock(w.lab, w.archive, eid)
    S.search(w.lab, w.archive, eid)
    v = S.run_test(w.lab, w.archive, eid)
    assert v["adoption_state"] == "UNVERIFIED_SHADOW_ONLY", v["test"]["adoption"]
    w.eid, w.view = eid, v
    return w


@pytest.fixture
def ops(adopted, tmp_path):
    path = tmp_path / "ops.sqlite"
    store = OPS.OpsStore(create_engine(f"sqlite:///{path}", poolclass=NullPool), adopted.clock, path.with_suffix(".checkpoint.json"))
    store.upgrade()
    return store


def code(fn, *a, **k):
    with pytest.raises((CandidateError, LabError)) as raised:
        fn(*a, **k)
    return raised.value.code


def test_every_work_package_is_recorded_in_the_study_view(adopted):
    v = S.get(adopted.lab, adopted.archive, adopted.eid)
    assert v["state"] == "TEST_EVALUATED" and v["validity"] == {"status": "VALID", "reasons": [], "results_visible": True}
    assert not any(v["claims"].values()) and v["promotion"]["status"] == "BLOCKED" and v["production"] == {"scoring_method": "legacy_v1", "changed": False}
    assert "SYNTHETIC_EXAMPLE" in v["labels"] and v["manifest"]["frozen_factor_versions"]["features"] == v["spec"]["features"]["names"]
    assert len(v["trials"]) == 3 and {t["status"] for t in v["trials"]} == {"COMPLETED"} and all(t["fold_ic"] for t in v["trials"])
    assert v["selection"]["selection_null"]["null"] == "WITHIN_DATE_WITHIN_SECTOR_LABEL_PERMUTATION" and v["selection"]["multiple_testing"]["p_value"] is None
    assert v["selection"]["diagnostics"]["validity"]["state"] in ("VALID", "PARTIAL") and v["selection"]["diagnostics"]["volatility_regimes"]["state"] == "AVAILABLE"
    t = v["test"]
    assert t["adoption"]["state"] == "UNVERIFIED_SHADOW_ONLY" and t["adoption"]["promotion"] == "BLOCKED"
    assert t["metrics"]["legacy_v1"]["n_dates"] >= 20 and t["metrics"]["candidate"]["calibration"]["state"] == "NOT_APPLICABLE"
    assert {"label_permutation", "random_score", "time_shift"} <= set(t["controls"])


def test_registration_is_idempotent_and_identity_is_content_addressed(adopted):
    again = S.register(adopted.lab, adopted.archive, adopted.spec_dict())
    assert again["study_id"] == adopted.eid and adopted.eid.startswith("exp_")
    tweaked = adopted.spec_dict(title="A different preregistered title")
    other = S.register(adopted.lab, adopted.archive, tweaked)
    assert other["study_id"] != adopted.eid


def test_reproduction_is_exact_for_the_locked_test_and_for_a_trial(adopted):
    assert S.reproduce(adopted.lab, adopted.archive, adopted.eid, "TEST")["match"] is True
    tid = adopted.view["trials"][1]["trial_id"]
    assert S.reproduce(adopted.lab, adopted.archive, adopted.eid, tid)["match"] is True


def test_the_artifact_is_sealed_rehydrates_deterministically_and_tampering_is_caught(adopted):
    art = adopted.lab.records(adopted.eid, "SELECTION")[0]["payload"]["artifact"]
    M.verify(json.loads(json.dumps(art)))
    assert adopted.view["model_id"] == "mdl_" + art["artifact_hash"][:24]
    bad = copy.deepcopy(art)
    bad["regimes"]["models"]["ALL"]["intercept"] += 1e-9
    assert code(M.verify, bad) == "ARTIFACT_INTEGRITY_FAILED"


def test_model_identity_pins_spec_lock_dataset_and_parameters(adopted, ops):
    v = S.model_view(adopted.lab, adopted.archive, ops, adopted.view["model_id"])
    ident = v["identity"]
    assert v["state"] == "SHADOW_ACTIVE" and v["namespace"] == "EXPERIMENTAL_CANDIDATE" and "EXPERIMENTAL" in v["labels"]
    assert ident["spec_hash"] == adopted.lab.experiment(adopted.eid)["spec_hash"]
    assert ident["lock_manifest_hash"] == adopted.view["manifest"]["manifest_hash"] and ident["dataset_digest"] == adopted.view["manifest"]["fingerprint"]["digest"]
    assert ident["locked_test_window"]["status"] == "LOCKED_UNTOUCHED" and len(ident["parameter_hash"]) == 64 and v["claims"]["candidate_promoted"] is False


def test_repeated_inference_with_identical_manifests_is_bit_identical(adopted, ops):
    a = S.infer(adopted.lab, adopted.archive, ops, adopted.view["model_id"], None)
    b = S.infer(adopted.lab, adopted.archive, ops, adopted.view["model_id"], None)
    assert a == b and a["label"] == "EXPERIMENTAL_NOT_A_RANKING" and a["production"]["changed"] is False and a["scored"] > 0
    assert [r["listing_id"] for r in a["scores"]][:3] != [] and a["inference_hash"] == b["inference_hash"]


def test_kill_switch_stops_inference_but_leaves_accepted_research_intact(adopted, ops):
    mid = adopted.view["model_id"]
    before = S.get(adopted.lab, adopted.archive, adopted.eid)
    assert S.kill(adopted.lab, adopted.archive, ops, mid, "operator drill")["state"] == "KILLED"
    assert code(S.infer, adopted.lab, adopted.archive, ops, mid, None) == "MODEL_DISABLED_KILLED"
    assert code(S.shadow, adopted.lab, adopted.archive, ops, mid) == "MODEL_DISABLED_KILLED"
    assert S.get(adopted.lab, adopted.archive, adopted.eid) == before and S.reproduce(adopted.lab, adopted.archive, adopted.eid, "TEST")["match"] is True
    assert S.restore(adopted.lab, adopted.archive, ops, mid, "drill over")["state"] == "SHADOW_ACTIVE"
    assert S.infer(adopted.lab, adopted.archive, ops, mid, None)["scored"] > 0
    assert code(S.restore, adopted.lab, adopted.archive, ops, mid, "again") == "MODEL_NOT_KILLED"


def test_global_kill_environment_disables_every_model(adopted, ops, monkeypatch):
    monkeypatch.setenv("TR_CANDIDATE_MODELS_KILL", "1")
    assert S.model_view(adopted.lab, adopted.archive, ops, adopted.view["model_id"])["state"] == "KILLED_GLOBAL"
    assert code(S.infer, adopted.lab, adopted.archive, ops, adopted.view["model_id"], None) == "MODEL_DISABLED_KILLED_GLOBAL"


def test_shadow_metrics_identify_the_exact_scan_run_and_are_idempotent(adopted, ops):
    mid = adopted.view["model_id"]
    out = S.shadow(adopted.lab, adopted.archive, ops, mid)
    assert out["processed"] and out["state"] in ("SHADOW_ACTIVE", "DISABLED_DRIFT")
    events = [e for e in ops.events(mid) if e["kind"] == "SHADOW_RUN"]
    p = events[0]["payload"]
    assert p["evaluation_scope"] in ("IN_SAMPLE_OBSERVATION", "LOCKED_TEST_OBSERVATION")
    assert p["outcome_stability"] == {"policy": "P18_DIRECTIONAL_V2", "n_dates": 0, "state": "UNVERIFIED", "mean_ic": None}
    assert p["scan_run_id"] == events[0]["key"] and len(p["generation_manifest_sha256"]) == 64 and p["pinned_method_id"] == "legacy_v1" and p["production_changed"] is False
    assert p["lock_manifest_hash"] == adopted.view["manifest"]["manifest_hash"] and p["calibration"]["state"] == "NOT_APPLICABLE" and p["coverage"] is not None
    again = S.shadow(adopted.lab, adopted.archive, ops, mid)
    assert not {r["scan_run_id"] for r in again["processed"]} & {r["scan_run_id"] for r in out["processed"]}      # a scan run is never processed twice
    assert len([e for e in ops.events(mid) if e["kind"] == "SHADOW_RUN"]) == len({e["key"] for e in ops.events(mid) if e["kind"] == "SHADOW_RUN"})


def test_drift_disables_the_model_and_clean_runs_recover_it(adopted, ops, monkeypatch):
    mid = adopted.view["model_id"]
    real = OPS.drift_metrics
    calls = {"n": 0}

    def scripted(*a, **k):
        out = real(*a, **k)
        calls["n"] += 1
        out["breaches"] = ["FACTOR_DISTRIBUTION_DRIFT"] if calls["n"] == 1 else []
        return out
    monkeypatch.setattr(OPS, "drift_metrics", scripted)
    S.shadow(adopted.lab, adopted.archive, ops, mid, limit=1)                       # generations before the study calendar are skipped and do not count toward the limit
    assert S.model_view(adopted.lab, adopted.archive, ops, mid)["state"] == "DISABLED_DRIFT"
    assert code(S.infer, adopted.lab, adopted.archive, ops, mid, None) == "MODEL_DISABLED_DISABLED_DRIFT"
    S.shadow(adopted.lab, adopted.archive, ops, mid, limit=5)                       # the next generations are clean; recovery_runs defaults to 2
    view = S.model_view(adopted.lab, adopted.archive, ops, mid)
    assert view["state"] == "SHADOW_ACTIVE" and [e["kind"] for e in view["events"]].count("DRIFT_BREACH") == 1 and "RECOVERED" in [e["kind"] for e in view["events"]]
    assert S.infer(adopted.lab, adopted.archive, ops, mid, None)["scored"] > 0


def test_operational_state_machine_priority_and_recovery_rule():
    ev = lambda *k: [{"kind": x, "key": str(i), "payload": {"breaches": []}} for i, x in enumerate(k)]
    assert OPS.derive(ev("KILL"))["killed"] and not OPS.derive(ev("KILL", "RESTORE"))["killed"]
    live = {"integrity_failed": False, "rights_blocked": False, "method_changed": False}
    assert OPS.effective_state(OPS.derive(ev("DRIFT_BREACH")), live) == "DISABLED_DRIFT"
    assert OPS.effective_state(OPS.derive(ev("DRIFT_BREACH", "RECOVERED")), live) == "SHADOW_ACTIVE"
    assert OPS.effective_state(OPS.derive(ev("KILL", "DRIFT_BREACH")), {**live, "integrity_failed": True}) == "KILLED"
    assert OPS.effective_state(OPS.derive([]), {**live, "integrity_failed": True, "rights_blocked": True}) == "DISABLED_INTEGRITY"
    assert OPS.effective_state(OPS.derive([]), {**live, "rights_blocked": True, "method_changed": True}) == "DISABLED_RIGHTS"
    assert OPS.effective_state(OPS.derive([]), {**live, "method_changed": True}) == "DISABLED_METHOD_CHANGED"


def test_the_ops_log_is_append_only_hash_chained_and_truncation_is_detected(adopted, ops):
    mid = adopted.view["model_id"]
    S.kill(adopted.lab, adopted.archive, ops, mid, "first")
    S.restore(adopted.lab, adopted.archive, ops, mid, "second")
    with ops.engine.begin() as conn:
        with pytest.raises(Exception, match="append-only"):
            conn.exec_driver_sql("UPDATE tr_cand_event SET payload_json = '{}'")
    with ops.engine.begin() as conn:
        with pytest.raises(Exception, match="append-only"):
            conn.exec_driver_sql("DELETE FROM tr_cand_event")
    assert [e["kind"] for e in ops.events(mid)] == ["KILL", "RESTORE"]
    ops.checkpoint.write_text(json.dumps({mid: {"n": 5, "chain": "x"}}))
    assert code(ops.events, mid) == "OPS_LOG_TRUNCATED"


def test_rights_revoked_while_inference_or_export_runs_withholds_the_result(adopted, ops, monkeypatch):
    mid = adopted.view["model_id"]
    real = LS.current_release_allowed
    count = {"n": 0}
    S.infer(adopted.lab, adopted.archive, ops, mid, None)
    monkeypatch.setattr(LS, "current_release_allowed", lambda *a, **k: (count.__setitem__("n", count["n"] + 1), real(*a, **k))[1])
    S.infer(adopted.lab, adopted.archive, ops, mid, None)
    total = count["n"]
    assert total >= 2
    count["n"] = 0
    monkeypatch.setattr(LS, "current_release_allowed", lambda *a, **k: (count.__setitem__("n", count["n"] + 1), count["n"] < total and real(*a, **k))[1])
    assert code(S.infer, adopted.lab, adopted.archive, ops, mid, None) == "RIGHTS_REVOKED_DURING_INFERENCE"
    monkeypatch.setattr(LS, "current_release_allowed", lambda *a, **k: False)
    assert S.model_view(adopted.lab, adopted.archive, ops, mid)["state"] == "DISABLED_RIGHTS"
    assert S.get(adopted.lab, adopted.archive, adopted.eid)["validity"]["status"] == "INVALIDATED" and S.get(adopted.lab, adopted.archive, adopted.eid)["test"] is None
    assert code(S.export, adopted.lab, adopted.archive, adopted.eid, "json") == "EXPORT_REFUSED"


def test_a_source_or_method_change_invalidates_without_touching_history(adopted, ops, monkeypatch):
    monkeypatch.setattr(LS, "code_hash", lambda: "0" * 64)
    v = S.get(adopted.lab, adopted.archive, adopted.eid)
    assert v["validity"]["status"] == "INVALIDATED" and "METHOD_CHANGED" in v["validity"]["reasons"] and v["selection"] is None
    assert S.model_view(adopted.lab, adopted.archive, ops, adopted.view["model_id"])["state"] == "DISABLED_METHOD_CHANGED"


def test_export_is_watermarked_experimental_and_formula_safe(adopted):
    mime, body = S.export(adopted.lab, adopted.archive, adopted.eid, "json")
    assert mime == "application/json" and json.loads(body)["watermark"] == "SYNTHETIC_EXAMPLE" and json.loads(body)["experimental"] is True
    mime, text = S.export(adopted.lab, adopted.archive, adopted.eid, "csv")
    assert text.splitlines()[0].startswith("watermark") and all(line.startswith("SYNTHETIC_EXAMPLE") for line in text.splitlines()[1:])


def test_forged_or_substituted_test_records_are_refused_before_they_are_served(adopted):
    m = adopted.view["manifest"]
    recs = [{"kind": r["kind"], "key": r["key"], "payload": r["payload"]} for r in adopted.lab.records(adopted.eid)]
    S._verify_bindings(m, recs)
    for mutate in (lambda t: t.__setitem__("selected_trial_id", "t_deadbeefdeadbeef"), lambda t: t.__setitem__("selection_hash", "0" * 64), lambda t: t.__setitem__("test_segment", [0, 1]),
                   lambda t: t.__setitem__("artifact_hash", "1" * 64), lambda t: t.__setitem__("lock_manifest_hash", "2" * 64)):
        forged = copy.deepcopy(recs)
        t = next(r["payload"] for r in forged if r["kind"] == "TEST")
        mutate(t)
        if "lock_manifest_hash" not in str(mutate):
            t["result_hash"] = __import__("app.research.archive_contracts", fromlist=["digest_json"]).digest_json({k: v for k, v in t.items() if k != "result_hash"})
        assert code(S._verify_bindings, m, forged) in ("REGISTRY_RESULT_BINDING_INVALID", "REGISTRY_STUDY_BINDING_INVALID")
    swapped = copy.deepcopy(recs)
    next(r["payload"] for r in swapped if r["kind"] == "SELECTION")["artifact"]["regimes"]["models"]["ALL"]["coef"][0] += 1
    assert code(S._verify_bindings, m, swapped) == "ARTIFACT_INTEGRITY_FAILED"


def test_p16_p17_surfaces_never_serve_or_list_a_p18_study(adopted):
    assert code(LS.get, adopted.lab, adopted.archive, adopted.eid) == "EXPERIMENT_TYPE_MISMATCH"
    assert adopted.eid not in {e["experiment_id"] for e in LS.list_experiments(adopted.lab)["experiments"]}
    from app.research.event_study import service as ES
    from app.research.event_study.contracts import EventStudyError
    with pytest.raises(EventStudyError) as raised:
        ES.get(adopted.lab, adopted.archive, adopted.eid)
    assert raised.value.code == "STUDY_NOT_FOUND"


def test_alternate_split_cannot_reveal_the_locked_window_of_another_study(adopted):
    plan = {"split_plan": {"mode": "EXPANDING", "train_sessions": 60, "validation_sessions": 40, "step_sessions": 40, "embargo_sessions": 2, "test_sessions": 200}}
    other = S.register(adopted.lab, adopted.archive, adopted.spec_dict(title="Alternate split of the same research", **plan))
    assert code(S.lock, adopted.lab, adopted.archive, other["study_id"]) == "RESEARCH_SPLIT_CONFLICT"


def test_an_identical_window_repackaged_study_is_refused_at_test_time(adopted):
    twin = S.register(adopted.lab, adopted.archive, adopted.spec_dict(title="Twin study with the same windows"))["study_id"]
    S.lock(adopted.lab, adopted.archive, twin)
    S.search(adopted.lab, adopted.archive, twin)
    mt = S.get(adopted.lab, adopted.archive, twin)["selection"]["multiple_testing"]
    assert mt["sibling_studies_same_test_window"] >= 1                                        # trials spent on sibling studies sharing the one test window are charged and disclosed
    assert S.get(adopted.lab, adopted.archive, twin)["selection"]["selection_null"]["quantile"] > 0.95
    assert code(S.run_test, adopted.lab, adopted.archive, twin) == "OOS_WINDOW_PREVIOUSLY_EXPOSED"
    assert S.get(adopted.lab, adopted.archive, twin)["test_status"] == "PREVIOUSLY_EXPOSED_WINDOW"


def test_a_p16_experiment_cannot_use_the_window_a_p18_lock_reserved(adopted):
    from app.research.lab.contracts import ExperimentSpec
    from tests import p16_world as L
    spec = L.base_spec(adopted.archive_as_of, mode="FACTOR_RESEARCH", primary_metric="MEAN_IC", target="FORWARD_SPLIT_ADJUSTED_PRICE_RETURN", universe_id=adopted.universe_id, benchmark_id=adopted.benchmark_id,
                       parameter_grid={"top_n": [5]}, rebalance={"start_date": adopted.session_days[260].isoformat(), "end_date": adopted.session_days[990].isoformat(), "every_n_sessions": 5, "holding_horizon_sessions": 5},
                       split_plan={"mode": "EXPANDING", "train_sessions": 60, "validation_sessions": 40, "step_sessions": 40, "embargo_sessions": 2, "test_sessions": 100})
    eid = LS.register(adopted.lab, adopted.archive, ExperimentSpec(**spec))["experiment_id"]
    assert code(LS.lock, adopted.lab, adopted.archive, eid) == "EVENT_STUDY_SPLIT_CONFLICT"


def test_http_surface_serves_the_lifecycle_and_enforces_the_kill_switch(adopted, ops, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.api import candidate_routes as R
    from app.main import app
    monkeypatch.setenv("TR_CANDIDATE_MODELS_FIXTURE_MODE", "1")
    monkeypatch.setattr(R, "stores", lambda: (adopted.lab, adopted.archive))
    monkeypatch.setattr(R, "ops_for", lambda archive: ops)
    c = ops_client(app, tmp_path, monkeypatch)
    base = "/api/v2/candidates"
    studies = c.get(base + "/studies").json()["studies"]
    assert any(s["study_id"] == adopted.eid and s["adoption_state"] == "UNVERIFIED_SHADOW_ONLY" for s in studies)
    got = c.get(f"{base}/studies/{adopted.eid}")
    assert got.status_code == 200 and got.headers["cache-control"] == "no-store" and got.json()["production"]["changed"] is False
    mid = adopted.view["model_id"]
    assert [m["model_id"] for m in c.get(base + "/models").json()["models"]] == [mid]
    assert c.post(f"{base}/models/{mid}/infer", json={}).json()["label"] == "EXPERIMENTAL_NOT_A_RANKING"
    killed = c.post(f"{base}/models/{mid}/kill", json={"reason": "operator drill"})
    assert killed.status_code == 200 and killed.json()["state"] == "KILLED"
    blocked = c.post(f"{base}/models/{mid}/infer", json={})
    assert blocked.status_code == 409 and blocked.json()["detail"] == {"schema_version": "P18_V1", "code": "MODEL_DISABLED_KILLED"} and blocked.headers["cache-control"] == "no-store"
    assert c.get(f"{base}/studies/{adopted.eid}").json()["test"]["adoption"]["state"] == "UNVERIFIED_SHADOW_ONLY"          # research history untouched by the kill
    assert c.post(f"{base}/models/{mid}/restore", json={"reason": "drill over"}).json()["state"] == "SHADOW_ACTIVE"
    csv = c.get(f"{base}/studies/{adopted.eid}/export?format=csv")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv") and "SYNTHETIC_EXAMPLE" in csv.text
    assert c.post(f"{base}/studies/{adopted.eid}/test", json={"confirm_single_use": True}).json()["test"]["result_hash"] == adopted.view["test"]["result_hash"]      # a second call returns the same locked result


def test_after_selection_the_search_is_closed_and_the_test_is_single_use(adopted):
    with pytest.raises(LabError) as raised:
        adopted.lab.append(adopted.eid, "TRIAL", "t_retune_after_selection", {"status": "COMPLETED"})
    assert raised.value.code == "REGISTRY_ORDER_VIOLATION"
    before = S.get(adopted.lab, adopted.archive, adopted.eid)
    assert S.search(adopted.lab, adopted.archive, adopted.eid) == before and S.run_test(adopted.lab, adopted.archive, adopted.eid)["test"] == before["test"]
    with pytest.raises(LabError) as late:                                                  # the registry itself refuses a reservation once a result exists
        adopted.lab.reserve_test(adopted.eid)
    assert late.value.code == "REGISTRY_ORDER_VIOLATION"


def test_shadow_monitoring_reaches_the_newest_generation_and_old_ones_do_not_consume_the_limit(adopted, ops):
    mid = adopted.view["model_id"]
    data, spec = _open_panel(adopted)
    calendar = {x.date for x in data.sessions}
    gens = __import__("app.research.candidates.panel", fromlist=["Panel"]).Panel(data, spec).saved_generations()
    in_cal = [g for g in gens if g["session_date"] in calendar]
    assert len(in_cal) > 24 and len(gens) > len(in_cal)                          # pre-calendar generations exist and must not eat the per-call limit
    remaining, calls = None, 0
    while remaining != 0 and calls < 20:
        out = S.shadow(adopted.lab, adopted.archive, ops, mid, limit=40)
        remaining, calls = out["remaining"], calls + 1
    runs = {e["key"] for e in ops.events(mid) if e["kind"] == "SHADOW_RUN"}
    assert runs == {g["scan_run_id"] for g in in_cal} and in_cal[-1]["scan_run_id"] in runs and calls >= 2
    for e in (e for e in ops.events(mid) if e["kind"] == "SHADOW_RUN"):                 # a run is compared only with ITS OWN generation's saved scores
        c = e["payload"]["legacy_comparator"]
        assert (c["state"] == "OWN_GENERATION" and c["scan_run_id"] == e["key"]) or (e["payload"]["rank_agreement_with_legacy_v1"] is None and c["state"] != "OWN_GENERATION")
        if e["payload"]["turnover_vs_previous_run"] is not None:
            assert e["payload"]["generation_session"] != "" and "matured_ic" in e["payload"]
    hist = S.model_view(adopted.lab, adopted.archive, ops, mid)["shadow_history"]
    assert hist and all(len(h["generation_manifest_sha256"]) == 64 and h["pinned_method_id"] == "legacy_v1" for h in hist)


def _open_panel(adopted):
    from app.research.candidates.contracts import CandidateSpec
    from app.research.candidates.panel import load_data
    spec = CandidateSpec.model_validate(adopted.spec_dict())
    return load_data(adopted.archive, spec), spec


def test_rights_revoked_mid_shadow_run_persists_nothing_derived_from_restricted_data(adopted, ops, monkeypatch):
    mid = adopted.view["model_id"]
    real = OPS.drift_metrics

    def revoke_after_compute(*a, **k):
        out = real(*a, **k)
        monkeypatch.setattr(LS, "current_release_allowed", lambda *x, **y: False)       # the grant disappears while the metrics are being computed
        return out
    monkeypatch.setattr(OPS, "drift_metrics", revoke_after_compute)
    assert code(S.shadow, adopted.lab, adopted.archive, ops, mid, 3) == "RIGHTS_REVOKED_DURING_SHADOW"
    assert [e for e in ops.events(mid) if e["kind"] == "SHADOW_RUN"] == []


def test_a_withheld_model_view_discloses_no_identity_validation_or_history(adopted, ops, monkeypatch):
    mid = adopted.view["model_id"]
    monkeypatch.setattr(LS, "current_release_allowed", lambda *a, **k: False)
    v = S.model_view(adopted.lab, adopted.archive, ops, mid)
    assert v["withheld"] is True and v["state"] == "DISABLED_RIGHTS" and v["serves_inference"] is False
    assert v["identity"] is None and v["validation"] is None and v["shadow_history"] == [] and v["events"] == []
    row = S.list_models(adopted.lab, adopted.archive, ops)["models"][0]
    assert row["method"] is None and row["validation_status"] is None


def test_a_consistently_rehashed_artifact_that_is_not_the_registered_trial_is_refused(adopted):
    from app.research.archive_contracts import digest_json
    m = adopted.view["manifest"]
    recs = [{"kind": r["kind"], "key": r["key"], "payload": copy.deepcopy(r["payload"])} for r in adopted.lab.records(adopted.eid)]
    sel = next(r["payload"] for r in recs if r["kind"] == "SELECTION")
    for mutate in (lambda a: a["params"].__setitem__("alpha", 123.0), lambda a: a["features"].reverse(), lambda a: a["fit"].__setitem__("train_window", [0, 5]), lambda a: a.__setitem__("clip_c", 1.5)):
        forged = copy.deepcopy(sel)
        mutate(forged["artifact"])
        forged["artifact"]["artifact_hash"] = digest_json({k: v for k, v in forged["artifact"].items() if k != "artifact_hash"})
        forged["selected"]["artifact_hash"] = forged["artifact"]["artifact_hash"]
        swapped = [{**r, "payload": forged} if r["kind"] == "SELECTION" else r for r in recs]
        assert code(S._verify_bindings, m, swapped) in ("ARTIFACT_BINDING_INVALID", "REGISTRY_RESULT_BINDING_INVALID", "REGISTRY_SELECTION_BINDING_INVALID")


def test_the_sealed_artifact_is_reproducible_by_refitting_the_registered_trial(adopted):
    out = S.reproduce(adopted.lab, adopted.archive, adopted.eid, "ARTIFACT")
    assert out["match"] is True and out["stored_hash"] == out["recomputed_hash"] == adopted.lab.records(adopted.eid, "SELECTION")[0]["payload"]["artifact"]["artifact_hash"]


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
