"""The leak-critical rules of the neural study (docs/forecasting/preregistration-long-v4.json): label maturity, the rank target, and causality of the daily input channels."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from app.forecast.nnprotocol import H, matured, rank_target


def _load_prepare():
    spec = importlib.util.spec_from_file_location("nn_prepare_t", Path(__file__).resolve().parents[2] / "tools/personal/nn_prepare.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_matured_labels_need_the_full_horizon_plus_embargo_before_the_refit_session():
    origins = np.array([100, 150, 200])
    s = 200
    assert matured(origins, s).tolist() == [0, 1] and 150 + 1 + H + 1 <= s
    assert matured(origins, 150 + 1 + H + 1).tolist() == [0, 1]            # exactly on the boundary: the label is complete
    assert matured(origins, 150 + 1 + H).tolist() == [0]                    # one session earlier: refused (embargo)
    assert matured(origins, 100).size == 0


def test_rank_target_is_unit_variance_ignores_nan_and_ineligible_and_needs_enough_names():
    rng = np.random.default_rng(0)
    y = rng.standard_normal(300)
    y[:5] = np.nan
    m = np.ones(300, bool)
    m[5:30] = False
    t, ok = rank_target(y, m)
    assert ok.sum() == 270 and not ok[:30].any()
    assert abs(t[ok].mean()) < 1e-6 and abs(t[ok].std() - 1.0) < 0.01
    assert np.corrcoef(t[ok], y[ok])[0, 1] > 0.95 and (np.diff(t[ok][np.argsort(y[ok])]) > 0).all()          # strictly monotone in y
    t2, ok2 = rank_target(y[:10], np.ones(10, bool))
    assert not ok2.any() and not t2.any()


def test_daily_channels_and_their_ranks_are_causal():
    mod = _load_prepare()
    rng = np.random.default_rng(1)
    N, D = 40, 120
    close = 100 * np.exp(np.cumsum(0.01 * rng.standard_normal((N, D)), axis=1))
    p = SimpleNamespace(close=close, open=close * (1 + 0.002 * rng.standard_normal((N, D))), high=close * 1.01, low=close * 0.99, volume=1e5 * (1 + rng.random((N, D))), raw_close=close)
    base = mod.rank_dates(mod.daily_channels(p))
    cut = 70
    q = SimpleNamespace(**{k: getattr(p, k).copy() for k in ("close", "open", "high", "low", "volume", "raw_close")})
    for k in q.__dict__:
        q.__dict__[k][:, cut + 1:] = rng.random((N, D - cut - 1)) * 1e3 + 1.0          # poison every value after the cut
    poisoned = mod.rank_dates(mod.daily_channels(q))
    assert np.array_equal(base[:, :, : cut + 1], poisoned[:, :, : cut + 1])
    assert not np.array_equal(base[:, :, cut + 1:], poisoned[:, :, cut + 1:])
