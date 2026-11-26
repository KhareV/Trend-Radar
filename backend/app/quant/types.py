"""Traceable candidate factor evidence; missing values never become neutral scores."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
import math
import re
from typing import Any

from app.data.identity import require_utc


class FactorState(StrEnum):
    VALID = "VALID"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
    MISSING_INPUT = "MISSING_INPUT"
    STALE = "STALE"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    INELIGIBLE = "INELIGIBLE"


def p03_storage_state(state: FactorState) -> str:
    """Explicit adapter to P03's narrower, frozen factor-state vocabulary.

    Candidate scores are still barred from P03 publication. INELIGIBLE is a
    member disposition; its factor placeholder is MISSING with a reason.
    """
    return {
        FactorState.VALID: "VALID",
        FactorState.INSUFFICIENT_HISTORY: "INSUFFICIENT",
        FactorState.MISSING_INPUT: "MISSING",
        FactorState.STALE: "STALE",
        FactorState.PROVIDER_ERROR: "ERROR",
        FactorState.INELIGIBLE: "MISSING",
    }[state]


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, kw_only=True)
class FactorEvidence:
    scan_run_id: str
    listing_id: str
    method_id: str
    factor_id: str
    state: FactorState
    score: float | None = None
    raw_value: float | None = None
    normalized_value: float | None = None
    lookback_sessions: int | None = None
    input_digest: str | None = None
    available_at: datetime | None = None
    price_basis: str | None = None
    source_vintage: str | None = None
    cohort_digest: str | None = None
    rights_mode: str = "SYNTHETIC_ONLY"
    reason: str | None = None

    def __post_init__(self) -> None:
        if not all((self.scan_run_id, self.listing_id, self.method_id, self.factor_id)):
            raise ValueError("run, listing, method and factor IDs required")
        if self.rights_mode != "SYNTHETIC_ONLY":
            raise ValueError("candidate evidence has fixture rights only")
        for name in ("raw_value", "normalized_value", "score"):
            value = getattr(self, name)
            if value is not None and not math.isfinite(value):
                raise ValueError(f"{name} must be finite when present")
        if self.score is not None and not 0 <= self.score <= 100:
            raise ValueError("score must be between 0 and 100")
        if self.available_at is not None:
            require_utc(self.available_at)
        if self.state is FactorState.VALID:
            if self.score is None:
                raise ValueError("VALID evidence requires a score")
            if (not self.input_digest or not _SHA256.fullmatch(self.input_digest)
                    or not self.lookback_sessions or self.lookback_sessions <= 0
                    or self.available_at is None or not self.price_basis
                    or not self.source_vintage or not self.cohort_digest):
                raise ValueError("VALID evidence requires dated input provenance and cohort")
        else:
            if self.score is not None:
                raise ValueError("non-VALID evidence cannot carry a score")
            if not self.reason:
                raise ValueError("non-VALID evidence requires a reason")

    def as_dict(self) -> dict[str, Any]:
        return {
            "scan_run_id": self.scan_run_id, "listing_id": self.listing_id,
            "method_id": self.method_id, "factor_id": self.factor_id,
            "state": self.state.value, "score": self.score, "raw_value": self.raw_value,
            "normalized_value": self.normalized_value, "lookback_sessions": self.lookback_sessions,
            "input_digest": self.input_digest,
            "available_at": self.available_at.isoformat() if self.available_at else None,
            "price_basis": self.price_basis, "source_vintage": self.source_vintage,
            "cohort_digest": self.cohort_digest, "rights_mode": self.rights_mode,
            "reason": self.reason,
        }
