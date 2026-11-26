"""P16 costs, portfolio ledger and execution: hand-computed golden cases (exact Decimal) and a seeded cash-conservation property test."""
from __future__ import annotations

import random
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from app.research.lab import costs as C
from app.research.lab import execution as X
from app.research.lab.contracts import LabError
from app.research.lab.portfolio import Portfolio
from tests import p16_oracles as O
from tests.p16_oracles import CLOSE_NEXT, OPEN_NEXT, Dm

Z = Decimal(0)
ZERO_CH = {k: Z for k in ("brokerage", "exchange_txn", "stt", "stamp", "gst", "total")}


def run(env, decisions, c=None, r=None, label="T"):
    return X.simulate(env, decisions, c or O.cost(), r or O.rule(), label)


def cash(res):
    return res["portfolio"].cash


def D(s):
    return Decimal(s)


# ------------------------------------------------------------------ costs.py
FULL = dict(brokerage_bps=3, brokerage_min_per_order=20, brokerage_flat_per_order=5, exchange_txn_bps=2.97, stt_buy_bps=10, stt_sell_bps=5, stamp_buy_bps=1.5, gst_pct_on_fees=18)


def test_charges_buy_and_sell_exact():
    cm = O.cost(**FULL)
    n = D("100000")
    # brokerage = max(20, 100000*3/1e4 = 30) + 5 = 35 ; exchange = 29.7 ; gst = (35 + 29.7) * 18% = 11.646
    buy = C.charges(n, "BUY", cm)
    assert buy == {"brokerage": D("35"), "exchange_txn": D("29.7"), "stt": D("100"), "stamp": D("15"), "gst": D("11.646"), "total": D("191.346")}
    sell = C.charges(n, "SELL", cm)
    assert sell == {"brokerage": D("35"), "exchange_txn": D("29.7"), "stt": D("50"), "stamp": D("0"), "gst": D("11.646"), "total": D("126.346")}


def test_charges_minimum_brokerage_and_zero_model():
    cm = O.cost(**FULL)
    small = C.charges(D("1000"), "BUY", cm)            # 1000*3/1e4 = 0.3 < 20 => 20 + 5
    assert small["brokerage"] == D("25")
    assert small["exchange_txn"] == D("0.297") and small["stt"] == D("1") and small["stamp"] == D("0.15")
    assert small["gst"] == (D("25") + D("0.297")) * D("0.18")
    assert small["total"] == D("25") + D("0.297") + D("1") + D("0.15") + small["gst"]
    z = C.charges(D("12345.67"), "SELL", O.cost())
    assert all(v == 0 for v in z.values())
    assert C.zero_charges() == ZERO_CH


def test_fill_price_exact():
    cm = O.cost(slippage_bps=5, impact_bps_at_full_participation=100)
    p, bps = C.fill_price(D("200"), "BUY", cm, D("0.1"))           # 5 + 100*0.1 = 15 bps
    assert bps == D("15.0") and p == D("200.3")
    p, bps = C.fill_price(D("200"), "SELL", cm, D("0.1"))
    assert bps == D("15.0") and p == D("199.7")
    p, bps = C.fill_price(D("200"), "BUY", cm, D("0"))
    assert bps == D("5") and p == D("200.1")
    p, _ = C.fill_price(D("200"), "SELL", cm, D("1"))               # 105 bps
    assert p == D("200") * (1 - D("0.0105"))
    assert C.fill_price(D("50"), "BUY", O.cost(), D("0.5"))[0] == D("50")


# ------------------------------------------------------------------ portfolio.py
def f(i, listing="A"):
    return {"fill_id": i, "listing_id": listing}


def test_duplicate_fill_refused_and_state_unchanged():
    pf = Portfolio(initial=D("1000"))
    pf.buy(fill=f("f1"), qty=D(10), price=D(5), charges=ZERO_CH)
    snap = (pf.cash, pf.positions["A"].shares, pf.positions["A"].basis, len(pf.fills))
    with pytest.raises(LabError) as e:
        pf.buy(fill=f("f1"), qty=D(10), price=D(5), charges=ZERO_CH)
    assert e.value.code == "DUPLICATE_FILL"
    assert snap == (pf.cash, pf.positions["A"].shares, pf.positions["A"].basis, len(pf.fills))
    pf.sell(fill=f("f2"), qty=D(4), price=D(6), charges=ZERO_CH, tax_pct=Z)
    snap = (pf.cash, pf.positions["A"].shares, len(pf.fills), pf.realized_net)
    with pytest.raises(LabError) as e:
        pf.sell(fill=f("f2"), qty=D(4), price=D(6), charges=ZERO_CH, tax_pct=Z)
    assert e.value.code == "DUPLICATE_FILL" and snap == (pf.cash, pf.positions["A"].shares, len(pf.fills), pf.realized_net)
    with pytest.raises(LabError) as e:
        pf.delist(f("f1"), D(5), Z, Z)                       # the id is shared across fill kinds
    assert e.value.code == "DUPLICATE_FILL" and pf.positions["A"].shares == 6


