"""Fixture-only candidate eligibility with explicit as-known and cohort gates."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import math

from app.data.identity import require_utc
from .methods import CANDIDATE_COVERAGE_V1, CANDIDATE_MIN_LOOKBACK, FACTOR_IDS, Methodology
from .types import FactorEvidence, FactorState

MIN_LOOKBACK = CANDIDATE_MIN_LOOKBACK


@dataclass(frozen=True)
class EligibilityPolicy:
    policy_id: str = "coverage_weighted_v1"
    minimum_valid_weight: float = 0.60
    require_cohort: bool = True
    winsorization: str = "none"
    tie_policy: str = "average_rank"
    sector_comparability: str = "not_claimed"

    def __post_init__(self) -> None:
        if not 0 < self.minimum_valid_weight <= 1 or not math.isfinite(self.minimum_valid_weight):
            raise ValueError("minimum valid weight must be in (0,1]")
        if (not self.require_cohort or self.winsorization != "none"
                or self.tie_policy != "average_rank"
                or self.sector_comparability != "not_claimed"):
            raise ValueError("candidate policy supports only frozen cohort, no winsorization, average ties and unclaimed sector comparability")

    @property
    def config_hash(self) -> str:
        value = {
            "policy_id": self.policy_id,
            "minimum_valid_weight": self.minimum_valid_weight,
            "require_cohort": self.require_cohort,
            "winsorization": self.winsorization,
            "tie_policy": self.tie_policy,
            "sector_comparability": self.sector_comparability,
            "minimum_lookbacks": MIN_LOOKBACK,
        }
        return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    @property
    def version_id(self) -> str:
        return f"{self.policy_id}:{self.config_hash[:16]}"


@dataclass(frozen=True)
class EligibilityResult:
    eligible: bool
    eligible_weight: float
    missing_factors: tuple[str, ...]
    reason: str | None
    valid_count: int
    expected_count: int
    cohort_digest: str | None


def evaluate_eligibility(
    evidence: tuple[FactorEvidence, ...],
    methodology: Methodology = CANDIDATE_COVERAGE_V1,
    policy: EligibilityPolicy = EligibilityPolicy(),
    *,
    as_known_at: datetime,
) -> EligibilityResult:
    require_utc(as_known_at)
    if methodology.as_dict() != CANDIDATE_COVERAGE_V1.as_dict():
        raise ValueError("missingness eligibility belongs only to exact disabled candidate method")
    if not evidence:
        return EligibilityResult(False, 0.0, FACTOR_IDS, "no factor evidence", 0, len(FACTOR_IDS), None)
    ids = [item.factor_id for item in evidence]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate factor evidence")
    if set(ids) - set(FACTOR_IDS):
        raise ValueError("unknown factor evidence")
    runs = {item.scan_run_id for item in evidence}
    listings = {item.listing_id for item in evidence}
    methods = {item.method_id for item in evidence}
    cohorts = {item.cohort_digest for item in evidence if item.cohort_digest is not None}
    if len(runs) != 1 or len(listings) != 1 or methods != {methodology.method_id}:
        raise ValueError("mixed run, listing or methodology")
    if len(cohorts) > 1:
        raise ValueError("factor evidence requires one frozen cohort digest")
    by_id = {item.factor_id: item for item in evidence}
    valid = set()
    for factor_id, item in by_id.items():
        if item.state is not FactorState.VALID:
            continue
        if item.available_at is None or item.available_at > as_known_at:
            raise ValueError("future or unknown availability cannot be scored")
        if item.price_basis != methodology.price_basis or item.rights_mode != "SYNTHETIC_ONLY":
            raise ValueError("candidate price basis or rights invalid")
        if item.lookback_sessions is None or item.lookback_sessions < MIN_LOOKBACK[factor_id]:
            raise ValueError("valid factor has insufficient declared lookback")
        valid.add(factor_id)
    valid_weight = sum(methodology.factor_weights[factor_id] for factor_id in FACTOR_IDS if factor_id in valid)
    missing = tuple(factor_id for factor_id in FACTOR_IDS if factor_id not in valid)
    eligible = valid_weight + 1e-12 >= policy.minimum_valid_weight
    reason = None if eligible else f"valid factor weight {valid_weight:.6f} below {policy.minimum_valid_weight:.6f}"
    return EligibilityResult(eligible, valid_weight, missing, reason, len(valid), len(FACTOR_IDS),
                             next(iter(cohorts)) if cohorts else None)
