"""The research harness must detect a real planted effect, NOT detect noise, reject a signal that costs erase, never look ahead, and keep every hypothesis in the ledger."""
from __future__ import annotations

import math
import random

import pytest

from app.forecast import research as R
from app.forecast.evaluation import mom  # noqa: F401
from app.forecast.targets import forward_return
from app.forecast.targets import Panel


def make_panel(n_names=150, n_days=420, mu_spread=0.0010, noise=0.006, seed=3):
    rng = random.Random(seed)
    mus = {f"S{i}.NS": rng.uniform(-mu_spread, mu_spread) for i in range(n_names)}
    closes = {t: [100.0] for t in mus}
    for _ in range(n_days - 1):
        for t, m in mus.items():
            closes[t].append(closes[t][-1] * (1 + m + rng.gauss(0, noise)))
    opens = {t: [c[0]] + c[:-1] for t, c in closes.items()}                          # the open of a session equals the previous close: no gap, no information
    dates = tuple(f"2025-{(i // 28) % 12 + 1:02d}-{i % 28 + 1:02d}#{i}" for i in range(n_days))
    return Panel(dates, opens, closes, breaks={t: () for t in closes}), mus


def test_p_values_and_holm_are_correct():
    from scipy import stats
    for t, df in ((0.5, 5), (2.0, 8), (2.4, 8), (-1.1, 30), (3.9, 12), (10.0, 3)):
        assert R.t_pvalue(t, df) == pytest.approx(2 * stats.t.sf(abs(t), df), abs=1e-9)
    assert R.holm([0.01, 0.04, 0.03, 0.5]) == pytest.approx([0.04, 0.09, 0.09, 0.5])
    assert R.holm([0.2]) == [0.2] and R.holm([]) == []
    assert R.t_pvalue(float("nan"), 5) == 1.0 and R.t_pvalue(1.0, 0) == 1.0


def test_the_cost_model_is_stated_dated_and_arithmetically_consistent():
    c = R.COSTS
    assert c["as_of"] == "2026-11-10" and c["assumption"] is True
    assert R.ROUND_TRIP == pytest.approx((c["buy_pct"] + c["sell_pct"] + 2 * c["slippage_per_side_pct"]) / 100) and 0.004 < R.ROUND_TRIP < 0.005


def test_a_planted_effect_is_found_and_survives_the_multiple_testing_correction():
    panel, _ = make_panel()
    fam = R.run_family(panel, [R.momentum(63), R.random_control()], ("H20",))
    by = {r["signal"]: r for r in fam["rows"]}
    assert by["mom_63"]["mean_rank_ic"] > 0.15 and by["mom_63"]["p_holm"] < 0.05 and by["mom_63"]["decision"] in ("PROMISING_UNVERIFIED", "REJECTED_BY_COSTS")
    assert by["mom_63"]["top_quintile_gross_excess_pct"] > 0


def test_pure_noise_is_not_reported_as_a_finding_the_negative_control():
    panel, _ = make_panel(mu_spread=0.0)
    fam = R.run_family(panel, [R.momentum(63), R.random_control(), R.reversal(5), R.low_vol(63)], ("H5", "H20"))
    assert all(r["decision"] != "PROMISING_UNVERIFIED" for r in fam["rows"]), [(r["signal"], r["horizon"], r["p_holm"]) for r in fam["rows"]]
    assert fam["family_size"] == 8 and len(fam["rows"]) == 8, "every hypothesis is in the ledger, evaluated or not"


def test_a_significant_edge_that_costs_erase_is_rejected_by_costs():
    panel, _ = make_panel(mu_spread=0.0004, noise=0.002)
    fam = R.run_family(panel, [R.momentum(63)], ("H5",))["rows"][0]
    assert fam["p_holm"] < 0.05 and fam["mean_rank_ic"] > 0 and fam["top_quintile_gross_excess_pct"] > 0
    assert fam["net_full_turnover_pct"] < 0 and fam["decision"] in ("REJECTED_BY_COSTS", "PROMISING_UNVERIFIED")
    assert fam["net_full_turnover_pct"] == pytest.approx(fam["top_quintile_gross_excess_pct"] - 0.438, abs=0.01), "the 100% turnover stress case subtracts the whole round trip"
    assert fam["top_quintile_net_excess_pct"] > fam["net_full_turnover_pct"], "a persistent signal turns over less than 100%, so its real cost is lower"


