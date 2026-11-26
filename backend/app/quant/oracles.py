from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, datetime
from hashlib import sha256
import json

from app.data.identity import require_utc
from app.data.market_contract import PriceBar, PriceBasis, QualityState


def _finite_ratio(numerator: float, denominator: float) -> float:
    if denominator <= 0 or not math.isfinite(numerator) or not math.isfinite(denominator):
        raise ValueError("ratio requires finite positive inputs")
    value = numerator / denominator
    if not math.isfinite(value) or value <= 0:
        raise ValueError("ratio is not representable as a finite positive float")
    return value


def select_as_known_closes(
    bars: Sequence[PriceBar], *, as_known_at: datetime, listing_id: str,
) -> tuple[tuple[float, ...], str]:
    """Fixture-only PIT selection with stable series digest; no silent vintage mix."""
    require_utc(as_known_at)
    selected = [
        bar for bar in bars
        if bar.listing_id == listing_id
        and bar.available_at is not None and bar.available_at <= as_known_at
        and bar.session_date <= as_known_at.date()
    ]
    if not selected:
        raise ValueError("no as-known bars")
    if any(bar.provider != "SYNTHETIC" or bar.rights_id != "SYNTHETIC_ONLY"
           or bar.basis is not PriceBasis.RECONSTRUCTED_AS_KNOWN
           or bar.quality_state is not QualityState.VALID
           or not math.isfinite(bar.close) or bar.close <= 0 for bar in selected):
        raise ValueError("invalid basis, quality, rights or close in as-known bars")
    vintages = {bar.adjustment_vintage for bar in selected}
    if len(vintages) != 1:
        raise ValueError("mixed adjustment vintages")
    selected.sort(key=lambda item: item.session_date)
    if len({bar.session_date for bar in selected}) != len(selected):
        raise ValueError("duplicate as-known session")
    payload = [
        (bar.session_date.isoformat(), bar.close, bar.adjustment_vintage, bar.revision_id,
         bar.available_at.isoformat()) for bar in selected
    ]
    digest = sha256(json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    return tuple(bar.close for bar in selected), digest


def relative_strength_raw(
    closes: Sequence[float],
    *,
    windows: tuple[int, ...] = (63, 126, 189, 252),
    weights: tuple[float, ...] = (0.4, 0.2, 0.2, 0.2),
) -> float:
    """Weighted close-to-close return oracle, with no neutral missing fallback."""
    if len(windows) != len(weights) or not closes:
        raise ValueError("windows and weights must be non-empty and aligned")
    if (any(window <= 0 for window in windows)
            or any(not math.isfinite(weight) or weight < 0 for weight in weights)
            or abs(sum(weights) - 1) > 1e-9):
        raise ValueError("invalid RS windows or weights")
    if len(closes) <= max(windows):
        raise ValueError("insufficient history for relative strength")
    if any(not math.isfinite(float(value)) or float(value) <= 0 for value in closes):
        raise ValueError("closes must be finite and positive")
    latest = float(closes[-1])
    value = sum(weight * (_finite_ratio(latest, float(closes[-window - 1])) - 1.0)
                for window, weight in zip(windows, weights))
    if not math.isfinite(value):
        raise ValueError("relative strength is not finite")
    return value


def sharpe_like(
    returns: Sequence[float],
    *,
    annualization_factor: int = 252,
    risk_free_rate_annual: float = 0.065,
) -> float:
    """Legacy arithmetic annual return minus annual risk-free, divided by sample volatility."""
    if (len(returns) < 2 or not isinstance(annualization_factor, int)
            or annualization_factor <= 0 or not math.isfinite(risk_free_rate_annual)):
        raise ValueError("at least two returns and a positive annualization factor are required")
    if any(not math.isfinite(float(value)) for value in returns):
        raise ValueError("returns must be finite")
    try:
        mean = math.fsum(float(value) / len(returns) for value in returns)
        variance = math.fsum((float(value) - mean) ** 2 / (len(returns) - 1) for value in returns)
        numerator = mean * annualization_factor - risk_free_rate_annual
        denominator = math.sqrt(variance) * math.sqrt(annualization_factor)
        result = numerator / denominator if denominator > 0 else math.nan
    except (OverflowError, ZeroDivisionError) as exc:
        raise ValueError("Sharpe-like arithmetic is not finite") from exc
    if not all(map(math.isfinite, (mean, variance, numerator, denominator, result))) or variance <= 0:
        raise ValueError("Sharpe-like ratio is undefined or not finite")
    return result


def momentum_12_1(closes: Sequence[float]) -> float:
    """Mathematically available 252-to-21-session return; legacy has a 254-row gate."""
    if len(closes) < 253 or any(not math.isfinite(float(x)) or x <= 0 for x in closes):
        raise ValueError("253 finite positive closes required")
    return _finite_ratio(float(closes[-22]), float(closes[-253])) - 1.0


def mansfield_aligned(stock: Sequence[tuple[str, float]], benchmark: Sequence[tuple[str, float]]) -> float:
    """Strict same-session 252-interval relative ratio; rejects stale terminal benchmark."""
    if len(stock) < 253 or len(benchmark) < 253 or [x[0] for x in stock] != [x[0] for x in benchmark]:
        raise ValueError("stock and benchmark sessions must align exactly")
    try:
        sessions = [date.fromisoformat(day) for day, _ in stock]
    except (TypeError, ValueError) as exc:
        raise ValueError("benchmark sessions must be ISO dates") from exc
    if any(previous >= current for previous, current in zip(sessions, sessions[1:])):
        raise ValueError("benchmark sessions must be strictly chronological and unique")
    if any(not math.isfinite(x[1]) or x[1] <= 0 for x in [*stock, *benchmark]):
        raise ValueError("positive finite prices required")
    current = _finite_ratio(stock[-1][1], benchmark[-1][1])
    prior = _finite_ratio(stock[-253][1], benchmark[-253][1])
    return _finite_ratio(current, prior) - 1.0


def high_proximity_score(closes: Sequence[float]) -> float:
    if len(closes) < 2 or any(not math.isfinite(float(x)) or x <= 0 for x in closes):
        raise ValueError("valid price range required")
    window = closes[-252:]
    low, high = min(window), max(window)
    if high == low:
        raise ValueError("flat range is unavailable, not neutral")
    fraction = (closes[-1] - low) / (high - low)
    if not math.isfinite(fraction):
        raise ValueError("price range fraction is not finite")
    return max(0.0, min(100.0, 100 * fraction))


def fip_score(closes: Sequence[float], lookback: int = 252) -> float:
    if len(closes) <= lookback or lookback <= 21 or any(not math.isfinite(float(x)) or x <= 0 for x in closes):
        raise ValueError("valid 12-to-1 price window required")
    segment = closes[-(lookback + 1):-21]
    changes = [_finite_ratio(segment[i], segment[i - 1]) - 1 for i in range(1, len(segment))]
    raw = _finite_ratio(segment[-1], segment[0]) - 1
    sign = 1 if raw > 0 else -1 if raw < 0 else 0
    id_metric = sign * (sum(x < 0 for x in changes) - sum(x > 0 for x in changes)) / len(changes)
    return max(0.0, min(100.0, 50 - 50 * id_metric))


def volume_score(today_volume: float, prior_20: Sequence[float], *, pocket_pivot: bool = False) -> float:
    if len(prior_20) != 20 or not math.isfinite(today_volume) or today_volume < 0 or any(
        not math.isfinite(x) or x < 0 for x in prior_20
    ) or sum(prior_20) == 0:
        raise ValueError("valid 20-session volume reference required")
    average = math.fsum(value / len(prior_20) for value in prior_20)
    if average <= 0 or not math.isfinite(average):
        raise ValueError("volume reference is not representable")
    ratio = today_volume / average
    if not math.isfinite(ratio):
        raise ValueError("volume ratio is not finite")
    if pocket_pivot:
        return 100.0
    if ratio >= 1.5:
        return max(50.0, min(100.0, (ratio - 1) / 2 * 100))
    return max(0.0, min(50.0, (ratio - 0.5) * 50))


def adx_score(adx: float, floor: float = 20, strong: float = 40) -> float:
    if (not all(map(math.isfinite, (adx, floor, strong)))
            or not 0 <= adx <= 100 or not 0 < floor < strong):
        raise ValueError("valid ADX and thresholds required")
    if adx < floor:
        return adx / floor * 20
    if adx < strong:
        return 20 + (adx - floor) / (strong - floor) * 60
    return 80 + min(20, (adx - strong) / 10 * 20)


def vcp_stage_oracle(contractions: Sequence[float], volumes: Sequence[float]) -> float:
    """Hand-stage quality oracle; swing extraction remains independently tested."""
    if len(contractions) < 3 or len(contractions) != len(volumes):
        raise ValueError("three aligned contraction stages required")
    if any(not 0 < x < 1 for x in contractions) or any(not math.isfinite(x) or x <= 0 for x in volumes):
        raise ValueError("invalid contraction or volume")
    if any(contractions[i] >= contractions[i - 1] - 0.02 or volumes[i] >= volumes[i - 1]
           for i in range(1, len(contractions))):
        raise ValueError("contraction chain is not tightening")
    valid_transitions = len(contractions) - 1
    return round((0.4 * (1 - contractions[-1]) + 0.6 * min(valid_transitions / 4, 1)) * 100, 1)
