"""Power arithmetic and the conservative inference stack for forecast evidence (docs/forecasting/final-plan, reports/Indian equity forecasting evidence.md sections 5 and 7). The unit of inference is the ORIGIN DATE: a
per-origin statistic (cross-sectional rank IC, or the cross-stock mean of a loss differential) forms one series; stock-origin rows are never pooled as independent observations.

Why a stack: the existing `max(Newey-West, worst thinned)` guard (hindcast.conservative_p) is sound for the mechanical overlap of weekly origins but, in a simulation by the validation researcher and in `tests/test_inference.py`, plain
Newey-West over-rejects under slow regime persistence. This module adds the tests that stay near nominal size there: the equal-weighted-cosine (EWC / fixed-b) t-test (Lazarus, Lewis, Stock and Watson), an
Ibragimov-Mueller t-test on a few contiguous blocks, and a moving-block bootstrap, and reports the MAXIMUM p. Romano-Wolf stepdown (block bootstrap) gives familywise-adjusted p-values that respect dependence between candidates.
Deflated Sharpe ratio is intentionally NOT implemented here: the formula symbols were garbled in the source extraction and must be verified against the paper first (status NOT_RUN)."""
from __future__ import annotations

import math

import numpy as np
from scipy.stats import norm
from scipy.stats import t as student_t

SESSIONS_PER_YEAR = 252


# ---- power arithmetic -------------------------------------------------------------------------------------------------------------------------
def blocks_per_year(h: int = 20, sessions_per_year: int = SESSIONS_PER_YEAR) -> float:
    """independent (non-overlapping) h-session blocks per year: 252 / 20 = 12.6 (NOT 3)."""
    return sessions_per_year / h


