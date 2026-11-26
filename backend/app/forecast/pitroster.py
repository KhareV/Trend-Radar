"""STRICT point-in-time universe and peer denominators (audit 2026-11-24 I06). Versioned interface for FUTURE studies: PIT_ROSTER_V1.

The legacy panel (bhavpanel.build_panel) keeps a listing when it EVER ranks in the liquid top at any date and its last-minus-first index span is >= 120;
panelfeat.compute then measures breadth over that retained panel. Both use the future: a later liquid entrant, or later liquidity of an existing name,
changes which names exist at earlier dates and the denominator of every date-level peer feature. The frozen studies keep that construction (it is part
of their registered method); this module is the as-of alternative and its adoption boundary is: new candidates only, never a re-run of a frozen study.

At an origin session s, using ONLY bars at sessions <= s (and the trailing median of traded value through s-1, as the legacy ranking does):
  * member  : rank of the trailing median traded value at s < liquid_top, and OBSERVED trading days in [first seen, s] >= min_observed
              (observed bars, not the index span: a listing with gaps needs more calendar time);
  * evidence: per member the elapsed listing span, the observed days, whether the listing date is left-censored by the archive start
              (span unknown) and whether the name stopped trading before s (delisting/suspension seen only as missing bars);
  * peers   : breadth and any other date-level peer statistic are computed over the members at s only."""
from __future__ import annotations

import numpy as np
import pandas as pd

VERSION = "PIT_ROSTER_V1"


def trailing_value_median(value: np.ndarray, trailing: int = 60) -> np.ndarray:
    """N x D median of traded value over the `trailing` sessions BEFORE each session (shift 1), min 67% present: the legacy liquidity measure, causal."""
    return pd.DataFrame(value.T).rolling(trailing, min_periods=int(0.67 * trailing)).median().shift(1).to_numpy().T


def roster_at(value: np.ndarray, s: int, liquid_top: int = 700, min_observed: int = 120, trailing: int = 60, archive_first: int = 0, stale_after: int = 20) -> dict:
    """members and evidence at session s from bars at sessions <= s only (the columns after s are never read)."""
    v = np.array(value[:, : s + 1], dtype=float)                        # an explicit copy: nothing after s can influence the result
    med = trailing_value_median(v, trailing)[:, s]
    present = np.isfinite(v)
    finite = np.isfinite(med)
    order = np.argsort(-np.where(finite, med, -np.inf), kind="mergesort")
    rank = np.full(v.shape[0], np.inf)
    rank[order[: int(finite.sum())]] = np.arange(int(finite.sum()))
    observed = present.sum(axis=1)
    first = np.where(present.any(axis=1), present.argmax(axis=1), -1)
    last = np.where(present.any(axis=1), s - np.argmax(present[:, ::-1], axis=1), -1)
    members = np.where((rank < liquid_top) & (observed >= min_observed))[0]
    ev = {int(a): {"rank": int(rank[a]), "observed_days": int(observed[a]), "listing_span_sessions": int(s - first[a]), "listing_left_censored": bool(first[a] <= archive_first),
                   "last_bar_session": int(last[a]), "stopped_trading_before_origin": bool(s - last[a] > stale_after)} for a in members}
    grade = "OBSERVED_EXCHANGE_FILES" if not any(e["listing_left_censored"] for e in ev.values()) else "OBSERVED_WITH_LEFT_CENSORED_LISTINGS"
    return {"version": VERSION, "origin_session": int(s), "members": members, "evidence": ev, "evidence_grade": grade,
            "unknowns": {"left_censored_listings": sorted(a for a, e in ev.items() if e["listing_left_censored"]), "stopped_before_origin": sorted(a for a, e in ev.items() if e["stopped_trading_before_origin"])}}


def peer_breadth(mom: np.ndarray, roster: dict) -> float | None:
    """share of the roster's members with a positive momentum value at the roster's origin, over members with a finite value (None if none)."""
    s, m = roster["origin_session"], roster["members"]
    x = mom[m, s] if len(m) else np.array([])
    x = x[np.isfinite(x)]
    return float((x > 0).mean()) if len(x) else None


def legacy_keep(value: np.ndarray, liquid_top: int = 700, min_sessions: int = 120, trailing: int = 60) -> np.ndarray:
    """the LEGACY whole-history retention rule of bhavpanel.build_panel, reproduced for characterisation tests: ever in the top at any date, and
    last-minus-first observed index span >= min_sessions. It reads every session, including those after any origin."""
    med = trailing_value_median(value, trailing)
    rank = np.where(np.isfinite(med), (-np.nan_to_num(med, nan=-1.0)).argsort(axis=0).argsort(axis=0), np.inf)
    present = np.isfinite(value)
    first = present.argmax(axis=1)
    last = value.shape[1] - 1 - np.argmax(present[:, ::-1], axis=1)
    return np.array([a for a in range(value.shape[0]) if present[a].any() and (rank[a] < liquid_top).any() and (last[a] - first[a]) >= min_sessions])
