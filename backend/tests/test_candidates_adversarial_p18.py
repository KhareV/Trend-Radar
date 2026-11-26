"""P18 adversarial acceptance matrix on archive-free synthetic panels: the REAL search/selection/locked-test code against negative controls and leakage attacks."""
import copy

import pytest

from app.research.candidates import models as M, service as S
from app.research.candidates.contracts import coerce_spec, canonical_spec, enumerate_trials
from app.research.lab import walkforward as wf
from tests import p18_synth as SY

PASS = "UNVERIFIED_SHADOW_ONLY"


def run(seed, signal=0.0, kind="iid", spec_args=None, **world):
    return SY.run_pipeline(SY.make_spec(**(spec_args or {})), seed=seed, signal=signal, kind=kind, **world)


def test_no_predictive_signal_never_produces_a_false_adoption():
    states = [run(7000 + i)["state"] for i in range(60)]
    assert PASS not in states and set(states) <= {"REJECTED", "BLOCKED"}


def test_a_genuine_planted_signal_is_found_and_still_cannot_be_promoted():
    out = run(7100, signal=0.5)
    assert out["state"] == PASS and out["test"]["adoption"]["promotion"] == "BLOCKED" and not any(out["test"]["claims"].values())


def test_time_shuffled_labels_behave_as_a_negative_control():
    """A world WITH signal whose forward labels are circularly shifted in time: the score/outcome alignment is destroyed, so no candidate may be adopted."""
    spec = SY.make_spec()
    adopted = 0
    for i in range(40):
        panel = SY.SyntheticPanel(coerce_spec(spec), seed=7200 + i, signal=0.5)
        keys = sorted(panel.labels_by)
        shifted = {k: panel.labels_by[keys[(j + 37) % len(keys)]] for j, k in enumerate(keys)}
        panel.labels_by = shifted
        adopted += SY.run_pipeline(spec, _panel=panel)["state"] == PASS
    assert adopted == 0


def test_a_deliberately_leaked_scaling_is_caught_by_the_training_only_refit_oracle(monkeypatch):
    out = run(7300, signal=0.25)
    sel, panel, spec, rows, plan = out["selection"], out["panel"], out["spec"], out["rows"], out["plan"]
    trial = next(t for t in enumerate_trials(spec) if t["trial_id"] == sel["selected"]["trial_id"])
    honest, _ = S._fit(rows, panel, spec, trial, plan["final_pool"])
    assert honest["artifact_hash"] == sel["artifact"]["artifact_hash"]                  # an independent refit from the training segment reproduces the sealed artifact exactly
    original = M.fit

    def leaky(method, params, train_rows, labels, **kw):                                  # "global scaling": the fit also sees the locked test dates' features
        later = [r for d in panel.decisions(tuple(plan["test"])) for r in rows.get(d)]
        return original(method, params, list(train_rows) + later, labels, **kw)
    monkeypatch.setattr(M, "fit", leaky)
    leaked, _ = S._fit(rows, panel, spec, trial, plan["final_pool"])
    assert leaked["artifact_hash"] != honest["artifact_hash"]                           # the oracle flags it


def test_missingness_linked_to_a_sector_creates_no_false_confidence_and_is_flagged():
    states = [run(7400 + i, sector_missing="SEC0")["state"] for i in range(30)]
    assert PASS not in states
    out = run(7400, sector_missing="SEC0")
    miss = [r.listing_id for d in out["panel"].decisions(tuple(out["plan"]["final_pool"])) for r in out["rows"].get(d) if r.z["excess_return_63"] is None]
    assert miss and all(out["panel"].sector_of[i] == "SEC0" for i in miss)                # rows are dropped, never filled with a neutral value


def test_small_and_single_member_sectors_are_suppressed_not_pooled():
    for sectors in (12, 36):                                                              # 3 per sector (< min_cohort 5) and 1 per sector
        out = run(7500, signal=0.5, sectors=sectors)
        assert out["state"] in ("BLOCKED", "REJECTED") and out["state"] != PASS
        d = out["panel"].decisions(tuple(out["plan"]["final_pool"]))[0]
        assert all(r.z[f] is None for r in out["rows"].get(d) for f in r.z)


def test_tied_factor_values_are_handled_deterministically():
    spec = SY.make_spec()
    a, b = SY.run_pipeline(spec, seed=7600, signal=0.25), SY.run_pipeline(spec, seed=7600, signal=0.25)
    assert a["selection"]["artifact"] == b["selection"]["artifact"] and a["test"]["metrics"] == b["test"]["metrics"] and a["state"] == b["state"]


def test_a_market_regime_change_neither_adopts_noise_nor_breaks_regime_candidates():
    out = run(7700, kind="regime", spec_args={"lookbacks": [10, 20]})
    assert out["state"] != PASS
    trials = [r[0] for r in out["runs"].values()]
    assert {t["method"] for t in trials} == {"SECTOR_REL_ROBUST_Z", "RIDGE_RANK", "REGIME_RIDGE"} and len(trials) == 1 + 3 + 2
    assert all(t["status"] in ("COMPLETED", "FAILED") for t in trials) and all(t["reason"] is None or isinstance(t["reason"], str) for t in trials)


