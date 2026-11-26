"""P10 typed, read-only API contracts. No document body is ever part of a response: only authorised metadata and a short excerpt."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field

from app.serving.contracts import StrictModel

API = "P10_V1"
Mode = Literal["DISABLED", "UNCONFIGURED", "RIGHTS_BLOCKED", "SYNTHETIC_ONLY"]
SourceTypeName = Literal["CORPORATE_FILING", "FINANCIAL_STATEMENT", "OWNERSHIP_GOVERNANCE", "OFFICIAL_MACRO", "LICENSED_NEWS"]


class RightsRow(StrictModel):
    operation: str
    asset_field: str
    allowed: bool
    reason: str
    rights_id: str | None = None
    agreement_ref: str | None = None


class AttemptView(StrictModel):
    status: str
    mode: str
    started_at: datetime
    finished_at: datetime | None = None
    error_class: str | None = None
    pages: int
    processed: int
    ingested: int
    unchanged: int
    duplicates: int
    superseded: int
    quarantined: int
    skipped_rights: int


class Coverage(StrictModel):
    documents: dict[str, int]                 # by lifecycle state
    withheld_tombstones: int
    quarantined: int
    quarantine_reasons: dict[str, int]
    unresolved_issuer: int
    earliest_published_at: datetime | None = None
    latest_published_at: datetime | None = None
    last_seen_at: datetime | None = None
    last_complete_at: datetime | None = None
    checkpoint_pending: bool


class SourceView(StrictModel):
    source_id: str
    display_name: str
    operator: str
    synthetic: bool
    source_types: list[SourceTypeName]
    mode: Mode
    mode_reason: str
    credential_state: Literal["NOT_REQUIRED", "CONFIGURED", "MISSING"]
    access_route: str
    reference_url: str | None = None
    auth_mode: str
    historical_depth: str
    rate_limit: str
    rate_limit_status: str
    cost_category: str
    attribution: str
    owner_gate: str
    default_retention_days: int | None = None
    notes: str
    rights: list[RightsRow]
    last_attempt: AttemptView | None = None
    coverage_withheld: bool = False
    coverage: Coverage


class SourcesEnvelope(StrictModel):
    schema_version: Literal["P10_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    store_state: Literal["ACTIVE", "NOT_INITIALISED", "DISABLED"]
    generated_at: datetime
    statement: str
    sources: list[SourceView]


class IssuerLinkView(StrictModel):
    ref_kind: str
    ref_value: str
    resolution: Literal["RESOLVED", "PROVISIONAL", "UNRESOLVED", "AMBIGUOUS"]
    issuer_id: str | None = None
    instrument_id: str | None = None
    listing_id: str | None = None
    note: str | None = None


class DocumentView(StrictModel):
    document_id: str
    source_id: str
    source_item_id: str
    revision_no: int
    source_type: SourceTypeName
    state: Literal["RETAINED", "METADATA_ONLY", "SUPERSEDED", "DUPLICATE", "EXPIRED"]
    text_state: Literal["HELD", "NOT_RETAINED_RIGHTS", "PURGED_EXPIRED", "PURGED_REVOKED"]
    title: str | None = None
    source_url: str | None = None
    language: str | None = None
    mime: str | None = None
    content_hash: str | None = None
    size_bytes: int | None = None
    event_date: date | None = None
    published_at: datetime | None = None
    retrieved_at: datetime
    first_seen_at: datetime
    available_at: datetime
    retention_until: datetime | None = None
    revision_of: str | None = None
    duplicate_of: str | None = None
    excerpt: str | None = None
    context: dict[str, Any]
    issuer_links: list[IssuerLinkView]
    flags: list[str]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    rights_id: str
    display_allowed: dict[str, bool]


class DocumentsEnvelope(StrictModel):
    schema_version: Literal["P10_V1"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    as_of: datetime
    generated_at: datetime
    total: int
    withheld: int = Field(description="Tombstones across the whole store: documents whose rights were withdrawn. They are never listed.")
    withheld_on_page: int = Field(description="Rows of THIS page that were left out because display or retention rights are not currently granted. A page can therefore be empty while next_cursor is set.")
    next_cursor: str | None = None
    documents: list[DocumentView]


class ErrorDetail(StrictModel):
    schema_version: Literal["P10_V1"]
    code: str


class ContextError(StrictModel):
    detail: ErrorDetail
