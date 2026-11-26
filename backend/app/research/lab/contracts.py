"""P16 vocabulary and typed specification. Every assumption that moves a number is a field of the preregistered specification (and therefore of its hash)."""
from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.research.archive_contracts import digest_json, iso_instant
from app.serving.contracts import StrictModel

LAB_API = "P16_V1"
ENGINE_VERSION = "P16_LAB_ENGINE_V1"
STATS_VERSION = "P16_STATS_V2_GAP_BATCH_T"
SPEC_VERSION = "P16_SPEC_V1"
TRADING_DAYS = 252
ID = r"^[A-Za-z0-9_.:-]{1,64}$"
MODES = ("FACTOR_RESEARCH", "PAPER_SIMULATION")
PRIMARY_METRICS = ("SHARPE", "TOTAL_RETURN", "EXCESS_TOTAL_RETURN", "MEAN_IC")
MAX_TRIALS = 200
MAX_FOLDS = 12
MAX_REBALANCES = 400
MAX_LISTINGS = 400
MAX_GRID_KEYS = 6
GRID_VALUE_LIMIT = 1e6
GRID_KEYS = ("top_n", "every_n_sessions", "holding_horizon_sessions")
CLAIMS = {"alpha_demonstrated": False, "future_returns_predicted": False, "survivorship_bias_free": False, "empirically_validated": False, "promoted_to_candidate_model": False}
LIMITATIONS = (
    "A study on a SYNTHETIC fixture demonstrates the code and the interface only. It says nothing about any market and is never evidence of alpha.",
    "Every run labelled SYNTHETIC_EXAMPLE uses invented prices, memberships and calendars. Real historical studies stay BLOCKED until a licensed point-in-time source exists (RB-P15-01).",
    "Fill prices are assumptions (a bar's open or close plus configurable slippage), not observed executions; cost parameters are user assumptions, not a verified fee schedule.",
    "Forward-return labels over a horizon longer than the rebalance step overlap, so neighbouring observations are not independent. Mean inference uses separated batch means with gaps under a stationary short-memory assumption, and requires eight batches. Nonlinear bootstrap intervals are suppressed as uncalibrated.",
    "Selecting the best of many configurations inflates its apparent performance. The number of configurations tried is disclosed, p-values are Holm- and Benjamini-Yekutieli-adjusted; White's bootstrap Reality Check is exploratory with its inferential p-value suppressed; none removes selection bias entirely.",
    "The held-out test window is evaluated at most once. A failed or disappointing test cannot be re-tuned inside the same experiment.",
    "Fills use the fill session's full-day volume for the participation cap and size positions at the fill reference price against the prior close's equity (a market-on-open/close style assumption); neither is observable at decision time.",
    "A long-short spread is a diagnostic of ordering only: it ignores borrowing, shorting restrictions and costs and is not a tradable portfolio.",
    "No candidate model is promoted automatically; the frozen legacy_v1 composite is never altered by this laboratory.",
)


class LabError(ValueError):
    def __init__(self, code: str, status: int = 422, detail: str | None = None):
        super().__init__(code if detail is None else f"{code}: {detail}")
        self.code, self.status, self.detail = code, status, detail


