"""P18 evaluation: hand-calculated metrics, negative controls, the trial-family selection null and the preregistered adoption gate."""
import random

import pytest

from app.research.candidates import evaluation as E

RULE = {"min_test_dates": 6, "min_median_cohort": 5, "min_ic_margin": 0.02, "control_quantile": 0.95, "selection_null_quantile": 0.95, "top_fraction": 0.4, "max_mean_turnover": 0.8,
        "cost_bps_per_unit_turnover": 20.0, "require_legacy_comparison": False, "observation_domain": "CONTROLLED_SYNTHETIC_STABLE_DIRECTION"}


def panel(n_dates=30, n=10, seed=1, signal=0.0):
    rng = random.Random(seed)
    scores, labels = {}, {}
    for d in range(n_dates):
        ids = [f"L{i}" for i in range(n)]
        s = {i: rng.gauss(0, 1) for i in ids}
        scores[d] = s
        labels[d] = {i: signal * s[i] + rng.gauss(0, 1) for i in ids}
    return scores, labels


def test_ic_hand_calculation_and_perfect_orderings():
    ids = list("abcde")
    assert E._ic({i: v for i, v in zip(ids, [1, 2, 3, 4, 5])}, {i: v for i, v in zip(ids, [.1, .2, .3, .4, .5])}, ids) == pytest.approx(1.0)
    assert E._ic({i: v for i, v in zip(ids, [5, 4, 3, 2, 1])}, {i: v for i, v in zip(ids, [.1, .2, .3, .4, .5])}, ids) == pytest.approx(-1.0)
    assert E._ic({i: 1.0 for i in ids}, {i: v for i, v in zip(ids, [.1, .2, .3, .4, .5])}, ids) is None      # a constant score has no defined IC
    assert E._ic({"a": 1, "b": 2}, {"a": 1, "b": 2}, ["a", "b"]) is None                                       # below MIN_IC_N


def test_population_is_the_identical_scored_and_labelled_rows():
    a = {0: {"x": 1.0, "y": 2.0, "z": None}}
    b = {0: {"x": 1.0, "y": None, "z": 3.0}}
    lab = {0: {"x": 0.1, "y": 0.2, "z": 0.3, "w": 0.4}}
    assert E.population(a, b, lab, [0]) == {0: ["x"]}
    assert E.population(a, None, lab, [0]) == {0: ["x", "y"]}


def test_describe_golden_turnover_spread_and_cost():
    ids = list("abcde")
    scores = {0: dict(zip(ids, [5, 4, 3, 2, 1])), 1: dict(zip(ids, [5, 3, 4, 2, 1]))}
    labels = {0: dict(zip(ids, [.5, .4, .3, .2, .1])), 1: dict(zip(ids, [.1, .2, .3, .4, .5]))}
    pop = {d: ids for d in (0, 1)}
    got = E.describe(scores, labels, pop, [0, 1], frac=0.4, cost_bps=100.0, overlap=1, min_group=1)
    # top 2 on date 0 = {a,b}; date 1 = {a,c}; overlap 1 of 2 -> turnover .5
    assert got["mean_turnover"] == pytest.approx(0.5)
    # date0: top mean .45 - all mean .3 = .15 ; date1: top (a,c) mean .2 - .3 = -.1  -> gross .025
    assert got["top_spread_gross"] == pytest.approx(0.025)
    assert got["top_spread_net_assumed_cost"] == pytest.approx(0.025 - 0.5 * 100 / 1e4)
    # IC: date 0 is +1; date 1 has squared rank differences 16+1+1+4+16=38 -> 1-6*38/120 = -0.9
    assert got["mean_ic"] == pytest.approx((1.0 - 0.9) / 2)
    assert got["calibration"]["state"] == "NOT_APPLICABLE" and got["precision_recall"]["state"] == "NOT_APPLICABLE"
    assert got["effective_dates"] == 2


