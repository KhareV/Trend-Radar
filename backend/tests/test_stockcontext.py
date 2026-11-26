"""The stock page's measured inputs and long price history: one security loads exactly as in the research panel (same rows, same price-basis
corrections), percentiles share ties, units convert as labelled, announcements are newest first and shortened, the insider summary is anonymous and
windowed, and the service states UNAVAILABLE instead of guessing. Disposable stores only."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import math
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from app.forecast import service as SV
from app.forecast import stockcontext as SC
from app.forecast.longhist import load_store, load_symbol


def _csv(path, dates, close, adj=None, vol=1000.0):
    adj = close if adj is None else adj
    df = pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close, "Adj Close": adj, "Volume": vol, "Dividends": 0.0, "Stock Splits": 0.0}, index=pd.DatetimeIndex(dates, name="Date"))
    with gzip.open(path, "wt") as fh:
        df.to_csv(fh)


@pytest.fixture
def store(tmp_path):
    dates = pd.bdate_range("2024-01-01", periods=60)
    rng = np.random.default_rng(1)
    _csv(tmp_path / "^NSEI.csv.gz", dates, 20000 * np.exp(np.cumsum(0.01 * rng.standard_normal(60))))
    a = 100 * np.exp(np.cumsum(0.02 * rng.standard_normal(60)))
    a[30:] = a[30:] / 5                                                                   # a 5:1 split the provider applied one session early
    _csv(tmp_path / "AAA.NS.csv.gz", dates, a)
    _csv(tmp_path / "BBB.NS.csv.gz", dates[10:], 50 * np.exp(np.cumsum(0.015 * rng.standard_normal(50))), adj=50 * np.exp(np.cumsum(0.015 * rng.standard_normal(50))) * 0.9)
    (tmp_path / "manifest.ndjson").write_text("\n".join(json.dumps({"symbol": s, "rows": 60}) for s in ("^NSEI", "AAA.NS", "BBB.NS")) + "\n")
    (tmp_path / "price-basis-corrections.json").write_text(json.dumps({"schema": "TR_PRICE_BASIS_CORRECTIONS_V1", "corrections": [{"ticker": "AAA.NS", "date": str(dates[30].date()), "ratio": 5}]}))
    return tmp_path


def test_one_security_loads_exactly_as_in_the_research_panel(store):
    full = load_store(store)
    for t in ("AAA.NS", "BBB.NS"):
        one = load_symbol(store, t)
        k = full.tickers.index(t)
        assert all(np.array_equal(getattr(one, f)[0], getattr(full, f)[k], equal_nan=True) for f in ("open", "high", "low", "close", "raw_close", "volume"))
        assert one.first_valid[0] == full.first_valid[k]
    assert load_symbol(store, "NOPE.NS") is None


def test_percentiles_share_ties_and_units_convert_as_labelled():
    p = SimpleNamespace(tickers=("A", "B", "C", "D"))
    el = np.ones((4, 1), dtype=bool)
    cols = {"mgmt63": np.array([[0.0], [0.0], [0.0], [3.0]]), "vol63": np.array([[0.01], [0.02], [np.nan], [0.03]]),
            "ann_cnt21": np.array([[math.log1p(12)], [0.0], [0.0], [0.0]]), "dp21": np.array([[31.0], [50.0], [60.0], [np.nan]]), "volume_trend": np.array([[math.log(0.5)], [0.0], [0.0], [0.0]])}
    out = SC.build(p, cols, el, ["S", "S", "S", "S"], 0)
    item = lambda t, k: next(i for i in out[t]["items"] if i["key"] == k)              # noqa: E731
    assert item("A", "mgmt63")["percentile"] == item("B", "mgmt63")["percentile"] == item("C", "mgmt63")["percentile"] == 37.5       # three tied zeros share ranks 1-3
    assert item("D", "mgmt63")["percentile"] == 87.5
    assert math.isclose(item("B", "vol63")["value"], 0.02 * math.sqrt(252), rel_tol=1e-5) and item("C", "vol63")["value"] is None and item("C", "vol63")["percentile"] is None
    assert item("A", "ann_cnt21")["value"] == 12 and math.isclose(item("A", "dp21")["value"], 0.31) and math.isclose(item("A", "volume_trend")["value"], -0.5)


def test_announcements_are_newest_first_and_the_insider_summary_has_no_names(tmp_path):
    ann = [{"an_dt": "01-Nov-2026 10:00:00", "exchdisstime": "01-Nov-2026 10:00:05", "desc": "Old", "attchmntText": "x"},
           {"an_dt": "17-Nov-2026 16:38:00", "exchdisstime": "17-Nov-2026 16:38:04", "desc": "New", "attchmntText": "y" * 400}]
    (tmp_path / "ann").mkdir()
    (tmp_path / "ann" / "AAA.json.gz").write_bytes(gzip.compress(json.dumps(ann).encode()))
    rows = SC.recent_announcements(tmp_path / "ann", "AAA")
    assert [r["category"] for r in rows] == ["New", "Old"] and len(rows[0]["subject"]) == 221 and rows[0]["subject"].endswith("…")
    pit = [{"acqName": "A PERSON", "personCategory": "Promoter Group", "acqMode": "Market Purchase", "acqtoDt": "10-Nov-2026", "secAcq": "100", "secVal": "50000"},
           {"acqName": "B PERSON", "personCategory": "Promoters", "acqMode": "Market Purchase", "acqtoDt": "12-Nov-2026", "secAcq": "50", "secVal": "26000"},
           {"acqName": "C PERSON", "personCategory": "Other", "acqMode": "Market Sale", "acqtoDt": "01-Jan-2026", "secAcq": "10", "secVal": "1"}]
    (tmp_path / "pit").mkdir()
    (tmp_path / "pit" / "AAA.json.gz").write_bytes(gzip.compress(json.dumps(pit).encode()))
    s = SC.insider_summary(tmp_path / "pit", "AAA", dt.date(2026, 11, 20))
    assert s["disclosures_on_record"] == 3 and s["groups"] == [{"category": "Promoter or promoter group", "mode": "Market Purchase", "disclosures": 2, "shares": 150.0, "value_inr": 76000.0}]
    assert "PERSON" not in json.dumps(s)                                                    # no names, ever
    assert SC.insider_summary(tmp_path / "pit", "ZZZ", dt.date(2026, 11, 20)) is None


def test_the_service_states_unavailable_and_serves_what_the_files_hold(store, tmp_path, monkeypatch):
    monkeypatch.delenv("TR_STOCK_CONTEXT", raising=False)
    monkeypatch.delenv("TR_PRICE_STORE", raising=False)
    assert SV.stock_context("AAA")["state"] == "UNAVAILABLE" and SV.stock_price_history("AAA")["state"] == "UNAVAILABLE"
    ctx = tmp_path / "ctx.json"
    ctx.write_text(json.dumps({"schema": SC.SCHEMA, "as_of_session": "2024-03-22", "built_utc": "x", "sources": {"prices": "p"}, "stocks": {"AAA.NS": {"sector": "S", "eligible": True, "items": [], "announcements": [], "insider_trading": None}}}))
    monkeypatch.setenv("TR_STOCK_CONTEXT", str(ctx))
    monkeypatch.setenv("TR_PRICE_STORE", str(store))
    c = SV.stock_context("aaa")
    assert c["state"] == "AVAILABLE" and c["ticker"] == "AAA.NS" and c["as_of_session"] == "2024-03-22" and SV.stock_context("BBB")["state"] == "UNAVAILABLE"
    h = SV.stock_price_history("AAA.NS")
    one = load_symbol(store, "AAA.NS")
    assert h["state"] == "AVAILABLE" and len(h["bars"]) == int(np.isfinite(one.close[0]).sum()) and math.isclose(h["bars"][-1]["close"], round(float(one.close[0, -1]), 4))
    assert math.isclose(h["bars"][0]["close"], round(float(one.close[0, 0]), 4))            # the split-corrected (adjusted) series, as the research uses
    with pytest.raises(ValueError):
        SV.stock_price_history("../etc/passwd")
