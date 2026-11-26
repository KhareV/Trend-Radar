"""P11 read-only endpoints: normalized financial facts (point-in-time) and events/claims. Default-deny; no provider calls; same release blocker as P10."""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.context import service as context_service
from app.finance import service
from app.finance.contracts import API, EventDetailEnvelope, EventsEnvelope, FactsEnvelope, HistoryEnvelope, KnowledgeError, RatiosEnvelope

RESPONSES = {code: {"model": KnowledgeError} for code in (403, 404, 422, 503)}


def _error(exc: service.FinanceError) -> HTTPException:
    return HTTPException(exc.status, detail={"schema_version": API, "code": exc.code})


def default_deny() -> None:
    """Runs before parameter validation: with fixture mode off every request is 403, whatever its inputs."""
    if not context_service.fixture_mode():
        raise _error(service.FinanceError("CONTEXT_DISABLED", 403))


def _guard(call):
    try:
        return call()
    except service.FinanceError as exc:
        raise _error(exc) from exc
    except context_service.ContextError as exc:
        raise HTTPException(exc.status, detail={"schema_version": API, "code": exc.code}) from exc


def no_store(response: Response) -> None:
    """Passages and figures derived from licensed text must not be kept by a browser or an intermediary cache."""
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/v2", tags=["fixture-events-and-financial-facts"], dependencies=[Depends(default_deny), Depends(no_store)])


@router.get("/finance/facts", response_model=FactsEnvelope, responses=RESPONSES)
def financial_facts(issuer_id: str | None = Query(default=None, max_length=64, pattern=r"^[A-Za-z0-9_.:\-]+$"), concept: str | None = Query(default=None, max_length=48),
                    period_end: date | None = None, consolidation: str | None = Query(default=None, max_length=14), as_known_at: datetime | None = None,
                    pit_only: bool = False, limit: int = 25, cursor: str | None = Query(default=None, max_length=300)):
    return _guard(lambda: service.facts(issuer_id=issuer_id, concept=concept, period_end=period_end, consolidation=consolidation, as_known_at=as_known_at, pit_only=pit_only, limit=limit, cursor=cursor))


@router.get("/finance/facts/{fact_id}/revisions", response_model=HistoryEnvelope, responses=RESPONSES)
def fact_revisions(fact_id: str, as_known_at: datetime | None = None):
    return _guard(lambda: service.fact_history(fact_id, as_known_at=as_known_at))


@router.get("/context/events", response_model=EventsEnvelope, responses=RESPONSES)
def event_list(issuer_id: str | None = Query(default=None, max_length=64, pattern=r"^[A-Za-z0-9_.:\-]+$"), event_type: str | None = Query(default=None, max_length=40), as_of: datetime | None = None,
               primary_only: bool = False, limit: int = 25, cursor: str | None = Query(default=None, max_length=300)):
    return _guard(lambda: service.events(issuer_id=issuer_id, event_type=event_type, as_of=as_of, primary_only=primary_only, limit=limit, cursor=cursor))


@router.get("/context/events/{event_id}", response_model=EventDetailEnvelope, responses=RESPONSES)
def event_by_id(event_id: str):
    return _guard(lambda: service.event_detail(event_id))


@router.get("/finance/ratios", response_model=RatiosEnvelope, responses=RESPONSES)
def financial_ratios(issuer_id: str = Query(max_length=64, pattern=r"^[A-Za-z0-9_.:\-]+$"), period_end: date = Query(), consolidation: str = Query(default="CONSOLIDATED", max_length=14),
                     as_known_at: datetime | None = None):
    return _guard(lambda: service.ratios(issuer_id=issuer_id, period_end=period_end, consolidation=consolidation, as_known_at=as_known_at))
