"""P11 typed read-only API contracts. Values are decimal STRINGS (exact); every fact names its unit, scope, period, vintage and evidence."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field

from app.serving.contracts import StrictModel

API = "P11_V1"


class Evidence(StrictModel):
    document_id: str
    source_id: str
    source_item_id: str
    document_revision: int
    document_hash: str
    span_start: int
    span_end: int
    span_digest: str
    passage: str = Field(max_length=700)


class FactRevisionView(StrictModel):
    revision_id: str
    fact_id: str
    revision_no: int
    issuer_id: str
    concept: str
    concept_label: str
    taxonomy_version: str
    period_start: date
    period_end: date
    period_type: Literal["QUARTER", "HALF_YEAR", "NINE_MONTHS", "ANNUAL", "POINT"]
    consolidation: Literal["CONSOLIDATED", "STANDALONE"]
    sector_class: str
    currency: str | None
    scale: str | None
    value_state: Literal["REPORTED", "NOT_REPORTED", "NOT_APPLICABLE", "DERIVED"]
    value_reported: str | None
    value_base: str | None
    raw_label: str | None
    audit_status: Literal["AUDITED", "UNAUDITED", "LIMITED_REVIEW", "NOT_STATED"]
    derivation: Literal["REPORTED", "DERIVED"]
    derivation_inputs: list[list[str]]
    first_known_at: datetime
    filing_published_at: datetime | None
    pit_eligible: bool
    supersedes_revision_id: str | None
    latest_known: bool
    withdrawn_at: datetime | None = None
    evidence: Evidence


class FactsEnvelope(StrictModel):
    schema_version: Literal["P11_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    as_known_at: datetime
    generated_at: datetime
    taxonomy_version: str
    total: int
    withheld: int
    next_cursor: str | None = None
    facts: list[FactRevisionView]


class HistoryEnvelope(StrictModel):
    schema_version: Literal["P11_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    fact_id: str
    as_known_at: datetime
    generated_at: datetime
    withheld: int
    revisions: list[FactRevisionView]


class EntityLinkView(StrictModel):
    mention: str
    status: Literal["RESOLVED", "AMBIGUOUS", "UNLINKED", "CONFLICTED"]
    issuer_id: str | None
    instrument_ids: list[str]
    listing_ids: list[str]
    basis: str
    valid_at: datetime
    candidates: list[str]
    role: str


class ClaimView(StrictModel):
    claim_id: str
    event_id: str | None
    subject: str
    relation: str
    object: str | None
    unit: str | None
    time_window: str | None
    verification_state: Literal["CONFIRMED_FILING_FACT", "UNVERIFIED_REPORT", "INFERENCE", "CONTESTED", "WITHDRAWN"]
    status: Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]
    supersedes_claim_id: str | None
    contradicted_by: list[str]
    corroborated_by: list[str]
    first_known_at: datetime
    extraction_method: str
    evidence: Evidence


class ClusterView(StrictModel):
    cluster_id: str
    size: int
    primary_event_id: str
    contested: bool


class EventView(StrictModel):
    event_id: str
    event_type: str
    taxonomy_version: str
    status: Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]
    issuer_ids: list[str]
    occurred_date: date | None
    effective_date: date | None
    published_at: datetime | None
    disseminated_at: datetime | None
    retrieved_at: datetime
    first_seen_at: datetime
    available_at: datetime
    time_state: Literal["CLEAR", "AMBIGUOUS"]
    time_flags: list[str]
    pit_eligible: bool
    document_id: str
    source_id: str
    source_authority: int
    revision_no: int
    supersedes_event_id: str | None
    cluster: ClusterView
    entities: list[EntityLinkView]
    claims: list[ClaimView]


class EventsEnvelope(StrictModel):
    schema_version: Literal["P11_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    as_of: datetime
    generated_at: datetime
    taxonomy_version: str
    total: int
    withheld: int
    cluster_total: int
    issuer_event_counts: dict[str, int]
    next_cursor: str | None = None
    events: list[EventView]


class EventDetailEnvelope(StrictModel):
    schema_version: Literal["P11_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    generated_at: datetime
    event: EventView
    cluster_members: list[str]


class ErrorDetail(StrictModel):
    schema_version: Literal["P11_V1"]
    code: str


class KnowledgeError(StrictModel):
    detail: ErrorDetail


class RatioInput(StrictModel):
    concept: str
    revision_id: str
    period_type: str
    value_base: str


class RatioView(StrictModel):
    ratio_id: Literal["debt_to_equity", "roe", "roce"]
    label: str
    definition: str
    value: str | None
    reason: str | None
    inputs: list[RatioInput]


class RatiosEnvelope(StrictModel):
    schema_version: Literal["P11_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    issuer_id: str
    period_end: date
    consolidation: Literal["CONSOLIDATED", "STANDALONE"]
    sector_class: str
    as_known_at: datetime
    generated_at: datetime
    balance_identity: Literal["HOLDS", "VIOLATED", "UNSUPPORTED"]
    ratios: list[RatioView]
