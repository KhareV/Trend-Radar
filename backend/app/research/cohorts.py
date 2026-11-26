"""P15 historical factor inputs and cohort ranks (``pit_core_v1``).

The factor arithmetic is NOT re-derived here: it calls the P04 oracle functions (``relative_strength_raw``, ``momentum_12_1``, ``high_proximity_score``) on the
as-known, split-reconstructed closes. A factor that cannot be computed is a state (the P04 ``FactorState`` vocabulary), never a neutral number. Ranks use the
frozen P04 tie policy (average rank) within the point-in-time cohort that is *rankable at that factor*, so a delisted or not-yet-listed security never takes
a place in someone else's cohort.
"""
from __future__ import annotations

import math
from typing import Sequence

from app.quant.oracles import high_proximity_score, momentum_12_1, relative_strength_raw
from app.quant.types import FactorState

WINDOW = 253                      # sessions needed by the longest factor (relative strength: 252 sessions back + the latest)
MIN_PERCENTILE_COHORT = 5
FACTORS = ("rs_raw", "momentum_12_1", "high_proximity", "excess_return_63")
FACTOR_LOOKBACK = {"rs_raw": 253, "momentum_12_1": 253, "high_proximity": 252, "excess_return_63": 64}


def _factor(fn, closes: Sequence[float]) -> tuple[FactorState, float | None, str | None]:
    try:
        value = fn(closes)
    except ValueError as exc:
        return FactorState.MISSING_INPUT, None, str(exc)[:120]
    return (FactorState.VALID, value, None) if math.isfinite(value) else (FactorState.MISSING_INPUT, None, "NONFINITE")


def compute_factors(closes: list[float], dates: list[str], expected_dates: list[str], bench: dict[str, float] | None, *, listed_sessions: int, history_truncated: bool = False) -> dict[str, dict]:
    """``expected_dates`` are the closed trading sessions since the listing began (oldest first, capped at the window). Absence inside them is MISSING_SESSIONS,
    not an interpolation; fewer sessions than a factor needs is INSUFFICIENT_HISTORY."""
    out: dict[str, dict] = {}
    have = dict(zip(dates, closes))
    stale = bool(expected_dates) and expected_dates[-1] not in have

    def blocked(factor: str) -> dict | None:
        need = FACTOR_LOOKBACK[factor]
        if listed_sessions < need and history_truncated:
            return {"state": FactorState.MISSING_INPUT.value, "value": None, "reason": "ARCHIVED_CALENDAR_STARTS_AFTER_LISTING"}      # the listing is older than the archive: its history is unknown, not short
        if listed_sessions < need:
            return {"state": FactorState.INSUFFICIENT_HISTORY.value, "value": None, "reason": f"{listed_sessions} sessions since listing; {need} needed"}
        if stale:
            return {"state": FactorState.STALE.value, "value": None, "reason": "NO_BAR_AT_DECISION_SESSION"}
        tail = [d for d in expected_dates[-need:] if d not in have]
        if tail:
            return {"state": FactorState.MISSING_INPUT.value, "value": None, "reason": f"MISSING_SESSIONS_IN_WINDOW:{len(tail)}"}
        return None

    for factor, fn in (("rs_raw", relative_strength_raw), ("momentum_12_1", momentum_12_1), ("high_proximity", high_proximity_score)):
        stop = blocked(factor)
        if stop:
            out[factor] = stop
            continue
        usable = [have[d] for d in expected_dates[-FACTOR_LOOKBACK[factor]:]]
        state, value, reason = _factor(fn, usable)
        out[factor] = {"state": state.value, "value": value, "reason": reason}
    stop = blocked("excess_return_63")
    if stop:
        out["excess_return_63"] = stop
    elif bench is None:
        out["excess_return_63"] = {"state": FactorState.MISSING_INPUT.value, "value": None, "reason": "BENCHMARK_UNAVAILABLE"}
    else:
        last, first = expected_dates[-1], expected_dates[-64]
        if last not in bench or first not in bench:
            out["excess_return_63"] = {"state": FactorState.MISSING_INPUT.value, "value": None, "reason": f"BENCHMARK_SESSION_MISSING:{last if last not in bench else first}"}
        else:
            try:
                value = (have[last] / have[first] - 1.0) - (bench[last] / bench[first] - 1.0)
                out["excess_return_63"] = {"state": FactorState.VALID.value, "value": value, "reason": None} if math.isfinite(value) else {"state": FactorState.MISSING_INPUT.value, "value": None, "reason": "NONFINITE"}
            except ZeroDivisionError:
                out["excess_return_63"] = {"state": FactorState.MISSING_INPUT.value, "value": None, "reason": "NONPOSITIVE_PRICE"}
    return out


def average_ranks_desc(values: dict[str, float]) -> dict[str, float]:
    """Rank 1 = highest. Ties share the average of the positions they occupy (the P04 frozen tie policy)."""
    ordered = sorted(values.items(), key=lambda kv: (-kv[1], kv[0]))
    ranks: dict[str, float] = {}
    i = 0
    while i < len(ordered):
        j = i + 1
        while j < len(ordered) and ordered[j][1] == ordered[i][1]:
            j += 1
        average = (i + 1 + j) / 2
        for key, _ in ordered[i:j]:
            ranks[key] = average
        i = j
    return ranks


def rank_cohorts(per_listing: dict[str, dict[str, dict]]) -> dict[str, dict]:
    """Per factor: the cohort is the set of listings with a VALID value for that factor at the decision time."""
    result: dict[str, dict] = {}
    for factor in FACTORS:
        valid = {l: f[factor]["value"] for l, f in per_listing.items() if f[factor]["state"] == FactorState.VALID.value}
        n = len(valid)
        if n == 0:
            result[factor] = {"cohort_size": 0, "state": "COHORT_EMPTY", "ranks": {}}
            continue
        ranks = average_ranks_desc(valid)
        pct_ok = n >= MIN_PERCENTILE_COHORT
        result[factor] = {"cohort_size": n, "state": "RANKED" if pct_ok else "COHORT_BELOW_MINIMUM_FOR_PERCENTILE",
                          "ranks": {l: {"rank": r, "percentile": ((n - r) / (n - 1) * 100.0) if pct_ok else None} for l, r in ranks.items()}}
    return result
