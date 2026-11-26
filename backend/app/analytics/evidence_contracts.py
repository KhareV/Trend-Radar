"""P09 additive typed contracts: stock evidence, quantitative risk and comparisons.

Units: scores are points out of 100; weights and contributions are points;
returns, drawdowns, gaps, volatility and moving-average distances are
fractions (0.05 is 5 %); volume is shares per session; turnover is INR per
observed session. Missing, withheld or unsupported values are ``null`` with a
reason, never a neutral number.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from pydantic import Field, StrictFloat, StrictInt, model_validator

from app.serving.contracts import EnvelopeBase, StrictModel

FactorState = Literal["VALID", "MISSING", "INSUFFICIENT", "STALE", "ERROR", "ABSENT"]
CandidateState = Literal["VALID", "INSUFFICIENT_HISTORY", "MISSING_INPUT", "STALE", "PROVIDER_ERROR", "INELIGIBLE", "ABSENT"]
PriceBasisName = Literal["RAW", "VENDOR_ADJUSTED", "RECONSTRUCTED_AS_KNOWN"]


# ---- manifest-bound generation artifacts (read, never trusted) -------------------------------
class CorporateAction(StrictModel):
    action_type: Literal["SPLIT", "BONUS"]
    ex_date: date
    ratio: str = Field(pattern=r"^[0-9]+(\.[0-9]+)?$")


class LegacyScore(StrictModel):
    score: float = Field(ge=0, le=100, allow_inf_nan=False)
    state: Literal["VALID", "MISSING", "INSUFFICIENT", "STALE", "ERROR"]
    raw_value: float | None = Field(default=None, allow_inf_nan=False)
    raw_unit: str | None = None


class ListingIdentity(StrictModel):
    issuer_id: str | None = None
    instrument_id: str | None = None


# Strict numbers: no bool, no NaN/inf, bounded so no later arithmetic can overflow. Business ranges (0-100) are
# checked by the P04 FactorEvidence validator so a semantically bad row degrades only the shadow panel.
Number = Annotated[StrictInt | StrictFloat, Field(ge=-1e12, le=1e12, allow_inf_nan=False)]


class CandidateRow(StrictModel):
    """Typed container for one P04 ``FactorEvidence.as_dict()`` row; semantic validation happens in P04."""
    scan_run_id: str = Field(min_length=1, max_length=128)
    listing_id: str = Field(min_length=1, max_length=128)
    method_id: Literal["candidate_coverage_v1"]
    factor_id: str = Field(min_length=1, max_length=64)
    state: Literal["VALID", "INSUFFICIENT_HISTORY", "MISSING_INPUT", "STALE", "PROVIDER_ERROR", "INELIGIBLE"]
    score: Number | None = None
    raw_value: Number | None = None
    normalized_value: Number | None = None
    lookback_sessions: Annotated[StrictInt, Field(ge=0, le=100_000)] | None = None
    input_digest: str | None = Field(default=None, max_length=64)
    available_at: str | None = Field(default=None, max_length=40)
    price_basis: str | None = Field(default=None, max_length=64)
    source_vintage: str | None = Field(default=None, max_length=128)
    cohort_digest: str | None = Field(default=None, max_length=64)
    rights_mode: Literal["SYNTHETIC_ONLY"] = "SYNTHETIC_ONLY"
    reason: str | None = Field(default=None, max_length=200)


class Evidence(StrictModel):
    schema_version: Literal["P09_EVIDENCE_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    chart_price_basis: PriceBasisName
    adjustment_vintage: str = Field(min_length=1, max_length=128)
    volume_unit: Literal["SHARES"]
    corporate_actions_known_through: date | None = None
    corporate_actions: dict[str, Annotated[list[CorporateAction], Field(max_length=100)]] = Field(default={}, max_length=20_000)
    legacy: dict[str, dict[str, LegacyScore]] = Field(default={}, max_length=20_000)
    candidate: dict[str, Annotated[list[CandidateRow], Field(max_length=10)]] = Field(default={}, max_length=20_000)
    identity: dict[str, ListingIdentity] = Field(default={}, max_length=20_000)


class BenchmarkBar(StrictModel):
    session_date: date
    close: float = Field(gt=0, allow_inf_nan=False, strict=True)


class BenchmarkSeries(StrictModel):
    schema_version: Literal["P09_BENCHMARK_SERIES_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    listing_or_index_id: Literal["NIFTY_500", "^NSEI"]
    source: Literal["SYNTHETIC_FIXTURE"]
    market: Literal["NSE"]
    currency: Literal["INR"]
    bars: list[BenchmarkBar]

    @model_validator(mode="after")
    def ordered(self):
        dates = [bar.session_date for bar in self.bars]
        if dates != sorted(set(dates)):
            raise ValueError("strictly increasing unique benchmark sessions required")
        return self


# ---- response models ------------------------------------------------------------------------
class Identity(StrictModel):
    listing_id: str
    ticker: str
    name: str | None
    raw_sector_label: str | None
    sector_id: str | None
    sector_name: str | None
    classification_version: str | None
    issuer_id: str | None
    instrument_id: str | None
    identity_state: Literal["FIXTURE_LINK", "UNRESOLVED"]


class LegacyFactor(StrictModel):
    state: FactorState
    score: float | None          # observed sub-score; null when the state is not VALID
    stand_in_score: float | None  # the neutral value the frozen legacy composite consumed instead
    raw_value: float | None
    raw_unit: str | None
    contribution: float | None
    counted_as: Literal["OBSERVED", "NEUTRAL_FALLBACK", "NOT_COUNTED"]


class CandidateFactor(StrictModel):
    state: CandidateState
    score: float | None
    raw_value: float | None
    normalized_value: float | None
    effective_weight: float | None
    contribution: float | None
    lookback_sessions: int | None
    price_basis: str | None
    source_vintage: str | None
    available_at: str | None
    input_digest: str | None
    cohort_digest: str | None
    reason: str | None


class FactorLine(StrictModel):
    factor_id: str
    label: str
    legacy_weight: float
    legacy: LegacyFactor
    candidate: CandidateFactor


class LegacyScoreTotal(StrictModel):
    method_id: Literal["legacy_v1"]
    status: Literal["AVAILABLE", "MISMATCH", "UNAVAILABLE"]
    reason: str | None
    published_composite: float | None
    recomputed_total: float | None
    contribution_sum: float | None
    residual: float | None
    reproduces_published: bool | None
    neutral_fallback_weight: float
    weights_sha256: str
    headline_contradictions: list[str]


class CandidateScoreTotal(StrictModel):
    method_id: Literal["candidate_coverage_v1"]
    status: Literal["SHADOW_DISABLED", "UNAVAILABLE", "INVALID_EVIDENCE"]
    reason: str | None
    policy_id: str | None
    policy_hash: str | None
    eligible: bool | None
    eligible_weight: float | None
    total_score: float | None
    unrounded_total: float | None
    rounding_residual: float | None
    missing_factors: list[str]
    quality_reasons: list[str]
    cohort_digest: str | None
    evidence_digest: str | None
    as_known_at: str | None
    published: Literal[False]


class RiskMetric(StrictModel):
    name: str
    value: float | None
    unit: str
    window: str
    benchmark_id: str | None
    observations: int = Field(ge=0)
    method: str
    status: Literal["AVAILABLE", "UNAVAILABLE"]
    reason: str | None
    detail: dict[str, Any]


class PriceBar(StrictModel):
    session_date: date
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    volume: float | None


class PriceSeries(StrictModel):
    state: Literal["AVAILABLE", "STALE", "UNAVAILABLE"]
    reason: str | None
    as_of_session_date: date
    last_bar_date: date | None
    last_price_matches_chart_close: bool | None
    price_basis: PriceBasisName | None
    adjustment_vintage: str | None
    price_unit: Literal["INR/share"]
    volume_unit: Literal["shares"]
    calendar_version: str | None
    bars: list[PriceBar]


class BenchmarkInfo(StrictModel):
    state: Literal["AVAILABLE", "UNAVAILABLE"]
    listing_or_index_id: str | None
    label: str
    basis: Literal["EXACT_INDEX", "INDEX_PROXY", "UNAVAILABLE"]
    reason: str | None


class RiskProfile(StrictModel):
    method_version: Literal["P09_RISK_V1"]
    status: Literal["AVAILABLE", "PARTIAL", "UNAVAILABLE"]
    price_basis: PriceBasisName | None
    benchmark: BenchmarkInfo
    metrics: list[RiskMetric]
    sector_exposure: dict[str, Any]
    caveats: list[str]


class Criterion(StrictModel):
    criterion_id: str
    label: str
    status: Literal["MET", "NOT_MET", "UNKNOWN"]
    evidence: str


class Invalidation(StrictModel):
    condition_id: str
    label: str
    status: Literal["TRIGGERED", "NOT_TRIGGERED", "UNKNOWN"]
    evidence: str


class Setup(StrictModel):
    rule_version: Literal["P09_SETUP_V1"]
    criteria: list[Criterion]
    invalidations: list[Invalidation]
    disclaimer: str


class BaselineRef(StrictModel):
    scan_run_id: str
    manifest_sha256: str
    session_date: date
    method_version: str


class FactorChange(StrictModel):
    factor_id: str
    before_state: str
    after_state: str
    before_score: float | None
    after_score: float | None
    change: float | None


class RuleTransition(StrictModel):
    criterion_id: str
    before: str
    after: str


class Transitions(StrictModel):
    state: Literal["AVAILABLE", "UNAVAILABLE"]
    reason: str | None
    baseline: BaselineRef | None
    comparable: bool
    method_changed: bool
    cohort: dict[str, Any]
    price_movement: dict[str, Any]
    rank_change: dict[str, Any]
    score_change: dict[str, Any]
    factor_changes: list[FactorChange]
    rule_transitions: list[RuleTransition]
    # Whether factors / rules were actually compared. An empty change list is only "no change" when AVAILABLE.
    factor_comparison: dict[str, Any]
    rule_comparison: dict[str, Any]
    notes: list[str]


class ContextTab(StrictModel):
    tab_id: str
    label: str
    state: Literal["NOT_CONNECTED"]
    available_after: str


class SourceRef(StrictModel):
    kind: str
    ref: str
    sha256: str | None


class EvidenceState(StrictModel):
    artifact: Literal["PRESENT", "NOT_EXPORTED_FOR_GENERATION"]
    listing_legacy_factors: Literal["PRESENT", "ABSENT"]
    listing_candidate_factors: Literal["PRESENT", "ABSENT", "INVALID"]
    messages: list[str]


class StockEvidence(StrictModel):
    evidence_version: Literal["P09_V1"]
    identity: Identity
    evidence_state: EvidenceState
    price_basis: PriceBasisName | None
    legacy_score: LegacyScoreTotal
    candidate_score: CandidateScoreTotal
    factors: list[FactorLine]
    price_series: PriceSeries
    risk: RiskProfile
    setup: Setup
    transitions: Transitions
    context_tabs: list[ContextTab]
    source_refs: list[SourceRef]
    warnings: list[str]


class StockEvidenceEnvelope(EnvelopeBase):
    data: StockEvidence


class AlignedPeriod(StrictModel):
    state: Literal["AVAILABLE", "UNAVAILABLE"]
    reason: str | None
    sessions_requested: int
    sessions: int
    start: date | None
    end: date | None
    calendar_version: str | None
    price_basis: PriceBasisName | None


class CompareListing(StrictModel):
    listing_id: str
    ticker: str
    name: str | None
    raw_sector_label: str | None
    sector_id: str | None
    sector_name: str | None


class MissingListing(StrictModel):
    listing_id: str
    reason: str


class CellValue(StrictModel):
    value: float | None
    status: Literal["AVAILABLE", "UNAVAILABLE"]
    reason: str | None


class CompareRow(StrictModel):
    metric_id: str
    label: str
    unit: str
    comparable: bool
    reason: str | None
    values: dict[str, CellValue]


class CompareSeries(StrictModel):
    index_base: float
    dates: list[date]
    values: dict[str, list[float]]
    benchmark_id: str | None
    benchmark_values: list[float] | None


class Comparison(StrictModel):
    comparison_version: Literal["P09_COMPARE_V1"]
    aligned_period: AlignedPeriod
    listings: list[CompareListing]
    missing: list[MissingListing]
    series: CompareSeries
    rows: list[CompareRow]
    sector_mix: Literal["SINGLE_SECTOR", "MIXED_SECTORS", "UNVERIFIED"]
    notes: list[str]


class ComparisonEnvelope(EnvelopeBase):
    data: Comparison


class ErrorDetail(StrictModel):
    schema_version: Literal["P05_V1"]
    code: str


class EvidenceError(StrictModel):
    detail: ErrorDetail