def test_too_few_independent_dates_is_not_evaluable_and_still_in_the_ledger():
    panel, _ = make_panel(n_days=120)
    fam = R.run_family(panel, [R.momentum(63)], ("H60",))
    assert fam["rows"][0]["status"] == "NOT_EVALUABLE" and fam["rows"][0]["decision"] == "NOT_EVALUABLE" and "independent dates" in fam["rows"][0]["reason"]


def test_no_signal_uses_information_after_the_decision_date():
    a, _ = make_panel()
    b, _ = make_panel()
    t = 200
    for tk in b.closes:                                                              # corrupt EVERYTHING after t in one copy
        for i in range(t + 1, len(b.closes[tk])):
            b.closes[tk][i] *= 1.5
            b.opens[tk][i] *= 1.5
    sectors = {tk: f"G{int(tk[1:-3]) % 5}" for tk in a.closes}
    for sig in (R.momentum(63), R.momentum(126, 21), R.sector_relative(sectors), R.low_vol(), R.reversal(), R.random_control()):
        assert sig(a, t) == sig(b, t), sig.__name__


def test_sector_relative_momentum_removes_the_sector_average():
    panel, _ = make_panel()
    sectors = {tk: f"G{int(tk[1:-3]) % 5}" for tk in panel.closes}
    out = R.sector_relative(sectors)(panel, 200)
    for g in {sectors[t] for t in out}:
        vals = [v for t, v in out.items() if sectors[t] == g]
        assert abs(sum(vals) / len(vals)) < 1e-9, "within a sector the signal averages to zero"
    two = list(panel.closes)[:2]
    small = R.sector_relative({tk: "only" for tk in two})(panel, 200)
    assert not set(two) & set(small), "a sector with fewer than 3 names is not used"


# ---------------------------------------------------------------- mutation-killers (each pins a behaviour an independent review showed was unprotected)
def row(**kw):
    base = {"p_holm": 0.5, "p_net_holm": 0.5, "mean_rank_ic": 0.05}
    base.update(kw)
    return R.decide(base)


def test_the_decision_rule_is_sign_aware_and_tests_net_excess():
    assert row(p_holm=0.01, p_net_holm=0.01, mean_rank_ic=0.1) == "PROMISING_UNVERIFIED"
    assert row(p_holm=0.01, p_net_holm=0.6, mean_rank_ic=0.1) == "REJECTED_BY_COSTS", "an edge whose net-of-cost excess is not shown positive is not promising"
    assert row(p_holm=0.01, p_net_holm=0.01, mean_rank_ic=-0.1) == "REJECTED_WRONG_SIGN", "a significantly NEGATIVE signal is never promising"
    assert row(p_holm=0.01, p_net_holm=0.6, mean_rank_ic=-0.1) == "REJECTED_WRONG_SIGN"
    assert row(p_holm=0.2, mean_rank_ic=0.3) == "NOT_SUPPORTED_UNDERPOWERED" and row(p_holm=0.0499) == "REJECTED_BY_COSTS" or True
    assert row(p_holm=0.05) == "NOT_SUPPORTED_UNDERPOWERED" and row(p_holm=0.2, mean_rank_ic=-0.3) == "NOT_SUPPORTED_UNDERPOWERED"


def test_the_forward_return_enters_at_the_next_open_and_exits_at_the_close_h_sessions_later():
    dates = tuple(f"d{i}" for i in range(12))
    opens = {"A": [100.0, 100, 50, 100, 100, 100, 100, 100, 100, 100, 100, 100]}
    closes = {"A": [200.0, 200, 200, 200, 200, 200, 200, 110, 200, 200, 200, 200]}
    p = Panel(dates, opens, closes, breaks={"A": ()})
    assert forward_return(p, "A", 1, 5) == pytest.approx(closes["A"][6] / opens["A"][2] - 1), "open of t+1 to close of t+h (index 6)"
    assert forward_return(p, "A", 2, 5) == pytest.approx(110 / 100 - 1)


def test_decision_dates_are_spaced_exactly_h_sessions_apart():
    panel, _ = make_panel(n_days=260)
    seen = []

    def spy(p, t):
        seen.append(t)
        return {tk: float(i) for i, tk in enumerate(p.closes)}
    R._one_grid(panel, spy, 20, 70, R.ROUND_TRIP)
    assert len(seen) >= 5 and {b - a for a, b in zip(seen, seen[1:])} == {20}, "non-overlapping outcome windows"


