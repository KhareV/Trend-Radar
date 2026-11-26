"""Observability of a holding-period path and its terminal value (audit 2026-11-24 I02). Versioned interface PATH_OBSERVATION_V1, for FUTURE
evaluation and for diagnostics on disposable fixtures. It never changes the frozen confirmation scorer.

The frozen rule (distconfirm.read_outcomes, the v13 definition) converts a missing daily log return to zero before its |r| > 0.35 'clean' test, so a
missing interior close hides BOTH adjacent returns: "clean" there means "no OBSERVED move above the threshold", not "a complete calm path". This module
keeps the states apart:
  endpoints_observed   entry open (t+1) and exit close (t+H) both present
  full_path_observed   every close of the window present
  missing_interior     sessions of the window with no close (after the first, before the exit)
  observed_breach      an |r| > cap between two CONSECUTIVE observed closes
  undetectable_span    a gap whose spanning move (first close after the gap / last close before it) exceeds the cap: a breach may hide inside it
  terminal             OBSERVED (exit close present) | UNRESOLVED_EXIT (no exit close) | NO_ENTRY (no entry open)
  terminal_proceeds    KNOWN (exit close observed) | UNKNOWN (unresolved: no value is imputed)
  legacy_clean         exactly the frozen rule's flag, for comparison
plus the price basis, the corporate-action vintage of the series and whether a later vintage re-based the window (basis_changed_after_origin)."""
from __future__ import annotations

import math

import numpy as np

VERSION = "PATH_OBSERVATION_V1"
CAP = 0.35


def legacy_clean(close: np.ndarray, cap: float = CAP) -> bool:
    """the frozen flag (distconfirm.read_outcomes): missing daily log returns count as zero."""
    with np.errstate(all="ignore"):
        lr = np.diff(np.log(close))
    return not bool((np.abs(np.nan_to_num(lr, nan=0.0)) > cap).any())


def observe(close: np.ndarray, entry_open: float, exit_index: int, *, cap: float = CAP, price_basis: str = "UNKNOWN", action_vintage: str | None = None,
            later_close: np.ndarray | None = None, later_vintage: str | None = None) -> dict:
    """`close` covers the window (for the confirmation: t-21..t+21), `exit_index` is the exit close's position in it; `later_close` is the same window
    from a later corporate-action vintage, if one exists."""
    c = np.asarray(close, dtype=float)
    ok = np.isfinite(c) & (c > 0)
    idx = np.where(ok)[0]
    breach = undetect = False
    for a, b in zip(idx[:-1], idx[1:]):
        move = abs(math.log(c[b] / c[a]))
        if b == a + 1:
            breach |= move > cap
        else:
            undetect |= move > cap
    interior = [int(k) for k in range(1, len(c)) if not ok[k] and k != exit_index] if len(c) else []
    has_entry = bool(np.isfinite(entry_open) and entry_open > 0)
    has_exit = bool(0 <= exit_index < len(c) and ok[exit_index])
    terminal = "NO_ENTRY" if not has_entry else ("OBSERVED" if has_exit else "UNRESOLVED_EXIT")
    rebased = None
    if later_close is not None:
        lc = np.asarray(later_close, dtype=float)
        both = ok & np.isfinite(lc) & (lc > 0)
        r = lc[both] / c[both]
        rebased = bool(len(r) > 1 and (r.max() / r.min() - 1.0) > 1e-9)          # a non-constant ratio: the later vintage changed returns inside the window
    return {"version": VERSION, "endpoints_observed": has_entry and has_exit, "full_path_observed": bool(ok.all()), "missing_interior": interior,
            "observed_breach": breach, "undetectable_span": undetect, "terminal": terminal, "terminal_proceeds": "KNOWN" if terminal == "OBSERVED" else "UNKNOWN",
            "executable_entry": "OPEN_T_PLUS_1" if has_entry else None, "executable_exit": "CLOSE_T_PLUS_H" if has_exit else None,
            "legacy_clean": legacy_clean(c, cap), "price_basis": price_basis, "action_vintage": action_vintage,
            "later_vintage": later_vintage, "basis_changed_after_origin": rebased}
