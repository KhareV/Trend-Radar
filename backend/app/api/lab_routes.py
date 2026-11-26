"""P16 research laboratory API (fixture-gated, no-store, typed errors, bounded work). Registers, locks and evaluates preregistered experiments over the P15 archive.

Default-deny: a 403 before any body is parsed unless ``TR_LAB_FIXTURE_MODE=1`` (and the archive itself is enabled). Nothing here trades, scans, ingests or changes a score.
"""
import logging
import threading
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import Response
from pydantic import Field

from app.research import replay
from app.research.archive import configured_archive
from app.research.archive_contracts import ArchiveError
from app.research.cohorts import FACTORS
from app.research.lab import service
from app.research.lab.contracts import CLAIMS, ENGINE_VERSION, GRID_KEYS, ID, LAB_API, LIMITATIONS, MAX_TRIALS, PRIMARY_METRICS, ExperimentSpec, LabError
from app.research.lab.pit import SAVED_NUMERIC
from app.research.lab.registry import configured_lab
from app.research.lab import signals
from app.serving.contracts import StrictModel

NO_STORE = {"Cache-Control": "no-store"}
log = logging.getLogger("trendradar.lab")
EXP = r"^exp_[0-9a-f]{24}$"


def default_deny():
    try:
        configured_lab()
    except LabError as exc:
        if exc.status == 403:
            raise HTTPException(403, detail={"schema_version": LAB_API, "code": exc.code}, headers=NO_STORE)


router = APIRouter(prefix="/api/v2/research", tags=["fixture-research-lab"], dependencies=[Depends(default_deny)])


def bounded(call, slot_factory=None):
    slot = (slot_factory or _read_slot)()
    try:
        return guard(call)
    finally:
        slot.release()


def guard(call):
    try:
        return call()
    except LabError as exc:
        raise HTTPException(exc.status, detail={"schema_version": LAB_API, "code": exc.code}, headers=NO_STORE) from exc
    except ArchiveError as exc:
        raise HTTPException(exc.status, detail={"schema_version": LAB_API, "code": exc.code}, headers=NO_STORE) from exc
    except HTTPException:
        raise
    except Exception as exc:                                                          # never an untyped, cacheable 500
        log.error("laboratory failure class=%s", type(exc).__name__)
        raise HTTPException(503, detail={"schema_version": LAB_API, "code": "LAB_INTERNAL_ERROR"}, headers=NO_STORE) from exc


_SLOTS = threading.BoundedSemaphore(2)


def _slot():
    if not _SLOTS.acquire(blocking=False):
        raise HTTPException(429, detail={"schema_version": LAB_API, "code": "LAB_BUSY"}, headers=NO_STORE)
    return _SLOTS


class ExperimentView(StrictModel):
    schema_version: Literal["P16_V1"]
    experiment_id: str
    spec_hash: str
    family: str
    created_at: str
    state: Literal["BLOCKED", "REGISTERED", "LOCKED", "SEARCH_INCOMPLETE", "SELECTED_TEST_PENDING", "SELECTED_NO_VALID_CANDIDATE", "TEST_EVALUATED", "TEST_RESERVED"]
    spec: dict[str, Any]
    signal_ast_hash: str
    feasibility: dict[str, Any]
    validity: dict[str, Any] | None
    labels: list[str]
    claims: dict[str, bool]
    limitations: list[str]
    manifest: dict[str, Any] | None
    dataset_manifest: list[dict[str, Any]] | None
    trials: list[dict[str, Any]]
    trials_expected: int
    trials_recorded: int
    selection: dict[str, Any] | None
    test: dict[str, Any] | None
    family_experiments: int
    test_status: Literal["NOT_LOCKED", "LOCKED_UNTOUCHED", "PREVIOUSLY_EXPOSED_WINDOW", "EVALUATED"]
    already_registered: bool | None = None
    test_already_evaluated: bool | None = None
    results_withheld: str | None = None


class SingleUseTestRequest(StrictModel):
    confirm_single_use: Literal[True]


class ReproduceRequest(StrictModel):
    target: str = Field(pattern=r"^(TEST|t_[0-9a-f]{16})$")


class CompareRequest(StrictModel):
    experiment_ids: list[str] = Field(min_length=2, max_length=5)


class SignalCheck(StrictModel):
    signal: dict[str, Any]
    parameter_names: list[str] = Field(default_factory=list, max_length=10)


_READS = threading.BoundedSemaphore(6)


def _open():
    return configured_lab(), configured_archive()


def _read_slot():
    if not _READS.acquire(blocking=False):
        raise HTTPException(429, detail={"schema_version": LAB_API, "code": "LAB_BUSY"}, headers=NO_STORE)
    return _READS


