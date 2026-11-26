"""P09 read-only fixture evidence and comparison endpoints; default-deny, pinned, no provider calls."""
from fastapi import APIRouter, Depends, HTTPException

from app.analytics.evidence_contracts import ComparisonEnvelope, EvidenceError, StockEvidenceEnvelope
from app.analytics.stock_evidence import comparison, evidence
from app.serving.service import ServingError, configured_store

RESPONSES = {code: {"model": EvidenceError} for code in (403, 404, 422, 503)}


def _error(exc: ServingError) -> HTTPException:
    return HTTPException(exc.status, detail={"schema_version": "P05_V1", "code": exc.code})


def default_deny() -> None:
    """Runs before parameter validation: with fixture mode off every request is 403, whatever its inputs."""
    try:
        configured_store()
    except ServingError as exc:
        if exc.status == 403:
            raise _error(exc) from exc


router = APIRouter(prefix="/api/v2", tags=["fixture-stock-evidence"], dependencies=[Depends(default_deny)])


@router.get("/stocks/{listing_id}/evidence", response_model=StockEvidenceEnvelope, responses=RESPONSES)
def stock_evidence(listing_id: str, scan_run_id: str, manifest_sha256: str,
                   compare_run_id: str | None = None, compare_manifest_sha256: str | None = None):
    try:
        result = evidence(configured_store(), listing_id, scan_run_id, manifest_sha256, compare_run_id, compare_manifest_sha256)
        configured_store()  # fail closed if fixture-mode rights are withdrawn mid-request
        return result
    except ServingError as exc:
        raise _error(exc) from exc


@router.get("/compare", response_model=ComparisonEnvelope, responses=RESPONSES)
def compare_listings(listing_ids: str, scan_run_id: str, manifest_sha256: str, sessions: int = 126):
    try:
        if len(listing_ids) > 1024:
            raise ServingError("INVALID_COMPARE_LISTINGS")
        result = comparison(configured_store(), [x for x in listing_ids.split(",")], scan_run_id, manifest_sha256, sessions)
        configured_store()
        return result
    except ServingError as exc:
        raise _error(exc) from exc
