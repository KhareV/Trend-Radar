"""P05 fixture-only generation, query, API and private snapshot acceptance."""
from __future__ import annotations

from datetime import date
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import app
from app.scans.generations import GenerationStore
from app.serving.query import Query, normalize, select_array, select_sql
from app.serving.service import ServingError, leaderboard, pinned_item, status
from app.serving.snapshot import build_snapshot, read_snapshot


@pytest.fixture
def fixture_store(tmp_path, monkeypatch):
    db = tmp_path / "disposable.sqlite"
    engine = create_engine(f"sqlite:///{db}", connect_args={"timeout": 10})
    store = GenerationStore(engine, tmp_path / "private")
    store.upgrade()
    monkeypatch.setenv("TR_SERVING_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_SERVING_DB_PATH", str(db))
    monkeypatch.setenv("TR_SERVING_PRIVATE_ROOT", str(tmp_path / "private"))
    yield store
    engine.dispose()


def publish(store, size, name, *, chart_session="2026-01-02"):
    expected = tuple(f"NSE:{i:04d}" for i in range(size))
    run = store.create_run(idempotency_key=name, owner_id="fixture-owner",
        universe_revision_id="fixture-revision", session_date=date(2026, 1, 2),
        expected_listings=expected, provider_vintages={})
    store.transition(run, "fixture-owner", "INGESTING")
    store.transition(run, "fixture-owner", "CALCULATING")
    for i, listing in enumerate(expected):
        store.record_member(run, "fixture-owner", listing, "VALID", "FIXTURE")
        store.record_factor(run, "fixture-owner", listing, "momentum", "VALID")
    store.transition(run, "fixture-owner", "STAGING")
    for i, listing in enumerate(expected):
        store.stage_payload(run, "fixture-owner", listing, {
            "listing_id": listing, "ticker": f"T{i}", "sector": "A" if i % 2 else "B",
            "composite_score": None if i % 7 == 0 else i % 4,
            "last_price": None if i % 11 == 0 else i,
            "rs_rank": None if i % 13 == 0 else i % 100,
            "trend_template_pass": None if i % 3 == 0 else bool(i % 2),
            "vcp_detected": None if i % 5 == 0 else bool(i % 2),
            "chart": [{"session_date": chart_session, "close": float(i)}],
            "rights_mode": "SYNTHETIC_ONLY"})
    store.stage_artifact(run, "fixture-owner", "snapshot.json", b'{}')
    store.validate(run, "fixture-owner")
    return store.publish(run, "fixture-owner", expected_pointer_version=store.pin().pointer_version)


@pytest.mark.parametrize("size", [0, 100, 500, 504, 601])
def test_full_universe_and_default_page(fixture_store, size):
    pin = publish(fixture_store, size, f"size-{size}")
    if size == 0:
        response = leaderboard(fixture_store, Query())
        assert response["data"]["items"] == [] and response["data"]["total_count"] == 0
    else:
        response = leaderboard(fixture_store, Query())
        assert len(response["data"]["items"]) == min(size, 100)
        ids = []
        while True:
            ids.extend(row["listing_id"] for row in response["data"]["items"])
            cursor = response["data"]["next_cursor"]
            if not cursor:
                break
            response = leaderboard(fixture_store, Query(), cursor=cursor)
        assert len(ids) == len(set(ids)) == size
        assert response["scan_run_id"] == pin.scan_run_id


@pytest.mark.parametrize("query", [
    Query(), Query(order="asc"), Query(sort_by="ticker"), Query(sort_by="rs_rank"),
    Query(trend_template=False), Query(trend_template=True, vcp=False), Query(vcp=False),
    Query(sector="A", min_price=2, min_rs=2), Query(sort_by="sector", order="desc")])
def test_sql_array_parity(fixture_store, query):
    publish(fixture_store, 104, "parity")
    items = [normalize(x) for x in fixture_store.read_pinned(fixture_store.pin())["items"]]
    assert [x["listing_id"] for x in select_sql(items, query)] == [x["listing_id"] for x in select_array(items, query)]


def test_cursor_pinned_across_pointer_swap_and_stock_chart(fixture_store):
    first = publish(fixture_store, 120, "first")
    page = leaderboard(fixture_store, Query(), limit=50)
    publish(fixture_store, 2, "second")
    next_page = leaderboard(fixture_store, Query(), limit=50, cursor=page["data"]["next_cursor"])
    assert next_page["scan_run_id"] == first.scan_run_id
    assert len(next_page["data"]["items"]) == 50
    listing = page["data"]["items"][0]["listing_id"]
    stock = pinned_item(fixture_store, listing, first.scan_run_id, first.manifest_digest)
    chart = pinned_item(fixture_store, listing, first.scan_run_id, first.manifest_digest, chart=True)
    assert stock["scan_run_id"] == chart["scan_run_id"] == first.scan_run_id
    assert chart["data"]["listing_id"] == listing
    with pytest.raises(ServingError, match="GENERATION_INTEGRITY_FAILED"):
        pinned_item(fixture_store, listing, first.scan_run_id, "0" * 64)
    with pytest.raises(ServingError, match="CURSOR_QUERY_MISMATCH"):
        leaderboard(fixture_store, Query(vcp=False), cursor=page["data"]["next_cursor"])


