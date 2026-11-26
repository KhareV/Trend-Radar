"""P18 immutable candidate-research specification. Every assumption that moves a number is a field of the preregistered specification and therefore of its hash.

P18 evaluates a FEW interpretable factor/regime candidates against simple deterministic baselines. It never changes ``legacy_v1`` and never promotes a candidate:
the strongest outcome of this phase is ``UNVERIFIED_SHADOW_ONLY`` (eligible for shadow monitoring in an experimental namespace, inference withheld, promotion blocked).
"""
from __future__ import annotations

import unicodedata
from datetime import date, datetime, timezone
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from app.research.archive_contracts import digest_json, iso_instant
from app.research.cohorts import FACTORS
from app.research.lab.contracts import ID, ExperimentSpec, NegativeControl, SplitPlan, Uncertainty
from app.serving.contracts import StrictModel

API = "P18_V1"
ENGINE_VERSION = "P18_CANDIDATE_ENGINE_V1"
SPEC_VERSION = "P18_SPEC_V1"
DIAGNOSTICS_VERSION = "P18_DIAGNOSTICS_V1"
MODELS_VERSION = "P18_MODELS_V1"
REGIME_VERSION = "P18_VOL_REGIME_V1"
NORMALIZATION_VERSION = "P18_ROBUST_CLIP_V1"
FAMILY_PREFIX = "p18:"
MAX_CANDIDATES = 6
MAX_TRIALS = 24
MAX_MODELS = 200
OPTIONAL = ("EVENT_CONDITIONED", "RELATIONSHIP_CONDITIONED")
METHODS = ("SECTOR_REL_ROBUST_Z", "RIDGE_RANK", "REGIME_RIDGE", "RIDGE_RANK_EVENT")
STATES = ("NOT_EVALUATED", "REJECTED", "BLOCKED", "UNVERIFIED_SHADOW_ONLY")
CLAIMS = {"production_score_changed": False, "candidate_promoted": False, "predictive_value_demonstrated": False, "empirically_validated": False, "causal_effect_established": False,
          "calibrated_probabilities": False, "executable_profitability_demonstrated": False, "inference_verified": False, "baseline_superiority_demonstrated": False}
PROMOTION = {"status": "BLOCKED", "reasons": ["OWNER_APPROVAL_REQUIRED", "EMPIRICAL_VALIDATION_ON_LICENSED_HISTORY_REQUIRED", "LICENSING_REVIEW_REQUIRED", "BUSINESS_AND_REGULATORY_REVIEW_REQUIRED"]}
LIMITATIONS = (
    "Default observation_domain UNVERIFIED blocks model admission regardless of pooled IC. A sample cannot prove its directional regime persists. Random sign-switching worlds are outside CONTROLLED_SYNTHETIC_STABLE_DIRECTION, a preregistered generator assumption used only to demonstrate synthetic observation mechanics, never statistical validation.",
    "Fixed chronological direction and adverse-volatility checks are conservative vetoes, not calibrated hypothesis tests. Point-estimate margins do not establish baseline superiority or predictive skill. Missing factor-distribution drift evidence blocks admission.",
    "Candidates are evaluated on SYNTHETIC fixtures only. A result here demonstrates code and interface behaviour and says nothing about any market (RB-P15-01: no licensed point-in-time history).",
    "The production ranking `legacy_v1` is frozen and is never altered, blended or replaced by a candidate. Candidate scores live in a separate experimental namespace.",
    "Rank information coefficient, rank stability, top-fraction spread, turnover and a gross-minus-assumed-cost spread are DIFFERENT quantities: none is a calibrated probability, a classification accuracy or an executable portfolio return.",
    "Inference is UNVERIFIED: forward labels overlap and cross-sections are dependent, so no p-value or confidence interval is asserted. Negative-control and selection-null comparisons are preregistered necessary conditions, not significance tests.",
    "Every attempted candidate and hyperparameter configuration is recorded and counted; the best validation score is NOT the evidence. The selection prefilter charges the whole trial family against a within-date, within-sector label-permutation null; it ignores serial dependence and only decides which candidate may spend the locked test.",
    "The gating time-shifted-label control pairs scores with labels from other dates at least as far away as the score persistence length, so a persistent listing-level association is part of the null. When the sample cannot supply enough such shifts the control is UNDERPOWERED and the candidate is BLOCKED, never adopted. It is a preregistered necessary condition, not a theorem.",
    "A passing candidate is at most UNVERIFIED_SHADOW_ONLY. Promotion into any ranking stays BLOCKED until separate owner approval, licensed empirical validation and business/regulatory review.",
)


