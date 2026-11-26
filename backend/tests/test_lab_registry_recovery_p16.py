"""Synthetic-only P16 registry anchoring, interruption and process-race attacks."""
from __future__ import annotations

import json
import multiprocessing
import os
import queue as queues
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.research.archive_contracts import digest_json
from app.research.lab.contracts import LabError
from app.research.lab.registry import LabStore, trigger_sql
from tests import p15_world as W, p16_world as P


def _store(path):
    return LabStore(create_engine(f"sqlite:///{path}", poolclass=NullPool))


def _register(store, **over):
    spec = P.lab_spec(**over)
    return store.register(spec_hash=digest_json(spec), family=spec["research_family"], spec=spec, feasibility={"status": "FEASIBLE"})[0]


@pytest.fixture
def lab(tmp_path):
    return P.lab_store(tmp_path, W.Clock(datetime(2026, 3, 5, tzinfo=timezone.utc)))


def _selected(lab):
    eid = _register(lab)
    lab.append_many(eid, [("LOCK", "lock", {}), ("TRIAL", "a", {}), ("SELECTION", "selection", {})])
    return eid


def _mutate(lab, table, operation, sql, params=None):
    trigger = f"tr_p16_{table}_{operation}"
    with lab.engine.begin() as conn:
        conn.execute(text(f'DROP TRIGGER "{trigger}"'))
        conn.execute(text(sql), params or {})
        conn.exec_driver_sql(trigger_sql()[trigger])


def _assert_closed(lab, eid, code="REGISTRY_CHECKPOINT_MISMATCH"):
    for read in (lab.state, lab.require_active, lambda: lab.experiment(eid), lab.experiments,
                 lambda: lab.records(eid), lambda: lab.all_records("TEST"), lambda: lab.family_size("fixture_momentum")):
        with pytest.raises(LabError) as exc:
            read()
        assert exc.value.code == code


def test_terminal_test_deletion_does_not_reopen_consumed_window(lab):
    eid = _selected(lab)
    assert lab.reserve_test(eid)
    lab.append(eid, "TEST", "test", {"status": "COMPLETED"})
    _mutate(lab, "tr_lab_record", "delete", "DELETE FROM tr_lab_record WHERE kind = 'TEST'")
    _assert_closed(lab, eid)
    lab.upgrade()  # guard repair must never reset the trusted anchor
    _assert_closed(lab, eid)
    with pytest.raises(LabError, match="REGISTRY_CHECKPOINT_MISMATCH"):
        lab.recover_checkpoint()
    with pytest.raises(LabError, match="REGISTRY_CHECKPOINT_MISMATCH"):
        lab.reserve_test(eid)


def test_recomputed_valid_suffix_cannot_hide_a_changed_test(lab):
    eid = _selected(lab)
    lab.reserve_test(eid)
    lab.append(eid, "TEST", "test", {"score": 1})
    with lab.engine.connect() as conn:
        prev = conn.execute(text("SELECT chain_hash FROM tr_lab_record WHERE kind = 'TEST_STARTED'")).scalar()
    ph = digest_json({"score": 99})
    _mutate(lab, "tr_lab_record", "update", "UPDATE tr_lab_record SET payload_json=:p,payload_hash=:h,chain_hash=:c WHERE kind='TEST'",
            {"p": json.dumps({"score": 99}), "h": ph, "c": digest_json([prev, "TEST", "test", ph])})
    _assert_closed(lab, eid)
    with pytest.raises(LabError, match="REGISTRY_CHECKPOINT_MISMATCH"):
        lab.recover_checkpoint()


@pytest.mark.parametrize("column,value", [("family", "forged_family"), ("created_at", "2000-01-01T00:00:00Z"), ("feasibility_json", '{"status":"FAKE"}')])
def test_experiment_metadata_are_anchored(lab, column, value):
    eid = _register(lab)
    _mutate(lab, "tr_lab_experiment", "update", f"UPDATE tr_lab_experiment SET {column}=:v", {"v": value})
    _assert_closed(lab, eid)
    with pytest.raises(LabError, match="REGISTRY_CHECKPOINT_MISMATCH"):
        lab.recover_checkpoint()


