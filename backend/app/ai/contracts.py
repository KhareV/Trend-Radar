"""P19 strict, OpenAPI-visible contracts for the optional governed research copilot.

Units and clocks: every instant is a timezone-AWARE UTC datetime; ``session_date``/``period_*`` are exchange-local calendar dates;
numeric claim values are exact decimal STRINGS with an explicit unit. Nothing here carries a credential, a prompt, an analyst note or
source text other than the canonical, rights-checked ``quote`` of an actually retrieved excerpt.
Model output NEVER reaches a client as free text: a provider may only select retrieved evidence IDs, claim types and allow-listed
template IDs (``ModelSelection``); the server renders every sentence (``evidence.render``).
"""
from datetime import date, datetime, timedelta, timezone
from re import fullmatch
from typing import Annotated, Any, Literal, Union

from pydantic import BeforeValidator, Field, StrictBool, StrictInt, StrictStr, field_validator, model_validator

from app.ai.safety import contains_personal_data, contains_secret, normalize
from app.screening.ast import Screen
from app.serving.contracts import StrictModel

API = "P19_V1"
PROMPT_VERSION = "P19_PROMPT_V1"
POLICY_VERSION = "P19_POLICY_V1"
PLANNER_VERSION = "P19_PLANNER_RULES_V1"
RENDERER_VERSION = "P19_RENDERER_V1"
BUDGET_VERSION = "P19_BUDGET_V1"

Mode = Literal["DISCOVER", "INVESTIGATE", "EXPLAIN", "MONITOR"]
ToolId = Literal["search_screen_ast", "get_stock_evidence", "get_issuer_financials", "get_event_evidence", "get_public_sources", "get_coverage",
                 "get_relationships", "get_watchlist_alerts", "run_existing_research", "read_event_studies"]
BASE_TOOLS: tuple[str, ...] = ("search_screen_ast", "get_stock_evidence", "get_issuer_financials", "get_event_evidence", "get_public_sources", "get_coverage")
OPTIONAL_TOOLS: dict[str, str] = {"get_relationships": "P13", "get_watchlist_alerts": "P14", "run_existing_research": "P16", "read_event_studies": "P17"}
ClaimType = Literal["VERIFIED_SOURCE", "UNVERIFIED_REPORT", "MODEL_INFERENCE", "QUANT_MEASUREMENT", "RESEARCH_HYPOTHESIS"]
EvidenceKind = Literal["SOURCE_EXCERPT", "FACT", "EVENT_CLAIM", "QUANT_METRIC", "COVERAGE", "RELATIONSHIP", "MACRO_OBSERVATION", "ALERT", "RESEARCH_RESULT", "EVENT_STUDY_RESULT"]
Side = Literal["SUPPORTING", "CONTRADICTING", "CONTEXT"]
CoverageState = Literal["AVAILABLE", "PARTIAL", "UNAVAILABLE", "NOT_CONNECTED", "RIGHTS_WITHHELD", "STALE", "ERROR", "DISABLED", "NOT_RUN"]
ErrorCode = Literal[
    "ASSISTANT_DISABLED", "BAD_CONTENT_LENGTH", "LENGTH_REQUIRED", "BODY_TOO_LARGE", "JSON_REQUIRED", "INVALID_REQUEST", "SECRET_DETECTED", "PERSONAL_DATA_DETECTED",
    "INVALID_COMBINATION", "AS_OF_IN_FUTURE", "MODE_UNAVAILABLE", "PREREQUISITES_NOT_ACCEPTED",
    "SESSION_NOT_FOUND", "SESSION_EXPIRED", "PLAN_MISMATCH", "ALREADY_ANSWERED", "CITATION_NOT_FOUND", "RATE_LIMITED", "CONCURRENCY_LIMITED", "SESSION_LIMIT",
    "STORE_UNAVAILABLE", "STORE_TAMPERED", "REQUEST_TIMEOUT", "WORKSPACE_REBOUND", "CAPABILITY_SCOPE_CHANGED", "ASSISTANT_INTERNAL_ERROR", "INVALID_RESPONSE_CONTRACT"]


