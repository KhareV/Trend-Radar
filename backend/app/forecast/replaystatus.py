"""Offline-replay status of a journal origin (owner mandate of 22 Nov 2026): can the forecast issued at an origin be rebuilt from retained inputs?
  RETAINED_VERIFIED   : the records of the origin carry `input_manifest_sha256`, the manifest blob is retained and EVERY blob it lists is present in `<journal>/inputs` (existence; `shadow_run.py reproduce` additionally verifies content and re-issues);
  RETAINED_INCOMPLETE : a manifest is referenced but it, or a blob it lists, is missing (a damaged or pruned store);
  SNAPSHOT_FAILED     : retention failed at issuance; the record states the failure (`input_snapshot: FAILED ...`); the forecast was still issued and stands, it cannot be replayed from retained inputs;
  PREDATES_RETENTION  : the record was written before input retention existed (no manifest field): replay status as documented in shadow/price-data-versions.json;
  NO_RECORD           : the journal holds no record of that origin.
The status never alters a record and is not a confirmation rule: the frozen confirmation contract concerns timing and exclusion only (docs/forecasting/preregistration-confirm-dist-v1.json)."""
from __future__ import annotations

import json
from pathlib import Path

from . import inputstore as IS

STATUSES = ("RETAINED_VERIFIED", "RETAINED_INCOMPLETE", "SNAPSHOT_FAILED", "PREDATES_RETENTION", "NO_RECORD")


LEDGERS = ("predictions.ndjson", "distribution-forecasts.ndjson")          # the price/earnings and the return-range records carry the same retention fields


def _bodies(journal: Path) -> list[dict]:
    out = []
    for name in LEDGERS:
        f = Path(journal) / name
        if f.is_file():
            for line in f.read_text().splitlines():
                if line.strip():
                    try:
                        out.append(json.loads(line)["body"])
                    except (ValueError, KeyError):
                        continue
    return out


def _listed_blobs(man: dict) -> list[str]:
    out = []

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and len(o) == 64 and all(c in "0123456789abcdef" for c in o):
            out.append(o)
    walk(man.get("blobs", {}))
    return out


def for_origin(journal: Path, origin_session: str, bodies: list[dict] | None = None) -> dict:
    bodies = _bodies(journal) if bodies is None else bodies
    mine = [b for b in bodies if b.get("origin_session") == origin_session and str(b.get("kind", "")).endswith("PREDICTION")]
    if not mine:
        return {"status": "NO_RECORD", "detail": "no record of this origin in the journal"}
    sha = next((b["input_manifest_sha256"] for b in mine if b.get("input_manifest_sha256")), None)
    failed = next((b["input_snapshot"] for b in mine if str(b.get("input_snapshot", "")).startswith("FAILED")), None)
    if sha is None:
        if failed:
            return {"status": "SNAPSHOT_FAILED", "detail": str(failed)[:200]}
        return {"status": "PREDATES_RETENTION", "detail": "written before input retention existed; see shadow/price-data-versions.json for what is known about its price data"}
    store = IS.Store(Path(journal) / "inputs")
    try:
        man = store.get_json(sha)
        blobs = _listed_blobs(man)
    except Exception as e:      # noqa: BLE001
        return {"status": "RETAINED_INCOMPLETE", "manifest_sha256": sha[:16], "detail": f"manifest not readable: {type(e).__name__}"}
    missing = sum(1 for b in blobs if not store.has(b))
    if missing:
        return {"status": "RETAINED_INCOMPLETE", "manifest_sha256": sha[:16], "detail": f"{missing} of {len(blobs)} retained blobs are missing"}
    return {"status": "RETAINED_VERIFIED", "manifest_sha256": sha[:16], "detail": f"manifest and all {len(blobs)} listed blobs are present; run `shadow_run.py reproduce` to re-issue and compare"}


def summary(journal: Path) -> dict:
    bodies = _bodies(journal)
    origins = sorted({b["origin_session"] for b in bodies if str(b.get("kind", "")).endswith("PREDICTION") and b.get("origin_session")})
    by = {o: for_origin(journal, o, bodies) for o in origins}
    counts = {s: sum(1 for v in by.values() if v["status"] == s) for s in STATUSES}
    return {"origins": len(origins), "counts": counts, "by_origin": {o: v["status"] for o, v in by.items()}}
