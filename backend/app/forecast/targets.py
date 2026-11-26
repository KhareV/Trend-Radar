"""Forecast targets. Decision at the CLOSE of session t (only information known by then); earliest execution at the OPEN of session t+1; the outcome of horizon h is measured from that open to the
close of session t+h. A relative outcome subtracts the cross-sectional mean of the same window (universe-relative), so market-wide moves do not masquerade as stock-picking skill.

Price basis: the saved history is provider-adjusted OHLC (the original fetcher used auto_adjust=True). Returns on an adjusted series are the right basis for return labels, but the series is NOT an
exchange quote history. Benchmark-index-relative outcomes need index history that the saved generation does not carry; that is recorded as a data requirement, not approximated."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

from app.scans.sessions import phantom_dates

HORIZONS = {"H5": 5, "H20": 20, "H60": 60}
HORIZON_TEXT = {"H5": "5 trading sessions", "H20": "20 trading sessions (about one month)", "H60": "60 trading sessions (about one quarter)"}
WARMUP_SESSIONS = 252          # the frozen legacy_v1 features need up to a year of history (12-1 momentum, 52-week range, 200-day MA)
MIN_BLOCK_SESSIONS = 120       # a train, a validation and a locked-test block of at least about six months each
CORPORATE_ACTION_BREAK = 0.35   # an overnight move larger than this on an adjusted series is a suspected unadjusted corporate action (demerger, consolidation), not a return
MIN_NAMES = 100                # fewer securities than this cannot give a meaningful cross-sectional rank


@dataclass(frozen=True)
class Panel:
    """Aligned daily bars. `dates` are the sessions every included security shares; opens/closes map ticker -> list aligned to dates (None where the security has no usable bar)."""
    dates: tuple[str, ...]
    opens: dict[str, list]
    closes: dict[str, list]
    breaks: dict[str, tuple[int, ...]] = None       # type: ignore[assignment]  # ticker -> sessions entered through a suspected unadjusted corporate action


def build_panel(charts: dict[str, dict | None], min_coverage: float = 0.9) -> Panel:
    """From v1 chart payloads (candles with time/open/close). Only sessions present for at least `min_coverage` of the securities are kept; nothing is forward-filled."""
    by_date: dict[str, int] = {}
    series: dict[str, dict[str, tuple]] = {}
    phantom = phantom_dates(chart["candles"] for chart in charts.values() if chart and chart.get("candles"))      # exchange holidays the provider filled with flat, zero-volume bars
    for t, chart in charts.items():
        if not chart or not chart.get("candles"):
            continue
        rows = {c["time"]: (c.get("open"), c.get("close")) for c in chart["candles"] if isinstance(c.get("time"), str) and c["time"] not in phantom}
        series[t] = rows
        for d in rows:
            by_date[d] = by_date.get(d, 0) + 1
    need = min_coverage * max(1, len(series))
    dates = tuple(sorted(d for d, n in by_date.items() if n >= need))
    ok = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and isfinite(v) and v > 0      # noqa: E731
    opens = {t: [(r.get(d, (None, None))[0] if ok(r.get(d, (None, None))[0]) else None) for d in dates] for t, r in series.items()}
    closes = {t: [(r.get(d, (None, None))[1] if ok(r.get(d, (None, None))[1]) else None) for d in dates] for t, r in series.items()}
    return Panel(dates, opens, closes, breaks={t: _breaks(closes[t]) for t in closes})


def _breaks(closes: list) -> tuple[int, ...]:
    """Indices i where the close moved by more than CORPORATE_ACTION_BREAK from the previous available close (the move into session i)."""
    out, prev = [], None
    for i, c in enumerate(closes):
        if c is not None:
            if prev is not None and abs(c / prev - 1.0) > CORPORATE_ACTION_BREAK:
                out.append(i)
            prev = c
    return tuple(out)


def forward_return(panel: Panel, ticker: str, t: int, h: int) -> float | None:
    """Return from the open of session t+1 to the close of session t+h, or None if either bar is missing or the window is not yet complete."""
    if t + h >= len(panel.dates):
        return None
    if panel.breaks and any(t + 1 <= b <= t + h for b in panel.breaks.get(ticker, ())):
        return None                                      # the window crosses a suspected unadjusted corporate action: not a return, so it is left out
    entry, exit_ = panel.opens[ticker][t + 1], panel.closes[ticker][t + h]
    return None if entry is None or exit_ is None else exit_ / entry - 1.0


def relative_outcomes(panel: Panel, t: int, h: int) -> dict[str, float]:
    raw = {tk: r for tk in panel.closes if (r := forward_return(panel, tk, t, h)) is not None}
    if len(raw) < MIN_NAMES:
        return {}
    mean = sum(raw.values()) / len(raw)
    return {tk: r - mean for tk, r in raw.items()}


def required_sessions(h: int) -> int:
    """History a valid estimate needs: the feature warm-up, three blocks (train, validation, locked test), an embargo of h sessions between blocks and the final outcome window."""
    return WARMUP_SESSIONS + 3 * MIN_BLOCK_SESSIONS + 2 * h + h
