"""P03 fixture-only publication and rollback checks; no provider is contacted."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from threading import Barrier, Event

import pytest
from sqlalchemy import create_engine, event, text
from fastapi.testclient import TestClient

from app import database
from app.main import app

from app.scans.generations import GenerationError, GenerationStore


@pytest.fixture
def store(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'fixture.sqlite'}", connect_args={"timeout": 5})
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE legacy_row (id INTEGER PRIMARY KEY, value TEXT)"))
        conn.execute(text("INSERT INTO legacy_row VALUES (1, 'untouched')"))
    result = GenerationStore(engine, tmp_path / "private")
    result.upgrade()
    yield result
    with engine.connect() as conn:
        assert conn.execute(text("SELECT value FROM legacy_row WHERE id=1")).scalar() == "untouched"
    engine.dispose()


def prepare(store, n, key, *, bad=None):
    expected = tuple(f"NSE:{i:04d}" for i in range(n))
    run = store.create_run(idempotency_key=key, owner_id="fixture-owner",
        universe_revision_id="fixture-r1", session_date=date(2026, 1, 2),
        expected_listings=expected, provider_vintages={}, method_version="legacy_v1")
    store.transition(run, "fixture-owner", "INGESTING")
    store.transition(run, "fixture-owner", "CALCULATING")
    for i, listing in enumerate(expected):
        disposition = bad if i == n - 1 and bad else "VALID"
        store.record_member(run, "fixture-owner", listing, disposition, "FIXTURE")
        store.record_factor(run, "fixture-owner", listing, "momentum", "MISSING" if i == 0 else "VALID")
    store.transition(run, "fixture-owner", "STAGING")
    for listing in expected[:n - 1] if bad else expected:
        store.stage_payload(run, "fixture-owner", listing,
            {"listing_id": listing, "rights_mode": "SYNTHETIC_ONLY", "score": 1})
    store.stage_artifact(run, "fixture-owner", "snapshot.json", b'{"fixture":true}')
    return run


@pytest.mark.parametrize("size", [0, 1, 504, 600, 601])
def test_complete_accounting_and_atomic_pointer(store, size):
    run = prepare(store, size, f"size-{size}")
    manifest = store.validate(run, "fixture-owner")
    assert manifest["expected_count"] == manifest["accounted_count"] == size
    assert manifest["payload_count"] == size
    assert manifest["published_at"] is None  # fixed before pointer swap; actual time lives on pointer
    assert manifest["factor_coverage"].get("momentum", {}).get("MISSING", 0) == (1 if size else 0)
    pin = store.publish(run, "fixture-owner", expected_pointer_version=0)
    read = store.read_pinned(pin)
    assert read["scan_run_id"] == run and len(read["items"]) == size
    assert store.pin() == pin
    assert store.status()["active"]["published_at"].endswith("+00:00")
    receipt = store.publication_receipt(run)
    assert receipt["published_at"] >= store.status()["active"]["published_at"]
    assert receipt["manifest_digest"] == pin.manifest_digest
    assert receipt["pointer_version"] == pin.pointer_version


def test_publication_receipt_is_atomic_append_only_and_survives_later_pointer_swaps(store):
    historical = datetime(2026, 1, 2, 11, 0, tzinfo=timezone.utc)
    store.clock = lambda: historical
    first = prepare(store, 1, "receipt-first")
    store.validate(first, "fixture-owner")
    first_pin = store.publish(first, "fixture-owner", expected_pointer_version=0)
    first_receipt = store.publication_receipt(first)
    assert first_receipt["published_at"] == historical.isoformat()
    assert first_receipt["manifest"]["session_date"] == "2026-01-02"
    second = prepare(store, 1, "receipt-second")
    store.validate(second, "fixture-owner")
    store.clock = lambda: datetime(2026, 1, 3, 10, 0, tzinfo=timezone.utc)
    store.publish(second, "fixture-owner", expected_pointer_version=first_pin.pointer_version)
    assert store.publication_receipt(first) == first_receipt
    for sql in (
        "UPDATE tr_generation_publication SET published_at='2030-01-01T00:00:00+00:00'",
        "DELETE FROM tr_generation_publication",
        "INSERT OR REPLACE INTO tr_generation_publication (scan_run_id,pointer_version,manifest_digest,published_at,receipt_sha256) SELECT scan_run_id,pointer_version,manifest_digest,published_at,receipt_sha256 FROM tr_generation_publication",
    ):
        with pytest.raises(Exception, match="append-only|already exists"):
            with store.engine.begin() as conn:
                conn.exec_driver_sql(sql)


def test_publication_cannot_predate_run_creation_or_session(store):
    store.clock = lambda: datetime(2026, 1, 2, 11, 0, tzinfo=timezone.utc)
    run = prepare(store, 1, "reject-backdate")
    store.validate(run, "fixture-owner")
    store.clock = lambda: datetime(2026, 1, 1, 11, 0, tzinfo=timezone.utc)
    with pytest.raises(GenerationError, match="precedes run creation"):
        store.publish(run, "fixture-owner", expected_pointer_version=0)
    assert store.pin().scan_run_id is None
    with pytest.raises(GenerationError, match="evidence unavailable"):
        store.publication_receipt(run)


def test_publication_attestation_uses_time_after_pointer_commit(store):
    from datetime import timedelta
    early = datetime(2026, 1, 2, 11, 0, tzinfo=timezone.utc)
    now = [early]
    store.clock = lambda: now[0]
    run = prepare(store, 1, "post-commit-time")
    store.validate(run, "fixture-owner")
    def advance_clock(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE tr_active_generation"):
            now[0] = early + timedelta(minutes=5)
    event.listen(store.engine, "before_cursor_execute", advance_clock)
    try:
        pin = store.publish(run, "fixture-owner", expected_pointer_version=0)
    finally:
        event.remove(store.engine, "before_cursor_execute", advance_clock)
    receipt = store.publication_evidence(pin)
    assert receipt["published_at"] == now[0].isoformat()
    assert receipt["published_at"] > store.status()["active"]["published_at"]


def test_interrupted_post_commit_attestation_recovers_only_at_recovery_time(store):
    from datetime import timedelta
    early = datetime(2026, 1, 2, 11, 0, tzinfo=timezone.utc)
    now = [early]
    store.clock = lambda: now[0]
    run = prepare(store, 1, "interrupted-attestation")
    store.validate(run, "fixture-owner")
    finalize = store.finalize_publication
    store.finalize_publication = lambda _: (_ for _ in ()).throw(RuntimeError("power cut"))
    with pytest.raises(RuntimeError, match="power cut"):
        store.publish(run, "fixture-owner", expected_pointer_version=0)
    store.finalize_publication = finalize
    pin = store.pin()
    assert pin.scan_run_id == run
    with pytest.raises(GenerationError, match="evidence unavailable"):
        store.publication_evidence(pin)
    now[0] = early + timedelta(days=1)
    receipt = store.finalize_publication(run)
    assert receipt["published_at"] == now[0].isoformat()
    assert store.publication_evidence(pin)["published_at"] == now[0].isoformat()
    assert store.finalize_publication(run)["published_at"] == now[0].isoformat()


def test_publication_intent_cannot_be_replaced_or_legacy_run_backfilled(store):
    run = prepare(store, 1, "intent-immutable")
    store.validate(run, "fixture-owner")
    store.publish(run, "fixture-owner", expected_pointer_version=0)
    with pytest.raises(Exception, match="intent already exists"):
        with store.engine.begin() as conn:
            conn.exec_driver_sql("INSERT OR REPLACE INTO tr_generation_publication_intent SELECT * FROM tr_generation_publication_intent")
    # Simulate a genuinely pre-upgrade PUBLISHED row, with neither an intent
    # nor an attestation. Explicit recovery must not invent its old timestamp.
    with store.engine.begin() as conn:
        for name in ("tr_publication_no_delete", "tr_publication_intent_no_delete"):
            conn.exec_driver_sql(f"DROP TRIGGER {name}")
        conn.exec_driver_sql("DELETE FROM tr_generation_publication WHERE scan_run_id=?", (run,))
        conn.exec_driver_sql("DELETE FROM tr_generation_publication_intent WHERE scan_run_id=?", (run,))
    with pytest.raises(GenerationError, match="no verified committed publication intent"):
        store.finalize_publication(run)


def test_publication_receipt_absent_for_pre_receipt_published_run(store):
    run = prepare(store, 1, "legacy-no-receipt")
    store.validate(run, "fixture-owner")
    pin = store.publish(run, "fixture-owner", expected_pointer_version=0)
    with store.engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER tr_publication_no_update")
        conn.exec_driver_sql("DROP TRIGGER tr_publication_no_delete")
        conn.exec_driver_sql("DROP TRIGGER tr_publication_no_replace")
        conn.exec_driver_sql("DELETE FROM tr_generation_publication WHERE scan_run_id=?", (run,))
    with pytest.raises(GenerationError, match="evidence unavailable"):
        store.publication_receipt(run)


def test_incomplete_run_and_same_date_retry_leave_old_visible(store):
    first = prepare(store, 1, "first")
    store.validate(first, "fixture-owner")
    old = store.publish(first, "fixture-owner", expected_pointer_version=0)
    second = prepare(store, 10, "same-date-retry")
    with store.engine.begin() as conn:
        conn.execute(text("DELETE FROM tr_scan_member WHERE scan_run_id=:run AND listing_id='NSE:0009'"), {"run": second})
    with pytest.raises(GenerationError, match="incomplete"):
        store.validate(second, "fixture-owner")
    assert store.pin() == old
    assert store.read_pinned(old)["items"][0]["listing_id"] == "NSE:0000"


def test_failed_source_and_rights_denied(store):
    run = prepare(store, 1, "bad-source", bad="PROVIDER_ERROR")
    with pytest.raises(GenerationError, match="policy"):
        store.validate(run, "fixture-owner")
    assert store.pin().scan_run_id is None
    other = store.create_run(idempotency_key="rights", owner_id="fixture-owner",
        universe_revision_id="fixture-r1", session_date=date(2026, 1, 2),
        expected_listings=("NSE:X",), provider_vintages={})
    store.transition(other, "fixture-owner", "INGESTING")
    store.transition(other, "fixture-owner", "CALCULATING")
    store.transition(other, "fixture-owner", "STAGING")
    with pytest.raises(GenerationError, match="rights"):
        store.stage_payload(other, "fixture-owner", "NSE:X", {"listing_id": "NSE:X", "rights_mode": "UNKNOWN"})
    with pytest.raises(GenerationError, match="rights"):
        store.stage_artifact(other, "fixture-owner", "x", b"x", rights_class="UNKNOWN")


def test_corrupt_or_missing_artifact_cannot_publish(store):
    run = prepare(store, 1, "corrupt")
    store.validate(run, "fixture-owner")
    (store.private_root / run / "snapshot.json").write_bytes(b"tampered")
    with pytest.raises(GenerationError, match="checksum"):
        store.publish(run, "fixture-owner", expected_pointer_version=0)
    assert store.pin().scan_run_id is None


def test_idempotency_illegal_transition_and_restart_recovery(store, tmp_path):
    run = store.create_run(idempotency_key="same", owner_id="fixture-owner",
        universe_revision_id="fixture-r1", session_date=date(2026, 1, 2),
        expected_listings=(), provider_vintages={})
    assert store.create_run(idempotency_key="same", owner_id="fixture-owner",
        universe_revision_id="fixture-r1", session_date=date(2026, 1, 2),
        expected_listings=(), provider_vintages={}) == run
    with pytest.raises(GenerationError, match="different intent"):
        store.create_run(idempotency_key="same", owner_id="fixture-owner",
            universe_revision_id="changed", session_date=date(2026, 1, 2),
            expected_listings=(), provider_vintages={})
    with pytest.raises(GenerationError, match="guarded"):
        store.transition(run, "fixture-owner", "PUBLISHED")
    restarted = GenerationStore(create_engine(store.engine.url), store.private_root)
    assert restarted.recover_interrupted() == 1
    assert restarted.status()["in_progress"] == []
    with pytest.raises(GenerationError, match="illegal"):
        restarted.transition(run, "fixture-owner", "INGESTING")
    restarted.engine.dispose()


def test_concurrent_publishers_cas_and_pinned_reader(store):
    first = prepare(store, 1, "winner-a")
    second = prepare(store, 1, "winner-b")
    store.validate(first, "fixture-owner")
    store.validate(second, "fixture-owner")
    barrier = Barrier(3)
    def publish(run):
        barrier.wait()
        try:
            return store.publish(run, "fixture-owner", expected_pointer_version=0)
        except GenerationError:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(publish, first)
        b = pool.submit(publish, second)
        barrier.wait()
        results = [a.result(), b.result()]
    assert sum(pin is not None for pin in results) == 1
    old = store.pin()
    assert store.read_pinned(old)["scan_run_id"] == old.scan_run_id
    next_run = prepare(store, 1, "winner-c")
    store.validate(next_run, "fixture-owner")
    new = store.publish(next_run, "fixture-owner", expected_pointer_version=old.pointer_version)
    assert store.read_pinned(old)["scan_run_id"] == old.scan_run_id
    assert store.read_pinned(new)["scan_run_id"] == next_run


def test_logical_rollback_blocks_new_writes_and_keeps_evidence(store):
    run = prepare(store, 1, "rollback")
    store.validate(run, "fixture-owner")
    store.publish(run, "fixture-owner", expected_pointer_version=0)
    store.downgrade()
    assert store.read_pinned(store.pin())["status"] == "LEGACY_UNVERIFIED"
    with pytest.raises(GenerationError, match="not explicitly active"):
        store.create_run(idempotency_key="blocked", owner_id="fixture-owner",
            universe_revision_id="fixture-r1", session_date=date(2026, 1, 2),
            expected_listings=(), provider_vintages={})
    with store.engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tr_scan_run")).scalar() == 1
    store.upgrade()
    assert store.pin().scan_run_id is None


def test_api_status_and_legacy_trigger_default_deny(store, tmp_path, monkeypatch):
    database._ensure_schema(store.engine)
    monkeypatch.setattr(database, "_engine", store.engine)
    monkeypatch.delenv("TR_SCAN_FIXTURE_MODE", raising=False)
    monkeypatch.delenv("TR_LEGACY_SCAN_ENABLED", raising=False)
    with ops_client(app, tmp_path, monkeypatch) as client:
        assert client.get("/api/v2/scans/status").json()["mode"] == "UNCONFIGURED"
        assert client.post("/api/scan").status_code == 503
        assert client.get("/api/scan/status").status_code == 200
        monkeypatch.setenv("TR_SCAN_FIXTURE_MODE", "1")
        monkeypatch.setenv("TR_SCAN_PRIVATE_ROOT", str(store.private_root))
        response = client.get("/api/v2/scans/status")
        assert response.status_code == 200
        assert response.json()["mode"] == "SYNTHETIC_ONLY"
        assert response.json()["active"] is None
        monkeypatch.setenv("TR_LEGACY_SCAN_ENABLED", "1")
        monkeypatch.setenv("TR_LEGACY_SCAN_OPERATOR_TOKEN", "fixture-secret")
        assert client.post("/api/scan", headers={"X-Scan-Operator-Token": "wrong"}).status_code == 403
        assert client.post("/api/scan", headers={"X-Scan-Operator-Token": "fixture-secret"}).status_code == 400
    assert {"get"} == set(app.openapi()["paths"]["/api/v2/scans/status"])


def test_validate_cannot_be_bypassed_or_reject_foreign_owner(store):
    run = prepare(store, 1, "guarded")
    with pytest.raises(GenerationError, match="guarded"):
        store.transition(run, "fixture-owner", "VALIDATING")
    with pytest.raises(GenerationError, match="owner"):
        store.validate(run, "foreign-owner")
    with store.engine.connect() as conn:
        assert conn.execute(text("SELECT state FROM tr_scan_run WHERE scan_run_id=:run"), {"run": run}).scalar() == "STAGING"


def test_database_failure_rolls_back_pointer(store):
    run = prepare(store, 1, "db-failure")
    store.validate(run, "fixture-owner")
    with store.engine.begin() as conn:
        conn.execute(text("CREATE TRIGGER reject_pointer BEFORE UPDATE ON tr_active_generation BEGIN SELECT RAISE(ABORT, 'fixture DB error'); END"))
    with pytest.raises(Exception, match="fixture DB error"):
        store.publish(run, "fixture-owner", expected_pointer_version=0)
    assert store.pin().scan_run_id is None


def test_missing_artifact_rejected_and_no_pointer_swap(store):
    run = prepare(store, 1, "missing-file")
    (store.private_root / run / "snapshot.json").unlink()
    with pytest.raises(GenerationError, match="missing"):
        store.validate(run, "fixture-owner")
    assert store.pin().scan_run_id is None


def test_partial_thirty_percent_same_date_retains_last_good(store):
    old_run = prepare(store, 1, "good-session")
    store.validate(old_run, "fixture-owner")
    old = store.publish(old_run, "fixture-owner", expected_pointer_version=0)
    expected = tuple(f"NSE:{i:04d}" for i in range(10))
    run = store.create_run(idempotency_key="partial-session", owner_id="fixture-owner",
        universe_revision_id="fixture-r1", session_date=date(2026, 1, 2),
        expected_listings=expected, provider_vintages={}, parent_run_id=old_run)
    assert run != old_run
    with store.engine.connect() as conn:
        lineage = conn.execute(text("SELECT parent_run_id, attempt_id FROM tr_scan_run WHERE scan_run_id=:run"),
                               {"run": run}).one()
        assert lineage.parent_run_id == old_run and lineage.attempt_id
    store.transition(run, "fixture-owner", "INGESTING")
    store.transition(run, "fixture-owner", "CALCULATING")
    for listing in expected[:3]:
        store.record_member(run, "fixture-owner", listing, "VALID", "FIXTURE")
    store.transition(run, "fixture-owner", "STAGING")
    for listing in expected[:3]:
        store.stage_payload(run, "fixture-owner", listing,
            {"listing_id": listing, "rights_mode": "SYNTHETIC_ONLY"})
    store.stage_artifact(run, "fixture-owner", "snapshot.json", b"{}")
    with pytest.raises(GenerationError, match="incomplete"):
        store.validate(run, "fixture-owner")
    assert store.pin() == old
    assert store.read_pinned(old)["scan_run_id"] == old_run


def test_manifest_corruption_and_artifact_to_pointer_crash(store):
    run = prepare(store, 1, "crash-after-artifact")
    assert store.recover_interrupted() == 1
    assert store.pin().scan_run_id is None
    retry = prepare(store, 1, "retry-after-crash")
    store.validate(retry, "fixture-owner")
    manifest_path = store.private_root / retry / "manifest.json"
    assert json.loads(manifest_path.read_text())["scan_run_id"] == retry
    manifest_path.write_text("tampered")
    with pytest.raises(GenerationError, match="manifest file"):
        store.publish(retry, "fixture-owner", expected_pointer_version=0)
    assert store.pin().scan_run_id is None


def test_reader_pinned_while_pointer_swap_in_flight(store):
    old_run = prepare(store, 1, "reader-old")
    store.validate(old_run, "fixture-owner")
    old_pin = store.publish(old_run, "fixture-owner", expected_pointer_version=0)
    next_run = prepare(store, 1, "reader-next")
    store.validate(next_run, "fixture-owner")
    entered, release = Event(), Event()
    def hold_swap(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE tr_active_generation") and parameters[-1] == old_pin.pointer_version:
            entered.set()
            assert release.wait(5)
    event.listen(store.engine, "before_cursor_execute", hold_swap)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(store.publish, next_run, "fixture-owner",
                                 expected_pointer_version=old_pin.pointer_version)
            assert entered.wait(5)
            assert store.read_pinned(old_pin)["scan_run_id"] == old_run
            release.set()
            new_pin = future.result(timeout=5)
        assert store.read_pinned(new_pin)["scan_run_id"] == next_run
    finally:
        release.set()
        event.remove(store.engine, "before_cursor_execute", hold_swap)


def test_coherent_payload_rewrite_cannot_match_manifest(store):
    run = prepare(store, 1, "payload-tamper")
    store.validate(run, "fixture-owner")
    changed = json.dumps({"listing_id": "NSE:0000", "rights_mode": "SYNTHETIC_ONLY", "score": 99},
                         sort_keys=True, separators=(",", ":"))
    with store.engine.begin() as conn:
        conn.execute(text("UPDATE tr_scan_payload SET payload_json=:data, sha256=:hash WHERE scan_run_id=:run"),
                     {"data": changed, "hash": sha256(changed.encode()).hexdigest(), "run": run})
    with pytest.raises(GenerationError, match="payload hash"):
        store.publish(run, "fixture-owner", expected_pointer_version=0)
    assert store.pin().scan_run_id is None


@pytest.mark.parametrize("start,target", [
    ("CREATED", "STAGING"), ("INGESTING", "CREATED"),
    ("CALCULATING", "INGESTING"), ("STAGING", "CALCULATING"),
    ("VALIDATING", "STAGING"), ("PUBLISHED", "FAILED"),
    ("FAILED", "INGESTING"),
])
def test_illegal_transition_matrix(store, start, target):
    run = store.create_run(idempotency_key=f"matrix-{start}-{target}", owner_id="fixture-owner",
        universe_revision_id="fixture-r1", session_date=date(2026, 1, 2),
        expected_listings=(), provider_vintages={})
    if start in {"INGESTING", "CALCULATING", "STAGING", "VALIDATING", "PUBLISHED"}:
        store.transition(run, "fixture-owner", "INGESTING")
    if start in {"CALCULATING", "STAGING", "VALIDATING", "PUBLISHED"}:
        store.transition(run, "fixture-owner", "CALCULATING")
    if start in {"STAGING", "VALIDATING", "PUBLISHED"}:
        store.transition(run, "fixture-owner", "STAGING")
        store.stage_artifact(run, "fixture-owner", "snapshot.json", b"{}")
    if start in {"VALIDATING", "PUBLISHED"}:
        store.validate(run, "fixture-owner")
    if start == "PUBLISHED":
        store.publish(run, "fixture-owner", expected_pointer_version=0)
    if start == "FAILED":
        store.transition(run, "fixture-owner", "FAILED", reason="FIXTURE")
    with pytest.raises(GenerationError):
        store.transition(run, "fixture-owner", target, reason="FIXTURE")
    with pytest.raises(GenerationError, match="owner"):
        store.transition(run, "foreign-owner", "CANCELLED", reason="FIXTURE")


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