def test_record_timestamp_is_anchored(lab):
    eid = _selected(lab)
    _mutate(lab, "tr_lab_record", "update", "UPDATE tr_lab_record SET at='2000-01-01T00:00:00Z' WHERE kind='SELECTION'")
    _assert_closed(lab, eid)


@pytest.mark.parametrize("damage", ["missing", "invalid", "public"])
def test_missing_or_invalid_checkpoint_never_silently_upgrades(lab, damage):
    eid = _selected(lab)
    if damage == "missing":
        lab.checkpoint_path.unlink()
    elif damage == "invalid":
        lab.checkpoint_path.write_text("{")
    else:
        lab.checkpoint_path.chmod(0o644)
    lab.upgrade()
    _assert_closed(lab, eid, "REGISTRY_CHECKPOINT_INVALID")
    with pytest.raises(LabError, match="REGISTRY_CHECKPOINT_INVALID"):
        lab.recover_checkpoint()


def test_db_commit_checkpoint_interruption_fails_closed_then_explicitly_recovers(lab, monkeypatch):
    eid = _selected(lab)
    anchored = lab.checkpoint_path.read_bytes()
    original = lab._write_checkpoint
    def interrupted(snapshot):
        raise KeyboardInterrupt("killed after SQLite commit before checkpoint replace")
    monkeypatch.setattr(lab, "_write_checkpoint", interrupted)
    with pytest.raises(KeyboardInterrupt):
        lab.reserve_test(eid)
    assert lab.checkpoint_path.read_bytes() == anchored
    _assert_closed(lab, eid)
    monkeypatch.setattr(lab, "_write_checkpoint", original)
    lab.recover_checkpoint()
    assert not lab.reserve_test(eid)  # the crash consumed access permanently
    assert lab.records(eid, "TEST_STARTED")[0]["payload"] == {"status": "RESERVED"}
    lab.append(eid, "TEST", "test", {"status": "FAILED"})


