"""EXEC_BAND_v1: one chain roll worked out by hand (preregistration-exec-band-v1.json, ledger_check). Software fixture on invented prices, never a result.
4 stocks, constant prices A 100 (110 from session 25), B 200, C 50, D 400; two chains; 2 names; capital 1,000,000; 10 bps brokerage only (cost = 0.001 x value); no slippage, no depository fee.
Origins 20 (chain 0), 21 (chain 1), 24 (chain 0 again): rolls at the opens of sessions 21, 22, 25.
 s21: cash 1,000,000, per = min(min(500,000, 1,000,000)/2, 500,000) = 250,000: buy A 2,500 @ 100 (cost 250), B 1,250 @ 200 (cost 250); cash 499,500.
 s22: NAV 999,500 -> per = min(min(499,750, 499,500)/2, 499,750) = 249,750: buy C 4,995 @ 50 (cost 249.75); D would be 624 @ 400 = 249,600 + 249.60 > cash 249,500.25 -> MISSED FILL; cash 249,500.25.
 s25 (chain 0; ranks B1 C2 A3 D4; keep_rank 2): A (rank 3) SOLD 2,500 @ 110 = 275,000 (cost 275), B (rank 1) RETAINED; one free slot: per = min(min(499,625.125, 524,225.25)/2, ...) = 249,812.5625 -> C 4,996 @ 50 = 249,800 (cost 249.80); cash 274,175.45; NAV 1,023,725.45.
 ROLL_ALL at s25 instead sells A and B (cost 275 + 250) and buys B 1,249 @ 200 and C 4,996: NAV 1,023,225.65, lower by 499.80 = the 250 + 249.80 of costs not paid + 200 + ... (checked below as an identity)."""
from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pytest

from app.forecast import execsim as EX
from app.forecast.costs import SCENARIOS

N, D = 4, 40


def fixture():
    dates = tuple(d.strftime("%Y-%m-%d") for d in pd.bdate_range("2023-01-02", periods=D))
    px = np.tile(np.array([[100.0], [200.0], [50.0], [400.0]]), (1, D))
    px[0, 25:] = 110.0
    data = EX.ExecData(dates, px.copy(), px.copy(), px.copy(), np.full((N, D), 1e9))
    sc = {20: np.array([4.0, 3.0, 2.0, 1.0]), 21: np.array([2.0, 1.0, 4.0, 3.0]), 24: np.array([2.0, 4.0, 3.0, 1.0])}
    el = {t: np.ones(N, dtype=bool) for t in sc}
    scen = dataclasses.replace(SCENARIOS["BASE"], scenario_id="HAND", effective_from="2000-01-01", brokerage_pct=0.1, stt_buy_pct=0.0, stt_sell_pct=0.0, stamp_buy_pct=0.0, exchange_txn_pct=0.0, sebi_pct=0.0, gst_pct=0.0, dp_sell_flat_inr=0.0, slippage_per_side_pct=0.0)
    return data, sc, el, scen


def run(keep, end=25, liquidate_end_check=False):
    data, sc, el, scen = fixture()
    cfg = EX.ExecConfig(capital=1_000_000.0, n_names=2, max_weight=0.5, adv_frac=0.01, slippage_bps_per_side=0.0, scenario=scen, start=20, end=end)
    led: list = []
    return EX.simulate_roll(data, sc, el, cfg, keep_rank=keep, chains=2, ledger=led), led


def test_the_band_ledger_matches_the_hand_calculation():
    r, led = run(2, end=24)                                           # window ends before the third roll: only the end-of-window liquidation follows the two entries
    buys = [x for x in led if x[1] == "BUY"]
    assert buys[0][:5] == (21, "BUY", 0, 2500, 100.0) and buys[0][5] == pytest.approx(250.0)
    assert buys[1][:5] == (21, "BUY", 1, 1250, 200.0) and buys[1][5] == pytest.approx(250.0)
    assert buys[2][:5] == (22, "BUY", 2, 4995, 50.0) and buys[2][5] == pytest.approx(249.75)
    assert len(buys) == 3 and r["stats"]["unfilled"] == 1                          # D: a missed fill, not a smaller order


def test_the_third_roll_retains_b_sells_a_and_tops_up_c():
    r, led = run(2, end=25)
    at25 = [x for x in led if x[0] == 25 and abs(x[5]) > 0 and x[1] in ("BUY", "SELL")]
    assert at25[0][:5] == (25, "SELL", 0, 2500, 110.0) and at25[0][5] == pytest.approx(275.0)                    # A sold at the new price
    assert at25[1][:5] == (25, "BUY", 2, 4996, 50.0) and at25[1][5] == pytest.approx(249.80)                     # C: floor(249,812.5625 / 50)
    assert r["stats"]["retained"] == 1 and r["stats"]["buys"] == 4 and r["stats"]["sells"] == 1 + 3             # A at the roll; B and both C lots at the final liquidation
    assert all(x[2] != 1 for x in led if x[1] == "BUY" and x[0] == 25)                                           # B is not re-bought
    assert r["stats"]["cost_paid"] == pytest.approx(250 + 250 + 249.75 + 275 + 249.80 + 749.55)                  # three entries, A's sale, C's top-up, and the final liquidation of B (250) and C (499.55)


