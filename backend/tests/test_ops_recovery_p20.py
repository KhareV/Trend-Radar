"""P20 fixture recovery drills against real store names and schema objects."""

from __future__ import annotations

import json
import multiprocessing as mp
import os
from pathlib import Path
import sqlite3
import time
import shutil

import pytest
import app.ops.recovery as recovery_module

from app.ops.config import initialize_fixture
from app.ops.recovery import RecoveryManager, STORE_PATHS
from app.ops.recovery_contracts import RecoveryError
from app.ai.store import AssistantStore
from app.monitoring.store import TABLES as MONITOR_TABLES
from app.research.lab.registry import LabStore
from app.research.candidates.monitor import OpsStore
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from datetime import datetime, timezone
from app.serving.snapshot import build_snapshot, read_snapshot
from tests.p20_world import make_world
from tests.test_serving_p05 import publish


@pytest.fixture
def setup(tmp_path: Path, monkeypatch):
    root, backups, authority = (tmp_path / name for name in ("workspace", "backups", "authority"))
    initialize_fixture(root)
    backups.mkdir(mode=0o700)
    authority.mkdir(mode=0o700)
    for name in STORE_PATHS:
        monkeypatch.delenv(name, raising=False)
    paths = {"SQLITE_DB_PATH": root / "market.sqlite",
             "TR_SERVING_DB_PATH": root / "serving.sqlite",
             "TR_SERVING_PRIVATE_ROOT": root / "private-snapshots",
             "TR_MONITOR_DB_PATH": root / "monitor.sqlite",
             "TR_LAB_DB_PATH": root / "lab.sqlite",
             "TR_CANDIDATE_OPS_DB_PATH": root / "candidate.sqlite",
             "TR_ASSISTANT_DB_PATH": root / "assistant.sqlite"}
    for name, path in paths.items():
        monkeypatch.setenv(name, str(path))
    with sqlite3.connect(paths["SQLITE_DB_PATH"]) as db:
        db.execute("CREATE TABLE source_rights (source TEXT PRIMARY KEY, granted INTEGER)")
        db.execute("INSERT INTO source_rights VALUES ('fixture', 1)")
        db.execute("CREATE TABLE generation (id INTEGER PRIMARY KEY, label TEXT)")
        db.execute("INSERT INTO generation VALUES (1, 'old')")
    with sqlite3.connect(paths["TR_SERVING_DB_PATH"]) as db:
        db.execute("CREATE TABLE generation (id INTEGER PRIMARY KEY, label TEXT)")
        db.execute("INSERT INTO generation VALUES (1, 'old')")
    with sqlite3.connect(paths["TR_MONITOR_DB_PATH"]) as db:
        for sql in MONITOR_TABLES.values():
            db.execute(sql)
        db.execute("INSERT INTO tr_monitor_workspace VALUES ('fixture', '2026-11-05T00:00:00Z')")
        db.execute("INSERT INTO tr_monitor_consent VALUES ('fixture', 'EMAIL', 'GRANTED', NULL, 'v1', NULL, '2026-11-05T00:00:00Z')")
    AssistantStore(paths["TR_ASSISTANT_DB_PATH"]).upgrade()
    with sqlite3.connect(paths["TR_ASSISTANT_DB_PATH"]) as db:
        db.execute("INSERT INTO tr_assistant_session (session_id, plan_id, plan_hash, plan_json, mode, retain, ai_consented, workspace_consented, context_cutoff, created_at, expires_at) VALUES ('s1','p1','h','{}','MOCK',1,1,1,'2026-11-05T00:00:00Z','2026-11-05T00:00:00Z','2026-12-05T00:00:00Z')")
    paths["TR_SERVING_PRIVATE_ROOT"].mkdir()
    (paths["TR_SERVING_PRIVATE_ROOT"] / "snapshot.json").write_text('{"id":1}')
    mgr = RecoveryManager(root, backups, authority)
    head = mgr.attest_current_governance()
    return mgr, paths, head


def _read(db: Path, sql: str):
    with sqlite3.connect(db) as conn:
        return conn.execute(sql).fetchone()[0]


def _write(db: Path, sql: str):
    with sqlite3.connect(db) as conn:
        conn.execute(sql)


