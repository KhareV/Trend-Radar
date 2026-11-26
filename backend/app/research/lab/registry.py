"""P16 experiment registry: an additive, append-only local store (own SQLite file) that never touches scores, scans or the archive.

* ``tr_lab_experiment``  - the preregistered specification, immutable (UPDATE and DELETE are aborted by triggers); id = exp_<first 24 hex of the spec hash>.
* ``tr_lab_record``      - append-only LOCK, TRIAL (completed, failed or rejected), SELECTION, TEST_STARTED and TEST.
The database enforces ordering and a single durable TEST_STARTED reservation
before test evaluation. A trusted sibling checkpoint detects valid-chain tail
truncation as well as edits; the parameter search closes at selection.
"""
from __future__ import annotations

import json
import os
import fcntl
import stat
import sqlite3
import tempfile
import threading
from contextlib import contextmanager, nullcontext
from functools import wraps
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.pool import NullPool

from app.research.archive_contracts import digest_json, iso_instant
from app.research.lab.contracts import LabError

KINDS = ("LOCK", "TRIAL", "SELECTION", "TEST_STARTED", "TEST")
SINGLE = {"LOCK": "lock", "SELECTION": "selection", "TEST_STARTED": "test_started", "TEST": "test"}
MAX_PAYLOAD = 12 * 1024 * 1024
TABLES = (
    "CREATE TABLE IF NOT EXISTS tr_lab_state (seq INTEGER PRIMARY KEY AUTOINCREMENT, version TEXT NOT NULL, active INTEGER NOT NULL, at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS tr_lab_experiment (experiment_id TEXT PRIMARY KEY, spec_hash TEXT NOT NULL UNIQUE, family TEXT NOT NULL, spec_json TEXT NOT NULL, feasibility_json TEXT NOT NULL, created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS tr_lab_record (seq INTEGER PRIMARY KEY AUTOINCREMENT, experiment_id TEXT NOT NULL REFERENCES tr_lab_experiment(experiment_id), kind TEXT NOT NULL, rkey TEXT NOT NULL, "
    "payload_json TEXT NOT NULL, payload_hash TEXT NOT NULL, chain_hash TEXT NOT NULL, at TEXT NOT NULL, UNIQUE (experiment_id, kind, rkey))",
    "CREATE INDEX IF NOT EXISTS ix_lab_record_exp ON tr_lab_record (experiment_id, kind)",
)
HISTORY = ("tr_lab_state", "tr_lab_experiment", "tr_lab_record")


