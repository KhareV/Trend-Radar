"""Dedicated SQLite store for P14 monitoring state: rules, alert instances, audit logs, consent and the delivery outbox.

It holds identifiers and derived, non-protected metadata only: never a note, a thesis text, a watchlist name or protected source text. History is
enforced append-only by triggers; the single exception is an explicit privacy ERASURE, which first writes a tombstone and may then delete that
workspace's rows. Activation is an append-only log; a logical downgrade keeps every row and makes the readers answer 503.
"""
from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

SCHEMA = "P14"
PREFIX = "tr_monitor_"
MAX_WORKSPACES = 1000
MAX_CONSENT_EVENTS = 500
KEEP_EVALUATIONS = 100

TABLES = {
    "state": "CREATE TABLE IF NOT EXISTS tr_monitor_state (seq INTEGER PRIMARY KEY AUTOINCREMENT, version TEXT NOT NULL, active INTEGER NOT NULL, at TEXT NOT NULL)",
    "deletion": "CREATE TABLE IF NOT EXISTS tr_monitor_deletion (workspace TEXT PRIMARY KEY, deleted_at TEXT NOT NULL)",
    "workspace": "CREATE TABLE IF NOT EXISTS tr_monitor_workspace (workspace TEXT PRIMARY KEY, created_at TEXT NOT NULL)",
    "rule": ("CREATE TABLE IF NOT EXISTS tr_monitor_rule (workspace TEXT NOT NULL, rule_id TEXT NOT NULL, version_no INTEGER NOT NULL, rule_hash TEXT NOT NULL, "
             "status TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (workspace, rule_id, version_no))"),
    "rule_state": ("CREATE TABLE IF NOT EXISTS tr_monitor_rule_state (workspace TEXT NOT NULL, rule_id TEXT NOT NULL, subject TEXT NOT NULL, last_session TEXT, "
                   "truth INTEGER, armed INTEGER NOT NULL, streak INTEGER NOT NULL, since_fire INTEGER, evidence_hash TEXT, pre_json TEXT NOT NULL, "
                   "updated_at TEXT NOT NULL, PRIMARY KEY (workspace, rule_id, subject))"),
    "evaluation": ("CREATE TABLE IF NOT EXISTS tr_monitor_evaluation (eval_id TEXT PRIMARY KEY, workspace TEXT NOT NULL, request_hash TEXT NOT NULL, session_date TEXT, "
                   "current_run TEXT, baseline_run TEXT, status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT, summary TEXT)"),
    "alert": ("CREATE TABLE IF NOT EXISTS tr_monitor_alert (alert_id TEXT PRIMARY KEY, workspace TEXT NOT NULL, dedupe_key TEXT NOT NULL, rule_id TEXT NOT NULL, rule_version INTEGER NOT NULL, "
              "rule_hash TEXT NOT NULL, subject TEXT NOT NULL, issuer_id TEXT, kind TEXT NOT NULL, evidence_class TEXT NOT NULL, evidence_ref TEXT NOT NULL, summary TEXT NOT NULL, "
              "session_date TEXT, available_at TEXT, created_at TEXT NOT NULL, status TEXT NOT NULL, status_at TEXT NOT NULL, status_reason TEXT, superseded_by TEXT, eval_id TEXT, "
              "UNIQUE (workspace, dedupe_key))"),
    "alert_audit": ("CREATE TABLE IF NOT EXISTS tr_monitor_alert_audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL, alert_id TEXT NOT NULL, at TEXT NOT NULL, "
                    "action TEXT NOT NULL, detail TEXT NOT NULL)"),
    "consent": ("CREATE TABLE IF NOT EXISTS tr_monitor_consent (workspace TEXT NOT NULL, channel TEXT NOT NULL, state TEXT NOT NULL, destination TEXT, statement_version TEXT NOT NULL, "
                "unsub_hash TEXT, updated_at TEXT NOT NULL, PRIMARY KEY (workspace, channel))"),
    "consent_event": ("CREATE TABLE IF NOT EXISTS tr_monitor_consent_event (seq INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL, channel TEXT NOT NULL, at TEXT NOT NULL, "
                      "state TEXT NOT NULL, statement_version TEXT NOT NULL, destination_hash TEXT)"),
    "outbox": ("CREATE TABLE IF NOT EXISTS tr_monitor_outbox (delivery_id TEXT PRIMARY KEY, workspace TEXT NOT NULL, alert_id TEXT NOT NULL, channel TEXT NOT NULL, "
               "idempotency_key TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER NOT NULL, next_attempt_at TEXT, last_error TEXT, content_class TEXT, payload_hash TEXT, "
               "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE (workspace, idempotency_key))"),
    "delivery_audit": ("CREATE TABLE IF NOT EXISTS tr_monitor_delivery_audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL, delivery_id TEXT NOT NULL, at TEXT NOT NULL, "
                       "event TEXT NOT NULL, detail TEXT NOT NULL)"),
}
INDEXES = ("CREATE INDEX IF NOT EXISTS ix_monitor_alert_ws ON tr_monitor_alert (workspace, status, created_at)",
           "CREATE INDEX IF NOT EXISTS ix_monitor_audit_alert ON tr_monitor_alert_audit (alert_id, seq)",
           "CREATE INDEX IF NOT EXISTS ix_monitor_outbox_ws ON tr_monitor_outbox (workspace, status, next_attempt_at)")
