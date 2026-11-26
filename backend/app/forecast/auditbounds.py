"""Bound on what correcting OUTCOMES could change in a paired absolute-error comparison, for FIXED forecasts.
For one stock-date with model forecast m, baseline forecast b and actual a (simple-return pp) the contribution to the paired advantage is c(a) = |b - a| - |m - a|. By the triangle inequality c(a) lies in [-d, +d] with d = |m - b|, for EVERY a.
If the true actual replaces the current one, the contribution moves from its current value c to some c' in [-d, +d], so the CHANGE lies in [-(d + c), +(d - c)]: it can be as large as 2d (when c is already at one end), never more.
Over a set of rows with date weights w (1 / (T n_t)), the paired gain G = sum(w c) after any correction of those rows lies in [G - sum(w (c + d)), G + sum(w (d - c))]; if EVERY row were wrong the gain lies in [-sum(w d), +sum(w d)].
This covers outcome corrections only; missing outcomes, changed eligibility and anything that alters model inputs are outside it."""
from __future__ import annotations

import numpy as np


def contribution(model, baseline, actual) -> np.ndarray:
    m, b, a = (np.asarray(x, float) for x in (model, baseline, actual))
    return np.abs(b - a) - np.abs(m - a)


def bounds(model, baseline, actual, weights, mask=None) -> dict:
    """gain G, and the exact range of the gain after ANY correction of the rows in `mask` (all rows when None)."""
    m, b, a, w = (np.asarray(x, float) for x in (model, baseline, actual, weights))
    c = contribution(m, b, a)
    d = np.abs(m - b)
    k = np.ones(len(c), bool) if mask is None else np.asarray(mask, bool)
    G = float((w * c).sum())
    down = float((w * k * (c + d)).sum())              # largest possible decrease of G
    up = float((w * k * (d - c)).sum())                # largest possible increase of G
    return {"gain": G, "min_gain_after_correction": G - down, "max_gain_after_correction": G + up, "max_decrease": down, "max_increase": up, "max_abs_change": max(up, down), "sum_w_d_over_selected": float((w * k * d).sum())}
