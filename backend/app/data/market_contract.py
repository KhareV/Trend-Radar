"""Versioned, rights-scoped market observations, distinct from legacy ticker rows."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import Enum
from math import isfinite

from app.data.identity import require_utc


class PriceBasis(str, Enum):
    RAW = "RAW"
    VENDOR_ADJUSTED = "VENDOR_ADJUSTED"
    RECONSTRUCTED_AS_KNOWN = "RECONSTRUCTED_AS_KNOWN"


class QualityState(str, Enum):
    VALID = "VALID"
    QUARANTINED = "QUARANTINED"


UNKNOWN_VINTAGE = "UNKNOWN_VINTAGE"


@dataclass(frozen=True)
class PriceBar:
    listing_id: str
    exchange: str
    session_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float | None
    currency: str
    basis: PriceBasis
    adjustment_vintage: str
    provider: str
    source_id: str
    rights_id: str | None
    observed_at: datetime
    source_published_at: datetime | None
    retrieved_at: datetime
    first_seen_at: datetime
    available_at: datetime | None
    ingestion_run: str
    revision_id: str
    quality_state: QualityState = QualityState.VALID
    quality_reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not all((self.listing_id, self.exchange, self.currency, self.adjustment_vintage,
                    self.provider, self.source_id, self.ingestion_run, self.revision_id)):
            raise ValueError("bar identity, source, basis vintage and run required")
        for value in (self.observed_at, self.source_published_at, self.retrieved_at,
                      self.first_seen_at, self.available_at):
            if value is not None:
                require_utc(value)
        if self.available_at is not None and self.available_at < self.first_seen_at:
            raise ValueError("availability cannot precede first observation")
        if self.quality_state == QualityState.VALID and self.quality_reasons:
            raise ValueError("valid bar cannot carry quarantine reasons")
        if self.quality_state == QualityState.QUARANTINED and not self.quality_reasons:
            raise ValueError("quarantine requires reason")


def validate_bar(bar: PriceBar, *, previous: PriceBar | None = None,
                 max_unexplained_ratio: float = 5.0) -> PriceBar:
    reasons = set(bar.quality_reasons)
    prices = (bar.open, bar.high, bar.low, bar.close)
    if any(not isfinite(x) or x <= 0 for x in prices):
        reasons.add("NONFINITE_OR_NONPOSITIVE_PRICE")
    elif bar.low > min(bar.open, bar.close) or bar.high < max(bar.open, bar.close) or bar.low > bar.high:
        reasons.add("OHLC_BOUNDS")
    if bar.volume is None:
        reasons.add("MISSING_VOLUME")
    elif not isfinite(bar.volume) or bar.volume < 0:
        reasons.add("INVALID_VOLUME")
    if previous is not None and previous.close > 0 and isfinite(previous.close):
        # An unexplained extreme move is reviewable, not clamped to a plausible price.
        ratio = bar.close / previous.close
        if ratio > max_unexplained_ratio or ratio < 1 / max_unexplained_ratio:
            reasons.add("IMPOSSIBLE_GAP_OR_ACTION_UNVERIFIED")
    return replace(bar, quality_state=QualityState.QUARANTINED if reasons else QualityState.VALID,
                   quality_reasons=tuple(sorted(reasons)))
