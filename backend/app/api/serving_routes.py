"""Disabled-by-default P05 synthetic fixture serving endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

from app.serving.contracts import ChartEnvelope, LeaderboardEnvelope, ServingStatus, StockEnvelope
from app.serving.query import Query
from app.serving.service import ServingError, configured_store, leaderboard, pinned_item, status

router = APIRouter(prefix="/api/v2/serving", tags=["fixture-serving"])


def _error(exc: ServingError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"schema_version": "P05_V1", "code": exc.code})


@router.get("/leaderboard", response_model=LeaderboardEnvelope)
def serving_leaderboard(
    sector: str | None = None, min_price: float | None = None, min_rs: float | None = None,
    trend_template: bool | None = None, vcp: bool | None = None,
    sort_by: str = "composite_score", order: str = "desc", limit: int = 100,
    cursor: str | None = None,
) -> dict:
    try:
        q = Query(sector, min_price, min_rs, trend_template, vcp, sort_by, order)
        return leaderboard(configured_store(), q, limit, cursor)
    except (ServingError, ValueError) as exc:
        raise _error(exc if isinstance(exc, ServingError) else ServingError("INVALID_QUERY")) from exc


@router.get("/stocks/{listing_id}", response_model=StockEnvelope)
def serving_stock(listing_id: str, scan_run_id: str, manifest_sha256: str) -> dict:
    try:
        return pinned_item(configured_store(), listing_id, scan_run_id, manifest_sha256)
    except ServingError as exc:
        raise _error(exc) from exc


@router.get("/stocks/{listing_id}/chart", response_model=ChartEnvelope)
def serving_chart(listing_id: str, scan_run_id: str, manifest_sha256: str) -> dict:
    try:
        return pinned_item(configured_store(), listing_id, scan_run_id, manifest_sha256, chart=True)
    except ServingError as exc:
        raise _error(exc) from exc


@router.get("/status", response_model=ServingStatus)
def serving_status() -> dict:
    try:
        return status(configured_store())
    except ServingError as exc:
        if exc.code == "RIGHTS_BLOCKED":
            return {"schema_version": "P05_V1", "mode": "RIGHTS_BLOCKED", "scan_run_id": None,
                    "rights_mode": "UNKNOWN", "quality": None}
        raise _error(exc) from exc


# ---- LEGACY_V1_VIEW: the original v1 JSON shapes from the same pinned generation (see app/serving/legacy_view.py) ----
from app.serving import legacy_view as _legacy


def _legacy_call(fn, *args):
    try:
        return fn(*args)
    except ServingError as exc:
        raise _error(exc) from exc


@router.get("/legacy/leaderboard", response_model=None)
def legacy_leaderboard() -> dict:
    return _legacy_call(_legacy.leaderboard)


@router.get("/legacy/sectors", response_model=None)
def legacy_sectors() -> dict:
    return _legacy_call(_legacy.sectors)


@router.get("/legacy/status", response_model=None)
def legacy_status() -> dict:
    return _legacy_call(_legacy.status)


@router.get("/legacy/stocks/{ticker}", response_model=None)
def legacy_stock(ticker: str) -> dict:
    if not ticker or len(ticker) > 40 or not all(c.isalnum() or c in "&-._" for c in ticker):
        raise _error(ServingError("INVALID_QUERY"))
    return _legacy_call(_legacy.stock, ticker)


@router.get("/forecast/status", response_model=None)
def forecast_status() -> dict:
    """What is, and is not, honestly forecastable from the pinned generation (app/forecast/service.py). Read-only."""
    from app.forecast import service as _forecast
    return _legacy_call(_forecast.status)


@router.get("/forecast/universe", response_model=None)
def forecast_universe() -> dict:
    """Every stock in the current research ranking (ticker and percentiles only); an empty list when none exists yet. Read-only."""
    from app.forecast import service as _forecast
    out = _forecast.research_universe()
    if out is None:                                         # nothing to list is a normal state (no refresh yet), not an error: an empty list, so the page can say so without a failed request
        return {"schema": "TR_FORECAST_UNIVERSE_V1", "origin_session": None, "eligible_count": 0, "rows": []}
    return out


@router.get("/forecast/stock/{ticker}", response_model=None)
def forecast_stock(ticker: str, response: Response = None) -> dict:  # type: ignore[assignment]
    """One named stock: ranking percentile, return distribution for the stated entry and exit, older immutable forecasts (outcomes only where the public
    projection allows), and the evidence. Read-only; every state is explicit. Never cached: the projection depends on the receipt and drift state."""
    from app.forecast import service as _forecast
    if response is not None:
        response.headers["Cache-Control"] = "no-store"
    try:
        return _forecast.stock_forecast(ticker)
    except ValueError as exc:
        raise _error(ServingError("INVALID_QUERY")) from exc


@router.get("/forecast/operations", response_model=None)
def forecast_operations(response: Response = None) -> dict:  # type: ignore[assignment]
    """Read-only operational receipt of the weekly return-range stream: scheduled weeks, attempts, issues, abstentions, misses and issue-time support. No outcome is read."""
    from app.forecast import service as _forecast
    if response is not None:
        response.headers["Cache-Control"] = "no-store"
    return _legacy_call(_forecast.operations)


@router.get("/forecast/stock/{ticker}/context", response_model=None)
def forecast_stock_context(ticker: str) -> dict:
    """One stock's measured research inputs, recent exchange announcements and anonymous insider summary. Read-only context; not a forecast."""
    from app.forecast import service as _forecast
    try:
        return _forecast.stock_context(ticker)
    except ValueError as exc:
        raise _error(ServingError("INVALID_QUERY")) from exc


@router.get("/forecast/stock/{ticker}/price-history", response_model=None)
def forecast_stock_price_history(ticker: str) -> dict:
    """One stock's full daily price history from the local research store (the long chart ranges). Read-only."""
    from app.forecast import service as _forecast
    try:
        return _forecast.stock_price_history(ticker)
    except ValueError as exc:
        raise _error(ServingError("INVALID_QUERY")) from exc