def test_negative_cash_short_sale_and_invalid_quantity_refused():
    pf = Portfolio(initial=D("100"))
    with pytest.raises(LabError) as e:
        pf.buy(fill=f("b"), qty=D(21), price=D(5), charges=ZERO_CH)
    assert e.value.code == "NEGATIVE_CASH" and pf.cash == 100 and not pf.positions.get("A", None) or pf.positions["A"].shares == 0
    with pytest.raises(LabError) as e:                      # charges push a just-affordable order over
        pf.buy(fill=f("b2"), qty=D(20), price=D(5), charges={**ZERO_CH, "total": D("0.01")})
    assert e.value.code == "NEGATIVE_CASH" and pf.cash == 100
    with pytest.raises(LabError) as e:
        pf.buy(fill=f("b3"), qty=D(0), price=D(5), charges=ZERO_CH)
    assert e.value.code == "INVALID_QUANTITY"
    with pytest.raises(LabError) as e:
        pf.sell(fill=f("s1"), qty=D(1), price=D(5), charges=ZERO_CH, tax_pct=Z)
    assert e.value.code == "SHORT_SALE_REFUSED" and pf.cash == 100
    pf.buy(fill=f("b4"), qty=D(10), price=D(5), charges=ZERO_CH)
    with pytest.raises(LabError) as e:
        pf.sell(fill=f("s2"), qty=D(11), price=D(5), charges=ZERO_CH, tax_pct=Z)
    assert e.value.code == "SHORT_SALE_REFUSED" and pf.positions["A"].shares == 10 and pf.cash == 50
    with pytest.raises(LabError) as e:
        pf.sell(fill=f("s3"), qty=D(0), price=D(5), charges=ZERO_CH, tax_pct=Z)
    assert e.value.code == "INVALID_QUANTITY"
    assert pf.reconcile({"A": D(5)})["ok"]


def test_exactly_affordable_buy_leaves_zero_cash_and_partial_sell_basis_is_pro_rata():
    pf = Portfolio(initial=D("1000"))
    pf.buy(fill=f("b"), qty=D(100), price=D("9.9"), charges={**ZERO_CH, "total": D("10")})   # outlay 990 + 10 = 1000
    assert pf.cash == 0 and pf.positions["A"].basis == D("1000")
    pf.sell(fill=f("s"), qty=D(40), price=D(12), charges={**ZERO_CH, "total": D("4")}, tax_pct=D(10))
    # basis sold 400; proceeds 480 - 4 = 476; gain 76; tax 7.6; cash 468.4 ; realized 68.4
    assert pf.positions["A"].shares == 60 and pf.positions["A"].basis == D("600")
    assert pf.cash == D("468.4") and pf.realized_net == D("68.4") and pf.tax_paid == D("7.6") and pf.charges_paid == D("14")
    rec = pf.reconcile({"A": D(10)})                       # equity 468.4 + 600 = 1068.4 ; unrealized 600 - 600 = 0
    assert Decimal(rec["equity"]) == D("1068.4") and Decimal(rec["unrealized_pnl"]) == 0 and Decimal(rec["pnl_identity_gap"]) == 0


def test_reconcile_detects_tampering():
    pf = Portfolio(initial=D("1000"))
    pf.buy(fill=f("b"), qty=D(10), price=D(5), charges=ZERO_CH)
    pf.cash += D("0.5")
    with pytest.raises(LabError) as e:
        pf.reconcile({"A": D(5)})
    assert e.value.code == "ACCOUNTING_IDENTITY_BROKEN"


# ------------------------------------------------------------------ (1) rising / (2) falling
RISING = [(100, 100), (100, 105), (108, 110), (120, 121), (121, 125), (125, 126)]


def test_rising_series_zero_cost_exact():
    env = O.world(6, {"A": RISING})
    res = run(env, [O.decision(env, 0, [("A", 1)]), O.decision(env, 2, [])])
    pf = res["portfolio"]
    # buy floor(10000/100) = 100 at the s1 open; marks 105 (s1), 110 (s2); sell 100 at the s3 open 120 => 12000
    assert [Decimal(x["equity"]) for x in res["curve"]] == [D(10000), D(10500), D(11000), D(12000), D(12000), D(12000)]
    assert cash(res) == D(12000) and pf.realized_net == D(2000) and pf.held() == {}
    b, s = pf.fills
    assert (b["side"], D(b["qty"]), D(b["price"]), b["fill_time"]) == ("BUY", 100, 100, "2026-01-06T03:45:00Z")
    assert (s["side"], D(s["qty"]), D(s["price"]), D(s["basis_sold"]), s["exec_session"]) == ("SELL", 100, 120, 10000, "2026-01-08")
    assert res["reconciliation"]["ok"] and D(res["reconciliation"]["realized_net_pnl"]) == 2000 and D(res["reconciliation"]["unrealized_pnl"]) == 0
    assert res["unfilled_decisions"] == []


def test_rising_series_with_costs_exact():
    env = O.world(6, {"A": RISING})
    cm = O.cost(brokerage_bps=10, exchange_txn_bps=5, stt_buy_bps=10, stt_sell_bps=10, stamp_buy_bps=2, gst_pct_on_fees=18, slippage_bps=50)
    res = run(env, [O.decision(env, 0, [("A", 1)]), O.decision(env, 2, [])], cm)
    pf = res["portfolio"]
    # BUY: sizing price 100.5 => floor(99.50) = 99 shares at 100.5 = 9949.5
    #   brokerage 9.9495 + exchange 4.97475 + stt 9.9495 + stamp 1.9899 + gst 0.18*(9.9495+4.97475)=2.686365 = 29.550015
    #   outlay 9979.050015 ; cash 20.949985
    b = pf.fills[0]
    assert (D(b["qty"]), D(b["price"]), D(b["notional"])) == (99, D("100.5"), D("9949.5"))
    assert D(b["charges"]["total"]) == D("29.550015") and D(b["cash_effect"]) == D("-9979.050015")
    # SELL at 120*(1-0.005) = 119.4 : notional 11820.6 ; brokerage 11.8206 + exchange 5.9103 + stt 11.8206 + gst 0.18*17.7309 = 3.191562 = 32.743062
    s = pf.fills[1]
    assert (D(s["qty"]), D(s["price"]), D(s["notional"])) == (99, D("119.4"), D("11820.6"))
    assert D(s["charges"]["total"]) == D("32.743062") and D(s["charges"]["stamp"]) == 0
    assert cash(res) == D("20.949985") + D("11787.856938") == D("11808.806923")
    assert pf.realized_net == D("1808.806923") and pf.charges_paid == D("62.293077")
    assert D(res["reconciliation"]["equity"]) - 10000 == pf.realized_net
    assert D(res["curve"][1]["equity"]) == D("20.949985") + 99 * D(105)       # marked at the s1 close, net of the buy costs paid
    assert res["curve"][1]["positions"] == 1