class CandidateError(ValueError):
    def __init__(self, code: str, status: int = 422, detail: str | None = None):
        self.code, self.status, self.detail = code, status, detail
        super().__init__(code if detail is None else f"{code}: {detail}")


class TargetSpec(StrictModel):
    """The precisely defined supervised target: the cross-sectional percentile rank of the split-adjusted forward PRICE return over ``horizon_sessions`` (dividends and costs excluded)."""
    kind: Literal["FORWARD_SPLIT_ADJUSTED_PRICE_RETURN_RANK"] = "FORWARD_SPLIT_ADJUSTED_PRICE_RETURN_RANK"
    horizon_sessions: int = Field(ge=1, le=60)
    entry: Literal["NEXT_OPEN", "NEXT_CLOSE"] = "NEXT_OPEN"
    signal_cutoff_minutes_after_close: int = Field(default=60, ge=0, le=600)


class CohortSpec(StrictModel):
    sector_policy: Literal["SECTOR_RELATIVE", "CROSS_SECTION_ONLY"]
    min_cohort_size: int = Field(default=8, ge=3, le=200)
    listing_exchange: Literal["NSE"] = "NSE"
    currency: Literal["INR"] = "INR"
    min_avg_traded_value: float | None = Field(default=None, ge=0, le=1e15, allow_inf_nan=False)
    liquidity_lookback_sessions: int = Field(default=20, ge=1, le=120)


class RebalanceSpec(StrictModel):
    start_date: date
    end_date: date
    every_n_sessions: int = Field(ge=1, le=60)

    @model_validator(mode="after")
    def _ordered(self):
        if self.end_date <= self.start_date:
            raise ValueError("end_date must follow start_date")
        return self


class FeatureSpec(StrictModel):
    names: list[str] = Field(min_length=1, max_length=len(FACTORS))
    clip_c: float = Field(default=3.0, ge=1.0, le=6.0, allow_inf_nan=False)
    missing_policy: Literal["DROP_ROW", "TRAIN_MEDIAN_PLUS_INDICATOR"] = "DROP_ROW"
    max_pairwise_abs_corr: float = Field(default=0.95, gt=0.5, le=1.0)

    @field_validator("names")
    @classmethod
    def _known(cls, value):
        if len(set(value)) != len(value) or any(v not in FACTORS for v in value):
            raise ValueError("unknown or duplicate factor name")
        return value


class CandidateDef(StrictModel):
    candidate_id: str = Field(pattern=ID)
    method: Literal["SECTOR_REL_ROBUST_Z", "RIDGE_RANK", "REGIME_RIDGE", "RIDGE_RANK_EVENT"]
    ridge_alphas: list[float] = Field(default_factory=list, max_length=6)
    vol_lookbacks: list[int] = Field(default_factory=list, max_length=3)
    event_lookback_sessions: int | None = Field(default=None, ge=1, le=60)

    @model_validator(mode="after")
    def _consistent(self):
        ridge = self.method != "SECTOR_REL_ROBUST_Z"
        if ridge and not self.ridge_alphas:
            raise ValueError("a ridge candidate needs ridge_alphas")
        if not ridge and self.ridge_alphas:
            raise ValueError("SECTOR_REL_ROBUST_Z has no fitted hyperparameter")
        if any(not 1e-3 <= a <= 1e3 for a in self.ridge_alphas) or len(set(self.ridge_alphas)) != len(self.ridge_alphas):
            raise ValueError("ridge_alphas must be distinct values in [1e-3, 1e3]")
        if (self.method == "REGIME_RIDGE") != bool(self.vol_lookbacks):
            raise ValueError("vol_lookbacks belong to REGIME_RIDGE only and are required there")
        if any(not 5 <= v <= 120 for v in self.vol_lookbacks) or len(set(self.vol_lookbacks)) != len(self.vol_lookbacks):
            raise ValueError("vol_lookbacks must be distinct values in [5, 120]")
        if (self.method == "RIDGE_RANK_EVENT") != (self.event_lookback_sessions is not None):
            raise ValueError("event_lookback_sessions belongs to RIDGE_RANK_EVENT only and is required there")
        return self

    def trial_count(self) -> int:
        if self.method == "SECTOR_REL_ROBUST_Z":
            return 1
        return len(self.ridge_alphas) * max(1, len(self.vol_lookbacks))