def independent_blocks(first_origin: int, last_origin: int, h: int = 20) -> int:
    """non-overlapping h-session blocks spanned by origins first..last (sessions)."""
    return max(0, (last_origin + 1 + h - first_origin) // h)


def holm_z(alpha: float, m: int) -> float:
    """one-sided critical z at the worst-case Holm/Bonferroni level alpha / m."""
    return float(norm.isf(alpha / max(1, m)))


def ar1_inflation(rho: float) -> float:
    """variance inflation of a mean of AR(1) block-level observations: (1 + rho) / (1 - rho)."""
    if not -1 < rho < 1:
        raise ValueError("rho must be in (-1, 1)")
    return (1 + rho) / (1 - rho)


def required_blocks(mu: float, sd: float, alpha: float = 0.05, power: float = 0.80, m: int = 1, rho: float = 0.0) -> int:
    """independent blocks for a one-sided test of mean > 0 with the given power: N = ((z_alpha + z_beta) * sd / mu)^2 * inflation."""
    if mu <= 0 or sd <= 0:
        raise ValueError("mu and sd must be positive")
    z = holm_z(alpha, m) + float(norm.ppf(power))
    return math.ceil((z * sd / mu) ** 2 * ar1_inflation(rho))


def minimum_detectable_effect(n_blocks: float, sd: float, alpha: float = 0.05, power: float = 0.80, m: int = 1, rho: float = 0.0) -> float:
    z = holm_z(alpha, m) + float(norm.ppf(power))
    return z * sd * math.sqrt(ar1_inflation(rho) / n_blocks)


def power_at(mu: float, n_blocks: float, sd: float, alpha: float = 0.05, m: int = 1, rho: float = 0.0) -> float:
    se = sd * math.sqrt(ar1_inflation(rho) / n_blocks)
    return float(norm.cdf(mu / se - holm_z(alpha, m)))


# ---- tests on one per-origin series -----------------------------------------------------------------------------------------------------------
def _clean(x) -> np.ndarray:
    a = np.asarray(x, float)
    return a[np.isfinite(a)]


def newey_west_p(x, lag: int) -> float:
    a = _clean(x)
    n = len(a)
    m, d = a.mean(), a - a.mean()
    s = float(d @ d) / n
    for k in range(1, min(lag, n - 1) + 1):
        s += 2.0 * (1 - k / (lag + 1)) * float(d[k:] @ d[:-k]) / n
    se = math.sqrt(max(s, 1e-300) / n)
    return float(student_t.sf(m / se, n - 1))


def ewc_p(x, nu: int | None = None) -> float:
    """equal-weighted-cosine (fixed-b) one-sided p for mean > 0; nu = 0.4 T^(2/3) cosine weights (Lazarus et al.); t with nu degrees of freedom."""
    a = _clean(x)
    T = len(a)
    nu = int(nu or max(2, round(0.4 * T ** (2 / 3))))
    nu = min(nu, T - 1)
    t_idx = np.arange(1, T + 1)
    d = a - a.mean()
    lam = np.array([math.sqrt(2.0 / T) * float((np.cos(math.pi * j * (t_idx - 0.5) / T) * d).sum()) for j in range(1, nu + 1)])
    omega = float((lam ** 2).mean())
    t = math.sqrt(T) * a.mean() / math.sqrt(max(omega, 1e-300))
    return float(student_t.sf(t, nu))


def block_t_p(x, q: int = 8, groups: list | None = None) -> float | None:
    """Ibragimov-Mueller: t-test on the means of q contiguous blocks (or of the supplied groups, e.g. calendar years); valid under arbitrary within-block dependence, conservative, low power."""
    a = np.asarray(x, float)
    if groups is not None:
        keys = sorted(set(groups))
        means = [float(np.nanmean(a[[g == k for g in groups]])) for k in keys]
    else:
        means = [float(np.nanmean(c)) for c in np.array_split(a, q) if len(c)]
    if len(means) < 3:
        return None
    m = np.array(means)
    sd = m.std(ddof=1)
    if sd == 0:
        return None
    return float(student_t.sf(m.mean() / (sd / math.sqrt(len(m))), len(m) - 1))


def _moving_blocks(n: int, L: int, rng: np.random.Generator) -> np.ndarray:
    k = math.ceil(n / L)
    starts = rng.integers(0, n - L + 1, k)
    return np.concatenate([np.arange(s, s + L) for s in starts])[:n]


def block_bootstrap_p(x, block_len: int = 13, n_boot: int = 2000, seed: int = 0) -> float:
    """moving-block bootstrap one-sided p for mean > 0 (resamples the centred series)."""
    a = _clean(x)
    n = len(a)
    L = max(1, min(block_len, n))
    rng = np.random.default_rng(seed)
    d = a - a.mean()
    boots = np.array([d[_moving_blocks(n, L, rng)].mean() for _ in range(n_boot)])
    return float((1 + (boots >= a.mean()).sum()) / (n_boot + 1))


def conservative_stack(x, lag: int = 3, q: int = 8, block_len: int = 13, bootstrap: bool = True, n_boot: int = 2000, seed: int = 0) -> dict:
    """all p-values and their MAXIMUM (the one to carry into multiple-testing control). Plain Newey-West is shown but flagged non-conservative under persistence."""
    a = _clean(x)
    out = {"n": len(a), "mean": float(a.mean()) if len(a) else None, "p_newey_west": newey_west_p(a, lag), "p_ewc": ewc_p(a), "p_block_t": block_t_p(a, q)}
    if bootstrap:
        out["p_bootstrap"] = block_bootstrap_p(a, block_len, n_boot, seed)
    ps = [v for k, v in out.items() if k.startswith("p_") and v is not None]
    out["p_max"] = max(ps)
    return out


# ---- Romano-Wolf stepdown ----------------------------------------------------------------------------------------------------------------------
def romano_wolf(X, block_len: int = 13, n_boot: int = 2000, seed: int = 0) -> np.ndarray:
    """familywise-adjusted one-sided p-values for H0: mean_k <= 0, k = 1..K, from a T x K matrix of per-origin statistics (columns are candidates), using a moving-block bootstrap of the centred matrix
    (rows are resampled together, so dependence between candidates is preserved) and studentisation by the bootstrap standard error."""
    X = np.asarray(X, float)
    T, K = X.shape
    mean = X.mean(0)
    D = X - mean
    rng = np.random.default_rng(seed)
    L = max(1, min(block_len, T))
    boots = np.empty((n_boot, K))
    for b in range(n_boot):
        boots[b] = D[_moving_blocks(T, L, rng)].mean(0)
    se = boots.std(0, ddof=1)
    se = np.where(se > 0, se, np.inf)
    t = mean / se
    tb = boots / se
    order = np.argsort(-t)
    adj = np.empty(K)
    prev = 0.0
    for j, k in enumerate(order):
        rest = order[j:]
        p = float((1 + (tb[:, rest].max(1) >= t[k]).sum()) / (n_boot + 1))
        prev = max(prev, p)                                           # monotone: an adjusted p is never below that of a stronger candidate
        adj[k] = prev
    return adj


# ---- corrections of 20 Nov 2026 (docs/forecasting/final-plan/MANDATE_RECONCILIATION_20261120.md) ---------------------------------------------------
# 1. A test may GATE a decision only if its empirical size under the series' own measured dependence is acceptable (the v9 risk differential has skewness -10 and kurtosis 129: every mean-based test rejected
#    21-31% of block-bootstrap nulls at a nominal 5%).  2. Futility is an UPPER confidence bound below the useful margin; a low LOWER bound only means imprecision.  3. Power comes from block resampling of the
#    development series, not from an assumed SD and independent blocks.
SIZE_LIMIT = 0.075        # a test whose empirical one-sided size at nominal 0.05 exceeds this may not gate a decision


def cap_block(L: int, n: int) -> int:
    """a bootstrap block must leave at least 4 blocks in the sample, otherwise the resampled means barely vary and the interval collapses."""
    return max(1, min(L, n // 4))


def winsorize(x, p: float = 0.05) -> np.ndarray:
    a = _clean(x)
    lo, hi = np.percentile(a, [100 * p, 100 * (1 - p)])
    return np.clip(a, lo, hi)


def block_ci_mean(x, level: float = 0.95, block_len: int = 26, n_boot: int = 4000, seed: int = 0) -> tuple[float, float]:
    """two-sided percentile moving-block-bootstrap interval for the mean."""
    a = _clean(x)
    n = len(a)
    L = cap_block(block_len, n)
    rng = np.random.default_rng(seed)
    means = np.array([a[_moving_blocks(n, L, rng)].mean() for _ in range(n_boot)])
    lo, hi = np.percentile(means, [100 * (1 - level) / 2, 100 * (1 + level) / 2])
    return float(lo), float(hi)


def futility(x, margin: float, level: float = 0.95, block_len: int = 26, n_boot: int = 4000, seed: int = 0) -> dict:
    """futility = the one-sided UPPER confidence bound of the mean lies below the useful margin (the useful effect is excluded). A low lower bound is NOT futility, it is imprecision."""
    a = _clean(x)
    n = len(a)
    L = cap_block(block_len, n)
    rng = np.random.default_rng(seed)
    means = np.array([a[_moving_blocks(n, L, rng)].mean() for _ in range(n_boot)])
    upper = float(np.percentile(means, 100 * level))
    lower = float(np.percentile(means, 100 * (1 - level)))
    return {"mean": float(a.mean()), "lower_one_sided": lower, "upper_one_sided": upper, "margin": margin, "futile": bool(upper < margin), "n": n}


def block_sign_p(x, block_len: int = 26, n_boot: int = 2000, seed: int = 0) -> float:
    """robust: one-sided p that the share of positive origins exceeds one half, by moving-block bootstrap of the centred signs (insensitive to a few extreme origins)."""
    a = _clean(x)
    s = (a > 0).astype(float)
    n = len(s)
    L = cap_block(block_len, n)
    rng = np.random.default_rng(seed)
    d = s - s.mean()
    boots = np.array([d[_moving_blocks(n, L, rng)].mean() for _ in range(n_boot)])
    return float((1 + (boots >= s.mean() - 0.5).sum()) / (n_boot + 1))


def circular_null(x, null_block: int, rng: np.random.Generator) -> np.ndarray:
    d = _clean(x) - _clean(x).mean()
    n = len(d)
    starts = rng.integers(0, n, math.ceil(n / null_block))
    idx = (starts[:, None] + np.arange(null_block)[None, :]).ravel()[:n] % n
    return d[idx]


def empirical_size(x, p_fn, reps: int = 300, null_blocks=(13, 26, 52), alpha: float = 0.05, seed: int = 0) -> dict:
    """one-sided rejection rate of `p_fn(series)` at `alpha` under circular-block-bootstrap nulls of the demeaned series (several null block lengths); the worst case is the size to judge."""
    rng = np.random.default_rng(seed)
    out = {}
    for L in null_blocks:
        out[L] = float(np.mean([p_fn(circular_null(x, L, rng)) < alpha for _ in range(reps)]))
    out["worst"] = max(out[L] for L in null_blocks)
    return out


def gate_p(x, p_fn, reps: int = 300, size_limit: float = SIZE_LIMIT, seed: int = 0) -> dict:
    """the p-value of `p_fn` on x, released ONLY if its empirical size under the series' own dependence is acceptable; otherwise status SIZE_UNRELIABLE and no p may gate a decision."""
    size = empirical_size(x, p_fn, reps=reps, seed=seed)
    ok = size["worst"] <= size_limit
    return {"p": float(p_fn(x)) if ok else None, "p_ungated": float(p_fn(x)), "empirical_size": size, "status": "OK" if ok else "SIZE_UNRELIABLE"}


def fast_p_max(x) -> float:
    """maximum of Newey-West(3), EWC and the 8-block t (no bootstrap: cheap enough for Monte Carlo power/size work)."""
    a = _clean(x)
    ps = [newey_west_p(a, 3), ewc_p(a), block_t_p(a, 8)]
    return max(p for p in ps if p is not None)


def simulated_power(x, effects, n_future: int, block_len: int = 26, alpha: float = 0.05, reps: int = 300, p_fn=None, seed: int = 0) -> dict:
    """power of `p_fn` (default fast_p_max) at each true effect, by moving-block resampling of the demeaned DEVELOPMENT series x to a future window of n_future origins (dependence and tails preserved) plus the effect."""
    p_fn = p_fn or fast_p_max
    d = _clean(x) - _clean(x).mean()
    n = len(d)
    L = cap_block(block_len, n)
    rng = np.random.default_rng(seed)
    out = {}
    for e in effects:
        hits = 0
        for _ in range(reps):
            idx = np.concatenate([np.arange(s, s + L) for s in rng.integers(0, n - L + 1, math.ceil(n_future / L))])[:n_future]
            hits += p_fn(d[idx] + e) < alpha
        out[float(e)] = hits / reps
    return out


def effective_n(x, max_lag: int = 26) -> float:
    """effective number of independent observations (n / integrated autocorrelation time, Bartlett-weighted)."""
    a = _clean(x) - _clean(x).mean()
    n = len(a)
    s = 1.0
    for k in range(1, min(max_lag, n - 1) + 1):
        s += 2.0 * (1 - k / (max_lag + 1)) * float(a[:-k] @ a[k:]) / float(a @ a)
    return float(n / max(s, 1.0))