def test_the_marked_values_and_the_end_liquidation_match_the_hand_calculation():
    data, sc, el, scen = fixture()
    cfg = EX.ExecConfig(capital=1_000_000.0, n_names=2, max_weight=0.5, adv_frac=0.01, slippage_bps_per_side=0.0, scenario=scen, start=20, end=26)
    r = EX.simulate_roll(data, sc, el, cfg, keep_rank=2, chains=2)
    assert r["nav"][21] == pytest.approx(999_500.0) and r["nav"][22] == pytest.approx(999_250.25) and r["nav"][24] == pytest.approx(999_250.25)
    assert r["nav"][25] == pytest.approx(1_023_725.45)                                                           # cash 274,175.45 + B 250,000 + C 9,991 x 50
    assert r["nav"][26] == pytest.approx(1_023_725.45 - 749.55)                                                  # liquidation of B (250.00) and both C lots (499.55) at the last close
    assert r["stats"]["end_liquidation_cost"] == pytest.approx(749.55)


def test_roll_all_is_the_same_book_without_retention_and_the_difference_is_exactly_the_hand_figure():
    data, sc, el, scen = fixture()
    cfg = EX.ExecConfig(capital=1_000_000.0, n_names=2, max_weight=0.5, adv_frac=0.01, slippage_bps_per_side=0.0, scenario=scen, start=20, end=26)
    band = EX.simulate_roll(data, sc, el, cfg, keep_rank=2, chains=2)
    allr = EX.simulate_roll(data, sc, el, cfg, keep_rank=0, chains=2)
    # roll-all at s25 sells A (275) and B (250 cost), buys B 1,249 @ 200 (cost 249.80) and C 4,996 @ 50 (cost 249.80): cash 273,875.65 + B 249,800 + C 499,550
    assert allr["nav"][25] == pytest.approx(1_023_225.65) and allr["stats"]["retained"] == 0
    assert band["nav"][25] - allr["nav"][25] == pytest.approx(499.80)                                              # 250 + 249.80 of costs not paid, plus 200 of B kept at 1,250 shares instead of 1,249 and 299.80 less cash spent
    assert band["stats"]["traded_value"] < allr["stats"]["traded_value"] and band["stats"]["cost_paid"] < allr["stats"]["cost_paid"]


def test_the_comparator_with_no_retention_never_retains_even_when_every_name_is_top_ranked():
    r, _ = run(0, end=25)
    assert r["stats"]["retained"] == 0 and r["stats"]["retained_share"] == 0.0


def test_a_name_that_stops_trading_is_liquidated_at_its_last_close_and_never_retained():
    data, sc, el, scen = fixture()
    data.open_adj[1, 25:] = np.nan                                                                              # B stops trading before the third roll
    data.close_adj[1, 23:] = np.nan
    data.raw_open[1, 25:] = np.nan
    cfg = EX.ExecConfig(capital=1_000_000.0, n_names=2, max_weight=0.5, adv_frac=0.01, slippage_bps_per_side=0.0, scenario=scen, start=20, end=26, terminal_haircut=-0.3)
    r = EX.simulate_roll(data, sc, el, cfg, keep_rank=2, chains=2)
    assert r["stats"]["terminal_exits"] >= 1 and r["stats"]["retained"] == 0


def test_a_name_ranked_exactly_at_the_band_edge_is_retained_and_one_rank_below_is_sold():
    edge, _ = run(1, end=26)                                  # B is rank 1 at the third roll: retained when keep_rank = 1
    assert edge["stats"]["retained"] == 1
    data, sc, el, scen = fixture()
    sc[24] = np.array([4.0, 3.0, 2.0, 1.0])                   # now B is rank 2 and A rank 1
    cfg = EX.ExecConfig(capital=1_000_000.0, n_names=2, max_weight=0.5, adv_frac=0.01, slippage_bps_per_side=0.0, scenario=scen, start=20, end=26)
    assert EX.simulate_roll(data, sc, el, cfg, keep_rank=1, chains=2)["stats"]["retained"] == 1                      # A (rank 1) kept, B (rank 2) sold
    assert EX.simulate_roll(data, sc, el, cfg, keep_rank=2, chains=2)["stats"]["retained"] == 2                      # both inside rank 2
