"""Private, synthetic-only P05 snapshot staging and strict integrity validation."""
from __future__ import annotations

from hashlib import sha256
from datetime import date
import json
import os
from pathlib import Path, PurePosixPath
from uuid import uuid4

from app.scans.generations import GenerationPin, GenerationStore
from app.scans.rights import SERVING_MODES, rights_allowed
from app.serving.query import normalize
from app.serving.service import ServingError, _utc, verified

SNAPSHOT_VERSION = "P05_SNAPSHOT_V1"
POINTER_VERSION = "P05_SNAPSHOT_POINTER_V1"
_FIELD_NAMES = (
    "listing_id", "ticker", "name", "sector", "last_price", "rs_rank", "composite_score",
    "trend_template_pass", "vcp_detected", "chart", "rights_mode")
FIELDS = {key: "SYNTHETIC_ONLY" for key in _FIELD_NAMES}


def fields_for(mode: str) -> dict:
    """Per-field rights of a snapshot: every field carries the generation's own rights mode (SYNTHETIC_ONLY by default)."""
    return {key: mode for key in _FIELD_NAMES}


def _raw(value: dict | list) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _hash(value: bytes) -> str:
    return sha256(value).hexdigest()


def _safe(root: Path, relative: str) -> Path:
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in {".", ".."} for part in path.parts) or not path.parts:
        raise ServingError("INVALID_SNAPSHOT_PATH", 503)
    result = root.joinpath(*path.parts)
    if not result.resolve().is_relative_to(root.resolve()):
        raise ServingError("INVALID_SNAPSHOT_PATH", 503)
    return result


