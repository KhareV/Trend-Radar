"""Read-only status for explicitly enabled synthetic P03 generations."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, HTTPException

from app.database import get_engine
from app.scans.generations import GenerationStore

router = APIRouter(prefix="/api/v2/scans", tags=["scan-generations"])


@router.get("/status")
def generation_status() -> dict:
    root = os.getenv("TR_SCAN_PRIVATE_ROOT")
    if os.getenv("TR_SCAN_FIXTURE_MODE") != "1" or not root:
        return {"mode": "UNCONFIGURED", "active": None, "in_progress": [],
                "rights_mode": "SYNTHETIC_ONLY"}
    try:
        store = GenerationStore(get_engine(), Path(root))
        return store.status()
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_PRIVATE_ROOT"}) from exc
