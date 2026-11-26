"""P01 source-use decisions. Absence of a grant is a denial, never a licence.

Records describe reviewed permissions; they do not assert that a provider contract
has been signed. No real-provider grants are shipped with this application.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from app.data.identity import require_utc


class Operation(str, Enum):
    INGEST = "ingest"
    RETAIN = "retain"
    INTERNAL_CALCULATION = "internal_calculation"
    DISPLAY = "display"
    PUBLIC_SNAPSHOT = "public_snapshot"
    REDISTRIBUTE = "redistribute"
    THIRD_PARTY_AI = "third_party_ai"
    HISTORICAL_RESEARCH = "historical_research"
    DERIVED_DATA = "derived_data"
    EXTERNAL_ALERT = "external_alert"


class Decision(str, Enum):
    ALLOW = "ALLOW"
    DENY = "DENY"


@dataclass(frozen=True)
class RightsRecord:
    rights_id: str
    provider: str
    dataset: str
    jurisdiction: str
    operation: Operation
    asset_field: str
    agreement_ref: str
    agreement_version: str
    permitted: bool
    reviewed_at: datetime
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    retention_until: datetime | None = None
    review_due: datetime | None = None

    def __post_init__(self) -> None:
        if not all((self.rights_id, self.provider, self.dataset, self.jurisdiction,
                    self.asset_field, self.agreement_ref, self.agreement_version)):
            raise ValueError("complete rights scope and agreement reference required")
        for value in (self.reviewed_at, self.expires_at, self.revoked_at,
                      self.retention_until, self.review_due):
            if value is not None:
                require_utc(value)


@dataclass(frozen=True)
class RightsDecision:
    decision: Decision
    reason: str
    rights_id: str | None
    agreement_ref: str | None
    review_due: datetime | None


class RightsRegistry:
    def __init__(self, records: tuple[RightsRecord, ...] = ()) -> None:
        self.records = records
        ids = [r.rights_id for r in records]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate rights IDs")

    def decide(self, *, provider: str, dataset: str, jurisdiction: str,
               operation: Operation, asset_field: str, at: datetime) -> RightsDecision:
        require_utc(at)
        matches = [r for r in self.records if (r.provider, r.dataset, r.jurisdiction,
                   r.operation, r.asset_field) == (provider, dataset, jurisdiction,
                   operation, asset_field) and r.reviewed_at <= at]
        if not matches:
            return RightsDecision(Decision.DENY, "UNKNOWN_RIGHTS", None, None, None)
        # Multiple applicable records are not silently merged into a grant.
        if len(matches) != 1:
            return RightsDecision(Decision.DENY, "CONFLICTING_RIGHTS", None, None, None)
        record = matches[0]
        reason = "GRANTED"
        if not record.permitted:
            reason = "EXPLICIT_DENIAL"
        elif record.revoked_at is not None and record.revoked_at <= at:
            reason = "REVOKED"
        elif record.expires_at is not None and record.expires_at <= at:
            reason = "EXPIRED"
        elif record.retention_until is not None and operation == Operation.RETAIN and record.retention_until <= at:
            reason = "RETENTION_EXPIRED"
        return RightsDecision(Decision.ALLOW if reason == "GRANTED" else Decision.DENY,
                              reason, record.rights_id, record.agreement_ref, record.review_due)
