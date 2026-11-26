"""tools/personal/trade_structure_a1.py: trade-count parsing guards and window features (synthetic data only)."""
from __future__ import annotations

import importlib
import io
import math
import sys
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def _mod(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("TRENDRADAR_HOME", raising=False)
    for p in ("tools/personal", "backend"):
        if str(ROOT / p) not in sys.path:
            sys.path.insert(0, str(ROOT / p))
    for m in ("trhome", "trade_structure_a1"):
        sys.modules.pop(m, None)
    return importlib.import_module("trade_structure_a1")


def _zip(csv: str) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", csv)
    return b.getvalue()


def test_both_formats_and_invalid_trade_counts(tmp_path, monkeypatch):
    T = _mod(tmp_path, monkeypatch)
    old = ("SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN\n"
           "AAA,EQ,10,11,9,10,10,10,1000,10000,01-JAN-2020,50,INE1\nBBB,EQ,10,11,9,10,10,10,1000,10000,01-JAN-2020,2000,INE2\n"
           "CCC,EQ,10,11,9,10,10,10,1000,10000,01-JAN-2020,2.5,INE3\nDDD,N1,10,11,9,10,10,10,1000,10000,01-JAN-2020,5,INE4\n")
    d = T.read_day(_zip(old)).set_index("symbol")
    assert d.loc["AAA", "trades"] == 50 and math.isnan(d.loc["BBB", "trades"]) and math.isnan(d.loc["CCC", "trades"])   # > quantity / fractional
    assert "DDD" not in d.index                                                                                         # non-equity series
    new = "TckrSymb,SctySrs,ClsPric,TtlTrfVal,TtlTradgVol,TtlNbOfTxsExctd\nAAA,EQ,10,10000,1000,40\n"
    assert T.read_day(_zip(new)).trades.tolist() == [40.0]
    assert T.read_day(_zip("FOO,BAR\n1,2\n")).empty                                                                     # unknown schema: nothing


def test_windows_are_disjoint_and_decomposition_adds_up(tmp_path, monkeypatch):
    T = _mod(tmp_path, monkeypatch)
    D, i = 120, 110
    A = np.full(D, 1000.0)
    A[i - 20:i + 1] = 2000.0                                             # average trade value doubles in the short window only
    Tr = np.full(D, 100.0)
    on = np.full(D, 0.001)
    idr = np.full(D, 0.002)
    f = T.window_feats(A, Tr, on, idr, i)
    assert math.isclose(f["ats_chg21"], math.log(2.0)) and math.isclose(f["trd_chg21"], 0.0, abs_tol=1e-12)
    assert math.isclose(f["on21"] + f["oid_contrast21"], f["id21"]) and math.isclose(f["on21"], 0.021)
    A2 = A.copy()
    A2[i - 30:i - 20] = np.nan                                           # too few valid sessions in the long window -> missing
    A2[i - 83:i - 60] = np.nan
    assert math.isnan(T.window_feats(A2, Tr, on, idr, i)["ats_chg21"])
    assert all(math.isnan(v) for v in T.window_feats(A, Tr, on, idr, 50).values())                                       # not enough history


def test_run_refuses_inside_the_operations_window(tmp_path, monkeypatch):
    import datetime as dt
    T = _mod(tmp_path, monkeypatch)

    class Fake(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime(2026, 11, 28, 12, 0, tzinfo=tz)        # Saturday
    monkeypatch.setattr(T.dt, "datetime", Fake)
    try:
        T.stage_run()
        raise AssertionError("should refuse")
    except SystemExit as e:
        assert "operations window" in str(e)