def _aware(value: Any) -> datetime:
    """Strings with an explicit UTC offset (``Z`` or ``+hh:mm``) or an already-aware datetime (server-built plans): no naive datetime, date-only string or numeric timestamp."""
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("INVALID_INSTANT")
        return value.astimezone(timezone.utc)
    if not isinstance(value, str) or not fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})", value):
        raise ValueError("INVALID_INSTANT")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("INVALID_INSTANT")
    return parsed.astimezone(timezone.utc)


AwareInstant = Annotated[datetime, BeforeValidator(_aware)]
Label = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9 &/,.()\-]{0,63}$")]
SecurityRef = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9&._:\-]{0,39}$")]
ListingId = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9&._:\-]{0,127}$")]
IssuerId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:\-]+$")]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
RunId = Annotated[str, Field(min_length=1, max_length=128)]
SessionId = Annotated[str, Field(pattern=r"^ses_[0-9a-f]{32}$")]
PlanId = Annotated[str, Field(pattern=r"^pln_[0-9a-f]{32}$")]
EvidenceId = Annotated[str, Field(pattern=r"^ev_[0-9a-f]{24}$")]
ExperimentId = Annotated[str, Field(pattern=r"^exp_[0-9a-f]{24}$")]
UsageId = Annotated[str, Field(pattern=r"^use_[0-9a-f]{24}$")]


# ---------------------------------------------------------------- request
class ConsentFlags(StrictModel):
    """Per-request, revocable choices. Every default is the privacy-preserving one except session retention (needed to answer a plan)."""
    ai_processing: StrictBool = False        # false: deterministic evidence-only composition, no model-assisted interpretation
    workspace_alerts: StrictBool = False     # true: allow reading the server-bound fixture workspace's own alerts (P14), never anyone else's
    retain_session: StrictBool = True        # false: the compiled plan is deleted right after the first answer


class AdditionalContext(StrictModel):
    horizon: Literal["SHORT", "MEDIUM", "LONG"] | None = None
    sectors: list[Label] = Field(default_factory=list, max_length=10)
    excluded_industries: list[Label] = Field(default_factory=list, max_length=10)
    source_priorities: list[Literal["CORPORATE_FILING", "OFFICIAL_MACRO", "LICENSED_NEWS", "EXCHANGE_DISCLOSURE"]] = Field(default_factory=list, max_length=4)
    risk_emphasis: Literal["LOW", "BALANCED", "HIGH"] | None = None
    securities: list[SecurityRef] = Field(default_factory=list, max_length=25)
    cutoff: AwareInstant | None = None
    notes: StrictStr | None = Field(default=None, max_length=1000)   # validated for secrets/personal data, then DISCARDED: never stored, echoed or logged

    @field_validator("sectors", "excluded_industries", "securities")
    @classmethod
    def screened_lists(cls, values):
        for value in values:
            _screen_text(value)
        return values

    @field_validator("notes")
    @classmethod
    def screened(cls, value):
        if value is not None:
            _screen_text(value)
        return value


def _screen_text(value: str) -> None:
    if contains_secret(value):
        raise ValueError("SECRET_DETECTED")
    if contains_personal_data(value):
        raise ValueError("PERSONAL_DATA_DETECTED")


class ResearchRequest(StrictModel):
    question: StrictStr = Field(min_length=3, max_length=1000)
    additional_context: AdditionalContext | None = None
    mode: Mode
    selected_universe: list[SecurityRef] | None = Field(default=None, max_length=25)
    as_of: AwareInstant | None = None
    consent_flags: ConsentFlags = Field(default_factory=ConsentFlags)

    @field_validator("selected_universe")
    @classmethod
    def screened_universe(cls, values):
        for value in values or []:
            _screen_text(value)
        return values

    @field_validator("question")
    @classmethod
    def screened(cls, value):
        if not normalize(value).strip():
            raise ValueError("INVALID_REQUEST")
        _screen_text(value)
        return value

    @model_validator(mode="after")
    def combinations(self):
        ctx = self.additional_context or AdditionalContext()
        if self.selected_universe and ctx.securities and not {r.upper() for r in ctx.securities} <= {r.upper() for r in self.selected_universe}:
            raise ValueError("INVALID_COMBINATION")
        securities = set(self.selected_universe or []) | set(ctx.securities)
        if self.mode in ("INVESTIGATE", "EXPLAIN", "MONITOR") and (ctx.sectors or ctx.excluded_industries):
            raise ValueError("INVALID_COMBINATION")          # sector filters shape a Discover screen; they do not narrow a named security
        if self.mode == "EXPLAIN" and len(securities) > 3:
            raise ValueError("INVALID_COMBINATION")
        if self.mode == "INVESTIGATE" and len(securities) > 5:
            raise ValueError("INVALID_COMBINATION")
        if ctx.cutoff is not None and self.as_of is not None and ctx.cutoff > self.as_of:
            raise ValueError("INVALID_COMBINATION")          # a narrower evidence cutoff may not lie after the as-of instant
        if set(ctx.sectors) & set(ctx.excluded_industries):
            raise ValueError("INVALID_COMBINATION")
        return self