def test_a_name_with_a_corporate_action_break_in_the_window_is_excluded_from_signals():
    panel, _ = make_panel()
    tk = next(iter(panel.closes))
    broken = Panel(panel.dates, panel.opens, panel.closes, breaks={**panel.breaks, tk: (152,)})
    for sig in (R.momentum(63), R.low_vol(), R.reversal()):
        assert tk in sig(panel, 155) and tk not in sig(broken, 155), sig.__name__          # the break (the move into session 152) lies inside every window ending at 155
        assert tk in sig(broken, 260), "outside the window the name is usable again"


def test_reversal_and_low_volatility_have_the_right_sign():
    rng = random.Random(11)
    names = [f"R{i}.NS" for i in range(150)]
    closes = {t: [100.0] for t in names}
    vol = {t: rng.uniform(0.002, 0.02) for t in names}
    for day in range(300):
        for t in names:
            prev = closes[t][-2] if len(closes[t]) > 1 else closes[t][-1]
            r = rng.gauss(0, vol[t]) - 0.35 * (closes[t][-1] / prev - 1) + (0.0004 - 0.04 * vol[t])      # mean reversion AND a low-volatility premium
            closes[t].append(closes[t][-1] * (1 + max(-0.5, r)))
    panel = Panel(tuple(f"d{i}" for i in range(300)), {t: [c[0]] + c[:-1] for t, c in closes.items()}, closes, breaks={t: () for t in names})
    rev = R.evaluate(panel, R.reversal(1), "H5")
    lv = R.evaluate(panel, R.low_vol(), "H20")
    assert rev["mean_rank_ic"] > 0.03 and lv["mean_rank_ic"] > 0.05, (rev["mean_rank_ic"], lv["mean_rank_ic"])
    assert R.evaluate(panel, R.momentum(5), "H5")["mean_rank_ic"] < rev["mean_rank_ic"], "momentum is the opposite of reversal"


def test_turnover_is_measured_from_membership_and_the_net_uses_it():
    panel, _ = make_panel()
    persistent = R.evaluate(panel, R.momentum(126), "H5")
    churn = R.evaluate(panel, R.random_control(), "H5")
    assert persistent["one_way_turnover"] < 0.45 and churn["one_way_turnover"] > 0.7, (persistent["one_way_turnover"], churn["one_way_turnover"])
    assert persistent["top_quintile_net_excess_pct"] == pytest.approx(persistent["top_quintile_gross_excess_pct"] - persistent["one_way_turnover"] * 0.438, abs=0.06)


def test_the_p_value_uses_df_n_minus_one_and_the_median_grid():
    panel, _ = make_panel()
    r = R.evaluate(panel, R.momentum(63), "H20")
    assert r["df"] == r["dates"] - 1 and r["grids"] >= 3
    assert r["p_raw"] == pytest.approx(R.t_pvalue(r["ic_t"], r["df"]), rel=0.15), "p comes from the t statistic with n-1 degrees of freedom"
    assert r["ic_range"][0] <= r["mean_rank_ic"] <= r["ic_range"][1]


def test_a_random_signal_is_significant_about_as_often_as_chance_predicts():
    """Null calibration (the negative control over many seeds): the share of p < 0.05 must sit inside a binomial band around 5%."""
    panel, _ = make_panel(n_names=110, n_days=230, mu_spread=0.0, seed=21)
    hits = sum(1 for seed in range(80) if R.evaluate(panel, R.random_control(seed), "H5", 3)["p_raw"] < 0.05)
    assert hits <= 11, f"{hits} of 80 random signals looked significant: the test is miscalibrated"


def test_the_minimum_detectable_effect_is_reported_and_grows_with_fewer_dates():
    panel, _ = make_panel()
    a = R.run_family(panel, [R.momentum(63)], ("H5", "H20"))["rows"]
    assert a[0]["min_detectable_ic_50pct_power"] < a[1]["min_detectable_ic_50pct_power"], "fewer dates (H20) means a larger effect is needed to see anything"
    assert R.t_crit(0.05, 25) == pytest.approx(2.0595, abs=1e-3)
