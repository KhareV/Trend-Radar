"""Exact money scaling. Values are Decimal strings, never floats; a figure keeps the unit it was reported in and also has an exact base-unit value."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, localcontext
from enum import Enum
import re


class Scale(str, Enum):
    UNITS = "UNITS"
    THOUSANDS = "THOUSANDS"
    LAKHS = "LAKHS"
    MILLIONS = "MILLIONS"
    CRORES = "CRORES"
    BILLIONS = "BILLIONS"


MULTIPLIER = {Scale.UNITS: Decimal(1), Scale.THOUSANDS: Decimal(1_000), Scale.LAKHS: Decimal(100_000), Scale.MILLIONS: Decimal(1_000_000),
              Scale.CRORES: Decimal(10_000_000), Scale.BILLIONS: Decimal(1_000_000_000)}
# Western (1,234,567) or Indian (12,34,567) digit grouping, or none. A comma anywhere else ('1,23', '1,234,56') is a misgrouped number or a decimal
# comma, and guessing would be a 100x error, so it is unreadable.
_DIGITS = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3}|[0-9]+)(?:\.[0-9]+)?"
_NUMBER = re.compile(rf"^\({_DIGITS}\)$|^-?{_DIGITS}$")          # '(12.5)' is an accounting negative; an unbalanced bracket is unreadable
MAX_DIGITS = 24
NOT_REPORTED_TOKENS = frozenset({"", "-", "--", "—", "n/r"})
ZERO_TOKENS = frozenset({"nil"})                       # in Indian filings 'Nil' states a zero
NOT_APPLICABLE_TOKENS = frozenset({"n.a.", "na", "n/a", "not applicable"})


class UnitError(ValueError):
    pass


def parse_amount(token: str) -> Decimal:
    """'1,250.50' -> 1250.50; '(12.5)' -> -12.5 (accounting negative); anything else is an error, never a guess."""
    text = token.strip()
    if not _NUMBER.fullmatch(text):
        raise UnitError(f"unreadable amount {token!r}")
    negative = text.startswith("(") and text.endswith(")") or text.lstrip("(").startswith("-")
    digits = text.strip("()").lstrip("-").replace(",", "")
    if len(digits.replace(".", "")) > MAX_DIGITS:
        raise UnitError("amount has too many digits")                              # beyond this exact arithmetic is no longer guaranteed
    try:
        value = Decimal(digits)
    except InvalidOperation as exc:
        raise UnitError(f"unreadable amount {token!r}") from exc
    return -value if negative else value


def to_base(value: Decimal, scale: Scale) -> Decimal:
    """Exact conversion to whole currency units (rupees for INR). No rounding is applied: the context is wide enough that none can occur."""
    with localcontext() as context:
        context.prec = 80
        return value * MULTIPLIER[scale]


def canonical(value: Decimal) -> str:
    """A stable decimal string: no exponent, no trailing zeros ('1250.50' and '1250.5' are one value)."""
    text = format(value.normalize(), "f")
    return "0" if text in ("-0", "0") else text
