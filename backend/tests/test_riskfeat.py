from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from app.forecast import riskfeat as RF


def _panel(seed=0, N=5, D=400):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(0.015 * rng.standard_normal((N, D)), axis=1))
    openp = close * np.exp(0.003 * rng.standard_normal((N, D)))
    high = np.maximum(close, openp) * 1.01
    low = np.minimum(close, openp) * 0.99
    vol = 1e5 * (1 + rng.random((N, D)))
    bench = 1000 * np.exp(np.cumsum(0.008 * rng.standard_normal(D)))
    return SimpleNamespace(close=close, open=openp, high=high, low=low, volume=vol, raw_close=close, bench=bench)


def test_target_alignment_is_the_20_returns_after_the_entry_close():
    p = _panel()
    r = RF.daily_log_returns(p.close)
    var20, down20, clean = RF.targets(r)
    for t in (30, 150, 370):
        brute = np.mean(r[:, t + 2: t + 22] ** 2, axis=1)
        assert np.allclose(var20[:, t], np.maximum(brute, RF.FLOOR))
        assert np.allclose(down20[:, t], np.maximum(np.mean(np.minimum(r[:, t + 2: t + 22], 0) ** 2, axis=1), RF.FLOOR))
    assert np.isnan(var20[:, -21:]).all() and not clean[:, -21:].any()        # incomplete windows are never targets


def test_a_jump_excludes_exactly_the_windows_that_contain_it():
    p = _panel()
    r = RF.daily_log_returns(p.close)
    r[0, 200] = 0.6                                                           # an unadjusted split-like move
    _, _, clean = RF.targets(r)
    # origin t has window t-20..t+21 -> contains session 200 for t in 179..200+... (t-20 <= 200 <= t+21)
    bad_origins = [t for t in range(30, 370) if not clean[0, t]]
    assert bad_origins == list(range(179, 221))
    assert clean[1, 30:370].all()


def test_features_are_causal_and_targets_are_not_features():
    p = _panel()
    r = RF.daily_log_returns(p.close)
    base = RF.features(p, r)
    cut = 250
    q = SimpleNamespace(**{k: v.copy() for k, v in vars(p).items()})
    for k in ("close", "open", "high", "low", "raw_close"):
        getattr(q, k)[:, cut + 1:] *= 3.7
    q.volume[:, cut + 1:] = 9e9
    q.bench[cut + 1:] = 5.0
    pois = RF.features(q, RF.daily_log_returns(q.close))
    for k in (*RF.FEATURES, "l1"):
        a, b = base[k][:, : cut + 1], pois[k][:, : cut + 1]
        assert np.array_equal(np.isnan(a), np.isnan(b)) and np.allclose(a[np.isfinite(a)], b[np.isfinite(b)]), k
    assert np.isfinite(base["lv21"][:, cut]).all() and np.isfinite(base["lmkt21"][:, cut]).all()


def test_ewma_and_naive_use_only_the_past_and_qlike_is_minimised_at_the_truth():
    p = _panel()
    r = RF.daily_log_returns(p.close)
    e, n = RF.ewma(r), RF.naive(r)
    cut = 200
    r2 = r.copy()
    r2[:, cut + 1:] = 0.3
    assert np.allclose(e[:, : cut + 1], RF.ewma(r2)[:, : cut + 1], equal_nan=True) and np.allclose(n[:, : cut + 1], RF.naive(r2)[:, : cut + 1], equal_nan=True)
    assert np.isnan(e[:, :59]).all() and np.isfinite(e[:, 70]).all()
    h = np.array([1e-4, 4e-4, 9e-4])
    assert RF.qlike(h, h).max() < 1e-12 and (RF.qlike(h, h * 2) > 0).all() and (RF.qlike(h, h / 2) > 0).all()
