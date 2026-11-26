#!/usr/bin/env python3
"""Weekly recurring refresh for the confirmation stream (authorised by the owner on 21-22 Nov 2026; installed as a user LaunchAgent by tools/personal/schedule_install.py). It calls the EXISTING command
`./trendradar refresh --yes-contact-yahoo` and adds only the decision of WHETHER the weekly origin can still be recorded as a genuine forecast:

  * the weekly origin is the LAST REGULAR (Monday-Friday, not an exchange holiday) session of an ISO week (backend/app/forecast/tradingcal.py; a holiday Friday makes Thursday the origin); a run may START from the
    moment that session is final (16:00 IST) until the latest moment a run can still FINISH MARGIN minutes before the next regular session's open (09:15 IST): the latest start is open - MARGIN - RUN_BUDGET;
  * outside that window the origin is MISSED: nothing is fetched, nothing is recorded, nothing is backdated; every closed weekly origin that is neither in the journal nor already accounted gets its own
    `ORIGIN_MISSED` line in the log (a wake after several weeks accounts for each of them; a retry adds nothing: the origin is the key);
  * the issuance deadline (open - MARGIN) is passed to the refresh in TR_ISSUE_DEADLINE_UTC and enforced again at the journal write (shadow_run emit refuses to write after it), so a refresh that runs past its budget
    cannot produce a late record; the run then ends NOT_RECORDED and the origin is accounted MISSED;
  * a midweek wake (the latest final session is not the last regular session of its week) never creates a midweek origin.
Every invocation appends lines to private-data/research/scheduled-refresh-log.ndjson. The Mac being asleep at the scheduled time means launchd starts the job at wake: the same rules then decide. The schedule is in the
Mac's LOCAL time; the decision is always in IST, and a local zone other than IST is logged as a warning (the job would then fire at another IST time, still safely inside the same decision rules)."""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402
from app.forecast import tradingcal as TC          # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
MARGIN = dt.timedelta(minutes=45)                  # the record must be written at least this long before the next open
RUN_BUDGET = dt.timedelta(minutes=120)             # the refresh takes about 70-90 minutes (scan, history re-fetch, delivery files, announcements, up to 200 integrated-filing lists, journal); a run that could not finish in time is not started
FIRST_ORIGIN = dt.date(2026, 11, 20)               # the first strictly prospective origin of the confirmation stream (preregistration-confirm-dist-v1.json)
HOME = trhome.root()                    # fail-closed single root (trhome.py)
RESEARCH = HOME / "private-data/research"
LOG = RESEARCH / "scheduled-refresh-log.ndjson"
LOCK = RESEARCH / ".scheduled-refresh.lock"
PY = ROOT / "backend/.venv312/bin/python"
LAUNCHER = ROOT / "trendradar"


def load_calendar(refresh: bool = False) -> TC.Calendar:
    """the stored exchange calendar (refreshed first when asked; a failed refresh keeps the stored one); the weekday rule when none exists."""
    if refresh:
        try:
            import nse_calendar_sync as CS
            CS.run()
        except Exception:       # noqa: BLE001
            pass
    return TC.load_default() or TC.WEEKDAY_ONLY


def window(origin: dt.date, cal: TC.Calendar) -> dict:
    opened = cal.open_after(origin)
    deadline = opened - MARGIN
    return {"entry_open": opened, "deadline": deadline, "latest_start": deadline - RUN_BUDGET}


