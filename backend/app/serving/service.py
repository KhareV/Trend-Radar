"""P05 synthetic-only read API over P03's verified immutable generation store."""
from __future__ import annotations

import base64
import binascii
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from app.scans.generations import GenerationError, GenerationPin, GenerationRightsError, GenerationStore
from app.scans.rights import SERVING_MODES, SYNTHETIC_ONLY_MODES, rights_allowed
from app.serving.query import Query, normalize, select_array

API_VERSION = "P05_V1"
MAX_LIMIT = 1000


class ServingError(ValueError):
    def __init__(self, code: str, status: int = 422):
        self.code = code
        self.status = status
        super().__init__(code)


def configured_store() -> GenerationStore:
    if os.getenv("TR_SERVING_FIXTURE_MODE") != "1":
        raise ServingError("RIGHTS_BLOCKED", 403)
    db = os.getenv("TR_SERVING_DB_PATH")
    root = os.getenv("TR_SERVING_PRIVATE_ROOT")
    if not db or not root or not Path(db).is_absolute() or not Path(root).is_absolute():
        raise ServingError("FIXTURE_STORE_UNCONFIGURED", 503)
    if "public" in Path(root).resolve().parts or "public" in Path(db).resolve().parts or not Path(db).is_file():
        raise ServingError("FIXTURE_STORE_UNAVAILABLE", 503)
    return GenerationStore(create_engine(f"sqlite:///{db}", poolclass=NullPool), Path(root))


def _utc(value: str) -> str:
    try:
        result = datetime.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise ServingError("INVALID_PUBLISHED_TIME", 503) from exc
    if result.tzinfo is None or result.utcoffset() != timedelta(0):
        raise ServingError("INVALID_PUBLISHED_TIME", 503)
    return result.isoformat().replace("+00:00", "Z")


def verified(store: GenerationStore, pin: GenerationPin, *, modes: tuple[str, ...] = SYNTHETIC_ONLY_MODES, detail: bool = False) -> tuple[dict, list[dict], str]:
    """Rights, integrity and pinning of one generation. `modes` is what THIS caller may read: SYNTHETIC_ONLY unless the caller explicitly opts in (the serving read surface does)."""
    if pin.scan_run_id is None or pin.manifest_digest is None:
        raise ServingError("NO_DATA", 404)
    try:
        result = store.read_pinned(pin)
        manifest = result["manifest"]
        if manifest.get("rights_mode") not in modes or not rights_allowed(manifest.get("rights_mode")) or manifest.get("scan_run_id") != pin.scan_run_id:
            raise ServingError("RIGHTS_BLOCKED", 403)
        if any(a.get("rights_class") != manifest["rights_mode"] for a in manifest.get("artifacts", [])):
            raise ServingError("RIGHTS_BLOCKED", 403)               # an artifact of another rights class inside this generation
        if (manifest.get("expected_count") != manifest.get("accounted_count") or
                manifest.get("payload_count") != manifest.get("eligible_count") or
                len(result["items"]) != manifest.get("eligible_count")):
            raise ServingError("PARTIAL_GENERATION", 503)
        items = [normalize(item, (manifest["rights_mode"],), detail=detail) for item in result["items"]]      # every row must carry the generation's own rights mode
        if len({item["listing_id"] for item in items}) != len(items):
            raise ServingError("DUPLICATE_LISTING", 503)
        try:
            session = date.fromisoformat(manifest["session_date"])
            for item in items:
                bars = item.get("chart") or []
                dates = [date.fromisoformat(bar["session_date"]) for bar in bars]
                # The response contract is YYYY-MM-DD; compact/ordinal spellings
                # that fromisoformat accepts would otherwise break serialization.
                if any(bar["session_date"] != parsed.isoformat() for bar, parsed in zip(bars, dates)):
                    raise ValueError("non-canonical chart date")
                if dates != sorted(set(dates)) or any(bar_date > session for bar_date in dates):
                    raise ValueError("chart chronology/as-known violation")
        except (ValueError, TypeError) as exc:
            raise ServingError("INVALID_CHART_CHRONOLOGY", 503) from exc
        published = _utc(result["publication"]["published_at"])
        # Publication time comes from the immutable receipt verified together with
        # the pinned manifest and payloads, never a second mutable run-row read.
        if datetime.fromisoformat(published) > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ServingError("INVALID_PUBLISHED_TIME", 503)
        return manifest, items, published
    except GenerationRightsError as exc:
        raise ServingError("RIGHTS_BLOCKED", 403) from exc
    except GenerationError as exc:
        raise ServingError("GENERATION_INTEGRITY_FAILED", 503) from exc
    except (SQLAlchemyError, OSError) as exc:
        raise ServingError("GENERATION_STORE_UNAVAILABLE", 503) from exc
    except (ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, ServingError):
            raise
        raise ServingError("INVALID_GENERATION_PAYLOAD", 503) from exc