class BaselineSpec(StrictModel):
    deterministic: Literal["EQUAL_WEIGHT_SECTOR_REL_RANK"] = "EQUAL_WEIGHT_SECTOR_REL_RANK"
    legacy: Literal["LEGACY_V1_SAVED", "NONE"] = "LEGACY_V1_SAVED"
    saved_method_id: str = Field(default="legacy_v1", pattern=ID)


class AdoptionRule(StrictModel):
    """Registered BEFORE any fitting. Failing any clause REJECTS the candidate; an unavailable comparator or inadequate sample BLOCKS it."""
    min_test_dates: int = Field(default=24, ge=6, le=500)
    min_median_cohort: int = Field(default=8, ge=5, le=400)
    min_ic_margin: float = Field(default=0.02, ge=0.0, le=0.5, allow_inf_nan=False)
    control_quantile: float = Field(default=0.95, ge=0.8, le=0.999, allow_inf_nan=False)
    selection_null_quantile: float = Field(default=0.95, ge=0.8, le=0.999, allow_inf_nan=False)
    top_fraction: float = Field(default=0.2, gt=0.0, le=0.5, allow_inf_nan=False)
    max_mean_turnover: float = Field(default=0.8, ge=0.0, le=1.0, allow_inf_nan=False)
    cost_bps_per_unit_turnover: float = Field(default=20.0, ge=0.0, le=500.0, allow_inf_nan=False)
    require_legacy_comparison: bool = True
    directional_policy: Literal["P18_DIRECTIONAL_V2"] = "P18_DIRECTIONAL_V2"
    observation_domain: Literal["UNVERIFIED", "CONTROLLED_SYNTHETIC_STABLE_DIRECTION"] = "UNVERIFIED"


class DriftLimits(StrictModel):
    min_coverage: float = Field(default=0.7, ge=0.0, le=1.0, allow_inf_nan=False)
    max_missing_rate_delta: float = Field(default=0.15, ge=0.0, le=1.0, allow_inf_nan=False)
    max_factor_psi: float = Field(default=0.25, ge=0.0, le=5.0, allow_inf_nan=False)
    max_cohort_size_ratio_delta: float = Field(default=0.5, ge=0.0, le=5.0, allow_inf_nan=False)
    min_rank_agreement: float = Field(default=-1.0, ge=-1.0, le=1.0, allow_inf_nan=False)
    max_turnover_delta: float = Field(default=0.4, ge=0.0, le=1.0, allow_inf_nan=False)
    max_regime_vol_shift: float = Field(default=4.0, ge=0.0, le=50.0, allow_inf_nan=False)
    recovery_runs: int = Field(default=2, ge=1, le=10)


class SensitivitySpec(StrictModel):
    horizons: list[int] = Field(default_factory=list, max_length=3)
    weight_draws: int = Field(default=20, ge=0, le=100)
    clip_cs: list[Annotated[float, Field(ge=1.0, le=6.0, allow_inf_nan=False)]] = Field(default_factory=lambda: [2.0, 3.0, 5.0], max_length=4)
    seed: int = Field(default=20261104, ge=0, le=2**31 - 1)

    @field_validator("horizons")
    @classmethod
    def _horizons(cls, value):
        if len(set(value)) != len(value) or any(not 1 <= v <= 60 for v in value):
            raise ValueError("horizons must be distinct values in [1, 60]")
        return value


class CandidateUncertainty(Uncertainty):
    """P18 inference is always UNVERIFIED; the inherited synthetic-domain assertion is refused."""

    @model_validator(mode="after")
    def _unverified(self):
        if self.domain != "UNVERIFIED":
            raise ValueError("P18 inference is UNVERIFIED; no statistical domain may be asserted")
        return self


class CandidateControl(NegativeControl):
    draws: int = Field(default=40, ge=20, le=200)