@router.get("/capabilities")
def capabilities():
    def build():
        lab, archive = _open()
        state = lab.state()
        out: dict[str, Any] = {"schema_version": LAB_API, "engine_version": ENGINE_VERSION, "state": state, "mode": "FIXTURE_SYNTHETIC_ONLY", "empirical_use": "BLOCKED_NO_LICENSED_HISTORICAL_SOURCE",
                               "claims": dict(CLAIMS), "limitations": list(LIMITATIONS), "archive_state": archive.state(), "coverage": {"sessions": None, "universes": []},
                               "vocabulary": {"modes": ["FACTOR_RESEARCH", "PAPER_SIMULATION"], "primary_metrics": list(PRIMARY_METRICS), "factors": list(FACTORS), "saved_fields": list(SAVED_NUMERIC),
                                              "signal_ops": sorted(signals.OPS), "grid_keys": list(GRID_KEYS), "conventions": ["NEXT_OPEN_TO_NEXT_OPEN", "NEXT_CLOSE_TO_NEXT_CLOSE"], "max_configurations": MAX_TRIALS,
                                              "hit_targets": ["POSITIVE_RETURN", "BEATS_BENCHMARK"], "split_modes": ["ROLLING", "EXPANDING"]},
                               "cost_template": {"schedule_label": "PLACEHOLDER_NOT_A_FEE_SCHEDULE", "verified_source": None, "verified_as_of": None, "brokerage_bps": 3.0, "slippage_bps": 5.0,
                                                 "note": "Placeholder numbers to start from. This is not an official Indian fee schedule; verify against current exchange, SEBI and broker schedules before relying on any cost."},
                               "experiments": 0}
        if state == "ACTIVE":
            out["experiments"] = len(lab.experiments(exclude_spec_version=("P17_SPEC_V1", "P18_SPEC_V1")))
            if archive.state() == "ACTIVE":
                out["coverage"] = replay.coverage_summary(archive)
        return out
    return guard(build)


@router.post("/signals/validate")
def validate_signal(body: SignalCheck):
    def build():
        try:
            source, tree, nodes = signals.validate(body.signal, params=set(body.parameter_names))
        except LabError as exc:
            return {"schema_version": LAB_API, "valid": False, "code": exc.code, "detail": exc.detail}
        return {"schema_version": LAB_API, "valid": True, "source": source, "ast_hash": signals.ast_hash(tree), "node_count": nodes, "canonical": tree}
    return guard(build)


@router.get("/experiments")
def experiments(family: str | None = Query(default=None, pattern=ID)):
    return guard(lambda: service.list_experiments(configured_lab(), family))


@router.post("/experiments", response_model=ExperimentView)
def register(body: ExperimentSpec):
    def build():
        lab, archive = _open()
        return service.register(lab, archive, body)
    return bounded(build, _slot)


@router.get("/experiments/{experiment_id}", response_model=ExperimentView)
def experiment(experiment_id: str = Path(pattern=EXP)):
    def build():
        lab, archive = _open()
        return service.get(lab, archive, experiment_id)
    return bounded(build)


@router.get("/experiments/{experiment_id}/trials")
def trials(experiment_id: str = Path(pattern=EXP)):
    def build():
        lab, archive = _open()
        v = service.get(lab, archive, experiment_id, include_validity=True)
        if v["validity"] and not v["validity"]["results_visible"]:
            raise LabError("RIGHTS_BLOCKED", 403)
        result = {"schema_version": LAB_API, "experiment_id": experiment_id, "trials": [{k: x for k, x in r["payload"].items() if k != "pooled_validation_series"} for r in lab.records(experiment_id, "TRIAL")]}
        if not service.current_release_allowed(archive, v["spec"], service._locked_datasets(lab, experiment_id)): raise LabError("RIGHTS_BLOCKED", 403)
        return result
    return bounded(build)


@router.post("/experiments/{experiment_id}/lock", response_model=ExperimentView)
def lock(experiment_id: str = Path(pattern=EXP)):
    def build():
        lab, archive = _open()
        return service.lock(lab, archive, experiment_id)
    return bounded(build, _slot)


@router.post("/experiments/{experiment_id}/search", response_model=ExperimentView)
def search(experiment_id: str = Path(pattern=EXP)):
    slot = _slot()
    try:
        def build():
            lab, archive = _open()
            return service.search(lab, archive, experiment_id)
        return guard(build)
    finally:
        slot.release()


@router.post("/experiments/{experiment_id}/test", response_model=ExperimentView)
def run_test(body: SingleUseTestRequest, experiment_id: str = Path(pattern=EXP)):
    slot = _slot()
    try:
        def build():
            lab, archive = _open()
            return service.run_test(lab, archive, experiment_id)
        return guard(build)
    finally:
        slot.release()


@router.post("/experiments/{experiment_id}/reproduce")
def reproduce(body: ReproduceRequest, experiment_id: str = Path(pattern=EXP)):
    slot = _slot()
    try:
        def build():
            lab, archive = _open()
            return {"schema_version": LAB_API, **service.reproduce(lab, archive, experiment_id, body.target)}
        return guard(build)
    finally:
        slot.release()


@router.post("/compare")
def compare(body: CompareRequest):
    def build():
        import re
        if any(not re.fullmatch(EXP, i) for i in body.experiment_ids) or len(set(body.experiment_ids)) != len(body.experiment_ids):
            raise LabError("INVALID_EXPERIMENT_IDS", 422)
        lab, archive = _open()
        return service.compare(lab, archive, body.experiment_ids)
    return bounded(build, _slot)


@router.get("/experiments/{experiment_id}/export")
def export(experiment_id: str = Path(pattern=EXP), format: Literal["csv", "json"] = Query(default="csv")):
    def build():
        lab, archive = _open()
        content_type, body = service.export(lab, archive, experiment_id, format)
        return Response(content=body, media_type=content_type, headers={**NO_STORE, "Content-Disposition": f'attachment; filename="{experiment_id}.{format}"', "X-Content-Type-Options": "nosniff"})
    return bounded(build)
