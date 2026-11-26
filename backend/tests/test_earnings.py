"""as-filed earnings parsing and point-in-time features (backend/app/forecast/earnings.py): synthetic documents only, no network."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from app.forecast import earnings as E

NS = ('xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:in-bse-fin="http://www.bseindia.com/xbrl/fin/2019-09-30/in-bse-fin"')


def meta(seq="1", symbol="AAA", to="31-Dec-2024", frm="01-Oct-2024", cons="Consolidated", bc="29-Jan-2025 11:00:00", dis="29-Jan-2025 11:00:10", fmt="New", bank="N"):
    return {"seqNumber": seq, "symbol": symbol, "toDate": to, "fromDate": frm, "consolidated": cons, "broadCastDate": bc, "exchdisstime": dis, "format": fmt, "audited": "Un-Audited", "bank": bank, "cumulative": "Non-cumulative"}


def xbrl(q: dict, ytd: dict | None = None, quarter=("2024-10-01", "2024-12-31"), fy="2024-04-01", currency="INR", define_main=True, comp: dict | None = None, ytd_dates=("2024-04-01", "2024-12-31")) -> bytes:
    def facts(col, d):
        return "".join(f'<in-bse-fin:{k} contextRef="{col}" unitRef="INR" decimals="-5">{v}</in-bse-fin:{k}>' for k, v in d.items())
    ctxs = ""
    if define_main:
        ctxs += f'<xbrli:context id="OneD"><xbrli:entity><xbrli:identifier scheme="x">A</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>{quarter[0]}</xbrli:startDate><xbrli:endDate>{quarter[1]}</xbrli:endDate></xbrli:period></xbrli:context>'
    # the year-to-date column is DEFINED with the quarter's dates, as real filings do
    ctxs += f'<xbrli:context id="FourD"><xbrli:entity><xbrli:identifier scheme="x">A</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>{quarter[0]}</xbrli:startDate><xbrli:endDate>{quarter[1]}</xbrli:endDate></xbrli:period></xbrli:context>'
    body = f'<in-bse-fin:DateOfStartOfFinancialYear contextRef="OneD">{fy}</in-bse-fin:DateOfStartOfFinancialYear>'
    body += f'<in-bse-fin:DescriptionOfPresentationCurrency contextRef="OneD">{currency}</in-bse-fin:DescriptionOfPresentationCurrency>'
    body += f'<in-bse-fin:DateOfStartOfReportingPeriod contextRef="OneD">{quarter[0]}</in-bse-fin:DateOfStartOfReportingPeriod><in-bse-fin:DateOfEndOfReportingPeriod contextRef="OneD">{quarter[1]}</in-bse-fin:DateOfEndOfReportingPeriod>'
    body += facts("OneD", q)
    if ytd is not None:
        body += f'<in-bse-fin:DateOfStartOfReportingPeriod contextRef="FourD">{ytd_dates[0]}</in-bse-fin:DateOfStartOfReportingPeriod><in-bse-fin:DateOfEndOfReportingPeriod contextRef="FourD">{ytd_dates[1]}</in-bse-fin:DateOfEndOfReportingPeriod>'
        body += facts("FourD", ytd)
    if comp is not None:
        ya = ("2023-10-01", "2023-12-31")
        ctxs += f'<xbrli:context id="ThreeD"><xbrli:entity><xbrli:identifier scheme="x">A</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>{ya[0]}</xbrli:startDate><xbrli:endDate>{ya[1]}</xbrli:endDate></xbrli:period></xbrli:context>'
        body += f'<in-bse-fin:DateOfStartOfReportingPeriod contextRef="ThreeD">{ya[0]}</in-bse-fin:DateOfStartOfReportingPeriod><in-bse-fin:DateOfEndOfReportingPeriod contextRef="ThreeD">{ya[1]}</in-bse-fin:DateOfEndOfReportingPeriod>'
        body += facts("ThreeD", comp)
    return f'<?xml version="1.0"?><xbrli:xbrl {NS}>{ctxs}{body}</xbrli:xbrl>'.encode()


Q = {"RevenueFromOperations": 1000e6, "OtherIncome": 20e6, "Income": 1020e6, "ProfitBeforeTax": 150e6, "TaxExpense": 40e6, "ProfitLossForPeriod": 110e6}


def test_quarter_column_is_taken_not_year_to_date():
    ytd = {**Q, "RevenueFromOperations": 3000e6, "ProfitLossForPeriod": 330e6}
    r = E.parse_xbrl(xbrl(Q, ytd), meta())
    assert r["items"]["sales"] == 1000e6 and r["items"]["net_profit"] == 110e6
    assert r["ytd"]["sales"] == 3000e6 and r["ytd"]["net_profit"] == 330e6
    assert r["flags"] == [] and r["sales_key"] == "revenue_ops"


def test_missing_main_context_uses_column_convention_only_when_end_date_matches():
    full = E.parse_xbrl(xbrl(Q, define_main=False), meta())                  # the column states its own period in facts: no convention needed
    assert full["items"]["net_profit"] == 110e6 and "COLUMN_BY_CONVENTION" not in full["flags"]
    doc = xbrl(Q, define_main=False).replace(b'<in-bse-fin:DateOfStartOfReportingPeriod contextRef="OneD">2024-10-01</in-bse-fin:DateOfStartOfReportingPeriod>', b"")
    r = E.parse_xbrl(doc, meta())
    assert r["items"]["net_profit"] == 110e6 and "COLUMN_BY_CONVENTION" in r["flags"]
    wrong_end = E.parse_xbrl(doc.replace(b"2024-12-31</in-bse-fin:DateOfEndOfReportingPeriod>", b"2024-09-30</in-bse-fin:DateOfEndOfReportingPeriod>"), meta())
    assert wrong_end["items"]["net_profit"] is None and "NO_QUARTER_COLUMN" in wrong_end["flags"]
    bad = E.parse_xbrl(xbrl(Q, define_main=False, quarter=("2024-07-01", "2024-09-30")), meta())          # filing is for another quarter than the listing says
    assert bad["items"]["net_profit"] is None and "NO_QUARTER_COLUMN" in bad["flags"] and not E.usable(bad)


def test_unit_other_than_rupees_leaves_money_missing_and_unusable():
    r = E.parse_xbrl(xbrl(Q, currency="USD"), meta())
    assert r["items"]["sales"] is None and "UNIT_UNKNOWN" in r["flags"] and not E.usable(r)


def test_doctype_and_entities_are_refused():
    r = E.parse_xbrl(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><x/>', meta())
    assert "DOCUMENT_UNPARSEABLE" in r["flags"] and not E.usable(r)


def test_ambiguous_duplicate_values_stay_missing():
    doc = xbrl(Q).replace(b"</xbrli:xbrl>", b'<in-bse-fin:ProfitLossForPeriod contextRef="OneD" unitRef="INR">999</in-bse-fin:ProfitLossForPeriod></xbrli:xbrl>')
    r = E.parse_xbrl(doc, meta())
    assert r["items"]["net_profit"] is None and "AMBIGUOUS_NET_PROFIT" in r["flags"]


def test_implausible_magnitude_is_flagged():
    r = E.parse_xbrl(xbrl({**Q, "ProfitLossForPeriod": 9e12}), meta())
    assert "IMPLAUSIBLE" in r["flags"] and not E.usable(r)


def test_bank_uses_total_income_as_top_line():
    q = {"InterestEarned": 500e6, "OtherIncome": 50e6, "Income": 550e6, "ProfitLossForThePeriod": 60e6, "ProfitLossFromOrdinaryActivitiesBeforeTax": 90e6, "TaxExpense": 30e6}
    r = E.parse_xbrl(xbrl(q), meta(bank="B"))
    assert r["sales_key"] == "total_income" and r["items"]["net_profit"] == 60e6 and r["items"]["pbt"] == 90e6


HTML = """<html><TABLE><TR><TD class=t1>Description</td><td class=tablehead> Amount(Rs. in lakhs)</td></tr>
<TR><TD class=t1>Net Sales/Income from Operation</td><TD class=t0 nowrap>30314.00</td></tr>
<TR><TD class=t1>Total Expenditure</td><TD class=t0 nowrap>203.00</td></tr>
<TR><TD class=t1>Other Income</td><TD class=t0 nowrap>34.00</td></tr>
<TR><TD class=t1>Profit(+)/Loss(-) from Ordinary Activities before tax</td><TD class=t0 nowrap>30145.00</td></tr>
<TR><TD class=t1>Tax Expense</td><TD class=t0 nowrap>1025.00</td></tr>
<TR><TD class=t1>Net Profit (+) / Loss (-) for the period </td><TD class=t0 nowrap>-</td></tr>
<TR><TD class=t1>Net Profit(+)/Loss(-) from Ordinary Activities after tax</td><TD class=t0 nowrap>29120.00</td></tr>
<TR><TD class=t1>Basic EPS after Extraordinary items (in Rs.)</td><TD class=t0 nowrap>28.80</td></tr>
</TABLE>Period Ended</td><td class=t0>30-Jun-2009</td></html>""".encode("latin-1")


def test_html_units_dash_and_label_priority():
    r = E.parse_html(HTML, meta(fmt="Old", to="30-Jun-2009", frm="01-Apr-2009", cons="Non-Consolidated", bc="16-Jul-2009 15:48:35", dis=None))
    assert r["items"]["sales"] == 30314.0 * 1e5                    # lakhs converted to rupees
    assert r["items"]["net_profit"] == 29120.0 * 1e5               # '-' on the 'for the period' line is ambiguous -> falls to the 'after tax' line, never to zero
    assert r["items"]["eps_basic"] == 28.8 and r["publish_quality"] == "AN_ONLY" and r["flags"] == []


def test_html_without_a_stated_unit_has_no_money():
    r = E.parse_html(HTML.replace(b"Rs. in lakhs", b""), meta(fmt="Old", to="30-Jun-2009", frm="01-Apr-2009"))
    assert r["items"]["sales"] is None and "UNIT_UNKNOWN" in r["flags"]


def test_html_period_mismatch_is_critical():
    r = E.parse_html(HTML, meta(fmt="Old", to="31-Mar-2009", frm="01-Jan-2009"))
    assert "PERIOD_MISMATCH" in r["flags"] and not E.usable(r)


# ------------------------------------------------------------------ features
def rec(sym, to_m, sales, npf, basis="CONSOLIDATED", pub="2024-02-01 10:00:00", key="revenue_ops", comp=None, ytd=None, flags=(), seq=None, q="BOTH", fy_start=None, start=None):
    d = dt.date(to_m // 12 if to_m % 12 else to_m // 12 - 1, to_m % 12 or 12, 28)
    seq = seq or f"{sym}{to_m}{basis}{pub}"
    return {"seq": seq, "doc_sha256": __import__("hashlib").sha256(seq.encode()).hexdigest(), "symbol": sym, "basis": basis, "period_start": start or "", "period_end": d.strftime("%d-%b-%Y"), "fmt": "XBRL", "publish": pub, "publish_quality": q, "bank": "N", "fy_start": fy_start,
            "items": {**{k: None for k in E.ITEMS}, "sales": sales, "net_profit": npf}, "ytd": {k: None for k in E.MONEY_ITEMS} if ytd is None else ytd, "sales_key": key, "flags": list(flags), "comp": comp or {}}


def mi(y, m):
    return y * 12 + m


def history(sym="AAA", basis="CONSOLIDATED", n=14, start=(2021, 3), growth=0.10, profit=100.0, sales=1000.0, pub_lag_days=40):
    out, (y, m) = [], start
    for i in range(n):
        pe = dt.date(y, m, 28)
        pub = (pe + dt.timedelta(days=pub_lag_days)).strftime("%Y-%m-%d") + " 10:00:00"
        out.append(rec(sym, mi(y, m), sales * (1 + growth) ** (i / 4.0) * 1e6, profit * (1 + growth) ** (i / 4.0) * 1e6, basis, pub))
        m += 3
        if m > 12:
            m -= 12
            y += 1
    return out


def sessions(start="2021-01-01", n=1700):
    d = dt.date.fromisoformat(start)
    out = []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return tuple(out)


def test_yoy_uses_same_basis_and_revenue_definition():
    h = history()
    st = {(r["basis"], E.month_index(r["period_end"])): r for r in h}
    f = E.quarter_features(st)
    assert abs(f["e_rev_yoy"] - 0.10) < 1e-6 and abs(f["e_np_yoy"] - 0.10) < 1e-6 and f["e_loss"] == 0.0 and abs(f["e_margin"] - 0.10) < 1e-6
    assert abs(f["e_margin_chg"]) < 1e-9
    # year-ago quarter exists only on the OTHER basis -> year-on-year must be missing, never mixed
    mixed = dict(st)
    last = max(m for _, m in st)
    key = ("CONSOLIDATED", last - 12)
    mixed[("STANDALONE", last - 12)] = mixed.pop(key)
    g = E.quarter_features(mixed)
    assert np.isnan(g["e_rev_yoy"]) and np.isnan(g["e_np_yoy"])
    # a different revenue definition in the base quarter -> missing
    odd = dict(st)
    odd[key] = {**odd[key], "sales_key": "total_income"}
    assert np.isnan(E.quarter_features(odd)["e_rev_yoy"])


def test_comparative_in_same_document_overrides_old_filing_restatement():
    h = history()
    last = h[-1]
    last["comp"] = {"yago": {"sales": 2000e6 * 0 + last["items"]["sales"] / 1.10 * 0.5, "net_profit": last["items"]["net_profit"] / 1.10 * 0.5}}      # prior year as restated: half of what the earlier filing said
    f = E.quarter_features({(r["basis"], E.month_index(r["period_end"])): r for r in h})
    assert abs(f["e_rev_yoy"] - (1.0 / (0.5 / 1.10) - 1.0)) < 1e-6


def test_losses_and_sign_safe_growth():
    h = history()
    last = h[-1]
    last["items"]["net_profit"] = -50e6
    f = E.quarter_features({(r["basis"], E.month_index(r["period_end"])): r for r in h})
    assert f["e_loss"] == 1.0 and f["e_np_yoy"] < 0 and -3.0 <= f["e_np_yoy"] <= 3.0 and f["e_margin"] < 0


def test_sue_proxy_needs_four_previous_changes_and_is_scaled_by_own_history():
    h = history(n=14)
    st = {(r["basis"], E.month_index(r["period_end"])): r for r in h}
    assert np.isfinite(E.quarter_features(st)["e_sue_proxy"])
    short = {k: v for k, v in st.items() if k[1] > max(m for _, m in st) - 12}
    assert np.isnan(E.quarter_features(short)["e_sue_proxy"])
    big = dict(st)
    k = ("CONSOLIDATED", max(m for _, m in st))
    big[k] = {**big[k], "items": {**big[k]["items"], "net_profit": big[k]["items"]["net_profit"] * 3}}
    assert E.quarter_features(big)["e_sue_proxy"] > E.quarter_features(st)["e_sue_proxy"] + 0.5


def test_reconciliation_mismatch_makes_the_quarter_missing():
    h = history(n=6)
    by = {E.month_index(r["period_end"]): r for r in h}
    ms = sorted(by)
    for r in h:
        r["fy_start"] = None
    # Q2 YTD = Q1 + Q2 consistent -> OK; inconsistent -> MISMATCH
    q1, q2 = by[ms[-2]], by[ms[-1]]
    q1["ytd"]["net_profit"] = q1["items"]["net_profit"]
    q2["ytd"]["net_profit"] = q1["items"]["net_profit"] + q2["items"]["net_profit"]
    assert E.reconcile(by)[ms[-1]] == "OK"
    q2["ytd"]["net_profit"] = q1["items"]["net_profit"] + q2["items"]["net_profit"] * 2
    assert E.reconcile(by)[ms[-1]] == "MISMATCH"
    f = E.quarter_features({(r["basis"], E.month_index(r["period_end"])): r for r in h})
    assert all(np.isnan(v) for v in f.values())


def feat(records, d):
    out, cov = E.compute(records, ("AAA.NS",), d)
    return out, cov


def test_publication_session_rule_after_close_and_single_stamp_delay():
    d = sessions()
    h = history(n=6)
    r = h[-1]
    day = dt.date.fromisoformat(r["publish"][:10])
    while day.weekday() >= 5:
        day += dt.timedelta(days=1)
    i = d.index(day.isoformat())
    base, _ = feat(h[:-1], d)
    same = lambda a, b, j: (a["e_np_yoy"][0, j] == b["e_np_yoy"][0, j]) or (np.isnan(a["e_np_yoy"][0, j]) and np.isnan(b["e_np_yoy"][0, j]))     # noqa: E731
    r["publish"] = f"{day.isoformat()} 16:10:00"                          # after the 15:30 close: usable from the NEXT session
    after, _ = feat(h, d)
    assert same(after, base, i) and not same(after, base, i + 1) and np.isfinite(after["e_np_yoy"][0, i + 1])
    r["publish"] = f"{day.isoformat()} 10:00:00"                          # during the session: usable at that session's close
    intraday, _ = feat(h, d)
    assert not same(intraday, base, i) and np.isfinite(intraday["e_np_yoy"][0, i])
    r["publish_quality"] = "AN_ONLY"                                       # single stamp: sensitivity delays it by whole sessions
    late, _ = E.compute(h, ("AAA.NS",), d, single_stamp_delay=2)
    assert same(late, base, i) and same(late, base, i + 1) and late["e_np_yoy"][0, i + 2] == intraday["e_np_yoy"][0, i + 2]


def test_no_look_ahead_a_later_filing_never_changes_earlier_sessions():
    d = sessions()
    h = history(n=14)
    full, _ = feat(h, d)
    part, _ = feat(h[:-1], d)
    pub = dt.date.fromisoformat(h[-1]["publish"][:10])
    i = d.index(next(x for x in d if x >= pub.isoformat()))
    for f in E.FEATURES:
        assert np.array_equal(full[f][0, : i], part[f][0, : i], equal_nan=True)


def test_resubmission_replaces_only_from_its_own_session():
    d = sessions()
    h = history(n=12)
    orig = h[-1]
    fix = {**orig, "seq": "fix", "publish": (dt.date.fromisoformat(orig["publish"][:10]) + dt.timedelta(days=30)).isoformat() + " 10:00:00", "items": {**orig["items"], "net_profit": orig["items"]["net_profit"] * 0.2}}
    a, _ = feat(h, d)
    b, _ = feat(h + [fix], d)
    i_fix = d.index(next(x for x in d if x >= fix["publish"][:10]))
    j = i_fix - 3
    assert a["e_np_yoy"][0, j] == b["e_np_yoy"][0, j]
    later = i_fix + 3
    assert b["e_np_yoy"][0, later] < a["e_np_yoy"][0, later] or np.isnan(a["e_np_yoy"][0, later])


def test_stale_quarter_expires_and_unusable_records_are_ignored():
    d = sessions(n=2200)
    h = history(n=8)
    out, cov = feat(h, d)
    last_pub = dt.date.fromisoformat(h[-1]["publish"][:10])
    far = d.index(next(x for x in d if x >= (last_pub + dt.timedelta(days=E.EXPIRY_DAYS + 60)).isoformat()))
    assert np.isnan(out["e_rev_yoy"][0, far]) and not cov[0, far]
    bad = [{**r, "flags": ["IMPLAUSIBLE"]} for r in h]
    out2, cov2 = feat(bad, d)
    assert not cov2.any()
    noparse = [{**r, "publish": None} for r in h]
    assert not feat(noparse, d)[1].any()


def test_zero_profit_is_not_a_loss():
    h = history()
    h[-1]["items"]["net_profit"] = 0.0
    assert E.quarter_features({(r["basis"], E.month_index(r["period_end"])): r for r in h})["e_loss"] == 0.0


def test_comparative_with_a_different_revenue_definition_is_not_used_for_acceleration():
    h = history()
    prev = h[-2]
    prev["sales_key"] = "total_income"                                     # previous quarter was filed with another top-line definition
    prev["comp"] = {"yago": {"sales": 1.0, "total_income": prev["items"]["sales"] / 1.1, "net_profit": 1.0}}
    f = E.quarter_features({(r["basis"], E.month_index(r["period_end"])): r for r in h})
    assert np.isfinite(f["e_rev_yoy"]) and np.isnan(f["e_rev_accel"])


def test_two_columns_for_the_same_quarter_with_different_values_are_ambiguous():
    doc = xbrl(Q).replace(b"</xbrli:xbrl>", b'<in-bse-fin:DateOfStartOfReportingPeriod contextRef="TwoD">2024-10-01</in-bse-fin:DateOfStartOfReportingPeriod><in-bse-fin:DateOfEndOfReportingPeriod contextRef="TwoD">2024-12-31</in-bse-fin:DateOfEndOfReportingPeriod><in-bse-fin:ProfitLossForPeriod contextRef="TwoD" unitRef="INR">999</in-bse-fin:ProfitLossForPeriod></xbrli:xbrl>')
    r = E.parse_xbrl(doc, meta())
    assert r["items"]["net_profit"] is None and "AMBIGUOUS_NET_PROFIT" in r["flags"]


def test_a_bank_of_the_integrated_filing_lists_is_recognised_from_the_document_not_from_the_list():
    q = {"InterestEarned": 500e6, "OtherIncome": 50e6, "Income": 550e6, "ProfitLossForThePeriod": 60e6, "ProfitLossFromOrdinaryActivitiesBeforeTax": 90e6, "TaxExpense": 30e6}
    r = E.parse_xbrl(xbrl(q), meta(bank=None))                                           # the integrated list has no bank field
    assert r["bank"] == "B" and r["sales_key"] == "total_income" and r["items"]["net_profit"] == 60e6
    head = xbrl({k: v for k, v in q.items() if k != "InterestEarned"}).replace(b"<?xml version=\"1.0\"?>", b"<?xml version=\"1.0\"?><!--IFBanking V2.1 (26-06-2026)-->")
    assert E.parse_xbrl(head, meta(bank=None))["sales_key"] == "total_income"            # the template header alone identifies it
    assert E.PARSER_VERSION.startswith("e2-")


def test_the_document_evidence_never_overrides_an_explicit_flag_and_never_turns_an_industrial_into_a_bank():
    q = {"InterestEarned": 500e6, "Income": 550e6, "ProfitLossForThePeriod": 60e6}
    assert E.parse_xbrl(xbrl(q), meta(bank="N"))["bank"] == "N"                          # the older listing said 'not a bank': kept
    r = E.parse_xbrl(xbrl(Q), meta(bank=None))
    assert r["bank"] is None and r["sales_key"] == "revenue_ops"                         # an ordinary company: revenue from operations, no bank flag
    assert E.parse_xbrl(xbrl({"Income": 550e6, "ProfitLossForPeriod": 60e6}), meta(bank=None))["sales_key"] is None   # total income alone, no template or bank element: the top line stays missing


# ---- regression: the verified RELIANCE filing (ISIN INE002A01018, July-September 2026, consolidated, disseminated 30 Oct 2026 21:32:55 IST) ---------------------------------------------------------------------
def test_a_segment_line_with_a_similar_label_and_the_year_to_date_column_never_replace_the_quarterly_revenue():
    """the three look-alikes of one filing: quarterly revenue from operations (the answer), the same element in the year-to-date column, and a segment revenue line with a similar label in the quarter column."""
    q = {"RevenueFromOperations": 3328610e6, "SegmentRevenueFromOperations": 3622680e6, "OtherIncome": 57930e6, "Income": 3386540e6, "ProfitBeforeTax": 386130e6, "ProfitLossForPeriod": 295500e6}
    ytd = {"RevenueFromOperations": 6447110e6, "SegmentRevenueFromOperations": 6900000e6, "OtherIncome": 123430e6, "Income": 6570540e6, "ProfitBeforeTax": 692430e6, "ProfitLossForPeriod": 527460e6}
    r = E.parse_xbrl(xbrl(q, ytd, quarter=("2026-07-01", "2026-09-30"), fy="2026-04-01", ytd_dates=("2026-04-01", "2026-09-30")), meta(seq="I207709", to="30-Sep-2026", frm="01-Jul-2026", bank=None))
    assert r["items"]["sales"] == 3328610e6 and r["ytd"]["sales"] == 6447110e6 and r["sales_key"] == "revenue_ops"
    assert 3622680e6 not in r["items"].values() and 3622680e6 not in r["ytd"].values() and 6900000e6 not in r["ytd"].values()      # the segment line is read by no item
    assert r["items"]["net_profit"] == 295500e6 and r["items"]["total_income"] == 3386540e6 and r["flags"] == []


def test_the_real_cached_reliance_filing_gives_the_quarterly_revenue_and_the_published_time():
    import gzip
    from pathlib import Path

    import pytest
    path = Path.home() / "Library/Application Support/TrendRadar/private-data/research/nse-results-docs/I207709.xml.gz"
    if not path.exists():
        pytest.skip("the cached source document is private data on the owner's machine")
    raw = gzip.decompress(path.read_bytes())
    assert b"INE002A01018" in raw
    r = E.parse_xbrl(raw, meta(seq="I207709", symbol="RELIANCE", to="30-Sep-2026", frm="01-Jul-2026", bc="30-Oct-2026 21:32:55", dis="30-Oct-2026 21:32:55", bank=None))
    assert r["items"]["sales"] == 3328610000000.0 and r["ytd"]["sales"] == 6447110000000.0 and r["flags"] == []              # Rs 332,861 crore (not 644,711 crore, not the 362,268 crore segment line)
    assert r["publish"] == "2026-10-30 21:32:55" and r["publish_quality"] == "BOTH"
    assert 3622680000000.0 not in r["items"].values() and 3622680000000.0 not in r["ytd"].values()


def test_no_record_published_after_the_origin_cutoff_by_its_raw_timestamp_changes_that_origin():
    """non-circular availability check (review finding): records are chosen for poisoning by the RAW publish string (later than '<origin date> 15:30:00'), not by the session-assignment function under test; a stamp exactly at 15:30:00 and a weekend stamp are included."""
    import copy
    d = sessions()
    h = history(n=12)
    day = dt.date.fromisoformat(h[-1]["publish"][:10])
    boundary = copy.deepcopy(h[-2])
    boundary["seq"], boundary["publish"] = "BOUNDARY", f"{h[-3]['publish'][:10]} 15:30:00"                 # exactly at the close: first usable at the NEXT session
    weekend = copy.deepcopy(h[-1])
    saturday = day + dt.timedelta(days=(5 - day.weekday()) % 7 or 7)
    weekend["seq"], weekend["publish"] = "WEEKEND", f"{saturday.isoformat()} 11:00:00"
    base = h + [boundary, weekend]
    clean, _ = feat(base, d)
    checked = 0
    for i in range(150, len(d) - 1, 9):
        cut = f"{d[i]} 15:30:00"
        pois = copy.deepcopy(base)
        for r in pois:
            if r["publish"] > cut:
                r["items"] = {k: (None if v is None else v * 9.0 + 5e9) for k, v in r["items"].items()}
        rev = copy.deepcopy(base[len(h) // 2])                                              # a post-cutoff revision of an already used quarter
        rev["seq"], rev["publish"] = f"REV{i}", f"{d[i]} 16:00:00"                                   # after the close of the origin day itself: first usable at the next session
        rev["items"] = {k: (None if v is None else v * 5.0 + 1e9) for k, v in rev["items"].items()}
        poisoned, _ = feat(pois + [rev], d)
        for k in E.FEATURES:
            a, b = clean[k][0, i], poisoned[k][0, i]
            assert (a == b) or (np.isnan(a) and np.isnan(b)), (k, d[i], a, b)
        checked += 1
    assert checked > 10


def test_the_replay_scorer_refuses_a_manifest_whose_hash_chain_was_tampered(tmp_path, monkeypatch):
    import sys
    from pathlib import Path as P
    from types import SimpleNamespace
    sys.path.insert(0, str(P(__file__).resolve().parents[2] / "tools/personal"))
    import replay_earnings as RE
    from app.forecast.hindcast import Ledger
    monkeypatch.setattr(RE, "OUT", tmp_path)
    (tmp_path / "ALL" / "gen").mkdir(parents=True)
    led = Ledger(tmp_path / "ALL" / "generation.ndjson")
    led.append({"kind": "REPLAY_GENERATION", "origin_session": "2024-01-08", "origin_index": 3, "predictions_file": "3.npz", "predictions_sha256": "0" * 64})
    led.append({"kind": "REPLAY_GENERATION", "origin_session": "2024-01-15", "origin_index": 8, "predictions_file": "8.npz", "predictions_sha256": "0" * 64})
    fn = tmp_path / "ALL" / "generation.ndjson"
    lines = fn.read_text().splitlines()
    fn.write_text("\n".join([lines[0].replace("2024-01-08", "2024-01-09"), lines[1]]) + "\n")            # edit an earlier record: the chain no longer verifies
    p = SimpleNamespace(close=np.ones((2, 20)), open=np.ones((2, 20)), dates=tuple(f"d{k}" for k in range(20)), tickers=("A.NS", "B.NS"))
    with pytest.raises(AssertionError, match="chain verification"):
        RE.score("ALL", p, None, [])


def test_the_stored_dated_example_obeys_the_registered_selection_rule():
    import gzip
    import json
    import sys
    from pathlib import Path as P
    root = P.home() / "Library/Application Support/TrendRadar/private-data/research"
    ex = root / "replay-v18/replay-example.json"
    if not ex.exists():
        pytest.skip("the replay record is private data on the owner's machine")
    d = json.loads(ex.read_text())
    origin = dt.date.fromisoformat(d["origin_session"])
    pub = dt.datetime.strptime(d["source_facts"]["published_ist"], "%Y-%m-%d %H:%M:%S")
    later = dt.datetime.strptime(d["excluded_release"]["published_ist"], "%Y-%m-%d %H:%M:%S")
    assert d["origin_session"] >= "2025-04-01"
    assert 0 <= (origin - pub.date()).days <= 120                                         # rule 2(a): the usable filing is at most 120 days old at the cutoff
    assert later.date() > origin or (later.date() == origin and later.time() >= dt.time(15, 30))      # rule 2(b): the excluded release is after the cutoff
    assert d["selection"]["chosen_index"] == d["selection"]["candidates"] // 2              # rule 3: element floor(n/2) of the alphabetically sorted candidates
    assert d["selection"]["candidates_alphabetical_first_last"][0] <= d["issuer"] <= d["selection"]["candidates_alphabetical_first_last"][1]
