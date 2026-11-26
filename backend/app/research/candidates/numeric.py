"""P18 deterministic numerics: robust clipped normalisation, sector-relative cross-sections, tied ranks and ridge regression. Pure Python, fixed operation order, no I/O.

Why pure Python: a model fitted here is serialised and later rehydrated; fixed-order IEEE arithmetic makes refits and repeated inference bit-identical on one runtime without a BLAS
thread-scheduling dependency. Missing inputs are ``None`` and stay ``None``: nothing in this module replaces a missing value by 0, 50 or a neutral score.
"""
from __future__ import annotations

import math
from typing import Sequence

from app.research.lab import stats

MAD_TO_SIGMA = 1.4826
MEANABS_TO_SIGMA = 1.2533


def finite(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def median(xs: Sequence[float]) -> float:
    s = sorted(xs)
    n = len(s)
    if n == 0:
        raise ValueError("median of nothing")
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def mean(xs: Sequence[float]) -> float:
    return math.fsum(xs) / len(xs)


def rank_pct(xs: Sequence[float]) -> list[float]:
    """Average-rank percentile in (0, 1): tied values share one rank, so the result does not depend on input order."""
    n = len(xs)
    return [(r - 0.5) / n for r in stats.average_ranks(list(xs))] if n else []


def robust_z(values: Sequence[float | None], clip_c: float) -> tuple[list[float | None], str]:
    """(x - median) / (1.4826 * MAD), clipped to +-clip_c. Fewer than two finite values -> COHORT_TOO_SMALL; a constant cross-section -> DEGENERATE_SCALE. Both return all-None
    (never zeros). When MAD is 0 but the values differ (at least half are tied) the scaled mean absolute deviation is used instead; this is recorded as ``MEANABS_FALLBACK``."""
    present = [v for v in values if finite(v)]
    if len(present) < 2:
        return [None] * len(values), "COHORT_TOO_SMALL"
    med = median(present)
    mad = median([abs(v - med) for v in present]) * MAD_TO_SIGMA
    state = "OK"
    scale = mad
    if scale == 0:
        scale = mean([abs(v - med) for v in present]) * MEANABS_TO_SIGMA
        state = "MEANABS_FALLBACK"
    if scale == 0:
        return [None] * len(values), "DEGENERATE_SCALE"
    return [None if not finite(v) else max(-clip_c, min(clip_c, (v - med) / scale)) for v in values], state


def sector_relative(ids: Sequence[str], sectors: dict[str, str | None], values: dict[str, float | None], *, clip_c: float, min_cohort: int, sector_policy: str, mode: str = "z") -> tuple[dict[str, float | None], dict[str, str], dict[str, int]]:
    """One factor on one decision date. Returns (z by listing, reason by listing for every listing without z, cohort size by group).
    ``mode='rank'`` returns tie-averaged percentile ranks instead of clipped z. SECTOR_RELATIVE: z is computed inside the listing's sector as known at the cutoff; an unmapped listing, a sector with fewer than ``min_cohort`` present values (this includes a
    single member) or a degenerate sector is suppressed with an explicit reason. CROSS_SECTION_ONLY: one group, same suppression rules."""
    groups: dict[str, list[str]] = {}
    reasons: dict[str, str] = {}
    for lid in ids:
        if sector_policy == "SECTOR_RELATIVE":
            sec = sectors.get(lid)
            if sec is None:
                reasons[lid] = "SECTOR_UNMAPPED"
                continue
        else:
            sec = "ALL"
        groups.setdefault(sec, []).append(lid)
    out: dict[str, float | None] = {lid: None for lid in ids}
    sizes: dict[str, int] = {}
    for sec in sorted(groups):
        members = sorted(groups[sec])
        present = [m for m in members if finite(values.get(m))]
        sizes[sec] = len(present)
        for m in members:
            if m not in present:
                reasons[m] = "FACTOR_MISSING"
        if len(present) < min_cohort:
            for m in present:
                reasons[m] = "COHORT_TOO_SMALL"
            continue
        if mode == "rank":
            z, state = rank_pct([values[m] for m in present]), "OK"
        else:
            z, state = robust_z([values[m] for m in present], clip_c)
        for m, v in zip(present, z):
            if v is None:
                reasons[m] = state
            else:
                out[m] = v
    return out, reasons, sizes


# ---------------------------------------------------------------------------------------------------------------- ridge
def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gauss-Jordan with partial pivoting, fixed order. ``a`` is symmetric positive definite for alpha > 0, so a vanishing pivot means corruption, not a modelling choice."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: (abs(m[r][col]), -r))
        if abs(m[piv][col]) < 1e-12:
            raise ValueError("SINGULAR_SYSTEM")
        m[col], m[piv] = m[piv], m[col]
        d = m[col][col]
        m[col] = [x / d for x in m[col]]
        for r in range(n):
            if r != col and m[r][col] != 0.0:
                f = m[r][col]
                m[r] = [x - f * y for x, y in zip(m[r], m[col])]
    return [m[i][n] for i in range(n)]


def ridge_fit(rows: Sequence[Sequence[float]], y: Sequence[float], alpha: float) -> dict:
    """Training-only ridge: column means/standard deviations and the intercept come from ``rows``/``y`` alone. A column with zero training variance gets a zero coefficient and is
    reported (``constant_columns``). Objective: mean squared error + alpha * ||w||^2 on standardised columns."""
    n = len(rows)
    if n < 2 or n != len(y) or not all(finite(v) for r in rows for v in r) or not all(finite(v) for v in y):
        raise ValueError("TRAINING_SAMPLE_INVALID")
    p = len(rows[0])
    means = [mean([r[j] for r in rows]) for j in range(p)]
    sds = []
    for j in range(p):
        var = math.fsum((r[j] - means[j]) ** 2 for r in rows) / (n - 1)
        sds.append(math.sqrt(var))
    constant = [j for j in range(p) if sds[j] < 1e-12]
    scales = [1.0 if j in constant else sds[j] for j in range(p)]
    z = [[0.0 if j in constant else (r[j] - means[j]) / scales[j] for j in range(p)] for r in rows]
    ymean = mean(list(y))
    yc = [v - ymean for v in y]
    a = [[math.fsum(z[k][i] * z[k][j] for k in range(n)) / n + (alpha if i == j else 0.0) for j in range(p)] for i in range(p)]
    b = [math.fsum(z[k][i] * yc[k] for k in range(n)) / n for i in range(p)]
    coef = _solve(a, b)
    return {"alpha": alpha, "n_train": n, "feature_means": means, "feature_scales": scales, "constant_columns": constant, "coef": coef, "intercept": ymean}


def ridge_predict(model: dict, rows: Sequence[Sequence[float]]) -> list[float]:
    out = []
    for r in rows:
        s = model["intercept"]
        for j, v in enumerate(r):
            if j in model["constant_columns"]:
                continue
            s += model["coef"][j] * (v - model["feature_means"][j]) / model["feature_scales"][j]
        out.append(s)
    return out


def psi(expected: Sequence[float], actual: Sequence[float], edges: Sequence[float]) -> float | None:
    """Population stability index of ``actual`` against frozen training ``edges`` (bin shares of ``expected`` are recomputed on the same edges). Empty bins are floored at 1e-4 so the
    index is finite; either sample empty -> None (undefined, not zero)."""
    if not expected or not actual:
        return None
    def shares(xs):
        counts = [0] * (len(edges) + 1)
        for v in xs:
            counts[sum(1 for e in edges if v > e)] += 1
        return [max(c / len(xs), 1e-4) for c in counts]
    e, a = shares(expected), shares(actual)
    return math.fsum((ai - ei) * math.log(ai / ei) for ei, ai in zip(e, a))


def quantile_edges(xs: Sequence[float], bins: int = 5) -> list[float]:
    s = sorted(xs)
    n = len(s)
    return [s[min(n - 1, (n * k) // bins)] for k in range(1, bins)]


def bin_shares(edges: Sequence[float], values: Sequence[float]) -> list[float]:
    """Share of ``values`` in each bin the (unique, ascending) edges define."""
    counts = [0] * (len(edges) + 1)
    for v in values:
        counts[sum(1 for e in edges if v > e)] += 1
    return [c / len(values) for c in counts]
