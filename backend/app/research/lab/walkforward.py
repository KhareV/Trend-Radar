"""P16 chronological splits. Everything is an index into the study's session list (0 .. n-1), so no calendar arithmetic can leak a boundary.

* The held-out TEST window is the last ``test_sessions`` sessions. Search segments end ``embargo`` sessions before it.
* A rebalance at session d labels (or trades) through session d + purge, purge = max(holding horizon, rebalance step) + 1. It belongs to a segment [a, b] only if d >= a and
  d + purge <= b: an observation whose outcome window reaches past the segment end is PURGED, so no training outcome overlaps the following segment.
* Validation segments must not overlap one another (step >= validation length), so a pooled validation series never counts a session twice.
"""
from __future__ import annotations

import math

from app.research.lab.contracts import LabError, MAX_FOLDS

MIN_REBALANCES = 3


def purge_length(holding_horizon: int, every_n: int) -> int:
    return max(holding_horizon, every_n) + 1


def decision_grid(n_sessions: int, every_n: int) -> list[int]:
    return list(range(0, n_sessions, every_n))


def admissible(grid: list[int], seg: tuple[int, int], purge: int) -> list[int]:
    a, b = seg
    return [d for d in grid if d >= a and d + purge <= b]


def build(n_sessions: int, plan: dict, *, purge_max: int) -> dict:
    """Folds, the pre-test pool and the test window, in session indices. ``purge_max`` is the largest purge among the candidates (so every candidate is safe)."""
    test_n, embargo = plan["test_sessions"], plan["embargo_sessions"]
    train_n, val_n, step = plan["train_sessions"], plan["validation_sessions"], plan["step_sessions"]
    if step < val_n:
        raise LabError("VALIDATION_SEGMENTS_OVERLAP", 422, "step_sessions must be at least validation_sessions")
    test_start = n_sessions - test_n
    pre_end = test_start - 1 - embargo
    if test_start <= 0 or pre_end < train_n + embargo + val_n:
        raise LabError("SPLIT_PLAN_INFEASIBLE", 422, f"{n_sessions} sessions cannot hold train {train_n}, embargo {embargo}, validation {val_n} and test {test_n}")
    folds = []
    val_start = train_n + embargo
    while val_start + val_n - 1 <= pre_end and len(folds) < MAX_FOLDS:
        train_end = val_start - embargo - 1
        train_start = 0 if plan["mode"] == "EXPANDING" else train_end - train_n + 1
        folds.append({"fold_id": f"F{len(folds) + 1}", "train": [train_start, train_end], "validation": [val_start, val_start + val_n - 1]})
        val_start += step
    if not folds:
        raise LabError("SPLIT_PLAN_INFEASIBLE", 422, "no fold fits before the test window")
    for f in folds:
        if not (f["train"][0] <= f["train"][1] < f["validation"][0] - embargo <= f["validation"][0]):
            raise LabError("SPLIT_NOT_CHRONOLOGICAL", 500)
    return {"folds": folds, "final_pool": [0, pre_end], "test": [test_start, n_sessions - 1], "embargo_sessions": embargo, "purge_max": purge_max}


def check_chronology(plan: dict) -> None:
    """Invariants a reviewer can rely on: segments are ordered, the test window starts after the pool plus its embargo, folds never reach into the test window."""
    t0 = plan["test"][0]
    if plan["final_pool"][1] + plan["embargo_sessions"] >= t0:
        raise LabError("TEST_WINDOW_NOT_EMBARGOED", 500)
    last = -1
    for f in plan["folds"]:
        if f["validation"][1] >= t0 - plan["embargo_sessions"] or f["validation"][0] <= last:
            raise LabError("SPLIT_NOT_CHRONOLOGICAL", 500)
        last = f["validation"][1]


def overlap_factor(holding_horizon: int, every_n: int) -> int:
    return max(1, math.ceil(holding_horizon / every_n))
