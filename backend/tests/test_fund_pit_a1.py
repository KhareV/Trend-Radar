"""tools/personal/fund_pit_a1.py: point-in-time fundamental characteristics from as-filed XBRL (synthetic fixtures only)."""
from __future__ import annotations

import datetime as dt
import importlib
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DOC = b"""<?xml version="1.0" encoding="UTF-8"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:in-bse-fin="http://www.bseindia.com/xbrl/fin/2020-03-31/in-bse-fin">
 <xbrli:context id="Dim1"><xbrli:entity><xbrli:identifier scheme="x">T</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2021-01-01</xbrli:startDate><xbrli:endDate>2021-03-31</xbrli:endDate></xbrli:period>
  <xbrli:scenario><xbrldi:explicitMember dimension="in-bse-fin:SegmentsAxis">in-bse-fin:A</xbrldi:explicitMember></xbrli:scenario></xbrli:context>
 <xbrli:context id="BS"><xbrli:entity><xbrli:identifier scheme="x">T</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:instant>2021-03-31</xbrli:instant></xbrli:period></xbrli:context>
 <in-bse-fin:DateOfStartOfReportingPeriod contextRef="OneD">2021-01-01</in-bse-fin:DateOfStartOfReportingPeriod>
 <in-bse-fin:DateOfEndOfReportingPeriod contextRef="OneD">2021-03-31</in-bse-fin:DateOfEndOfReportingPeriod>
 <in-bse-fin:DateOfStartOfReportingPeriod contextRef="FourD">2020-04-01</in-bse-fin:DateOfStartOfReportingPeriod>
 <in-bse-fin:DateOfEndOfReportingPeriod contextRef="FourD">2021-03-31</in-bse-fin:DateOfEndOfReportingPeriod>
 <in-bse-fin:DateOfStartOfFinancialYear contextRef="OneD">2020-04-01</in-bse-fin:DateOfStartOfFinancialYear>
 <in-bse-fin:ProfitLossForPeriod contextRef="OneD" unitRef="INR" decimals="-5">500</in-bse-fin:ProfitLossForPeriod>
 <in-bse-fin:ProfitLossForPeriod contextRef="FourD" unitRef="INR" decimals="-5">2000</in-bse-fin:ProfitLossForPeriod>
 <in-bse-fin:ProfitLossForPeriod contextRef="Dim1" unitRef="INR" decimals="-5">999</in-bse-fin:ProfitLossForPeriod>
 <in-bse-fin:CashFlowsFromUsedInOperatingActivities contextRef="OneD" unitRef="INR" decimals="-5">2600</in-bse-fin:CashFlowsFromUsedInOperatingActivities>
 <in-bse-fin:PaidUpValueOfEquityShareCapital contextRef="OneD" unitRef="INR" decimals="-5">100</in-bse-fin:PaidUpValueOfEquityShareCapital>
 <in-bse-fin:PaidUpValueOfEquityShareCapital contextRef="FourD" unitRef="INR" decimals="-5">100</in-bse-fin:PaidUpValueOfEquityShareCapital>
 <in-bse-fin:FaceValueOfEquityShareCapital contextRef="OneD" unitRef="INRPerShare" decimals="INF">10</in-bse-fin:FaceValueOfEquityShareCapital>
 <in-bse-fin:ReserveExcludingRevaluationReserves contextRef="OneD" unitRef="INR" decimals="-5">900</in-bse-fin:ReserveExcludingRevaluationReserves>
 <in-bse-fin:Assets contextRef="BS" unitRef="INR" decimals="-5">5000</in-bse-fin:Assets>
</xbrli:xbrl>"""


