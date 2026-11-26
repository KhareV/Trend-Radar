"""tools/personal/precision_checks_20261126.py: prospective fixes for the filing-basis selection and the market-cap carry (synthetic fixtures only)."""
from __future__ import annotations

import datetime as dt
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _mod(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("TRENDRADAR_HOME", raising=False)
    for p in ("tools/personal", "backend"):
        if str(ROOT / p) not in sys.path:
            sys.path.insert(0, str(ROOT / p))
    for m in ("trhome", "precision_checks_20261126"):
        sys.modules.pop(m, None)
    return importlib.import_module("precision_checks_20261126")


T = dt.datetime


def test_earlier_standalone_is_used_until_consolidated_is_public(tmp_path, monkeypatch):
    P = _mod(tmp_path, monkeypatch)
    docs = [{"period_end": "2019-03-31", "basis": "S", "publish": T(2019, 5, 10, 18)}, {"period_end": "2019-03-31", "basis": "C", "publish": T(2019, 5, 25, 18)}]
    assert P.asof_select(docs, T(2019, 5, 15, 15, 30))["2019-03-31"]["basis"] == "S"        # consolidated not yet public
    assert P.asof_select(docs, T(2019, 5, 26, 15, 30))["2019-03-31"]["basis"] == "C"        # preferred once public
    assert P.asof_select(docs, T(2019, 5, 9))  == {}                                          # nothing public yet


def test_future_injection_and_revisions_follow_availability(tmp_path, monkeypatch):
    P = _mod(tmp_path, monkeypatch)
    docs = [{"period_end": "2020-03-31", "basis": "C", "publish": T(2020, 6, 1, 18), "v": 1},
            {"period_end": "2020-03-31", "basis": "C", "publish": T(2020, 6, 20, 18), "v": 2},   # revision
            {"period_end": "2020-06-30", "basis": "S", "publish": T(2030, 1, 1), "v": 9}]          # injected future document
    sel = P.asof_select(docs, T(2020, 6, 10, 15, 30))
    assert sel["2020-03-31"]["v"] == 1 and "2020-06-30" not in sel
    assert P.asof_select(docs, T(2020, 6, 21, 15, 30))["2020-03-31"]["v"] == 2


def test_omission_window_detection(tmp_path, monkeypatch):
    P = _mod(tmp_path, monkeypatch)
    first = {("X", "31-Mar-2019"): {"S": (T(2019, 5, 10), "BOTH", ["s1"]), "C": (T(2019, 5, 25), "BOTH", ["c1"])},
             ("Y", "31-Mar-2019"): {"S": (T(2019, 5, 30), "BOTH", ["s2"]), "C": (T(2019, 5, 25), "BOTH", ["c2"])}}
    w = P.omission_windows(first, fetched={"c1", "c2"})
    assert [x["symbol"] for x in w] == ["X"] and not w[0]["standalone_fetched"] and round(w[0]["gap_days"]) == 15
    assert P.omission_windows(first, fetched={"s1"})[0]["standalone_fetched"]


def test_cap_uses_share_count_events_only(tmp_path, monkeypatch):
    P = _mod(tmp_path, monkeypatch)
    assert P.cap_at_origin(100.0, 1e6, [], "2024-03-31", "2024-06-03") == 1e8
    assert P.cap_at_origin(50.0, 1e6, [("2024-05-02", 2.0)], "2024-03-31", "2024-06-03") == 1e8     # 1:1 split after the period end
    assert P.cap_at_origin(50.0, 1e6, [("2024-03-15", 2.0)], "2024-03-31", "2024-06-03") == 5e7     # before the period end: already in shares
    assert P.cap_at_origin(50.0, 1e6, [("2024-07-01", 2.0)], "2024-03-31", "2024-06-03") == 5e7     # after the origin: not yet effective
    assert P.cap_at_origin(0.0, 1e6, [], "2024-03-31", "2024-06-03") is None
