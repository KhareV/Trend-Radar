"""Net-of-cost reading of a cross-sectional rank signal for a LONG-ONLY Indian cash-equity portfolio (reports/Indian equity forecasting evidence.md section 5; docs/forecasting/final-plan/NET_OF_COST_BREAKEVEN.md).

Model (normal approximation, stated assumptions): picking the top fraction q of stocks by a score with cross-sectional rank IC `ic` earns, per 20-session period, an excess over the equal-weight universe of
    ic * sigma * i(q),     i(q) = phi(z_q) / q   (the mean standardised score of the selected top-q slice; 1.40 for q = 0.2),
where sigma is the cross-sectional standard deviation of 20-session returns (MEASURED from the panel by the caller). Replacing a fraction `turnover` of the portfolio per period costs `turnover * round_trip_cost`.
Breakeven IC = turnover * round_trip_cost / (sigma * i(q)). Real score-return relations are not normal, IC is noisy, and spread/impact are ASSUMPTIONS (no bid/ask data exists): treat outputs as orders of magnitude and as
sensitivity, never as a forecast of profit. Shorting is not modelled (largely unavailable in the cash market)."""
from __future__ import annotations

from scipy.stats import norm

from .costs import SCENARIOS, CostScenario


def selection_intensity(q: float) -> float:
    if not 0 < q < 1:
        raise ValueError("q must be in (0, 1)")
    z = float(norm.isf(q))
    return float(norm.pdf(z) / q)


def round_trip_bps(scenario: CostScenario, position_inr: float, trade_date: str, extra_spread_impact_bps: float = 0.0) -> float:
    """statutory + broker-tariff cost of buying then selling `position_inr`, in basis points, plus an ASSUMED extra spread/impact (round trip)."""
    c = scenario.side_cost_inr("BUY", position_inr, trade_date) + scenario.side_cost_inr("SELL", position_inr, trade_date)
    return c / position_inr * 1e4 + extra_spread_impact_bps


def breakeven_ic(turnover: float, round_trip_cost_bps: float, sigma_period: float, q: float = 0.2) -> float:
    """gross rank IC at which the net excess return of the top-q long-only portfolio is zero."""
    if turnover < 0 or sigma_period <= 0:
        raise ValueError("turnover must be >= 0 and sigma > 0")
    return turnover * (round_trip_cost_bps / 1e4) / (sigma_period * selection_intensity(q))


def net_excess(ic: float, turnover: float, round_trip_cost_bps: float, sigma_period: float, q: float = 0.2) -> float:
    return ic * sigma_period * selection_intensity(q) - turnover * round_trip_cost_bps / 1e4


def table(sigma_period: float, ics=(0.03, 0.05), turnovers=(0.3, 0.5, 1.0), extras_bps=(0.0, 20.0, 40.0, 80.0), position_inr: float = 100_000.0, date: str = "2026-11-19", q: float = 0.2) -> list[dict]:
    base = SCENARIOS["OPTIMISTIC"]                                   # slippage inside the scenario is an assumption too; the explicit extra column replaces it, so use the scenario with the least built-in slippage
    stat = round_trip_bps(base, position_inr, date) - 2 * base.slippage_per_side_pct * 100            # strip the scenario's own slippage: statutory + tariff only
    rows = []
    for tv in turnovers:
        for ex in extras_bps:
            cost = stat + ex
            rows.append({"turnover_per_period": tv, "statutory_round_trip_bps": stat, "assumed_spread_impact_round_trip_bps": ex, "total_round_trip_bps": cost, "breakeven_ic": breakeven_ic(tv, cost, sigma_period, q),
                         **{f"net_excess_at_ic_{ic}": net_excess(ic, tv, cost, sigma_period, q) for ic in ics}})
    return rows
