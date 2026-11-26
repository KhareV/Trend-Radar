"""Reporting periods with explicit boundaries. A fiscal label is never trusted on its own: the dates decide."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum


class PeriodType(str, Enum):
    QUARTER = "QUARTER"          # a discrete three-month period
    HALF_YEAR = "HALF_YEAR"      # six months (discrete or year-to-date, as the filing states by its dates)
    NINE_MONTHS = "NINE_MONTHS"
    ANNUAL = "ANNUAL"
    POINT = "POINT"              # a balance-sheet date (start == end)


_MONTHS = {PeriodType.QUARTER: 3, PeriodType.HALF_YEAR: 6, PeriodType.NINE_MONTHS: 9, PeriodType.ANNUAL: 12}


class PeriodError(ValueError):
    pass


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    period_type: PeriodType

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise PeriodError("period ends before it starts")
        if self.period_type is PeriodType.POINT:
            if self.start != self.end:
                raise PeriodError("a point-in-time balance has one date")
            return
        months = (self.end.year - self.start.year) * 12 + (self.end.month - self.start.month) + 1
        if self.end != _month_end(self.end) or self.start.day != 1 or months != _MONTHS[self.period_type]:
            raise PeriodError(f"{self.start}..{self.end} is not a {self.period_type.value} of whole months")

    @property
    def fiscal_year_end_month(self) -> int | None:
        """Only an annual period says where the fiscal year ends; a quarter does not."""
        return self.end.month if self.period_type is PeriodType.ANNUAL else None

    def key(self) -> str:
        return f"{self.start.isoformat()}..{self.end.isoformat()}:{self.period_type.value}"


def _month_end(day: date) -> date:
    return (date(day.year + (day.month == 12), day.month % 12 + 1, 1)) - timedelta(days=1)


def comparable_periods(a: Period, b: Period) -> bool:
    """Two periods can be put side by side only if they have the same length; calendar alignment is a separate question."""
    return a.period_type is b.period_type


def prior_year(period: Period) -> Period:
    """The same period one year earlier, by date (a leap day clamps to the last day of February)."""
    def shift(day: date) -> date:
        try:
            return date(day.year - 1, day.month, day.day)
        except ValueError:
            return _month_end(date(day.year - 1, day.month, 1))
    if period.period_type is PeriodType.POINT:
        moved = shift(period.end)
        return Period(moved, moved, PeriodType.POINT)
    return Period(shift(period.start), _month_end(date(period.end.year - 1, period.end.month, 1)), period.period_type)