class CostModel(StrictModel):
    """User-supplied assumptions. Nothing here is an official Indian fee schedule; ``schedule_label`` says what the numbers are and ``verified_source`` records who asserted them."""
    schedule_label: str = Field(min_length=1, max_length=80)
    verified_source: str | None = Field(default=None, max_length=300)
    verified_as_of: date | None = None
    brokerage_bps: float = Field(ge=0, le=500)
    brokerage_min_per_order: float = Field(default=0.0, ge=0, le=100000)
    brokerage_flat_per_order: float = Field(default=0.0, ge=0, le=100000)
    exchange_txn_bps: float = Field(default=0.0, ge=0, le=500)
    stt_buy_bps: float = Field(default=0.0, ge=0, le=500)
    stt_sell_bps: float = Field(default=0.0, ge=0, le=500)
    stamp_buy_bps: float = Field(default=0.0, ge=0, le=500)
    gst_pct_on_fees: float = Field(default=0.0, ge=0, le=100)
    slippage_bps: float = Field(ge=0, le=2000)
    impact_bps_at_full_participation: float = Field(default=0.0, ge=0, le=5000)
    capital_gains_tax_pct: float = Field(default=0.0, ge=0, le=100)
    dividend_tax_pct: float = Field(default=0.0, ge=0, le=100)

    @model_validator(mode="after")
    def _verification_is_complete(self):
        if (self.verified_source is None) != (self.verified_as_of is None):
            raise ValueError("a verification claim needs both its source and its date")
        return self

    @property
    def status(self) -> str:
        return "USER_ASSERTED_VERIFIED" if self.verified_source else "UNVERIFIED_ASSUMPTION"


class ExecutionRule(StrictModel):
    convention: Literal["NEXT_OPEN_TO_NEXT_OPEN", "NEXT_CLOSE_TO_NEXT_CLOSE"]
    signal_cutoff_minutes_after_close: int = Field(default=60, ge=0, le=600)
    max_participation: float = Field(default=0.05, gt=0, le=1)
    delisting_recovery_fraction: float = Field(default=0.0, ge=0, le=1)
    initial_capital: float = Field(default=1_000_000.0, gt=0, le=1e12)
    risk_free_annual: float = Field(default=0.0, ge=-0.05, le=0.5)


class RebalanceRule(StrictModel):
    start_date: date
    end_date: date
    every_n_sessions: int = Field(ge=1, le=252)
    holding_horizon_sessions: int = Field(ge=1, le=252)

    @model_validator(mode="after")
    def _ordered(self):
        if self.end_date <= self.start_date:
            raise ValueError("end_date must follow start_date")
        return self


class SplitPlan(StrictModel):
    mode: Literal["ROLLING", "EXPANDING"]
    train_sessions: int = Field(ge=10, le=2000)
    validation_sessions: int = Field(ge=5, le=1000)
    step_sessions: int = Field(ge=1, le=1000)
    embargo_sessions: int = Field(default=0, ge=0, le=60)
    test_sessions: int = Field(ge=10, le=2000)


class Eligibility(StrictModel):
    min_avg_traded_value: float | None = Field(default=None, ge=0, le=1e15, allow_inf_nan=False)
    liquidity_lookback_sessions: int = Field(default=20, ge=1, le=120)
    exclude_listing_ids: list[str] = Field(default_factory=list, max_length=200)
    include_listing_ids: list[str] | None = Field(default=None, max_length=400)


class Uncertainty(StrictModel):
    method: Literal["GAP_BATCH_STUDENT_T"] = "GAP_BATCH_STUDENT_T"
    domain: Literal["UNVERIFIED", "SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS"] = "UNVERIFIED"
    level: float = Field(default=0.95, ge=0.8, le=0.99)
    resamples: int = Field(default=500, ge=100, le=5000)
    seed: int = Field(default=20261102, ge=0, le=2**31 - 1)


class NegativeControl(StrictModel):
    draws: int = Field(default=20, ge=0, le=200)
    seed: int = Field(default=1729, ge=0, le=2**31 - 1)


