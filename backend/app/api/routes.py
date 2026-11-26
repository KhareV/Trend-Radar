"""
FastAPI route handlers.

All endpoints read from SQLite (pre-computed by the scanner) so they respond
instantly without live API calls.  The /scan endpoint triggers an on-demand
scan which may take several minutes.
"""

from __future__ import annotations

import json
import hmac
import os
import threading
import time
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query
from pydantic import BaseModel

from app.database import (
    get_engine,
    get_last_completed_scan,
    get_last_scan_status,
    get_sectors,
    latest_completed_scan_age_hours,
    load_leaderboard,
    load_scan_result,
)

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------------------
# Pydantic response models (loose — extra fields pass through)
# ---------------------------------------------------------------------------

class LeaderboardRow(BaseModel):
    model_config = {"extra": "allow"}
    ticker:            str
    name:              str | None
    sector:            str | None
    last_price:        float | None
    pct_change_1d:     float | None
    composite_score:   float | None
    rs_rank:           float | None
    trend_template_pass: bool | None
    vcp_detected:      bool | None
    sparkline_json:    str | None


class ScanResponse(BaseModel):
    status: str
    message: str


# ---------------------------------------------------------------------------
# Leaderboard
# ---------------------------------------------------------------------------

@router.get("/leaderboard", response_model=list[dict])
def get_leaderboard(
    sector:         str | None = Query(None, description="Filter by sector name"),
    min_price:      float | None = Query(None, ge=0),
    min_rs:         float | None = Query(None, ge=0, le=99),
    trend_template: bool | None = Query(None, description="Only trend-template passes"),
    vcp:            bool | None = Query(None, description="Only VCP setups"),
    sort_by:        str = Query("composite_score"),
    order:          str = Query("desc", pattern="^(asc|desc)$"),
    limit:          int = Query(100, ge=1, le=500),
    scan_date:      str | None = Query(None, description="YYYY-MM-DD; defaults to latest"),
):
    sd = date.fromisoformat(scan_date) if scan_date else None
    return build_leaderboard_payload(
        get_engine(),
        scan_date      = sd,
        sector         = sector,
        min_price      = min_price,
        min_rs         = min_rs,
        trend_template = trend_template,
        vcp            = vcp,
        sort_by        = sort_by,
        descending     = order == "desc",
        limit          = limit,
    )


def build_leaderboard_payload(
    engine,
    *,
    scan_date:      date | None = None,
    sector:         str | None = None,
    min_price:      float | None = None,
    min_rs:         float | None = None,
    trend_template: bool | None = None,
    vcp:            bool | None = None,
    sort_by:        str = "composite_score",
    descending:     bool = True,
    limit:          int = 100,
) -> list[dict]:
    """Shared leaderboard shaping — used by GET /leaderboard and the static exporter."""
    rows = load_leaderboard(
        engine         = engine,
        scan_date      = scan_date,
        sector         = sector,
        min_price      = min_price,
        min_rs         = min_rs,
        trend_template = trend_template,
        vcp            = vcp,
        sort_by        = sort_by,
        descending     = descending,
        limit          = limit,
    )

    # Parse sparkline JSON for convenience
    for row in rows:
        if row.get("sparkline_json"):
            try:
                row["sparkline"] = json.loads(row["sparkline_json"])
            except (json.JSONDecodeError, TypeError):
                row["sparkline"] = []
        else:
            row["sparkline"] = []

    return rows


# ---------------------------------------------------------------------------
# Single-stock detail
# ---------------------------------------------------------------------------

@router.get("/stock/{ticker}")
def get_stock(ticker: str, scan_date: str | None = Query(None)) -> dict[str, Any]:
    sd  = date.fromisoformat(scan_date) if scan_date else None
    row = build_stock_payload(ticker.upper(), get_engine(), scan_date=sd)
    if row is None:
        raise HTTPException(status_code=404, detail=f"No data for ticker {ticker!r}")
    return row


