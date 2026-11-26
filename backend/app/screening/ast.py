"""Typed public P08 API contracts; semantic validation lives in validator."""
from typing import Any, Literal
from pydantic import Field
from app.serving.contracts import StrictModel, ServingItem, EnvelopeBase


class Predicate(StrictModel):
    kind: Literal['predicate']
    field: str
    op: Literal['eq', 'in', 'gte', 'lte', 'between', 'is_missing', 'is_valid']
    value: Any = None
    unit: str | None = None


class Group(StrictModel):
    kind: Literal['group']
    op: Literal['and', 'or', 'not']
    children: list['Group | Predicate']


class Sort(StrictModel):
    field: str
    direction: Literal['asc', 'desc']


class Screen(StrictModel):
    version: Literal['P08_AST_V1']
    root: Group | Predicate
    sort: list[Sort] = Field(default_factory=lambda: [Sort(field='composite_score', direction='desc')])
    columns: list[str] = Field(default_factory=lambda: ['ticker', 'sector', 'last_price', 'rs_rank', 'composite_score'])
    limit: int = Field(default=10000, strict=True, ge=1, le=10000)
    rank_scope: Literal['UNIVERSE', 'SECTOR'] = 'UNIVERSE'


class EvaluationRequest(StrictModel):
    scan_run_id: str = Field(min_length=1, max_length=256)
    manifest_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    screen: Screen


class ScreenItem(StrictModel):
    item: ServingItem
    values: dict[str, str | bool | float | None]


class Result(StrictModel):
    screen_version: Literal['P08_AST_V1']
    rule_hash: str
    items: list[ScreenItem]
    total: int
    eligible: int
    excluded: int
    unknown: int
    columns: list[str]
    sort: list[Sort]
    limit: int
    rank_scope: Literal['UNIVERSE', 'SECTOR']
    rank_basis: str
    field_registry_version: Literal['P08_FIELDS_V1']


class ScreeningEnvelope(EnvelopeBase):
    data: Result


class ErrorDetail(StrictModel):
    schema_version: Literal['P05_V1']
    code: str


class ScreeningError(StrictModel):
    detail: ErrorDetail