def test_falling_series_zero_cost_and_loss_untaxed():
    rows = [(100, 100), (100, 95), (92, 90), (80, 82), (82, 81), (81, 80)]
    env = O.world(6, {"A": rows})
    res = run(env, [O.decision(env, 0, [("A", 1)]), O.decision(env, 2, [])], O.cost(capital_gains_tax_pct=30))
    pf = res["portfolio"]
    assert [Decimal(x["equity"]) for x in res["curve"]] == [D(10000), D(9500), D(9000), D(8000), D(8000), D(8000)]
    assert cash(res) == D(8000) and pf.realized_net == D(-2000) and pf.tax_paid == 0
    assert D(pf.fills[1]["tax"]) == 0 and res["reconciliation"]["ok"]


# ------------------------------------------------------------------ (3) after-close signals
def four(**over):
    return O.world(4, {"A": [(100, 101), (102, 103), (104, 105), (106, 107)]}), over


def test_next_close_fill_is_next_sessions_close_not_the_decision_close():
    env, _ = four()
    d = O.decision(env, 0, [("A", 1)])
    assert d.signal_known_at.isoformat() == "2026-01-05T11:00:00+00:00"
    res = run(env, [d], r=O.rule(CLOSE_NEXT))
    fill = res["portfolio"].fills[0]
    assert D(fill["price"]) == 103 and D(fill["price"]) != 101                    # s1 close, not the s0 close
    assert D(fill["qty"]) == 97 and fill["fill_time"] == "2026-01-06T10:00:00Z" and fill["exec_session"] == "2026-01-06"
    assert fill["fill_time"] > fill["signal_known_at"] and fill["signal_known_at"] == "2026-01-05T11:00:00Z"
    assert fill["eligible_execution_at"] == "2026-01-06T03:45:00Z"                # eligibility (open) and fill (close) are distinct clocks
    assert cash(res) == D(10000) - 97 * D(103)


def test_next_open_fill_is_next_sessions_open():
    env, _ = four()
    res = run(env, [O.decision(env, 0, [("A", 1)])], r=O.rule(OPEN_NEXT))
    fill = res["portfolio"].fills[0]
    assert (D(fill["price"]), D(fill["qty"]), fill["fill_time"], fill["exec_session"]) == (102, 98, "2026-01-06T03:45:00Z", "2026-01-06")
    assert fill["fill_time"] > fill["signal_known_at"]


def test_signal_before_decision_close_is_refused():
    env, _ = four()
    for conv in (OPEN_NEXT, CLOSE_NEXT):
        with pytest.raises(LabError) as e:
            run(env, [O.decision(env, 0, [("A", 1)], minutes=-1)], r=O.rule(conv))
        assert e.value.code == "SIGNAL_BEFORE_DECISION_CLOSE"
    res = run(env, [O.decision(env, 0, [("A", 1)], minutes=0)], r=O.rule(CLOSE_NEXT))       # exactly at the close is allowed, and still fills next session
    assert res["portfolio"].fills[0]["exec_session"] == "2026-01-06"


def test_late_signal_pushes_execution_to_the_first_open_strictly_after_it():
    env, _ = four()
    # signal at the next session's open exactly: that open is not strictly after => execute on s2
    exact = 17 * 60 + 45
    d = O.decision(env, 0, [("A", 1)], minutes=exact)
    assert d.signal_known_at == env.sessions[1].open_utc
    assert X.first_feasible_index(env, d.signal_known_at) == 2
    assert run(env, [d])["portfolio"].fills[0]["exec_session"] == "2026-01-07"
    assert X.first_feasible_index(env, d.signal_known_at - timedelta(seconds=1)) == 1
    # a signal after the next open but before the next close, close convention => still s2 (not the same-day close of s1)
    late = O.decision(env, 0, [("A", 1)], minutes=20 * 60)
    res = run(env, [late], r=O.rule(CLOSE_NEXT))
    assert res["portfolio"].fills[0]["exec_session"] == "2026-01-07" and D(res["portfolio"].fills[0]["price"]) == 105
    assert X.first_feasible_index(env, env.sessions[3].open_utc) is None


def test_decision_on_last_session_has_no_feasible_session():
    env, _ = four()
    res = run(env, [O.decision(env, 0, [("A", 1)]), O.decision(env, 3, [])])
    assert res["unfilled_decisions"] == [{"decision_session": "2026-01-08", "reason": "NO_FEASIBLE_EXECUTION_SESSION_IN_WINDOW"}]
    assert len(res["portfolio"].fills) == 1 and res["portfolio"].held() == {"A": D(98)}
    only = run(env, [O.decision(env, 3, [("A", 1)])])
    assert only["portfolio"].fills == [] and cash(only) == D(10000) and only["unfilled_decisions"][0]["reason"] == "NO_FEASIBLE_EXECUTION_SESSION_IN_WINDOW"


def test_skipped_decision_trades_nothing_and_is_recorded():
    env, _ = four()
    res = run(env, [O.decision(env, 0, [("A", 1)], skipped_reason="NO_SIGNAL")])
    assert res["unfilled_decisions"] == [{"decision_session": "2026-01-05", "reason": "NO_SIGNAL"}] and res["portfolio"].fills == [] and cash(res) == 10000


