from __future__ import annotations

import gzip
from types import SimpleNamespace

import numpy as np

from app.forecast import delivery as DV

SAMPLE = """Security Wise Delivery Position - Compulsory Rolling Settlement
10,MTO,01062021,1077533423,0001888
Trade Date <01-JUN-2021>,Settlement Type <N>
Record Type,Sr No,Name of Security,Quantity Traded,Deliverable Quantity(gross across client level),% of Deliverable Quantity to Traded Quantity
20,1,20MICRONS,EQ,456527,259809,56.91
20,2,21STCENMGM,EQ,3436,3318,96.57
20,3,BADROW,EQ,abc,10,1.0
20,4,OVER,EQ,100,500,500
20,5,NOTEQ,BE,100,50,50
20,6,ZERO,EQ,0,0,0
"""


def test_parse_keeps_only_valid_eq_rows():
    r = DV.parse_mto(SAMPLE)
    assert r == {"20MICRONS": (456527.0, 259809.0), "21STCENMGM": (3436.0, 3318.0)}


def test_load_arrays_maps_symbols_and_leaves_missing_days_nan(tmp_path):
    (tmp_path / "2021-06-01.dat.gz").write_bytes(gzip.compress(SAMPLE.encode()))
    tq, dq = DV.load_arrays(tmp_path, ("2021-05-31", "2021-06-01"), ("20MICRONS.NS", "OTHER.NS"))
    assert np.isnan(tq[:, 0]).all() and tq[0, 1] == 456527 and dq[0, 1] == 259809 and np.isnan(tq[1, 1])


def test_features_are_causal():
    rng = np.random.default_rng(0)
    N, D = 8, 200
    close = 100 * np.exp(np.cumsum(0.01 * rng.standard_normal((N, D)), axis=1))
    tq = 1e5 * (1 + rng.random((N, D)))
    dq = tq * rng.uniform(0.2, 0.8, (N, D))
    p = SimpleNamespace(close=close, raw_close=close)
    base = DV.compute(p, tq, dq)
    cut = 120
    tq2, dq2, c2 = tq.copy(), dq.copy(), close.copy()
    tq2[:, cut + 1:] = 7e6
    dq2[:, cut + 1:] = 1e6
    c2[:, cut + 1:] = 5.0
    pois = DV.compute(SimpleNamespace(close=c2, raw_close=c2), tq2, dq2)
    for k in DV.NEW_FEATURES:
        a, b = base[k][:, : cut + 1], pois[k][:, : cut + 1]
        assert np.array_equal(np.isnan(a), np.isnan(b)) and np.allclose(a[np.isfinite(a)], b[np.isfinite(b)]), k
    assert np.isfinite(base["dp21"][:, cut]).all()