def decide(now: dt.datetime, recorded_origins: set[str], cal: TC.Calendar | None = None) -> dict:
    """pure decision. RUN | SKIP | MISSED with a reason; `now` is any aware datetime."""
    cal = cal or TC.WEEKDAY_ONLY
    n = now.astimezone(IST)
    exp = cal.last_final_session(n)
    origin = cal.week_origin(exp)
    w = window(exp, cal)
    out = {"now_ist": n.isoformat(timespec="minutes"), "expected_session": exp.isoformat(), "weekday": exp.strftime("%A"), "week_origin": origin.isoformat() if origin else None,
           "calendar_covers_next_open": cal.covers(w["entry_open"].date()), "entry_open_ist": w["entry_open"].isoformat(timespec="minutes"), "deadline_ist": w["deadline"].isoformat(timespec="minutes"),
           "latest_start_ist": w["latest_start"].isoformat(timespec="minutes")}
    if origin != exp:
        late = origin is not None and origin > exp
        return {**out, "decision": "SKIP", "reason": (f"the latest final session ({exp.isoformat()}, {out['weekday']}) is not the last regular session of its week ({origin.isoformat() if origin else 'none'} is still to come): a midweek origin is never created"
                                                      if late else "the week has no regular session")}
    if exp.isoformat() in recorded_origins:
        return {**out, "decision": "SKIP", "reason": f"the weekly origin {exp.isoformat()} is already in the distribution journal"}
    if n >= w["latest_start"]:
        return {**out, "decision": "MISSED", "reason": f"the entry open ({out['entry_open_ist']}) is too close or has passed (a run started after {w['latest_start'].strftime('%a %H:%M')} IST cannot finish in time): a record now could not be prospective, so nothing is fetched or recorded"}
    return {**out, "decision": "RUN", "reason": "inside the window: the session is final and the next entry open is still far enough ahead"}


def week_origins(first: dt.date, upto: dt.date, cal: TC.Calendar) -> list[dt.date]:
    """the weekly origins (last regular session of each ISO week) from the week of `first` up to and including `upto`."""
    out, monday = [], first - dt.timedelta(days=first.weekday())
    while monday <= upto:
        o = cal.week_origin(monday)
        if o is not None and first <= o <= upto:
            out.append(o)
        monday += dt.timedelta(days=7)
    return out


def recorded_origins(journal: Path | None = None) -> set[str]:
    p = (journal or RESEARCH / "shadow") / "distribution-forecasts.ndjson"
    out: set[str] = set()
    try:
        for line in p.read_text().splitlines():
            b = json.loads(line)["body"]
            if b.get("kind") == "DIST_PREDICTION" and b.get("evidence_grade") == "PROSPECTIVE_SHADOW":
                out.add(b["origin_session"])
    except (OSError, ValueError, KeyError):
        pass
    return out


def read_log(log: Path | None = None) -> list[dict]:
    out = []
    try:
        for line in (log or LOG).read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return out


def append_log(entry: dict, log: Path | None = None) -> None:
    log = log or LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")


def account_missed(now: dt.datetime, cal: TC.Calendar, recorded: set[str], log: Path | None = None, first: dt.date = FIRST_ORIGIN) -> list[dict]:
    """append one ORIGIN_MISSED line for every weekly origin whose window has closed and that is neither in the journal nor already accounted. Idempotent: the origin is the key, so a retry, a second wake
    or a run that ended NOT_RECORDED adds each missed origin exactly once. Returns the lines written."""
    n = now.astimezone(IST)
    seen = {e["origin"] for e in read_log(log) if e.get("kind") == "ORIGIN_MISSED"}
    done = []
    for o in week_origins(first, cal.last_final_session(n), cal):
        w = window(o, cal)
        if n < w["latest_start"] or o.isoformat() in recorded or o.isoformat() in seen:
            continue
        line = {"kind": "ORIGIN_MISSED", "origin": o.isoformat(), "decided_utc": now.astimezone(dt.timezone.utc).isoformat(timespec="seconds"), "entry_open_ist": w["entry_open"].isoformat(timespec="minutes"),
                "latest_start_ist": w["latest_start"].isoformat(timespec="minutes"), "reason": "no genuine pre-entry record exists for this weekly origin and its window has closed: it stays a missed origin and is never backdated"}
        append_log(line, log)
        done.append(line)
    return done


