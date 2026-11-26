"""P10 read-only context endpoints: source readiness and rights-filtered document metadata. Default-deny; no provider calls."""
from datetime import datetime
import re

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.context import service
from app.context.contracts import API, ContextError, DocumentsEnvelope, SourcesEnvelope
from app.context.documents import SourceType

RESPONSES = {code: {"model": ContextError} for code in (403, 404, 422, 503)}
_ISSUER = re.compile(r"^[A-Za-z0-9_.:\-]{1,64}$")


def _error(exc: service.ContextError) -> HTTPException:
    return HTTPException(exc.status, detail={"schema_version": API, "code": exc.code})


def default_deny() -> None:
    """Runs before parameter validation: with fixture mode off every request is 403, whatever its inputs."""
    if not service.fixture_mode():
        raise _error(service.ContextError("CONTEXT_DISABLED", 403))


def no_store(response: Response) -> None:
    """Metadata and excerpts derived from licensed documents must not be kept by a browser or an intermediary cache."""
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/v2/context", tags=["fixture-context-sources"], dependencies=[Depends(default_deny), Depends(no_store)])


@router.get("/sources", response_model=SourcesEnvelope, responses=RESPONSES)
def source_readiness():
    try:
        store = service.configured_store()
        return service.sources(store, service.registry_provider(), service.now())
    except service.ContextError as exc:
        raise _error(exc) from exc


@router.get("/documents", response_model=DocumentsEnvelope, responses=RESPONSES)
def document_metadata(source_id: str | None = Query(default=None, max_length=128), source_type: str | None = Query(default=None, max_length=32),
                      issuer_id: str | None = Query(default=None, max_length=64), limit: int = 25, cursor: str | None = Query(default=None, max_length=512),
                      as_of: datetime | None = None):
    try:
        if source_type is not None and source_type not in {t.value for t in SourceType}:
            raise service.ContextError("INVALID_SOURCE_TYPE")
        if issuer_id is not None and not _ISSUER.fullmatch(issuer_id):
            raise service.ContextError("INVALID_ISSUER_ID")
        store = service.configured_store()
        return service.documents(store, service.registry_provider(), service.now(), source_id=source_id, source_type=source_type,
                                 issuer_id=issuer_id, limit=limit, cursor=cursor, as_of=as_of)
    except service.ContextError as exc:
        raise _error(exc) from exc