class ExperimentSpec(StrictModel):
    """A preregistered hypothesis. Registered specifications are immutable; anything that changes a number changes the hash and is therefore a different experiment."""
    title: str = Field(min_length=3, max_length=120)
    hypothesis: str = Field(min_length=10, max_length=2000)
    null_hypothesis: str = Field(min_length=10, max_length=2000)
    research_family: str = Field(pattern=ID)
    mode: Literal["FACTOR_RESEARCH", "PAPER_SIMULATION"]
    primary_metric: Literal["SHARPE", "TOTAL_RETURN", "EXCESS_TOTAL_RETURN", "MEAN_IC"]
    target: Literal["FORWARD_SPLIT_ADJUSTED_PRICE_RETURN", "PORTFOLIO_NET_EQUITY"]
    hit_target: Literal["POSITIVE_RETURN", "BEATS_BENCHMARK"]
    universe_id: str = Field(pattern=ID)
    archive_as_of: datetime
    benchmark_id: str = Field(pattern=ID)
    signal: dict[str, Any]
    saved_method_id: str | None = Field(default=None, pattern=ID)
    eligibility: Eligibility = Field(default_factory=Eligibility)
    parameter_grid: dict[str, list[float | int]]
    execution: ExecutionRule
    cost_model: CostModel
    rebalance: RebalanceRule
    split_plan: SplitPlan
    uncertainty: Uncertainty = Field(default_factory=Uncertainty)
    negative_control: NegativeControl = Field(default_factory=NegativeControl)

    @field_validator("archive_as_of")
    @classmethod
    def _aware(cls, value: datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("archive_as_of must be timezone-aware")
        try:
            utc = value.astimezone(timezone.utc)
        except (OverflowError, ValueError) as exc:
            raise ValueError("archive_as_of out of range") from exc
        if not datetime(1990, 1, 1, tzinfo=timezone.utc) <= utc <= datetime(2100, 1, 1, tzinfo=timezone.utc):
            raise ValueError("archive_as_of out of range")
        return value

    @field_validator("title", "hypothesis", "null_hypothesis")
    @classmethod
    def _plain_text(cls, value: str):
        value = unicodedata.normalize("NFC", value)
        if any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Cn") and c != "\n" for c in value):
            raise ValueError("control, format (bidirectional) and unassigned characters are not allowed")
        return value

    @model_validator(mode="after")
    def _consistent(self):
        if (self.primary_metric == "MEAN_IC") != (self.mode == "FACTOR_RESEARCH"):
            raise ValueError("MEAN_IC is the primary metric of factor research only; a paper simulation uses SHARPE, TOTAL_RETURN or EXCESS_TOTAL_RETURN")
        if (self.target == "FORWARD_SPLIT_ADJUSTED_PRICE_RETURN") != (self.mode == "FACTOR_RESEARCH"):
            raise ValueError("target does not match the mode")
        if not self.parameter_grid or "top_n" not in self.parameter_grid or len(self.parameter_grid) > MAX_GRID_KEYS:
            raise ValueError(f"parameter_grid needs top_n and at most {MAX_GRID_KEYS} keys")
        size = 1
        for name, values in self.parameter_grid.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", name) or not 1 <= len(values) <= 50 or len(set(values)) != len(values):
                raise ValueError("parameter_grid entry")
            if any(isinstance(v, bool) or not math.isfinite(v) or abs(v) > GRID_VALUE_LIMIT for v in values):
                raise ValueError("parameter_grid values must be finite numbers within +-1e6")
            if name in GRID_KEYS and any(v != int(v) for v in values):
                raise ValueError(f"{name} takes whole numbers")
            size *= len(values)
        if self.mode == "PAPER_SIMULATION" and "holding_horizon_sessions" in self.parameter_grid:
            raise ValueError("holding_horizon_sessions is a label horizon of factor research; a paper simulation holds until the next rebalance")
        if size > MAX_TRIALS:
            raise ValueError(f"more than {MAX_TRIALS} configurations")
        return self


def canonical_spec(spec: ExperimentSpec) -> dict:
    data = spec.model_dump(mode="json")
    data["archive_as_of"] = iso_instant(spec.archive_as_of)
    data["spec_version"] = SPEC_VERSION
    return data


def spec_hash(spec: ExperimentSpec) -> str:
    return digest_json(canonical_spec(spec))


def decimal_str(value: Decimal) -> str:
    return format(value, "f")


def finite(value: Any) -> float | None:
    import math
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None