def test_decision_structure_errors():
    env, _ = four()
    with pytest.raises(LabError) as e:
        run(env, [])
    assert e.value.code == "NO_DECISIONS"
    with pytest.raises(LabError) as e:
        run(env, [O.decision(env, 0, []), O.decision(env, 0, [("A", 1)])])
    assert e.value.code == "DUPLICATE_DECISION"
    outside = X.Decision("2030-01-01", env.sessions[0].close_utc + timedelta(days=9999), ())
    with pytest.raises(LabError) as e:
        run(env, [outside])
    assert e.value.code == "DECISION_SESSION_OUTSIDE_SEGMENT"
    with pytest.raises(LabError) as e:                       # both decisions would execute in s2
        run(env, [O.decision(env, 0, [("A", 1)], minutes=20 * 60), O.decision(env, 1, [("A", 1)])])
    assert e.value.code == "TWO_DECISIONS_FOR_ONE_SESSION"


# ------------------------------------------------------------------ (4) split
SPLIT_ROWS = [(100, 100), (100, 100), (100, 100), (50, 50), (50, 50), (60, 60)]


def test_split_doubles_shares_keeps_basis_and_equity_continuous():
    sp = O.action("SPLIT", "2026-01-08", 2, "r1")
    env = O.world(6, {"A": SPLIT_ROWS}, actions={"A": [sp]})
    res = run(env, [O.decision(env, 0, [("A", 1)])])
    pf = res["portfolio"]
    assert pf.positions["A"].shares == D(200) and pf.positions["A"].basis == D(10000)
    eq = [Decimal(x["equity"]) for x in res["curve"]]
    assert eq[2] == D(10000) and eq[3] == D(10000) == 200 * D(50) and eq[4] == D(10000) and eq[5] == D(12000)
    ev = pf.events[0]
    assert (ev["type"], ev["session"], D(ev["shares_before"]), D(ev["shares_after"]), D(ev["ratio"]), D(ev["cash_effect"])) == ("SPLIT_OR_BONUS", "2026-01-08", 100, 200, 2, 0)
    assert D(res["reconciliation"]["unrealized_pnl"]) == D(2000) and D(res["reconciliation"]["equity"]) == 12000
    sold = run(env, [O.decision(env, 0, [("A", 1)]), O.decision(env, 4, [])])
    assert cash(sold) == 200 * D(60) == D(12000) and sold["portfolio"].realized_net == D(2000)
    assert D(sold["portfolio"].fills[1]["basis_sold"]) == 10000


def test_split_applied_once_and_not_to_shares_bought_on_the_ex_session():
    sp = O.action("SPLIT", "2026-01-06", 2, "r1")       # ex on the very session the shares are bought
    rows = [(100, 100), (50, 50), (50, 50), (50, 50), (50, 50), (50, 50)]
    env = O.world(6, {"A": rows}, actions={"A": [sp]})
    res = run(env, [O.decision(env, 0, [("A", 1)])])
    assert res["portfolio"].held() == {"A": D(200)} and res["portfolio"].events == []     # bought post-split at 50: 200 shares, nothing doubled


def test_bonus_ratio_and_repeated_revision_applied_once():
    env = O.world(6, {"A": SPLIT_ROWS}, actions={"A": [O.action("BONUS", "2026-01-08", "1.5", "b1")]})
    res = run(env, [O.decision(env, 0, [("A", 1)])])
    assert res["portfolio"].positions["A"].shares == D(150) and len(res["portfolio"].events) == 1
    env2 = O.world(6, {"A": SPLIT_ROWS}, actions={"A": [O.action("SPLIT", "2026-01-08", 2, "r1"), O.action("SPLIT", "2026-01-08", 2, "r1")]})
    assert run(env2, [O.decision(env2, 0, [("A", 1)])])["portfolio"].positions["A"].shares == D(200)


# ------------------------------------------------------------------ (5) dividends
FLAT = [(100, 100)] * 5


def test_dividend_credited_to_shares_held_before_the_ex_sessions_trades():
    dv = O.action("DIVIDEND", "2026-01-07", 3, "d1")
    env = O.world(5, {"A": FLAT}, actions={"A": [dv]})
    res = run(env, [O.decision(env, 0, [("A", 0.5)]), O.decision(env, 1, [("A", 1)])], O.cost(dividend_tax_pct=10))
    pf = res["portfolio"]
    # s1 buys 50 (cash 5000); s2 (ex date) buys 50 more; only the 50 held before s2's trades are entitled: gross 150, tax 15, net 135
    assert [D(x["qty"]) for x in pf.fills] == [50, 50]
    ev = pf.events[0]
    assert (ev["type"], D(ev["shares_entitled"]), D(ev["gross"]), D(ev["tax"]), D(ev["cash_effect"]), ev["session"]) == ("DIVIDEND", 50, 150, 15, 135, "2026-01-07")
    assert cash(res) == D(135) and pf.dividends_net == D(135) and pf.tax_paid == D(15)
    assert Decimal(res["curve"][2]["equity"]) == D(10135) and Decimal(res["curve"][1]["equity"]) == D(10000)     # credited at the ex-date close, not before
    assert D(res["reconciliation"]["equity"]) - 10000 == D(135) and D(res["reconciliation"]["net_dividends"]) == 135


def test_dividend_paid_on_shares_sold_on_the_ex_session_and_none_to_buyers_on_it():
    dv = O.action("DIVIDEND", "2026-01-07", 3, "d1")
    env = O.world(5, {"A": FLAT}, actions={"A": [dv]})
    res = run(env, [O.decision(env, 0, [("A", 1)]), O.decision(env, 1, [])], O.cost(dividend_tax_pct=10))
    assert D(res["portfolio"].events[0]["shares_entitled"]) == 100 and cash(res) == D(10000) + D(270)    # sold at the ex-date open but still entitled
    # bought on the ex session itself: nothing
    env2 = O.world(5, {"A": FLAT}, actions={"A": [O.action("DIVIDEND", "2026-01-06", 3, "d1")]})
    buy = run(env2, [O.decision(env2, 0, [("A", 1)])])
    assert buy["portfolio"].events == [] and cash(buy) == 0 and buy["portfolio"].dividends_net == 0
    # an ex-date before the first decision is never paid
    env3 = O.world(5, {"A": FLAT}, actions={"A": [O.action("DIVIDEND", "2026-01-05", 3, "d1")]})
    assert run(env3, [O.decision(env3, 0, [("A", 1)])])["portfolio"].events == []


