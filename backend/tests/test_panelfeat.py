"""Causality of the long-history feature tensor and the loader's conventions."""
from __future__ import annotations

import gzip
import json

import numpy as np
import pandas as pd
import pytest

from app.forecast import panelfeat as PF
from app.forecast.longhist import LongPanel, load_store


def _panel(n=40, d=700, seed=2) -> LongPanel:
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0003, 0.015, (n, d))
    c = 100 * np.exp(np.cumsum(r, axis=1))
    o = c * (1 + rng.normal(0, 0.002, c.shape))
    h, l = np.maximum(o, c) * 1.01, np.minimum(o, c) * 0.99
    v = rng.uniform(5e5, 5e6, c.shape)
    dates = tuple(str(x.date()) for x in pd.bdate_range("2018-01-01", periods=d))
    bench = 1000 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, d)))
    return LongPanel(dates, tuple(f"S{k}" for k in range(n)), o, h, l, c, c.copy(), v, bench, bench.copy(), np.zeros(n, int))


def test_features_at_or_before_t_do_not_depend_on_later_data():
    p = _panel()
    base = PF.compute(p)
    t = 450
    q = LongPanel(p.dates, p.tickers, p.open.copy(), p.high.copy(), p.low.copy(), p.close.copy(), p.raw_close.copy(), p.volume.copy(), p.bench.copy(), p.bench500.copy(), p.first_valid)
    for a in (q.open, q.high, q.low, q.close, q.raw_close, q.volume):
        a[:, t + 1:] = np.random.default_rng(9).uniform(1e-3, 1e9, a[:, t + 1:].shape)
    q.bench[t + 1:] = 1.0
    pert = PF.compute(q)
    for k in PF.FEATURES:
        assert np.array_equal(base["X"][k][:, : t + 1], pert["X"][k][:, : t + 1], equal_nan=True), k
    assert np.array_equal(base["eligible"][:, : t + 1], pert["eligible"][:, : t + 1])
    for k in PF.CONTEXT:
        assert np.array_equal(base["context"][k][: t + 1], pert["context"][k][: t + 1], equal_nan=True), k


def test_a_suspected_break_removes_eligibility_for_the_whole_feature_window():
    p = _panel()
    c = p.close.copy()
    c[0, 400:] *= 0.3                        # an unadjusted 70% drop at session 400
    q = LongPanel(p.dates, p.tickers, p.open, p.high, p.low, c, p.raw_close, p.volume, p.bench, p.bench500, p.first_valid)
    e = PF.compute(q)["eligible"]
    assert not e[0, 400:400 + 250].any()
    assert e[1, 300:].any()


def test_weekly_origins_and_rank_norm():
    p = _panel()
    o = PF.weekly_origins(p.dates, 300)
    assert o[0] >= 300 and len(o) == len(set(o))
    M = np.array([[1.0, 5.0], [2.0, 4.0], [3.0, 3.0], [np.nan, 1.0]])
    r = PF.rank_norm_cols(M, np.array([True, True, True, False]))
    assert r[0, 0] < r[1, 0] < r[2, 0] and np.isnan(r[3, 0]) and r[0, 1] > r[2, 1]


def test_loader_applies_the_adjustment_factor_and_rejects_invalid_bars(tmp_path):
    idx = pd.bdate_range("2020-01-01", periods=10)
    def write(sym, close, adj, hi=None):
        df = pd.DataFrame({"Open": close, "High": hi if hi is not None else close + 1, "Low": close - 1, "Close": close, "Adj Close": adj, "Volume": 1000.0, "Dividends": 0.0, "Stock Splits": 0.0}, index=idx)
        df.index.name = "date"
        with gzip.open(tmp_path / (sym + ".csv.gz"), "wt") as fh:
            df.to_csv(fh)
    write("^NSEI", np.linspace(100, 110, 10), np.linspace(100, 110, 10))
    c = np.linspace(100, 110, 10)
    bad_hi = c + 1
    bad_hi[3] = c[3] - 5                     # high < low: invalid bar
    write("A.NS", c, c * 0.5, hi=bad_hi)
    (tmp_path / "manifest.ndjson").write_text("\n".join(json.dumps(x) for x in [{"symbol": "^NSEI", "rows": 10}, {"symbol": "A.NS", "rows": 10}]))
    p = load_store(tmp_path)
    assert p.tickers == ("A.NS",)
    assert p.close[0, 0] == pytest.approx(50.0) and p.open[0, 0] == pytest.approx(50.0) and p.raw_close[0, 0] == pytest.approx(100.0)
    assert np.isnan(p.close[0, 3]) and not np.isnan(p.close[0, 4])


def test_rank_norm_cols_ranks_the_finite_entries_even_when_a_column_has_nan():
    rng = np.random.default_rng(0)
    M = rng.standard_normal((30, 2))
    M[3, 1] = np.nan
    mask = np.ones(30, bool)
    out = PF.rank_norm_cols(M, mask)
    assert np.isfinite(out[:, 0]).all()
    assert np.isnan(out[3, 1]) and np.isfinite(np.delete(out[:, 1], 3)).all()           # one NaN must not blank the whole column
    assert abs(np.nanmean(out[:, 1])) < 1e-9
