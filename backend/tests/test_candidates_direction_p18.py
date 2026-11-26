"""Owner-gate directional instability regressions. No production/provider data."""
import random

import pytest

from app.research.candidates import evaluation as E
from tests.test_candidates_evaluation_p18 import RULE, base_metrics, ctrl


def fixture(signs, n=80):
    rng = random.Random(18261104)
    ids = list("abcdefghij")
    scores = {d: {i: rng.random() for i in ids} for d in range(n)}
    baseline = {d: {i: rng.random() for i in ids} for d in range(n)}
    labels = {d: {i: signs[d * len(signs) // n] * scores[d][i] for i in ids} for d in range(n)}
    return scores, baseline, labels, {d: ids for d in range(n)}, list(range(n))


def test_aggregate_positive_sign_reversal_is_rejected_by_fixed_windows():
    values = fixture([1, 1, 1, -1])
    direction = E.directional_control(*values, overlap=1)
    assert direction["state"] == "OK"
    assert "DIRECTION_WINDOW_4_ADVERSE" in direction["failed"]
    assert E.N.mean(list(E.ic_series(values[0], values[2], values[3], values[4]).values())) == pytest.approx(.5)
    gate = E.adoption(RULE, base_metrics(mean_ic=.5), base_metrics(mean_ic=0), None,
                      {**ctrl(), "directional_stability": direction}, {"breaches": [], "psi_evaluable_share": 1.0})
    assert gate["state"] == "REJECTED" and gate["promotion"] == "BLOCKED"


def test_missing_direction_evidence_blocks_instead_of_pass():
    controls = ctrl()
    del controls["directional_stability"]
    assert E.adoption(RULE, base_metrics(), base_metrics(mean_ic=0), None, controls, None)["state"] == "BLOCKED"


def test_short_or_overlap_dominated_windows_are_underpowered():
    values = fixture([1], n=20)
    assert E.directional_control(*values, overlap=2)["state"] == "UNDERPOWERED"


def test_fixed_adverse_regime_cannot_be_hidden_by_a_positive_aggregate():
    values = fixture([1, 1, 1, -1])
    direction = E.directional_control(*values, overlap=1, regimes={d: "HIGH" if d >= 60 else "LOW" for d in values[-1]})
    assert "DIRECTION_REGIME_HIGH_ADVERSE" in direction["failed"]


def test_missing_regime_never_counts_as_pass():
    values = fixture([1])
    direction = E.directional_control(*values, overlap=1, regimes={d: None for d in values[-1]})
    assert direction["state"] == "UNDERPOWERED" and "DIRECTION_REGIME_UNAVAILABLE" in direction["blocked"]


def test_positive_control_remains_qualified_unverified_and_cannot_promote():
    values = fixture([1])
    direction = E.directional_control(*values, overlap=1, regimes={d: "HIGH" if d % 2 else "LOW" for d in values[-1]})
    assert direction["state"] == "OK" and not direction["failed"]
    gate = E.adoption(RULE, base_metrics(mean_ic=.5), base_metrics(mean_ic=0), None,
                      {**ctrl(), "directional_stability": direction}, {"breaches": [], "psi_evaluable_share": 1.0})
    assert gate["state"] == "UNVERIFIED_SHADOW_ONLY" and gate["promotion"] == "BLOCKED"


def test_unknown_directional_domain_blocks_even_perfect_descriptive_results():
    gate = E.adoption({**RULE, "observation_domain": "UNVERIFIED"}, base_metrics(mean_ic=1), base_metrics(mean_ic=0), None,
                      ctrl(), {"breaches": [], "psi_evaluable_share": 1})
    assert gate["state"] == "BLOCKED" and "DIRECTIONAL_DOMAIN_UNVERIFIED" in gate["blocked"]


@pytest.mark.parametrize("drift", [None, {"breaches": []}, {"breaches": [], "psi_evaluable_share": .49}])
def test_unavailable_drift_evidence_is_never_a_pass(drift):
    gate = E.adoption(RULE, base_metrics(mean_ic=1), base_metrics(mean_ic=0), None, ctrl(), drift)
    assert gate["state"] == "BLOCKED" and "FACTOR_DRIFT_EVIDENCE_UNAVAILABLE" in gate["blocked"]
    assert "NO_TRAIN_TO_TEST_DRIFT_BREACH" not in gate["passed"]
