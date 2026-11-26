"""Long daily-history panel built from the research store written by tools/personal/history_backfill.py (RAW OHLC + Adj Close + actions, never mixed).

Conventions (stated once, used everywhere):
  * sessions = the ^NSEI trading calendar (a clean exchange calendar; stock bars on other dates are dropped, so holidays the provider filled in cannot become sessions);
  * returns and features use the ADJUSTED series: adj factor = Adj Close / raw Close, applied to raw Open/High/Low (this equals yfinance auto_adjust=True, i.e. what the original scans stored);
  * raw Close x Volume gives the traded-value proxy for liquidity;
  * a bar is valid only if all four prices are finite and positive and high >= low; invalid bars become NaN, never repaired or forward-filled;
  * the universe is TODAY'S scored survivors: universe_evidence_grade CURRENT_SURVIVOR_CONDITIONED (index entry after a rally biases results upward; delisted names are absent).
The adjustment is retroactive (RECONSTRUCTED_PRICE_HINDCAST); features at an origin use only data up to the origin, but the adjustment factors themselves were computed with later corporate actions."""
from __future__ import annotations

import gzip
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

BENCH = "^NSEI"
BENCH500 = "^CRSLDX"


@dataclass(frozen=True)
class LongPanel:
    dates: tuple[str, ...]
    tickers: tuple[str, ...]
    open: np.ndarray        # N x D adjusted, NaN where invalid / not listed
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    raw_close: np.ndarray
    volume: np.ndarray
    bench: np.ndarray       # ^NSEI close per date (price index; NOT a total-return index)
    bench500: np.ndarray    # ^CRSLDX close per date (price index; NOT a total-return index), NaN where missing
    first_valid: np.ndarray  # N: index of the first valid bar


def _read(path: Path) -> pd.DataFrame | None:
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            df = pd.read_csv(fh, index_col=0, parse_dates=True)
    except (OSError, ValueError):
        return None
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df if {"Open", "High", "Low", "Close", "Adj Close", "Volume"} <= set(df.columns) else None


def _fill_row(df: pd.DataFrame, cal, a: int, O, H, L, C, RC, V, first) -> None:
    """one security's row of the panel on the session calendar `cal`: adjusted OHLC (provider factor Adj Close / Close), raw close and volume; invalid bars stay NaN."""
    df = df.reindex(cal)
    o, h, l, c, ac, v = (df[k].to_numpy(float) for k in ("Open", "High", "Low", "Close", "Adj Close", "Volume"))
    ok = np.isfinite([o, h, l, c, ac]).all(axis=0) & (np.minimum.reduce([o, h, l, c, ac]) > 0) & (h >= l)
    with np.errstate(invalid="ignore", divide="ignore"):
        f = ac / c
    for dst, src in ((O, o * f), (H, h * f), (L, l * f), (C, ac)):
        dst[a] = np.where(ok, src, np.nan)
    RC[a] = np.where(ok, c, np.nan)
    V[a] = np.where(ok & np.isfinite(v), v, np.nan)
    idx = np.where(ok)[0]
    first[a] = idx[0] if idx.size else -1


def load_symbol(store: Path, symbol: str) -> LongPanel | None:
    """ONE security on the benchmark session calendar, built by exactly the same row code and price-basis corrections as load_store (so a stock page shows
    the prices the research used); None when the security or the benchmark is missing."""
    bench = _read(store / (BENCH + ".csv.gz"))
    df = _read(store / (symbol.replace("/", "_") + ".csv.gz"))
    if bench is None or df is None:
        return None
    cal = bench["Close"].dropna()
    cal = cal[cal > 0].index
    D = len(cal)
    O, H, L, C, RC, V = (np.full((1, D), np.nan) for _ in range(6))
    first = np.full(1, -1, dtype=int)
    _fill_row(df, cal, 0, O, H, L, C, RC, V, first)
    panel = LongPanel(tuple(d.strftime("%Y-%m-%d") for d in cal), (symbol,), O, H, L, C, RC, V, bench["Close"].reindex(cal).to_numpy(float), np.full(D, np.nan), first)
    from .pricebasis import apply as _apply_price_basis, load_sidecar
    return _apply_price_basis(panel, load_sidecar(store))


def load_store(store: Path) -> LongPanel:
    man = {}
    for line in (store / "manifest.ndjson").read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            man[r["symbol"]] = r
    bench = _read(store / (BENCH + ".csv.gz"))
    if bench is None:
        raise ValueError("the benchmark history (^NSEI) is missing: the session calendar cannot be built")
    cal = bench["Close"].dropna()
    cal = cal[cal > 0].index
    dates = tuple(d.strftime("%Y-%m-%d") for d in cal)
    syms = sorted(s for s, r in man.items() if r.get("rows", 0) > 0 and not s.startswith("^"))
    N, D = len(syms), len(cal)
    O, H, L, C, RC, V = (np.full((N, D), np.nan) for _ in range(6))
    first = np.full(N, -1, dtype=int)
    for a, s in enumerate(syms):
        df = _read(store / (s.replace("/", "_") + ".csv.gz"))
        if df is None:
            continue
        _fill_row(df, cal, a, O, H, L, C, RC, V, first)
    b500 = _read(store / (BENCH500 + ".csv.gz"))
    b500c = b500["Close"].reindex(cal).to_numpy(float) if b500 is not None else np.full(D, np.nan)
    panel = LongPanel(dates, tuple(syms), O, H, L, C, RC, V, bench["Close"].reindex(cal).to_numpy(float), b500c, first)
    from .pricebasis import apply as _apply_price_basis, load_sidecar         # exchange-verified price-basis corrections (sidecar next to the store; TR_PRICE_BASIS=off disables it)
    return _apply_price_basis(panel, load_sidecar(store))


def coverage_summary(p: LongPanel) -> dict:
    valid = np.isfinite(p.close)
    per = valid.sum(axis=1)
    return {"sessions": len(p.dates), "first": p.dates[0], "last": p.dates[-1], "securities": len(p.tickers),
            "securities_with_bars_in_year": {y: int(valid[:, [i for i, d in enumerate(p.dates) if d.startswith(str(y))]].any(axis=1).sum()) for y in (2005, 2010, 2015, 2020, 2025)},
            "median_valid_sessions": int(np.median(per)), "min_valid_sessions": int(per.min()), "max_valid_sessions": int(per.max()), "invalid_or_missing_cells_pct_after_listing": float(
                100 * np.mean([np.mean(~valid[a, p.first_valid[a]:]) for a in range(len(p.tickers)) if p.first_valid[a] >= 0]))}
