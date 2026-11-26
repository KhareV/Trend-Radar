"""P12 exact decimal research values; P11 evidence and P09 generations remain canonical."""
from datetime import date, datetime
from typing import Literal
from pydantic import model_validator
from app.serving.contracts import StrictModel
from app.finance.contracts import FactRevisionView, EventView
from app.analytics.evidence_contracts import StockEvidenceEnvelope

API = "P12_V1"

class Metric(StrictModel):
    metric_id: str
    state: Literal["AVAILABLE", "UNAVAILABLE", "NOT_MEANINGFUL", "NOT_APPLICABLE"]
    value: str | None
    reason: str | None
    unit: Literal["fraction", "multiple"]
    definition: str
    method_version: Literal["P12_METRICS_V1"] = "P12_METRICS_V1"
    period_start: date
    period_end: date
    period_type: str
    consolidation: str
    input_revision_ids: list[str]
    @model_validator(mode="after")
    def valid_state(self):
        if (self.state == "AVAILABLE") != (self.value is not None and self.reason is None):
            raise ValueError("available metric requires value and no reason")
        if self.state != "AVAILABLE" and (self.value is not None or not self.reason):
            raise ValueError("unavailable metric requires reason and null value")
        return self

class Coverage(StrictModel):
    state: Literal["AVAILABLE", "PARTIAL", "UNAVAILABLE", "NOT_CONNECTED"]
    visible: int
    withheld: int
    truncated: bool
    reason: str | None

class ResearchItem(StrictModel):
    kind: Literal["TECHNICAL_OBSERVATION", "VERIFIED_EVENT", "UNVERIFIED_CLAIM", "COUNTEREVIDENCE"]
    description: str
    source_refs: list[str]
    available_at: datetime
    verification_state: str
    quant_method_id: str | None

class ResearchEnvelope(StrictModel):
    schema_version: Literal["P12_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    issuer_id: str
    listing_id: str
    instrument_id: str
    as_known_at: datetime
    generated_at: datetime
    consolidation: Literal["STANDALONE", "CONSOLIDATED"]
    technical: StockEvidenceEnvelope
    facts: list[FactRevisionView]
    events: list[EventView]
    source_links: dict[str, str | None]
    derived_metrics: list[Metric]
    why_now: list[ResearchItem]
    supporting: list[ResearchItem]
    contradicting: list[ResearchItem]
    coverage: dict[str, Coverage]
    limitations: list[str]

class ErrorDetail(StrictModel):
    schema_version: Literal["P12_V1"]
    code: str

class ResearchError(StrictModel):
    detail: ErrorDetail
