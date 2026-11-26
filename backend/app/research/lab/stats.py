"""P16 performance and inference arithmetic. Pure functions over plain floats; every definition is stated in ``DEFINITIONS`` and checked by independent oracles in the tests.

A metric is always ``{"state", "value", "reason"}``. ``AVAILABLE`` carries a finite number; ``UNDEFINED`` (e.g. a Sharpe ratio of a flat curve) and ``INSUFFICIENT_SAMPLE`` carry no number
and a reason. Nothing undefined is reported as zero.

Randomness: ``random.Random(seed).random()`` only (its sequence for a seed is a documented guarantee), mapped to indices here, so resamples reproduce on any supported Python.
"""
from __future__ import annotations

import math
import random
from hashlib import sha256
from typing import Callable, Sequence

from app.research.lab.contracts import TRADING_DAYS

ZERO_VOL = 1e-12
MIN_ANNUALISE = 21
DEFINITIONS = {
    "total_return": "E_n / E_0 - 1 over the equity curve (marked at each session close, net of costs and taxes).",
    "annualised_return": "(E_n / E_0) ** (252 / n) - 1 with n = number of daily return observations; undefined for fewer than 21 observations or a non-positive terminal equity.",
    "volatility": "Sample standard deviation (n - 1) of daily simple returns times sqrt(252).",
    "sharpe": "mean(r - rf_daily) / std(r - rf_daily) * sqrt(252), rf_daily = (1 + rf_annual) ** (1 / 252) - 1; undefined when the standard deviation is <= 1e-12 (a flat curve, e.g. no trades).",
    "max_drawdown": "min over t of E_t / max_{s<=t} E_s - 1, including the starting equity; a non-positive fraction.",
    "max_drawdown_duration": "Sessions from the peak to the trough of the deepest drawdown; the longest underwater spell (peak to recovery or to the end) is reported separately.",
    "spearman_ic": "Pearson correlation of the average ranks of the signal and the forward return in one cross-section (ties share the mean rank); undefined below 5 names or for a constant column.",
    "hit_rate": "Fraction of observations meeting the declared target (POSITIVE_RETURN: net return > 0; BEATS_BENCHMARK: return above the benchmark over the same window).",
    "turnover": "One-way turnover per rebalance = (sum of buys + sum of sells) / 2 / equity at the decision; annualised by the average number of rebalances per year.",
    "information_ratio": "mean(active daily return) / std(active daily return) * sqrt(252) over sessions where the strategy and the benchmark both have consecutive values; undefined at zero tracking error.",
    "interval": "Qualified synthetic-domain retained-batch mean Student t interval; default UNVERIFIED has no inferential interval. Nonlinear MBB interval bounds are withheld as uncalibrated.",
    "hac_se": "Newey-West standard error of the mean with Bartlett weights and L lags.",
}


def metric(value: float | None, reason: str | None = None, state: str | None = None) -> dict:
    if value is not None and (not isinstance(value, (int, float)) or not math.isfinite(value)):
        value, reason = None, reason or "NON_FINITE"
    if value is None:
        return {"state": state or "UNDEFINED", "value": None, "reason": reason or "UNDEFINED"}
    return {"state": "AVAILABLE", "value": float(value), "reason": None}


def mean(xs: Sequence[float]) -> float:
    return math.fsum(xs) / len(xs)


