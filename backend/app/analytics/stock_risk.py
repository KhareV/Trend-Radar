"""P09 descriptive stock risk and liquidity mathematics (method ``P09_RISK_V1``).

Pure functions over plain lists so every number can be hand-calculated. Nothing
here forecasts, labels a stock "safe" or sizes a position.

Conventions (all declared in the response ``method`` strings):

* A return is formed only between two *adjacent* pinned sessions that both carry
  a valid, strictly positive close in one declared price basis. A missing
  session is never bridged, forward-filled or interpolated.
* Returns are simple: r_t = C_t / C_{t-1} - 1 (a fraction; 0.01 is 1 %).
* Volatility is the sample standard deviation (n - 1 denominator) of the window's
  returns multiplied by sqrt(252). It is realized, backward-looking and
  descriptive.
* Drawdown is C_t / max(C_s, s <= t) - 1 over the window (a non-positive
  fraction).
* Beta is the ordinary-least-squares slope of stock returns on benchmark returns
  over dates where *both* adjacent-session returns exist; correlation is Pearson.
  Sample moments use n - 1.
* Sums are accumulated left to right in binary64 so results are reproducible.
"""
from __future__ import annotations

from math import isfinite, sqrt
from typing import Any, Sequence

METHOD_VERSION = "P09_RISK_V1"
ANNUALIZATION_SESSIONS = 252
GAP_THRESHOLD = 0.02            # |open / previous close - 1| at or above 2 % counts as a gap event
MAX_UNEXPLAINED_RATIO = 5.0     # same bound P02 uses for IMPOSSIBLE_GAP_OR_ACTION_UNVERIFIED
MIN_PAIRED_RETURNS = 60         # beta / correlation need at least this many aligned returns
MIN_PAIR_COVERAGE = 0.9         # ...and at least this share of the window's returns must be paired
GAP_TOLERANCE = 1e-12           # an exact 2.00 % gap must count despite binary64 rounding


def metric(name: str, value: float | None, unit: str, window: str, observations: int, method: str,
           *, reason: str | None = None, benchmark_id: str | None = None, extra: dict[str, Any] | None = None) -> dict:
    """RiskMetric: value is null whenever the status is not AVAILABLE."""
    available = value is not None and isfinite(value) and reason is None
    result = {"name": name, "value": value if available else None, "unit": unit, "window": window,
              "benchmark_id": benchmark_id, "observations": observations, "method": method,
              "status": "AVAILABLE" if available else "UNAVAILABLE",
              "reason": None if available else (reason or "NONFINITE_RESULT"), "detail": extra or {}}
    return result


def _sum(values: Sequence[float]) -> float:
    total = 0.0
    for value in values:
        total += value
    return total


def simple_returns(closes: Sequence[float]) -> list[float]:
    """Adjacent simple returns of an already-complete, strictly positive close sequence."""
    return [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))]


def sample_std(values: Sequence[float]) -> float | None:
    n = len(values)
    if n < 2:
        return None
    mean = _sum(values) / n
    return sqrt(_sum([(value - mean) ** 2 for value in values]) / (n - 1))


def realized_volatility(closes: Sequence[float], window: int, name: str) -> dict:
    """Annualized realized volatility over the last ``window`` returns (window + 1 closes)."""
    text = f"sample std of {window} adjacent simple returns x sqrt({ANNUALIZATION_SESSIONS})"
    label = f"{window} returns"
    if len(closes) != window + 1:
        return metric(name, None, "fraction (annualized)", label, max(len(closes) - 1, 0), text, reason="INSUFFICIENT_HISTORY")
    deviation = sample_std(simple_returns(closes))
    value = None if deviation is None else deviation * sqrt(ANNUALIZATION_SESSIONS)
    return metric(name, value, "fraction (annualized)", label, window, text)


