"""Honest historical evaluation of a signal against the forward targets, plus the sufficiency gate that decides whether a forecast may be estimated at all.

Everything here is gross of costs, on survivors only (the saved universe is today's constituents), over whatever history exists: results are EXPLORATORY and labelled so. Dates are spaced h sessions
apart so overlapping outcome windows are not counted as independent evidence."""
from __future__ import annotations

import math
from typing import Callable

from .targets import HORIZONS, MIN_NAMES, WARMUP_SESSIONS, Panel, relative_outcomes, required_sessions

Signal = Callable[[Panel, int], dict[str, float]]


def _ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(x: list[float], y: list[float]) -> float | None:
    if len(x) != len(y) or len(x) < 3:
        return None
    rx, ry = _ranks(x), _ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx == 0 or syy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / math.sqrt(sxx * syy)


def mom(lookback: int, skip: int = 0) -> Signal:
    """Price-only momentum: the return from session t-lookback to t-skip (close to close)."""
    def signal(panel: Panel, t: int) -> dict[str, float]:
        if t - lookback < 0:
            return {}
        out = {}
        for tk, c in panel.closes.items():
            a, b = c[t - lookback], c[t - skip]
            if a is not None and b is not None:
                out[tk] = b / a - 1.0
        return out
    signal.__name__ = f"mom_{lookback}" + (f"_skip{skip}" if skip else "")
    return signal


def sufficiency(n_sessions: int, n_names: int, h: int) -> dict:
    """Whether the history can support ESTIMATING a model (train + validation + locked test + embargo) for this horizon, with every reason stated."""
    need = required_sessions(h)
    reasons = []
    if n_sessions < need:
        reasons.append(f"{n_sessions} aligned sessions of history; a train / validation / locked-test split with a {WARMUP_SESSIONS}-session feature warm-up and embargo needs at least {need}")
    if n_names < MIN_NAMES:
        reasons.append(f"{n_names} securities with usable bars; a cross-sectional rank needs at least {MIN_NAMES}")
    return {"sufficient": not reasons, "sessions": n_sessions, "required_sessions": need, "names": n_names, "reasons": reasons}


MIN_EVAL_DATES = 6     # fewer independent dates than this give a t-statistic that means nothing (at 2 dates the 5% critical value is 12.7)


def evaluate_signal(panel: Panel, signal: Signal, horizon_id: str, first_t: int) -> dict:
    """Cross-sectional rank IC and top-vs-bottom quintile spread of `signal` against the universe-relative outcome, on dates spaced h sessions apart. Gross of costs; survivors only."""
    h = HORIZONS[horizon_id]
    ics, tops, bottoms, used = [], [], [], []
    t = first_t
    while t + h < len(panel.dates):
        out = relative_outcomes(panel, t, h)
        sig = signal(panel, t)
        names = [n for n in out if n in sig]
        if len(names) >= MIN_NAMES:
            ic = spearman([sig[n] for n in names], [out[n] for n in names])
            if ic is not None:
                ics.append(ic)
                used.append(t)
                order = sorted(names, key=lambda n: sig[n])
                q = max(1, len(order) // 5)
                tops.append(sum(out[n] for n in order[-q:]) / q)
                bottoms.append(sum(out[n] for n in order[:q]) / q)
        t += h
    n = len(ics)
    if n < MIN_EVAL_DATES:
        return {"signal": signal.__name__, "horizon": horizon_id, "dates": n, "status": "NOT_EVALUABLE", "reason": f"only {n} usable non-overlapping evaluation dates; at least {MIN_EVAL_DATES} are needed before any figure is shown"}
    mean = sum(ics) / n
    sd = math.sqrt(sum((i - mean) ** 2 for i in ics) / (n - 1))
    return {"signal": signal.__name__, "horizon": horizon_id, "status": "EXPLORATORY_UNVERIFIED", "dates": n, "first_decision_session": panel.dates[used[0]], "last_decision_session": panel.dates[used[-1]], "mean_rank_ic": round(mean, 4), "ic_std": round(sd, 4),
            "ic_t_stat": round(mean / (sd / math.sqrt(n)), 2) if sd > 0 else None, "ic_positive_share": round(sum(1 for i in ics if i > 0) / n, 3),
            "top_quintile_mean_relative_return": round(sum(tops) / n, 5), "bottom_quintile_mean_relative_return": round(sum(bottoms) / n, 5),
            "top_minus_bottom": round(sum(tops) / n - sum(bottoms) / n, 5),
            "caveats": ["gross of transaction costs and slippage", "survivors only: today's constituents, delisted names are absent", "one market regime in the available history",
                        "price basis is provider-adjusted, not exchange quotes", f"{n} non-overlapping dates on one fixed grid of start dates: small samples; not evidence of skill"]}