def test_dividend_without_tax_and_fractional_per_share():
    env = O.world(5, {"A": FLAT}, actions={"A": [O.action("DIVIDEND", "2026-01-07", "0.35", "d1")]})
    res = run(env, [O.decision(env, 0, [("A", 1)])])
    assert res["portfolio"].dividends_net == D("35.00") and cash(res) == D("35.00")


# ------------------------------------------------------------------ (6) delisting
DELIST_ROWS = [(100, 100), (100, 105), (108, 110), None, None]


def delist_sim(recovery, cgt=0):
    env = O.world(5, {"A": DELIST_ROWS}, delist_on={"A": "2026-01-08"})
    cm = O.cost(brokerage_bps=10, capital_gains_tax_pct=cgt)
    return env, run(env, [O.decision(env, 0, [("A", 1)])], cm, O.rule(OPEN_NEXT, delisting_recovery_fraction=recovery))


def test_delisting_write_off_realises_the_full_cost_basis_loss():
    env, res = delist_sim(0.0)
    pf = res["portfolio"]
    # buy 99 at 100 (100 would cost 10010 > 10000): basis 9900 + 9.9 = 9909.9, cash 90.1
    assert D(pf.fills[0]["qty"]) == 99 and D(pf.fills[0]["charges"]["total"]) == D("9.9")
    x = pf.fills[1]
    assert x["kind"] == "DELISTING_EXIT" and x["side"] == "SELL" and x["charges"] == {} and D(x["tax"]) == 0
    assert (D(x["qty"]), D(x["price"]), D(x["last_close"]), D(x["recovery_fraction"]), D(x["basis_sold"]), x["exec_session"]) == (99, 0, 110, 0, D("9909.9"), "2026-01-08")
    assert pf.positions["A"].shares == 0 and pf.positions["A"].basis == 0
    assert cash(res) == D("90.1") and pf.realized_net == D("-9909.9")
    assert pf.charges_paid == D("9.9")
    rec = res["reconciliation"]
    assert rec["ok"] and D(rec["equity"]) == D("90.1") and D(rec["unrealized_pnl"]) == 0
    assert D(rec["equity"]) == 10000 + pf.realized_net + D(rec["unrealized_pnl"]) + pf.dividends_net
    assert Decimal(res["curve"][3]["equity"]) == D("90.1")                       # the loss is booked in the delisting session itself


def test_delisting_with_partial_recovery():
    env, res = delist_sim(0.4)
    pf = res["portfolio"]
    # exit at 110 * 0.4 = 44 : proceeds 99 * 44 = 4356 ; realized 4356 - 9909.9 = -5553.9 ; cash 90.1 + 4356 = 4446.1
    x = pf.fills[1]
    assert (D(x["price"]), D(x["notional"]), D(x["cash_effect"])) == (44, 4356, 4356)
    assert cash(res) == D("4446.1") and pf.realized_net == D("-5553.9") and res["reconciliation"]["ok"]


def test_delisting_recovery_above_basis_is_taxed_as_a_gain():
    # last close 110, recovery 1.0 => 99 * 110 = 10890 ; gain 980.1 ; 10% tax 98.01
    env, res = delist_sim(1.0, cgt=10)
    pf = res["portfolio"]
    assert D(pf.fills[1]["tax"]) == D("98.01")
    assert cash(res) == D("90.1") + D(10890) - D("98.01") and res["reconciliation"]["ok"]


def test_delisting_does_not_touch_other_holdings_and_unlisted_names_are_ignored():
    env = O.world(5, {"A": DELIST_ROWS, "B": [(50, 50)] * 5}, delist_on={"A": "2026-01-08", "Z": "2026-01-06"})
    res = run(env, [O.decision(env, 0, [("A", 0.5), ("B", 0.5)])])
    pf = res["portfolio"]
    assert pf.held() == {"B": D(100)} and cash(res) == 0 and pf.realized_net == D(-5000)
    assert [x["kind"] for x in pf.fills if x["listing_id"] == "A"] == ["MARKET_FILL", "DELISTING_EXIT"]


# ------------------------------------------------------------------ (7) unfilled / partial
def one_bar_world(row, n=3, initial=10000.0, **kw):
    env = O.world(n, {"A": [(100, 100), row] + [(100, 100)] * (n - 2)}, **kw)
    return env


@pytest.mark.parametrize("row,reason", [(None, "NO_BAR_IN_FILL_SESSION"), ((100, 100, None), "LIQUIDITY_UNKNOWN"), ((100, 100, "0"), "NO_LIQUIDITY"), ((100, 100, "10"), "PARTICIPATION_CAP_BELOW_ONE_SHARE")])
def test_rejections_leave_cash_untouched(row, reason):
    env = one_bar_world(row)
    res = run(env, [O.decision(env, 0, [("A", 1)])], r=O.rule(OPEN_NEXT, max_participation=0.05))
    pf = res["portfolio"]
    assert pf.fills == [] and cash(res) == D(10000) and pf.held() == {}
    assert len(pf.orders) == 1 and pf.orders[0]["status"] == "REJECTED" and pf.orders[0]["reason"] == reason and pf.orders[0]["filled_qty"] == "0"
    assert res["rebalances"][0]["rejected"] == 1 and res["reconciliation"]["ok"]


