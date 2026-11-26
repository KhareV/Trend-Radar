"""P07 read-only fixture analytics; no provider or export activation."""
from fastapi import APIRouter, HTTPException

from app.analytics.contracts import MarketEnvelope, MarketError
from app.analytics.service import intelligence
from app.serving.service import ServingError, configured_store

router = APIRouter(prefix="/api/v2/market", tags=["fixture-market-intelligence"])


@router.get("/intelligence", response_model=MarketEnvelope,
            responses={code: {"model": MarketError} for code in (403, 404, 422, 503)})
def market_intelligence(scan_run_id: str, manifest_sha256: str,
                        compare_run_id: str | None = None, compare_manifest_sha256: str | None = None):
    try:
        return intelligence(configured_store(), scan_run_id, manifest_sha256,
                            compare_run_id, compare_manifest_sha256)
    except ServingError as exc:
        raise HTTPException(exc.status, detail={"schema_version": "P05_V1", "code": exc.code}) from exc
