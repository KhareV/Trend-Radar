"""Denominator-first descriptive statistics over explicit calendar windows."""
from __future__ import annotations

from collections import Counter
from math import isfinite
from statistics import pstdev

METRICS = ("ADVANCERS", "DECLINERS", "ABOVE_MA50", "ABOVE_MA200", "HIGH_52W", "LOW_52W", "VOLUME_PARTICIPATION")
MIN_SAMPLE = 5
MIN_COVERAGE = 0.5


def window(item, evidence, session, size, fields):
    if evidence is None or session not in evidence.sessions:
        return None, "SESSION_UNVERIFIED"
    end = evidence.sessions.index(session) + 1
    dates = evidence.sessions[max(0, end - size):end]
    if len(dates) != size:
        return None, "INSUFFICIENT_HISTORY"
    bars = {bar["session_date"]: bar for bar in item.get("chart") or []}
    result = []
    for day in dates:
        bar = bars.get(day.isoformat())
        if bar is None:
            return None, "MISSING_SESSION_BAR"
        if any(bar.get(field) is None or bar[field] < 0 or (field != "volume" and bar[field] == 0) for field in fields):
            return None, "MISSING_OR_INVALID_INPUT"
        # Validate every supplied price, even if this metric only needs close
        # or volume. An impossible candle cannot contribute valid evidence.
        prices = [bar[field] for field in ("open", "high", "low", "close") if bar.get(field) is not None]
        endpoints = [bar[field] for field in ("open", "close") if bar.get(field) is not None]
        high, low = bar.get("high"), bar.get("low")
        if (any(price <= 0 for price in prices)
                or (high is not None and low is not None and high < low)
                or (low is not None and any(low > price for price in endpoints))
                or (high is not None and any(high < price for price in endpoints))):
            return None, "INVALID_OHLC"
        result.append(bar)
    return result, None


def evaluate(item, evidence, session, metric):
    size = {"ADVANCERS": 2, "DECLINERS": 2, "ABOVE_MA50": 50, "ABOVE_MA200": 200,
            "HIGH_52W": 252, "LOW_52W": 252, "VOLUME_PARTICIPATION": 21}[metric]
    fields = ("volume",) if metric == "VOLUME_PARTICIPATION" else (("high", "low") if metric in {"HIGH_52W", "LOW_52W"} else ("close",))
    bars, reason = window(item, evidence, session, size, fields)
    if bars is None:
        return None, reason
    if metric == "ADVANCERS":
        return bars[-1]["close"] > bars[-2]["close"], None
    if metric == "DECLINERS":
        return bars[-1]["close"] < bars[-2]["close"], None
    if metric.startswith("ABOVE_MA"):
        return bars[-1]["close"] > sum(bar["close"] / size for bar in bars), None
    if metric == "HIGH_52W":
        return bars[-1]["high"] >= max(bar["high"] for bar in bars), None
    if metric == "LOW_52W":
        return bars[-1]["low"] <= min(bar["low"] for bar in bars), None
    average = sum(bar["volume"] / 20 for bar in bars[:-1])
    return (bars[-1]["volume"] > average, None) if average > 0 else (None, "ZERO_VOLUME_BASELINE")


def observation(metric, results, population, base_exclusions=None):
    exclusions = Counter(base_exclusions or {})
    eligible = [value for value, reason in results if value is not None]
    exclusions.update(reason for value, reason in results if value is None)
    denominator, numerator = len(eligible), sum(eligible)
    reasons = []
    if denominator < MIN_SAMPLE:
        reasons.append("BELOW_MINIMUM_SAMPLE")
    if population and denominator / population < MIN_COVERAGE:
        reasons.append("BELOW_MINIMUM_COVERAGE")
    state = "UNAVAILABLE" if not denominator else ("SUPPRESSED" if reasons else "AVAILABLE")
    return {"metric": metric, "numerator": numerator, "denominator": denominator,
            "excluded_count": population - denominator, "value": numerator / denominator if state == "AVAILABLE" else None,
            "state": state, "reasons": reasons, "excluded_reasons": dict(sorted(exclusions.items()))}


def breadth(items, evidence, session, population, *, base_exclusions=None):
    return [observation(metric, [evaluate(item, evidence, session, metric) for item in items],
                        population, base_exclusions) for metric in METRICS]


def comparable_breadth(current, previous, current_evidence, previous_evidence, session, previous_session, population=None):
    """Each metric uses precisely the members valid in BOTH generations."""
    result = []
    population = len(current.keys() & previous.keys()) if population is None else population
    for metric in METRICS:
        pairs = [(evaluate(current[key], current_evidence, session, metric),
                  evaluate(previous[key], previous_evidence, previous_session, metric)) for key in sorted(current.keys() & previous.keys())]
        valid = [(a, b) for a, b in pairs if a[0] is not None and b[0] is not None]
        excluded = {"NOT_ELIGIBLE_IN_BOTH_GENERATIONS": population - len(valid)}
        now = observation(metric, [a for a, b in valid], population, excluded)
        then = observation(metric, [b for a, b in valid], population, excluded)
        result.append({"metric": metric, "current": now, "previous": then,
                       "change": now["value"] - then["value"] if now["value"] is not None and then["value"] is not None else None})
    return result


def aggregate(values, population, unit):
    present = [value for value in values if value is not None]
    enough = len(present) >= MIN_SAMPLE and (population == 0 or len(present) / population >= MIN_COVERAGE)
    ordered = sorted(present)
    middle = len(ordered) // 2
    value = (ordered[middle] if len(ordered) % 2 else ordered[middle - 1] / 2 + ordered[middle] / 2) if enough else None
    return {"value": value, "sample_size": len(present),
            "excluded_count": population - len(present), "unit": unit}


def risk_liquidity(item, evidence, session):
    bars, _ = window(item, evidence, session, 21, ("close",))
    returns = [] if bars is None else [bars[i]["close"] / bars[i - 1]["close"] - 1 for i in range(1, 21)]
    volatility = pstdev(returns) if returns and all(isfinite(value) for value in returns) else None
    bars, _ = window(item, evidence, session, 20, ("close", "volume"))
    values = [] if bars is None else [bar["close"] * bar["volume"] / 20 for bar in bars]
    turnover = sum(values) if values and all(isfinite(value) for value in values) else None
    if turnover is not None and not isfinite(turnover):
        turnover = None
    return volatility, turnover