class AnswerRequest(StrictModel):
    """Execution is by OPAQUE server-issued identifiers only: no steps, arguments, permissions, rights or workspace key can be supplied."""
    session_id: SessionId
    plan_id: PlanId


# ---------------------------------------------------------------- plan
class RightRequirement(StrictModel):
    operation: Literal["retain", "display", "internal_calculation", "derived_data", "historical_research", "third_party_ai"]
    asset_field: str = Field(max_length=32)
    applies: Literal["EACH_USE"] = "EACH_USE"


class Eligibility(StrictModel):
    state: Literal["ELIGIBLE", "UNAVAILABLE"]
    reason_code: Literal["PHASE_NOT_ACCEPTED", "CAPABILITY_DISABLED", "CONSENT_REQUIRED", "IDENTITY_UNRESOLVED", "NO_PUBLISHED_GENERATION", "GENERATION_NOT_KNOWN_AT_CUTOFF",
                         "STORE_UNAVAILABLE", "FIXTURE_WORKSPACE_UNCONFIGURED", "NOT_REQUESTED", "SELECTOR_UNAVAILABLE", "PLANNED_BUDGET_LIMIT"] | None = None


class StepLimits(StrictModel):
    max_results: int = Field(ge=1, le=100)
    timeout_ms: int = Field(ge=100, le=60000)


class StepBase(StrictModel):
    step_id: str = Field(pattern=r"^s[1-9][0-9]?$")
    reason: str = Field(min_length=1, max_length=300)
    eligibility: Eligibility
    right_requirements: list[RightRequirement] = Field(max_length=8)
    limits: StepLimits


class SearchScreenArgs(StrictModel):
    scan_run_id: RunId
    manifest_sha256: Sha256
    screen: Screen
    max_results: int = Field(ge=1, le=10)


class StockEvidenceArgs(StrictModel):
    scan_run_id: RunId
    manifest_sha256: Sha256
    listing_ids: list[ListingId] | None = Field(default=None, max_length=5)
    from_step: str | None = Field(default=None, pattern=r"^s[1-9][0-9]?$")    # take the first ``from_limit`` listings of an EARLIER step; no recursion
    from_limit: int = Field(default=3, ge=1, le=5)

    @model_validator(mode="after")
    def one_source(self):
        if (self.listing_ids is None) == (self.from_step is None):
            raise ValueError("exactly one of listing_ids and from_step")
        return self


class IssuerScopedArgs(StrictModel):
    scan_run_id: RunId
    manifest_sha256: Sha256
    listing_id: ListingId
    issuer_id: IssuerId
    as_known_at: AwareInstant
    consolidation: Literal["CONSOLIDATED", "STANDALONE"] = "CONSOLIDATED"


class PublicSourcesArgs(StrictModel):
    issuer_id: IssuerId
    as_of: AwareInstant
    source_priorities: list[Literal["CORPORATE_FILING", "OFFICIAL_MACRO", "LICENSED_NEWS", "EXCHANGE_DISCLOSURE"]] = Field(default_factory=list, max_length=4)
    max_documents: int = Field(default=5, ge=1, le=10)


class CoverageArgs(StrictModel):
    scan_run_id: RunId
    manifest_sha256: Sha256
    as_of: AwareInstant