# Append-only logs: never updated, and deleted only for a workspace that has an erasure tombstone.
APPEND_ONLY = ("tr_monitor_state", "tr_monitor_alert_audit", "tr_monitor_consent_event", "tr_monitor_delivery_audit", "tr_monitor_rule")
# Mutable only in the listed columns (status machines); identity and evidence columns are locked.
LOCKED = {"tr_monitor_alert": ("alert_id", "workspace", "dedupe_key", "rule_id", "rule_version", "rule_hash", "subject", "issuer_id", "kind", "evidence_class", "evidence_ref", "summary",
                               "session_date", "available_at", "created_at", "eval_id"),
          "tr_monitor_outbox": ("delivery_id", "workspace", "alert_id", "channel", "idempotency_key", "created_at")}
ERASABLE = ("tr_monitor_rule", "tr_monitor_rule_state", "tr_monitor_evaluation", "tr_monitor_alert", "tr_monitor_alert_audit", "tr_monitor_consent", "tr_monitor_consent_event",
            "tr_monitor_outbox", "tr_monitor_delivery_audit", "tr_monitor_workspace")


def _workspace_column(table: str) -> str:
    return "workspace"


def trigger_sql() -> dict[str, str]:
    out = {}
    for table in ERASABLE + ("tr_monitor_state",):
        if table == "tr_monitor_evaluation":
            continue                                                  # operational bookkeeping, pruned to its newest rows; not history
        guard = ("" if table == "tr_monitor_state" else f" WHEN NOT EXISTS (SELECT 1 FROM tr_monitor_deletion WHERE workspace = OLD.{_workspace_column(table)})")
        out[f"tr_p14_{table}_delete"] = f"CREATE TRIGGER tr_p14_{table}_delete BEFORE DELETE ON {table}{guard} BEGIN SELECT RAISE(ABORT, 'P14 history is not deletable without an erasure tombstone'); END"
    for table in APPEND_ONLY:
        out[f"tr_p14_{table}_update"] = f"CREATE TRIGGER tr_p14_{table}_update BEFORE UPDATE ON {table} BEGIN SELECT RAISE(ABORT, 'P14 history is append-only'); END"
    for table, columns in LOCKED.items():
        cond = " OR ".join(f"NEW.{c} IS NOT OLD.{c}" for c in columns)
        out[f"tr_p14_{table}_update"] = f"CREATE TRIGGER tr_p14_{table}_update BEFORE UPDATE ON {table} WHEN {cond} BEGIN SELECT RAISE(ABORT, 'P14 identity and evidence columns are immutable'); END"
    out["tr_p14_tr_monitor_deletion_update"] = "CREATE TRIGGER tr_p14_tr_monitor_deletion_update BEFORE UPDATE ON tr_monitor_deletion BEGIN SELECT RAISE(ABORT, 'P14 tombstones are immutable'); END"
    out["tr_p14_tr_monitor_deletion_delete"] = "CREATE TRIGGER tr_p14_tr_monitor_deletion_delete BEFORE DELETE ON tr_monitor_deletion BEGIN SELECT RAISE(ABORT, 'P14 tombstones are immutable'); END"
    # INSERT OR REPLACE would silently delete a row sharing a unique key without firing DELETE triggers.
    for table, cond in (("tr_monitor_alert", "workspace = NEW.workspace AND (alert_id = NEW.alert_id OR dedupe_key = NEW.dedupe_key)"),
                        ("tr_monitor_outbox", "workspace = NEW.workspace AND (delivery_id = NEW.delivery_id OR idempotency_key = NEW.idempotency_key)"),
                        ("tr_monitor_rule", "workspace = NEW.workspace AND rule_id = NEW.rule_id AND version_no = NEW.version_no"),
                        ("tr_monitor_deletion", "workspace = NEW.workspace")):
        out[f"tr_p14_{table}_insert"] = f"CREATE TRIGGER tr_p14_{table}_insert BEFORE INSERT ON {table} WHEN EXISTS (SELECT 1 FROM {table} WHERE {cond}) BEGIN SELECT RAISE(ABORT, 'P14 rows are never replaced'); END"
    for table in ("tr_monitor_state", "tr_monitor_alert_audit", "tr_monitor_consent_event", "tr_monitor_delivery_audit"):
        out[f"tr_p14_{table}_insert"] = (f"CREATE TRIGGER tr_p14_{table}_insert BEFORE INSERT ON {table} WHEN NEW.seq IS NOT NULL AND EXISTS (SELECT 1 FROM {table} WHERE seq = NEW.seq) "
                                          f"BEGIN SELECT RAISE(ABORT, 'P14 rows are never replaced'); END")
    return out


