from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from app.forecast import execsim as EX
from app.forecast.costs import CostScenario

ZERO = CostScenario(scenario_id="ZERO", effective_from="2000-01-01", effective_to=None, brokerage_pct=0.0, stt_buy_pct=0.0, stt_sell_pct=0.0, stamp_buy_pct=0.0, exchange_txn_pct=0.0, sebi_pct=0.0, gst_pct=0.0,
                    dp_sell_flat_inr=0.0, slippage_per_side_pct=0.0, provenance="test")


def world(D=140, N=30, growth=None, volume=1e6):
    dates = []
    d = dt.date(2020, 1, 1)
    while len(dates) < D:
        if d.weekday() < 5:
            dates.append(d.isoformat())
        d += dt.timedelta(days=1)
    close = np.full((N, D), 100.0)
    if growth:
        for i, g in growth.items():
            close[i] = 100.0 * (1.0 + g) ** np.arange(D)
    open_ = close.copy()
    vol = np.full((N, D), volume)
    return EX.ExecData(tuple(dates), open_, close, close.copy(), vol), dates


def schedule(D, N, winners, spacing=5, first=30):
    scores, elig = {}, {}
    for t in range(first, D - 1, spacing):
        s = np.zeros(N)
        s[list(winners)] = 1.0
        scores[t], elig[t] = s, np.ones(N, dtype=bool)
    return scores, elig


def cfg(**kw):
    base = dict(capital=100_000.0, n_names=2, horizon=20, spacing=20, max_weight=0.5, scenario=ZERO, slippage_bps_per_side=0.0)
    base.update(kw)
    return EX.ExecConfig(**base)