def sample_std(xs: Sequence[float]) -> float:
    m = mean(xs)
    return math.sqrt(math.fsum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def returns_from_equity(values: Sequence[float]) -> list[float]:
    out = []
    for a, b in zip(values, values[1:]):
        if not math.isfinite(a) or not math.isfinite(b) or a < 0 or b < 0:
            raise ValueError("equity must stay non-negative and finite")
        if a == 0 and b != 0:
            raise ValueError("a wiped-out book cannot recover")
        out.append(0.0 if a == 0 else b / a - 1.0)                                      # a wiped-out book stays at zero; reaching it is a -100% return, never an exception
    return out


def total_return(values: Sequence[float]) -> dict:
    if len(values) < 2:
        return metric(None, "NO_RETURN_OBSERVATIONS", "INSUFFICIENT_SAMPLE")
    return metric(values[-1] / values[0] - 1.0) if values[0] > 0 else metric(None, "NON_POSITIVE_START_EQUITY")


def annualised_return(values: Sequence[float], ppy: int = TRADING_DAYS) -> dict:
    n = len(values) - 1
    if n < MIN_ANNUALISE:
        return metric(None, "WINDOW_TOO_SHORT_TO_ANNUALISE", "INSUFFICIENT_SAMPLE")
    if not values[0] > 0 or not values[-1] > 0:
        return metric(None, "NON_POSITIVE_TERMINAL_EQUITY")
    return metric((values[-1] / values[0]) ** (ppy / n) - 1.0)


def volatility(returns: Sequence[float], ppy: int = TRADING_DAYS) -> dict:
    if len(returns) < 2:
        return metric(None, "FEWER_THAN_TWO_RETURNS", "INSUFFICIENT_SAMPLE")
    return metric(sample_std(returns) * math.sqrt(ppy))


def sharpe_value(returns: Sequence[float], rf_annual: float = 0.0, ppy: int = TRADING_DAYS) -> float | None:
    if len(returns) < 2:
        return None
    rf = (1.0 + rf_annual) ** (1.0 / ppy) - 1.0
    ex = [r - rf for r in returns]
    sd = sample_std(ex)
    if sd <= ZERO_VOL:
        return None
    return mean(ex) / sd * math.sqrt(ppy)


def sharpe(returns: Sequence[float], rf_annual: float = 0.0, ppy: int = TRADING_DAYS) -> dict:
    if len(returns) < 2:
        return metric(None, "FEWER_THAN_TWO_RETURNS", "INSUFFICIENT_SAMPLE")
    v = sharpe_value(returns, rf_annual, ppy)
    return metric(v, None if v is not None else "ZERO_VOLATILITY")


def max_drawdown(values: Sequence[float]) -> dict:
    """Depth, the peak/trough/recovery positions and both durations, in sessions (positions index ``values``)."""
    if len(values) < 2:
        return {"state": "INSUFFICIENT_SAMPLE", "depth": None, "reason": "NO_RETURN_OBSERVATIONS"}
    peak_i, depth, best = 0, 0.0, (0, 0)
    for i, v in enumerate(values):
        if v > values[peak_i]:
            peak_i = i
        d = v / values[peak_i] - 1.0
        if d < depth:
            depth, best = d, (peak_i, i)
    longest, start, under = 0, 0, False
    for i, v in enumerate(values):
        if v >= values[start]:
            if under:
                longest = max(longest, i - start)                                              # the spell ends at the session that regains the peak, and counts up to it
            start, under = i, False
        else:
            under = True
            longest = max(longest, i - start)                                                  # an ongoing spell counts up to the current (or last) session
    peak, trough = best
    recovered = next((i for i in range(trough + 1, len(values)) if values[i] >= values[peak]), None) if depth < 0 else None
    return {"state": "AVAILABLE", "depth": depth, "peak_position": peak, "trough_position": trough, "recovery_position": recovered, "duration_sessions": trough - peak,
            "longest_underwater_sessions": longest, "ongoing": bool(depth < 0 and recovered is None), "reason": None}


def average_ranks(xs: Sequence[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def pearson(x: Sequence[float], y: Sequence[float]) -> float | None:
    if len(x) != len(y) or len(x) < 2:
        return None
    mx, my = mean(x), mean(y)
    sxx, syy = math.fsum((a - mx) ** 2 for a in x), math.fsum((b - my) ** 2 for b in y)
    if sxx <= 0 or syy <= 0:
        return None
    return math.fsum((a - mx) * (b - my) for a, b in zip(x, y)) / math.sqrt(sxx * syy)


MIN_IC_NAMES = 5


def spearman(x: Sequence[float], y: Sequence[float]) -> dict:
    if len(x) != len(y):
        raise ValueError("length mismatch")
    if len(x) < MIN_IC_NAMES:
        return metric(None, f"FEWER_THAN_{MIN_IC_NAMES}_NAMES", "INSUFFICIENT_SAMPLE")
    r = pearson(average_ranks(x), average_ranks(y))
    return metric(r, None if r is not None else "CONSTANT_COLUMN")


# ---------------------------------------------------------------- resampling
def rng_for(seed: int, *labels: object) -> random.Random:
    return random.Random(int(sha256("|".join([str(seed), *map(str, labels)]).encode()).hexdigest()[:15], 16))


def block_indices(n: int, block: int, rng: random.Random) -> list[int]:
    """Moving-block resample positions of length n: blocks of ``block`` consecutive positions starting uniformly in [0, n - block]."""
    out: list[int] = []
    span = n - block + 1
    while len(out) < n:
        start = min(int(rng.random() * span), span - 1)
        out.extend(range(start, start + block))
    return out[:n]


def percentile_ci(draws: Sequence[float], level: float) -> tuple[float, float]:
    s = sorted(draws)
    b = len(s)
    alpha = 1.0 - level
    lo = s[min(max(int(math.ceil(alpha / 2 * b - 1e-9)) - 1, 0), b - 1)]                  # nearest rank: the ceil(alpha/2 * B)-th smallest value (1-based)
    hi = s[min(max(int(math.ceil((1 - alpha / 2) * b)) - 1, 0), b - 1)]
    return lo, hi


def bootstrap_ci(series: Sequence[float], stat: Callable[[Sequence[float]], float | None], *, block: int, resamples: int, seed: int, level: float = 0.95, label: str = "") -> dict:
    n = len(series)
    point = stat(series) if n else None
    base = {"method": "MOVING_BLOCK_BOOTSTRAP_PERCENTILE", "block_length": block, "resamples": resamples, "level": level, "n": n}
    if n < max(10, 2 * block) or point is None:
        return {**base, "state": "INSUFFICIENT_SAMPLE" if point is not None or n < 10 else "UNDEFINED", "low": None, "high": None, "point": point,
                "reason": "SAMPLE_TOO_SHORT_FOR_BLOCK_LENGTH" if n < max(10, 2 * block) else "POINT_ESTIMATE_UNDEFINED"}
    rng = rng_for(seed, "ci", label)
    draws = []
    for _ in range(resamples):
        sample = [series[i] for i in block_indices(n, block, rng)]
        v = stat(sample)
        if v is not None and math.isfinite(v):
            draws.append(v)
    if len(draws) < 0.9 * resamples:
        return {**base, "state": "UNDEFINED", "low": None, "high": None, "point": point, "reason": "STATISTIC_UNDEFINED_IN_MANY_RESAMPLES", "defined_resamples": len(draws)}
    lo, hi = percentile_ci(draws, level)
    return {**base, "state": "AVAILABLE", "low": lo, "high": hi, "point": point, "reason": None, "defined_resamples": len(draws)}


def hac_mean(series: Sequence[float], lags: int) -> dict:
    """Newey-West: var(mean) = (1/n) [g0 + 2 sum_{l=1..L} (1 - l/(L+1)) g_l], g_l = (1/n) sum_t (x_t - m)(x_{t-l} - m)."""
    n = len(series)
    if n < 3 or lags >= n:
        return {"state": "INSUFFICIENT_SAMPLE", "mean": None, "se": None, "t": None, "lags": lags, "n": n}
    m = mean(series)
    d = [x - m for x in series]
    g = [math.fsum(d[t] * d[t - l] for t in range(l, n)) / n for l in range(lags + 1)]
    var = (g[0] + 2 * math.fsum((1 - l / (lags + 1)) * g[l] for l in range(1, lags + 1))) / n
    if var <= 0:
        return {"state": "UNDEFINED", "mean": m, "se": None, "t": None, "lags": lags, "n": n}
    se = math.sqrt(var)
    return {"state": "AVAILABLE", "mean": m, "se": se, "t": m / se, "lags": lags, "n": n}


def mean_pvalue_gt_zero(series: Sequence[float], *, block: int, resamples: int, seed: int, label: str = "") -> float | None:
    """One-sided bootstrap p-value of H0: mean <= 0 (centred resampling): (1 + #{mean* - mean >= mean}) / (B + 1)."""
    n = len(series)
    if n < max(10, 2 * block):
        return None
    m = mean(series)
    rng = rng_for(seed, "p", label)
    hits = 0
    for _ in range(resamples):
        idx = block_indices(n, block, rng)
        if math.fsum(series[i] for i in idx) / n - m >= m:
            hits += 1
    return (1 + hits) / (resamples + 1)


def holm(pvals: dict[str, float]) -> dict[str, float]:
    items = sorted(pvals.items(), key=lambda kv: (kv[1], kv[0]))
    m, out, running = len(items), {}, 0.0
    for i, (k, p) in enumerate(items):
        running = max(running, min(1.0, (m - i) * p))
        out[k] = running
    return out


def benjamini_hochberg(pvals: dict[str, float]) -> dict[str, float]:
    items = sorted(pvals.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    m, out, running = len(items), {}, 1.0
    for rank_from_top, (k, p) in enumerate(items):
        i = m - rank_from_top
        running = min(running, min(1.0, p * m / i))
        out[k] = running
    return out


def reality_check(series: dict[str, Sequence[float]], *, block: int, resamples: int, seed: int, focus: str | None = None) -> dict:
    """White (2000): V = max_k sqrt(n) mean(d_k); V*_b = max_k sqrt(n) (mean*_k - mean_k) with ONE shared moving-block resample per draw; p = (1 + #{V*_b >= V}) / (B + 1).
    ``series[k]`` are the aligned daily excess returns of candidate k over the same sessions."""
    names = sorted(series)
    if not names:
        return {"state": "INSUFFICIENT_SAMPLE", "p_value": None, "best": None}
    n = len(series[names[0]])
    if any(len(series[k]) != n for k in names) or n < max(10, 2 * block):
        return {"state": "INSUFFICIENT_SAMPLE", "p_value": None, "best": None, "n": n}
    means = {k: mean(series[k]) for k in names}
    prefix = {k: [0.0] for k in names}
    for k in names:
        acc = 0.0
        for x in series[k]:
            acc += x
            prefix[k].append(acc)
    best = max(names, key=lambda k: (means[k], k))
    chosen = focus if focus in means else best                                           # the statistic whose snooping-adjusted p-value is asked for (default: the best-mean candidate)
    v = math.sqrt(n) * means[chosen]
    rng = rng_for(seed, "rc")
    span = n - block + 1
    hits = 0
    for _ in range(resamples):
        sums = {k: 0.0 for k in names}
        taken = 0
        while taken < n:
            start = min(int(rng.random() * span), span - 1)
            take = min(block, n - taken)
            for k in names:
                sums[k] += prefix[k][start + take] - prefix[k][start]
            taken += take
        vb = max(math.sqrt(n) * (sums[k] / n - means[k]) for k in names)
        if vb >= v:
            hits += 1
    return {"state": "AVAILABLE", "p_value": (1 + hits) / (resamples + 1), "best": best, "statistic": v, "candidates": len(names), "n": n, "block_length": block, "resamples": resamples, "evaluated_candidate": chosen, "best_mean_candidate": best}


def quantile_buckets(n: int) -> int | None:
    return 5 if n >= 15 else 3 if n >= 6 else None


def bucket_spread(signal: Sequence[float], outcome: Sequence[float]) -> dict:
    """Mean outcome of the top bucket minus the bottom bucket by signal (diagnostic of ordering only; not a tradable long-short)."""
    n = len(signal)
    k = quantile_buckets(n)
    if k is None:
        return metric(None, "FEWER_THAN_6_NAMES", "INSUFFICIENT_SAMPLE")
    order = sorted(range(n), key=lambda i: (signal[i], i))
    size = n // k
    low, high = order[:size], order[n - size:]
    return {**metric(mean([outcome[i] for i in high]) - mean([outcome[i] for i in low])), "buckets": k, "bucket_size": size}


def mean_pvalue_thinned(series: Sequence[float], step: int, *, resamples: int, seed: int, label: str = "") -> dict:
    """One-sided p-value of H0: mean <= 0 for observations whose labels overlap by ``step``: every ``step``-th observation is (approximately) independent, so each of the
    ``step`` offset subsamples is tested with an independent-observation bootstrap and the LARGEST p-value is reported (each offset is a valid test; the maximum is conservative).
    Fewer than 10 observations in a subsample is INSUFFICIENT_SAMPLE, not a number."""
    if step <= 1:
        p = mean_pvalue_gt_zero(series, block=1, resamples=resamples, seed=seed, label=label)
        return {"state": "AVAILABLE" if p is not None else "INSUFFICIENT_SAMPLE", "p_value": p, "step": 1, "subsample_sizes": [len(series)]}
    ps, sizes = [], []
    for off in range(step):
        sub = list(series[off::step])
        sizes.append(len(sub))
        p = mean_pvalue_gt_zero(sub, block=1, resamples=resamples, seed=seed, label=f"{label}|off{off}")
        if p is None:
            return {"state": "INSUFFICIENT_SAMPLE", "p_value": None, "step": step, "subsample_sizes": sizes}
        ps.append(p)
    return {"state": "AVAILABLE", "p_value": max(ps), "step": step, "subsample_sizes": sizes}


def gap_batch_inference(observations: dict[int, float], *, overlap: int = 1, level: float = 0.95, batch_length: int | None = None, domain: str = "UNVERIFIED") -> dict:
    """Gap-separated batch-mean Student t inference for a stationary short-memory mean.

    Keep a contiguous batch, discard an equal gap, repeat on the ORIGINAL index grid.
    Missing values discard a whole batch; neither gaps nor validation folds are compressed.
    Within-batch dependence is unrestricted. Approximate independent, approximately normal
    batch means require short-memory mixing and finite variance; this is not a guarantee for
    arbitrary persistence, structural breaks, infinite variance or adversarial missingness.
    The interval estimates the mean of RETAINED batches, not a nonlinear headline statistic.
    Minimum eight batches; deterministic/zero-variance samples give no inferential number.
    """
    from scipy.stats import t as student_t
    n = len(observations)
    span = max(observations, default=-1) - min(observations, default=0) + 1
    block = batch_length or max(16, 2 * overlap, math.ceil(math.sqrt(max(span, 1))))
    if block < max(16, 2 * overlap):
        raise ValueError("batch length cannot be shorter than 16 or twice the overlap")
    base = {"method": "GAP_BATCH_STUDENT_T_V1", "level": level, "n": n, "span": span, "block_length": block, "gap_length": block,
            "minimum_batches": 8, "assumption": "USER ASSERTION for controlled synthetic examples only: retained batch means approximately independent and Gaussian. Symmetry or finite variance alone is insufficient; rare-loss and skewed distributions are unsupported. Missingness must be noninformative.",
            "qualification": "Approximate, calibrated only on the documented synthetic dependence envelope; not evidence of investment performance."}
    if domain != "SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS":
        return {**base, "state": "UNAVAILABLE", "reason": "INFERENCE_DOMAIN_UNVERIFIED", "p_value": None, "low": None, "high": None, "point": None, "batches": 0, "retained": 0}
    if not observations or any(not math.isfinite(v) for v in observations.values()):
        return {**base, "state": "UNDEFINED", "reason": "NONFINITE_OR_NO_OBSERVATIONS", "p_value": None, "low": None, "high": None, "point": None, "batches": 0, "retained": 0}
    origin = (min(observations) // (2 * block)) * (2 * block)  # original absolute grid: missing first sample cannot shift batches
    batches = []
    for start in range(origin, max(observations) - block + 2, 2 * block):
        ids = range(start, start + block)
        if all(i in observations for i in ids):
            batches.append(mean([observations[i] for i in ids]))
    q = len(batches)
    base.update({"batches": q, "retained": q * block, "discarded": n - q * block, "df": max(q - 1, 0)})
    if q < 8:
        return {**base, "state": "INSUFFICIENT_SAMPLE", "reason": "FEWER_THAN_8_SEPARATED_BATCHES", "p_value": None, "low": None, "high": None, "point": None}
    point, sd = mean(batches), sample_std(batches)
    if sd is None or sd <= ZERO_VOL:
        return {**base, "state": "UNDEFINED", "reason": "ZERO_BATCH_VARIANCE", "p_value": None, "low": None, "high": None, "point": point}
    se = sd / math.sqrt(q)
    critical = float(student_t.ppf((1 + level) / 2, q - 1))
    return {**base, "state": "AVAILABLE", "reason": None, "point": point, "se": se, "t": point / se,
            "low": point - critical * se, "high": point + critical * se, "p_value": float(student_t.sf(point / se, q - 1))}


def exploratory_interval(interval: dict) -> dict:
    """Suppress uncalibrated nominal interval bounds; keep diagnostic provenance only."""
    return {**interval, "state": "UNAVAILABLE", "low": None, "high": None,
            "reason": "EXPLORATORY_UNCALIBRATED_DEPENDENCE", "qualification": "No calibrated confidence interval is claimed for this nonlinear statistic."}


def benjamini_yekutieli(pvals: dict[str, float]) -> dict[str, float]:
    """FDR control under arbitrary dependence, assuming each marginal p-value is valid."""
    harmonic = math.fsum(1 / i for i in range(1, len(pvals) + 1))
    return {k: min(1.0, v * harmonic) for k, v in benjamini_hochberg(pvals).items()}