def test_api_default_rights_and_legacy_compatibility(fixture_store, monkeypatch, tmp_path):
    client = ops_client(app, tmp_path, monkeypatch)
    publish(fixture_store, 2, "api")
    live = client.get("/api/v2/serving/leaderboard")
    assert live.status_code == 200
    assert live.json()["schema_version"] == "P05_V1"
    assert live.json()["quality"]["expected_count"] == 2
    assert client.get("/api/v2/serving/stocks/NSE:0000", params={"scan_run_id": live.json()["scan_run_id"], "manifest_sha256": live.json()["manifest_sha256"]}).status_code == 200
    assert client.get("/api/v2/serving/stocks/NSE:0000/chart", params={"scan_run_id": live.json()["scan_run_id"], "manifest_sha256": live.json()["manifest_sha256"]}).status_code == 200
    assert client.get("/api/v2/serving/leaderboard?limit=invalid").json()["detail"]["code"] == "INVALID_QUERY"
    assert client.get("/api/v2/serving/stocks/NSE:0000").json()["detail"]["code"] == "INVALID_QUERY"
    monkeypatch.delenv("TR_SERVING_FIXTURE_MODE")
    denied = client.get("/api/v2/serving/leaderboard")
    assert denied.status_code == 403 and denied.json()["detail"]["code"] == "RIGHTS_BLOCKED"
    assert client.get("/api/v2/serving/status").json()["mode"] == "RIGHTS_BLOCKED"
    assert client.get("/health").json() == {"status": "ok"}
    assert "/api/leaderboard" in app.openapi()["paths"]


def test_snapshot_integrity_and_last_good_pointer(fixture_store, tmp_path):
    pin = publish(fixture_store, 11, "snapshot")
    root = tmp_path / "private-snapshot"
    pointer = build_snapshot(fixture_store, root, pin)
    manifest, rows = read_snapshot(root)
    assert len(rows) == manifest["eligible_count"] == 11
    assert manifest["fields"]["last_price"] == "SYNTHETIC_ONLY"
    assert pointer["scan_run_id"] == pin.scan_run_id
    assert build_snapshot(fixture_store, root, pin) == pointer  # idempotent retry
    stock = next((root / pin.scan_run_id / "stocks").iterdir())
    stock.write_text("{}")
    with pytest.raises(ServingError, match="SNAPSHOT_INTEGRITY_FAILED"):
        read_snapshot(root)
    assert json.loads((root / "active.json").read_text()) == pointer


def test_snapshot_pointer_recovery_and_no_public_output(fixture_store, tmp_path):
    pin = publish(fixture_store, 2, "recovery")
    root = tmp_path / "private-bundle"
    original = build_snapshot(fixture_store, root, pin)
    (root / "active.json").unlink()  # crash between run write and pointer swap
    assert build_snapshot(fixture_store, root, pin) == original
    assert read_snapshot(root)[0]["scan_run_id"] == pin.scan_run_id
    with pytest.raises(ServingError, match="PRIVATE_SNAPSHOT_ROOT_REQUIRED"):
        build_snapshot(fixture_store, tmp_path / "public" / "data", pin)


def test_snapshot_rejects_contradictory_verified_files(fixture_store, tmp_path):
    from hashlib import sha256
    pin = publish(fixture_store, 1, "contradictory")
    root = tmp_path / "private-bundle"
    build_snapshot(fixture_store, root, pin)
    run = root / pin.scan_run_id
    manifest_file = run / "manifest.json"
    manifest = json.loads(manifest_file.read_text())
    entry = next(item for item in manifest["files"] if item["path"].startswith("stocks/"))
    stock_file = run / entry["path"]
    stock = json.loads(stock_file.read_text())
    stock["composite_score"] = 99
    raw = json.dumps(stock, sort_keys=True, separators=(",", ":")).encode()
    stock_file.write_bytes(raw)
    entry["sha256"] = sha256(raw).hexdigest()
    entry["size"] = len(raw)
    manifest_raw = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    manifest_file.write_bytes(manifest_raw)
    (root / "active.json").write_text(json.dumps({"schema_version": "P05_SNAPSHOT_POINTER_V1",
        "scan_run_id": pin.scan_run_id, "manifest_sha256": sha256(manifest_raw).hexdigest()}))
    with pytest.raises(ServingError, match="SNAPSHOT_INTEGRITY_FAILED"):
        read_snapshot(root)


