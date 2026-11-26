"""P07 additive response and manifest-bound fixture evidence contracts.

Fractions use [0, 1], returns/volatility are fractions, turnover is INR per
session. Missing or suppressed conclusions remain null, never neutral values.
"""
from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from app.serving.contracts import EnvelopeBase, StrictModel


class Classification(StrictModel):
    sector_id: str = Field(min_length=1)
    name: str = Field(min_length=1)


class Evidence(StrictModel):
    schema_version: Literal["P07_EVIDENCE_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    market: Literal["NSE"]
    currency: Literal["INR"]
    calendar_version: str = Field(min_length=1)
    sessions: list[date]
    closed_dates: list[date] = []
    classification_version: str = Field(min_length=1)
    classifications: dict[str, Classification]

    @model_validator(mode="after")
    def ordered_sessions(self):
        if self.sessions != sorted(set(self.sessions)) or set(self.sessions) & set(self.closed_dates):
            raise ValueError("unique ordered trading sessions and disjoint closed dates required")
        names = {}
        for item in self.classifications.values():
            if item.sector_id in names and names[item.sector_id] != item.name:
                raise ValueError("one name per sector ID and vintage required")
            names[item.sector_id] = item.name
        return self


class BenchmarkEvidence(StrictModel):
    schema_version: Literal["P07_BENCHMARK_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    listing_or_index_id: Literal["NIFTY_500", "^NSEI"]
    source: Literal["SYNTHETIC_FIXTURE"]
    market: Literal["NSE"]
    currency: Literal["INR"]
    session_date: date
    previous_session_date: date
    close: float = Field(gt=0, allow_inf_nan=False, strict=True)
    previous_close: float = Field(gt=0, allow_inf_nan=False, strict=True)


class BreadthObservation(StrictModel):
    metric: str
    numerator: int = Field(ge=0)
    denominator: int = Field(ge=0)
    excluded_count: int = Field(ge=0)
    value: float | None
    state: Literal["AVAILABLE", "SUPPRESSED", "UNAVAILABLE"]
    reasons: list[str]
    excluded_reasons: dict[str, int]


class Aggregate(StrictModel):
    value: float | None
    sample_size: int
    excluded_count: int
    unit: str


class SectorSnapshot(StrictModel):
    sector_id: str
    name: str
    listing_ids: list[str]
    classification_version: str | None
    member_count: int
    eligible_count: int
    median_composite_score: float | None
    median_rs_rank: float | None
    leadership_rank: int | None
    metrics: dict[str, Aggregate]
    breadth: list[BreadthObservation]


class BreadthChange(StrictModel):
    metric: str
    current: BreadthObservation
    previous: BreadthObservation
    change: float | None


class SectorChange(StrictModel):
    sector_id: str
    name: str
    previous_name: str
    common_count: int
    median_score_change: float | None
    leadership_rank_change: int | None


class ClassificationRevision(StrictModel):
    sector_id: str
    previous_name: str
    name: str
    previous_classification_version: str
    classification_version: str
    status: Literal["UNVERIFIED_ID_CONTINUITY"]


class Comparison(StrictModel):
    scan_run_id: str
    manifest_sha256: str
    session_date: date
    common_count: int
    added_count: int
    removed_count: int
    classification_comparable: bool
    comparable_classified_count: int
    classification_changed_count: int
    breadth: list[BreadthChange]
    sector_changes: list[SectorChange]
    classification_revisions: list[ClassificationRevision]


class BenchmarkObservation(StrictModel):
    state: Literal["AVAILABLE", "UNAVAILABLE"]
    listing_or_index_id: str | None
    label: str
    basis: Literal["EXACT_INDEX", "INDEX_PROXY", "UNAVAILABLE"]
    session_date: date | None
    previous_session_date: date | None
    source: str | None
    quality: Literal["ALIGNED", "MISSING", "SESSION_GAP", "RIGHTS_BLOCKED", "INVALID_EVIDENCE"]
    return_fraction: float | None
    reason: str


class Regime(StrictModel):
    label: Literal["BROAD_PARTICIPATION", "NARROW_PARTICIPATION", "MIXED_PARTICIPATION", "UNAVAILABLE"]
    rule_version: Literal["P07_DESCRIPTIVE_V1"]
    state: Literal["AVAILABLE", "UNAVAILABLE"]
    reason: str


class MacroContext(StrictModel):
    state: Literal["NOT_YET_CONNECTED"]


class ExportPolicy(StrictModel):
    allowed: Literal[False]
    reason: Literal["SOURCE_RIGHTS_EXPORT_NOT_AUTHORIZED"]


class MarketIntelligence(StrictModel):
    analytics_version: Literal["P07_V1"]
    market: Literal["NSE"]
    currency: Literal["INR"]
    scope: Literal["PINNED_SYNTHETIC_UNIVERSE"]
    session_status: Literal["TRADING", "CLOSED", "UNVERIFIED"]
    calendar_version: str | None
    classification_version: str | None
    cohort_id: str
    minimum_sample: int
    minimum_coverage: float
    breadth: list[BreadthObservation]
    sectors: list[SectorSnapshot]
    comparison: Comparison | None
    benchmark: BenchmarkObservation
    regime: Regime
    macro_context: MacroContext
    export: ExportPolicy
    warnings: list[str]


class MarketEnvelope(EnvelopeBase):
    data: MarketIntelligence


class ErrorDetail(StrictModel):
    schema_version: Literal["P05_V1"]
    code: str


class MarketError(StrictModel):
    detail: ErrorDetail