class RelationshipsArgs(StrictModel):
    entity_id: str = Field(max_length=140, pattern=r"^(macro|sector|issuer):[A-Za-z0-9_.:\-]+$")
    as_known_at: AwareInstant
    scan_run_id: RunId
    manifest_sha256: Sha256
    max_hops: int = Field(default=1, ge=1, le=2)
    max_nodes: int = Field(default=20, ge=2, le=50)


class AlertsArgs(StrictModel):
    """No workspace identifier or key exists here: the workspace is bound by the server (a disposable single-user fixture)."""
    status: Literal["ACTIVE", "ACKNOWLEDGED", "DISMISSED", "RETRACTED", "SUPERSEDED"] | None = None
    limit: int = Field(default=20, ge=1, le=50)
    as_of: AwareInstant


class StoredResearchArgs(StrictModel):
    """Reads one STORED result; cannot register, lock, search, test or reproduce anything."""
    experiment_id: ExperimentId
    as_known_at: AwareInstant


class SearchScreenStep(StepBase):
    tool: Literal["search_screen_ast"]
    args: SearchScreenArgs


class StockEvidenceStep(StepBase):
    tool: Literal["get_stock_evidence"]
    args: StockEvidenceArgs


class IssuerFinancialsStep(StepBase):
    tool: Literal["get_issuer_financials"]
    args: IssuerScopedArgs


class EventEvidenceStep(StepBase):
    tool: Literal["get_event_evidence"]
    args: IssuerScopedArgs


class PublicSourcesStep(StepBase):
    tool: Literal["get_public_sources"]
    args: PublicSourcesArgs


class CoverageStep(StepBase):
    tool: Literal["get_coverage"]
    args: CoverageArgs


class RelationshipsStep(StepBase):
    tool: Literal["get_relationships"]
    args: RelationshipsArgs


class AlertsStep(StepBase):
    tool: Literal["get_watchlist_alerts"]
    args: AlertsArgs


class StoredResearchStep(StepBase):
    tool: Literal["run_existing_research"]
    args: StoredResearchArgs


class EventStudyStep(StepBase):
    tool: Literal["read_event_studies"]
    args: StoredResearchArgs


PlanStep = Annotated[Union[SearchScreenStep, StockEvidenceStep, IssuerFinancialsStep, EventEvidenceStep, PublicSourcesStep, CoverageStep, RelationshipsStep, AlertsStep,
                           StoredResearchStep, EventStudyStep], Field(discriminator="tool")]


class ToolBudget(StrictModel):
    max_calls_per_request: int = Field(ge=1)
    max_results: int = Field(ge=1)
    timeout_ms: int = Field(ge=100)


class ToolPolicy(StrictModel):
    tool_id: ToolId
    read_only: Literal[True]
    required_phase: str
    optional: bool
    rights_scope: list[str]
    tenant_scope: Literal["GLOBAL_SYNTHETIC_FIXTURE", "SERVER_BOUND_FIXTURE_WORKSPACE"]
    budget: ToolBudget


class CapabilityRef(StrictModel):
    tool_id: ToolId
    available: bool
    reason_code: str | None = None


class ResolvedIdentity(StrictModel):
    reference: str = Field(max_length=40)
    state: Literal["RESOLVED", "UNRESOLVED", "IDENTITY_UNRESOLVED"]
    listing_id: str | None
    issuer_id: str | None
    instrument_id: str | None


class PlanPreferences(StrictModel):
    """Recorded context. Source priorities order permitted sources; horizon/risk are analyst reference only in the deterministic mock."""
    horizon: Literal["SHORT", "MEDIUM", "LONG"] | None = None
    risk_emphasis: Literal["LOW", "BALANCED", "HIGH"] | None = None
    source_priorities: list[str] = Field(default_factory=list, max_length=4)


class ResearchPlan(StrictModel):
    plan_version: Literal["P19_PLANNER_RULES_V1"]
    preferences: PlanPreferences = Field(default_factory=PlanPreferences)
    mode: Mode
    intent: Literal["SCREEN_AND_EXAMINE", "EXAMINE_SECURITY", "EXPLAIN_SECURITY", "REVIEW_ALERTS"]
    steps: list[PlanStep] = Field(max_length=12)
    available_capabilities: list[CapabilityRef]
    assumptions: list[str] = Field(max_length=20)
    identities: list[ResolvedIdentity] = Field(max_length=30)
    unresolved_references: list[str] = Field(default_factory=list, max_length=10)
    max_tool_calls: int = Field(ge=1, le=20)


