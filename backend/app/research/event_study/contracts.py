"""P17 immutable event-study specification; dates are exchange-local, instants UTC."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Literal
from pydantic import Field, field_validator, model_validator
from app.serving.contracts import StrictModel
from app.research.archive_contracts import digest_json, iso_instant
from app.research.lab.contracts import ID, SplitPlan, Uncertainty, NegativeControl, ExperimentSpec

ENGINE_VERSION = "P17_EVENT_ENGINE_V1"
SPEC_VERSION = "P17_SPEC_V1"
CLAIMS = {"causal_effect_established": False, "incremental_information_demonstrated": False, "future_returns_predicted": False, "empirically_validated": False, "promoted_to_candidate_model": False}
LIMITATIONS = ["Synthetic fixtures demonstrate calculation and interfaces only; licensed historical research remains blocked (RB-P15-01).", "Chronological association does not establish causation. Event windows and issuers can be dependent.", "Abnormal returns are arithmetic sums of daily total-return residuals, not a tradable portfolio. No costs or taxes are deducted.", "Current evidence rights and withdrawals govern historical studies; missing sessions or benchmarks are never filled.", "Separate dissemination, publication, retrieval and first-known clocks must be documented; unknown dissemination without verified original public retrieval excludes the event; a conservative retrieval bound remains uncertain and cannot support inference.", "NEXT_OPEN measures prior-close to first-tradable-close, including the announcement overnight gap: this is descriptive price response, never an executable strategy return. NEXT_CLOSE anchors at the first-eligible close: every offset interval shifts one session, including negative offsets, so windows remain contiguous. Negative offsets are pre-execution, not necessarily pre-information."]
LIMITATIONS += [
    "Benchmark returns use RAW index price observations; no undeclared index distributions or total-return convention is inferred.",
    "Selection maximizes registered raw delta MSE; different horizons/methods define different targets and scales. Selection is not horizon-neutral predictive superiority.",
    "EXCLUDE uses confounders observed across the full event window. The resulting retrospective descriptive cohort is not a deployable decision-time performance estimate.",
    "An immutable lock conservatively reserves every pre-test calendar date, including gaps and price bases. Incompatible cross-study splits are refused, even when research has not run. Current exposure status supersedes the historical lock snapshot."
]
class EventStudyError(ValueError):
    def __init__(self, code: str, status: int = 422, detail: str | None = None):
        self.code, self.status, self.detail = code, status, detail
        super().__init__(code if detail is None else f"{code}: {detail}")
class EventCandidate(StrictModel):
    method: Literal["MARKET_ADJUSTED", "MARKET_MODEL", "SECTOR_ADJUSTED"]
    event_start: int = Field(default=-1, ge=-20, le=0)
    event_end: int = Field(default=1, ge=0, le=60)
class StudySpec(StrictModel):
    title: str = Field(min_length=3, max_length=120)
    hypothesis: str = Field(min_length=10, max_length=2000)
    research_family: str = Field(pattern=ID)
    archive_as_of: datetime
    cohort_as_of: datetime
    universe_id: str = Field(pattern=ID)
    benchmark_id: str = Field(pattern=ID)
    sector_benchmark_id: str | None = Field(default=None, pattern=ID)
    event_types: list[str] = Field(min_length=1, max_length=20)
    verification_states: list[Literal["VERIFIED", "UNVERIFIED_REPORT", "INFERENCE", "CONTESTED"]] = Field(default_factory=lambda: ["VERIFIED"], min_length=1, max_length=4)
    source_ids: list[str] = Field(default_factory=list, max_length=100)
    event_start: int = Field(default=-1, ge=-20, le=0)
    event_end: int = Field(default=5, ge=0, le=60)
    estimation_sessions: int = Field(default=60, ge=20, le=252)
    estimation_gap: int = Field(default=1, ge=1, le=60)
    minimum_estimation: int = Field(default=20, ge=3, le=252)
    convention: Literal["NEXT_OPEN", "NEXT_CLOSE"] = "NEXT_OPEN"
    confounder_policy: Literal["LABEL", "EXCLUDE"] = "LABEL"
    listing_exchange: Literal["NSE"] = "NSE"
    parameter_candidates: list[EventCandidate] = Field(default_factory=lambda: [EventCandidate(method="MARKET_ADJUSTED")], min_length=1, max_length=30)
    split_plan: SplitPlan
    uncertainty: Uncertainty = Field(default_factory=Uncertainty)
    negative_control: NegativeControl = Field(default_factory=NegativeControl)
    @field_validator("archive_as_of", "cohort_as_of")
    @classmethod
    def _aware(cls, value):
        return ExperimentSpec._aware(value).astimezone(timezone.utc)
    @field_validator("title", "hypothesis")
    @classmethod
    def _plain(cls, value):
        return ExperimentSpec._plain_text(value)
    @field_validator("event_types")
    @classmethod
    def _types(cls, value):
        from app.context.events import EventType
        if len(set(value)) != len(value) or any(x not in {t.value for t in EventType} for x in value):
            raise ValueError("unknown or duplicate event type")
        return value
    @field_validator("verification_states", "source_ids")
    @classmethod
    def _unique_ids(cls,value):
        import re
        if len(set(value))!=len(value) or any(not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}",v) for v in value):
            raise ValueError("invalid or duplicate cohort filter")
        return value
    @model_validator(mode="after")
    def _consistent(self):
        if self.cohort_as_of > self.archive_as_of or self.minimum_estimation > self.estimation_sessions:
            raise ValueError("inconsistent cutoffs or estimation length")
        if len({(c.method,c.event_start,c.event_end) for c in self.parameter_candidates}) != len(self.parameter_candidates):
            raise ValueError("duplicate candidates")
        return self

def canonical_spec(spec: StudySpec) -> dict:
    out = spec.model_dump(mode="json")
    out.update(archive_as_of=iso_instant(spec.archive_as_of), cohort_as_of=iso_instant(spec.cohort_as_of), spec_version=SPEC_VERSION)
    return out

def spec_hash(spec: StudySpec) -> str:
    return digest_json(canonical_spec(spec))


def coerce_spec(value) -> StudySpec:
    if isinstance(value, StudySpec):
        return value
    raw=dict(value)
    version=raw.pop("spec_version",SPEC_VERSION)
    if version!=SPEC_VERSION:
        raise EventStudyError("UNSUPPORTED_SPEC_VERSION")
    return StudySpec.model_validate(raw)


def diagnostic_window(spec: StudySpec) -> tuple[int,int]:
    """Conservative session envelope across every preregistered outcome definition.
    NEXT_CLOSE labels an interval ending one session after its offset date.
    """
    return (min([spec.event_start]+[c.event_start for c in spec.parameter_candidates]),
            max([spec.event_end]+[c.event_end for c in spec.parameter_candidates])+(1 if spec.convention=='NEXT_CLOSE' else 0))
