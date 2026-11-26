"""P13 private fixture contracts. Decimal values are exact strings; all clocks are UTC instants."""
from datetime import date, datetime
from typing import Literal
from pydantic import Field
from app.serving.contracts import StrictModel
from app.finance.contracts import Evidence

RelationshipType = Literal['SUPPLIER', 'CUSTOMER', 'COMPETITOR', 'SECTOR_CLASSIFICATION', 'COMMODITY_INPUT', 'COMMODITY_OUTPUT', 'GEOGRAPHIC_SALES', 'FX_SENSITIVITY', 'INTEREST_RATE', 'REGULATORY_ADJACENCY']

class Entity(StrictModel):
    entity_id: str
    kind: Literal['MACRO', 'SECTOR', 'ISSUER']
    label: str

class Edge(StrictModel):
    edge_id: str
    revision_id: str
    revision_no: int
    from_entity: str
    to_entity: str
    type: RelationshipType
    relationship_class: Literal['SECTOR_HYPOTHESIS', 'VERIFIED_ISSUER']
    verification_state: Literal['INFERENCE', 'CONFIRMED_FILING_FACT', 'CONTESTED']
    source_claim_ids: list[str]
    effective_from: date
    effective_to: date | None
    available_at: datetime
    mechanism: str
    countervailing_channels: list[str]
    magnitude_status: Literal['UNESTIMATED'] = 'UNESTIMATED'
    evidence: list[Evidence]
    source_links: list[str]
    conflicts_with: list[str]
    conflict_withheld: bool = False

class MacroObservation(StrictModel):
    observation_id: str
    series_id: str
    period: date
    available_at: datetime
    published_at: datetime
    observed_at: datetime
    release_vintage: str
    value: str
    unit: str
    index_base: str | None
    geography: str
    clock_basis: Literal['PUBLICATION', 'MARKET_CLOSE']
    benchmark_session: date | None
    benchmark_state: Literal['ALIGNED', 'HOLIDAY_MISMATCH', 'NOT_APPLICABLE']
    source_id: str
    rights_id: str
    quality: Literal['REPORTED', 'REVISED']
    evidence: Evidence

class PathStep(StrictModel):
    edge_id: str
    direction: Literal['FORWARD', 'REVERSE']


class TransmissionPath(StrictModel):
    edge_ids: list[str]
    steps: list[PathStep]
    grade: Literal['SCENARIO_HYPOTHESIS', 'SOURCE_CONFIRMED_RELATIONSHIP', 'COMPOSED_FROM_CONFIRMED_EDGES', 'SHARED_ENTITY_ONLY']
    known_at: datetime
    unknowns: list[str]
    effect_status: Literal['UNESTIMATED'] = 'UNESTIMATED'
    materiality_status: Literal['UNESTIMATED'] = 'UNESTIMATED'

class Coverage(StrictModel):
    visible_edges: int
    verified_issuer_edges: int
    sector_hypotheses: int
    withheld: int
    expired: int
    not_yet_effective: int
    truncated: bool

class ExploreEnvelope(StrictModel):
    schema_version: Literal['P13_V1'] = 'P13_V1'
    rights_mode: Literal['SYNTHETIC_ONLY'] = 'SYNTHETIC_ONLY'
    method_version: Literal['P13_RULES_V1'] = 'P13_RULES_V1'
    as_known_at: datetime
    generated_at: datetime
    root_entity_id: str
    scan_run_id: str | None
    manifest_sha256: str | None
    nodes: list[Entity]
    edges: list[Edge]
    paths: list[TransmissionPath]
    macro_observations: list[MacroObservation]
    coverage: Coverage
    warnings: list[str]
    limitations: list[str]

class SeriesDefinition(StrictModel):
    series_id: str
    label: str
    unit: str
    index_base: str | None = None
    geography: str
    clock_basis: Literal['PUBLICATION', 'MARKET_CLOSE']
    frequency: Literal['DAILY', 'MONTHLY', 'EVENT'] = 'DAILY'
    close_utc: str | None = None
    mode: Literal['SYNTHETIC_ONLY'] = 'SYNTHETIC_ONLY'

class SeriesEnvelope(StrictModel):
    schema_version: Literal['P13_V1'] = 'P13_V1'
    rights_mode: Literal['SYNTHETIC_ONLY'] = 'SYNTHETIC_ONLY'
    series: list[SeriesDefinition]
    observations: list[MacroObservation]
    withheld: int
    truncated: bool

class Capabilities(StrictModel):
    schema_version: Literal['P13_V1'] = 'P13_V1'
    rights_mode: Literal['SYNTHETIC_ONLY'] = 'SYNTHETIC_ONLY'
    state: Literal['ACTIVE', 'DISABLED', 'NOT_INITIALISED']
    max_hops: int = 2
    max_nodes: int = 50
    max_edges: int = 100
    max_candidate_rows: int = 1000
    real_sources: Literal['RIGHTS_BLOCKED'] = 'RIGHTS_BLOCKED'
    public_access: Literal['DISABLED'] = 'DISABLED'

class ReviewItem(StrictModel):
    edge_id: str
    revision_id: str
    revision_no: int
    status: Literal['PENDING', 'APPROVED', 'REJECTED', 'WITHDRAWN']
    available_at: datetime
    recorded_at: datetime | None = None
    recorded_late_seconds: int | None = None
    audit_flag: Literal['OK', 'RECORDED_LATE', 'RECORDED_BEFORE_AVAILABLE', 'UNRECORDED'] = 'UNRECORDED'
    reason: str

class ReviewEnvelope(StrictModel):
    schema_version: Literal['P13_V1'] = 'P13_V1'
    rights_mode: Literal['SYNTHETIC_ONLY'] = 'SYNTHETIC_ONLY'
    items: list[ReviewItem]
    truncated: bool

class RelationshipError(StrictModel):
    detail: dict[str, str]
