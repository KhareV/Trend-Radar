"""P13 read-only, private synthetic graph. No public/cache activation or mutation routes."""
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from app.context import service as context
from app.context import relationship_service as service
from app.context.relationship_contracts import ExploreEnvelope, SeriesEnvelope, ReviewEnvelope, Capabilities, RelationshipError
from app.finance import service as finance
from app.research.relationship_pin import pinned_sector_ids
from app.serving.service import ServingError

def default_deny():
    if not context.fixture_mode():
        raise HTTPException(403, detail={'schema_version': 'P13_V1', 'code': 'CONTEXT_DISABLED'}, headers={'Cache-Control': 'no-store'})

router = APIRouter(prefix='/api/v2/relationships', tags=['fixture-relationships'], dependencies=[Depends(default_deny)])
RESPONSES = {code: {'model': RelationshipError} for code in (403, 404, 422, 503)}

def guard(call):
    try:
        return call()
    except (service.RelationshipError, finance.FinanceError, context.ContextError, ServingError) as exc:
        raise HTTPException(exc.status, detail={'schema_version': 'P13_V1', 'code': exc.code}, headers={'Cache-Control': 'no-store'}) from exc
    except Exception as exc:                                                       # a corrupt stored row must never become an untyped, cacheable 500
        raise HTTPException(503, detail={'schema_version': 'P13_V1', 'code': 'INVALID_RELATIONSHIP_DATA'}, headers={'Cache-Control': 'no-store'}) from exc

@router.get('/capabilities', response_model=Capabilities, responses=RESPONSES)
def capabilities():
    return guard(service.capabilities)

@router.get('/explore', response_model=ExploreEnvelope, responses=RESPONSES)
def explore(entity_id: str = Query(max_length=140, pattern=r'^(macro|sector|issuer):[A-Za-z0-9_.:-]+$'), as_known_at: datetime | None = None,
            max_hops: int = Query(default=2, ge=1, le=2), max_nodes: int = Query(default=30, ge=2, le=50),
            scan_run_id: str | None = Query(default=None, max_length=128), manifest_sha256: str | None = Query(default=None, max_length=64)):
    return guard(lambda: service.explore(entity_id=entity_id, as_known_at=as_known_at, max_hops=max_hops, max_nodes=max_nodes,
        scan_run_id=scan_run_id, manifest_sha256=manifest_sha256, sector_loader=pinned_sector_ids))

@router.get('/macro-series', response_model=SeriesEnvelope, responses=RESPONSES)
def macro_series(as_known_at: datetime | None = None):
    return guard(lambda: service.macro_series(as_known_at))

@router.get('/review', response_model=ReviewEnvelope, responses=RESPONSES)
def review(as_known_at: datetime | None = None):
    return guard(lambda: service.review(as_known_at))
