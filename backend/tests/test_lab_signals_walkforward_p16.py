"""P16 signal language and chronological splits: hand-computed expectations, invariants over many plans."""
from __future__ import annotations

import math
import random

import pytest

from app.research.lab import signals, walkforward as wf
from app.research.lab.contracts import LabError

LEAVES = {"a": {"factor:rs_raw": 1.0, "factor:momentum_12_1": 4.0, "rank_pct:rs_raw": 90.0},
          "b": {"factor:rs_raw": 2.0, "factor:momentum_12_1": 2.0, "rank_pct:rs_raw": 50.0},
          "c": {"factor:rs_raw": 3.0, "factor:momentum_12_1": 0.0, "rank_pct:rs_raw": 10.0},
          "d": {"factor:rs_raw": None, "factor:momentum_12_1": 1.0, "rank_pct:rs_raw": None}}


def ev(tree, params=None):
    return signals.evaluate(signals.validate(tree, params=set(params or {}))[1], LEAVES, params or {})


def test_arithmetic_and_missing_inputs_are_never_zero():
    out = ev({"op": "add", "args": [{"op": "factor", "name": "rs_raw"}, {"op": "factor", "name": "momentum_12_1"}]})
    assert out == {"a": 5.0, "b": 4.0, "c": 3.0, "d": None}                      # d has no rs_raw: no signal, not 0 + 1
    assert ev({"op": "neg", "arg": {"op": "factor", "name": "rs_raw"}})["a"] == -1.0
    assert ev({"op": "mul", "args": [{"op": "param", "name": "w"}, {"op": "factor", "name": "rs_raw"}]}, {"w": 3.0})["c"] == 9.0


def test_zscore_uses_the_defined_names_only_and_population_deviation():
    out = ev({"op": "zscore", "arg": {"op": "factor", "name": "momentum_12_1"}})
    vals = [4.0, 2.0, 0.0, 1.0]
    m = sum(vals) / 4
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / 4)
    assert out["a"] == pytest.approx((4 - m) / sd) and out["c"] == pytest.approx((0 - m) / sd)
    z = ev({"op": "zscore", "arg": {"op": "factor", "name": "rs_raw"}})              # 3 defined names: m=2, sd=sqrt(2/3)
    assert z["a"] == pytest.approx(-1 / math.sqrt(2 / 3)) and z["d"] is None
    two = signals.evaluate(signals.validate({"op": "zscore", "arg": {"op": "factor", "name": "rs_raw"}}, params=set())[1], {k: LEAVES[k] for k in ("a", "b")}, {})
    assert two == {"a": None, "b": None}                                             # fewer than 3 names: undefined, not a spurious +-1


def test_a_constant_cross_section_has_no_zscore():
    flat = {k: {"factor:rs_raw": 5.0} for k in "abc"}
    assert signals.evaluate(signals.validate({"op": "zscore", "arg": {"op": "factor", "name": "rs_raw"}}, params=set())[1], flat, {}) == {"a": None, "b": None, "c": None}


def test_non_finite_results_become_missing():
    big = {k: {"factor:rs_raw": 1e308} for k in "abc"}
    tree = signals.validate({"op": "mul", "args": [{"op": "factor", "name": "rs_raw"}, {"op": "const", "value": 1000}]}, params=set())[1]
    assert all(v is None for v in signals.evaluate(tree, big, {}).values())


def test_the_hash_is_canonical_and_order_of_keys_is_irrelevant():
    a = signals.validate({"op": "factor", "name": "rs_raw"}, params=set())[1]
    b = signals.validate({"name": "rs_raw", "op": "factor"}, params=set())[1]
    assert signals.ast_hash(a) == signals.ast_hash(b) and signals.ast_hash(a) != signals.ast_hash(signals.validate({"op": "factor", "name": "momentum_12_1"}, params=set())[1])


def test_booleans_strings_and_unknown_parameters_are_refused():
    for bad in ({"op": "const", "value": True}, {"op": "const", "value": "1"}, {"op": "param", "name": "undeclared"}, {"op": "saved", "field": "ticker"}, [], None, "rs_raw"):
        with pytest.raises(LabError):
            signals.validate(bad, params=set())


# ---------------------------------------------------------------------------------------------------------------- walk-forward
PLAN = {"mode": "ROLLING", "train_sessions": 40, "validation_sessions": 20, "step_sessions": 20, "embargo_sessions": 2, "test_sessions": 30}


def test_hand_computed_rolling_plan():
    p = wf.build(165, PLAN, purge_max=11)
    assert p["test"] == [135, 164] and p["final_pool"] == [0, 132]
    assert [(f["train"], f["validation"]) for f in p["folds"]] == [([0, 39], [42, 61]), ([20, 59], [62, 81]), ([40, 79], [82, 101]), ([60, 99], [102, 121])]
    expanding = wf.build(165, {**PLAN, "mode": "EXPANDING"}, purge_max=11)
    assert [f["train"] for f in expanding["folds"]] == [[0, 39], [0, 59], [0, 79], [0, 99]]


def test_purge_removes_every_observation_whose_outcome_reaches_past_the_segment():
    grid = wf.decision_grid(100, 5)
    purge = wf.purge_length(holding_horizon=10, every_n=5)
    assert purge == 11
    got = wf.admissible(grid, (20, 59), purge)
    assert got == [20, 25, 30, 35, 40, 45] and all(d + purge <= 59 for d in got) and 50 not in got       # 50 + 11 = 61 > 59: its outcome window would leak into the next segment


def test_plans_that_cannot_hold_the_required_windows_are_refused():
    with pytest.raises(LabError) as e:
        wf.build(60, PLAN, purge_max=6)
    assert e.value.code == "SPLIT_PLAN_INFEASIBLE"
    with pytest.raises(LabError) as e:
        wf.build(300, {**PLAN, "step_sessions": 10}, purge_max=6)
    assert e.value.code == "VALIDATION_SEGMENTS_OVERLAP"


def test_chronology_invariants_over_many_random_plans():
    rng = random.Random(9)
    built = 0
    for _ in range(300):
        plan = {"mode": rng.choice(["ROLLING", "EXPANDING"]), "train_sessions": rng.randint(10, 80), "validation_sessions": (v := rng.randint(5, 40)), "step_sessions": v + rng.randint(0, 20),
                "embargo_sessions": rng.randint(0, 10), "test_sessions": rng.randint(10, 60)}
        try:
            p = wf.build(rng.randint(80, 400), plan, purge_max=rng.randint(2, 15))
        except LabError:
            continue
        built += 1
        wf.check_chronology(p)
        t0, e = p["test"][0], plan["embargo_sessions"]
        prev_end = -1
        for f in p["folds"]:
            assert f["train"][0] <= f["train"][1] < f["validation"][0] and f["train"][1] <= f["validation"][0] - e - 1       # training ends an embargo before validation
            assert f["validation"][0] > prev_end and f["validation"][1] + e < t0                                               # validations never overlap and never touch the embargoed test
            prev_end = f["validation"][1]
        assert p["final_pool"][1] + e < t0 and p["test"][1] == (p["test"][1])
    assert built > 100


def test_overlap_factor():
    assert wf.overlap_factor(5, 5) == 1 and wf.overlap_factor(15, 5) == 3 and wf.overlap_factor(16, 5) == 4 and wf.overlap_factor(1, 5) == 1
