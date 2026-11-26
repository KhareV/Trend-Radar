"""OpenAPI-visible, additive P05 synthetic serving contract."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Candle(StrictModel):
    session_date: date
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    volume: float | None = None


class ServingItem(StrictModel):
    listing_id: str
    ticker: str
    name: str | None = None
    sector: str | None = None
    last_price: float | None = None
    rs_rank: float | None = None
    composite_score: float | None = None
    trend_template_pass: bool | None = None
    vcp_detected: bool | None = None
    rights_mode: Literal["SYNTHETIC_ONLY", "OWNER_PERSONAL_LOCAL"]
    chart: list[Candle] | None = None


class Quality(StrictModel):
    expected_count: int = Field(ge=0)
    accounted_count: int = Field(ge=0)
    eligible_count: int = Field(ge=0)


class Page(StrictModel):
    items: list[ServingItem]
    total_count: int = Field(ge=0)
    limit: int = Field(ge=1, le=1000)
    next_cursor: str | None
    order: Literal["asc", "desc"]


class ChartData(StrictModel):
    listing_id: str
    chart: list[Candle] | None


class EnvelopeBase(StrictModel):
    schema_version: Literal["P05_V1"]
    scan_run_id: str
    manifest_sha256: str
    universe_revision_id: str
    as_of_session_date: date
    published_at: datetime
    method_version: str
    provider_vintages: dict[str, str]
    rights_mode: Literal["SYNTHETIC_ONLY", "OWNER_PERSONAL_LOCAL"]
    source: Literal["LIVE"]
    quality: Quality

    @field_validator("published_at")
    @classmethod
    def require_offset(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("UTC offset required")
        return value


class LeaderboardEnvelope(EnvelopeBase):
    data: Page


class StockEnvelope(EnvelopeBase):
    data: ServingItem


class ChartEnvelope(EnvelopeBase):
    data: ChartData


class ServingStatus(StrictModel):
    schema_version: Literal["P05_V1"]
    mode: Literal["LIVE", "PARTIAL", "NO_DATA", "RIGHTS_BLOCKED"]
    scan_run_id: str | None
    rights_mode: Literal["SYNTHETIC_ONLY", "OWNER_PERSONAL_LOCAL", "UNKNOWN"]
    quality: Quality | None
    manifest_sha256: str | None = None
    published_at: datetime | None = None
    reason: str | None = None