def build_stock_payload(ticker: str, engine, scan_date: date | None = None) -> dict[str, Any] | None:
    """
    Assemble the full stock-detail payload exactly as GET /stock/{ticker}
    returns it.  Returns None when the ticker has no scan row.

    Shared with the static exporter so offline clients see identical shapes.
    """
    row = load_scan_result(ticker, engine, scan_date=scan_date)
    if row is None:
        return None

    # Parse JSON blobs
    for key in ("sparkline_json", "top_factors_json"):
        raw = row.pop(key, None)
        field_name = key.replace("_json", "")
        try:
            row[field_name] = json.loads(raw) if raw else []
        except (json.JSONDecodeError, TypeError):
            row[field_name] = []

    # Build human-readable technical reads from stored values
    from app.signals.technicals import (
        _rsi_read, _macd_read, _stoch_read, _atr_read, _adx_read,
    )
    from app.config import ATR_STOP_MULTIPLIER

    row["rsi_read"]   = _rsi_read(row.get("rsi"))
    row["macd_read"]  = _macd_read(row.get("macd"), row.get("macd_signal"))
    row["stoch_read"] = _stoch_read(row.get("stoch_k"), row.get("stoch_d"))
    row["atr_read"]   = _atr_read(row.get("atr"), row.get("last_price"), ATR_STOP_MULTIPLIER)
    row["adx_read"]   = _adx_read(row.get("adx") or 0.0)

    # Entry signal
    row["entry_signal"] = _entry_signal(row)

    # Trend template criteria: rebuilt from stored values; "200-day MA rising" is read back from the recorded score (app/serving/tt_criteria.py)
    from app.serving.tt_criteria import complete as _complete_tt
    row["trend_template_criteria"] = _complete_tt(_get_tt_criteria(ticker, row), row.get("trend_template_score"), row.get("trend_template_pass"))

    return row


# ---------------------------------------------------------------------------
# Scan control
# ---------------------------------------------------------------------------

_scan_lock = threading.Lock()
_scan_running = False
_scan_last_started = 0.0
_scan_last_key: str | None = None


@router.post("/scan", response_model=ScanResponse)
def trigger_scan(background_tasks: BackgroundTasks, force_refresh: bool = False,
                 operator_token: str | None = Header(None, alias="X-Scan-Operator-Token"),
                 idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
                 origin: str | None = Header(None, alias="Origin")):
    """
    Kick off a scan in the background.

    The `_scan_running` flag is set *here* (under the lock) rather than inside
    the background task, so two quick `POST /api/scan` calls can never both
    slip through.  It's cleared in `_run_scan_bg`'s `finally`.
    """
    global _scan_running, _scan_last_started, _scan_last_key
    # The legacy scanner still uses real providers and non-atomic v1 tables.
    # It is disabled by default until an operator explicitly enables it.
    expected = os.getenv("TR_LEGACY_SCAN_OPERATOR_TOKEN", "")
    if os.getenv("TR_LEGACY_SCAN_ENABLED") != "1" or not expected:
        raise HTTPException(503, detail={"code": "SCAN_DISABLED"})
    if not operator_token or not hmac.compare_digest(operator_token, expected):
        raise HTTPException(403, detail={"code": "OPERATOR_REQUIRED"})
    if not idempotency_key or not 16 <= len(idempotency_key) <= 128:
        raise HTTPException(400, detail={"code": "IDEMPOTENCY_KEY_REQUIRED"})
    if origin:
        from app.config import CORS_ORIGINS
        if origin not in CORS_ORIGINS:
            raise HTTPException(403, detail={"code": "ORIGIN_DENIED"})
    # P20 does not implement a production principal/provider approval path.
    # Even valid legacy environment tokens cannot activate real scanning.
    raise HTTPException(503, detail={"code": "PRODUCTION_SCAN_BLOCKED"})


@router.get("/scan/status")
def scan_status() -> dict:
    """
    Rich scan status for the frontend.

    `is_running` reflects the *in-process* flag (accurate while this process is
    alive), while `last_completed`/`data_age_hours`/`is_stale` come from the DB
    so they survive restarts and are correct even when the server just booted.
    """
    from datetime import datetime
    engine = get_engine()
    last       = get_last_scan_status(engine)
    completed  = get_last_completed_scan(engine)
    age_hours  = latest_completed_scan_age_hours(engine)

    with _scan_lock:
        running = _scan_running

    return {
        **build_status_payload(
            engine,
            is_running = running,
            last       = last,
            completed  = completed,
            age_hours  = age_hours,
        ),
        "server_time": datetime.utcnow().isoformat() + "Z",
    }