def _mod(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("TRENDRADAR_HOME", raising=False)
    for p in ("tools/personal", "backend"):
        if str(ROOT / p) not in sys.path:
            sys.path.insert(0, str(ROOT / p))
    for m in ("trhome", "fund_pit_a1"):
        sys.modules.pop(m, None)
    return importlib.import_module("fund_pit_a1")


def _rec(F, raw=DOC, pe="2021-03-31", ps="2021-01-01", publish="2021-04-20 18:00:00", basis="C"):
    return {"seq": "1", "symbol": "TESTCO", "basis": basis, "period_start": ps, "period_end": pe, "publish": publish, "bank": "N", **F.parse_doc(raw)}


def test_undefined_main_columns_use_stated_periods_and_dimensional_facts_are_ignored(tmp_path, monkeypatch):
    F = _mod(tmp_path, monkeypatch)
    f = F.parse_doc(DOC)["facts"]
    assert f["ProfitLossForPeriod"] == {"D:2021-01-01:2021-03-31": 500.0, "D:2020-04-01:2021-03-31": 2000.0}   # Dim1 (999) dropped
    assert f["Assets"] == {"I:2021-03-31": 5000.0}
    assert f["PaidUpValueOfEquityShareCapital"] == {"S": 100.0}


def test_annual_summary_cash_flow_column_reserves_book_and_shares(tmp_path, monkeypatch):
    F = _mod(tmp_path, monkeypatch)
    s = F.summarise(_rec(F))
    assert s["ytd_months"] == 12 and s["np"] == 2000.0                  # year-to-date column, not the quarter
    assert s["cfo"] == 2600.0 and "CF_IN_MAIN_COLUMN" in s["flags"]      # older taxonomy convention, flagged
    assert s["book"] == 1000.0 and s["book_src"] == "RESERVES" and s["shares"] == 10.0


def test_reserves_below_five_percent_of_paid_up_and_exact_zeros_stay_missing(tmp_path, monkeypatch):
    F = _mod(tmp_path, monkeypatch)
    low = DOC.replace(b">900</in-bse-fin:ReserveExcludingRevaluationReserves>", b">4</in-bse-fin:ReserveExcludingRevaluationReserves>")
    assert F.summarise(_rec(F, low))["book"] is None
    zero = DOC.replace(b'contextRef="FourD" unitRef="INR" decimals="-5">2000<', b'contextRef="FourD" unitRef="INR" decimals="-5">0<')
    assert F.summarise(_rec(F, zero))["np"] is None


def _doc(pe, months, publish, np_, basis="C", **kw):
    pe = dt.date.fromisoformat(pe)
    fy0 = dt.date(pe.year - (1 if pe.month <= 3 else 0), 4, 1)
    d = {"symbol": "TESTCO", "basis": basis, "pe": pe, "publish": publish, "fy0": fy0, "ytd_months": months, "np_own": np_, "np": np_, "cfo": None, "div": None,
         "book": 1000.0, "assets": None, "shares": 10.0, "fin_doc": False, "nonfin_doc": True, "capex_ppe": None, "capex_int": None}
    d.update(kw)
    return d


def test_ttm_is_ytd_plus_previous_annual_minus_year_ago_and_needs_one_basis(tmp_path, monkeypatch):
    F = _mod(tmp_path, monkeypatch)
    ann = _doc("2024-03-31", 12, "2024-05-01 18:00:00", 400.0)
    ago = _doc("2023-09-30", 6, "2023-11-01 18:00:00", 180.0)
    cur = _doc("2024-09-30", 6, "2024-11-01 18:00:00", 250.0)
    assert F.ttm([ago, ann, cur], "np_own", cur) == 250.0 + 400.0 - 180.0
    assert F.ttm([dict(ago, basis="S"), ann, cur], "np_own", cur) is None
    assert F.ttm([ann], "np_own", ann) == 400.0


def test_future_documents_are_never_known_and_stale_references_are_dropped(tmp_path, monkeypatch):
    F = _mod(tmp_path, monkeypatch)
    a = dict(_doc("2024-03-31", 12, "2024-05-01 18:00:00", 4e7, book=1e8), sess=10)
    future = dict(_doc("2025-03-31", 12, "2025-05-01 18:00:00", 9e9), sess=11)
    by = {"TESTCO": [a, future]}
    assert F.known_docs(by, ["TESTCO"], 10) == [a]                      # published after the origin session: invisible
    one = lambda pe: 1e8                                                # noqa: E731  10 shares x 1e8 -> mcap 1e9 INR
    out = F.char_at([a], dt.date(2024, 6, 3), one)
    assert math.isclose(out["ey"], 0.04) and math.isclose(out["bm"], 0.1) and math.isclose(out["roe"], 0.4)
    stale = F.char_at([a], dt.date(2025, 9, 1), one)                    # 519 days after the period end
    assert all(math.isnan(v) for v in stale.values())


def test_mcap_outside_the_plausible_range_is_a_unit_error(tmp_path, monkeypatch):
    F = _mod(tmp_path, monkeypatch)
    a = _doc("2024-03-31", 12, "2024-05-01 18:00:00", 4e7, book=1e8)
    out = F.char_at([a], dt.date(2024, 6, 3), lambda pe: 1000.0)        # mcap 1e4 INR: implausible -> no market-based feature
    assert math.isnan(out["ey"]) and math.isnan(out["bm"]) and math.isfinite(out["roe"])


def test_financials_get_no_industrial_cash_flow_or_accrual_features(tmp_path, monkeypatch):
    F = _mod(tmp_path, monkeypatch)
    a = _doc("2024-03-31", 12, "2024-05-01 18:00:00", 4e7, cfo=3e7, assets=5e8, book=1e8, fin_doc=True)
    out = F.char_at([a], dt.date(2024, 6, 3), lambda pe: 1e8)
    assert math.isfinite(out["ey"]) and all(math.isnan(out[f]) for f in F.NONFIN_ONLY)


def test_ttm_refuses_odd_year_to_date_lengths(tmp_path, monkeypatch):
    F = _mod(tmp_path, monkeypatch)
    odd = _doc("2025-12-31", 15, "2026-02-01 18:00:00", 500.0)
    assert F.ttm([odd], "np_own", odd) is None


def _frame(F, n_o=80, n=60, seed=0):
    import numpy as np
    import pandas as pd
    rng = np.random.default_rng(seed)
    rows = []
    for k in range(n_o):
        o = f"2020-{1 + k // 28:02d}-{1 + k % 28:02d}"
        y = rng.standard_normal(n)
        base = 0.1 * y + rng.standard_normal(n)
        for j in range(n):
            rows.append({"origin": o, "a": j, "y": y[j], "STACK": base[j], **{f: rng.standard_normal() for f in F.FEATS}})
    x = pd.DataFrame(rows)
    x["base"] = x.groupby("origin").STACK.transform(F.rk)
    return x, pd.Series({o: 10 * k for k, o in enumerate(sorted(x.origin.unique()))})


def test_overlay_mechanics_constant_label_copy_and_uncovered_rows(tmp_path, monkeypatch):
    F = _mod(tmp_path, monkeypatch)
    x, _ = _frame(F, n_o=6)
    x["const"] = 1.0
    assert abs(F.gains(x, "const").abs().max()) < 1e-12                # a constant score changes no ranking
    x["copy"] = x.y
    assert (F.gains(x, "copy") > 0).all()
    x["none"] = float("nan")
    assert abs(F.gains(x, "none").abs().max()) < 1e-12                 # uncovered rows keep the base rank


def test_joint_scores_never_see_labels_inside_the_embargo(tmp_path, monkeypatch):
    import numpy as np
    F = _mod(tmp_path, monkeypatch)
    monkeypatch.setitem(F.JOINT, "min_train_origins", 20)
    x, sess = _frame(F)
    win = sorted(x.origin.unique())[40:]
    a = F.joint_scores(x, win, sess)
    t = win[10]
    i = sess[t]
    later = [o for o in sess.index if sess[o] + 22 > i]               # labels not yet matured at t (within the embargo or after)
    x2 = x.copy()
    m = x2.origin.isin(later)
    x2.loc[m, "y"] = np.random.default_rng(1).standard_normal(int(m.sum()))
    b = F.joint_scores(x2, win, sess)
    sel = x.origin == t
    assert np.allclose(a[sel], b[sel])
    late = x.origin == win[-1]                                         # power check: a later refit does see the changed labels
    assert not np.allclose(a[late], b[late])
    assert a[x.origin.isin(sorted(x.origin.unique())[:20])].isna().all()   # before any fitted model: not scored