def test_verified_restore_new_inactive_epoch_and_wal_snapshot(setup):
    mgr, paths, head = setup
    with sqlite3.connect(paths["TR_SERVING_DB_PATH"]) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("INSERT INTO generation VALUES (2, 'wal')")
    receipt = mgr.create_backup(quiesced=True)
    assert receipt["authority_head"] == head
    assert receipt["bytes"] > 0
    assert mgr.verify_backup(receipt["backup_id"])["integrity"] == "PASS"
    paths["TR_SERVING_DB_PATH"].unlink()
    (paths["TR_SERVING_PRIVATE_ROOT"] / "snapshot.json").unlink()
    paths["TR_SERVING_PRIVATE_ROOT"].rmdir()
    restored = mgr.restore_to_epoch(receipt["backup_id"], expected_authority_head=head, quiesced=True)
    epoch = Path(restored["epoch_path"])
    assert restored["inactive"] is True
    assert _read(epoch / "TR_SERVING_DB_PATH", "SELECT count(*) FROM generation") == 2
    assert (epoch / "TR_SERVING_PRIVATE_ROOT" / "snapshot.json").read_text() == '{"id":1}'
    assert not paths["TR_SERVING_DB_PATH"].exists()


@pytest.mark.parametrize("tamper", ["checksum", "extra", "symlink", "traversal", "schema"])
def test_tampered_backup_rejected_without_epoch(setup, tamper):
    mgr, paths, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    base = mgr.backups / backup_id
    if tamper == "checksum":
        (base / "payload" / "TR_SERVING_PRIVATE_ROOT" / "snapshot.json").write_text("corrupt")
    elif tamper == "extra":
        (base / "payload" / "extra").write_text("unsafe")
    elif tamper == "symlink":
        p = base / "payload" / "TR_SERVING_PRIVATE_ROOT" / "snapshot.json"
        p.unlink()
        p.symlink_to(paths["SQLITE_DB_PATH"])
    else:
        path = base / "manifest.json"
        record = json.loads(path.read_text())
        if tamper == "traversal":
            record["members"][0]["path"] = "../outside"
        else:
            record["schema_version"] = "P20_BACKUP_V99"
        path.write_text(json.dumps(record))
    with pytest.raises(RecoveryError):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    assert not list(mgr.backups.glob("restore-*"))


def test_post_backup_rights_consent_session_deletion_and_test_kill_preserved(setup):
    mgr, paths, old_head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    _write(paths["SQLITE_DB_PATH"], "UPDATE source_rights SET granted=0")
    _write(paths["TR_MONITOR_DB_PATH"], "UPDATE tr_monitor_consent SET state='WITHDRAWN'")
    _write(paths["TR_ASSISTANT_DB_PATH"], "DELETE FROM tr_assistant_session")
    lab = LabStore(create_engine(f"sqlite:///{paths['TR_LAB_DB_PATH']}", poolclass=NullPool))
    lab.upgrade()
    candidate = OpsStore(create_engine(f"sqlite:///{paths['TR_CANDIDATE_OPS_DB_PATH']}", poolclass=NullPool),
                         lambda: datetime(2026, 11, 5, tzinfo=timezone.utc),
                         paths["TR_CANDIDATE_OPS_DB_PATH"].with_suffix(".checkpoint.json"))
    candidate.upgrade()
    candidate.append("model_fixture", "KILL", "kill1", {})
    new_head = mgr.attest_current_governance()
    with pytest.raises(RecoveryError, match="stale head"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=old_head, quiesced=True)
    restored = mgr.restore_to_epoch(backup_id, expected_authority_head=new_head, quiesced=True)
    epoch = Path(restored["epoch_path"])
    assert _read(epoch / "SQLITE_DB_PATH", "SELECT granted FROM source_rights") == 0
    assert _read(epoch / "TR_MONITOR_DB_PATH", "SELECT state FROM tr_monitor_consent") == "WITHDRAWN"
    assert _read(epoch / "TR_ASSISTANT_DB_PATH", "SELECT count(*) FROM tr_assistant_session") == 0
    assert _read(epoch / "TR_LAB_DB_PATH", "SELECT active FROM tr_lab_state ORDER BY seq DESC LIMIT 1") == 1
    assert _read(epoch / "TR_CANDIDATE_OPS_DB_PATH", "SELECT kind FROM tr_cand_event") == "KILL"
    assert set(restored["preserved_current_components"]) >= {"SQLITE_DB_PATH", "TR_MONITOR_DB_PATH", "TR_ASSISTANT_DB_PATH", "TR_LAB_DB_PATH", "TR_CANDIDATE_OPS_DB_PATH"}


