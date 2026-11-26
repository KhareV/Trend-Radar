"""Default-denied, bounded P18 experimental candidate-model API. Fixture/research only: no providers, no scans, no production mutation, never a ranking."""
import os
import threading
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import Response
from pydantic import Field

from app.research import replay
from app.research.archive import configured_archive
from app.research.archive_contracts import ArchiveError
from app.research.candidates import monitor as OPS, service as S
from app.research.candidates.contracts import API, CandidateError, CandidateSpec
from app.research.lab.contracts import LabError
from app.research.lab.registry import configured_lab
from app.serving.contracts import StrictModel

NO_STORE = {"Cache-Control": "no-store"}
EID = r"^exp_[0-9a-f]{24}$"
MID = r"^mdl_[0-9a-f]{24}$"


def deny():
    if os.getenv("TR_CANDIDATE_MODELS_FIXTURE_MODE") != "1":
        raise HTTPException(403, detail={"schema_version": API, "code": "CANDIDATE_MODELS_DISABLED"}, headers=NO_STORE)


router = APIRouter(prefix="/api/v2/candidates", tags=["fixture-candidate-models"], dependencies=[Depends(deny)])
slots = threading.BoundedSemaphore(2)


def guard(fn):
    if not slots.acquire(False):
        raise HTTPException(429, detail={"schema_version": API, "code": "CANDIDATES_BUSY"}, headers=NO_STORE)
    try:
        return fn()
    except (CandidateError, LabError, ArchiveError) as ex:
        raise HTTPException(ex.status, detail={"schema_version": API, "code": ex.code}, headers=NO_STORE) from ex
    except HTTPException:
        raise
    except Exception as ex:
        raise HTTPException(503, detail={"schema_version": API, "code": "CANDIDATE_INPUTS_UNAVAILABLE"}, headers=NO_STORE) from ex
    finally:
        slots.release()


def stores():
    return configured_lab(), configured_archive()


def ops_for(archive):
    return OPS.configured_ops(archive.clock)


def defaults(archive):
    view = replay.load_view(archive, archive_as_of=archive.clock(), universe_id=None, registry=replay.registry_provider())
    universes = sorted({r["universe_id"] for r in view.records.get("UNIVERSE_MEMBERSHIP", [])})
    benchmarks = sorted(view.grouped("BENCHMARK_BARS", "listing_id"))
    sessions = sorted(r["session_date"] for r in view.records.get("SESSIONS", []) if r.get("kind") != "CLOSED")
    if not universes or not benchmarks or len(sessions) < 120:
        return None
    return {"universe_id": universes[0], "benchmark_id": benchmarks[0], "archive_as_of": archive.clock().isoformat(), "first_session": sessions[0], "last_session": sessions[-1]}


class Confirm(StrictModel):
    confirm_single_use: Literal[True]


class Reproduce(StrictModel):
    target: str = Field(default="TEST", pattern=r"^(TEST|ARTIFACT|t_[a-f0-9]{16})$")


class Infer(StrictModel):
    session: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class Reason(StrictModel):
    reason: str = Field(min_length=3, max_length=200, pattern=r"^[\w .,:;()/\-]{3,200}$")


@router.get("/capabilities")
def capabilities():
    def call():
        lab, archive = stores()
        return S.capability_report(lab, archive, defaults(archive))
    return guard(call)


@router.get("/studies")
def studies():
    return guard(lambda: S.list_studies(stores()[0]))


@router.post("/studies")
def register(spec: CandidateSpec):
    return guard(lambda: S.register(*stores(), spec))


@router.get("/studies/{eid}")
def get(eid: str = Path(pattern=EID)):
    return guard(lambda: S.get(*stores(), eid))


@router.post("/studies/{eid}/lock")
def lock(eid: str = Path(pattern=EID)):
    return guard(lambda: S.lock(*stores(), eid))


@router.post("/studies/{eid}/search")
def search(eid: str = Path(pattern=EID)):
    return guard(lambda: S.search(*stores(), eid))


@router.post("/studies/{eid}/test")
def test(body: Confirm, eid: str = Path(pattern=EID)):
    return guard(lambda: S.run_test(*stores(), eid))


@router.post("/studies/{eid}/reproduce")
def reproduce(body: Reproduce, eid: str = Path(pattern=EID)):
    return guard(lambda: {"schema_version": API, **S.reproduce(*stores(), eid, body.target)})


@router.get("/studies/{eid}/export")
def export(eid: str = Path(pattern=EID), format: Literal["json", "csv"] = Query("json")):
    mime, body = guard(lambda: S.export(*stores(), eid, format))
    return Response(body, media_type=mime, headers=NO_STORE)


@router.get("/models")
def models():
    def call():
        lab, archive = stores()
        return S.list_models(lab, archive, ops_for(archive))
    return guard(call)


@router.get("/models/{mid}")
def model(mid: str = Path(pattern=MID)):
    def call():
        lab, archive = stores()
        return S.model_view(lab, archive, ops_for(archive), mid)
    return guard(call)


@router.post("/models/{mid}/infer")
def infer(body: Infer, mid: str = Path(pattern=MID)):
    def call():
        lab, archive = stores()
        return S.infer(lab, archive, ops_for(archive), mid, body.session)
    return guard(call)


@router.post("/models/{mid}/shadow")
def shadow(body: Confirm, mid: str = Path(pattern=MID)):
    def call():
        lab, archive = stores()
        return S.shadow(lab, archive, ops_for(archive), mid)
    return guard(call)


@router.post("/models/{mid}/kill")
def kill(body: Reason, mid: str = Path(pattern=MID)):
    def call():
        lab, archive = stores()
        return S.kill(lab, archive, ops_for(archive), mid, body.reason)
    return guard(call)


@router.post("/models/{mid}/restore")
def restore(body: Reason, mid: str = Path(pattern=MID)):
    def call():
        lab, archive = stores()
        return S.restore(lab, archive, ops_for(archive), mid, body.reason)
    return guard(call)
