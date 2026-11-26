"""P20_V1 content-free operational contracts; no predictive performance fields."""
from datetime import datetime, timedelta
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class OpsHealth(Strict):
    component: Literal["api", "configuration", "publication", "snapshot", "source_rights", "providers", "jobs", "backup", "monitor", "research", "assistant"]
    status: Literal["AVAILABLE", "DEGRADED", "UNAVAILABLE", "DISABLED", "UNCONFIGURED", "BLOCKED"]
    last_success: datetime | None
    latency: float | None = Field(default=None, ge=0, allow_inf_nan=False, description="Observed milliseconds; null when unmeasured.")
    coverage: dict[str, int | float | str | None] = Field(default_factory=dict, max_length=12)
    rights_mode: Literal["SYNTHETIC_ONLY", "UNCONFIGURED", "BLOCKED"]
    alert_level: Literal["INFO", "WARNING", "CRITICAL"]
    reason: str = Field(max_length=80, pattern=r"^[A-Z0-9_]+$")


    @field_validator("last_success")
    @classmethod
    def utc_success(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() != timedelta(0)):
            raise ValueError("UTC success instant required")
        return value


class HealthResponse(Strict):
    schema_version: Literal["P20_V1"] = "P20_V1"
    mode: Literal["DISPOSABLE_FIXTURE"] = "DISPOSABLE_FIXTURE"
    measured_at: datetime
    components: list[OpsHealth] = Field(max_length=16)
    production_authorization: Literal["BLOCKED"] = "BLOCKED"
    authentication: Literal["FIXTURE_CAPABILITY_ONLY_NOT_PRODUCTION_IDENTITY"] = "FIXTURE_CAPABILITY_ONLY_NOT_PRODUCTION_IDENTITY"
    infrastructure_not_predictive_validation: Literal[True] = True
    limits: dict[str, int] = Field(max_length=16)
    optional_components: dict[str, str] = Field(max_length=10)


class OpsErrorBody(Strict):
    schema_version: Literal["P20_V1"] = "P20_V1"
    code: str = Field(max_length=80, pattern=r"^[A-Z0-9_]+$")


class OpsErrorResponse(Strict):
    detail: OpsErrorBody


class VerifyJobRequest(Strict):
    idempotency_key: str = Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class VerifyJobResponse(Strict):
    schema_version: Literal["P20_V1"] = "P20_V1"
    job_id: str
    state: str
    real_scan: Literal[False] = False
