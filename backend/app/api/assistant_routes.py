"""P19 optional research-copilot API (`/api/v2/assistant`). Default OFF, fixture-only, no-store, typed generic errors.

* With the feature off EVERY route (capabilities included) answers 403 before the body is read, parsed or validated, so malformed JSON cannot reveal the feature.
* Request bodies are length-bounded and must be application/json; validation failures are mapped to generic codes WITHOUT echoing any input (a secret in a
  question is never reflected, logged or stored).
* The router carries its own gate, so it is safe even if the primary's app-level middleware does not list this prefix.
"""
import json
import logging

from fastapi import APIRouter, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute

from app.ai import budget, policy, service
from app.ai.contracts import (API, AnswerRequest, AnswerResponse, AssistantError as ErrorModel, CapabilitiesResponse, CitationResponse, DeleteResponse, PlanResponse, ResearchRequest,
                              UsageResponse)
from app.ai.service import AssistantError

NO_STORE = {"Cache-Control": "no-store"}
log = logging.getLogger("trendradar.assistant")


def error(code: str, status: int) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": {"schema_version": API, "code": code}}, headers=NO_STORE)


def _validation_code(exc: RequestValidationError) -> str:
    text = " ".join(str(e.get("msg", "")) for e in exc.errors())          # only our own marker constants are inspected; the offending input is discarded
    for code in ("SECRET_DETECTED", "PERSONAL_DATA_DETECTED", "INVALID_COMBINATION"):
        if code in text:
            return code
    return "INVALID_REQUEST"


class GatedRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request: Request):
            if not policy.feature_enabled():                                # BEFORE any body read or validation
                return error("ASSISTANT_DISABLED", 403)
            if request.method in ("POST", "PUT", "PATCH"):
                raw = request.headers.get("content-length")
                if raw is not None and (not raw.isascii() or not raw.isdigit() or len(raw) > 9):
                    return error("BAD_CONTENT_LENGTH", 400)
                if raw is None or "transfer-encoding" in request.headers:
                    return error("LENGTH_REQUIRED", 411)
                cap = budget.POLICY.max_body_bytes
                if int(raw) > cap:
                    return error("BODY_TOO_LARGE", 413)
                if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                    return error("JSON_REQUIRED", 415)
                content = bytearray()
                async for chunk in request.stream():
                    content.extend(chunk)
                    if len(content) > cap:
                        return error("BODY_TOO_LARGE", 413)
                request._body = bytes(content)
            try:
                return await original(request)
            except RequestValidationError as exc:
                return error(_validation_code(exc), 422)
            except AssistantError as exc:
                return error(exc.code, exc.status)
            except Exception as exc:                                        # noqa: BLE001 - a typed, non-cacheable failure; the message may contain content and is never logged
                log.error("assistant request failure: %s", type(exc).__name__)
                return error("ASSISTANT_INTERNAL_ERROR", 503)

        return handler


ERRORS = {code: {"model": ErrorModel} for code in (400, 403, 404, 409, 410, 411, 413, 415, 422, 429, 503)}
router = APIRouter(prefix="/api/v2/assistant", tags=["fixture-assistant"], route_class=GatedRoute)


def _json(model, status: int = 200) -> Response:
    prepared=getattr(model,"_p19_prepared_bytes",None)
    if prepared is not None:
        return Response(content=prepared,media_type="application/json",status_code=status,headers=NO_STORE)
    if not policy.feature_enabled():
        return error("ASSISTANT_DISABLED",403)
    content = model.model_dump_json().encode("utf-8")
    if len(content) > budget.POLICY.max_response_bytes:
        return error("INVALID_RESPONSE_CONTRACT", 503)
    return Response(content=content, media_type="application/json", status_code=status, headers=NO_STORE)


@router.get("/capabilities", response_model=CapabilitiesResponse, responses=ERRORS)
def capabilities():
    return _json(service.capabilities())


@router.post("/plan", response_model=PlanResponse, responses=ERRORS)
def plan(body: ResearchRequest):
    return _json(service.create_plan(body))


@router.post("/answer", response_model=AnswerResponse, responses=ERRORS)
def answer(body: AnswerRequest):
    return _json(service.answer(body.session_id, body.plan_id))


@router.get("/usage", response_model=UsageResponse, responses=ERRORS)
def usage():
    return _json(service.usage())


@router.delete("/sessions/{session_id}", response_model=DeleteResponse, responses=ERRORS)
def delete_session(session_id: str = Path(pattern=r"^ses_[0-9a-f]{32}$")):
    return _json(service.delete_session(session_id))


@router.get("/sessions/{session_id}/citations/{evidence_id}", response_model=CitationResponse, responses=ERRORS)
def citation(session_id: str = Path(pattern=r"^ses_[0-9a-f]{32}$"), evidence_id: str = Path(pattern=r"^ev_[0-9a-f]{24}$")):
    return _json(service.citation(session_id, evidence_id))


__all__ = ["router", "json"]
