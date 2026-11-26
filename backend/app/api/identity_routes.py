"""Additive v2 identity contract. Real-source publication is disabled."""
from __future__ import annotations

from datetime import date, datetime, timezone
import os
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from app.data.provider_contract import fixture_universe
from app.data.rights import Decision, Operation, RightsRecord, RightsRegistry


router = APIRouter(prefix="/api/v2/identity", tags=["identity"])
_fixture_rights = RightsRegistry((RightsRecord(
    rights_id="fixture_public", provider="trendradar_fixture", dataset="universe",
    jurisdiction="TEST", operation=Operation.PUBLIC_SNAPSHOT, asset_field="membership",
    agreement_ref="SYNTHETIC_FIXTURE_ONLY", agreement_version="1", permitted=True,
    reviewed_at=datetime(2000, 1, 1, tzinfo=timezone.utc)),))


@router.get("/universe")
def get_fixture_universe(
    session_date: date = Query(...),
    as_known_at: datetime = Query(...),
    offset: int = Query(0, ge=0),
    limit: Optional[int] = Query(None, ge=0, le=20_000),
    fixture_count: int = Query(4, ge=0, le=20_000),
) -> dict:
    """Synthetic contract preview; never serves the local real-issuer CSV."""
    if os.getenv("TR_IDENTITY_FIXTURE_MODE") != "1":
        raise HTTPException(503, detail={"code": "RIGHTS_BLOCKED",
                                         "message": "No authorized public universe source configured"})
    if as_known_at.tzinfo is None or as_known_at.utcoffset() is None or as_known_at.utcoffset().total_seconds() != 0:
        raise HTTPException(422, detail={"code": "UTC_REQUIRED"})
    decision = _fixture_rights.decide(provider="trendradar_fixture", dataset="universe",
        jurisdiction="TEST", operation=Operation.PUBLIC_SNAPSHOT,
        asset_field="membership", at=as_known_at)
    if decision.decision != Decision.ALLOW:
        raise HTTPException(403, detail={"code": "RIGHTS_BLOCKED", "reason": decision.reason})
    fixture = fixture_universe(count=fixture_count, effective_session_date=date(2000, 1, 1),
                               available_at=datetime(2000, 1, 1, tzinfo=timezone.utc))
    result = fixture.query(session_date=session_date, as_known_at=as_known_at,
                           offset=offset, limit=limit)
    return {**result, "rights_mode": "SYNTHETIC_ONLY", "source_id": "trendradar_fixture",
            "effective_session_date": fixture.revision.effective_session_date.isoformat(),
            "available_at": fixture.revision.available_at.isoformat(),
            "membership_digest": fixture.revision.membership_digest}