def test_interrupted_registration_and_downgrade_preserve_old_anchor(lab, monkeypatch):
    eid = _register(lab)
    original = lab._write_checkpoint
    monkeypatch.setattr(lab, "_write_checkpoint", lambda snapshot: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        _register(lab, title="A separately preregistered synthetic experiment")
    _assert_closed(lab, eid)
    monkeypatch.setattr(lab, "_write_checkpoint", original)
    lab.recover_checkpoint()
    assert len(lab.experiments()) == 2
    monkeypatch.setattr(lab, "_write_checkpoint", lambda snapshot: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        lab.downgrade()
    _assert_closed(lab, eid)
    monkeypatch.setattr(lab, "_write_checkpoint", original)
    lab.recover_checkpoint()
    assert lab.state() == "INACTIVE"
    lab.upgrade()
    assert lab.state() == "ACTIVE" and len(lab.experiments()) == 2


def test_downgrade_state_cannot_be_deleted_and_reopened(lab):
    eid = _register(lab)
    lab.downgrade()
    _mutate(lab, "tr_lab_state", "delete", "DELETE FROM tr_lab_state WHERE active=0")
    _assert_closed(lab, eid)
    lab.upgrade()
    _assert_closed(lab, eid)
    with pytest.raises(LabError, match="REGISTRY_CHECKPOINT_MISMATCH"):
        lab.recover_checkpoint()


def test_test_started_is_unique_and_guards_every_following_transition(lab):
    eid = _selected(lab)
    assert lab.reserve_test(eid)
    assert not lab.reserve_test(eid)
    for kind, key in [("TRIAL", "late"), ("SELECTION", "selection")]:
        with pytest.raises(LabError) as exc:
            lab.append(eid, kind, key, {})
        assert exc.value.code in ("REGISTRY_ORDER_VIOLATION", "RECORD_ALREADY_EXISTS")
    lab.append(eid, "TEST", "test", {})
    with pytest.raises(LabError, match="RECORD_ALREADY_EXISTS"):
        lab.append(eid, "TEST", "test", {})
    assert os.stat(lab.database).st_mode & 0o777 == 0o600
    assert os.stat(lab.lock_path).st_mode & 0o777 == 0o600
    assert os.stat(lab.checkpoint_path).st_mode & 0o777 == 0o600


def test_raw_sql_cannot_skip_test_reservation_or_use_an_alternate_key(lab):
    eid = _selected(lab)
    with pytest.raises(LabError, match="REGISTRY_ORDER_VIOLATION"):
        lab.append(eid, "TEST", "test", {})
    with pytest.raises(LabError, match="REGISTRY_ORDER_VIOLATION"):
        lab.append(eid, "TEST_STARTED", "alternate", {})
    other = _register(lab, title="Another separate synthetic experiment")
    with pytest.raises(LabError, match="REGISTRY_ORDER_VIOLATION"):
        lab.reserve_test(other)


def _concurrent_trials(path, eid, worker, start, queue):
    try:
        store = _store(path)
        start.wait(15)
        for number in range(4):
            store.append(eid, "TRIAL", f"{worker}-{number}", {"worker": worker, "number": number})
            store.records(eid)
        queue.put(None)
    except BaseException as exc:
        queue.put(repr(exc))


def _concurrent_reserve(path, eid, start, queue):
    try:
        start.wait(15)
        queue.put(_store(path).reserve_test(eid))
    except BaseException as exc:
        queue.put(repr(exc))


def test_cross_process_writers_and_readers_share_the_checkpoint_lock(lab):
    eid = _register(lab)
    lab.append(eid, "LOCK", "lock", {})
    context = multiprocessing.get_context("spawn")
    start, queue = context.Event(), context.Queue()
    jobs = [context.Process(target=_concurrent_trials, args=(str(lab.database), eid, i, start, queue)) for i in range(3)]
    for job in jobs:
        job.start()
    start.set()
    results = [queue.get(timeout=30) for _ in jobs]
    for job in jobs:
        job.join(30)
        assert job.exitcode == 0
    assert results == [None] * len(jobs)
    assert len(lab.records(eid, "TRIAL")) == 12
    lab.append(eid, "SELECTION", "selection", {})
    start.clear()
    jobs = [context.Process(target=_concurrent_reserve, args=(str(lab.database), eid, start, queue)) for _ in range(3)]
    for job in jobs:
        job.start()
    start.set()
    results = [queue.get(timeout=30) for _ in jobs]
    for job in jobs:
        job.join(30)
        assert job.exitcode == 0
    assert sorted(results) == [False, False, True]
    assert len(lab.records(eid, "TEST_STARTED")) == 1


def test_nested_locks_across_two_store_instances_do_not_deadlock(lab):
    eid = _selected(lab)
    other = _store(lab.database)
    with lab._lock():
        assert other.experiment(eid)["experiment_id"] == eid
        assert lab.family_size("fixture_momentum") == 1


def test_unanchored_nonempty_database_is_never_blessed(tmp_path):
    path = tmp_path / "existing.sqlite"
    store = _store(path)
    with store.engine.begin() as conn:
        conn.execute(text("CREATE TABLE unrelated_history (seq INTEGER)"))
        conn.execute(text("INSERT INTO unrelated_history VALUES (1)"))
    store.upgrade()
    assert not store.checkpoint_path.exists()
    with pytest.raises(LabError, match="REGISTRY_CHECKPOINT_INVALID"):
        store.state()
    with pytest.raises(LabError, match="REGISTRY_CHECKPOINT_INVALID"):
        store.recover_checkpoint()


def test_write_does_not_bless_metadata_changed_after_initial_verification(lab, monkeypatch):
    eid = _register(lab)
    lab.append(eid, "LOCK", "lock", {})
    original = lab.require_active
    def changed_after_check():
        original()
        _mutate(lab, "tr_lab_record", "update", "UPDATE tr_lab_record SET at='2000-01-01T00:00:00Z'")
    monkeypatch.setattr(lab, "require_active", changed_after_check)
    with pytest.raises(LabError, match="REGISTRY_CHECKPOINT_MISMATCH"):
        lab.append(eid, "TRIAL", "uncommitted", {})
    with lab.engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM tr_lab_record")).scalar() == 1
    monkeypatch.setattr(lab, "require_active", original)
    _assert_closed(lab, eid)


def test_checkpoint_publishes_transaction_snapshot_even_if_db_is_edited_after_commit(lab, monkeypatch):
    eid = _selected(lab)
    original = lab._write_checkpoint
    def edit_after_commit(snapshot):
        _mutate(lab, "tr_lab_record", "delete", "DELETE FROM tr_lab_record WHERE kind='TEST_STARTED'")
        original(snapshot)
    monkeypatch.setattr(lab, "_write_checkpoint", edit_after_commit)
    assert lab.reserve_test(eid)
    monkeypatch.setattr(lab, "_write_checkpoint", original)
    _assert_closed(lab, eid)
    with pytest.raises(LabError, match="REGISTRY_CHECKPOINT_MISMATCH"):
        lab.recover_checkpoint()


def _fork_reserve(store, eid, queue):
    queue.put("ready")
    queue.put(store.reserve_test(eid))


def test_fork_child_does_not_inherit_parent_reentrancy_or_flock(lab):
    eid = _selected(lab)
    context = multiprocessing.get_context("fork")
    queue = context.Queue()
    with lab._lock():
        job = context.Process(target=_fork_reserve, args=(lab, eid, queue))
        job.start()
        assert queue.get(timeout=10) == "ready"
        with pytest.raises(queues.Empty):
            queue.get(timeout=0.2)
    assert queue.get(timeout=10) is True
    job.join(10)
    assert job.exitcode == 0
    assert not lab.reserve_test(eid)


def _rebuild_without_constraint(lab, table, constraint):
    """Keep every anchored field and exact trigger; substitute weaker table DDL."""
    from app.research.lab.registry import TABLES
    with lab.engine.begin() as conn:
        rows = [dict(r) for r in conn.execute(text(f"SELECT * FROM {table} ORDER BY rowid")).mappings()]
        ddl = conn.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:table"), {"table": table}).scalar_one()
        conn.exec_driver_sql(f"DROP TABLE {table}")
        assert constraint in ddl
        conn.exec_driver_sql(ddl.replace(constraint, ""))
        for row in rows:
            columns = ",".join(row)
            values = ",".join(":" + key for key in row)
            conn.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({values})"), row)
        for sql in TABLES:
            if sql.startswith("CREATE INDEX"):
                conn.exec_driver_sql(sql)
        names = set(conn.execute(text("SELECT name FROM sqlite_master WHERE type='trigger'")).scalars())
        for name, sql in trigger_sql().items():
            if name not in names:
                conn.exec_driver_sql(sql)


@pytest.mark.parametrize("action", ["state", "require_active", "experiment", "experiments", "records", "all_records", "family_size",
                                     "register", "append", "reserve_test", "downgrade", "recover_checkpoint", "upgrade"])
def test_identical_rows_and_guards_cannot_hide_removed_trial_uniqueness(lab, action):
    eid = _register(lab)
    lab.append_many(eid, [("LOCK", "lock", {}), ("TRIAL", "same_key", {"status": "COMPLETED"})])
    anchored, before = lab.checkpoint_path.read_bytes(), lab._snapshot()
    _rebuild_without_constraint(lab, "tr_lab_record", ", UNIQUE (experiment_id, kind, rkey)")
    assert lab._snapshot() == before  # the exploit changes structure alone
    calls = {
        "state": lab.state, "require_active": lab.require_active, "experiment": lambda: lab.experiment(eid),
        "experiments": lab.experiments, "records": lambda: lab.records(eid), "all_records": lambda: lab.all_records("TRIAL"),
        "family_size": lambda: lab.family_size("fixture_momentum"), "register": lambda: _register(lab, title="A changed synthetic title"),
        "append": lambda: lab.append(eid, "TRIAL", "same_key", {"status": "COMPLETED"}),
        "reserve_test": lambda: lab.reserve_test(eid), "downgrade": lab.downgrade,
        "recover_checkpoint": lab.recover_checkpoint, "upgrade": lab.upgrade,
    }
    if action == "upgrade":
        calls[action]()  # compatibility: repair guards, never bless weaker structure
        with pytest.raises(LabError, match="LAB_STORE_TAMPERED"):
            lab.state()
    else:
        with pytest.raises(LabError, match="LAB_STORE_TAMPERED"):
            calls[action]()
    assert lab.checkpoint_path.read_bytes() == anchored
    assert lab._snapshot() == before  # rejected writes never add duplicate rows


@pytest.mark.parametrize("table,constraint", [("tr_lab_experiment", " PRIMARY KEY"), ("tr_lab_experiment", " UNIQUE"),
                                               ("tr_lab_state", " AUTOINCREMENT")])
def test_every_canonical_table_constraint_is_checked(lab, table, constraint):
    eid = _selected(lab)
    before = lab.checkpoint_path.read_bytes()
    _rebuild_without_constraint(lab, table, constraint)
    _assert_closed(lab, eid, "LAB_STORE_TAMPERED")
    with pytest.raises(LabError, match="LAB_STORE_TAMPERED"):
        lab.recover_checkpoint()
    lab.upgrade()
    assert lab.checkpoint_path.read_bytes() == before
    _assert_closed(lab, eid, "LAB_STORE_TAMPERED")


@pytest.mark.parametrize("damage", ["missing_index", "different_index", "extra_index", "extra_trigger", "extra_column"])
def test_canonical_indices_columns_and_extra_guards_are_checked(lab, damage):
    eid = _selected(lab)
    with lab.engine.begin() as conn:
        if damage in ("missing_index", "different_index"):
            conn.exec_driver_sql("DROP INDEX ix_lab_record_exp")
            if damage == "different_index":
                conn.exec_driver_sql("CREATE INDEX ix_lab_record_exp ON tr_lab_record (kind, experiment_id)")
        elif damage == "extra_index":
            conn.exec_driver_sql("CREATE INDEX unexpected_index ON tr_lab_record (rkey)")
        elif damage == "extra_trigger":
            conn.exec_driver_sql("CREATE TRIGGER unexpected_guard BEFORE INSERT ON tr_lab_record BEGIN SELECT 1; END")
        else:
            conn.exec_driver_sql("ALTER TABLE tr_lab_record ADD COLUMN injected TEXT")
    _assert_closed(lab, eid, "LAB_STORE_TAMPERED")
    with pytest.raises(LabError, match="LAB_STORE_TAMPERED"):
        lab.recover_checkpoint()


def test_snapshot_independently_rejects_duplicate_trial_keys_with_valid_chain(lab):
    eid = _register(lab)
    lab.append_many(eid, [("LOCK", "lock", {}), ("TRIAL", "same_key", {"status": "COMPLETED"})])
    _rebuild_without_constraint(lab, "tr_lab_record", ", UNIQUE (experiment_id, kind, rkey)")
    with lab.engine.begin() as conn:
        row = dict(conn.execute(text("SELECT * FROM tr_lab_record WHERE kind='TRIAL'")).mappings().one())
        prev = row["chain_hash"]
        row.pop("seq")
        row["chain_hash"] = digest_json([prev, row["kind"], row["rkey"], row["payload_hash"]])
        conn.execute(text("INSERT INTO tr_lab_record (" + ",".join(row) + ") VALUES (" + ",".join(":" + k for k in row) + ")"), row)
    with pytest.raises(LabError, match="REGISTRY_RECORD_CORRUPT: duplicate record key"):
        lab._snapshot()
    with pytest.raises(LabError, match="LAB_STORE_TAMPERED"):
        lab.recover_checkpoint()


@pytest.mark.parametrize("duplicate", ["experiment_id", "spec_hash"])
def test_snapshot_independently_rejects_duplicate_experiment_identity(lab, duplicate):
    eid = _register(lab)
    _rebuild_without_constraint(lab, "tr_lab_experiment", " PRIMARY KEY")
    # Remove both constraints so each independent duplicate check can be reached.
    _rebuild_without_constraint(lab, "tr_lab_experiment", " UNIQUE")
    with lab.engine.begin() as conn:
        row = dict(conn.execute(text("SELECT * FROM tr_lab_experiment")).mappings().one())
        if duplicate == "experiment_id":
            row["spec_hash"] = "f" * 64
        else:
            row["experiment_id"] = "exp_other"
        conn.execute(text("INSERT INTO tr_lab_experiment (" + ",".join(row) + ") VALUES (" + ",".join(":" + k for k in row) + ")"), row)
    with pytest.raises(LabError, match="REGISTRY_RECORD_CORRUPT: duplicate experiment identifier or specification hash"):
        lab._snapshot()