class CandidateSpec(StrictModel):
    title: str = Field(min_length=3, max_length=120)
    hypothesis: str = Field(min_length=10, max_length=2000)
    null_hypothesis: str = Field(min_length=10, max_length=2000)
    research_family: str = Field(pattern=ID)
    archive_as_of: datetime
    universe_id: str = Field(pattern=ID)
    benchmark_id: str = Field(pattern=ID)
    target: TargetSpec
    cohort: CohortSpec
    rebalance: RebalanceSpec
    features: FeatureSpec
    candidates: list[CandidateDef] = Field(min_length=1, max_length=MAX_CANDIDATES)
    search_budget: int = Field(default=12, ge=1, le=MAX_TRIALS)
    baseline: BaselineSpec = Field(default_factory=BaselineSpec)
    adoption: AdoptionRule = Field(default_factory=AdoptionRule)
    drift_limits: DriftLimits = Field(default_factory=DriftLimits)
    sensitivity: SensitivitySpec = Field(default_factory=SensitivitySpec)
    optional_capabilities: list[Literal["EVENT_CONDITIONED", "RELATIONSHIP_CONDITIONED"]] = Field(default_factory=list, max_length=2)
    split_plan: SplitPlan
    uncertainty: CandidateUncertainty = Field(default_factory=CandidateUncertainty)
    negative_control: CandidateControl = Field(default_factory=CandidateControl)

    @field_validator("archive_as_of")
    @classmethod
    def _aware(cls, value):
        return ExperimentSpec._aware(value).astimezone(timezone.utc)

    @field_validator("title", "hypothesis", "null_hypothesis")
    @classmethod
    def _plain(cls, value):
        return ExperimentSpec._plain_text(value)

    @model_validator(mode="after")
    def _consistent(self):
        ids = [c.candidate_id for c in self.candidates]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate candidate_id")
        total = sum(c.trial_count() for c in self.candidates)
        if total > self.search_budget:
            raise ValueError(f"{total} configurations exceed the registered search_budget of {self.search_budget}")
        if len(set(self.optional_capabilities)) != len(self.optional_capabilities):
            raise ValueError("duplicate optional capability")
        needs_event = any(c.method == "RIDGE_RANK_EVENT" for c in self.candidates)
        if needs_event != ("EVENT_CONDITIONED" in self.optional_capabilities):
            raise ValueError("RIDGE_RANK_EVENT requires (and is required by) the EVENT_CONDITIONED capability declaration")
        if self.baseline.legacy == "NONE" and self.adoption.require_legacy_comparison:
            raise ValueError("require_legacy_comparison needs baseline.legacy = LEGACY_V1_SAVED")
        if self.target.horizon_sessions > 60 or any(h == self.target.horizon_sessions for h in self.sensitivity.horizons):
            raise ValueError("sensitivity horizons must differ from the primary horizon")
        return self


def canonical_spec(spec: CandidateSpec) -> dict:
    out = spec.model_dump(mode="json")
    out.update(archive_as_of=iso_instant(spec.archive_as_of), spec_version=SPEC_VERSION)
    return out


def spec_hash(spec: CandidateSpec) -> str:
    return digest_json(canonical_spec(spec))


def coerce_spec(value) -> CandidateSpec:
    if isinstance(value, CandidateSpec):
        return value
    raw = dict(value)
    if raw.pop("spec_version", SPEC_VERSION) != SPEC_VERSION:
        raise CandidateError("UNSUPPORTED_SPEC_VERSION")
    return CandidateSpec.model_validate(raw)


def enumerate_trials(spec: CandidateSpec) -> list[dict]:
    """Every (candidate, hyperparameter) configuration, in a deterministic order, with a content-addressed trial id."""
    out = []
    for c in spec.candidates:
        if c.method == "SECTOR_REL_ROBUST_Z":
            grid = [{}]
        else:
            grid = [{"alpha": a, **({"vol_lookback": v} if c.method == "REGIME_RIDGE" else {})} for a in c.ridge_alphas for v in (c.vol_lookbacks or [None])]
            grid = [{k: v for k, v in g.items() if v is not None} for g in grid]
        for g in grid:
            body = {"candidate_id": c.candidate_id, "method": c.method, "params": g, **({"event_lookback_sessions": c.event_lookback_sessions} if c.event_lookback_sessions else {})}
            out.append({"trial_id": "t_" + digest_json(body)[:16], **body})
    return out
