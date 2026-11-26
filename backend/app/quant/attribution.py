"""Deterministic shadow attribution, explicitly separate from legacy_v1."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_EVEN
from hashlib import sha256
import json

from .eligibility import EligibilityPolicy, evaluate_eligibility
from .methods import CANDIDATE_COVERAGE_V1, FACTOR_IDS, Methodology
from .types import FactorEvidence, FactorState


@dataclass(frozen=True)
class ScoreAttribution:
    method_id: str
    policy_id: str
    policy_hash: str
    scan_run_id: str | None
    listing_id: str | None
    cohort_digest: str | None
    as_known_at: str
    eligible_weight: float
    effective_weights: dict[str, float]
    contributions: dict[str, float]
    total_score: float | None
    unrounded_total: float | None
    rounding_residual: float | None
    eligible: bool
    missing_factors: tuple[str, ...]
    quality_reasons: tuple[str, ...]
    evidence_digest: str

    def as_dict(self) -> dict[str, object]:
        return {
            "method_id": self.method_id, "policy_id": self.policy_id,
            "policy_hash": self.policy_hash,
            "scan_run_id": self.scan_run_id, "listing_id": self.listing_id,
            "cohort_digest": self.cohort_digest, "as_known_at": self.as_known_at,
            "eligible_weight": self.eligible_weight,
            "effective_weights": self.effective_weights, "contributions": self.contributions,
            "total_score": self.total_score, "unrounded_total": self.unrounded_total,
            "rounding_residual": self.rounding_residual, "eligible": self.eligible,
            "missing_factors": list(self.missing_factors),
            "quality_reasons": list(self.quality_reasons), "evidence_digest": self.evidence_digest,
        }


def attribute_scores(
    evidence: tuple[FactorEvidence, ...],
    methodology: Methodology = CANDIDATE_COVERAGE_V1,
    policy: EligibilityPolicy = EligibilityPolicy(),
    *,
    as_known_at: datetime,
) -> ScoreAttribution:
    eligibility = evaluate_eligibility(evidence, methodology, policy, as_known_at=as_known_at)
    scan_run_id = evidence[0].scan_run_id if evidence else None
    listing_id = evidence[0].listing_id if evidence else None
    by_id = {item.factor_id: item for item in evidence}
    canonical = [by_id[factor_id].as_dict() for factor_id in FACTOR_IDS if factor_id in by_id]
    digest = sha256(json.dumps({"method": methodology.as_dict(), "policy": policy.version_id,
                                "as_known_at": as_known_at.isoformat(), "evidence": canonical},
                               sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    if eligibility.eligible_weight == 0:
        return ScoreAttribution(methodology.method_id, policy.version_id, policy.config_hash,
                                scan_run_id, listing_id, eligibility.cohort_digest,
                                as_known_at.isoformat(), 0.0, {}, {}, None, None, None,
                                False, eligibility.missing_factors, (eligibility.reason or "no valid factors",), digest)
    denominator = Decimal(str(eligibility.eligible_weight))
    effective: dict[str, float] = {}
    contributions: dict[str, float] = {}
    raw_total = Decimal(0)
    for factor_id in FACTOR_IDS:
        item = by_id.get(factor_id)
        if item is None or item.state is not FactorState.VALID:
            continue
        weight = Decimal(str(methodology.factor_weights[factor_id])) / denominator
        value = weight * Decimal(str(item.score))
        effective[factor_id] = float(weight)
        contributions[factor_id] = float(value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN))
        raw_total += value
    total = float(raw_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)) if eligibility.eligible else None
    residual = round(total - sum(contributions.values()), 6) if total is not None else None
    return ScoreAttribution(
        method_id=methodology.method_id, policy_id=policy.version_id, policy_hash=policy.config_hash,
        scan_run_id=scan_run_id, listing_id=listing_id,
        cohort_digest=eligibility.cohort_digest, as_known_at=as_known_at.isoformat(),
        eligible_weight=eligibility.eligible_weight, effective_weights=effective,
        contributions=contributions, total_score=total,
        unrounded_total=float(raw_total) if eligibility.eligible else None,
        rounding_residual=residual, eligible=eligibility.eligible,
        missing_factors=eligibility.missing_factors,
        quality_reasons=tuple([eligibility.reason] if eligibility.reason else
                              [f"{factor_id}:{by_id[factor_id].state.value}" if factor_id in by_id
                               else f"{factor_id}:ABSENT" for factor_id in eligibility.missing_factors]),
        evidence_digest=digest,
    )