def trigger_sql() -> dict[str, str]:
    out = {}
    for t in HISTORY:
        out[f"tr_p16_{t}_update"] = f"CREATE TRIGGER tr_p16_{t}_update BEFORE UPDATE ON {t} BEGIN SELECT RAISE(ABORT, 'P16 registry is append-only'); END"
        out[f"tr_p16_{t}_delete"] = f"CREATE TRIGGER tr_p16_{t}_delete BEFORE DELETE ON {t} BEGIN SELECT RAISE(ABORT, 'P16 registry is append-only'); END"
    def has(kind: str) -> str:
        return f"EXISTS (SELECT 1 FROM tr_lab_record r WHERE r.experiment_id = NEW.experiment_id AND r.kind = '{kind}')"
    out["tr_p16_record_kind"] = "CREATE TRIGGER tr_p16_record_kind BEFORE INSERT ON tr_lab_record WHEN NEW.kind NOT IN ('LOCK','TRIAL','SELECTION','TEST_STARTED','TEST') BEGIN SELECT RAISE(ABORT, 'unknown record kind'); END"
    out["tr_p16_trial_order"] = (f"CREATE TRIGGER tr_p16_trial_order BEFORE INSERT ON tr_lab_record WHEN NEW.kind = 'TRIAL' AND (NOT {has('LOCK')} OR {has('SELECTION')} OR {has('TEST_STARTED')}) "
                                 "BEGIN SELECT RAISE(ABORT, 'trials need a lock and close once a selection exists'); END")
    out["tr_p16_selection_order"] = (f"CREATE TRIGGER tr_p16_selection_order BEFORE INSERT ON tr_lab_record WHEN NEW.kind = 'SELECTION' AND (NOT {has('LOCK')} OR {has('TEST_STARTED')} OR {has('TEST')}) "
                                     "BEGIN SELECT RAISE(ABORT, 'a selection needs a lock and cannot follow the test'); END")
    out["tr_p16_test_started_order"] = (f"CREATE TRIGGER tr_p16_test_started_order BEFORE INSERT ON tr_lab_record WHEN NEW.kind = 'TEST_STARTED' AND (NOT {has('SELECTION')} OR {has('TEST')}) "
                                        "BEGIN SELECT RAISE(ABORT, 'test reservation needs a selection and cannot follow the test'); END")
    out["tr_p16_test_order"] = (f"CREATE TRIGGER tr_p16_test_order BEFORE INSERT ON tr_lab_record WHEN NEW.kind = 'TEST' AND (NOT {has('SELECTION')} OR NOT {has('TEST_STARTED')}) "
                                "BEGIN SELECT RAISE(ABORT, 'the held-out test needs a recorded selection'); END")
    out["tr_p16_single_key"] = ("CREATE TRIGGER tr_p16_single_key BEFORE INSERT ON tr_lab_record WHEN (NEW.kind = 'LOCK' AND NEW.rkey != 'lock') OR (NEW.kind = 'SELECTION' AND NEW.rkey != 'selection') "
                                "OR (NEW.kind = 'TEST_STARTED' AND NEW.rkey != 'test_started') OR (NEW.kind = 'TEST' AND NEW.rkey != 'test') BEGIN SELECT RAISE(ABORT, 'single-use record key'); END")
    return out


def schema_fingerprint(execute, *, triggers: bool = True) -> dict:
    """Canonical schema SQL plus independently observed columns, keys and indexes.

    The PRAGMAs also detect a forged sqlite_master SQL string that disagrees
    with the schema SQLite actually enforces on the current connection.
    """
    types = "('table','index','trigger')" if triggers else "('table','index')"
    objects = execute(f"SELECT type, name, tbl_name, sql FROM sqlite_master WHERE type IN {types} AND "
                      "(tbl_name IN ('tr_lab_state','tr_lab_experiment','tr_lab_record') OR name GLOB 'tr_lab_*' OR name GLOB 'ix_lab_*' OR name GLOB 'tr_p16_*') ORDER BY type, name").fetchall()
    result = {"objects": [tuple(r[:3]) + (" ".join((r[3] or "").split()),) for r in objects]}
    for table in HISTORY:
        result[table] = {
            "columns": [tuple(r) for r in execute(f"PRAGMA table_xinfo('{table}')").fetchall()],
            "foreign_keys": [tuple(r) for r in execute(f"PRAGMA foreign_key_list('{table}')").fetchall()],
        }
        indexes = [tuple(r) for r in execute(f"PRAGMA index_list('{table}')").fetchall()]
        result[table]["indexes"] = sorted(indexes, key=lambda r: r[1])
        # Names are read as SQL identifiers, never interpolated without quoting.
        result[table]["index_columns"] = {r[1]: [tuple(v) for v in execute('PRAGMA index_xinfo("' + r[1].replace('"', '""') + '")').fetchall()] for r in indexes}
    return result


with sqlite3.connect(":memory:") as _reference:
    for _sql in (*TABLES, *trigger_sql().values()):
        _reference.execute(_sql)
    EXPECTED_SCHEMA = schema_fingerprint(_reference.execute)
    EXPECTED_STRUCTURE = schema_fingerprint(_reference.execute, triggers=False)
_reference.close()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


# One process lock per canonical database path plus flock for other processes. The
# depth belongs to the thread: nested public methods reuse the same flock fd.
_LOCKS: dict[str, tuple[threading.RLock, threading.local]] = {}
_LOCKS_GUARD = threading.Lock()
_ACTIVE_FDS: set[int] = set()


