from __future__ import annotations

import pytest

from app.forecast import breakeven as BE
from app.forecast.costs import SCENARIOS


def test_selection_intensity_matches_the_normal_tail_mean():
    assert BE.selection_intensity(0.2) == pytest.approx(1.3998, abs=0.002)
    assert BE.selection_intensity(0.1) == pytest.approx(1.7550, abs=0.002)
    assert BE.selection_intensity(0.5) == pytest.approx(0.7979, abs=0.002)
    with pytest.raises(ValueError):
        BE.selection_intensity(1.0)


def test_statutory_round_trip_is_about_22_bps_for_a_large_position():
    s = SCENARIOS["OPTIMISTIC"]
    stat = BE.round_trip_bps(s, 10_000_000.0, "2026-11-19") - 2 * s.slippage_per_side_pct * 100      # strip built-in slippage
    assert stat == pytest.approx(22.2, abs=0.4)                       # STT 10+10, stamp 1.5, exchange+SEBI+GST about 0.7 bps, flat DP negligible
    small = BE.round_trip_bps(s, 25_000.0, "2026-11-19") - 2 * s.slippage_per_side_pct * 100
    assert small > stat + 5                                           # the flat per-scrip depository charge dominates small positions


def test_breakeven_and_net_excess_are_consistent():
    ic = BE.breakeven_ic(0.5, 22.25 + 20.0, 0.09)
    assert ic == pytest.approx(0.5 * 0.004225 / (0.09 * 1.3998), abs=2e-4)        # about 0.0168
    assert BE.net_excess(ic, 0.5, 42.25, 0.09) == pytest.approx(0.0, abs=1e-12)
    assert BE.net_excess(0.05, 0.5, 42.25, 0.09) > 0 > BE.net_excess(0.01, 0.5, 42.25, 0.09)
    assert BE.breakeven_ic(1.0, 42.25, 0.09) == pytest.approx(2 * ic, rel=1e-9)         # doubling turnover doubles the breakeven
    assert BE.breakeven_ic(0.5, 82.25, 0.09) > BE.breakeven_ic(0.5, 42.25, 0.09)


def test_table_rows_cover_the_grid_and_costs_never_decrease_with_assumed_spread():
    rows = BE.table(0.09)
    assert len(rows) == 3 * 4
    by = {(r["turnover_per_period"], r["assumed_spread_impact_round_trip_bps"]): r for r in rows}
    assert by[(0.5, 40.0)]["total_round_trip_bps"] > by[(0.5, 0.0)]["total_round_trip_bps"]
    assert by[(1.0, 0.0)]["breakeven_ic"] > by[(0.3, 0.0)]["breakeven_ic"]