def test_newer_serving_generation_and_snapshot_preserved_together(setup):
    mgr, paths, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    _write(paths["TR_SERVING_DB_PATH"], "INSERT INTO generation VALUES (2, 'new')")
    (paths["TR_SERVING_PRIVATE_ROOT"] / "snapshot.json").write_text('{"id":2}')
    restored = mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    epoch = Path(restored["epoch_path"])
    assert _read(epoch / "TR_SERVING_DB_PATH", "SELECT max(id) FROM generation") == 2
    assert (epoch / "TR_SERVING_PRIVATE_ROOT" / "snapshot.json").read_text() == '{"id":2}'
    assert {"TR_SERVING_DB_PATH", "TR_SERVING_PRIVATE_ROOT"} <= set(restored["preserved_current_components"])


def test_mixed_serving_state_rejected(setup):
    mgr, paths, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    paths["TR_SERVING_DB_PATH"].unlink()
    with pytest.raises(RecoveryError, match="mixed serving components"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)


def test_unattested_change_missing_authority_and_rollback_fail_closed(setup):
    mgr, paths, head = setup
    old_authority = (mgr.authority / "latest.json").read_bytes()
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    _write(paths["SQLITE_DB_PATH"], "UPDATE source_rights SET granted=0")
    with pytest.raises(RecoveryError, match="current governance"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    new_head = mgr.attest_current_governance()
    (mgr.authority / "latest.json").write_bytes(old_authority)
    with pytest.raises(RecoveryError, match="stale head"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=new_head, quiesced=True)
    (mgr.authority / "latest.json").unlink()
    with pytest.raises(RecoveryError):
        mgr.restore_to_epoch(backup_id, expected_authority_head=new_head, quiesced=True)


def test_restore_requires_quiescence_and_reconcile_interruption(setup):
    mgr, _, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    with pytest.raises(RecoveryError, match="maintenance fence"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head)
    (mgr.backups / ".partial-deadbeef").mkdir()
    (mgr.backups / ".restore-partial-deadbeef").mkdir()
    assert mgr.reconcile() == 2
    assert (mgr.backups / backup_id).is_dir()


def test_online_per_component_backup_cannot_be_cross_store_restored(setup):
    mgr, _, head = setup
    backup_id = mgr.create_backup()["backup_id"]
    with pytest.raises(RecoveryError, match="cross-store quiescence"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)


def test_interrupted_restore_keeps_last_good_and_cleans_stage(setup, monkeypatch):
    mgr, _, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    original = recovery_module._sqlite_copy

    def fail_after_first(source, dest):
        original(source, dest)
        raise OSError("synthetic interruption")

    monkeypatch.setattr(recovery_module, "_sqlite_copy", fail_after_first)
    with pytest.raises(OSError, match="synthetic interruption"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    assert (mgr.backups / backup_id / "manifest.json").exists()
    assert not list(mgr.backups.glob("restore-*"))
    assert not list(mgr.backups.glob(".restore-partial-*"))


def test_interrupted_backup_keeps_previous_generation(setup, monkeypatch):
    mgr, _, _ = setup
    first = mgr.create_backup(quiesced=True)["backup_id"]
    original = recovery_module._sqlite_copy

    def fail_during_capture(source, dest):
        original(source, dest)
        raise OSError("synthetic backup interruption")

    monkeypatch.setattr(recovery_module, "_sqlite_copy", fail_during_capture)
    with pytest.raises(OSError, match="synthetic backup interruption"):
        mgr.create_backup(quiesced=True)
    assert (mgr.backups / first / "manifest.json").exists()
    assert not list(mgr.backups.glob(".partial-*"))


def test_signed_unsafe_member_path_still_rejected(setup):
    mgr, _, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    path = mgr.backups / backup_id / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["members"][0]["path"] = "../outside"
    manifest.pop("signature")
    manifest.pop("digest")
    manifest["digest"] = recovery_module._sha(recovery_module._canonical(manifest))
    manifest["signature"] = mgr._signature(manifest)
    path.write_text(json.dumps(manifest))
    with pytest.raises(RecoveryError, match="unsafe member path"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)


def test_revocation_during_restore_aborts_before_epoch_publish(setup, monkeypatch):
    mgr, paths, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    mutated = False

    def hooked(original):
        def mutate_mid_restore(source, dest):
            nonlocal mutated
            original(source, dest)
            if not mutated and dest.name == "TR_SERVING_DB_PATH":
                mutated = True
                _write(paths["SQLITE_DB_PATH"], "UPDATE source_rights SET granted=0")
        return mutate_mid_restore

    # Backup-sourced SQLite is staged by a byte-exact copy; live-preserved SQLite by the backup API.
    monkeypatch.setattr(recovery_module, "_sqlite_copy", hooked(recovery_module._sqlite_copy))
    monkeypatch.setattr(recovery_module, "_copy_regular", hooked(recovery_module._copy_regular))
    with pytest.raises(RecoveryError, match="governance changed"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    assert not list(mgr.backups.glob("restore-*"))


def test_corrupt_native_registry_checkpoint_refuses_backup(setup):
    mgr, paths, _ = setup
    lab = LabStore(create_engine(f"sqlite:///{paths['TR_LAB_DB_PATH']}", poolclass=NullPool))
    lab.upgrade()
    checkpoint = Path(str(paths["TR_LAB_DB_PATH"]) + ".checkpoint.json")
    checkpoint.write_text('{"version":1,"tables":{}}')
    with pytest.raises(RecoveryError, match="registry history/checkpoint"):
        mgr.attest_current_governance()


@pytest.mark.parametrize("retain_other_model", [False, True])
def test_wholly_deleted_model_kill_cannot_be_reattested(setup, retain_other_model):
    mgr, paths, _ = setup
    database = paths["TR_CANDIDATE_OPS_DB_PATH"]
    checkpoint = database.with_suffix(".checkpoint.json")
    store = OpsStore(create_engine(f"sqlite:///{database}", poolclass=NullPool),
                     lambda: datetime(2026, 11, 5, tzinfo=timezone.utc), checkpoint)
    store.upgrade()
    if retain_other_model:
        store.append("model_other", "KILL", "other-kill", {})
    old = database.parent / "pre-kill.sqlite"
    with sqlite3.connect(database) as live, sqlite3.connect(old) as saved:
        live.backup(saved)
    store.append("model_fixture", "KILL", "kill-withdrawal", {})
    shutil.copyfile(old, database)  # DB-only stale restore; checkpoint stays new
    with pytest.raises(RecoveryError, match="registry history/checkpoint"):
        mgr.attest_current_governance()


def test_native_consumed_test_window_survives_stale_backup_restore(setup):
    from tests.test_lab_registry_recovery_p16 import _selected
    mgr, paths, _ = setup
    lab = LabStore(create_engine(f"sqlite:///{paths['TR_LAB_DB_PATH']}", poolclass=NullPool))
    lab.upgrade()
    experiment = _selected(lab)
    mgr.attest_current_governance()
    backup = mgr.create_backup(quiesced=True)
    assert lab.reserve_test(experiment)
    lab.append(experiment, "TEST", "test", {"status":"FAILED"})
    current_head = mgr.attest_current_governance()
    result = mgr.restore_to_epoch(backup["backup_id"], expected_authority_head=current_head, quiesced=True)
    restored = LabStore(create_engine(f"sqlite:///{Path(result['epoch_path']) / 'TR_LAB_DB_PATH'}", poolclass=NullPool))
    assert restored.records(experiment, "TEST_STARTED") and restored.records(experiment, "TEST")
    from app.research.lab.contracts import LabError
    with pytest.raises(LabError, match="REGISTRY_ORDER_VIOLATION"):
        restored.reserve_test(experiment)


def test_exclusive_sqlite_lock_has_total_backup_deadline(setup, monkeypatch):
    mgr, paths, _ = setup
    previous = mgr.create_backup(quiesced=True)["backup_id"]
    monkeypatch.setattr(recovery_module, "SQLITE_COPY_DEADLINE_SECONDS", .05)
    with sqlite3.connect(paths["SQLITE_DB_PATH"]) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        started = time.monotonic()
        with pytest.raises(RecoveryError, match="deadline"):
            mgr.create_backup(quiesced=True)
        assert time.monotonic() - started < 2
        lock.rollback()
    assert mgr.verify_backup(previous)["integrity"] == "PASS"


def test_percent_encoded_sqlite_paths_open_literal_file_not_uri_escape(tmp_path):
    root = tmp_path / "workspace"
    escaped = root / "%2e%2e" / "outside.sqlite"
    escaped.parent.mkdir(parents=True)
    outside = tmp_path / "outside.sqlite"
    for path, label in ((escaped, "inside"), (outside, "outside")):
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE marker (value TEXT)")
            conn.execute("INSERT INTO marker VALUES (?)", (label,))
    copied = tmp_path / "copied.sqlite"
    recovery_module._sqlite_copy(escaped, copied)
    assert _read(copied, "SELECT value FROM marker") == "inside"


def test_configured_blob_tree_cannot_back_up_fixture_bearer_secret(setup, monkeypatch):
    manager, _, _ = setup
    monkeypatch.setenv("TR_CONTEXT_BLOB_ROOT", str(manager.workspace / ".ops"))
    with pytest.raises(RecoveryError, match="operational secrets"):
        manager.create_backup(quiesced=True)


def _writer(path: str, started: mp.Event, stop: mp.Event):
    with sqlite3.connect(path, timeout=5) as db:
        db.execute("PRAGMA journal_mode=WAL")
        started.set()
        n = 2
        while not stop.is_set():
            db.execute("INSERT INTO generation VALUES (?, 'concurrent')", (n,))
            db.commit()
            n += 1
            time.sleep(0.003)


def test_concurrent_sqlite_writer_never_torn_backup(setup):
    mgr, paths, _ = setup
    # Only the serving database writes; governance authority remains current.
    started, stop = mp.Event(), mp.Event()
    proc = mp.Process(target=_writer, args=(str(paths["TR_SERVING_DB_PATH"]), started, stop))
    proc.start()
    try:
        assert started.wait(5)
        backup_id = mgr.create_backup()["backup_id"]
        copied = mgr.backups / backup_id / "payload" / "TR_SERVING_DB_PATH"
        with sqlite3.connect(copied) as db:
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert db.execute("SELECT count(*) FROM generation").fetchone()[0] >= 1
    finally:
        stop.set()
        proc.join(5)
        if proc.is_alive():
            proc.kill()


def test_actual_p05_export_restores_same_pin_with_private_artifacts(tmp_path, monkeypatch):
    root = tmp_path / "actual"
    world = make_world(root, monkeypatch)
    backups, authority = tmp_path / "backups", tmp_path / "authority"
    backups.mkdir(mode=0o700)
    authority.mkdir(mode=0o700)
    mgr = RecoveryManager(root, backups, authority)
    head = mgr.attest_current_governance()
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    report = mgr.verify_backup(backup_id)
    assert report["integrity"] == "PASS"
    assert any(member["path"].startswith("TR_OPS_SNAPSHOT_ROOT/") for member in
               json.loads((backups / backup_id / "manifest.json").read_text())["members"])
    db = Path(os.environ["TR_SERVING_DB_PATH"])
    artifacts = Path(os.environ["TR_SERVING_PRIVATE_ROOT"])
    db.unlink()
    shutil.rmtree(artifacts)
    shutil.rmtree(world.snapshot)
    result = mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    epoch = Path(result["epoch_path"])
    restored_pin = recovery_module._validate_p05_group(epoch / "TR_SERVING_DB_PATH",
                                                        epoch / "TR_SERVING_PRIVATE_ROOT",
                                                        epoch / "TR_OPS_SNAPSHOT_ROOT")
    original_manifest = json.loads((backups / backup_id / "payload" / "TR_OPS_SNAPSHOT_ROOT" / "active.json").read_text())
    assert restored_pin[0] == original_manifest["scan_run_id"]
    assert result["inactive"] is True
    assert not db.exists() and not world.snapshot.exists()


def test_p03_rights_denial_is_retained_independently_after_entire_serving_group_loss(tmp_path, monkeypatch):
    root = tmp_path / "actual"
    world = make_world(root, monkeypatch)
    backups, authority = tmp_path / "backups", tmp_path / "authority"
    backups.mkdir(mode=0o700); authority.mkdir(mode=0o700)
    mgr = RecoveryManager(root, backups, authority)
    old_head = mgr.attest_current_governance()
    backup = mgr.create_backup(quiesced=True)
    database = Path(os.environ["TR_SERVING_DB_PATH"])
    with sqlite3.connect(database) as conn:
        conn.execute("UPDATE tr_scan_artifact SET rights_class='UNKNOWN'")
    assert world.client.get("/api/v2/serving/leaderboard").status_code == 403
    current_head = mgr.attest_current_governance()
    assert current_head != old_head
    database.unlink()
    shutil.rmtree(Path(os.environ["TR_SERVING_PRIVATE_ROOT"]))
    shutil.rmtree(world.snapshot)
    with pytest.raises(RecoveryError, match="backup serving rights differ from current authority"):
        mgr.restore_to_epoch(backup["backup_id"], expected_authority_head=current_head, quiesced=True)
    with pytest.raises(RecoveryError, match="cannot attest missing serving rights"):
        mgr.attest_current_governance()
    assert mgr._authority_record()["head"] == current_head
    assert not list(backups.glob("restore-*"))


def test_actual_p05_mixed_pin_rejected_then_newer_triple_preserved(tmp_path, monkeypatch):
    root = tmp_path / "actual"
    world = make_world(root, monkeypatch)
    backups, authority = tmp_path / "backups", tmp_path / "authority"
    backups.mkdir(mode=0o700)
    authority.mkdir(mode=0o700)
    mgr = RecoveryManager(root, backups, authority)
    head = mgr.attest_current_governance()
    old_backup = mgr.create_backup(quiesced=True)["backup_id"]
    old_run = read_snapshot(world.snapshot)[0]["scan_run_id"]
    new_pin = publish(world.generations, 3, "p20-recovery-new")
    assert new_pin.scan_run_id != old_run
    with pytest.raises(RecoveryError, match="P05 export and P03 active pin differ"):
        mgr.create_backup(quiesced=True)
    build_snapshot(world.generations, world.snapshot)
    head = mgr.attest_current_governance()
    new_backup = mgr.create_backup(quiesced=True)["backup_id"]
    assert mgr.verify_backup(new_backup)["integrity"] == "PASS"
    # A signed, checksummed backup can still be semantically mixed. Move only
    # the export pointer back to the old, still-present run and re-sign it.
    active = backups / new_backup / "payload" / "TR_OPS_SNAPSHOT_ROOT" / "active.json"
    active.write_bytes((backups / old_backup / "payload" / "TR_OPS_SNAPSHOT_ROOT" / "active.json").read_bytes())
    manifest_path = backups / new_backup / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    for member in manifest["members"]:
        if member["path"] == "TR_OPS_SNAPSHOT_ROOT/active.json":
            member["sha256"], member["size"] = recovery_module._file_digest(active)
    manifest.pop("signature")
    manifest.pop("digest")
    manifest["digest"] = recovery_module._sha(recovery_module._canonical(manifest))
    manifest["signature"] = mgr._signature(manifest)
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(RecoveryError, match="P05 export and P03 active pin differ"):
        mgr.verify_backup(new_backup)
    result = mgr.restore_to_epoch(old_backup, expected_authority_head=head, quiesced=True)
    epoch = Path(result["epoch_path"])
    assert recovery_module._validate_p05_group(epoch / "TR_SERVING_DB_PATH", epoch / "TR_SERVING_PRIVATE_ROOT",
                                                epoch / "TR_OPS_SNAPSHOT_ROOT")[0] == new_pin.scan_run_id
    assert {"TR_SERVING_DB_PATH", "TR_SERVING_PRIVATE_ROOT", "TR_OPS_SNAPSHOT_ROOT"} <= set(result["preserved_current_components"])