def _before_fork():
    _LOCKS_GUARD.acquire()


def _after_fork_parent():
    _LOCKS_GUARD.release()


def _after_fork():
    # A fork must neither reuse a parent's reentrancy depth nor retain its flock
    # file descriptions. Fresh child locks contend with the parent's real lock.
    global _LOCKS, _LOCKS_GUARD, _ACTIVE_FDS
    for fd in _ACTIVE_FDS:
        os.close(fd)
    _LOCKS, _LOCKS_GUARD, _ACTIVE_FDS = {}, threading.Lock(), set()


os.register_at_fork(before=_before_fork, after_in_parent=_after_fork_parent, after_in_child=_after_fork)


def locked(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self._lock():
            return method(self, *args, **kwargs)
    return call


class LabStore:
    """Private local registry with a trusted sibling checkpoint.

    The .checkpoint.json and .lock files are outside SQLite, private (0600), and
    must live in an operator-controlled directory. This detects database-only
    edits, including valid-chain truncation; it does not defend against an
    attacker replacing both the database and its trusted checkpoint.

    A commit precedes an atomic, fsynced checkpoint replacement under the common
    reentrant process/thread lock. Interruption between those steps fails closed.
    Explicit ``recover_checkpoint()`` only advances a checkpoint whose complete
    anchored rows remain an identical prefix of each table, with valid hashes,
    record ordering and canonical table/index/trigger schema. It never accepts
    truncation, changed metadata,
    missing anchors on an existing registry, or reopening a consumed test.
    """
    def __init__(self, engine: Engine, clock: Callable[[], datetime] = utc_now):
        self.engine, self.clock = engine, clock
        database = engine.url.database
        if not database or database == ":memory:":
            raise LabError("LAB_UNCONFIGURED", 503, "persistent private SQLite path required")
        self.database = Path(database).resolve()
        self.checkpoint_path = Path(str(self.database) + ".checkpoint.json")
        self.lock_path = Path(str(self.database) + ".lock")
        self._lock_pid = os.getpid()
        with _LOCKS_GUARD:
            self._process_lock, self._local = _LOCKS.setdefault(str(self.database), (threading.RLock(), threading.local()))

    @contextmanager
    def _lock(self):
        if self._lock_pid != os.getpid():
            with _LOCKS_GUARD:
                self._process_lock, self._local = _LOCKS.setdefault(str(self.database), (threading.RLock(), threading.local()))
                self._lock_pid = os.getpid()
        with self._process_lock:
            depth = getattr(self._local, "depth", 0)
            if depth == 0:
                with _LOCKS_GUARD:
                    fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                    _ACTIVE_FDS.add(fd)
                try:
                    os.fchmod(fd, 0o600)
                    fcntl.flock(fd, fcntl.LOCK_EX)
                except BaseException:
                    with _LOCKS_GUARD:
                        _ACTIVE_FDS.discard(fd)
                        os.close(fd)
                    raise
                self._local.fd = fd
            self._local.depth = depth + 1
            try:
                yield
            finally:
                self._local.depth -= 1
                if depth == 0:
                    fcntl.flock(self._local.fd, fcntl.LOCK_UN)
                    with _LOCKS_GUARD:
                        _ACTIVE_FDS.discard(self._local.fd)
                        os.close(self._local.fd)
                    del self._local.fd

    def _guards(self, conn=None, *, triggers: bool = True):
        try:
            with (self.engine.connect() if conn is None else nullcontext(conn)) as conn:
                actual = schema_fingerprint(conn.exec_driver_sql, triggers=triggers)
        except (OperationalError, ValueError, TypeError) as exc:
            raise LabError("LAB_STORE_TAMPERED", 503, "registry schema cannot be verified") from exc
        expected = EXPECTED_SCHEMA if triggers else EXPECTED_STRUCTURE
        if actual != expected:
            raise LabError("LAB_STORE_TAMPERED", 503, "registry schema or guards differ from canonical definitions")

    def _snapshot(self, conn=None) -> dict:
        """Hash every stored field, while independently verifying all content chains."""
        with (self.engine.connect() if conn is None else nullcontext(conn)) as conn:
            rows = {t: [dict(r) for r in conn.execute(text(f"SELECT * FROM {t} ORDER BY " + ("rowid" if t == "tr_lab_experiment" else "seq"))).mappings()] for t in HISTORY}
        try:
            roots = {}
            seen = {}
            spec_hashes, record_keys = set(), set()
            for r in rows["tr_lab_experiment"]:
                if r["experiment_id"] in roots or r["spec_hash"] in spec_hashes:
                    raise ValueError("duplicate experiment identifier or specification hash")
                spec_hashes.add(r["spec_hash"])
                if digest_json(json.loads(r["spec_json"])) != r["spec_hash"] or r["experiment_id"] != "exp_" + r["spec_hash"][:24]:
                    raise ValueError("specification hash")
                json.loads(r["feasibility_json"])
                roots[r["experiment_id"]] = r["spec_hash"]
                seen[r["experiment_id"]] = set()
            for r in rows["tr_lab_record"]:
                eid, kind = r["experiment_id"], r["kind"]
                key = (eid, kind, r["rkey"])
                if key in record_keys:
                    raise ValueError("duplicate record key")
                record_keys.add(key)
                prior = seen[eid]
                if kind not in KINDS or (kind in SINGLE and r["rkey"] != SINGLE[kind]):
                    raise ValueError("record kind/key")
                if (kind == "TRIAL" and ("LOCK" not in prior or "SELECTION" in prior or "TEST_STARTED" in prior)
                    or kind == "SELECTION" and ("LOCK" not in prior or "TEST_STARTED" in prior or "TEST" in prior)
                    or kind == "TEST_STARTED" and ("SELECTION" not in prior or "TEST" in prior)
                    or kind == "TEST" and ("SELECTION" not in prior or "TEST_STARTED" not in prior)
                    or kind in SINGLE and kind in prior):
                    raise ValueError("record order")
                chain = digest_json([roots[eid], kind, r["rkey"], r["payload_hash"]])
                if digest_json(json.loads(r["payload_json"])) != r["payload_hash"] or chain != r["chain_hash"]:
                    raise ValueError("record chain")
                roots[eid] = chain
                prior.add(kind)
            if any(r["version"] != "P16" or r["active"] not in (0, 1) for r in rows["tr_lab_state"]):
                raise ValueError("registry state")
        except (ValueError, KeyError, TypeError) as exc:
            raise LabError("REGISTRY_RECORD_CORRUPT", 503, str(exc)) from exc
        return {"version": 1, "tables": {t: [digest_json(r) for r in rows[t]] for t in HISTORY}}

    def _read_checkpoint(self) -> dict:
        try:
            fd = os.open(self.checkpoint_path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "r") as stream:
                meta = os.fstat(stream.fileno())
                if not stat.S_ISREG(meta.st_mode) or stat.S_IMODE(meta.st_mode) != 0o600:
                    raise ValueError("checkpoint permissions")
                anchor = json.load(stream)
            if anchor.get("version") != 1 or set(anchor["tables"]) != set(HISTORY) or any(not isinstance(anchor["tables"][t], list) or any(not isinstance(h, str) or len(h) != 64 for h in anchor["tables"][t]) for t in HISTORY):
                raise ValueError("checkpoint format")
            return anchor
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise LabError("REGISTRY_CHECKPOINT_INVALID", 503, "trusted checkpoint missing or invalid") from exc

    def _write_checkpoint(self, snapshot: dict) -> None:
        fd, name = tempfile.mkstemp(prefix=self.checkpoint_path.name + ".", dir=self.checkpoint_path.parent)
        try:
            with os.fdopen(fd, "w") as stream:
                os.fchmod(stream.fileno(), 0o600)
                json.dump(snapshot, stream, sort_keys=True, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.checkpoint_path)
            directory = os.open(self.checkpoint_path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def _verify_checkpoint(self):
        snapshot = self._snapshot()
        if snapshot != self._read_checkpoint():
            raise LabError("REGISTRY_CHECKPOINT_MISMATCH", 503, "database differs from trusted checkpoint; explicit recovery required")

    @staticmethod
    def _assert_extension(anchor: dict, current: dict) -> None:
        if any(current["tables"][t][:len(anchor["tables"][t])] != anchor["tables"][t] for t in HISTORY):
            raise LabError("REGISTRY_CHECKPOINT_MISMATCH", 503, "anchored history changed or truncated; restore trusted backup")

    @locked
    def recover_checkpoint(self) -> None:
        """Operator recovery after interrupted commit: accept only a verified extension of the anchored prefix."""
        self._guards()
        anchor, current = self._read_checkpoint(), self._snapshot()
        self._assert_extension(anchor, current)
        self._write_checkpoint(current)

    @locked
    def upgrade(self) -> None:
        existing = (self.database.exists() and self.database.stat().st_size > 0) or self.checkpoint_path.exists()
        installed = inspect(self.engine).has_table("tr_lab_state")
        valid = not existing
        if installed:
            try:
                # Guard repairs remain allowed; weakened tables or indices do
                # not qualify as valid history and must never be reanchored.
                self._guards(triggers=False)
                self._verify_checkpoint()
                valid = True
            except (LabError, OperationalError):
                valid = False
        anchor = self._read_checkpoint() if installed and valid else None
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            for (name,) in conn.execute(text("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'tr_p16_%'")).all():
                conn.exec_driver_sql(f'DROP TRIGGER IF EXISTS "{name}"')
            for sql in TABLES:
                conn.exec_driver_sql(sql)
            for sql in trigger_sql().values():
                conn.exec_driver_sql(sql)
            # Repair guards without blessing an altered history or changing its state.
            if valid and conn.execute(text("SELECT active FROM tr_lab_state ORDER BY seq DESC LIMIT 1")).scalar() != 1:
                conn.execute(text("INSERT INTO tr_lab_state (version, active, at) VALUES ('P16', 1, :at)"), {"at": iso_instant(self.clock())})
            if valid:
                self._guards(conn)
                expected = self._snapshot(conn)
                if anchor is not None:
                    self._assert_extension(anchor, expected)
        os.chmod(self.database, 0o600)
        if valid:
            self._write_checkpoint(expected)

    @locked
    def downgrade(self) -> None:
        """Logical rollback preserves all history and checkpoints the inactive state."""
        if not inspect(self.engine).has_table("tr_lab_state"):
            return
        self._guards()
        self._verify_checkpoint()
        anchor = self._read_checkpoint()
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            self._guards(conn)
            if conn.execute(text("SELECT active FROM tr_lab_state ORDER BY seq DESC LIMIT 1")).scalar() == 1:
                conn.execute(text("INSERT INTO tr_lab_state (version, active, at) VALUES ('P16', 0, :at)"), {"at": iso_instant(self.clock())})
            expected = self._snapshot(conn)
            self._assert_extension(anchor, expected)
        self._write_checkpoint(expected)

    @locked
    def state(self) -> str:
        if not inspect(self.engine).has_table("tr_lab_state"):
            if self.checkpoint_path.exists():
                raise LabError("REGISTRY_CHECKPOINT_MISMATCH", 503, "registry state missing")
            return "NOT_INSTALLED"
        self._guards()
        self._verify_checkpoint()
        with self.engine.connect() as conn:
            last = conn.execute(text("SELECT active FROM tr_lab_state ORDER BY seq DESC LIMIT 1")).scalar()
        return "ACTIVE" if last == 1 else "INACTIVE"

    @locked
    def require_active(self) -> None:
        if self.state() != "ACTIVE":
            raise LabError("LAB_NOT_ACTIVE", 503)

    # ---------------------------------------------------------------- experiments
    @locked
    def register(self, *, spec_hash: str, family: str, spec: dict, feasibility: dict) -> tuple[str, bool]:
        self.require_active()
        experiment_id = "exp_" + spec_hash[:24]
        anchor = self._read_checkpoint()
        try:
            with self.engine.begin() as conn:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                self._guards(conn)
                conn.execute(text("INSERT INTO tr_lab_experiment (experiment_id, spec_hash, family, spec_json, feasibility_json, created_at) VALUES (:i, :h, :f, :s, :x, :at)"),
                             {"i": experiment_id, "h": spec_hash, "f": family, "s": json.dumps(spec, sort_keys=True), "x": json.dumps(feasibility, sort_keys=True), "at": iso_instant(self.clock())})
                expected = self._snapshot(conn)
                self._assert_extension(anchor, expected)
            self._write_checkpoint(expected)
            return experiment_id, True
        except IntegrityError:
            return experiment_id, False

    @locked
    def experiment(self, experiment_id: str) -> dict:
        self.require_active()
        with self.engine.connect() as conn:
            row = conn.execute(text("SELECT * FROM tr_lab_experiment WHERE experiment_id = :i"), {"i": experiment_id}).mappings().first()
        if row is None:
            raise LabError("EXPERIMENT_NOT_FOUND", 404)
        out = dict(row)
        if digest_json(json.loads(out["spec_json"])) != out["spec_hash"]:
            raise LabError("REGISTRY_RECORD_CORRUPT", 503, "specification hash")
        out["spec"] = json.loads(out.pop("spec_json"))
        out["feasibility"] = json.loads(out.pop("feasibility_json"))
        return out

    @locked
    def experiments(self, family: str | None = None, *, spec_version: str | None = None, exclude_spec_version: str | tuple | None = None) -> list[dict]:
        self.require_active()
        with self.engine.connect() as conn:
            rows = conn.execute(text("SELECT experiment_id, spec_hash, family, created_at, spec_json FROM tr_lab_experiment WHERE (:f IS NULL OR family = :f) ORDER BY created_at, experiment_id"), {"f": family}).mappings().all()
        result=[]
        for r in rows:
            spec=json.loads(r['spec_json'])
            if spec_version is not None and spec.get('spec_version')!=spec_version:continue
            if exclude_spec_version is not None and spec.get('spec_version') in ((exclude_spec_version,) if isinstance(exclude_spec_version,str) else exclude_spec_version):continue
            result.append({"experiment_id":r['experiment_id'],"spec_hash":r['spec_hash'],"family":r['family'],"created_at":r['created_at'],"title":spec['title']})
        return result

    # ---------------------------------------------------------------- records
    @locked
    def append(self, experiment_id: str, kind: str, rkey: str, payload: dict) -> dict:
        return self.append_many(experiment_id, [(kind, rkey, payload)])[0]

    @locked
    def append_many(self, experiment_id: str, items: list[tuple[str, str, dict]]) -> list[dict]:
        """Commit one complete batch, then checkpoint its transaction snapshot.

        A partial batch never commits; interruption after commit fails closed
        until explicit checkpoint recovery. Each record chains to its predecessor
        as H(previous chain, kind, key, payload hash), rooted in the spec hash.
        """
        self.require_active()
        bodies = []
        for kind, rkey, payload in items:
            body = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)
            if len(body) > MAX_PAYLOAD:
                raise LabError("RECORD_TOO_LARGE", 422)
            bodies.append(body)
        out = []
        anchor = self._read_checkpoint()
        conn = self.engine.connect()
        try:
            try:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                self._guards(conn)
                prev = conn.execute(text("SELECT chain_hash FROM tr_lab_record WHERE experiment_id = :e ORDER BY seq DESC LIMIT 1"), {"e": experiment_id}).scalar()
                if prev is None:
                    prev = conn.execute(text("SELECT spec_hash FROM tr_lab_experiment WHERE experiment_id = :e"), {"e": experiment_id}).scalar()
                if prev is None:
                    raise LabError("EXPERIMENT_NOT_FOUND", 404)
                for (kind, rkey, payload), body in zip(items, bodies):
                    ph = digest_json(payload)
                    prev = digest_json([prev, kind, rkey, ph])
                    conn.execute(text("INSERT INTO tr_lab_record (experiment_id, kind, rkey, payload_json, payload_hash, chain_hash, at) VALUES (:e, :k, :r, :p, :h, :c, :at)"),
                                 {"e": experiment_id, "k": kind, "r": rkey, "p": body, "h": ph, "c": prev, "at": iso_instant(self.clock())})
                    out.append({"kind": kind, "key": rkey, "hash": ph})
                expected = self._snapshot(conn)
                self._assert_extension(anchor, expected)
                conn.commit()
            except IntegrityError as exc:
                conn.rollback()
                message = str(exc.orig)
                if "UNIQUE" in message:
                    raise LabError("RECORD_ALREADY_EXISTS", 409, "record exists") from exc
                raise LabError("REGISTRY_ORDER_VIOLATION", 409, message[:120]) from exc
            except OperationalError as exc:
                conn.rollback()
                message = str(exc.orig)
                if any(w in message for w in ("append-only", "need", "cannot", "single-use", "unknown record")):
                    raise LabError("REGISTRY_ORDER_VIOLATION", 409, message[:160]) from exc
                raise LabError("LAB_STORE_BUSY", 503) from exc
            except BaseException:
                conn.rollback()
                raise
        finally:
            conn.close()
        self._write_checkpoint(expected)
        return out

    @locked
    def reserve_test(self, experiment_id: str) -> bool:
        """Durably consume held-out access before any test data are evaluated."""
        try:
            self.append(experiment_id, "TEST_STARTED", "test_started", {"status": "RESERVED"})
            return True
        except LabError as exc:
            if exc.code == "RECORD_ALREADY_EXISTS":
                return False
            raise

    @locked
    def records(self, experiment_id: str, kind: str | None = None) -> list[dict]:
        self.require_active()
        with self.engine.connect() as conn:
            rows = conn.execute(text("SELECT seq, kind, rkey, payload_json, payload_hash, chain_hash, at FROM tr_lab_record WHERE experiment_id = :e ORDER BY seq"), {"e": experiment_id}).mappings().all()
            root = conn.execute(text("SELECT spec_hash FROM tr_lab_experiment WHERE experiment_id = :e"), {"e": experiment_id}).scalar()
        out, prev = [], root
        for r in rows:
            payload = json.loads(r["payload_json"])
            prev = digest_json([prev, r["kind"], r["rkey"], r["payload_hash"]])
            if digest_json(payload) != r["payload_hash"] or prev != r["chain_hash"]:
                raise LabError("REGISTRY_RECORD_CORRUPT", 503, f"{r['kind']}:{r['rkey']}")            # an edited, removed or reordered record breaks every later link
            if kind is None or r["kind"] == kind:
                out.append({"seq": r["seq"], "kind": r["kind"], "key": r["rkey"], "at": r["at"], "hash": r["payload_hash"], "payload": payload})
        return out

    @locked
    def all_records(self, kind: str) -> list[dict]:
        """(experiment_id, key, payload) of one kind across every experiment (each experiment's chain is verified)."""
        out = []
        for e in self.experiments():
            out += [{"experiment_id": e["experiment_id"], **r} for r in self.records(e["experiment_id"], kind)]
        return out

    @locked
    def family_size(self, family: str) -> int:
        return len(self.experiments(family))


def configured_lab() -> LabStore:
    if os.getenv("TR_LAB_FIXTURE_MODE") != "1":
        raise LabError("LAB_DISABLED", 403)
    db = os.getenv("TR_LAB_DB_PATH")
    if not db or not Path(db).is_absolute() or any(p.casefold() in ("public", "static") for p in Path(db).resolve().parts):
        raise LabError("LAB_UNCONFIGURED", 503)
    if not Path(db).exists():
        raise LabError("LAB_UNAVAILABLE", 503)
    return LabStore(create_engine(f"sqlite:///{db}", poolclass=NullPool, connect_args={"timeout": 5}))