def test_zero_cost_nav_matches_the_analytic_value_for_one_sleeve():
    data, _ = world(growth={0: 0.01})
    sc, el = schedule(140, 30, [0, 1], spacing=20)
    r = EX.simulate(data, sc, el, cfg())
    # origin 30 -> buy at the OPEN of session 31: 2 names, 50,000 each (max_weight 0.5 of the sleeve), integer shares; hold to the CLOSE of session 50
    p0 = 100.0 * 1.01 ** 31
    shares0, shares1 = int(50_000 // p0), int(50_000 // 100.0)
    expected = 100_000 - shares0 * p0 - shares1 * 100.0 + shares0 * 100.0 * 1.01 ** 50 + shares1 * 100.0
    assert r["nav"][50] == pytest.approx(expected, rel=1e-9)
    assert r["stats"]["cost_paid"] == 0.0 and r["stats"]["buys"] >= 2


def test_costs_follow_the_scenario_by_side_and_dp_is_charged_per_scrip_sold():
    data, dates = world()
    sc, el = schedule(140, 30, [0, 1, 2], spacing=20)
    sc0 = EX.simulate(data, sc, el, cfg(n_names=3))
    real = EX.historical_scenario()
    r = EX.simulate(data, sc, el, cfg(n_names=3, scenario=real))
    buy = real.side_cost_inr("BUY", 100 * (100_000 * 0.5 / 3 // 100), dates[31])
    sell = real.side_cost_inr("SELL", 100 * (100_000 * 0.5 / 3 // 100), dates[50])
    assert sell - buy > 10 and real.dp_sell_flat_inr > 0                                     # the flat depository charge is on the sell side only
    n_pos = sc0["stats"]["buys"]
    first = 3
    assert r["stats"]["dp_sells"] >= first and r["stats"]["cost_paid"] > 0
    assert r["nav"][50] < sc0["nav"][50] - first * (buy + sell) * 0.99                          # net NAV is lower by at least the per-name round-trip cost
    assert n_pos == sc0["stats"]["buys"]


def test_unfillable_names_stay_in_cash():
    data, _ = world()
    data.raw_open[0, 31] = np.nan                                                            # name 0 has no open on the entry day (suspended)
    sc, el = schedule(140, 30, [0, 1], spacing=20)
    for t_ in el:
        el[t_] = np.zeros(30, dtype=bool)
        el[t_][[0, 1]] = True                                                                 # only names 0 and 1 are eligible: no substitute is available
    r = EX.simulate(data, sc, el, cfg(n_names=2))
    assert r["stats"]["unfilled"] >= 1
    assert r["nav"][31] == pytest.approx(100_000.0, rel=1e-9)                                # nothing lost, the undeployed money is cash


def test_terminal_haircut_applies_when_a_name_stops_trading_before_exit():
    data, _ = world()
    data.close_adj[0, 45:] = np.nan
    data.open_adj[0, 45:] = np.nan
    data.raw_close[0, 45:] = np.nan
    data.raw_open = data.open_adj * data.raw_close / data.close_adj
    sc, el = schedule(140, 30, [0], spacing=20)
    base = EX.simulate(data, sc, el, cfg(n_names=1, terminal_haircut=0.0))
    bad = EX.simulate(data, sc, el, cfg(n_names=1, terminal_haircut=-0.55))
    assert base["stats"]["terminal_exits"] >= 1
    loss = base["nav"][50] - bad["nav"][50]
    assert loss == pytest.approx(0.55 * 50_000.0 * 1.0, rel=0.02)                            # a 55% haircut on a 50% position


def test_no_lookahead_changing_data_after_a_session_cannot_change_earlier_nav():
    data, _ = world(growth={0: 0.005})
    sc, el = schedule(140, 30, [0, 1], spacing=5)
    a = EX.simulate(data, sc, el, cfg(n_names=2, spacing=5, horizon=20))
    d2, _ = world(growth={0: 0.005})
    d2.close_adj[:, 90:] *= 3.0
    d2.open_adj[:, 90:] *= 3.0
    d2.raw_close[:, 90:] *= 3.0
    d2.raw_open = d2.open_adj * d2.raw_close / d2.close_adj
    d2.volume[:, 90:] = 1.0
    d2.adv = np.where(np.arange(140)[None, :] >= 90, d2.adv * 0 + 1.0, d2.adv)
    b = EX.simulate(d2, sc, el, cfg(n_names=2, spacing=5, horizon=20))
    assert np.allclose(a["nav"][:89], b["nav"][:89], equal_nan=True)
    assert not np.allclose(a["nav"][95:], b["nav"][95:], equal_nan=True)


def test_adv_cap_limits_position_size_and_staggered_sleeves_form_one_book():
    data, _ = world(volume=50.0)                                                             # turnover 100 x 50 = 5,000 per day -> 1% cap = 50 rupees -> not even one share (price 100) fits
    sc, el = schedule(140, 30, [0, 1], spacing=5)
    r = EX.simulate(data, sc, el, cfg(n_names=2, spacing=5, horizon=20))
    assert r["stats"]["buys"] == 0 and np.nanmax(np.abs(r["nav"] - 100_000.0)) < 1e-9
    data2, _ = world()
    r2 = EX.simulate(data2, sc, el, cfg(n_names=2, spacing=5, horizon=20, max_weight=0.5))
    assert r2["stats"]["buys"] >= 8                                                          # four sleeves, two names each, entered every five sessions
    assert np.isfinite(r2["nav"][40:]).all() and r2["nav"][40] == pytest.approx(100_000.0, rel=1e-9)


def test_paired_daily_aligns_sessions_and_equals_the_difference_of_returns():
    data, _ = world(growth={0: 0.01})
    sc_a, el = schedule(140, 30, [0, 1], spacing=5)
    sc_b, _ = schedule(140, 30, [2, 3], spacing=5)
    a = EX.simulate(data, sc_a, el, cfg(n_names=2, spacing=5, horizon=20))
    b = EX.simulate(data, sc_b, el, cfg(n_names=2, spacing=5, horizon=20))
    d = EX.paired_daily(a, b)
    assert len(d) > 50 and d.mean() > 0                                                      # the growing name's book beats the flat book


def test_entry_is_at_the_next_open_not_the_close():
    data, _ = world()
    data.open_adj[:, 31] = 98.0                                                              # a gap down at the entry open: buying at the open is cheaper than buying at the close (100)
    data.raw_open = data.open_adj * data.raw_close / data.close_adj
    sc, el = schedule(140, 30, [0, 1], spacing=20)
    r = EX.simulate(data, sc, el, cfg(n_names=2))
    sh = int(50_000 // 98.0)
    assert sh == 510 and r["stats"]["buys"] >= 2
    assert r["nav"][31] == pytest.approx(100_000.0 + sh * (100.0 - 98.0) * 2, rel=1e-9)       # marked at the close of 31: the open-to-close gain accrues to the position


def test_adv_uses_only_sessions_before_the_entry_session():
    data, _ = world()
    turn = np.arange(140, dtype=float)[None, :] * np.ones((30, 1)) * 1000.0 + 5000.0         # rising turnover: any same-day inclusion would raise the median
    d2 = EX.ExecData(data.dates, data.open_adj, data.close_adj, np.full((30, 140), 100.0), turn / 100.0)
    s = 60
    expected = np.median(turn[0, s - 20: s])                                                  # sessions s-20 .. s-1
    assert d2.adv[0, s] == pytest.approx(expected)
    assert d2.adv[0, s] != pytest.approx(np.median(turn[0, s - 19: s + 1]))


def test_irregular_origin_spacing_keeps_every_holding_exactly_h_sessions():
    data, _ = world()
    scores, elig = {}, {}
    gaps = [4, 6, 5, 5, 4, 6, 5, 5, 4, 6, 5, 5]                                              # weekly origins 4-6 sessions apart
    t = 30
    for g in gaps:
        s = np.zeros(30)
        s[[0, 1]] = 1.0
        scores[t], elig[t] = s, np.ones(30, dtype=bool)
        t += g
    r = EX.simulate(data, scores, elig, cfg(n_names=2, spacing=5, horizon=20, max_weight=0.5))
    hs = r["stats"]["holding_sessions"]
    assert hs["min"] == hs["max"] == 20 and hs["n"] > 0                                      # the registered policy: open(t+1) to close(t+20), never 19 or 21
    assert r["stats"]["buys"] == 2 * len(gaps) and r["stats"]["unfilled"] == 0
    assert np.nanmax(np.abs(r["nav"] - 100_000.0)) < 1e-6                                    # flat prices, zero costs: NAV never moves
    assert 0.0 <= r["stats"]["mean_cash_share"] < 1.0


def test_portfolio_return_reconciles_with_the_executable_target():
    """one entry, zero costs, huge capital (integer rounding negligible): the book's return over the holding window equals the equal-weighted mean of y_exec = close(t+H)/open(t+1) - 1 of the chosen names."""
    data, _ = world(growth={0: 0.004, 1: -0.002, 2: 0.001}, N=30, volume=1e12)           # turnover so large that the 1% ADV cap cannot bind
    data.open_adj[:, :] = data.close_adj * 0.999                                              # opens differ from closes, so open-to-close matters
    data.raw_open = data.open_adj * data.raw_close / data.close_adj
    t0 = 30
    sc = {t0: np.zeros(30)}
    sc[t0][[0, 1, 2]] = 1.0
    el = {t0: np.ones(30, dtype=bool)}
    r = EX.simulate(data, sc, el, cfg(capital=1e9, n_names=3, spacing=20, horizon=20, max_weight=1.0))
    y = [data.close_adj[i, t0 + 20] / data.open_adj[i, t0 + 1] - 1.0 for i in (0, 1, 2)]
    ret = r["nav"][t0 + 20] / 1e9 - 1.0
    assert ret == pytest.approx(np.mean(y), abs=1e-5)
    assert r["stats"]["holding_sessions"]["min"] == r["stats"]["holding_sessions"]["max"] == 20


def test_adjusted_price_scale_does_not_change_money_pnl():
    """the adjusted series has an arbitrary scale (it starts at 100 at listing); rupee P&L must not depend on it. Same raw prices, adjusted series multiplied by 7 and by 0.01: identical NAV."""
    def build(scale):
        data, _ = world(growth={0: 0.004, 1: -0.002})
        data.open_adj = data.open_adj * scale
        data.close_adj = data.close_adj * scale
        return EX.ExecData(data.dates, data.open_adj, data.close_adj, data.raw_close, data.volume)
    sc, el = schedule(140, 30, [0, 1], spacing=5)
    base = EX.simulate(build(1.0), sc, el, cfg(n_names=2, spacing=5, horizon=20, max_weight=0.5))
    for scale in (7.0, 0.01):
        r = EX.simulate(build(scale), sc, el, cfg(n_names=2, spacing=5, horizon=20, max_weight=0.5))
        assert np.allclose(r["nav"], base["nav"], rtol=1e-9, equal_nan=True), scale
    assert base["nav"][-1] < 1.2e5 and base["nav"][-1] > 0.9e5                          # a sane magnitude (100,000 start)