def test_time_shift_control_has_no_signal_and_is_powered():
    scores, labels = panel(n_dates=60, signal=0.0, seed=3)
    pop = {d: list(labels[d]) for d in scores}
    c = E.time_shift_controls(scores, labels, pop, list(scores), guard=1, draws=40, seed=5)
    assert c["state"] == "OK" and c["distinct_lags"] >= 20 and abs(sum(c["values"]) / len(c["values"])) < 0.05


def test_control_is_underpowered_when_too_few_distinct_lags_exist():
    scores, labels = panel(n_dates=14)
    pop = {d: list(labels[d]) for d in scores}
    assert E.time_shift_controls(scores, labels, pop, list(scores), guard=1, draws=40, seed=5)["state"] == "UNDERPOWERED"


def test_a_signal_beats_its_own_shifted_labels_and_noise_does_not():
    for signal, expect in ((1.0, True), (0.0, False)):
        scores, labels = panel(n_dates=80, signal=signal, seed=11)
        pop = {d: list(labels[d]) for d in scores}
        dates = list(scores)
        ic = E.ic_series(scores, labels, pop, dates)
        mean = sum(ic.values()) / len(ic)
        thr = E.upper_quantile(E.time_shift_controls(scores, labels, pop, dates, guard=1, draws=60, seed=2)["values"], 0.95)
        assert (mean > thr) is expect


def test_upper_quantile_is_conservative():
    assert E.upper_quantile([1, 2, 3, 4], 0.95) == 4 and E.upper_quantile([], 0.9) is None
    assert E.upper_quantile(list(range(1, 100)), 0.95) == 95        # ceil(100*.95)


def test_selection_null_charges_the_whole_trial_family():
    labels = panel(60, seed=1)[1]
    groups = {d: {i: "S1" if int(i[1:]) % 2 else "S2" for i in labels[d]} for d in labels}
    few = {"a": panel(60, seed=1)[0]}
    many = {f"t{i}": panel(60, seed=100 + i)[0] for i in range(20)}
    pops = lambda trials: {t: {d: list(labels[d]) for d in labels} for t in trials}
    dates = list(labels)
    one = E.selection_null(few, labels, pops(few), dates, groups, draws=60, seed=4, q=0.95)
    twenty = E.selection_null(many, labels, pops(many), dates, groups, draws=60, seed=4, q=0.95)
    assert one["state"] == twenty["state"] == "OK" and twenty["threshold"] > one["threshold"]
    assert E.selection_null(few, labels, pops(few), dates, groups, draws=5, seed=4, q=0.95)["state"] == "UNDERPOWERED"


def test_label_permutation_keeps_sector_membership_of_every_label_value():
    labels = {0: {f"L{i}": float(i) for i in range(8)}}
    groups = {0: {f"L{i}": "A" if i < 4 else "B" for i in range(8)}}
    out = E.permuted_labels(labels, groups, [0], stats_rng(1))
    assert sorted(out[0][f"L{i}"] for i in range(4)) == [0.0, 1.0, 2.0, 3.0] and sorted(out[0][f"L{i}"] for i in range(4, 8)) == [4.0, 5.0, 6.0, 7.0]
    assert out == E.permuted_labels(labels, groups, [0], stats_rng(1))                  # deterministic for a seed


def stats_rng(seed):
    from app.research.lab import stats
    return stats.rng_for(seed, "t")


def test_permutation_control_separates_a_signal_from_noise():
    for signal, expect in ((1.0, True), (0.0, False)):
        scores, labels = panel(n_dates=40, signal=signal, seed=21)
        pop = {d: list(labels[d]) for d in scores}
        groups = {d: {i: "S" for i in labels[d]} for d in labels}
        dates = list(scores)
        ics = E.ic_series(scores, labels, pop, dates)
        mean = sum(ics.values()) / len(ics)
        c = E.permutation_controls(scores, labels, pop, dates, groups, draws=50, seed=3)
        assert c["state"] == "OK" and (mean > E.upper_quantile(c["values"], 0.95)) is expect


def base_metrics(**over):
    m = {"n_dates": 30, "median_cohort": 10, "mean_ic": 0.10, "mean_turnover": 0.3, "top_spread_net_assumed_cost": 0.01}
    m.update(over)
    return m


