"""Bounded, durable coordination for explicitly injected disposable-fixture jobs.

This is a queue/lease ledger, not a second scan or experiment lifecycle store.  It
never imports a scanner or a provider and never persists work arguments or errors.
The caller must verify the fixture root before constructing this class at runtime.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
import time
from typing import Callable, Mapping
from uuid import uuid4


_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
_OWNER = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
_ERROR_CLASSES = frozenset({"FAILED", "TIMEOUT", "BUSY", "RATE_LIMITED", "UNAVAILABLE"})


class JobBusy(RuntimeError):
    """SQLite is busy; the caller may retry later within its own bounded budget."""


class JobLimit(RuntimeError):
    """The durable queue or ledger is full; no work was accepted."""


@dataclass(frozen=True)
class Job:
    job_id: str
    kind: str
    state: str
    attempts: int
    fence: int
    lease_token: str | None = None


class JobCoordinator:
    def __init__(
        self, db_path: str | Path, *, allowed_kinds: tuple[str, ...] = ("fixture_scan",),
        max_pending: int = 32, max_running: int = 2, max_records: int = 512,
        max_attempts: int = 3, lease_seconds: float = 30.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if not allowed_kinds or any(not _IDENTIFIER.fullmatch(k) for k in allowed_kinds):
            raise ValueError("invalid job kind allowlist")
        if not (1 <= max_pending <= 1024 and 1 <= max_running <= 64 and
                max_pending + max_running <= max_records <= 100000 and
                1 <= max_attempts <= 10 and 1 <= lease_seconds <= 3600):
            raise ValueError("bounded job configuration required")
        self.db_path = Path(db_path)
        self.allowed_kinds = frozenset(allowed_kinds)
        self.max_pending = max_pending
        self.max_running = max_running
        self.max_records = max_records
        self.max_attempts = max_attempts
        self.lease_seconds = lease_seconds
        self.clock = clock or time.time
        self._draining = False
        if self.db_path.is_symlink() or self.db_path.parent.is_symlink():
            raise ValueError("symlinked job store refused")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self._connect() as conn:
                conn.execute("""CREATE TABLE IF NOT EXISTS tr_ops_job (
                    job_id TEXT PRIMARY KEY, kind TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE,
                    state TEXT NOT NULL CHECK(state IN ('PENDING','RUNNING','SUCCEEDED','EXHAUSTED')),
                    attempts INTEGER NOT NULL, fence INTEGER NOT NULL,
                    owner TEXT, lease_token TEXT, lease_until REAL, next_at REAL NOT NULL,
                    error_class TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
                )""")
                conn.execute("CREATE INDEX IF NOT EXISTS tr_ops_job_ready ON tr_ops_job(state,next_at,created_at)")
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                raise JobBusy("job store busy") from None
            raise

    def _connect(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(self.db_path, timeout=0.15, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=150")
            return conn
        except sqlite3.OperationalError as exc:
            raise JobBusy("job store busy") from None

    def _transaction(self, operation):
        try:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    result = operation(conn)
                    conn.execute("COMMIT")
                    return result
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                raise JobBusy("job store busy") from None
            raise

    @staticmethod
    def _job(row: sqlite3.Row) -> Job:
        return Job(row["job_id"], row["kind"], row["state"], row["attempts"],
                   row["fence"], row["lease_token"])

    def enqueue(self, kind: str, idempotency_key: str) -> Job:
        if self._draining:
            raise JobLimit("job runner draining")
        if kind not in self.allowed_kinds or not isinstance(idempotency_key, str) or not 1 <= len(idempotency_key) <= 256:
            raise ValueError("unsupported job request")
        key_hash = sha256((kind + "\0" + idempotency_key).encode()).hexdigest()
        now = self.clock()

        def write(conn):
            existing = conn.execute("SELECT * FROM tr_ops_job WHERE key_hash=?", (key_hash,)).fetchone()
            if existing:
                return self._job(existing)
            if conn.execute("SELECT COUNT(*) FROM tr_ops_job").fetchone()[0] >= self.max_records:
                raise JobLimit("job ledger full")
            if conn.execute("SELECT COUNT(*) FROM tr_ops_job WHERE state='PENDING'").fetchone()[0] >= self.max_pending:
                raise JobLimit("job queue full")
            job_id = str(uuid4())
            conn.execute("""INSERT INTO tr_ops_job
                (job_id,kind,key_hash,state,attempts,fence,next_at,created_at,updated_at)
                VALUES (?,?,?,'PENDING',0,0,?,?,?)""", (job_id, kind, key_hash, now, now, now))
            return Job(job_id, kind, "PENDING", 0, 0)

        return self._transaction(write)

    def _recover(self, conn, now: float) -> int:
        expired = conn.execute("""SELECT job_id,attempts FROM tr_ops_job
            WHERE state='RUNNING' AND lease_until<=? ORDER BY created_at,job_id""", (now,)).fetchall()
        pending = conn.execute("SELECT COUNT(*) FROM tr_ops_job WHERE state='PENDING'").fetchone()[0]
        for row in expired:
            retry = row["attempts"] < self.max_attempts and pending < self.max_pending
            if retry:
                pending += 1
            delay = min(60.0, 2.0 ** (row["attempts"] - 1)) if retry else 0.0
            conn.execute("""UPDATE tr_ops_job SET state=?,owner=NULL,lease_token=NULL,
                lease_until=NULL,next_at=?,error_class=?,updated_at=? WHERE job_id=?""",
                ("PENDING" if retry else "EXHAUSTED", now + delay,
                 "TIMEOUT" if retry or row["attempts"] >= self.max_attempts else "BUSY",
                 now, row["job_id"]))
        return len(expired)

    def recover_expired(self) -> int:
        return self._transaction(lambda conn: self._recover(conn, self.clock()))

    def claim(self, owner: str) -> Job | None:
        if not _OWNER.fullmatch(owner):
            raise ValueError("invalid owner")
        if self._draining:
            return None
        now = self.clock()

        def write(conn):
            self._recover(conn, now)
            if conn.execute("SELECT COUNT(*) FROM tr_ops_job WHERE state='RUNNING'").fetchone()[0] >= self.max_running:
                return None
            row = conn.execute("""SELECT * FROM tr_ops_job WHERE state='PENDING' AND next_at<=?
                ORDER BY created_at,job_id LIMIT 1""", (now,)).fetchone()
            if row is None:
                return None
            token = str(uuid4())
            conn.execute("""UPDATE tr_ops_job SET state='RUNNING',attempts=attempts+1,
                fence=fence+1,owner=?,lease_token=?,lease_until=?,updated_at=? WHERE job_id=?""",
                (owner, token, now + self.lease_seconds, now, row["job_id"]))
            return self._job(conn.execute("SELECT * FROM tr_ops_job WHERE job_id=?", (row["job_id"],)).fetchone())

        return self._transaction(write)

    def heartbeat(self, job_id: str, owner: str, lease_token: str, fence: int) -> bool:
        now = self.clock()
        return self._transaction(lambda conn: bool(conn.execute("""UPDATE tr_ops_job
            SET lease_until=?,updated_at=? WHERE job_id=? AND state='RUNNING' AND owner=?
            AND lease_token=? AND fence=? AND lease_until>?""",
            (now + self.lease_seconds, now, job_id, owner, lease_token, fence, now)).rowcount))

    def complete(self, job_id: str, owner: str, lease_token: str, fence: int) -> bool:
        now = self.clock()
        return self._transaction(lambda conn: bool(conn.execute("""UPDATE tr_ops_job
            SET state='SUCCEEDED',owner=NULL,lease_token=NULL,lease_until=NULL,error_class=NULL,updated_at=?
            WHERE job_id=? AND state='RUNNING' AND owner=? AND lease_token=? AND fence=? AND lease_until>?""",
            (now, job_id, owner, lease_token, fence, now)).rowcount))

    def fail(self, job_id: str, owner: str, lease_token: str, fence: int,
             error_class: str = "FAILED") -> bool:
        if error_class not in _ERROR_CLASSES:
            error_class = "FAILED"
        now = self.clock()

        def write(conn):
            row = conn.execute("""SELECT attempts FROM tr_ops_job WHERE job_id=? AND state='RUNNING'
                AND owner=? AND lease_token=? AND fence=? AND lease_until>?""",
                (job_id, owner, lease_token, fence, now)).fetchone()
            if row is None:
                return False
            pending = conn.execute("SELECT COUNT(*) FROM tr_ops_job WHERE state='PENDING'").fetchone()[0]
            exhausted = row["attempts"] >= self.max_attempts or pending >= self.max_pending
            delay = min(60.0, 2.0 ** (row["attempts"] - 1))
            conn.execute("""UPDATE tr_ops_job SET state=?,owner=NULL,lease_token=NULL,
                lease_until=NULL,next_at=?,error_class=?,updated_at=? WHERE job_id=?""",
                ("EXHAUSTED" if exhausted else "PENDING", now if exhausted else now + delay,
                 error_class, now, job_id))
            return True

        return self._transaction(write)

    def counts(self) -> dict[str, int]:
        try:
            with self._connect() as conn:
                rows = conn.execute("SELECT state,COUNT(*) FROM tr_ops_job GROUP BY state").fetchall()
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                raise JobBusy("job store busy") from None
            raise
        counts = {state.lower(): 0 for state in ("PENDING", "RUNNING", "SUCCEEDED", "EXHAUSTED")}
        counts.update({row[0].lower(): row[1] for row in rows})
        return counts

    def get(self, job_id: str) -> Job:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tr_ops_job WHERE job_id=?", (job_id,)).fetchone()
        if row is None:
            raise ValueError("unknown job")
        return self._job(row)

    def status(self) -> dict[str, object]:
        counts = self.counts()
        return {"state": "DRAINING" if self._draining else "READY", "counts": counts,
                "max_pending": self.max_pending, "max_running": self.max_running,
                "max_records": self.max_records}

    def drain(self) -> None:
        self._draining = True


class JobRunner:
    """Runs one claimed job using code supplied by a trusted fixture integration."""

    def __init__(self, coordinator: JobCoordinator, handlers: Mapping[str, Callable[[Job], None]]):
        if set(handlers) != coordinator.allowed_kinds or not all(callable(h) for h in handlers.values()):
            raise ValueError("trusted allowed handlers required")
        self.coordinator = coordinator
        self.handlers = dict(handlers)

    def run_once(self, owner: str) -> Job | None:
        job = self.coordinator.claim(owner)
        if job is None:
            return None
        try:
            self.handlers[job.kind](job)
        except Exception:
            self.coordinator.fail(job.job_id, owner, job.lease_token or "", job.fence)
        else:
            self.coordinator.complete(job.job_id, owner, job.lease_token or "", job.fence)
        # A claimed RUNNING row is not evidence of successful execution. Return
        # the durable fenced outcome, including retry/exhaustion/lease loss.
        return self.coordinator.get(job.job_id)

    def drain(self) -> None:
        self.coordinator.drain()
