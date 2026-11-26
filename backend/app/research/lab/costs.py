"""P16 transaction costs. Pure Decimal arithmetic over a user-supplied ``CostModel``; nothing here is an official fee schedule."""
from __future__ import annotations

from decimal import Decimal

from app.research.lab.contracts import CostModel

BP = Decimal(10000)
HUNDRED = Decimal(100)


def D(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def fill_price(reference: Decimal, side: str, cost: CostModel, participation: Decimal) -> tuple[Decimal, Decimal]:
    """Adverse-moved price and the slippage in bps actually applied: fixed + linear impact in the participation fraction."""
    bps = D(cost.slippage_bps) + D(cost.impact_bps_at_full_participation) * participation
    factor = Decimal(1) + bps / BP if side == "BUY" else Decimal(1) - bps / BP
    return reference * factor, bps


def charges(notional: Decimal, side: str, cost: CostModel) -> dict[str, Decimal]:
    brokerage = max(D(cost.brokerage_min_per_order), notional * D(cost.brokerage_bps) / BP) + D(cost.brokerage_flat_per_order)
    exchange = notional * D(cost.exchange_txn_bps) / BP
    stt = notional * D(cost.stt_buy_bps if side == "BUY" else cost.stt_sell_bps) / BP
    stamp = notional * D(cost.stamp_buy_bps) / BP if side == "BUY" else Decimal(0)
    gst = (brokerage + exchange) * D(cost.gst_pct_on_fees) / HUNDRED
    total = brokerage + exchange + stt + stamp + gst
    return {"brokerage": brokerage, "exchange_txn": exchange, "stt": stt, "stamp": stamp, "gst": gst, "total": total}


def zero_charges() -> dict[str, Decimal]:
    return {k: Decimal(0) for k in ("brokerage", "exchange_txn", "stt", "stamp", "gst", "total")}
