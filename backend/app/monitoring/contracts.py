"""P14 typed, allowlisted rule DSL and OpenAPI-visible contracts. A rule is DATA: no expression language, no free text, no private notes."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from typing import Annotated, Literal, Union

from pydantic import Field, field_validator

from app.serving.contracts import StrictModel

API = "P14_V1"
RULE_SCHEMA = "P14_RULES_V1"
ID = r"^[A-Za-z0-9_.:-]{1,64}$"
FLAGS = ("trend_template", "vcp")                       # P09 setup criteria ids; the only boolean technical states a rule may name
RULE_STATUSES = ("MET", "NOT_MET", "TRIGGERED", "NOT_TRIGGERED", "UNKNOWN")
CHANNELS = ("EMAIL", "PUSH", "WEBHOOK")
DELIVERY_MODES = ("IN_APP", *CHANNELS)
CATALYST_STATES = ("CONFIRMED", "ESTIMATED", "UNVERIFIED", "RESCHEDULED", "CANCELLED", "SUPERSEDED")
EVENT_TYPES = ("QUARTERLY_RESULTS", "ANNUAL_RESULTS", "GUIDANCE", "CAPITAL_ALLOCATION", "MERGER_ACQUISITION", "MANAGEMENT_CHANGE", "ORDER_WIN", "CONTRACT",
               "OWNERSHIP", "LITIGATION", "GOVERNANCE", "CORPORATE_ACTION", "POLICY")


EventTypeName = Literal["QUARTERLY_RESULTS", "ANNUAL_RESULTS", "GUIDANCE", "CAPITAL_ALLOCATION", "MERGER_ACQUISITION", "MANAGEMENT_CHANGE", "ORDER_WIN", "CONTRACT",
                       "OWNERSHIP", "LITIGATION", "GOVERNANCE", "CORPORATE_ACTION", "POLICY"]


class ScoreChange(StrictModel):
    """``composite_score``: points on the frozen legacy scale; ``composite_rank``: positions in the eligible scored cohort (IMPROVE = a smaller rank number)."""
    kind: Literal["SCORE_CHANGE"]
    metric: Literal["composite_score", "composite_rank"]
    direction: Literal["IMPROVE", "DETERIORATE", "ANY"]
    min_abs_change: float = Field(gt=0, le=100_000)


class LevelCross(StrictModel):
    kind: Literal["LEVEL"]
    metric: Literal["composite_score", "composite_rank"]
    op: Literal["GTE", "LTE"]
    level: float = Field(ge=-1_000_000, le=1_000_000)


class RuleState(StrictModel):
    """A P09 setup criterion (trend template, VCP, moving-average, invalidation) moving to a named status between two comparable generations."""
    kind: Literal["RULE_STATE"]
    criterion_id: str = Field(pattern=ID)
    to: Literal["MET", "NOT_MET", "TRIGGERED", "NOT_TRIGGERED"]


class RiskChange(StrictModel):
    """Relative change of a P09 risk metric: liquidity (estimated_turnover_20) or volatility (volatility_63)."""
    kind: Literal["RISK_CHANGE"]
    metric: Literal["estimated_turnover_20", "average_volume_20", "volatility_63"]
    direction: Literal["RISE", "FALL"]
    min_pct: float = Field(gt=0, le=1000)


class FactorStatus(StrictModel):
    """A legacy_v1 factor leaving the VALID state: a data-health transition, never a price signal."""
    kind: Literal["FACTOR_STATUS"]
    factor_id: str = Field(pattern=ID)
    to: Literal["VALID", "MISSING", "INSUFFICIENT", "STALE", "ERROR"]


class CatalystWithin(StrictModel):
    kind: Literal["CATALYST_WITHIN"]
    days: int = Field(ge=1, le=90)
    event_types: list[EventTypeName] | None = Field(default=None, max_length=13)
    min_confidence: Literal["ESTIMATED", "CONFIRMED"] = "ESTIMATED"


class CatalystChange(StrictModel):
    kind: Literal["CATALYST_CHANGE"]
    changes: list[Literal["RESCHEDULED", "CANCELLED", "CONFIRMED"]] = Field(min_length=1, max_length=3)


class ContextEvent(StrictModel):
    """A newly available, point-in-time-eligible, confirmed-source event for the issuer (never an unverified report)."""
    kind: Literal["CONTEXT_EVENT"]
    event_types: list[EventTypeName] | None = Field(default=None, max_length=13)


Condition = Annotated[Union[ScoreChange, LevelCross, RuleState, RiskChange, FactorStatus, CatalystWithin, CatalystChange, ContextEvent], Field(discriminator="kind")]
TECHNICAL_KINDS = {"SCORE_CHANGE", "LEVEL", "RULE_STATE", "RISK_CHANGE", "FACTOR_STATUS"}
CONTEXT_KINDS = {"CATALYST_WITHIN", "CATALYST_CHANGE", "CONTEXT_EVENT"}


class AlertRule(StrictModel):
    """``watchlist_id, rule_id, condition, first_crossing, debounce, rearm, source_cutoff`` plus scope, cooldown and delivery mode."""
    schema_version: Literal["P14_RULES_V1"] = RULE_SCHEMA
    rule_id: str = Field(pattern=ID)
    watchlist_id: str = Field(pattern=ID)
    thesis_id: str | None = Field(default=None, pattern=ID)             # an opaque reference only: the thesis text never leaves the browser
    listing_ids: list[str] = Field(min_length=1, max_length=200)
    condition: Condition
    first_crossing: bool = True
    debounce_sessions: int = Field(default=0, ge=0, le=30)
    cooldown_sessions: int = Field(default=0, ge=0, le=60)
    rearm: Literal["ON_STATE_CHANGE", "AFTER_COOLDOWN"] = "ON_STATE_CHANGE"
    source_cutoff: datetime | None = None
    delivery_mode: Literal["IN_APP", "EMAIL", "PUSH", "WEBHOOK"] = "IN_APP"

    @field_validator("listing_ids")
    @classmethod
    def listings(cls, value: list[str]) -> list[str]:
        if any(not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", v) for v in value):
            raise ValueError("listing ids are canonical identifiers, not names")
        return sorted(set(value))

    @field_validator("source_cutoff")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset().total_seconds() != 0):
            raise ValueError("UTC offset-aware source_cutoff required")
        return value

    def canonical(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False)

    @property
    def rule_hash(self) -> str:
        return hashlib.sha256(self.canonical().encode()).hexdigest()

    @property
    def technical(self) -> bool:
        return self.condition.kind in TECHNICAL_KINDS


# ---- API ----------------------------------------------------------------------------------------------------------------------
class WatchedListing(StrictModel):
    listing_id: str = Field(pattern=ID)


class WatchlistRef(StrictModel):
    """Only identifiers leave the browser: no name, tag, note or thesis text."""
    watchlist_id: str = Field(pattern=ID)
    listing_ids: list[Annotated[str, Field(pattern=ID)]] = Field(max_length=200)


MAX_DISTINCT_LISTINGS = 200


def _check_distinct(lists: list) -> list:
    if len({l for w in lists for l in w.listing_ids}) > MAX_DISTINCT_LISTINGS:
        raise ValueError("too many distinct listings in one request")
    return lists


class RulesRequest(StrictModel):
    rules: list[AlertRule] = Field(max_length=100)


class EvaluateRequest(StrictModel):
    watchlists: list[WatchlistRef] = Field(max_length=20)
    include_context: bool = True

    @field_validator("watchlists")
    @classmethod
    def distinct(cls, value):
        return _check_distinct(value)


class ConsentRequest(StrictModel):
    channel: Literal["EMAIL", "PUSH", "WEBHOOK"]
    state: Literal["GRANTED", "WITHDRAWN"]
    destination: str | None = Field(default=None, max_length=200)
    statement_version: str = Field(default="P14_CONSENT_V1", pattern=r"^P14_CONSENT_V[0-9]{1,3}$")


class AlertAction(StrictModel):
    action: Literal["ACKNOWLEDGE", "DISMISS"]


class DeliveryRequest(StrictModel):
    limit: int = Field(default=20, ge=1, le=100)