def envelope(pin: GenerationPin, manifest: dict, published: str, data: Any, *, source: str = "LIVE") -> dict:
    return {"schema_version": API_VERSION, "scan_run_id": pin.scan_run_id,
            "manifest_sha256": pin.manifest_digest,
            "universe_revision_id": manifest["universe_revision_id"],
            "as_of_session_date": manifest["session_date"], "published_at": published,
            "method_version": manifest["method_version"], "provider_vintages": manifest["provider_vintages"],
            "rights_mode": manifest["rights_mode"], "source": source,
            "quality": {"expected_count": manifest["expected_count"],
                        "accounted_count": manifest["accounted_count"], "eligible_count": manifest["eligible_count"]},
            "data": data}


def _encoded(value: dict) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decoded(token: str) -> dict:
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        if len(raw) > 4096:
            raise ValueError("oversize")
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("invalid")
        return value
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise ServingError("INVALID_CURSOR") from exc


def leaderboard(store: GenerationStore, q: Query, limit: int = 100, cursor: str | None = None) -> dict:
    if not 1 <= limit <= MAX_LIMIT:
        raise ServingError("INVALID_LIMIT")
    signature = sha256(q.canonical().encode()).hexdigest()
    if cursor:
        value = _decoded(cursor)
        if (value.get("v") != API_VERSION or value.get("q") != signature or
                type(value.get("offset")) is not int or value["offset"] < 0 or
                not isinstance(value.get("run"), str) or not isinstance(value.get("digest"), str) or
                type(value.get("pointer")) is not int):
            raise ServingError("CURSOR_QUERY_MISMATCH")
        pin = GenerationPin(value["pointer"], value["run"], value["digest"])
        offset = value["offset"]
    else:
        pin = store.pin()
        offset = 0
    manifest, items, published = verified(store, pin, modes=SERVING_MODES)
    selected = select_array(items, q)
    if offset > len(selected):
        raise ServingError("CURSOR_OUT_OF_RANGE")
    page = selected[offset:offset + limit]
    next_offset = offset + len(page)
    next_cursor = _encoded({"v": API_VERSION, "q": signature, "run": pin.scan_run_id,
                            "digest": pin.manifest_digest, "pointer": pin.pointer_version,
                            "offset": next_offset}) if next_offset < len(selected) else None
    return envelope(pin, manifest, published, {"items": page, "total_count": len(selected),
                  "limit": limit, "next_cursor": next_cursor, "order": q.order})


def pinned_item(store: GenerationStore, listing_id: str, scan_run_id: str, manifest_sha256: str, *, chart: bool = False) -> dict:
    if not scan_run_id or not manifest_sha256:
        raise ServingError("PIN_REQUIRED")
    try:
        receipt = store.publication_receipt(scan_run_id)
    except GenerationError as exc:
        raise ServingError("GENERATION_INTEGRITY_FAILED", 503) from exc
    pin = GenerationPin(receipt["pointer_version"], scan_run_id, manifest_sha256)
    manifest, items, published = verified(store, pin, modes=SERVING_MODES)
    item = next((item for item in items if item["listing_id"] == listing_id), None)
    if item is None:
        raise ServingError("LISTING_NOT_FOUND", 404)
    return envelope(pin, manifest, published,
                    {"listing_id": listing_id, "chart": item.get("chart")}
                    if chart else item)


def status(store: GenerationStore) -> dict:
    pin = store.pin()
    if pin.scan_run_id is None:
        return {"schema_version": API_VERSION, "mode": "NO_DATA", "scan_run_id": None,
                "rights_mode": "SYNTHETIC_ONLY", "quality": None}
    try:
        manifest, _, published = verified(store, pin, modes=SERVING_MODES)
    except ServingError as exc:
        return {"schema_version": API_VERSION, "mode": "PARTIAL", "scan_run_id": pin.scan_run_id,
                "rights_mode": "SYNTHETIC_ONLY", "quality": None, "reason": exc.code}
    return {"schema_version": API_VERSION, "mode": "LIVE", "scan_run_id": pin.scan_run_id,
            "manifest_sha256": pin.manifest_digest, "published_at": published,
            "rights_mode": manifest["rights_mode"], "quality": envelope(pin, manifest, published, None)["quality"]}