def test_partial_fill_when_cap_below_request_and_remainder_not_carried():
    env = one_bar_world((100, 100, "1000"), n=5)
    res = run(env, [O.decision(env, 0, [("A", 1)])], r=O.rule(OPEN_NEXT, max_participation=0.05))
    pf = res["portfolio"]
    o = pf.orders[0]
    assert (o["status"], o["requested_qty"], o["filled_qty"], o["reason"]) == ("PARTIALLY_FILLED", "100", "50", "LIQUIDITY_OR_CASH_LIMIT")   # floor(0.05 * 1000) = 50
    assert pf.held() == {"A": D(50)} and cash(res) == D(5000) and len(pf.orders) == 1 and len(pf.fills) == 1       # cancelled, not carried to s2..s4
    assert res["fills_clipped_by_liquidity"] == 1 and res["rebalances"][0]["partial"] == 1
    assert pf.fills[0]["participation"] == "0.05"


def test_cap_rounds_down_to_whole_shares():
    env = one_bar_world((100, 100, "999"))
    res = run(env, [O.decision(env, 0, [("A", 1)])], r=O.rule(OPEN_NEXT, max_participation=0.05))
    assert res["portfolio"].orders[0]["filled_qty"] == "49"                      # floor(49.95)


def test_insufficient_cash_buys_largest_affordable_quantity_including_charges():
    env = one_bar_world((100, 100, "100000"))
    res = run(env, [O.decision(env, 0, [("A", 1)])], O.cost(brokerage_bps=100))
    pf = res["portfolio"]
    # 99 shares: 9900 * 1.01 = 9999 <= 10000 ; 100 shares: 10100 > 10000
    assert pf.fills[0]["qty"] == "99" and cash(res) == D(1) and pf.orders[0]["status"] == "PARTIALLY_FILLED"
    assert pf.orders[0]["requested_qty"] == "100"


def test_cash_too_small_for_one_share_with_charges_is_rejected():
    env = one_bar_world((100, 100, "100000"))
    res = run(env, [O.decision(env, 0, [("A", 1)])], O.cost(brokerage_flat_per_order=5), O.rule(OPEN_NEXT, initial_capital=100.0))
    o = res["portfolio"].orders[0]
    assert o["status"] == "REJECTED" and o["reason"] == "INSUFFICIENT_CASH" and cash(res) == D(100)


def test_participation_impact_changes_the_price_exactly():
    env = one_bar_world((100, 100, "1000"))
    res = run(env, [O.decision(env, 0, [("A", 1)])], O.cost(slippage_bps=10, impact_bps_at_full_participation=200), O.rule(OPEN_NEXT, max_participation=0.5))
    # sizing 100.1 => 99 shares ; participation 99/1000 = 0.099 ; bps 10 + 200*0.099 = 29.8 ; price 100 * 1.00298
    f0 = res["portfolio"].fills[0]
    assert tuple(D(f0[k]) for k in ("qty", "participation", "slippage_bps", "price", "reference_price")) == (99, D("0.099"), D("29.8"), D("100.298"), 100)
    assert cash(res) == D(10000) - 99 * D("100.298")


def test_unheld_target_with_no_bar_is_a_rejected_order_not_a_fabricated_fill():
    env = O.world(4, {"A": [(100, 100)] * 4, "B": [(50, 50), None, (50, 50), (50, 50)]})
    res = run(env, [O.decision(env, 0, [("A", 0.5), ("B", 0.5)])])
    pf = res["portfolio"]
    assert pf.held() == {"A": D(50)} and cash(res) == D(5000)
    assert [(o["listing_id"], o["status"], o["reason"]) for o in pf.orders] == [("A", "FILLED", None), ("B", "REJECTED", "NO_BAR_IN_FILL_SESSION")]


def test_stale_mark_keeps_last_close_and_is_counted():
    env = O.world(4, {"A": [(100, 100), (100, 110), None, (120, 120)]})
    res = run(env, [O.decision(env, 0, [("A", 1)])])
    assert [x["stale_marks"] for x in res["curve"]] == [0, 0, 1, 0] and res["stale_marks"] == 1
    assert Decimal(res["curve"][2]["equity"]) == Decimal(res["curve"][1]["equity"]) == D(11000)


# ------------------------------------------------------------------ rebalancing mechanics
def test_sells_precede_buys_and_fund_them():
    env = O.world(4, {"A": [(100, 100)] * 4, "B": [(50, 50)] * 4})
    res = run(env, [O.decision(env, 0, [("A", 1)]), O.decision(env, 1, [("B", 1)])])
    pf = res["portfolio"]
    assert [(x["side"], x["listing_id"], x["qty"]) for x in pf.fills] == [("BUY", "A", "100"), ("SELL", "A", "100"), ("BUY", "B", "200")]
    assert cash(res) == 0 and pf.held() == {"B": D(200)} and pf.realized_net == 0


def test_equal_weight_sizing_golden_and_no_trade_when_already_at_target():
    env = O.world(5, {"A": [(100, 100)] * 5, "B": [(40, 40)] * 5})
    res = run(env, [O.decision(env, 0, [("A", 0.5), ("B", 0.5)]), O.decision(env, 2, [("A", 0.5), ("B", 0.5)])])
    pf = res["portfolio"]
    assert [(x["listing_id"], x["qty"]) for x in pf.fills] == [("A", "50"), ("B", "125")] and cash(res) == 0
    assert len(res["rebalances"]) == 2 and res["rebalances"][1]["orders"] == 0                      # already at target: no churn


# ------------------------------------------------------------------ (8) capital gains tax
def test_capital_gains_tax_on_profit_zero_cost():
    env = O.world(6, {"A": RISING})
    res = run(env, [O.decision(env, 0, [("A", 1)]), O.decision(env, 2, [])], O.cost(capital_gains_tax_pct=20))
    pf = res["portfolio"]
    assert D(pf.fills[1]["tax"]) == 400 and cash(res) == D(11600) and pf.realized_net == D(1600) and pf.tax_paid == D(400)