def ctrl(v=0.0):
    return {**{k: {"state": "OK", "values": [v + i * 1e-3 for i in range(40)]} for k in ("label_permutation", "random_score", "time_shift")},
            "directional_stability": {"state": "OK", "policy": E.DIRECTION_POLICY, "failed": []}, "domain_attestation": {"state": "BOUND_FIXTURE_ASSERTION"}}


def test_adoption_passes_only_when_every_clause_passes_and_still_blocks_promotion():
    g = E.adoption(RULE, base_metrics(), base_metrics(mean_ic=0.05), None, ctrl(), {"breaches": [], "psi_evaluable_share": 1.0})
    assert g["state"] == "UNVERIFIED_SHADOW_ONLY" and g["promotion"] == "BLOCKED" and g["failed"] == [] and g["blocked"] == []


@pytest.mark.parametrize("cand,base,why", [(dict(mean_ic=0.06), dict(mean_ic=0.05), "PAIRED_BASELINE_INCREMENT_AT_LEAST_DESCRIPTIVE_MARGIN"),
                                           (dict(mean_ic=-0.02), dict(mean_ic=-0.2), "POSITIVE_CANDIDATE_IC"),
                                           (dict(mean_turnover=0.95), dict(mean_ic=0.0), "TURNOVER_WITHIN_LIMIT"),
                                           (dict(top_spread_net_assumed_cost=-0.01), dict(mean_ic=0.0), "NET_SPREAD_NOT_NEGATIVE_AFTER_ASSUMED_COST")])
def test_adoption_rejects_with_exhaustive_reasons(cand, base, why):
    g = E.adoption(RULE, base_metrics(**cand), base_metrics(**base), None, ctrl(), {"breaches": [], "psi_evaluable_share": 1.0})
    assert g["state"] == "REJECTED" and any(why in f for f in g["failed"])


def test_strong_baseline_outperforming_the_candidate_is_rejected():
    g = E.adoption(RULE, base_metrics(mean_ic=0.08), base_metrics(mean_ic=0.12), None, ctrl(), {"breaches": [], "psi_evaluable_share": 1.0})
    assert g["state"] == "REJECTED" and "PAIRED_BASELINE_INCREMENT_AT_LEAST_DESCRIPTIVE_MARGIN" in " ".join(g["failed"])


def test_candidate_must_exceed_both_negative_control_quantiles():
    g = E.adoption(RULE, base_metrics(mean_ic=0.10), base_metrics(mean_ic=0.0), None, ctrl(0.2), {"breaches": [], "psi_evaluable_share": 1.0})
    assert g["state"] == "REJECTED" and any("CONTROL" in f for f in g["failed"])


@pytest.mark.parametrize("over,why", [({"n_dates": 3}, "INSUFFICIENT_TEST_DATES"), ({"median_cohort": 2}, "COHORT_TOO_SMALL"), ({"mean_ic": None}, "CANDIDATE_IC_UNDEFINED")])
def test_inadequate_samples_and_undefined_metrics_block_instead_of_passing(over, why):
    g = E.adoption(RULE, base_metrics(**over), base_metrics(), None, ctrl(), {"breaches": [], "psi_evaluable_share": 1.0})
    assert g["state"] == "BLOCKED" and why in g["blocked"]


def test_missing_comparators_or_underpowered_controls_block():
    g = E.adoption({**RULE, "require_legacy_comparison": True}, base_metrics(), base_metrics(mean_ic=0.0), None, ctrl(), None)
    assert g["state"] == "BLOCKED" and "LEGACY_V1_COMPARATOR_UNAVAILABLE" in g["blocked"]
    weak = ctrl()
    weak["label_permutation"] = {"state": "UNDERPOWERED", "values": []}
    g2 = E.adoption(RULE, base_metrics(), base_metrics(mean_ic=0.0), None, weak, None)
    assert g2["state"] == "BLOCKED" and "LABEL_PERMUTATION_CONTROL_UNDERPOWERED" in g2["blocked"]
    g3 = E.adoption(RULE, base_metrics(), None, None, ctrl(), None)
    assert "BASELINE_UNAVAILABLE" in g3["blocked"]


