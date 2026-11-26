"""
FastAPI application entry point.

Startup behaviour
-----------------
1. Create the SQLite schema if missing.
2. Recover any orphaned `running` scan_log rows (they belong to a previous
   process that closed mid-scan — e.g. when the laptop lid was shut).
3. Start the daily market-close scheduler only when explicitly enabled.
4. If AUTO_SCAN_ON_STARTUP is explicitly enabled and data is missing or stale
   (older than STALE_SCAN_MAX_AGE_HOURS), kick off a full scan in the
   background so the dashboard has fresh data by the time you open it.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from app.api.screening_routes import router as screening_router
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.requests import Request
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import (
    AUTO_SCAN_ON_STARTUP,
    CORS_ORIGINS,
    STALE_SCAN_MAX_AGE_HOURS,
)
from app.api.routes import router
from app.api.identity_routes import router as identity_router
from app.api.market_routes import router as market_router
from app.api.scan_generation_routes import router as scan_generation_router
from app.api.quant_routes import router as quant_router
from app.api.serving_routes import router as serving_router
from app.api.copilot_routes import router as copilot_router
from app.api.market_intelligence_routes import router as market_intelligence_router
from app.api.stock_evidence_routes import router as stock_evidence_router
from app.api.context_routes import router as context_router
from app.api.knowledge_routes import router as knowledge_router
from app.api.research_routes import router as research_router
from app.api.relationship_routes import router as relationship_router
from app.api.monitoring_routes import router as monitoring_router
from app.database import (
    get_engine,
    latest_completed_scan_age_hours,
    recover_stale_running_scans,
)
from app.scheduler import start_scheduler, stop_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
log = logging.getLogger(__name__)
from app.ops.logging import install as install_safe_http_logging
install_safe_http_logging()


def _auto_scan_if_stale() -> None:
    """Compatibility hook: provider approval cannot be supplied by a startup flag."""
    log.info("Legacy automatic scanning is blocked pending production/source approval.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Core startup never opens or migrates a configured/default database.
    # Explicit fixture setup and authorized reads initialize disposable stores.

    # Any `running` row still in the DB must belong to a dead process.
    # A running row can belong to another live process. Recovery now needs
    # the durable P20 job owner/lease; never rewrite another process on startup.
    recovered = 0
    if recovered:
        log.warning("Marked %d orphaned scan_log row(s) as failed.", recovered)

    start_scheduler()

    if AUTO_SCAN_ON_STARTUP:
        log.warning("Startup scan flag ignored: production provider approval is closed.")

    yield

    stop_scheduler()


app = FastAPI(
    title="TrendRadar — Momentum Dashboard",
    description=(
        "Rule-based swing-trading momentum screener. "
        "Educational tool only — NOT investment advice. "
        "Past performance does not predict future results."
    ),
    version="2.0.0",
    lifespan=lifespan,
    docs_url=None, redoc_url=None, openapi_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(identity_router)
app.include_router(market_router)
app.include_router(scan_generation_router)
app.include_router(quant_router)
app.include_router(serving_router)
app.include_router(copilot_router)
app.include_router(market_intelligence_router)
app.include_router(screening_router)
app.include_router(stock_evidence_router)
app.include_router(context_router)
app.include_router(knowledge_router)
app.include_router(research_router)
app.include_router(relationship_router)
app.include_router(monitoring_router)
from app.api.ops_routes import router as ops_router
app.include_router(ops_router)
# P15–P19 are independently optional. Their import/configuration failure must
# never make the accepted core application unavailable.
OPTIONAL_COMPONENTS = {}
def _mount_optional(component, module):
    import importlib
    try:
        app.include_router(importlib.import_module(module).router)
        OPTIONAL_COMPONENTS[component] = "AVAILABLE"
    except Exception as exc:
        OPTIONAL_COMPONENTS[component] = "UNAVAILABLE"
        log.error("Optional component unavailable component=%s class=%s", component, type(exc).__name__)

for _component, _module in (
    ("replay", "app.api.replay_routes"), ("lab", "app.api.lab_routes"),
    ("event_studies", "app.api.event_study_routes"),
    ("candidates", "app.api.candidate_routes"), ("assistant", "app.api.assistant_routes"),
):
    _mount_optional(_component, _module)


@app.middleware("http")
async def private_research_no_store(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(("/api/v2/assistant", "/api/v2/relationships/", "/api/v2/monitor/", "/api/v2/replay/", "/api/v2/research/", "/api/v2/event-studies/", "/api/v2/candidates/")) or (request.url.path.startswith("/api/v2/issuers/") and request.url.path.endswith("/research")):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.middleware("http")
async def monitor_gate(request: Request, call_next):
    """Default-deny BEFORE the body is read or parsed, and a hard body cap: malformed JSON must not reveal that the feature exists or burn CPU."""
    if request.url.path == "/api/v2/assistant" or request.url.path.startswith("/api/v2/assistant/"):
        try:
            from app.ai import policy as assistant_policy
            from app.ai.budget import POLICY as assistant_budget
        except Exception:
            return JSONResponse(status_code=503, content={"detail": {"schema_version": "P19_V1", "code": "INVALID_RESPONSE_CONTRACT"}}, headers={"Cache-Control": "no-store"})
        headers = {"Cache-Control": "no-store"}
        def assistant_error(status, code):
            return JSONResponse(status_code=status, content={"detail": {"schema_version": "P19_V1", "code": code}}, headers=headers)
        if not assistant_policy.feature_enabled():
            return assistant_error(403, "ASSISTANT_DISABLED")
        raw = request.headers.get("content-length")
        if raw is not None and not re.fullmatch(r"[0-9]{1,9}", raw):
            return assistant_error(400, "BAD_CONTENT_LENGTH")
        if request.method in ("POST", "PUT", "PATCH") and (raw is None or "transfer-encoding" in request.headers):
            return assistant_error(411, "LENGTH_REQUIRED")
        if raw is not None and int(raw) > assistant_budget.max_body_bytes:
            return assistant_error(413, "BODY_TOO_LARGE")
        if request.method in ("POST", "PUT", "PATCH") and request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return assistant_error(415, "JSON_REQUIRED")
    scope = next(((flag, version, code) for prefix, flag, version, code in (("/api/v2/candidates/", "TR_CANDIDATE_MODELS_FIXTURE_MODE", "P18_V1", "CANDIDATE_MODELS_DISABLED"), ("/api/v2/event-studies/", "TR_EVENT_STUDIES_FIXTURE_MODE", "P17_V1", "EVENT_STUDIES_DISABLED"), ("/api/v2/monitor/", "TR_MONITOR_FIXTURE_MODE", "P14_V1", "MONITORING_DISABLED"),
                                                                             ("/api/v2/replay/", "TR_REPLAY_FIXTURE_MODE", "P15_V1", "REPLAY_DISABLED"),
                                                                             ("/api/v2/research/", "TR_LAB_FIXTURE_MODE", "P16_V1", "LAB_DISABLED")) if request.url.path.startswith(prefix)), None)
    if scope is not None:
        flag, version, code = scope
        headers = {"Cache-Control": "no-store"}
        if os.getenv(flag) != "1":
            return JSONResponse(status_code=403, content={"detail": {"schema_version": version, "code": code}}, headers=headers)
        raw = request.headers.get("content-length")
        if raw is not None and not re.fullmatch(r"[0-9]{1,9}", raw):
            return JSONResponse(status_code=400, content={"detail": {"schema_version": version, "code": "BAD_CONTENT_LENGTH"}}, headers=headers)
        if request.method in ("POST", "PUT", "PATCH") and (raw is None or "transfer-encoding" in request.headers):
            return JSONResponse(status_code=411, content={"detail": {"schema_version": version, "code": "LENGTH_REQUIRED"}}, headers=headers)      # no unbounded or chunked bodies
        if raw is not None and int(raw) > 262_144:
            return JSONResponse(status_code=413, content={"detail": {"schema_version": version, "code": "BODY_TOO_LARGE"}}, headers=headers)
        if version in ("P16_V1", "P17_V1", "P18_V1") and request.method == "POST" and request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return JSONResponse(status_code=415, content={"detail": {"schema_version": version, "code": "JSON_REQUIRED"}}, headers=headers)      # body-less or form posts are what a cross-site page can send without a preflight
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def scoped_serving_validation(request: Request, exc: RequestValidationError):
    """Keep v1 FastAPI validation unchanged; make additive P05 errors stable."""
    if request.url.path.startswith("/api/v2/assistant/"):
        return JSONResponse(status_code=422, content={"detail": {"schema_version": "P19_V1", "code": "INVALID_REQUEST"}}, headers={"Cache-Control": "no-store"})
    if request.url.path.startswith("/api/v2/candidates/"):
        return JSONResponse(status_code=422, content={"detail": {"schema_version": "P18_V1", "code": "INVALID_QUERY"}}, headers={"Cache-Control": "no-store"})
    if request.url.path.startswith("/api/v2/event-studies/"):
        return JSONResponse(status_code=422, content={"detail": {"schema_version": "P17_V1", "code": "INVALID_QUERY"}}, headers={"Cache-Control": "no-store"})
    if request.url.path.startswith("/api/v2/relationships/"):
        return JSONResponse(status_code=422, content={"detail": {"schema_version": "P13_V1", "code": "INVALID_QUERY"}}, headers={"Cache-Control": "no-store"})
    if request.url.path.startswith("/api/v2/monitor/"):
        return JSONResponse(status_code=422, content={"detail": {"schema_version": "P14_V1", "code": "INVALID_QUERY"}}, headers={"Cache-Control": "no-store"})
    if request.url.path.startswith("/api/v2/replay/"):
        return JSONResponse(status_code=422, content={"detail": {"schema_version": "P15_V1", "code": "INVALID_QUERY"}}, headers={"Cache-Control": "no-store"})
    if request.url.path.startswith("/api/v2/research/"):
        return JSONResponse(status_code=422, content={"detail": {"schema_version": "P16_V1", "code": "INVALID_QUERY"}}, headers={"Cache-Control": "no-store"})
    if request.url.path.startswith("/api/v2/issuers/") and request.url.path.endswith("/research"):
        return JSONResponse(status_code=422, content={"detail": {"schema_version": "P12_V1", "code": "INVALID_QUERY"}}, headers={"Cache-Control": "no-store"})
    if request.url.path.startswith(("/api/v2/context/", "/api/v2/finance/")):
        return JSONResponse(status_code=422, content={"detail": {"schema_version": "P11_V1" if request.url.path.startswith(("/api/v2/finance/", "/api/v2/context/events")) else "P10_V1", "code": "INVALID_QUERY"}})
    if request.url.path.startswith(("/api/v2/serving/", "/api/v2/market/intelligence", "/api/v2/stocks/", "/api/v2/compare")):
        return JSONResponse(status_code=422,
            content={"detail": {"schema_version": "P05_V1", "code": "INVALID_QUERY"}})
    return JSONResponse(status_code=422, content={"detail": {"schema_version": "P20_V1", "code": "INVALID_REQUEST"}}, headers={"Cache-Control": "no-store"})


@app.exception_handler(StarletteHTTPException)
async def safe_http_error(request: Request, exc: StarletteHTTPException):
    if request.url.path.startswith("/api") and not isinstance(exc.detail, dict):
        code = "NOT_FOUND" if exc.status_code == 404 else "NOT_IMPLEMENTED" if exc.status_code == 501 else "REQUEST_REJECTED"
        return JSONResponse(status_code=exc.status_code, content={"detail": {"schema_version": "P20_V1", "code": code}}, headers={"Cache-Control": "no-store"})
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers={**(exc.headers or {}), "Cache-Control": "no-store"})


@app.exception_handler(ResponseValidationError)
async def typed_v2_response_contract_failure(request: Request, exc: ResponseValidationError):
    """A stored generation that cannot satisfy its typed contract is unavailable, not an untyped 500."""
    if request.url.path.startswith("/api/v2/assistant/"):
        return JSONResponse(status_code=503, content={"detail": {"schema_version": "P19_V1", "code": "INVALID_RESPONSE_CONTRACT"}}, headers={"Cache-Control": "no-store"})
    if request.url.path.startswith("/api/v2/"):
        version = "P18_V1" if request.url.path.startswith("/api/v2/candidates/") else "P17_V1" if request.url.path.startswith("/api/v2/event-studies/") else "P16_V1" if request.url.path.startswith("/api/v2/research/") else "P15_V1" if request.url.path.startswith("/api/v2/replay/") else "P14_V1" if request.url.path.startswith("/api/v2/monitor/") else "P13_V1" if request.url.path.startswith("/api/v2/relationships/") else "P12_V1" if request.url.path.startswith("/api/v2/issuers/") and request.url.path.endswith("/research") else "P11_V1" if request.url.path.startswith(("/api/v2/finance/", "/api/v2/context/events")) else "P10_V1" if request.url.path.startswith("/api/v2/context/") else "P05_V1"
        return JSONResponse(status_code=503,
            content={"detail": {"schema_version": version, "code": "INVALID_RESPONSE_CONTRACT"}})
    raise exc


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# Outermost ASGI boundary runs before body parsing or any business operation.
from app.ops.security import OpsBoundary
app.add_middleware(OpsBoundary)
