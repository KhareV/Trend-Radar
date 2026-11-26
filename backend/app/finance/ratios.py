"""Safe derived metrics. A ratio is a number only when its inputs are real, comparable and its denominator is meaningful; otherwise it is
unavailable with a reason. Nothing is ever zero-filled, and banks and industrial companies are never mixed."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping

from app.finance.taxonomy import CONCEPTS, SectorClass


@dataclass(frozen=True)
class Measure:
    value: Decimal | None
    reason: str | None = None          # set exactly when value is None

    def __post_init__(self) -> None:
        if (self.value is None) == (self.reason is None):
            raise ValueError("a measure has a value or a reason, never both or neither")


def available(value: Decimal) -> Measure:
    return Measure(value)


def unavailable(reason: str) -> Measure:
    return Measure(None, reason)


def divide(numerator: Decimal | None, denominator: Decimal | None, *, positive_denominator: bool = True) -> Measure:
    if numerator is None or denominator is None:
        return unavailable("MISSING_INPUT")
    if not numerator.is_finite() or not denominator.is_finite():
        return unavailable("NON_FINITE_INPUT")
    if denominator == 0:
        return unavailable("ZERO_DENOMINATOR")
    if positive_denominator and denominator < 0:
        return unavailable("NEGATIVE_DENOMINATOR_NOT_MEANINGFUL")
    return available(numerator / denominator)


def debt_to_equity(borrowings: Decimal | None, equity: Decimal | None, sector: SectorClass) -> Measure:
    if not CONCEPTS["debt_to_equity"].applicable(sector):
        return unavailable("CONCEPT_NOT_APPLICABLE_TO_SECTOR")
    return divide(borrowings, equity)


def roe(net_profit: Decimal | None, equity: Decimal | None, sector: SectorClass, *, annual: bool) -> Measure:
    if not CONCEPTS["roe"].applicable(sector):
        return unavailable("CONCEPT_NOT_APPLICABLE_TO_SECTOR")
    if net_profit is None or equity is None:
        return unavailable("MISSING_INPUT")
    if not annual:
        return unavailable("NOT_AN_ANNUAL_PERIOD")
    return divide(net_profit, equity)                                  # a loss over positive equity is a legitimate negative return


def roce(ebit: Decimal | None, assets: Decimal | None, current_liabilities: Decimal | None, sector: SectorClass, *, annual: bool) -> Measure:
    if not CONCEPTS["roce"].applicable(sector):
        return unavailable("CONCEPT_NOT_APPLICABLE_TO_SECTOR")
    if ebit is None or assets is None or current_liabilities is None:
        return unavailable("MISSING_INPUT")
    if not annual:
        return unavailable("NOT_AN_ANNUAL_PERIOD")
    return divide(ebit, assets - current_liabilities)


def free_cash_flow(operating_cash_flow: Decimal | None, capex: Decimal | None, sector: SectorClass) -> Measure:
    if not CONCEPTS["free_cash_flow"].applicable(sector):
        return unavailable("CONCEPT_NOT_APPLICABLE_TO_SECTOR")
    if operating_cash_flow is None or capex is None:
        return unavailable("MISSING_INPUT")
    return available(operating_cash_flow - capex)


def valuation_ratio(price_or_value: Decimal | None, earnings_or_book: Decimal | None) -> Measure:
    """P/E-style multiples: loss-making or zero denominators are 'not meaningful', never infinity, zero or a huge number."""
    return divide(price_or_value, earnings_or_book)


def balance_identity(assets: Decimal | None, liabilities: Decimal | None, equity: Decimal | None, *, tolerance: Decimal = Decimal("0.5")) -> str:
    """'HOLDS', 'VIOLATED' (reported figures disagree beyond the rounding tolerance) or 'UNSUPPORTED' (a component is missing, so nothing is claimed).
    The tolerance is in the SAME unit as the figures: half a unit of the reporting scale (0.5 crore for a statement in crores), never a fixed number of rupees."""
    if assets is None or liabilities is None or equity is None or not all(v.is_finite() for v in (assets, liabilities, equity)):
        return "UNSUPPORTED"
    return "HOLDS" if abs(assets - (liabilities + equity)) <= tolerance else "VIOLATED"


def require_same(mapping: Mapping[str, object], *names: str) -> bool:
    return len({mapping.get(name) for name in names}) == 1
