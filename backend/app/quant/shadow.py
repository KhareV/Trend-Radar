"""Private, fixture-only side-by-side candidate comparison."""
from __future__ import annotations

from dataclasses import dataclass
import math
from collections.abc import Mapping

from .attribution import ScoreAttribution
from .methods import CANDIDATE_COVERAGE_V1


@dataclass(frozen=True)
class ShadowRow:
    listing_id: str
    legacy_score: float | None
    candidate_score: float | None
    legacy_rank: float | None
    candidate_rank: float | None
    candidate_coverage: float


def _ranks(values: Mapping[str, float | None]) -> dict[str, float | None]:
    ranked = sorted((score, listing) for listing, score in values.items() if score is not None)
    if any(not math.isfinite(score) for score, _ in ranked):
        raise ValueError("non-finite score cannot be ranked")
    result: dict[str, float | None] = {listing: None for listing in values}
    index = 0
    while index < len(ranked):
        end = index + 1
        while end < len(ranked) and ranked[end][0] == ranked[index][0]:
            end += 1
        average = (index + 1 + end) / 2
        for _, listing in ranked[index:end]:
            result[listing] = average
        index = end
    return result


def shadow_compare(
    legacy: Mapping[str, float | None],
    candidate: Mapping[str, ScoreAttribution],
) -> tuple[ShadowRow, ...]:
    if set(legacy) != set(candidate):
        raise ValueError("legacy and candidate cohorts must be identical")
    if candidate:
        if any(value.listing_id != key or value.scan_run_id is None
               or value.method_id != CANDIDATE_COVERAGE_V1.method_id
               for key, value in candidate.items()):
            raise ValueError("shadow attribution listing, run or method mismatch")
        runs = {value.scan_run_id for value in candidate.values()}
        policies = {(value.policy_id, value.policy_hash, value.as_known_at)
                    for value in candidate.values()}
        if len(runs) != 1 or len(policies) != 1:
            raise ValueError("shadow rows must share one run, policy and as-known instant")
        cohorts = {value.cohort_digest for value in candidate.values()}
        if len(cohorts) != 1 or None in cohorts:
            raise ValueError("shadow rows must share one known cohort")
    scores = {key: item.total_score if item.eligible else None for key, item in candidate.items()}
    old_ranks, new_ranks = _ranks(legacy), _ranks(scores)
    return tuple(ShadowRow(
        listing_id=key, legacy_score=legacy[key], candidate_score=scores[key],
        legacy_rank=old_ranks[key], candidate_rank=new_ranks[key],
        candidate_coverage=candidate[key].eligible_weight,
    ) for key in sorted(legacy))