def app_state() -> dict:
    r = subprocess.run([str(LAUNCHER), "status", "--json"], capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {}


def journal_result(expected: str) -> dict:
    out = {"journal_step": None, "dist_origin_recorded": None}
    try:
        st = json.loads((RESEARCH / "sync-status.json").read_text())["steps"]
        out["journal_step"] = {"status": st["journal"]["status"], "last_event_time": st["journal"].get("last_event_time"), "error": st["journal"].get("error")}
        out["steps"] = {k: v["status"] for k, v in st.items()}
    except (OSError, ValueError, KeyError):
        pass
    out["dist_origin_recorded"] = expected in recorded_origins()
    return out


def local_zone_warning() -> str | None:
    off = dt.datetime.now().astimezone().utcoffset()
    return None if off == dt.timedelta(hours=5, minutes=30) else f"the Mac's local time zone is UTC{off} (not IST): the Friday 18:30 slot fires at another IST time; decisions are still made in IST"


def run(now: dt.datetime, dry_run: bool = False, cal: TC.Calendar | None = None) -> dict:
    cal = cal if cal is not None else load_calendar(refresh=not dry_run)
    rec = recorded_origins()
    d = decide(now, rec, cal)
    entry = {**d, "kind": "RUN_DECISION", "decided_utc": now.astimezone(dt.timezone.utc).isoformat(timespec="seconds"), "dry_run": dry_run, "pid": os.getpid(), "calendar": "stored NSE holiday master" if cal.years else "weekday fallback (no stored calendar)"}
    warn = local_zone_warning()
    if warn:
        entry["warning"] = warn
    if d["decision"] != "RUN" or dry_run:
        if dry_run and d["decision"] == "RUN":
            entry["decision"] = "WOULD_RUN"
        append_log(entry)
        if not dry_run:
            entry["origins_accounted_missed"] = [m["origin"] for m in account_missed(now, cal, rec)]
        return entry
    RESEARCH.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "w") as lk:
        try:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            entry.update(decision="SKIP", reason="another scheduled refresh is already running")
            append_log(entry)
            return entry
        # every EARLIER closed origin that was never recorded is accounted now; the current one is still open
        entry["origins_accounted_missed"] = [m["origin"] for m in account_missed(now, cal, rec)]
        st = app_state()
        was_running = bool(st.get("running"))
        mode = st.get("frontend_mode") or "prod"
        if was_running:
            subprocess.run([str(LAUNCHER), "stop"], capture_output=True)
        deadline_utc = dt.datetime.fromisoformat(d["deadline_ist"]).astimezone(dt.timezone.utc)
        r = subprocess.run([str(LAUNCHER), "refresh", "--yes-contact-yahoo"], capture_output=True, text=True, env={**os.environ, "TR_ISSUE_DEADLINE_UTC": deadline_utc.isoformat(timespec="seconds")})
        finished = dt.datetime.now(IST)
        entry.update(refresh_rc=r.returncode, finished_ist=finished.isoformat(timespec="minutes"), **journal_result(d["expected_session"]))
        entry["finished_inside_window"] = finished < dt.datetime.fromisoformat(d["deadline_ist"])
        entry["outcome"] = "RECORDED" if entry["dist_origin_recorded"] and entry["finished_inside_window"] else ("FAILED" if r.returncode != 0 else "NOT_RECORDED")
        if was_running:
            rs = subprocess.run([str(LAUNCHER), "start", "--detach", "--frontend", mode if mode in ("prod", "dev") else "prod"], capture_output=True, text=True)
            entry["app_restarted"] = rs.returncode == 0
        append_log(entry)
        if entry["outcome"] != "RECORDED":                                # the origin could not be recorded: it is accounted as missed once its window has closed (now, if the run ended past it)
            account_missed(finished, cal, recorded_origins())
        return entry


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", help="ISO time (with offset) to decide at: only for explaining or testing the decision; implies --dry-run")
    ap.add_argument("--dry-run", action="store_true", help="decide and log, never fetch or record")
    a = ap.parse_args()
    now = dt.datetime.fromisoformat(a.now) if a.now else dt.datetime.now(IST)
    out = run(now, dry_run=a.dry_run or bool(a.now))
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