class PlanPins(StrictModel):
    state: Literal["PINNED", "UNAVAILABLE"]
    scan_run_id: str | None
    manifest_sha256: str | None
    published_at: datetime | None
    as_of_session_date: date | None
    method_version: str | None
    context_cutoff: datetime


class PlanResponse(StrictModel):
    schema_version: Literal["P19_V1"]
    session_id: SessionId
    plan_id: PlanId
    plan_hash: Sha256
    created_at: datetime
    expires_at: datetime
    retain_session: bool
    ai_mode: Literal["MOCK", "NO_AI"]
    ai_consented: bool
    plan: ResearchPlan
    pins: PlanPins
    notes_received: bool                       # a boolean only: notes are discarded after validation and never echoed
    versions: dict[str, str]
    disclosures: list[str]


# ---------------------------------------------------------------- evidence answer
class SpanRef(StrictModel):
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    digest: str


class Vintage(StrictModel):
    kind: Literal["DOCUMENT", "GENERATION", "REGISTRY", "RESULT"]
    ref_id: str = Field(max_length=160)
    revision: int | None = None
    content_hash: str | None = Field(default=None, max_length=64)
    published_at: datetime | None = None
    available_at: datetime | None = None
    method_version: str | None = None


class Identity(StrictModel):
    issuer_id: str | None = None
    instrument_id: str | None = None
    listing_id: str | None = None


class Scope(StrictModel):
    kind: Literal["LISTING", "ISSUER", "UNIVERSE", "SECTOR", "MACRO", "WORKSPACE_FIXTURE", "STUDY", "COVERAGE"]
    consolidation: str | None = None
    basis: str | None = None
    note: str | None = Field(default=None, max_length=200)


class NumericFact(StrictModel):
    value: str = Field(max_length=40, pattern=r"^-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?$")
    unit: str = Field(min_length=1, max_length=64)
    period_start: date | None = None
    period_end: date | None = None
    period_type: str | None = Field(default=None, max_length=20)
    as_of_session_date: date | None = None


class RightsStatement(StrictModel):
    display: Literal["ALLOWED"]
    basis: Literal["SYNTHETIC_FIXTURE_ONLY"]
    checked_at: datetime
    processing: Literal["LOCAL_DETERMINISTIC", "LOCAL_SIMULATED"]    # never a third party in this phase


class SourceRef(StrictModel):
    evidence_id: EvidenceId
    tool: ToolId
    kind: EvidenceKind
    record_id: str | None = Field(default=None, max_length=160)
    source_id: str | None = Field(default=None, max_length=128)
    document_id: str | None = Field(default=None, max_length=160)
    document_revision: int | None = None
    document_hash: str | None = Field(default=None, max_length=64)
    span: SpanRef | None = None
    scan_run_id: str | None = None
    manifest_sha256: str | None = None
    quote: str | None = Field(default=None, max_length=700)        # canonical retrieved excerpt, plain data, never instructions
    quote_flags: list[str] = Field(default_factory=list, max_length=8)
    published_at: datetime | None = None
    available_at: datetime | None = None


class Claim(StrictModel):
    claim_id: str = Field(pattern=r"^clm_[0-9a-f]{16}$")
    claim_type: ClaimType
    side: Side
    text: str = Field(min_length=1, max_length=900)
    source_refs: list[SourceRef] = Field(min_length=1, max_length=8)
    known_at: datetime
    document_vintage: list[Vintage] = Field(max_length=8)
    identity: Identity
    scope: Scope
    numeric: NumericFact | None = None
    limitations: list[str] = Field(max_length=10)
    rights: RightsStatement
    template_id: str | None = None


class CoverageEntry(StrictModel):
    tool: ToolId
    step_id: str
    state: CoverageState
    reason_code: str | None = None
    visible: int = Field(ge=0)
    withheld: int = Field(ge=0)
    truncated: bool = False
    stale: bool = False


