"""Versioned quantitative methodology and score-evidence contracts."""

from .attribution import ScoreAttribution, attribute_scores
from .eligibility import EligibilityPolicy, evaluate_eligibility
from .methods import FACTOR_IDS, LEGACY_V1, CANDIDATE_COVERAGE_V1, Methodology
from .oracles import relative_strength_raw, sharpe_like
from .types import FactorEvidence, FactorState

__all__ = [
    "FACTOR_IDS",
    "LEGACY_V1",
    "CANDIDATE_COVERAGE_V1",
    "EligibilityPolicy",
    "FactorEvidence",
    "FactorState",
    "Methodology",
    "ScoreAttribution",
    "attribute_scores",
    "evaluate_eligibility",
    "relative_strength_raw",
    "sharpe_like",
]