def drawdown_profile(closes: Sequence[float], dates: Sequence[str], window: int) -> list[dict]:
    """Maximum drawdown, current drawdown and recovery over ``window`` complete sessions."""
    text = "close / running maximum - 1 over the window; recovery = sessions from trough to the first close at or above the prior peak"
    label = f"{window} sessions"
    if len(closes) != window or len(dates) != window or window < 2:
        reason = "INSUFFICIENT_HISTORY"
        return [metric("max_drawdown", None, "fraction", label, len(closes), text, reason=reason),
                metric("current_drawdown", None, "fraction", label, len(closes), text, reason=reason),
                metric("drawdown_recovery", None, "sessions", label, len(closes), text, reason=reason)]
    peak = closes[0]
    peak_index = 0
    worst = 0.0
    worst_peak_index = 0
    trough_index = 0
    for index, close in enumerate(closes):
        if close > peak:
            peak, peak_index = close, index
        drawdown = close / peak - 1
        if drawdown < worst:
            worst, worst_peak_index, trough_index = drawdown, peak_index, index
    current = closes[-1] / max(closes) - 1
    detail = {"peak_date": dates[worst_peak_index], "trough_date": dates[trough_index]} if worst < 0 else {}
    recovery_reason, recovery_value = None, None
    if worst == 0:
        recovery_value = 0.0                       # no drawdown occurred; nothing to recover
    else:
        peak_close = closes[worst_peak_index]
        recovered = next((i for i in range(trough_index + 1, window) if closes[i] >= peak_close), None)
        if recovered is None:
            recovery_reason = "NOT_RECOVERED_IN_WINDOW"
        else:
            recovery_value = float(recovered - trough_index)
            detail = {**detail, "recovery_date": dates[recovered]}
    return [metric("max_drawdown", worst, "fraction", label, window, text, extra=detail),
            metric("current_drawdown", current, "fraction", label, window, text),
            metric("drawdown_recovery", recovery_value, "sessions", label, window, text, reason=recovery_reason, extra=detail)]


def beta_correlation(stock: Sequence[float | None], bench: Sequence[float | None], window: int,
                     benchmark_id: str | None, min_pairs: int = MIN_PAIRED_RETURNS,
                     min_coverage: float = MIN_PAIR_COVERAGE, require_latest: bool = True,
                     last_pair_date: str | None = None) -> list[dict]:
    """Aligned-sample OLS beta and Pearson correlation; inputs are per-date returns (None = unavailable)."""
    text = "OLS slope / Pearson correlation of stock vs benchmark adjacent-session returns on dates where both exist (sample moments, n - 1)"
    label = f"{window} returns"
    if benchmark_id is None:
        reason = "NO_PINNED_BENCHMARK_SERIES"
        return [metric("beta", None, "ratio", label, 0, text, reason=reason), metric("correlation", None, "ratio", label, 0, text, reason=reason)]
    if len(stock) != len(bench):
        raise ValueError("stock and benchmark return vectors must cover the same sessions")
    pairs = [(s, b) for s, b in zip(stock, bench) if s is not None and b is not None]
    n = len(pairs)
    detail = {"coverage": n / window if window else 0.0, "last_pair_date": last_pair_date}
    # The newest session must be paired and enough of the whole window must be, so a benchmark that
    # stopped updating cannot leave an old sample reported as the current relationship.
    if require_latest and stock and (stock[-1] is None or bench[-1] is None):
        reason = "LATEST_SESSION_NOT_ALIGNED"
    elif n < max(min_pairs, 3) or n < min_coverage * window:
        reason = "INSUFFICIENT_ALIGNED_SAMPLES"
    else:
        reason = None
    if reason:
        return [metric("beta", None, "ratio", label, n, text, reason=reason, benchmark_id=benchmark_id, extra=detail),
                metric("correlation", None, "ratio", label, n, text, reason=reason, benchmark_id=benchmark_id, extra=detail)]
    ms, mb = _sum([s for s, _ in pairs]) / n, _sum([b for _, b in pairs]) / n
    covariance = _sum([(s - ms) * (b - mb) for s, b in pairs]) / (n - 1)
    var_s = _sum([(s - ms) ** 2 for s, _ in pairs]) / (n - 1)
    var_b = _sum([(b - mb) ** 2 for _, b in pairs]) / (n - 1)
    beta = metric("beta", None, "ratio", label, n, text, reason="ZERO_BENCHMARK_VARIANCE", benchmark_id=benchmark_id, extra=detail) if var_b == 0 else \
        metric("beta", covariance / var_b, "ratio", label, n, text, benchmark_id=benchmark_id, extra=detail)
    correlation = metric("correlation", None, "ratio", label, n, text, reason="ZERO_VARIANCE", benchmark_id=benchmark_id, extra=detail) if var_s == 0 or var_b == 0 else \
        metric("correlation", max(-1.0, min(1.0, covariance / sqrt(var_s * var_b))), "ratio", label, n, text, benchmark_id=benchmark_id, extra=detail)
    return [beta, correlation]


