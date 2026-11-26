"""P15 read-only historical replay API. Fixture-gated (default-deny 403 before parsing), no-store, typed errors, bounded work, no writes, no network."""
import logging
import threading
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import Field

from app.research import replay as engine
from app.research.archive import configured_archive
from app.research.archive_contracts import ArchiveError, REPLAY_VERSION, SCHEMA_VERSION, iso_instant
from app.serving.contracts import StrictModel

NO_STORE = {"Cache-Control": "no-store"}
log = logging.getLogger("trendradar.replay")
ID = r"^[A-Za-z0-9_.:-]{1,64}$"


def default_deny():
    try:
        configured_archive()
    except ArchiveError as exc:
        if exc.status == 403:
            raise HTTPException(403, detail={"schema_version": "P15_V1", "code": exc.code}, headers=NO_STORE)


router = APIRouter(prefix="/api/v2/replay", tags=["fixture-replay"], dependencies=[Depends(default_deny)])


class UniverseRequest(StrictModel):
    as_of_utc: datetime
    universe_id: str = Field(pattern=ID)
    archive_as_of: datetime | None = None


class ReplayRequest(UniverseRequest):
    method_id: str = Field(default="pit_core_v1", pattern=ID)
    price_basis: str = Field(default="RECONSTRUCTED_AS_KNOWN", pattern=r"^(RAW|VENDOR_ADJUSTED|RECONSTRUCTED_AS_KNOWN)$")
    benchmark_id: str | None = Field(default=None, pattern=ID)
    include_financials: bool = False
    outcome_horizon: int | None = Field(default=None, ge=1, le=252)
    screen: dict[str, Any] | None = None


def guard(call):
    try:
        return call()
    except ArchiveError as exc:
        raise HTTPException(exc.status, detail={"schema_version": "P15_V1", "code": exc.code}, headers=NO_STORE) from exc
    except HTTPException:
        raise
    except Exception as exc:                                                       # never an untyped, cacheable 500
        log.error("replay failure class=%s", type(exc).__name__)
        raise HTTPException(503, detail={"schema_version": "P15_V1", "code": "REPLAY_INTERNAL_ERROR"}, headers=NO_STORE) from exc


_SLOTS = threading.BoundedSemaphore(4)                                                  # a replay loads and decompresses the archive: bounded concurrency, not a queue


def _slot():
    if not _SLOTS.acquire(blocking=False):
        raise HTTPException(429, detail={"schema_version": "P15_V1", "code": "REPLAY_BUSY"}, headers=NO_STORE)
    return _SLOTS


def _blocked(row: dict, now) -> bool:
    return engine.rights_state(row, engine.registry_provider(), now) is not None


def _row(row: dict, blocked: bool = False) -> dict:
    if blocked:                                                                         # no counts, hashes, providers or vintages of data whose use is not permitted now
        return {"dataset_id": row["dataset_id"], "kind": row["kind"], "rights_mode": row["rights_mode"], "status": "RIGHTS_BLOCKED"}
    return {"dataset_id": row["dataset_id"], "kind": row["kind"], "provider": row["provider"], "source_id": row["source_id"], "universe_id": row["universe_id"], "vintage": row["vintage"],
            "rights_mode": row["rights_mode"], "created_at": row["created_at"], "record_count": row["record_count"], "status": row["status"], "content_hash": row["content_hash"],
            "manifest_hash": row["manifest_hash"], "schema_version": row["schema_version"]}


@router.get("/capabilities")
def capabilities():
    def build():
        store = configured_archive()
        state = store.state()
        out = {"schema_version": "P15_V1", "replay_version": REPLAY_VERSION, "archive_schema": SCHEMA_VERSION, "state": state, "mode": "FIXTURE_SYNTHETIC_ONLY",
               "empirical_use": "BLOCKED_NO_LICENSED_HISTORICAL_SOURCE", "claims": {"survivorship_bias_free": False, "empirically_validated": False, "forecasting_validated": False},
               "limitations": list(engine.LIMITATIONS), "datasets": [], "coverage": {"sessions": None, "universes": []}}
        if state == "ACTIVE":
            store.require_active()
            now = store.clock()
            out["datasets"] = [_row(r, _blocked(r, now)) for r in store.datasets()]
            out["coverage"] = engine.coverage_summary(store)
        return out
    return guard(build)


@router.get("/datasets")
def datasets(archive_as_of: datetime | None = Query(default=None)):
    def build():
        store = configured_archive()
        at = None if archive_as_of is None else engine._utc(archive_as_of, store.clock())
        now = store.clock()
        return {"schema_version": "P15_V1", "archive_as_of": iso_instant(at or now), "datasets": [_row(r, _blocked(r, now)) for r in store.datasets(archive_as_of=at)]}
    return guard(build)


@router.get("/datasets/{dataset_id}/verify")
def verify(dataset_id: str = Path(pattern=r"^ds_[0-9a-f]{24}$")):
    def build():
        store = configured_archive()
        row = next((r for r in store.datasets() if r["dataset_id"] == dataset_id), None)
        if row is not None and _blocked(row, store.clock()):
            raise ArchiveError("RIGHTS_BLOCKED", 403)
        return {"schema_version": "P15_V1", **store.verify(dataset_id)}
    return guard(build)


@router.post("/universe")
def universe(body: UniverseRequest):
    slot = _slot()
    try:
        return guard(lambda: engine.universe_at(configured_archive(), as_of_utc=body.as_of_utc, universe_id=body.universe_id, archive_as_of=body.archive_as_of))
    finally:
        slot.release()


@router.post("/replay")
def replay(body: ReplayRequest):
    slot = _slot()
    try:
        return _replay(body)
    finally:
        slot.release()


def _replay(body: ReplayRequest):
    return guard(lambda: engine.replay(configured_archive(), as_of_utc=body.as_of_utc, universe_id=body.universe_id, method_id=body.method_id, archive_as_of=body.archive_as_of,
                                       price_basis=body.price_basis, benchmark_id=body.benchmark_id, include_financials=body.include_financials, outcome_horizon=body.outcome_horizon, screen=body.screen))
