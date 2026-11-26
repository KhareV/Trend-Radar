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


def _x(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("TRENDRADAR_HOME", raising=False)
    sys.path.insert(0, str(ROOT / "tools/personal"))
    for m in ("trhome", "sec_guidance_extract"):
        sys.modules.pop(m, None)
    return importlib.import_module("sec_guidance_extract")


def test_accenture_fiscal_calendar_and_precise_income_statement_revenue(tmp_path, monkeypatch):
    X = _x(tmp_path, monkeypatch)
    assert X.acn_period(1, 2020) == "2019-11-30" and X.acn_period(2, 2020) == "2020-02-29" and X.acn_period(2, 2021) == "2021-02-28"
    t = ("Accenture Reports Strong Second-Quarter Fiscal 2020 Results ... Third Quarter Fiscal 2020 Accenture expects revenues for the third quarter of "
         "fiscal 2020 to be in the range of $10.75 billion to $11.15 billion ... Three Months Ended February 29, 2020 % of Revenues February 28, 2019 "
         "REVENUES: Revenues $ 11,141,505 100.0 %")
    r = X.acn(t)
    assert r["guidance_target"] == "2020-05-31" and r["guidance"] == (10.75, 11.15)
    assert r["actual_period"] == "2020-02-29" and abs(r["actual"] - 11.141505) < 1e-9 and r["actual_label_check"] == "HEADLINE_QUARTER_MATCH"


def test_cognizant_quarter_year_from_position_and_both_guidance_meanings(tmp_path, monkeypatch):
    X = _x(tmp_path, monkeypatch)
    t = ("Three Months Ended March 31, 2019 2018 Revenues $ 4,110 $ 3,912 ... First quarter 2019 revenue of $4.11 billion , up 5.1% ( 6.8% in constant currency) "
         "... Second quarter 2019 year-over-year revenue growth in the range of 3.9-4.9% in constant currency ... translating to growth of 2.6-3.6% ($4.11-$4.15 billion)")
    r = X.ctsh(t)
    assert r["actual_period"] == "2019-03-31" and r["actual"] == 4.11 and r["actual_cc_growth"] == 6.8
    assert r["metric"] == "CC_growth_pct" and r["guidance_target"] == "2019-06-30" and r["guidance_usd_translated"] == (4.11, 4.15)
    t2 = "Three Months Ended December 31, 2020 2019 Revenues $ 4,189 ... First quarter revenue expected to be $4.34-$4.38 billion, or growth of 2.8-3.8%"
    assert X.ctsh(t2)["guidance_target"] == "2021-03-31"                # no year in the label: the next first quarter after the reported quarter
