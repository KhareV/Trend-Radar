"""P10 source inventory and per-operation rights matrix.

**Discovery is not authorisation.** Every real candidate below is recorded with what a reviewer
would still need to establish; none was contacted, and no terms were verified in this phase. Any
field that is not known is the literal ``UNKNOWN``. Decisions come only from the P01
``RightsRegistry``: an absent record is a denial, so every real source is ``RIGHTS_BLOCKED``
until the owner records a reviewed agreement. The catalogue never creates a second rights
evaluator and carries no credential.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum

from app.context.documents import SourceType
from app.data.identity import require_utc
from app.data.rights import Decision, Operation, RightsRecord, RightsRegistry

UNKNOWN = "UNKNOWN"
FIXTURE_JURISDICTION = "TEST"
DATASET = "documents"

# The single rights vocabulary for documents: operations from P01 over three asset fields.
META, EXCERPT, TEXT = "document_metadata", "document_excerpt", "document_text"
MATRIX: tuple[tuple[Operation, str], ...] = (
    (Operation.INGEST, META), (Operation.RETAIN, META), (Operation.RETAIN, TEXT),
    (Operation.DISPLAY, META), (Operation.DISPLAY, EXCERPT), (Operation.DISPLAY, TEXT),
    (Operation.INTERNAL_CALCULATION, TEXT), (Operation.DERIVED_DATA, TEXT),
    (Operation.PUBLIC_SNAPSHOT, META), (Operation.REDISTRIBUTE, TEXT),
    (Operation.THIRD_PARTY_AI, TEXT), (Operation.HISTORICAL_RESEARCH, META), (Operation.EXTERNAL_ALERT, META),
)


class Mode(str, Enum):
    DISABLED = "DISABLED"              # a synthetic source while fixture mode is off
    UNCONFIGURED = "UNCONFIGURED"      # no adapter, or a credential is required and absent
    RIGHTS_BLOCKED = "RIGHTS_BLOCKED"  # the registry denies ingestion (includes UNKNOWN)
    SYNTHETIC_ONLY = "SYNTHETIC_ONLY"  # fixture adapter with fixture-only rights; the highest state reachable in P10


@dataclass(frozen=True)
class RateLimit:
    requests_per_minute: int
    burst: int

    def __post_init__(self) -> None:
        if not 1 <= self.requests_per_minute <= 6000 or not 1 <= self.burst <= 100:
            raise ValueError("rate limit out of range")


@dataclass(frozen=True)
class SourceDefinition:
    source_id: str
    display_name: str
    operator: str
    source_types: tuple[SourceType, ...]
    access_route: str
    reference_url: str | None
    auth_mode: str
    historical_depth: str
    rate_limit: RateLimit | None
    rate_limit_status: str
    cost_category: str
    attribution: str
    owner_gate: str
    synthetic: bool = False
    adapter_kind: str = "NONE"             # "SYNTHETIC" or "NONE"; there is no live adapter in this phase
    credential_env: str | None = None      # NAME of the environment variable only; never a value
    allowed_hosts: tuple[str, ...] = ()
    max_page_size: int = 50
    default_retention_days: int | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        if not self.source_id or not self.source_types or not self.owner_gate:
            raise ValueError("source ID, types and an owner gate are required")
        if self.synthetic and self.adapter_kind != "SYNTHETIC":
            raise ValueError("a synthetic source uses the synthetic adapter")
        if not self.synthetic and self.adapter_kind != "NONE":
            raise ValueError("no live adapter exists in this phase")
        if self.credential_env is not None and not self.credential_env.isidentifier():
            raise ValueError("credential_env is an environment variable name")

    @property
    def provider(self) -> str:
        return self.source_id

    @property
    def jurisdiction(self) -> str:
        return FIXTURE_JURISDICTION if self.synthetic else "IN"

    @property
    def credentials_required(self) -> bool:
        return self.credential_env is not None


_REVIEW = ("Owner must record a reviewed agreement in the P01 rights registry for each operation "
           "(ingest, retain, display, public snapshot, redistribute, derived data, third-party/AI processing, historical research, alert) "
           "and obtain legal review before any request is made.")

REAL_CANDIDATES: tuple[SourceDefinition, ...] = (
    SourceDefinition("nse_corporate_announcements", "NSE corporate announcements and statutory filings", "NSE",
                     (SourceType.CORPORATE_FILING, SourceType.FINANCIAL_STATEMENT, SourceType.OWNERSHIP_GOVERNANCE),
                     "WEB_PORTAL_REFERENCE_ONLY (no API or licence verified)", "https://www.nseindia.com/companies-listing/corporate-filings-announcements",
                     UNKNOWN, UNKNOWN, None, UNKNOWN, "UNKNOWN_UNTIL_CONTRACT", "UNKNOWN",
                     _REVIEW + " Governed by the NSE data usage policy and any agreement: https://www.nseindia.com/static/market-data/nse-data-policy"),
    SourceDefinition("bse_corporate_announcements", "BSE corporate announcements", "BSE",
                     (SourceType.CORPORATE_FILING, SourceType.FINANCIAL_STATEMENT, SourceType.OWNERSHIP_GOVERNANCE),
                     "WEB_PORTAL_REFERENCE_ONLY (no API or licence verified)", "https://www.bseindia.com/corporates/ann.html",
                     UNKNOWN, UNKNOWN, None, UNKNOWN, "UNKNOWN_UNTIL_CONTRACT", "UNKNOWN", _REVIEW),
    SourceDefinition("company_ir_pages", "Company investor-relations disclosures", "Each issuer",
                     (SourceType.CORPORATE_FILING, SourceType.FINANCIAL_STATEMENT),
                     "PER_ISSUER_WEBSITE (terms differ by issuer; none reviewed)", None,
                     UNKNOWN, UNKNOWN, None, UNKNOWN, "UNKNOWN", "UNKNOWN",
                     _REVIEW + " Terms must be reviewed per issuer; a public web page is not a licence to copy or redistribute."),
    SourceDefinition("rbi_statistics", "RBI statistical releases", "Reserve Bank of India",
                     (SourceType.OFFICIAL_MACRO,), "PUBLIC_CATALOGUE_REFERENCE_ONLY", "https://statistics.rbi.org.in/",
                     UNKNOWN, UNKNOWN, None, UNKNOWN, "UNKNOWN", "UNKNOWN",
                     _REVIEW + " A public catalogue does not establish this application's licence; releases are revised, so vintage must be kept."),
    SourceDefinition("mospi_catalogue", "MoSPI official statistics catalogue", "Ministry of Statistics and Programme Implementation",
                     (SourceType.OFFICIAL_MACRO,), "PUBLIC_CATALOGUE_REFERENCE_ONLY", "https://esankhyiki.mospi.gov.in/catalogue-main",
                     UNKNOWN, UNKNOWN, None, UNKNOWN, "UNKNOWN", "UNKNOWN", _REVIEW),
    SourceDefinition("licensed_news_vendor", "Licensed financial news (vendor not selected)", "To be chosen by the owner",
                     (SourceType.LICENSED_NEWS,), "VENDOR_API (none selected)", None,
                     "VENDOR_CONTRACT", UNKNOWN, None, UNKNOWN, "PAID_UNKNOWN_UNTIL_CONTRACT", "UNKNOWN",
                     _REVIEW + " Never auto-activated; a paid source requires explicit owner approval. A chat subscription does not pay for a runtime API."),
    SourceDefinition("licensed_commodity_feed", "Licensed commodity feed (vendor not selected)", "To be chosen by the owner",
                     (SourceType.OFFICIAL_MACRO, SourceType.LICENSED_NEWS), "VENDOR_API (none selected)", None,
                     "VENDOR_CONTRACT", UNKNOWN, None, UNKNOWN, "PAID_UNKNOWN_UNTIL_CONTRACT", "UNKNOWN", _REVIEW),
)

_FIXTURE = "Free deterministic fixture; no external request, credential or cost. Not evidence about any real source."


def _synthetic(source_id: str, name: str, types: tuple[SourceType, ...], *, credential_env: str | None = None) -> SourceDefinition:
    return SourceDefinition(source_id, name, "TrendRadar fixture", types, "IN_MEMORY_FIXTURE", None,
                            "SYNTHETIC_API_KEY" if credential_env else "NONE", "FIXTURE_ONLY", RateLimit(600, 5), "DOCUMENTED_FIXTURE",
                            "FREE_FIXTURE", "none", "None needed for the fixture; real sources have their own gates.", synthetic=True,
                            adapter_kind="SYNTHETIC", credential_env=credential_env, allowed_hosts=("fixtures.trendradar.test",),
                            default_retention_days=30, notes=_FIXTURE)


SYNTHETIC_SOURCES: tuple[SourceDefinition, ...] = (
    _synthetic("synthetic_filings", "Synthetic corporate filings", (SourceType.CORPORATE_FILING,)),
    _synthetic("synthetic_financial_reports", "Synthetic quarterly financial reports", (SourceType.FINANCIAL_STATEMENT,)),
    _synthetic("synthetic_ownership", "Synthetic shareholding and governance disclosures", (SourceType.OWNERSHIP_GOVERNANCE,)),
    _synthetic("synthetic_macro", "Synthetic official macro releases", (SourceType.OFFICIAL_MACRO,)),
    _synthetic("synthetic_news", "Synthetic licensed news (requires a fixture key)", (SourceType.LICENSED_NEWS,),
               credential_env="TR_CONTEXT_SYNTHETIC_NEWS_KEY"),
)
CATALOG: tuple[SourceDefinition, ...] = REAL_CANDIDATES + SYNTHETIC_SOURCES
_BY_ID = {source.source_id: source for source in CATALOG}
if len(_BY_ID) != len(CATALOG):  # pragma: no cover - guards a catalogue edit
    raise RuntimeError("duplicate source IDs")


def source_by_id(source_id: str) -> SourceDefinition | None:
    return _BY_ID.get(source_id)


# ---- rights ------------------------------------------------------------------------------------
_FIXTURE_REVIEWED = datetime(2000, 1, 1, tzinfo=timezone.utc)
_FIXTURE_ALLOWED = ((Operation.INGEST, META), (Operation.RETAIN, META), (Operation.RETAIN, TEXT), (Operation.DISPLAY, META),
                    (Operation.DISPLAY, EXCERPT), (Operation.DISPLAY, TEXT), (Operation.INTERNAL_CALCULATION, TEXT))
_FIXTURE_DENIED = ((Operation.PUBLIC_SNAPSHOT, META), (Operation.REDISTRIBUTE, TEXT), (Operation.THIRD_PARTY_AI, TEXT), (Operation.EXTERNAL_ALERT, META))


def fixture_rights_records(source: SourceDefinition, *, retention_until: datetime | None = None) -> tuple[RightsRecord, ...]:
    """Fixture-only grants for a synthetic source. Operations not listed (derived data, historical research) stay UNKNOWN => denied."""
    if not source.synthetic:
        raise ValueError("fixture rights exist only for synthetic sources")
    records = []
    for permitted, operations in ((True, _FIXTURE_ALLOWED), (False, _FIXTURE_DENIED)):
        for operation, field in operations:
            records.append(RightsRecord(
                rights_id=f"fx_{source.source_id}_{operation.value}_{field}", provider=source.provider, dataset=DATASET,
                jurisdiction=source.jurisdiction, operation=operation, asset_field=field, agreement_ref="SYNTHETIC_FIXTURE_ONLY",
                agreement_version="1", permitted=permitted, reviewed_at=_FIXTURE_REVIEWED,
                retention_until=retention_until if (operation is Operation.RETAIN and permitted) else None))
    return tuple(records)


def fixture_registry(*, retention_until: datetime | None = None) -> RightsRegistry:
    records: list[RightsRecord] = []
    for source in SYNTHETIC_SOURCES:
        records.extend(fixture_rights_records(source, retention_until=retention_until))
    return RightsRegistry(tuple(records))


def decide(registry: RightsRegistry, source: SourceDefinition, operation: Operation, field: str, at: datetime):
    return registry.decide(provider=source.provider, dataset=DATASET, jurisdiction=source.jurisdiction,
                           operation=operation, asset_field=field, at=require_utc(at))


def rights_matrix(registry: RightsRegistry, source: SourceDefinition, at: datetime) -> list[dict]:
    """Per-operation decisions for one source. An absent record is UNKNOWN_RIGHTS, which is a denial."""
    rows = []
    for operation, field in MATRIX:
        decision = decide(registry, source, operation, field, at)
        rows.append({"operation": operation.value, "asset_field": field, "allowed": decision.decision is Decision.ALLOW,
                     "reason": decision.reason, "rights_id": decision.rights_id, "agreement_ref": decision.agreement_ref})
    return rows


def mode_of(registry: RightsRegistry, source: SourceDefinition, at: datetime, *, fixture_mode: bool, credential_present: bool) -> tuple[Mode, str]:
    """The truthful state of a source and the reason. No source can reach a 'ready for real data' state in this phase."""
    if source.synthetic and not fixture_mode:
        return Mode.DISABLED, "Synthetic sources are disabled unless fixture mode is on."
    ingest = decide(registry, source, Operation.INGEST, META, at)
    if ingest.decision is not Decision.ALLOW:
        return Mode.RIGHTS_BLOCKED, f"Ingestion is denied: {ingest.reason}."
    if source.adapter_kind == "NONE":
        return Mode.UNCONFIGURED, "No adapter is implemented for this source."
    if source.credentials_required and not credential_present:
        return Mode.UNCONFIGURED, "A credential is required and none is configured."
    return Mode.SYNTHETIC_ONLY, "Synthetic fixture adapter; no real request is possible."