def build_status_payload(
    engine,
    *,
    is_running: bool,
    last:      dict | None = None,
    completed: dict | None = None,
    age_hours: float | None = None,
) -> dict:
    """
    Scan-status dict shared by GET /scan/status and the static exporter.

    The live endpoint adds `server_time` on top of this.  `data_age_hours` and
    `is_stale` are computed against *now*, so when the exporter writes a static
    copy the frontend recomputes both from `last_completed_at` at read time.
    """
    if last is None:
        last = get_last_scan_status(engine)
    if completed is None:
        completed = get_last_completed_scan(engine)
    if age_hours is None:
        age_hours = latest_completed_scan_age_hours(engine)

    return {
        **(last or {"status": "no_scan_run"}),
        "is_running":            is_running,
        "has_data":              completed is not None,
        "last_completed_at":     (completed or {}).get("finished_at"),
        "data_age_hours":        round(age_hours, 2) if age_hours is not None else None,
        "is_stale":              age_hours is None or age_hours > _stale_threshold(),
        "stale_threshold_hours": _stale_threshold(),
    }


def _stale_threshold() -> int:
    from app.config import STALE_SCAN_MAX_AGE_HOURS
    return STALE_SCAN_MAX_AGE_HOURS


# ---------------------------------------------------------------------------
# Sectors list
# ---------------------------------------------------------------------------

@router.get("/sectors")
def list_sectors() -> list[str]:
    return get_sectors(get_engine())


# ---------------------------------------------------------------------------
# Config snapshot
# ---------------------------------------------------------------------------

@router.get("/config")
def get_config() -> dict:
    from app.config import (
        UNIVERSE,
        SIGNAL_WEIGHTS,
        RS_WEIGHTS,
        TT_MIN_RS_RANK,
        VCP_MIN_CONTRACTIONS,
        ADX_TRENDING_FLOOR,
    )
    return {
        "universe":           UNIVERSE,
        "signal_weights":     SIGNAL_WEIGHTS,
        "rs_return_weights":  RS_WEIGHTS,
        "tt_min_rs_rank":     TT_MIN_RS_RANK,
        "vcp_min_contractions": VCP_MIN_CONTRACTIONS,
        "adx_trending_floor": ADX_TRENDING_FLOOR,
    }


# ---------------------------------------------------------------------------
# Backtest (stub)
# ---------------------------------------------------------------------------

@router.get("/backtest/{ticker}")
def backtest(
    ticker:     str,
    start_date: str = Query("2020-01-01"),
    end_date:   str = Query("2024-12-31"),
) -> dict:
    from app.backtest import backtest_stub
    return backtest_stub(
        ticker     = ticker.upper(),
        start_date = date.fromisoformat(start_date),
        end_date   = date.fromisoformat(end_date),
    )


# ---------------------------------------------------------------------------
# OHLCV chart data for the detail view
# ---------------------------------------------------------------------------

@router.get("/stock/{ticker}/chart")
def get_chart_data(
    ticker: str,
    days:   int = Query(365, ge=30, le=730),
) -> dict[str, Any]:
    payload = build_chart_payload(ticker.upper(), days=days)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"No price data for {ticker!r}")
    return payload