def build_snapshot(store: GenerationStore, destination: Path, pin: GenerationPin | None = None) -> dict:
    """Explicit fixture operation. Never writes into a public directory."""
    if not destination.is_absolute() or "public" in destination.resolve().parts:
        raise ServingError("PRIVATE_SNAPSHOT_ROOT_REQUIRED", 403)
    pin = pin or store.pin()
    manifest, items, published = verified(store, pin, modes=SERVING_MODES)
    destination.mkdir(parents=True, exist_ok=True)
    run_dir = destination / str(pin.scan_run_id)
    if run_dir.exists():
        # A crash may leave a fully verified immutable run before the pointer
        # swap. Revalidate it and finish the idempotent publication.
        existing_hash = _hash((run_dir / "manifest.json").read_bytes())
        existing, _ = _validate_dir(run_dir, existing_hash)
        if existing.get("manifest_sha256") != pin.manifest_digest:
            raise ServingError("IMMUTABLE_SNAPSHOT_CONFLICT", 409)
        return _publish_pointer(destination, pin.scan_run_id, existing_hash)
    staging = destination / f".stage-{uuid4().hex}"
    staging.mkdir()
    try:
        entries = []
        def write(relative: str, value: dict | list, listing_id: str | None = None) -> None:
            target = _safe(staging, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            raw = _raw(value)
            with target.open("xb") as file:
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
            entry = {"path": relative, "sha256": _hash(raw), "size": len(raw)}
            if listing_id is not None:
                entry["listing_id"] = listing_id
            entries.append(entry)
        write("leaderboard.json", items)
        for item in items:
            name = sha256(item["listing_id"].encode()).hexdigest()
            write(f"stocks/{name}.json", item, item["listing_id"])
        snapshot_manifest = {
            "schema_version": SNAPSHOT_VERSION, "scan_run_id": pin.scan_run_id,
            "manifest_sha256": pin.manifest_digest,
            "universe_revision_id": manifest["universe_revision_id"],
            "as_of_session_date": manifest["session_date"], "published_at": published,
            "method_version": manifest["method_version"], "provider_vintages": manifest["provider_vintages"],
            "rights_mode": manifest["rights_mode"], "expected_count": manifest["expected_count"],
            "accounted_count": manifest["accounted_count"], "eligible_count": manifest["eligible_count"],
            "fields": fields_for(manifest["rights_mode"]), "files": entries}
        write("manifest.json", snapshot_manifest)
        # Validate staging before making this run visible.
        _validate_dir(staging, _hash((staging / "manifest.json").read_bytes()))
        os.replace(staging, run_dir)
        return _publish_pointer(destination, pin.scan_run_id,
                                _hash((run_dir / "manifest.json").read_bytes()))
    finally:
        if staging.exists():
            import shutil
            shutil.rmtree(staging)


def _publish_pointer(destination: Path, run_id: str, manifest_hash: str) -> dict:
    pointer = {"schema_version": POINTER_VERSION, "scan_run_id": run_id,
               "manifest_sha256": manifest_hash}
    tmp = destination / f".active-{uuid4().hex}"
    try:
        with tmp.open("xb") as file:
            file.write(_raw(pointer)); file.flush(); os.fsync(file.fileno())
        os.replace(tmp, destination / "active.json")
        return pointer
    finally:
        tmp.unlink(missing_ok=True)


def _validate_dir(run_dir: Path, manifest_hash: str) -> tuple[dict, list[dict]]:
    raw = _safe(run_dir, "manifest.json").read_bytes()
    if _hash(raw) != manifest_hash:
        raise ServingError("SNAPSHOT_MANIFEST_INTEGRITY", 503)
    try:
        manifest = json.loads(raw)
        if (manifest.get("schema_version") != SNAPSHOT_VERSION or
                not rights_allowed(manifest.get("rights_mode")) or
                manifest.get("fields") != fields_for(manifest.get("rights_mode")) or
                manifest.get("expected_count") != manifest.get("accounted_count") or
                not isinstance(manifest.get("eligible_count"), int)):
            raise ValueError("snapshot schema or rights")
        session = date.fromisoformat(manifest["as_of_session_date"])
        _utc(manifest["published_at"])
        files = manifest["files"]
        if len(files) != manifest["eligible_count"] + 1:
            raise ValueError("incomplete files")
        seen_paths, seen_listings = set(), set()
        stock_rows = {}
        data = None
        for entry in files:
            path = entry["path"]
            if path in seen_paths:
                raise ValueError("duplicate file")
            seen_paths.add(path)
            content = _safe(run_dir, path).read_bytes()
            if _hash(content) != entry["sha256"] or len(content) != entry["size"]:
                raise ValueError("file integrity")
            parsed = json.loads(content)
            if path == "leaderboard.json":
                data = parsed
            else:
                listing_id = entry["listing_id"]
                if (listing_id in seen_listings or
                        path != f"stocks/{sha256(listing_id.encode()).hexdigest()}.json" or
                        parsed.get("listing_id") != listing_id):
                    raise ValueError("stock identity")
                seen_listings.add(listing_id)
                stock_rows[listing_id] = parsed
        if (not isinstance(data, list) or len(data) != manifest["eligible_count"] or
                {item["listing_id"] for item in data} != seen_listings or
                any(stock_rows[item["listing_id"]] != item for item in data)):
            raise ValueError("leaderboard mismatch")
        for item in data:
            if (not isinstance(item, dict) or set(item) - set(FIELDS) or
                    normalize(item, (manifest["rights_mode"],)) != item):
                raise ValueError("undeclared or invalid snapshot item")
            bars = item.get("chart") or []
            dates = [date.fromisoformat(bar["session_date"]) for bar in bars]
            if dates != sorted(set(dates)) or any(bar_date > session for bar_date in dates):
                raise ValueError("snapshot chart chronology")
        return manifest, data
    except (KeyError, ValueError, TypeError, OSError, AttributeError, ServingError) as exc:
        raise ServingError("SNAPSHOT_INTEGRITY_FAILED", 503) from exc


def read_snapshot(destination: Path) -> tuple[dict, list[dict]]:
    try:
        pointer = json.loads(_safe(destination, "active.json").read_bytes())
        run = pointer["scan_run_id"]
        if (pointer.get("schema_version") != POINTER_VERSION or not isinstance(run, str) or
                not run or "/" in run or ".." in run or not isinstance(pointer.get("manifest_sha256"), str)):
            raise ValueError("invalid pointer")
        manifest, data = _validate_dir(_safe(destination, run), pointer["manifest_sha256"])
        if manifest["scan_run_id"] != run:
            raise ValueError("pointer run mismatch")
        return manifest, data
    except (KeyError, ValueError, OSError, TypeError) as exc:
        if isinstance(exc, ServingError):
            raise
        raise ServingError("SNAPSHOT_INTEGRITY_FAILED", 503) from exc
