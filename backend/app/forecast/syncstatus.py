"""Sync-status contract (docs/forecasting/final-plan/DATA_REFRESH_AND_ANNOUNCEMENTS_PLAN.md): one small JSON file says which inputs of the forecast are fresh. The writer merges one step at a time and replaces the
file atomically; the reader is an allow-list that never raises: a missing, corrupt or oddly shaped file reads as UNKNOWN for every step, so the application can never present a forecast as fully refreshed because a
status file was lost."""
from __future__ import annotations

import json
from pathlib import Path

from .announce_store import _atomic_write

SCHEMA = "TR_SYNC_STATUS_V1"
STEPS = ("prices", "history", "mto", "announcements", "earnings", "journal")
STATES = ("OK", "STALE", "FAILED", "SKIPPED", "UNKNOWN")
FIELDS = ("status", "started_utc", "finished_utc", "rows_added", "last_event_time", "coverage_through", "coverage", "error", "version", "invocation", "expected_session")      # invocation / expected_session: which run wrote the step and against which completed exchange session (audit I12)


def _clean(step: dict) -> dict:
    out = {k: step.get(k) for k in FIELDS}
    if out["status"] not in STATES:
        out["status"] = "UNKNOWN"
    for k in ("started_utc", "finished_utc", "last_event_time", "coverage_through", "version", "invocation", "expected_session"):
        if out[k] is not None:
            out[k] = str(out[k])[:64]
    if out["error"] is not None:
        out["error"] = str(out["error"])[:200]
    for k in ("rows_added",):
        if not isinstance(out[k], (int, float)) or isinstance(out[k], bool):
            out[k] = None
    if not isinstance(out["coverage"], (int, float)) or isinstance(out["coverage"], bool):
        out["coverage"] = None
    return out


def read(path: Path) -> dict:
    steps = {s: _clean({"status": "UNKNOWN"}) for s in STEPS}
    updated = None
    try:
        d = json.loads(Path(path).read_text())
        if d.get("schema") == SCHEMA and isinstance(d.get("steps"), dict):
            for s in STEPS:
                if isinstance(d["steps"].get(s), dict):
                    steps[s] = _clean(d["steps"][s])
            updated = str(d.get("updated_utc"))[:64] if d.get("updated_utc") else None
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return {"schema": SCHEMA, "updated_utc": updated, "steps": steps}


def write_step(path: Path, step: str, now_utc: str, **fields) -> dict:
    if step not in STEPS:
        raise ValueError(f"unknown step {step!r}")
    cur = read(path)
    cur["steps"][step] = _clean({**cur["steps"][step], **fields})
    cur["updated_utc"] = now_utc
    _atomic_write(Path(path), json.dumps(cur, indent=1, allow_nan=False).encode())
    return cur


# allowed lag in sessions behind the expected session, by step. Prices, history and the journal origin must reach the expected session; delivery files are published later in the evening, so one session is allowed.
SLA_SESSIONS = {"prices": 0, "history": 0, "journal": 0, "mto": 1, "announcements": 0, "earnings": 1}
MAX_UNDATED_AGE_DAYS = 2


def apply_freshness(status: dict, now: "dt.datetime", calendar=None) -> dict:
    """downgrade a step recorded OK to STALE when its data does not reach the expected session (session-aware SLA; amendment AMD-05). The date compared is `coverage_through` when present (announcements: the watermark of a
    complete query, so a quiet day is not stale), else `last_event_time`. A step with no date is judged by the age of its completion (MAX_UNDATED_AGE_DAYS). The record itself is never edited, only the view."""
    import datetime as dt

    from . import sessions as SE
    now = now.astimezone(dt.timezone.utc)
    exp = SE.expected_session(now, calendar)
    out = {**status, "steps": {}}
    for k, v in status["steps"].items():
        s = dict(v)
        if s["status"] == "OK":
            d = SE.parse_date(s.get("coverage_through") or s.get("last_event_time"))
            if d is not None:
                behind = SE.sessions_behind(d, exp, calendar)
                if behind > SLA_SESSIONS.get(k, 0):
                    s["status"], s["error"] = "STALE", f"data reaches {d.isoformat()}, expected session {exp.isoformat()} ({behind} session(s) behind)"
            else:
                try:
                    fin = dt.datetime.fromisoformat(str(s["finished_utc"]).replace("Z", "+00:00"))
                    if (now - fin).days >= MAX_UNDATED_AGE_DAYS:
                        s["status"], s["error"] = "STALE", f"no data date recorded; last completed {(now - fin).days} days ago"
                except (ValueError, TypeError):
                    s["status"], s["error"] = "STALE", "no completion time or data date recorded"
        out["steps"][k] = s
    return out