@pytest.mark.parametrize("mutation", ["private_field", "denied_rights", "future_chart"])
def test_snapshot_rejects_resigned_invalid_rows(fixture_store, tmp_path, mutation):
    from hashlib import sha256
    pin = publish(fixture_store, 1, f"resigned-{mutation}")
    root = tmp_path / "private-bundle"
    build_snapshot(fixture_store, root, pin)
    run = root / pin.scan_run_id
    manifest_file = run / "manifest.json"
    manifest = json.loads(manifest_file.read_text())
    for entry in manifest["files"]:
        file = run / entry["path"]
        value = json.loads(file.read_text())
        row = value[0] if isinstance(value, list) else value
        if mutation == "private_field":
            row["private_ai_context"] = "must not enter cache"
        elif mutation == "denied_rights":
            row["rights_mode"] = "UNKNOWN"
        else:
            row["chart"][0]["session_date"] = "2026-01-05"
        raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        file.write_bytes(raw)
        entry["sha256"] = sha256(raw).hexdigest()
        entry["size"] = len(raw)
    raw = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    manifest_file.write_bytes(raw)
    (root / "active.json").write_text(json.dumps({"schema_version": "P05_SNAPSHOT_POINTER_V1",
        "scan_run_id": pin.scan_run_id, "manifest_sha256": sha256(raw).hexdigest()}))
    with pytest.raises(ServingError, match="SNAPSHOT_INTEGRITY_FAILED"):
        read_snapshot(root)


@pytest.mark.parametrize("size", [0, 601])
def test_snapshot_complete_zero_and_above_500(fixture_store, tmp_path, size):
    pin = publish(fixture_store, size, f"snapshot-size-{size}")
    root = tmp_path / "private-bundle"
    build_snapshot(fixture_store, root, pin)
    manifest, rows = read_snapshot(root)
    assert manifest["eligible_count"] == len(rows) == size


def test_http_and_static_wire_metadata_and_items_match(fixture_store, tmp_path, monkeypatch):
    pin = publish(fixture_store, 2, "wire-parity")
    root = tmp_path / "private-bundle"
    build_snapshot(fixture_store, root, pin)
    manifest, rows = read_snapshot(root)
    client = ops_client(app, tmp_path, monkeypatch)
    api = client.get("/api/v2/serving/leaderboard").json()
    assert api["published_at"] == manifest["published_at"]
    assert sorted(api["data"]["items"], key=lambda item: item["listing_id"]) == rows
    listing = rows[0]["listing_id"]
    stock = client.get(f"/api/v2/serving/stocks/{listing}", params={
        "scan_run_id": pin.scan_run_id, "manifest_sha256": pin.manifest_digest}).json()
    assert stock["published_at"] == manifest["published_at"]
    assert stock["data"] == next(item for item in rows if item["listing_id"] == listing)


def test_manifest_corruption_and_naive_time_fail_closed(fixture_store):
    pin = publish(fixture_store, 1, "corrupt")
    assert status(fixture_store)["mode"] == "LIVE"
    with fixture_store.engine.begin() as conn:
        conn.execute(text("UPDATE tr_scan_run SET finished_at='2026-01-02T10:00:00' WHERE scan_run_id=:run"), {"run": pin.scan_run_id})
    with pytest.raises(ServingError, match="GENERATION_INTEGRITY_FAILED"):
        leaderboard(fixture_store, Query())
    assert status(fixture_store)["mode"] == "PARTIAL"
    (fixture_store.private_root / pin.scan_run_id / "manifest.json").write_text("corrupt")
    with pytest.raises(ServingError, match="GENERATION_INTEGRITY_FAILED"):
        leaderboard(fixture_store, Query())


def test_future_chart_vintage_fails_serving_even_if_p03_payload_valid(fixture_store):
    publish(fixture_store, 1, "future-chart", chart_session="2026-01-05")
    with pytest.raises(ServingError, match="INVALID_CHART_CHRONOLOGY"):
        leaderboard(fixture_store, Query())
    assert status(fixture_store)["mode"] == "PARTIAL"


def test_bad_cursor_and_invalid_query_fail_closed(fixture_store):
    publish(fixture_store, 2, "bad-cursor")
    with pytest.raises(ServingError, match="INVALID_CURSOR"):
        leaderboard(fixture_store, Query(), cursor="!!!")
    with pytest.raises(ServingError, match="INVALID_LIMIT"):
        leaderboard(fixture_store, Query(), limit=0)
    with pytest.raises(ValueError, match="nonfinite"):
        Query(min_price=float("nan"))


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
