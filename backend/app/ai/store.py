"""Additive, disposable operational SQLite for P19: bounded sessions (compiled plans only) and usage/spend metadata.

Stored: random identifiers, versions, counts, statuses, synthetic micro-unit costs and the compiled plan (pins, ids, cutoffs).
NEVER stored: questions, analyst notes, prompts, source text, quotes, answers, credentials. Sessions are deletable; usage rows are
append-only (terminal rows are immutable) so deleting a session cannot reset a spend or rate counter. Upgrade/downgrade are explicit
operator actions (no production startup migration); downgrade is logical and keeps every row.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.ai import policy

SCHEMA = "P19"
PREFIX = "tr_assistant_"


class StoreError(ValueError):
    def __init__(self, code: str, status: int = 503):
        super().__init__(code)
        self.code, self.status = code, status


TABLES = {
    "state": "CREATE TABLE IF NOT EXISTS tr_assistant_state (seq INTEGER PRIMARY KEY AUTOINCREMENT, version TEXT NOT NULL, active INTEGER NOT NULL, at TEXT NOT NULL)",
    "session": ("CREATE TABLE IF NOT EXISTS tr_assistant_session (session_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, plan_hash TEXT NOT NULL, plan_json TEXT NOT NULL, mode TEXT NOT NULL, "
                "retain INTEGER NOT NULL, ai_consented INTEGER NOT NULL, workspace_consented INTEGER NOT NULL, context_cutoff TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, "
                "answers INTEGER NOT NULL DEFAULT 0, cited_json TEXT NOT NULL DEFAULT '[]')"),
    "usage": ("CREATE TABLE IF NOT EXISTS tr_assistant_usage (usage_id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL, ai_mode TEXT NOT NULL, provider_id TEXT NOT NULL, "
              "model_version TEXT, prompt_version TEXT NOT NULL, policy_version TEXT NOT NULL, planner_version TEXT NOT NULL, tool_calls INTEGER NOT NULL DEFAULT 0, "
              "evidence_items INTEGER NOT NULL DEFAULT 0, claims INTEGER NOT NULL DEFAULT 0, input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, "
              "reserved_micros INTEGER NOT NULL, cost_micros INTEGER NOT NULL DEFAULT 0, day TEXT NOT NULL, month TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, "
              "settled_at TEXT)"),
}
INDEXES = ("CREATE INDEX IF NOT EXISTS ix_assistant_usage_created ON tr_assistant_usage (created_at)",
           "CREATE INDEX IF NOT EXISTS ix_assistant_usage_day ON tr_assistant_usage (day, status)",
           "CREATE INDEX IF NOT EXISTS ix_assistant_session_expiry ON tr_assistant_session (expires_at)")
TRIGGERS = {
    "tr_p19_usage_no_delete": "CREATE TRIGGER tr_p19_usage_no_delete BEFORE DELETE ON tr_assistant_usage BEGIN SELECT RAISE(ABORT, 'P19 usage is append-only'); END",
    "tr_p19_usage_terminal": ("CREATE TRIGGER tr_p19_usage_terminal BEFORE UPDATE ON tr_assistant_usage WHEN OLD.status <> 'RESERVED' "
                              "BEGIN SELECT RAISE(ABORT, 'P19 settled usage is immutable'); END"),
    "tr_p19_usage_locked": ("CREATE TRIGGER tr_p19_usage_locked BEFORE UPDATE ON tr_assistant_usage WHEN NEW.usage_id IS NOT OLD.usage_id OR NEW.kind IS NOT OLD.kind OR NEW.day IS NOT OLD.day "
                            "OR NEW.month IS NOT OLD.month OR NEW.reserved_micros IS NOT OLD.reserved_micros OR NEW.created_at IS NOT OLD.created_at OR NEW.expires_at IS NOT OLD.expires_at "
                            "BEGIN SELECT RAISE(ABORT, 'P19 usage identity and reservation are immutable'); END"),
    "tr_p19_state_no_update": "CREATE TRIGGER tr_p19_state_no_update BEFORE UPDATE ON tr_assistant_state BEGIN SELECT RAISE(ABORT, 'P19 state log is append-only'); END",
    "tr_p19_state_no_delete": "CREATE TRIGGER tr_p19_state_no_delete BEFORE DELETE ON tr_assistant_state BEGIN SELECT RAISE(ABORT, 'P19 state log is append-only'); END",
}
EXPECTED_TRIGGERS = {name: " ".join(sql.split()) for name, sql in TRIGGERS.items()}


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def parse(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def new_id(prefix: str, nbytes: int) -> str:
    return f"{prefix}_{secrets.token_hex(nbytes)}"


class AssistantStore:
    def __init__(self, path: str | Path, *, fault=None):
        self.path = str(path)
        self.fault = fault                                    # test hook: raise inside the upgrade transaction to prove atomic rollback

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write(self):
        """One serialised write transaction (BEGIN IMMEDIATE); a competing writer waits and then sees the committed state."""
        self.require_active()
        with self.connect() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                raise StoreError("STORE_UNAVAILABLE") from exc
            try:
                self._require_active_connection(conn)  # recheck AFTER acquiring the writer lock: a downgrade may have won the race
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    # ---- schema -------------------------------------------------------------------------------------------
    def foreign_tables(self, conn) -> list[str]:
        return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'") if not r[0].startswith(PREFIX)]

    def upgrade(self) -> None:
        with self.connect() as conn:
            if self.foreign_tables(conn):
                raise StoreError("FOREIGN_TABLES_PRESENT")
            conn.execute("BEGIN IMMEDIATE")
            try:
                for name, in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'tr_p19_%'").fetchall():
                    conn.execute(f'DROP TRIGGER IF EXISTS "{name}"')
                for sql in (*TABLES.values(), *INDEXES):
                    conn.execute(sql)
                if self.fault:
                    self.fault("after-tables")
                for sql in TRIGGERS.values():
                    conn.execute(sql)
                last = conn.execute("SELECT active FROM tr_assistant_state WHERE version = ? ORDER BY seq DESC LIMIT 1", (SCHEMA,)).fetchone()
                if last is None or last[0] != 1:
                    conn.execute("INSERT INTO tr_assistant_state (version, active, at) VALUES (?, 1, ?)", (SCHEMA, iso(policy.now())))
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def downgrade(self) -> None:
        """Logical rollback: an inactive marker; every row is kept and every reader answers 503 until a new upgrade."""
        with self.connect() as conn:
            if "tr_assistant_state" not in {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
                return
            conn.execute("BEGIN IMMEDIATE")
            try:
                last = conn.execute("SELECT active FROM tr_assistant_state WHERE version = ? ORDER BY seq DESC LIMIT 1", (SCHEMA,)).fetchone()
                if last is not None and last[0] == 1:
                    conn.execute("INSERT INTO tr_assistant_state (version, active, at) VALUES (?, 0, ?)", (SCHEMA, iso(policy.now())))
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def state(self) -> str:
        try:
            with self.connect() as conn:
                if "tr_assistant_state" not in {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
                    return "NOT_INITIALISED"
                last = conn.execute("SELECT active FROM tr_assistant_state WHERE version = ? ORDER BY seq DESC LIMIT 1", (SCHEMA,)).fetchone()
        except sqlite3.DatabaseError as exc:
            raise StoreError("STORE_UNAVAILABLE") from exc
        return "ACTIVE" if last is not None and last[0] == 1 else "DISABLED"

    def _require_active_connection(self, conn) -> None:
        last = conn.execute("SELECT active FROM tr_assistant_state WHERE version = ? ORDER BY seq DESC LIMIT 1", (SCHEMA,)).fetchone()
        if last is None or last[0] != 1:
            raise StoreError("STORE_UNAVAILABLE")
        found = {r[0]: " ".join((r[1] or "").split()) for r in conn.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'")}
        if any(found.get(name) != sql for name, sql in EXPECTED_TRIGGERS.items()) or any(n.startswith("tr_p19_") and n not in EXPECTED_TRIGGERS for n in found):
            raise StoreError("STORE_TAMPERED")

    def require_active(self) -> None:
        if self.state() != "ACTIVE":
            raise StoreError("STORE_UNAVAILABLE")
        with self.connect() as conn:
            self._require_active_connection(conn)

    # ---- sessions -----------------------------------------------------------------------------------------
    def purge_expired(self, conn, at: datetime) -> int:
        return conn.execute("DELETE FROM tr_assistant_session WHERE expires_at <= ?", (iso(at),)).rowcount

    def create_session(self, *, plan_id: str, plan_hash: str, plan: dict, mode: str, retain: bool, ai_consented: bool, workspace_consented: bool, context_cutoff: datetime,
                       ttl_seconds: int, max_sessions: int) -> tuple[str, datetime, datetime]:
        at = policy.now()
        session_id = new_id("ses", 16)
        with self.write() as conn:
            self.purge_expired(conn, at)
            if conn.execute("SELECT COUNT(*) FROM tr_assistant_session").fetchone()[0] >= max_sessions:
                raise StoreError("SESSION_LIMIT", 429)
            conn.execute("INSERT INTO tr_assistant_session (session_id, plan_id, plan_hash, plan_json, mode, retain, ai_consented, workspace_consented, context_cutoff, created_at, expires_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (session_id, plan_id, plan_hash, json.dumps(plan, sort_keys=True, separators=(",", ":"), default=str), mode, int(retain), int(ai_consented),
                                                              int(workspace_consented), iso(context_cutoff), iso(at), iso(at + timedelta(seconds=ttl_seconds))))
        return session_id, at, at + timedelta(seconds=ttl_seconds)

    def get_session(self, session_id: str) -> dict:
        at = policy.now()
        self.require_active()
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM tr_assistant_session WHERE session_id = ?", (session_id,)).fetchone()
        if row is None:
            raise StoreError("SESSION_NOT_FOUND", 404)
        if parse(row["expires_at"]) <= at:
            self.delete_session(session_id)
            raise StoreError("SESSION_EXPIRED", 410)
        return dict(row)

    def delete_session(self, session_id: str) -> bool:
        with self.write() as conn:
            return conn.execute("DELETE FROM tr_assistant_session WHERE session_id = ?", (session_id,)).rowcount > 0

    def claim_answer(self, session_id: str, maximum: int) -> None:
        """Atomic admission: concurrent calls cannot exceed a session's answer/opt-out bound."""
        with self.write() as conn:
            row = conn.execute("SELECT expires_at, answers FROM tr_assistant_session WHERE session_id = ?", (session_id,)).fetchone()
            if row is None:
                raise StoreError("SESSION_NOT_FOUND", 404)
            if parse(row["expires_at"]) <= policy.now():
                raise StoreError("SESSION_EXPIRED", 410)
            if row["answers"] >= maximum:
                raise StoreError("ALREADY_ANSWERED", 409)
            conn.execute("UPDATE tr_assistant_session SET answers = answers + 1 WHERE session_id = ?", (session_id,))

    def record_answer(self, session_id: str, cited: list[str]) -> None:
        with self.write() as conn:
            changed=conn.execute("UPDATE tr_assistant_session SET cited_json = ? WHERE session_id = ?", (json.dumps(sorted(set(cited))[:64]), session_id)).rowcount
            if changed != 1:
                raise StoreError("SESSION_NOT_FOUND",404)

    def active_sessions(self) -> int:
        at = policy.now()
        self.require_active()
        with self.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM tr_assistant_session WHERE expires_at > ?", (iso(at),)).fetchone()[0]

    def wipe_sessions(self) -> int:
        """Operator rollback / retention action: removes every session; usage and spend rows remain."""
        with self.write() as conn:
            return conn.execute("DELETE FROM tr_assistant_session").rowcount


def configured_store() -> AssistantStore:
    db = os.getenv("TR_ASSISTANT_DB_PATH")
    if not db or not Path(db).is_absolute() or any(p.casefold() in ("public", "static") for p in Path(db).resolve().parts):
        raise StoreError("STORE_UNAVAILABLE")
    if not Path(db).is_file():
        raise StoreError("STORE_UNAVAILABLE")
    return AssistantStore(db)
