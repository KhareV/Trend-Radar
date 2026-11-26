from __future__ import annotations

import numpy as np

from app.forecast import panelfeat as PF
from app.forecast import panelfeat_sector as PS
from app.forecast.longhist import LongPanel


def _panel(N=36, D=420, seed=0, poison_after=None):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(0.01 * rng.standard_normal((N, D)), axis=1))
    openp, high, low = close * (1 + 0.002 * rng.standard_normal((N, D))), close * 1.01, close * 0.99
    vol = 1e6 * (1 + rng.random((N, D)))
    bench = 1000 * np.exp(np.cumsum(0.005 * rng.standard_normal(D)))
    arrs = [close, openp, high, low, vol, close.copy()]
    if poison_after is not None:
        prng = np.random.default_rng(99)
        arrs = [a.copy() for a in arrs]
        for a in arrs:
            a[:, poison_after + 1:] = prng.random((N, D - poison_after - 1)) * 500 + 1
        bench = bench.copy()
        bench[poison_after + 1:] = prng.random(D - poison_after - 1) * 500 + 1
    c, o, h, l, v, rc = arrs
    dates = tuple(str(k) for k in range(D))
    return LongPanel(dates, tuple(f"S{i}" for i in range(N)), o, h, l, c, rc, v, bench, np.full(D, np.nan), np.zeros(N, dtype=int))


def _sectors(N=36):
    return [f"sec{i % 4}" for i in range(N)]


def test_sector_features_are_causal_and_sector_relative_values_are_centred():
    base_p = _panel()
    fb = PF.compute(base_p)
    ob = PS.compute(base_p, fb, _sectors())
    cut = 300
    pp = _panel(poison_after=cut)
    fp = PF.compute(pp)
    op = PS.compute(pp, fp, _sectors())
    for k in PS.NEW_FEATURES:
        a, b = ob[k][:, : cut + 1], op[k][:, : cut + 1]
        assert np.array_equal(np.isnan(a), np.isnan(b)), k
        assert np.allclose(a[np.isfinite(a)], b[np.isfinite(b)]), k
    # a sector-relative return has median zero inside each sector among eligible names
    t = 350
    el = fb["eligible"][:, t]
    labels = np.array(_sectors())
    checked = 0
    for s in set(labels):
        m = el & (labels == s) & np.isfinite(ob["rel_mom63"][:, t])
        if m.sum() >= PS.MIN_SECTOR:
            assert abs(np.median(ob["rel_mom63"][m, t])) < 1e-9
            checked += 1
    assert checked >= 3, "the centring check must actually run"


def test_unknown_or_tiny_sectors_get_nan_sector_stats():
    p = _panel(N=12)
    f = PF.compute(p)
    labels = ["Unknown"] * 10 + ["tiny", "tiny"]
    o = PS.compute(p, f, labels)
    assert np.isnan(o["sec_mom63"]).all() and np.isnan(o["rel_mom63"]).all()
