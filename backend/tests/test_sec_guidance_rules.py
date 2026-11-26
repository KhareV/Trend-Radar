"""tools/personal/sec_guidance_preflight.py pure rules, with the owner's verified examples as fixtures (no network)."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# owner-supplied original-guidance / first-actual pairs (precision package, 26 Nov 2026); values as printed, units per row
EXAMPLES = [("ACN Q1 FY20 (Nov 2019)", 11.36, 10.90, 11.20, 2.81), ("ACN Q2 FY20 (Feb 2020)", 11.14, 10.85, 11.15, 1.27),
            ("ACN Q3 FY20 (May 2020)", 11.00, 10.75, 11.15, 0.46), ("CTSH Q2 2019", 4.14, 4.11, 4.15, 0.24),
            ("WIT Q3 FY21 original", 2071.0, 2022.0, 2062.0, 1.42), ("WIT Q3 FY21 FX-restated range", 2071.0, 2034.0, 2074.0, 0.83)]


def _mod(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("TRENDRADAR_HOME", raising=False)
    sys.path.insert(0, str(ROOT / "tools/personal"))
    for m in ("trhome", "sec_guidance_preflight"):
        sys.modules.pop(m, None)
    return importlib.import_module("sec_guidance_preflight")


@pytest.mark.parametrize("name,actual,low,high,expected", EXAMPLES)
def test_midpoint_deviation_reproduces_the_examples(tmp_path, monkeypatch, name, actual, low, high, expected):
    G = _mod(tmp_path, monkeypatch)
    assert round(G.midpoint_deviation(actual, low, high), 2) == expected


def test_original_and_restated_vintages_stay_distinct_and_withheld_is_unknown(tmp_path, monkeypatch):
    G = _mod(tmp_path, monkeypatch)
    assert G.midpoint_deviation(2071.0, 2022.0, 2062.0) != G.midpoint_deviation(2071.0, 2034.0, 2074.0)
    assert G.midpoint_deviation(2071.0, None, None) is None                    # WIT Q1 FY21 guidance withheld (Apr 2020): unknown, not 0
    assert G.midpoint_deviation(1.0, 2.0, 1.0) is None


def test_acceptance_clock_in_ist(tmp_path, monkeypatch):
    G = _mod(tmp_path, monkeypatch)
    assert G.accepted_to_ist("2020-03-19T10:48:16.000Z").strftime("%Y-%m-%d %H:%M:%S") == "2020-03-19 16:18:16"    # 06:48:16 EDT
    assert G.accepted_to_ist("2019-06-19T16:38:08.000Z").strftime("%Y-%m-%d %H:%M:%S") == "2019-06-19 22:08:08"    # 12:38:08 EDT


def test_after_close_release_is_first_usable_next_session(tmp_path, monkeypatch):
    G = _mod(tmp_path, monkeypatch)
    s = ["2020-03-18", "2020-03-19", "2020-03-20", "2020-03-23"]
    assert G.first_usable_session("2020-03-19T10:48:16.000Z", s) == "2020-03-20"               # 16:48 IST with buffer > 15:30 close
    assert G.first_usable_session("2020-03-19T10:48:16.000Z", s, extra_sessions=1) == "2020-03-23"
    assert G.first_usable_session("2020-03-19T03:00:00.000Z", s) == "2020-03-19"               # 09:00 IST: known by that day's close


def _wit(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    sys.path.insert(0, str(ROOT / "tools/personal"))
    sys.modules.pop("wit_guidance_extract", None)
    return importlib.import_module("wit_guidance_extract")


Q4 = ("Highlights of the Results Results for the Year ended March 31, 2019: Gross Revenue was 585.8 billion IT Services Segment Reported Revenue was "
      "$8,120.3 million, an increase Results for the Quarter ended March 31, 2019: Gross Revenue was 150.1 billion IT Services Segment Revenue was "
      "$2,075.5 million, an increase. Outlook for the Quarter ending June 30, 2019 We expect Revenue from our IT Services business to be in the range "
      "of $2,046 million to $2,087 million*")


def test_period_comes_from_explicit_labels_not_number_size(tmp_path, monkeypatch):
    W = _wit(tmp_path, monkeypatch)
    assert W.quarter_actuals(Q4) == {"2019-03-31": {2075.5}}                           # the year figure is in a Year section: ignored
    assert W.outlook(Q4) == ("2019-06-30", (2046.0, 2087.0))
    big = Q4.replace("$2,075.5 million", "$3,500.0 million")                         # an unusually large quarter is still taken (no proximity rule)
    assert W.quarter_actuals(big) == {"2019-03-31": {3500.0}}
    assert W.outlook("no outlook here") == (None, None)
