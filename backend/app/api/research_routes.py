"""P12 private synthetic research. Both P09 and P11 gates must be open; never cache."""
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from app.context import service as context
from app.finance import service as finance
from app.serving.service import ServingError, configured_store
from app.research.contracts import ResearchEnvelope, ResearchError
from app.research.service import research


def default_deny():
    if not context.fixture_mode():
        raise HTTPException(403, detail={"schema_version": "P12_V1", "code": "CONTEXT_DISABLED"}, headers={"Cache-Control": "no-store"})
    try:
        configured_store()
    except ServingError as exc:
        if exc.status == 403:
            raise HTTPException(403, detail={"schema_version": "P12_V1", "code": exc.code}, headers={"Cache-Control": "no-store"}) from exc

router = APIRouter(prefix="/api/v2", tags=["fixture-issuer-research"], dependencies=[Depends(default_deny)])

@router.get("/issuers/{issuer_id}/research", response_model=ResearchEnvelope, responses={code: {"model": ResearchError} for code in (403, 404, 422, 503)})
def issuer_research(issuer_id: str, listing_id: str = Query(max_length=128), scan_run_id: str = Query(max_length=128), manifest_sha256: str = Query(max_length=64),
                    consolidation: str = Query(default="CONSOLIDATED", max_length=14), as_known_at: datetime | None = None,
                    compare_run_id: str | None = Query(default=None, max_length=128), compare_manifest_sha256: str | None = Query(default=None, max_length=64)):
    try:
        return research(issuer_id=issuer_id, listing_id=listing_id, scan_run_id=scan_run_id, manifest_sha256=manifest_sha256,
                        consolidation=consolidation, as_known_at=as_known_at, compare_run_id=compare_run_id, compare_manifest_sha256=compare_manifest_sha256)
    except (finance.FinanceError, context.ContextError, ServingError) as exc:
        raise HTTPException(exc.status, detail={"schema_version": "P12_V1", "code": exc.code}, headers={"Cache-Control": "no-store"}) from exc