def gap_profile(opens: Sequence[float], previous_closes: Sequence[float], window: int) -> list[dict]:
    """Opening-gap frequency and range: gap_t = open_t / close_{t-1} - 1 over adjacent sessions."""
    text = f"|open / previous close - 1| >= {GAP_THRESHOLD:.0%} counts as a gap event; range is the signed minimum and maximum gap"
    label = f"{window} gaps"
    if len(opens) != window or len(previous_closes) != window:
        return [metric(name, None, unit, label, len(opens), text, reason="INSUFFICIENT_HISTORY")
                for name, unit in (("gap_frequency", "fraction of sessions"), ("largest_up_gap", "fraction"), ("largest_down_gap", "fraction"))]
    gaps = [o / c - 1 for o, c in zip(opens, previous_closes)]
    events = sum(1 for gap in gaps if abs(gap) >= GAP_THRESHOLD - GAP_TOLERANCE)
    ups, downs = [gap for gap in gaps if gap > 0], [gap for gap in gaps if gap < 0]
    # A "largest up gap" is a positive opening gap; with none in the window the honest answer is "none", not a negative number.
    return [metric("gap_frequency", events / window, "fraction of sessions", label, window, text),
            metric("largest_up_gap", max(ups) if ups else None, "fraction", label, window, text, reason=None if ups else "NO_UP_GAP_IN_WINDOW"),
            metric("largest_down_gap", min(downs) if downs else None, "fraction", label, window, text, reason=None if downs else "NO_DOWN_GAP_IN_WINDOW")]


def liquidity_profile(closes: Sequence[float], volumes: Sequence[float], raw_basis: bool, window: int = 20) -> list[dict]:
    """Average volume (shares), zero-volume sessions and, only for unadjusted prices, mean traded value."""
    label = f"{window} sessions"
    volume_text = "mean of exchange-reported share volume, accumulated left to right"
    turnover_text = "mean of close x volume (INR per observed session); valid only when closes are unadjusted traded prices"
    if len(closes) != window or len(volumes) != window:
        return [metric(name, None, unit, label, len(closes), text, reason="INSUFFICIENT_HISTORY")
                for name, unit, text in (("average_volume", "shares/session", volume_text),
                                         ("zero_volume_sessions", "sessions", volume_text),
                                         ("estimated_turnover", "INR/observed session", turnover_text))]
    average = 0.0
    for volume in volumes:
        average += volume / window
    zero = sum(1 for volume in volumes if volume == 0)
    if raw_basis:
        turnover, reason = 0.0, None
        for close, volume in zip(closes, volumes):
            turnover += (close * volume) / window
        if not isfinite(turnover):
            turnover, reason = None, "NONFINITE_RESULT"
    else:
        turnover, reason = None, "ADJUSTED_PRICE_BASIS_TURNOVER_UNSUPPORTED"
    return [metric("average_volume", average, "shares/session", label, window, volume_text),
            metric("zero_volume_sessions", float(zero), "sessions", label, window, volume_text),
            metric("estimated_turnover", turnover, "INR/observed session", label, window, turnover_text, reason=reason)]


def average_distance(closes: Sequence[float], window: int, name: str) -> dict:
    """close / simple moving average - 1 over the last ``window`` complete sessions."""
    text = f"last close / simple average of the last {window} closes - 1"
    if len(closes) != window:
        return metric(name, None, "fraction", f"{window} sessions", len(closes), text, reason="INSUFFICIENT_HISTORY")
    average = 0.0
    for close in closes:
        average += close / window
    return metric(name, closes[-1] / average - 1, "fraction", f"{window} sessions", window, text)


def unexplained_gap(closes: Sequence[float]) -> bool:
    """True when any adjacent close ratio is outside [1/5, 5]: an unverified action or bad print, never a return."""
    return any(not (1 / MAX_UNEXPLAINED_RATIO <= closes[i] / closes[i - 1] <= MAX_UNEXPLAINED_RATIO) for i in range(1, len(closes)))
