"""P14 monitoring API. Default-deny (403 before validation), no-store everywhere, typed errors, no outbound network."""
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Path, Query
from pydantic import Field, field_validator

from app.context import service as context_service
from app.finance import service as finance
from app.monitoring import service
from app.monitoring.contracts import _check_distinct, AlertAction, ConsentRequest, DeliveryRequest, EvaluateRequest, RulesRequest, WatchlistRef
from app.monitoring.store import MonitorError, configured_store
from app.serving.contracts import StrictModel
from app.serving.service import ServingError

NO_STORE = {"Cache-Control": "no-store"}
log = logging.getLogger("trendradar.monitoring")


def default_deny():
    try:
        configured_store()
    except MonitorError as exc:
        if exc.status == 403:
            raise HTTPException(403, detail={"schema_version": "P14_V1", "code": exc.code}, headers=NO_STORE)


router = APIRouter(prefix="/api/v2/monitor", tags=["fixture-monitoring"], dependencies=[Depends(default_deny)])


class DigestRequest(StrictModel):
    watchlists: list[WatchlistRef] = Field(max_length=20)
    since: datetime
    include_context: bool = True

    @field_validator("watchlists")
    @classmethod
    def distinct(cls, value):
        return _check_distinct(value)


class UnsubscribeRequest(StrictModel):
    token: str = Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


def guard(call):
    try:
        return call()
    except (MonitorError, ServingError, finance.FinanceError, context_service.ContextError) as exc:
        raise HTTPException(exc.status, detail={"schema_version": "P14_V1", "code": exc.code}, headers=NO_STORE) from exc
    except HTTPException:
        raise
    except Exception as exc:                                                       # never an untyped, cacheable 500
        log.error("monitoring failure class=%s", type(exc).__name__)
        raise HTTPException(503, detail={"schema_version": "P14_V1", "code": "MONITORING_INTERNAL_ERROR"}, headers=NO_STORE) from exc


WS = Header(default=None, alias="X-TR-Workspace", max_length=128)


@router.get("/capabilities")
def capabilities():
    return guard(service.capabilities)


@router.put("/rules")
def put_rules(body: RulesRequest, key: str | None = WS):
    return guard(lambda: service.put_rules(key, body))


@router.get("/rules")
def get_rules(key: str | None = WS):
    return guard(lambda: service.get_rules(key))


@router.post("/evaluate")
def evaluate(body: EvaluateRequest, key: str | None = WS):
    return guard(lambda: service.evaluate(key, body))


@router.get("/alerts")
def alerts(status: str | None = Query(default=None, pattern=r"^(ACTIVE|ACKNOWLEDGED|DISMISSED|RETRACTED|SUPERSEDED)$"), limit: int = Query(default=50, ge=1, le=200), key: str | None = WS):
    return guard(lambda: service.alerts(key, status, limit))


@router.get("/alerts/{alert_id}")
def alert(alert_id: str = Path(pattern=r"^alt_[a-f0-9]{24}$"), key: str | None = WS):
    return guard(lambda: service.alert(key, alert_id))


@router.post("/alerts/{alert_id}/action")
def alert_action(body: AlertAction, alert_id: str = Path(pattern=r"^alt_[a-f0-9]{24}$"), key: str | None = WS):
    return guard(lambda: service.act(key, alert_id, body.action))


@router.get("/catalysts")
def catalysts(listing_ids: str = Query(min_length=1, max_length=4000, pattern=r"^[A-Za-z0-9_.:,-]+$")):
    ids = [i for i in listing_ids.split(",") if i]
    if not 1 <= len(ids) <= 50:
        raise HTTPException(422, detail={"schema_version": "P14_V1", "code": "INVALID_QUERY"}, headers=NO_STORE)
    return guard(lambda: service.catalysts(ids))


@router.post("/digest")
def digest(body: DigestRequest):
    if body.since.tzinfo is None or body.since.utcoffset().total_seconds() != 0:
        raise HTTPException(422, detail={"schema_version": "P14_V1", "code": "INVALID_SINCE"}, headers=NO_STORE)
    return guard(lambda: service.get_digest({"watchlists": [w.model_dump() for w in body.watchlists], "since": body.since.astimezone(timezone.utc), "include_context": body.include_context}))


@router.get("/consent")
def get_consent(key: str | None = WS):
    return guard(lambda: service.get_consent(key))


@router.put("/consent")
def put_consent(body: ConsentRequest, key: str | None = WS):
    return guard(lambda: service.put_consent(key, body))


@router.post("/unsubscribe")
def unsubscribe(body: UnsubscribeRequest):
    return guard(lambda: service.unsubscribe(body.token))


@router.post("/delivery/process")
def process_delivery(body: DeliveryRequest, key: str | None = WS):
    return guard(lambda: service.deliver(key, body.limit))


@router.get("/delivery/outbox")
def outbox(key: str | None = WS):
    return guard(lambda: service.outbox(key))


@router.delete("/workspace")
def erase(key: str | None = WS):
    return guard(lambda: service.erase(key))
