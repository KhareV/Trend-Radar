"""Torch-free pieces of the neural walk-forward protocol (docs/forecasting/preregistration-long-v4.json), kept here so the rules that prevent label leakage are unit-tested in the normal backend suite.
`tools/personal/nn_run.py` (isolated torch environment) imports these two functions; nothing else in the application uses them."""
from __future__ import annotations

import math

import numpy as np

H = 20          # label horizon in sessions: close(o+1) -> close(o+1+H)
EMBARGO = 1


def matured(origins: np.ndarray, s: int, h: int = H, embargo: int = EMBARGO) -> np.ndarray:
    """indices of origins whose label is fully observable strictly before session s, with `embargo` sessions of margin (same rule as longrun.Study.train)."""
    return np.where(np.asarray(origins) + 1 + h + embargo <= s)[0]


def rank_target(y: np.ndarray, m: np.ndarray, min_n: int = 20) -> tuple[np.ndarray, np.ndarray]:
    """unit-variance cross-sectional rank target over the eligible, finite set; returns (target, validity mask). Fewer than `min_n` valid names -> everything invalid."""
    ok = m & np.isfinite(y)
    t = np.zeros(y.shape, dtype=np.float32)
    n = int(ok.sum())
    if n < min_n:
        return t, np.zeros_like(ok)
    order = np.argsort(np.argsort(y[ok], kind="stable"), kind="stable")
    t[ok] = ((order + 0.5) / n - 0.5) * math.sqrt(12.0)
    return t, ok


RANK_TARGET_V2 = "RANK_TARGET_V2_AVERAGE_TIES"


def rank_target_v2(y: np.ndarray, m: np.ndarray, min_n: int = 20) -> tuple[np.ndarray, np.ndarray]:
    """FUTURE-VERSION target (audit 2026-11-24 I16): as `rank_target`, but tied outcomes share their AVERAGE rank, so the identity -> target map is
    invariant to row order (the legacy nested stable argsort gives equal outcomes different targets in input order). Same scale: with no ties it equals
    `rank_target` exactly. `rank_target` stays the registered construction of every existing study."""
    from scipy.stats import rankdata
    ok = m & np.isfinite(y)
    t = np.zeros(y.shape, dtype=np.float32)
    n = int(ok.sum())
    if n < min_n:
        return t, np.zeros_like(ok)
    r = rankdata(y[ok], method="average") - 1.0                    # 0-based average ranks
    t[ok] = ((r + 0.5) / n - 0.5) * math.sqrt(12.0)
    return t, ok
