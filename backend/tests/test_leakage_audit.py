from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from app.forecast import leakage_audit as LA
from app.forecast import riskfeat as RF


def panel(N=60, D=500, seed=0):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(0.012 * rng.standard_normal((N, D)), axis=1))
    o = close * np.exp(0.002 * rng.standard_normal((N, D)))
    return SimpleNamespace(close=close, open=o, high=np.maximum(close, o) * 1.01, low=np.minimum(close, o) * 0.99, volume=1e5 * (1 + rng.random((N, D))), raw_close=close,
                           bench=1000 * np.exp(np.cumsum(0.006 * rng.standard_normal(D))))


def clean_features(p):
    r = RF.daily_log_returns(p.close)
    f = RF.features(p, r)
    return {"lv21": f["lv21"], "lv63": f["lv63"], "lpk21": f["lpk21"]}


def leaky_features(p):
    f = clean_features(p)
    f["peek"] = np.roll(p.close, -1, axis=1) / p.close - 1.0          # tomorrow's return used as a feature at t
    return f


def labels_for(p, h=20):
    y = np.full(p.close.shape, np.nan)
    y[:, : -(h + 1)] = p.close[:, h + 1:] / p.close[:, 1:-h] - 1.0
    return y


def test_causality_check_passes_clean_features_and_flags_a_peeking_one():
    p = panel()
    assert LA.check_causality(clean_features, p, 300)["status"] == "PASS"
    bad = LA.check_causality(leaky_features, p, 300)
    assert bad["status"] == "FAIL" and bad["leaking_features"] == ["peek"]


def test_matured_guard_flags_an_unmatured_origin():
    assert LA.check_matured([100, 200, 270], 300, 20)["status"] == "PASS"
    r = LA.check_matured([100, 200, 278], 300, 20)               # 278 + 1 + 20 + 1 = 300 -> allowed; 279 is not
    assert r["status"] == "PASS"
    assert LA.check_matured([279], 300, 20) == {"check": "matured_labels", "status": "FAIL", "unmatured_origins": [279]}


def test_placebos_pass_for_an_honest_score_and_the_detector_flags_a_planted_leak():
    p = panel()
    y = labels_for(p)
    mask = np.ones(p.close.shape, dtype=bool)
    origins = list(range(100, 400, 5))
    honest = -np.abs(RF.features(p, RF.daily_log_returns(p.close))["lv21"])           # a plausible but useless score
    assert LA.check_shuffle_placebo(honest, y, mask, origins)["status"] == "PASS"
    assert LA.check_random_score(y, mask, origins)["status"] == "PASS"
    assert LA.check_detector_flags_planted_leak(y, mask, origins)["status"] == "PASS"
    assert LA.flag_implausible(LA.mean_ic(y, y, mask, origins)) and not LA.flag_implausible(LA.mean_ic(honest, y, mask, origins))


def test_time_shift_flags_a_score_whose_stale_copy_does_better():
    p = panel()
    y = labels_for(p)
    mask = np.ones(p.close.shape, dtype=bool)
    origins = list(range(100, 400, 5))
    # a score that secretly carries information about the label only through its OLD values (a misaligned feature)
    good = np.roll(y, 5, axis=1) * 0.0 + np.random.default_rng(1).standard_normal(y.shape)
    stale_better = np.roll(y, -5, axis=1)                                                # score(t) = label(t+5): shifting it into the past aligns it with the label
    assert LA.check_time_shift(good, y, mask, origins)["status"] == "PASS"
    assert LA.check_time_shift(stale_better, y, mask, origins)["status"] == "FAIL"


def test_run_audit_aggregates_and_never_counts_data_gated_checks_as_passed():
    p = panel()
    y = labels_for(p)
    mask = np.ones(p.close.shape, dtype=bool)
    origins = list(range(100, 400, 5))
    score = np.random.default_rng(2).standard_normal(y.shape)
    ok = LA.run_audit(clean_features, p, 300, [100, 200], 300, 20, score, y, mask, origins)
    assert ok["status"] == "PASS" and "point_in_time_universe" in ok["not_run"] and "vendor_drift" in ok["not_run"]
    bad = LA.run_audit(leaky_features, p, 300, [100, 290], 300, 20, score, y, mask, origins)
    assert bad["status"] == "FAIL" and set(bad["failed"]) == {"causality", "matured_labels"}
