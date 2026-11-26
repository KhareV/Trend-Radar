"""Typed synthetic macro catalog. No live connector, implicit FX conversion or forward-fill."""
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Literal
from pydantic import Field, model_validator
from app.serving.contracts import StrictModel
from app.context.relationship_contracts import SeriesDefinition

SERIES = tuple(SeriesDefinition(series_id=key, label=label, unit=unit, geography=geo, clock_basis=clock, index_base=base, frequency=frequency, close_utc=close) for key, label, unit, geo, clock, base, frequency, close in (
    ('rbi_policy_rate', 'RBI policy rate (synthetic)', 'PERCENT', 'IN', 'PUBLICATION', None, 'EVENT', None),
    ('inflation', 'Consumer inflation (synthetic)', 'PERCENT_YOY', 'IN', 'PUBLICATION', None, 'MONTHLY', None),
    ('usd_inr', 'USD/INR (synthetic)', 'INR_PER_USD', 'IN', 'MARKET_CLOSE', None, 'DAILY', '10:00'),                 # 15:30 Asia/Kolkata
    ('crude', 'Crude benchmark (synthetic)', 'USD_PER_BARREL', 'GLOBAL', 'MARKET_CLOSE', None, 'DAILY', '22:00'),     # conservatively after the US settlement
    ('commodity_index', 'Commodity index (synthetic)', 'INDEX_POINTS', 'GLOBAL', 'MARKET_CLOSE', '2020=100', 'DAILY', '22:00'),
    ('yield_10y', 'Government 10-year yield (synthetic)', 'PERCENT', 'IN', 'MARKET_CLOSE', None, 'DAILY', '10:00'),
    ('global_market', 'Global market index (synthetic)', 'INDEX_POINTS', 'GLOBAL', 'MARKET_CLOSE', '2020=100', 'DAILY', '22:00'),
    ('policy_event', 'Policy event marker (synthetic)', 'EVENT_MARKER', 'IN', 'PUBLICATION', None, 'EVENT', None),
))
CATALOG = {series.series_id: series for series in SERIES}
VALUE = re.compile(r'^-?(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,8})?$')               # ASCII only, canonical, bounded: no exponents, signs, separators or other scripts
STRICTLY_POSITIVE = {'USD_PER_BARREL', 'INR_PER_USD', 'INDEX_POINTS'}


# Exchange-closed weekdays that EVIDENCE (a pinned P07 calendar) has established. Empty by default: the validator then knows weekends only,
# so a weekday holiday declared ALIGNED cannot be detected, and the limit is disclosed to readers. Tests and a future calendar feed populate it.
CLOSED_DATES: frozenset[date] = frozenset()


def previous_session(day: date) -> date:
    day -= timedelta(days=1)
    while day.weekday() > 4 or day in CLOSED_DATES:
        day -= timedelta(days=1)
    return day

def utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset().total_seconds() != 0:
        raise ValueError('UTC offset-aware instant required')
    return value

class ObservationInput(StrictModel):
    observation_id: str = Field(min_length=1, max_length=100, pattern=r'^[A-Za-z0-9_.:-]+$')
    series_id: str
    period: date
    available_at: datetime
    published_at: datetime
    observed_at: datetime
    release_vintage: str = Field(min_length=1, max_length=100)
    value: str = Field(max_length=60)
    unit: str
    index_base: str | None = None
    geography: str
    clock_basis: Literal['PUBLICATION', 'MARKET_CLOSE']
    benchmark_session: date | None = None
    benchmark_state: Literal['ALIGNED', 'HOLIDAY_MISMATCH', 'NOT_APPLICABLE'] = 'NOT_APPLICABLE'
    source_id: str
    rights_id: str
    quality: Literal['REPORTED', 'REVISED']
    document_id: str
    document_hash: str
    span_start: int
    span_end: int
    span_digest: str
    view_digest: str

    @model_validator(mode='after')
    def valid(self):
        for clock in (self.available_at, self.published_at, self.observed_at):
            utc(clock)
        series = CATALOG.get(self.series_id)
        if not series or (self.unit, self.index_base, self.geography, self.clock_basis) != (series.unit, series.index_base, series.geography, series.clock_basis):
            raise ValueError('series unit/base/geography/clock mismatch')
        if not VALUE.fullmatch(self.value):
            raise ValueError('macro value must be a canonical ASCII decimal')
        if self.value.startswith('-') and Decimal(self.value) == 0:
            raise ValueError('negative zero is not a canonical value')
        if self.unit in STRICTLY_POSITIVE and Decimal(self.value) <= 0:
            raise ValueError('this unit cannot be zero or negative')
        if self.available_at < max(self.published_at, self.observed_at) or self.period > self.available_at.date():
            raise ValueError('future-known observation')
        definition = CATALOG[self.series_id]
        if definition.frequency == 'MONTHLY':                                          # a monthly statistic describes the whole month: not knowable inside it
            month_end = (self.period.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
            if self.available_at.date() <= month_end:
                raise ValueError('future-known observation: the reference month has not ended')
        if self.clock_basis == 'PUBLICATION':
            if self.benchmark_session is not None or self.benchmark_state != 'NOT_APPLICABLE':
                raise ValueError('publication series have no benchmark session')
            return self
        hour, minute = (int(part) for part in definition.close_utc.split(':'))
        if self.available_at < datetime.combine(self.period, time(hour, minute), tzinfo=timezone.utc):
            raise ValueError('market observation known before its session close')
        if self.benchmark_session is None or self.benchmark_state == 'NOT_APPLICABLE':
            raise ValueError('market observations require explicit benchmark session')
        if self.benchmark_session.weekday() > 4 or self.benchmark_session in CLOSED_DATES:
            raise ValueError('benchmark session must be a weekday trading session')
        if self.benchmark_state == 'ALIGNED' and (self.benchmark_session != self.period):
            raise ValueError('benchmark mismatch must be explicit')
        # Without calendar evidence the only provable "last earlier session" is the previous weekday; multi-day closures are refused rather than guessed.
        if self.benchmark_state == 'HOLIDAY_MISMATCH' and self.benchmark_session != previous_session(self.period):
            raise ValueError('holiday mismatch needs the previous trading session as its benchmark session')
        return self
