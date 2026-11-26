"""Synthetic-only P02 market quality preview; no real market data is exposed."""
from __future__ import annotations

from datetime import date, datetime, timezone
import os

from fastapi import APIRouter, HTTPException, Query

from app.data.market_calendar import MarketSession, SessionCalendar

router = APIRouter(prefix="/api/v2/market", tags=["market"])


@router.get("/session-quality")
def session_quality(as_known_at: datetime = Query(...)) -> dict:
    if os.getenv("TR_MARKET_FIXTURE_MODE") != "1":
        raise HTTPException(503, detail={"code": "RIGHTS_BLOCKED", "message": "No authorized market source configured"})
    if as_known_at.tzinfo is None or as_known_at.utcoffset() is None or as_known_at.utcoffset().total_seconds() != 0:
        raise HTTPException(422, detail={"code": "UTC_REQUIRED"})
    # Fixed, invented sessions: not a claim about an official exchange calendar.
    calendar = SessionCalendar((MarketSession("NSE", date(2024, 1, 2),
        datetime(2024, 1, 2, 3, 45, tzinfo=timezone.utc),
        datetime(2024, 1, 2, 10, tzinfo=timezone.utc), "REGULAR", "fixture-v1"),))
    latest = calendar.latest_closed("NSE", as_known_at)
    return {"rights_mode": "SYNTHETIC_ONLY", "source_id": "trendradar_fixture",
            "calendar_version": "fixture-v1", "quality_state": "NO_BARS",
            "last_completed_session": latest.session_date.isoformat() if latest else None,
            "last_close_at_utc": latest.close_at_utc.isoformat() if latest else None,
            "available_at": datetime(2024, 1, 2, 10, tzinfo=timezone.utc).isoformat() if latest else None,
            "as_known_at": as_known_at.isoformat(), "scan_run_id": None,
            "method_version": "P02_fixture_v1", "counts": {"valid": 0, "quarantined": 0},
            "message": "No authorized price bars configured"}