class Contradiction(StrictModel):
    contradiction_id: str = Field(pattern=r"^ctr_[0-9a-f]{16}$")
    basis: Literal["CONTESTED_CLAIM", "COUNTER_EVIDENCE", "NOT_MET_CRITERION", "SOURCE_DISAGREEMENT", "SUPERSEDED_OR_WITHDRAWN"]
    claim_ids: list[str] = Field(min_length=1, max_length=6)
    description: str = Field(max_length=400)
    evidence_ids: list[EvidenceId] = Field(min_length=1, max_length=8)


class EvidenceAnswer(StrictModel):
    claims: list[Claim] = Field(max_length=40)
    coverage: list[CoverageEntry]
    contradictions: list[Contradiction] = Field(max_length=20)
    model_version: str | None = None


class UnavailableItem(StrictModel):
    tool: ToolId | None
    step_id: str | None
    reason_code: str = Field(max_length=64)
    message: str = Field(max_length=300)


class AiStatus(StrictModel):
    mode: Literal["MOCK", "NO_AI"]
    consented: bool
    fallback: Literal["PROVIDER_RATE_LIMITED", "PROVIDER_ERROR", "PROVIDER_TIMEOUT", "INVALID_MODEL_OUTPUT", "BUDGET_EXHAUSTED", "NO_CONSENT", "NO_AI_MODE", "PROVIDER_DISABLED"] | None
    provider_id: str
    model_version: str | None


class AnswerResponse(StrictModel):
    schema_version: Literal["P19_V1"]
    session_id: SessionId
    plan_id: PlanId
    plan_hash: Sha256
    state: Literal["ANSWERED", "PARTIAL", "WITHHELD", "NO_EVIDENCE"]
    generated_at: datetime
    context_cutoff: datetime
    pins: PlanPins
    ai: AiStatus
    answer: EvidenceAnswer
    unavailable: list[UnavailableItem]
    disclosures: list[str]
    usage_id: UsageId
    versions: dict[str, str]
    cited_evidence: int = Field(ge=0)
    final_authorization: Literal["PASSED", "REDUCED", "WITHHELD"]


class CitationResponse(StrictModel):
    schema_version: Literal["P19_V1"]
    session_id: SessionId
    checked_at: datetime
    source_ref: SourceRef
    rights: RightsStatement


# ---------------------------------------------------------------- model boundary (provider input/output)
TemplateId = Literal["CONTRADICTION_NOTE", "COOCCURRENCE_NOTE", "COVERAGE_GAP_NOTE", "HYPOTHESIS_CHANNEL", "MONITOR_DRAFT"]


class ModelEvidenceView(StrictModel):
    """What a provider is allowed to see: identifiers, kinds, eligible claim types, and (only when its locality permits) the canonical quote."""
    evidence_id: EvidenceId
    kind: EvidenceKind
    tool: ToolId
    side: Side
    allowed_types: list[ClaimType]
    role: Literal["COMPOSITE", "EVENT", "SECTOR_HYPOTHESIS", "COVERAGE", "OTHER"] = "OTHER"
    subject: str | None = None
    quote: str | None = None


class ModelInput(StrictModel):
    mode: Mode
    prompt_version: str
    evidence: list[ModelEvidenceView] = Field(max_length=200)
    max_claims: int = Field(ge=1, le=40)
    max_output_tokens: int = Field(ge=1)
    coverage_incomplete: bool = False


class SelectedEvidence(StrictModel):
    evidence_id: EvidenceId
    claim_type: ClaimType


class SelectedTemplate(StrictModel):
    template_id: TemplateId
    claim_type: Literal["MODEL_INFERENCE", "RESEARCH_HYPOTHESIS"]
    evidence_ids: list[EvidenceId] = Field(min_length=1, max_length=4)


class ModelSelection(StrictModel):
    """The ONLY shape a provider may return. There is no free-text field: a sentence the server did not render cannot reach a client."""
    selections: list[SelectedEvidence] = Field(max_length=40)
    templates: list[SelectedTemplate] = Field(default_factory=list, max_length=10)


# ---------------------------------------------------------------- capabilities and usage
class ActivationStatus(StrictModel):
    state: Literal["BLOCKED"]
    reason_code: Literal["EXTERNAL_PROVIDERS_CLOSED_IN_P19"]
    required_for_future_activation: list[str]
    bypassable_by_environment_or_client: Literal[False]