def test_legacy_comparison_uses_the_rows_legacy_covers():
    legacy = {"mean_ic": 0.09, "n_dates": 30, "candidate_mean_ic": 0.10}
    g = E.adoption({**RULE, "require_legacy_comparison": True}, base_metrics(), base_metrics(mean_ic=0.0), legacy, ctrl(), {"breaches": [], "psi_evaluable_share": 1.0})
    assert g["state"] == "REJECTED" and "PAIRED_LEGACY_INCREMENT_AT_LEAST_DESCRIPTIVE_MARGIN" in g["failed"]
    assert E.adoption({**RULE, "require_legacy_comparison": True}, base_metrics(), base_metrics(mean_ic=0.0), {**legacy, "n_dates": 3}, ctrl(), None)["state"] == "BLOCKED"


def test_persistent_drift_rejects():
    g = E.adoption(RULE, base_metrics(), base_metrics(mean_ic=0.0), None, ctrl(), {"breaches": ["PERSISTENT_TRAIN_TO_TEST_DRIFT"], "psi_evaluable_share": 1.0})
    assert g["state"] == "REJECTED" and "NO_TRAIN_TO_TEST_DRIFT_BREACH" in g["failed"]


def test_a_persistent_association_that_survives_time_shifts_cannot_be_adopted():
    """The dependence-preserving control gates: when shifted labels are as 'predictable' as the real ones (persistent listing effects), the candidate does not exceed the null."""
    strong_null = ctrl()
    strong_null["time_shift"] = {"state": "OK", "values": [0.09 + i * 1e-3 for i in range(40)]}
    g = E.adoption(RULE, base_metrics(mean_ic=0.10), base_metrics(mean_ic=0.0), None, strong_null, {"breaches": [], "psi_evaluable_share": 1.0})
    assert g["state"] == "REJECTED" and "EXCEEDS_TIME_SHIFT_CONTROL_QUANTILE" in g["failed"]
    under = ctrl()
    under["time_shift"] = {"state": "UNDERPOWERED", "values": [], "guard": 20}
    assert E.adoption(RULE, base_metrics(), base_metrics(mean_ic=0.0), None, under, {"breaches": [], "psi_evaluable_share": 1.0})["blocked"] == ["TIME_SHIFT_CONTROL_UNDERPOWERED"]


def test_score_persistence_measures_how_long_a_ranking_stays_put_and_says_when_it_is_unresolved():
    ids = [f"L{i}" for i in range(12)]
    fixed = {d: {i: float(k) for k, i in enumerate(ids)} for d in range(30)}
    pop = {d: ids for d in fixed}
    assert E.score_persistence(fixed, pop, list(fixed)) == (10, False)              # never decorrelates: capped at a third of the dates and UNRESOLVED
    rng = random.Random(3)
    noise = {d: {i: rng.random() for i in ids} for d in range(30)}
    assert E.score_persistence(noise, pop, list(noise)) == (1, True)


def test_the_time_shift_control_is_underpowered_when_the_score_persistence_is_unresolved():
    ids = [f"L{i}" for i in range(12)]
    fixed = {d: {i: float(k) for k, i in enumerate(ids)} for d in range(90)}
    labels = {d: {i: float(k) + 0.1 * (d % 3) for k, i in enumerate(ids)} for d in range(90)}      # persistent labels: every shift keeps the association
    pop = {d: ids for d in fixed}
    lag, resolved = E.score_persistence(fixed, pop, list(fixed))
    assert resolved is False and lag == 30
    c = E.time_shift_controls(fixed, labels, pop, list(fixed), guard=lag, draws=40, seed=1, persistence_resolved=resolved)
    assert c["state"] == "UNDERPOWERED" and c["reason"] == "SCORE_PERSISTENCE_NOT_RESOLVED"
    gate = E.adoption(RULE, base_metrics(mean_ic=0.9), base_metrics(mean_ic=0.0), None, {**ctrl(), "time_shift": c}, None)
    assert gate["state"] == "BLOCKED" and "TIME_SHIFT_CONTROL_UNDERPOWERED" in gate["blocked"]