EXPECTED = {name: " ".join(sql.split()) for name, sql in trigger_sql().items()}


class MonitorError(ValueError):
    def __init__(self, code: str, status: int = 422):
        super().__init__(code)
        self.code, self.status = code, status


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def workspace_hash(key: str) -> str:
    return hashlib.sha256(("tr-monitor:" + key).encode()).hexdigest()


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class MonitorStore:
    def __init__(self, engine: Engine, clock=utc_now):
        self.engine, self.clock = engine, clock

    # ---- schema -----------------------------------------------------------------------------------------------------
    def foreign_tables(self) -> list[str]:
        return [t for t in inspect(self.engine).get_table_names() if not t.startswith(PREFIX)]

    def upgrade(self) -> None:
        if self.foreign_tables():
            raise MonitorError("FOREIGN_TABLES_PRESENT", 503)
        with self.engine.connect() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                for (name,) in conn.execute(text("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'tr_p14_%'")).all():
                    conn.exec_driver_sql(f'DROP TRIGGER IF EXISTS "{name}"')                        # including leftovers from earlier builds
                for sql in (*TABLES.values(), *INDEXES):
                    conn.exec_driver_sql(sql)
                for sql in trigger_sql().values():
                    conn.exec_driver_sql(sql)
                last = conn.execute(text("SELECT active FROM tr_monitor_state WHERE version='P14' ORDER BY seq DESC LIMIT 1")).scalar()
                if last != 1:
                    conn.execute(text("INSERT INTO tr_monitor_state (version, active, at) VALUES ('P14', 1, :at)"), {"at": iso(self.clock())})
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def compact(self) -> None:
        with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as raw:
            raw.exec_driver_sql("PRAGMA secure_delete = ON")
            raw.exec_driver_sql("VACUUM")

    def downgrade(self) -> None:
        if self.state() == "NOT_INITIALISED":
            return
        with self.engine.begin() as conn:
            last = conn.execute(text("SELECT active FROM tr_monitor_state WHERE version='P14' ORDER BY seq DESC LIMIT 1")).scalar()
            if last != 0:
                conn.execute(text("INSERT INTO tr_monitor_state (version, active, at) VALUES ('P14', 0, :at)"), {"at": iso(self.clock())})

    def state(self) -> str:
        if "tr_monitor_state" not in inspect(self.engine).get_table_names():
            return "NOT_INITIALISED"
        with self.engine.connect() as conn:
            last = conn.execute(text("SELECT active FROM tr_monitor_state WHERE version='P14' ORDER BY seq DESC LIMIT 1")).scalar()
        return "ACTIVE" if last == 1 else "DISABLED"

    def require_active(self) -> None:
        if self.state() != "ACTIVE":
            raise MonitorError("MONITORING_NOT_ACTIVE", 503)
        with self.engine.connect() as conn:
            found = {r[0]: " ".join((r[1] or "").split()) for r in conn.execute(text("SELECT name, sql FROM sqlite_master WHERE type='trigger'"))}
        if any(found.get(name) != sql for name, sql in EXPECTED.items()) or any(n.lower().startswith("tr_p14_") and n not in EXPECTED for n in found):
            raise MonitorError("MONITORING_STORE_TAMPERED", 503)

    # ---- write transactions -----------------------------------------------------------------------------------------
    @contextmanager
    def write(self):
        """One serialised write transaction (BEGIN IMMEDIATE): a competing writer waits, then sees the committed state."""
        self.require_active()
        conn = self.engine.connect()
        try:
            try:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            except OperationalError as exc:
                raise MonitorError("MONITORING_STORE_BUSY", 503) from exc
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def read(self):
        self.require_active()
        with self.engine.connect() as conn:
            yield conn

    def audit_alert(self, conn, workspace: str, alert_id: str, action: str, detail: dict) -> None:
        conn.execute(text("INSERT INTO tr_monitor_alert_audit (workspace, alert_id, at, action, detail) VALUES (:w, :a, :at, :act, :d)"),
                     {"w": workspace, "a": alert_id, "at": iso(self.clock()), "act": action, "d": json.dumps(detail, sort_keys=True, default=str)})

    def audit_delivery(self, conn, workspace: str, delivery_id: str, event: str, detail: dict) -> None:
        conn.execute(text("INSERT INTO tr_monitor_delivery_audit (workspace, delivery_id, at, event, detail) VALUES (:w, :d, :at, :e, :x)"),
                     {"w": workspace, "d": delivery_id, "at": iso(self.clock()), "e": event, "x": json.dumps(detail, sort_keys=True, default=str)})

    def ensure_workspace(self, conn, workspace: str) -> None:
        """The single admission point for any write under a key: erased keys stay erased, and anonymous minting is bounded."""
        self.assert_live(conn, workspace)
        if not conn.execute(text("SELECT 1 FROM tr_monitor_workspace WHERE workspace = :w"), {"w": workspace}).first():
            if conn.execute(text("SELECT COUNT(*) FROM tr_monitor_workspace")).scalar() >= MAX_WORKSPACES:
                raise MonitorError("WORKSPACE_LIMIT", 429)
            conn.execute(text("INSERT INTO tr_monitor_workspace (workspace, created_at) VALUES (:w, :at)"), {"w": workspace, "at": iso(self.clock())})

    def assert_live(self, conn, workspace: str) -> None:
        """An erased workspace is gone: nothing may write under its key again (a late request must not resurrect it)."""
        if conn.execute(text("SELECT 1 FROM tr_monitor_deletion WHERE workspace = :w"), {"w": workspace}).first():
            raise MonitorError("WORKSPACE_ERASED", 410)

    def erase(self, workspace: str) -> dict:
        """Privacy erasure: tombstone first (hash + time only, and only for a workspace that exists), then remove every row of the workspace including audit trails,
        overwrite the freed pages (secure_delete). Compacting the file is an operator action (``cli compact``), never a per-request cost."""
        counts = {}
        with self.write() as conn:
            if not conn.execute(text("SELECT 1 FROM tr_monitor_workspace WHERE workspace = :w"), {"w": workspace}).first():
                return {t: 0 for t in ERASABLE}
            destinations = [r[0] for r in conn.execute(text("SELECT destination FROM tr_monitor_consent WHERE workspace = :w AND destination IS NOT NULL"), {"w": workspace})]
            conn.exec_driver_sql("PRAGMA secure_delete = ON")
            conn.execute(text("INSERT OR IGNORE INTO tr_monitor_deletion (workspace, deleted_at) VALUES (:w, :at)"), {"w": workspace, "at": iso(self.clock())})
            for table in ERASABLE:
                counts[table] = conn.execute(text(f"DELETE FROM {table} WHERE workspace = :w"), {"w": workspace}).rowcount
        from app.monitoring import delivery
        for destination in destinations:
            for adapter in delivery._ADAPTERS.values():
                adapter.forget(destination)
        return counts


def configured_store() -> MonitorStore:
    if os.getenv("TR_MONITOR_FIXTURE_MODE") != "1":
        raise MonitorError("MONITORING_DISABLED", 403)
    db = os.getenv("TR_MONITOR_DB_PATH")
    if not db or not Path(db).is_absolute() or "public" in Path(db).resolve().parts:
        raise MonitorError("MONITOR_STORE_UNCONFIGURED", 503)
    if not Path(db).exists():
        raise MonitorError("MONITOR_STORE_UNAVAILABLE", 503)
    return MonitorStore(create_engine(f"sqlite:///{db}", poolclass=NullPool, connect_args={"timeout": 5}))
