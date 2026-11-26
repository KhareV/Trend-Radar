"""Copilot endpoints (see app/copilot). Loopback-only like the rest of the workstation; the POST also refuses cross-site requests, because every question can spend the owner's free AI quota."""
from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.copilot import answer

router = APIRouter(prefix="/api/v2/copilot", tags=["copilot"])
_LOCAL = {"127.0.0.1", "localhost", "[::1]", "::1"}


class AskBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=answer.MAX_QUESTION)
    context: str | None = Field(default=None, max_length=answer.MAX_CONTEXT)
    mode: str = Field(default="investigate", max_length=12)


def _same_site_only(request: Request) -> None:
    origin, site = request.headers.get("origin"), request.headers.get("sec-fetch-site")
    if site not in (None, "same-origin", "none"):
        raise HTTPException(403, {"code": "CROSS_SITE_DENIED"})
    if origin is not None and (urlsplit(origin).hostname or "") not in {h.strip("[]") for h in _LOCAL}:
        raise HTTPException(403, {"code": "CROSS_SITE_DENIED"})
    if not request.headers.get("content-type", "").lower().startswith("application/json"):
        raise HTTPException(415, {"code": "JSON_REQUIRED"})


@router.get("/status")
def copilot_status() -> dict:
    return answer.status()


@router.post("/ask")
def copilot_ask(body: AskBody, request: Request) -> dict:
    _same_site_only(request)
    return answer.ask(body.question, body.context, body.mode)
