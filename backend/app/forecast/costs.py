"""Indian cash-equity delivery cost model: line items, effective-dated, applied to the correct side of each executed trade.

Every rate below is a PUBLISHED line item, not an all-in guess. Sources (retrieved 18 Nov 2026): Zerodha's public charges page for the delivery tariff it publishes (brokerage 0, STT 0.1% both sides, NSE
transaction charge 0.00307%, SEBI Rs10/crore, stamp 0.015% buy only, DP Rs15.34 per scrip sold, GST 18% on brokerage+SEBI+transaction charges); the NSE statutory-levies page was named by the mandate but its
fetch timed out in this run, so the statutory figures are corroborated by Zerodha's page only. Zerodha is an ILLUSTRATIVE scenario, not a claim about the owner's broker. Slippage is an ASSUMPTION per scenario
(the saved history is daily; there is no bid/ask data), reported as a sensitivity and never as a measurement."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CostScenario:
    scenario_id: str
    effective_from: str                   # first trade date for which these line items are asserted
    effective_to: str | None
    brokerage_pct: float                  # per side, % of traded value
    stt_buy_pct: float
    stt_sell_pct: float
    stamp_buy_pct: float
    exchange_txn_pct: float               # per side
    sebi_pct: float                       # per side (Rs10/crore = 0.0001%)
    gst_pct: float                        # on brokerage + SEBI + exchange transaction charges
    dp_sell_flat_inr: float               # per scrip sold, incl. its own GST where the broker quotes it inclusive
    slippage_per_side_pct: float          # assumption
    provenance: str
    assumption_flags: tuple[str, ...] = field(default_factory=tuple)

    def side_cost_inr(self, side: str, value_inr: float, trade_date: str) -> float:
        """Total cost in rupees of one executed trade. Refuses a trade dated outside the scenario's asserted window rather than silently applying today's rates to history."""
        if side not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")
        if not (0.0 <= value_inr < float("inf")):
            raise ValueError("traded value must be a finite non-negative number")
        if trade_date < self.effective_from or (self.effective_to and trade_date > self.effective_to):
            raise ValueError(f"{self.scenario_id} is not asserted for trade date {trade_date}")
        if value_inr == 0.0:
            return 0.0
        pct = self.brokerage_pct + self.exchange_txn_pct + self.sebi_pct
        gst = pct * self.gst_pct / 100.0
        stt = self.stt_buy_pct if side == "BUY" else self.stt_sell_pct
        stamp = self.stamp_buy_pct if side == "BUY" else 0.0
        total_pct = pct + gst + stt + stamp + self.slippage_per_side_pct
        flat = self.dp_sell_flat_inr if side == "SELL" else 0.0
        return value_inr * total_pct / 100.0 + flat


def _scenario(sid: str, slip: float, note: str) -> CostScenario:
    return CostScenario(scenario_id=sid, effective_from="2023-01-01", effective_to=None, brokerage_pct=0.0, stt_buy_pct=0.1, stt_sell_pct=0.1, stamp_buy_pct=0.015, exchange_txn_pct=0.00307,
                        sebi_pct=0.0001, gst_pct=18.0, dp_sell_flat_inr=15.34, slippage_per_side_pct=slip,
                        provenance="zerodha.com/charges delivery tariff, retrieved 2026-11-18; NSE statutory page fetch timed out (not re-verified); illustrative broker, not the owner's",
                        assumption_flags=(f"slippage {slip}% per side is an assumption ({note})", "rates for 2023-01-01..2026-10-31 are ASSUMED equal to the 18 Nov 2026 tariff and were NOT verified (the exchange transaction and DP charges changed slightly during this window; STT 0.1% and stamp 0.015% are uniform since July 2020); nothing before 2023-01-01 is covered"))


SCENARIOS = {
    "OPTIMISTIC": _scenario("OPTIMISTIC", 0.05, "liquid large caps"),
    "BASE": _scenario("BASE", 0.10, "the earlier research ledger used the same figure"),
    "CONSERVATIVE": _scenario("CONSERVATIVE", 0.25, "mid/small caps, gap risk"),
}


def round_trip_pct(scenario: CostScenario, position_inr: float, trade_date: str = "2026-11-18") -> float:
    """Round-trip cost as % of the position for an equal-notional buy then sell (sell valued at the buy value; a convenience for comparison with older flat assumptions)."""
    return 100.0 * (scenario.side_cost_inr("BUY", position_inr, trade_date) + scenario.side_cost_inr("SELL", position_inr, trade_date)) / position_inr


def rebalance_cost_inr(scenario: CostScenario, trade_date: str, buys: dict[str, float], sells: dict[str, float]) -> float:
    """Cost of an actual rebalance: only the executed deltas are charged (a name that is held across the rebalance is neither bought nor sold)."""
    return sum(scenario.side_cost_inr("BUY", v, trade_date) for v in buys.values()) + sum(scenario.side_cost_inr("SELL", v, trade_date) for v in sells.values())
