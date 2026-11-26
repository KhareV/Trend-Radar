"""LEGACY_V1_VIEW: the original v1 JSON shapes (leaderboard rows, per-stock record, chart, sector list, scan status) served out of ONE pinned, verified v2 generation.

The original application's pages consume exactly these shapes. Serving them from the generation means those pages run unchanged on v2 data (identity, accounting, rights, atomic publication,
checksums) instead of on loose snapshot files. Nothing is recomputed here: every value is the frozen legacy_v1 output that the scoring kernel produced, passed through as recorded,
except that the stock record's "200-day MA rising" checklist item is read back from the recorded Trend Template score and pass flag (app/serving/tt_criteria.py)."""
from __future__ import annotations

import os
from typing import Any

from app.scans.rights import SERVING_MODES, rights_allowed
from app.serving.service import ServingError, configured_store, envelope, verified

VIEW_VERSION = "TR_LEGACY_V1_VIEW_V1"


_cache: dict = {}


def _store_identity(store) -> tuple:
    """Changes whenever the serving database file changes (any publication, revocation or tampering), so a cached verification can never outlive the data it verified."""
    try:
        st = os.stat(store.engine.url.database)
        wal = store.engine.url.database + "-wal"
        w = os.stat(wal) if os.path.exists(wal) else None
        return (st.st_mtime_ns, st.st_size, None if w is None else (w.st_mtime_ns, w.st_size), _artifact_identity(store))
    except (OSError, TypeError):
        return (object(),)                                       # not a file database: never cache


def _artifact_identity(store) -> tuple:
    """The manifest and artifact files of the pinned run are re-read by verification, so their identity is part of the cache key as well."""
    run = store.pin().scan_run_id
    if not run:
        return ()
    out = []
    try:
        for root, _dirs, files in os.walk(store.private_root / run):
            for name in sorted(files):
                st = os.stat(os.path.join(root, name))
                out.append((os.path.join(root, name), st.st_ino, st.st_mtime_ns, st.st_size))
    except OSError:
        return (object(),)
    return tuple(out)


def _pinned(store):
    pin = store.pin()
    key = (pin.scan_run_id, pin.manifest_digest, pin.pointer_version, _store_identity(store))
    hit = _cache.get("v")
    if hit is not None and hit[0] == key:
        manifest = hit[1][1]
        if not rights_allowed(manifest.get("rights_mode")):      # rights are decided on EVERY call, cached or not
            raise ServingError("RIGHTS_BLOCKED", 403)
        return hit[1]
    manifest, items, published = verified(store, pin, modes=SERVING_MODES, detail=True)
    result = (pin, manifest, items, published)
    _cache["v"] = (key, result)
    return result


def _with_view(env: dict) -> dict:
    return {**env, "view": VIEW_VERSION}


def leaderboard(store=None) -> dict:
    """Every scored listing as the original leaderboard row, highest composite first (the original API's default order). All rows: no page cap."""
    store = store or configured_store()
    pin, manifest, items, published = _pinned(store)
    rows = [i["legacy_v1"]["row"] for i in items if i.get("legacy_v1")]
    rows.sort(key=lambda r: (r.get("composite_score") is None, -(r.get("composite_score") or 0.0), r.get("ticker") or ""))
    return _with_view(envelope(pin, manifest, published, rows))


def sectors(store=None) -> dict:
    store = store or configured_store()
    pin, manifest, items, published = _pinned(store)
    names = sorted({i["legacy_v1"]["row"].get("sector") for i in items if i.get("legacy_v1") and i["legacy_v1"]["row"].get("sector")})
    return _with_view(envelope(pin, manifest, published, names))


def stock(ticker: str, store=None) -> dict:
    """{stock, chart} for one v1 ticker (e.g. HFCL.NS), exactly the file the original snapshot held for it."""
    store = store or configured_store()
    pin, manifest, items, published = _pinned(store)
    item = next((i for i in items if i.get("legacy_ticker") == ticker and i.get("legacy_v1")), None)
    if item is None:
        raise ServingError("LISTING_NOT_FOUND", 404)
    from app.serving.tt_criteria import complete as _complete_tt
    rec = item["legacy_v1"]["stock"]
    stock = {**rec, "trend_template_criteria": _complete_tt(rec.get("trend_template_criteria"), rec.get("trend_template_score"), rec.get("trend_template_pass"))} if isinstance(rec.get("trend_template_criteria"), dict) else rec
    return _with_view(envelope(pin, manifest, published, {"stock": stock, "chart": item["legacy_v1"]["chart"]}))


def status(store=None) -> dict:
    """The original scan-status shape, honestly dated: the scan's completion time and the latest trading SESSION are separate fields, and the accounting of every member is included."""
    store = store or configured_store()
    pin, manifest, items, published = _pinned(store)
    vint = manifest.get("provider_vintages", {})
    scored = sum(1 for i in items if i.get("legacy_v1"))
    data: dict[str, Any] = {
        "status": "completed", "is_running": False, "has_data": scored > 0, "error_message": None,
        "tickers_scanned": scored, "last_completed_at": vint.get("scan_completed_at") or published,
        "session_date": manifest["session_date"], "published_at": published, "stale_threshold_hours": 18,
        "generation": {"scan_run_id": pin.scan_run_id, "manifest_sha256": pin.manifest_digest, "rights_mode": manifest["rights_mode"], "method_version": manifest["method_version"]},
        "accounting": {"expected": manifest["expected_count"], "accounted": manifest["accounted_count"], "scored": scored, "dispositions": manifest.get("dispositions", {}),
                       "universe_input": vint.get("universe_input"), "excluded_rows": vint.get("universe_excluded"), "source": vint.get("source_label")},
    }
    return _with_view(envelope(pin, manifest, published, data))