def test_every_attempted_configuration_is_recorded_and_the_whole_family_is_charged():
    out = run(7800, spec_args={"alphas": (0.01, 0.1, 1.0, 10.0, 100.0), "lookbacks": [10, 120]})
    sel = out["selection"]
    assert sel["multiple_testing"]["family_size"] == len(sel["table"]) == 1 + 5 + 2 and sel["multiple_testing"]["registered_search_budget"] == 24
    assert all(row["p_value"] is None and row["adjusted_p"] is None for row in sel["table"])
    assert sel["multiple_testing"]["state"] == "UNVERIFIED" and sel["selection_null"]["trials"] <= len(sel["table"])


def test_alternative_return_windows_run_and_share_one_registered_search_budget():
    for horizon in (3, 10, 20):
        out = run(7900, signal=0.25, spec_args={"horizon": horizon})
        assert out["state"] in ("REJECTED", "BLOCKED", PASS) and out["plan"]["purge_max"] == wf.purge_length(horizon, 5)


def test_a_search_budget_smaller_than_the_grid_is_refused_at_registration():
    spec = SY.make_spec(search_budget=3)
    with pytest.raises(ValueError, match="exceed the registered search_budget"):
        coerce_spec(spec)


def test_insufficient_samples_block_instead_of_passing():
    short = run(8000, signal=0.5, spec_args={"test": 60, "adoption": {"min_test_dates": 20}})
    assert short["state"] in ("BLOCKED", "REJECTED") and short["state"] != PASS
    if "test" in short:
        assert "INSUFFICIENT_TEST_DATES" in short["test"]["adoption"].get("blocked", [])


def test_training_validation_and_test_windows_never_overlap_and_labels_are_purged():
    out = run(8100, signal=0.25)
    plan, panel = out["plan"], out["panel"]
    wf.check_chronology(plan)
    purge = panel.purge()
    for f in plan["folds"]:
        tr, va = panel.decisions(tuple(f["train"])), panel.decisions(tuple(f["validation"]))
        assert max(tr) + purge <= f["train"][1] < f["validation"][0] and max(va) + purge <= f["validation"][1]    # no label window crosses into the next segment
    test = panel.decisions(tuple(plan["test"]))
    assert min(test) >= plan["test"][0] > plan["final_pool"][1] + plan["embargo_sessions"] - 1 and max(panel.decisions(tuple(plan["final_pool"]))) + purge <= plan["final_pool"][1]


def test_training_never_reaches_the_locked_window_labels():
    from app.research.candidates.contracts import CandidateError
    out = run(8200, signal=0.25)
    panel, plan = out["panel"], out["plan"]
    panel.data.ceiling = panel.sessions[plan["final_pool"][1]].date
    for d in panel.decisions(tuple(plan["test"]))[:3]:
        with pytest.raises(CandidateError) as raised:
            panel.labels(d)
        assert raised.value.code == "LABEL_BEYOND_CEILING"


def test_a_complex_candidate_that_does_not_beat_the_strong_baseline_is_rejected_without_a_test():
    out = run(8300, signal=0.0)
    trials = [r[0] for r in out["runs"].values()]
    assert out["state"] == "REJECTED" and "test" not in out and out["selection"]["selected"] is None
    assert all(t["baseline_validation_score"] is not None for t in trials)


def test_candidate_artifacts_are_deterministic_functions_of_the_registered_training_data():
    a, b = run(8400, signal=0.5), run(8400, signal=0.5)
    assert a["selection"]["artifact"]["artifact_hash"] == b["selection"]["artifact"]["artifact_hash"] and a["state"] == b["state"] == PASS
    assert canonical_spec(a["spec"]) == canonical_spec(copy.deepcopy(b["spec"]))


@pytest.mark.parametrize("policy", ["SECTOR_RELATIVE", "CROSS_SECTION_ONLY"])
def test_persistent_factors_and_listing_effects_at_a_long_test_window_are_never_adopted(policy):
    """Final quant review: with ~70 test dates the shift supply clears the minimum, but a score that never decorrelates makes every shift carry the persistent association; the control must be UNDERPOWERED."""
    spec = SY.make_spec(sessions=700, test=350, cohort={"sector_policy": policy, "min_cohort_size": 5})
    states = [SY.run_pipeline(spec, seed=9000 + i, sessions=700, kind="persistent_null", rho=0.999, drift_sd=0.6)["state"] for i in range(30)]
    assert PASS not in states


def test_the_reported_false_adoption_world_is_now_blocked_by_an_unresolved_control():
    spec = SY.make_spec(sessions=700, test=350, cohort={"sector_policy": "SECTOR_RELATIVE", "min_cohort_size": 5})
    out = SY.run_pipeline(spec, seed=9008, sessions=700, kind="persistent_null", rho=0.999, drift_sd=0.6)
    assert out["state"] != PASS
    if "test" in out:
        ts = out["test"]["controls"]["time_shift"]
        assert ts["state"] == "UNDERPOWERED" and ts["score_persistence_resolved"] is False