def test_capital_gains_tax_is_on_gain_net_of_sell_charges_and_buy_basis():
    env = O.world(6, {"A": RISING})
    res = run(env, [O.decision(env, 0, [("A", 1)]), O.decision(env, 2, [])], O.cost(brokerage_bps=10, capital_gains_tax_pct=20))
    # buy 99 @100: basis 9909.9, cash 90.1. sell 99 @120 = 11880, brokerage 11.88, proceeds 11868.12, gain 1958.22, tax 391.644
    pf = res["portfolio"]
    assert D(pf.fills[1]["tax"]) == D("391.644")
    assert cash(res) == D("90.1") + D("11868.12") - D("391.644") == D("11566.576")
    assert pf.realized_net == D("1566.576") and pf.tax_paid == D("391.644")


# ------------------------------------------------------------------ (11) unsupported / defensive guards
@pytest.mark.parametrize("kind", ["RIGHTS", "MERGER"])
def test_unsupported_corporate_action_on_held_position_raises(kind):
    env = O.world(5, {"A": FLAT}, actions={"A": [O.action(kind, "2026-01-08", 1, "x1")]})
    with pytest.raises(LabError) as e:
        run(env, [O.decision(env, 0, [("A", 1)])])
    assert e.value.code == "UNSUPPORTED_CORPORATE_ACTION_ON_HELD_POSITION"
    # not held on the action date: silently irrelevant to this book
    ok = run(env, [O.decision(env, 0, [])])
    assert ok["portfolio"].fills == []
    env2 = O.world(5, {"A": FLAT}, actions={"A": [O.action(kind, "2026-01-05", 1, "x1")]})        # before the position exists
    assert run(env2, [O.decision(env2, 0, [("A", 1)])])["reconciliation"]["ok"]


class Flaky(dict):
    """A bar map that answers the planning and order lookups but 'loses' the bar when the session is marked."""
    def __init__(self, data, date):
        super().__init__(data)
        self.date, self.calls = date, 0

    def get(self, key, default=None):
        if key == self.date:
            self.calls += 1
            if self.calls >= 3:
                return None
        return super().get(key, default)


def test_held_listing_without_any_observed_close_raises():
    env = O.world(3, {"A": [(100, 100)] * 3})
    env.bars["A"] = Flaky(env.bars["A"], env.sessions[1].date)
    with pytest.raises(LabError) as e:
        run(env, [O.decision(env, 0, [("A", 1)])])
    assert e.value.code == "HELD_LISTING_WITHOUT_ANY_OBSERVED_CLOSE"


# ------------------------------------------------------------------ (10) property test
def random_world(seed):
    r = random.Random(seed)
    n, L = r.randint(14, 24), r.randint(2, 4)
    names = [f"L{i}" for i in range(L)]
    q = Decimal("0.001")
    series, actions, delist = {}, {}, {}
    for nm in names:
        price, rows = Decimal(r.randint(20, 200)), []
        for k in range(n):
            o = max(Decimal(1), (price * (1 + Decimal(r.randint(-300, 300)) / 10000)).quantize(q))
            c = max(Decimal(1), (o * (1 + Decimal(r.randint(-300, 300)) / 10000)).quantize(q))
            price = c
            v = r.choice([None, "0"] + [str(r.randint(50, 5000)) for _ in range(30)]) if r.random() < 0.06 else str(r.randint(200, 5000))
            rows.append(None if r.random() < 0.04 else (o, c, v))
        series[nm] = rows
    if r.random() < 0.3:
        nm, k = r.choice(names), r.randint(4, n - 3)
        actions.setdefault(nm, []).append(O.action("SPLIT", O.sessions(n)[k].date, 2, f"sp{seed}"))
        series[nm] = [row if (row is None or i < k) else (row[0] / 2, row[1] / 2, row[2]) for i, row in enumerate(series[nm])]
    if r.random() < 0.4:
        nm, k = r.choice(names), r.randint(3, n - 2)
        actions.setdefault(nm, []).append(O.action("DIVIDEND", O.sessions(n)[k].date, "1.5", f"dv{seed}"))
    if r.random() < 0.25:
        nm, k = r.choice(names), r.randint(8, n - 2)
        delist[nm] = O.sessions(n)[k].date
        series[nm] = [row if i < k else None for i, row in enumerate(series[nm])]
    env = O.Env(sessions=O.sessions(n), bars={}, actions=actions, delist_on=delist)
    for nm, rows in series.items():
        env.bars[nm] = {s.date: O.bar(*row) for s, row in zip(env.sessions, rows) if row is not None}
    decisions = []
    for k in range(0, n, 3):
        chosen = r.sample(names, r.randint(0, L))
        w = Decimal(1) / max(1, len(chosen)) * r.choice([Decimal(1), Decimal("0.9"), Decimal("0.5")])
        decisions.append(O.decision(env, k, [(nm, w) for nm in chosen], minutes=r.choice([60, 60, 90, 1065, 1200])))
    cm = O.cost(brokerage_bps=r.choice([0, 3, 10]), brokerage_min_per_order=r.choice([0, 20]), brokerage_flat_per_order=r.choice([0, 5]), exchange_txn_bps=2, stt_buy_bps=10, stt_sell_bps=10,
                stamp_buy_bps=1.5, gst_pct_on_fees=18, slippage_bps=r.choice([0, 5, 25]), impact_bps_at_full_participation=r.choice([0, 200]), capital_gains_tax_pct=r.choice([0, 15]),
                dividend_tax_pct=r.choice([0, 10]))
    rl = O.rule(r.choice([OPEN_NEXT, CLOSE_NEXT]), max_participation=r.choice([0.05, 0.2, 1.0]), delisting_recovery_fraction=r.choice([0.0, 0.4]), initial_capital=r.choice([50000.0, 1000000.0]))
    return env, decisions, cm, rl


def frac(x) -> Fraction:
    return Fraction(Decimal(x))