def build_chart_payload(ticker: str, days: int = 365) -> dict[str, Any] | None:
    """
    Assemble the OHLCV + MA/BB chart payload exactly as GET /stock/{t}/chart
    returns it.  Returns None when there is no price data.

    Shared with the static exporter. Reads cached prices only; missing or stale
    cache never authorizes a provider request.
    """
    from app.database import load_prices
    import numpy as np

    # Cache-only: a GET must never trigger yfinance or another provider.
    df = load_prices(ticker, get_engine(), days=max(days, 380))
    if df is None or df.empty:
        return None

    df = df.tail(days)

    # Moving averages
    closes = df["Close"]
    ma50  = closes.rolling(50, min_periods=1).mean()
    ma150 = closes.rolling(150, min_periods=1).mean()
    ma200 = closes.rolling(200, min_periods=1).mean()

    # Bollinger Bands (20-day, 2σ)
    bb_mid   = closes.rolling(20, min_periods=1).mean()
    bb_std   = closes.rolling(20, min_periods=1).std()
    bb_upper = bb_mid + 2 * bb_std
    bb_lower = bb_mid - 2 * bb_std

    def _series_to_list(s):
        return [
            {"time": str(idx.date()), "value": round(float(v), 2) if not np.isnan(v) else None}
            for idx, v in s.items()
        ]

    candles = []
    for idx, row in df.iterrows():
        o, h, l, c = row["Open"], row["High"], row["Low"], row["Close"]
        if any(np.isnan(v) for v in (o, h, l, c)):
            continue
        candles.append({
            "time":   str(idx.date()),
            "open":   round(float(o), 2),
            "high":   round(float(h), 2),
            "low":    round(float(l), 2),
            "close":  round(float(c), 2),
            "volume": int(row["Volume"]) if not np.isnan(row["Volume"]) else 0,
        })

    return {
        "candles":  candles,
        "ma50":     _series_to_list(ma50),
        "ma150":    _series_to_list(ma150),
        "ma200":    _series_to_list(ma200),
        "bb_upper": _series_to_list(bb_upper),
        "bb_lower": _series_to_list(bb_lower),
        "bb_mid":   _series_to_list(bb_mid),
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _entry_signal(row: dict) -> dict:
    """Return a simple Signal label and reasoning."""
    score = row.get("composite_score") or 0
    tt    = row.get("trend_template_pass") or False
    vcp   = row.get("vcp_detected") or False
    rs    = row.get("rs_rank") or 0
    pivot = row.get("vcp_pivot")
    price = row.get("last_price")

    # A VCP pivot is only an actionable buy-point while price is still at/below
    # it. If price has already pushed above the pivot, the base has broken out
    # (or the detected base is stale) — telling the user to "buy above pivot"
    # below the current price is misleading. Detect that case explicitly.
    pivot_cleared = (
        vcp and pivot is not None and price is not None and float(price) > float(pivot)
    )

    if pivot_cleared and tt and rs >= 70:
        label  = "Extended"
        reason = (
            f"VCP base pivot ({pivot}) is already cleared — price ({price}) is "
            "trading above the entry. The breakout has occurred; chasing here "
            "means buying extended. Wait for a new base or a pullback toward the pivot."
        )
        entry  = f"Pivot already cleared — extended above entry ({pivot}). Avoid chasing."
    elif vcp and tt and rs >= 70:
        label  = "Breakout"
        reason = "VCP setup + Trend Template pass + RS ≥ 70. Watch for volume breakout above pivot."
        entry  = f"Buy above pivot: {pivot}" if pivot else "Watch for volume breakout above base high."
    elif tt and rs >= 70:
        label  = "Setup forming"
        reason = "Trend Template criteria met and RS strong. Waiting for VCP tightening."
        entry  = "Wait for a low-volume consolidation followed by a volume breakout."
    elif score >= 60:
        label  = "Watch"
        reason = "Composite score is elevated but setup criteria not fully met."
        entry  = "Monitor for Trend Template improvement and volume confirmation."
    else:
        label  = "No setup"
        reason = "Insufficient momentum or trend conditions."
        entry  = "Do not enter. Re-evaluate if fundamentals or price action improves."

    return {
        "label":  label,
        "reason": reason,
        "entry":  entry,
        # Surfaced so consumers can render the pivot as informational (already
        # cleared) rather than as an actionable buy trigger.
        "pivot":          pivot,
        "pivot_cleared":  pivot_cleared,
        "disclaimer": (
            "This is an educational signal based on historical patterns. "
            "It is NOT investment advice. Past patterns do not guarantee future results."
        ),
    }


def _get_tt_criteria(ticker: str, row: dict) -> dict:
    """Return a mapping of Trend Template criterion → pass/fail."""
    return {
        "Price > 50-day MA":         _bool(row.get("last_price"), row.get("ma50"), "gt"),
        "Price > 150-day MA":        _bool(row.get("last_price"), row.get("ma150"), "gt"),
        "Price > 200-day MA":        _bool(row.get("last_price"), row.get("ma200"), "gt"),
        "150-day MA > 200-day MA":   _bool(row.get("ma150"), row.get("ma200"), "gt"),
        "Price ≥ 30% above 52-wk low":
            _pct_above(row.get("last_price"), row.get("week52_low"), 0.30),
        "Price within 25% of 52-wk high":
            _pct_within(row.get("last_price"), row.get("week52_high"), 0.25),
        "RS Rank ≥ 70":              (row.get("rs_rank") or 0) >= 70,
        "200-day MA rising":         None,  # requires time-series; marked unknown here
    }


def _bool(a, b, op: str) -> bool | None:
    if a is None or b is None:
        return None
    if op == "gt":
        return float(a) > float(b)
    return None


def _pct_above(price, low, threshold: float) -> bool | None:
    if price is None or low is None or low == 0:
        return None
    return (float(price) - float(low)) / float(low) >= threshold


def _pct_within(price, high, tolerance: float) -> bool | None:
    if price is None or high is None or high == 0:
        return None
    return (float(high) - float(price)) / float(high) <= tolerance


def _run_scan_bg(force_refresh: bool) -> None:
    """Compatibility entry point; real scanning requires future owner approval."""
    raise RuntimeError("PRODUCTION_SCAN_BLOCKED")