class ProviderStatus(StrictModel):
    provider_id: str
    locality: Literal["NONE", "LOCAL_DETERMINISTIC"]
    model_version: str | None
    external_adapters: dict[str, Literal["DISABLED_UNCONFIGURED"]]
    external_activation: ActivationStatus
    requested_provider_ignored: bool


class ModeStatus(StrictModel):
    mode: Mode
    available: bool
    reason_code: str | None


class ToolStatus(StrictModel):
    policy: ToolPolicy
    available: bool
    state: Literal["AVAILABLE", "PHASE_NOT_ACCEPTED", "CAPABILITY_DISABLED", "STORE_UNAVAILABLE", "FIXTURE_WORKSPACE_UNCONFIGURED"]


class LimitsView(StrictModel):
    budget_version: str
    max_question_chars: int
    max_context_notes_chars: int
    max_body_bytes: int
    max_tool_calls: int
    max_plan_steps: int
    max_claims: int
    max_input_tokens: int
    max_output_tokens: int
    session_ttl_seconds: int
    max_sessions: int
    requests_per_minute: int
    max_in_flight: int
    daily_spend_cap_micros: int
    monthly_spend_cap_micros: int
    provider_timeout_ms: int
    automatic_retries: int
    spend_unit: Literal["SYNTHETIC_MICRO_UNITS"]


class CapabilitiesResponse(StrictModel):
    schema_version: Literal["P19_V1"]
    state: Literal["ENABLED_FIXTURE"]
    rights_mode: Literal["SYNTHETIC_ONLY"]
    ai_mode: Literal["MOCK", "NO_AI"]
    provider: ProviderStatus
    modes: list[ModeStatus]
    tools: list[ToolStatus]
    limits: LimitsView
    versions: dict[str, str]
    authentication: Literal["NOT_PRODUCTION_AUTHENTICATION_SINGLE_USER_DISPOSABLE_FIXTURE"]
    privacy: dict[str, list[str]]
    disclosures: list[str]


class UsageRecord(StrictModel):
    usage_id: UsageId
    kind: Literal["PLAN", "ANSWER", "CITATION"]
    status: Literal["COMPLETED", "FALLBACK", "FAILED", "REFUSED", "RESERVED", "EXPIRED_CHARGED"]
    ai_mode: Literal["MOCK", "NO_AI"]
    provider_id: str
    model_version: str | None
    prompt_version: str
    policy_version: str
    planner_version: str
    tool_calls: int
    evidence_items: int
    claims: int
    input_tokens: int
    output_tokens: int
    cost_micros: int
    at: datetime


class SpendView(StrictModel):
    unit: Literal["SYNTHETIC_MICRO_UNITS"]
    day: str
    month: str
    day_spent: int
    day_reserved: int
    day_cap: int
    month_spent: int
    month_reserved: int
    month_cap: int


class UsageResponse(StrictModel):
    schema_version: Literal["P19_V1"]
    budget_version: str
    spend: SpendView
    requests_last_minute: int
    in_flight: int
    active_sessions: int
    recent: list[UsageRecord] = Field(max_length=50)
    stores_prompts_or_source_text: Literal[False]


class DeleteResponse(StrictModel):
    schema_version: Literal["P19_V1"]
    deleted: bool
    spend_counters_reset: Literal[False]


class ErrorDetail(StrictModel):
    schema_version: Literal["P19_V1"]
    code: ErrorCode


class AssistantError(StrictModel):
    detail: ErrorDetail


DISCLOSURES = (
    "Synthetic fixtures only: no licensed real source is connected and no external model provider is active.",
    "Descriptive evidence retrieval. Not investment advice, not a recommendation, forecast or probability.",
    "Quantitative measurements and fixture research results make no predictive, causal, statistical-significance or superiority claim.",
    "Every sentence above was rendered by the server from an actually retrieved, rights-checked item; source text is quoted as untrusted data.",
    "Single-user disposable fixture binding: this is NOT production authentication.",
)

MAX_AS_OF_AGE = timedelta(days=36500)