@pytest.mark.parametrize("block", range(4))
def test_cash_conservation_and_pnl_identity_over_random_worlds(block):
    TOL = Fraction(1, 10 ** 9)
    traded = delisted = split = dividends = 0
    for seed in range(block * 50, block * 50 + 50):
        env, decisions, cm, rl = random_world(seed)
        res = X.simulate(env, decisions, cm, rl, f"P{seed}")
        pf = res["portfolio"]
        assert res["reconciliation"]["ok"], seed
        assert pf.cash >= 0 and all(p.shares >= 0 for p in pf.positions.values()), seed
        assert all(x["cash"] >= 0 for x in res["curve"]), seed
        initial = frac(Decimal(str(rl.initial_capital)))
        # ---- independent ledger rebuild
        splits = sorted([e for e in pf.events if e["type"] == "SPLIT_OR_BONUS"], key=lambda e: e["session"])
        shares, basis = {}, {}
        realized = Fraction(0)
        done = 0

        def apply_splits(upto):
            nonlocal done
            while done < len(splits) and splits[done]["session"] <= upto:
                e = splits[done]
                shares[e["listing_id"]] = shares.get(e["listing_id"], 0) * frac(e["ratio"])
                done += 1
        cash_l = initial
        ids = set()
        for fl in pf.fills:
            assert fl["fill_id"] not in ids, (seed, fl["fill_id"])
            ids.add(fl["fill_id"])
            apply_splits(fl["exec_session"])
            lid, qty = fl["listing_id"], frac(fl["qty"])
            ch = frac(fl["charges"]["total"]) if fl["charges"] else Fraction(0)
            cash_l += frac(fl["cash_effect"])
            if fl["kind"] == "MARKET_FILL":
                assert fl["fill_time"] > fl["signal_known_at"], seed
                assert fl["exec_session"] > fl["decision_session"], seed
                assert fl["fill_time"] >= fl["eligible_execution_at"], seed
            if fl["side"] == "BUY":
                assert qty > 0
                shares[lid] = shares.get(lid, 0) + qty
                basis[lid] = basis.get(lid, 0) + frac(fl["notional"]) + ch
                assert abs(frac(fl["cash_effect"]) + frac(fl["notional"]) + ch) <= TOL, seed
                traded += 1
            else:
                assert 0 < qty <= shares.get(lid, 0), seed                       # never short
                sold = basis[lid] if qty == shares[lid] else basis[lid] * qty / shares[lid]
                tax = frac(fl["tax"])
                realized += frac(fl["notional"]) - ch - tax - sold
                assert abs(sold - frac(fl["basis_sold"])) <= TOL, seed
                assert abs(frac(fl["cash_effect"]) - (frac(fl["notional"]) - ch - tax)) <= TOL, seed
                shares[lid] -= qty
                basis[lid] = basis[lid] - sold if shares[lid] != 0 else Fraction(0)
                delisted += fl["kind"] == "DELISTING_EXIT"
                if fl["kind"] == "DELISTING_EXIT":
                    assert fl["charges"] == {} and fl["tax"] is not None
        apply_splits("9999")
        divs = Fraction(0)
        for e in pf.events:
            cash_l += frac(e["cash_effect"])
            if e["type"] == "DIVIDEND":
                divs += frac(e["cash_effect"])
                dividends += 1
        split += bool(splits)
        assert abs(cash_l - frac(pf.cash)) <= TOL, seed                           # cash recomputed from the ledger strings
        for lid, p in pf.positions.items():
            assert shares.get(lid, 0) == p.shares and abs(basis.get(lid, 0) - frac(p.basis)) <= TOL, (seed, lid)
        lc = res["last_close"]
        unreal = sum((shares[l] * frac(lc[l]) - basis[l] for l in shares if shares[l] > 0), Fraction(0))
        equity = cash_l + sum((shares[l] * frac(lc[l]) for l in shares if shares[l] > 0), Fraction(0))
        assert abs(equity - (initial + realized + unreal + divs)) <= TOL, seed
        assert abs(realized - frac(pf.realized_net)) <= TOL and abs(divs - frac(pf.dividends_net)) <= TOL, seed
        # ---- order discipline within each rebalance
        by_dec = {}
        for fl in pf.fills:
            if fl["kind"] == "MARKET_FILL":
                by_dec.setdefault(fl["decision_session"], []).append(fl["side"])
        for sides in by_dec.values():
            assert sides == sorted(sides, key=lambda s: s != "SELL"), seed         # every SELL before any BUY
        assert all(o["status"] in ("FILLED", "PARTIALLY_FILLED", "REJECTED") for o in pf.orders)
    assert traded > 0


def test_random_worlds_exercise_the_special_paths():
    seen = {"split": 0, "div": 0, "delist": 0, "partial": 0, "rejected": 0, "stale": 0}
    for seed in range(200):
        env, decisions, cm, rl = random_world(seed)
        res = X.simulate(env, decisions, cm, rl, f"Q{seed}")
        pf = res["portfolio"]
        seen["split"] += any(e["type"] == "SPLIT_OR_BONUS" for e in pf.events)
        seen["div"] += any(e["type"] == "DIVIDEND" for e in pf.events)
        seen["delist"] += any(x["kind"] == "DELISTING_EXIT" for x in pf.fills)
        seen["partial"] += any(o["status"] == "PARTIALLY_FILLED" for o in pf.orders)
        seen["rejected"] += any(o["status"] == "REJECTED" for o in pf.orders)
        seen["stale"] += res["stale_marks"] > 0
    assert all(v >= 5 for v in seen.values()), seen


def test_simulation_is_deterministic():
    env, decisions, cm, rl = random_world(7)
    a, b = X.simulate(env, decisions, cm, rl, "D"), X.simulate(env, decisions, cm, rl, "D")
    assert a["portfolio"].fills == b["portfolio"].fills and a["curve"] == b["curve"]
