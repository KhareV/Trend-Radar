#!/usr/bin/env python3
"""Installs, inspects and removes the ONE recurring job that runs the weekly confirmation refresh (tools/personal/scheduled_refresh.py): a user LaunchAgent `com.trendradar.weekly-refresh`, every Friday 18:30 local time
(the Mac's zone must be Asia/Kolkata: launchd reads calendar times in local time). Authorised by the owner on 21 Nov 2026 (it contacts Yahoo Finance and the public NSE archive once a week through the existing
`./trendradar refresh --yes-contact-yahoo`). Idempotent: installing again replaces the same label, so there is never a duplicate job; a job of another label that runs the same wrapper is reported and refused.
  schedule_install.py install | status | next | uninstall"""
from __future__ import annotations

import datetime as dt
import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
LABEL = "com.trendradar.weekly-refresh"
AGENTS = Path.home() / "Library/LaunchAgents"
PLIST = AGENTS / f"{LABEL}.plist"
LOGS = Path.home() / "Library/Application Support/TrendRadar/logs"
IST = ZoneInfo("Asia/Kolkata")
WEEKDAY, HOUR, MINUTE = 5, 18, 30                  # launchd: 0/7 = Sunday ... 5 = Friday
WRAPPER = ROOT / "tools/personal/scheduled_refresh.py"
PY = ROOT / "backend/.venv312/bin/python"


def plist_dict() -> dict:
    return {"Label": LABEL, "ProgramArguments": ["/usr/bin/caffeinate", "-i", str(PY), str(WRAPPER)], "WorkingDirectory": str(ROOT),
            "StartCalendarInterval": {"Weekday": WEEKDAY, "Hour": HOUR, "Minute": MINUTE}, "RunAtLoad": False,
            "StandardOutPath": str(LOGS / "scheduled-refresh.out.log"), "StandardErrorPath": str(LOGS / "scheduled-refresh.err.log"),
            "EnvironmentVariables": {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin", "PYTHONUNBUFFERED": "1", "AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1"},
            "ProcessType": "Background", "LowPriorityIO": False, "ExitTimeOut": 30, "AbandonProcessGroup": True}      # the app the wrapper restarts after the refresh must outlive the job


def next_fire(now: dt.datetime) -> dt.datetime:
    """the next Friday 18:30 (Asia/Kolkata) strictly after `now`."""
    n = now.astimezone(IST)
    d = n.date() + dt.timedelta(days=(4 - n.weekday()) % 7)
    t = dt.datetime.combine(d, dt.time(HOUR, MINUTE), tzinfo=IST)
    return t if t > n else t + dt.timedelta(days=7)


def local_zone_ok() -> bool:
    return dt.datetime.now().astimezone().utcoffset() == dt.timedelta(hours=5, minutes=30)


def uid() -> int:
    return os.getuid()


def launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def other_jobs() -> list[str]:
    """loaded jobs other than ours that mention the wrapper or the refresh (a duplicate would run the same weekly refresh twice)."""
    out = []
    for f in AGENTS.glob("*.plist"):
        if f == PLIST:
            continue
        try:
            d = plistlib.loads(f.read_bytes())
        except Exception:       # noqa: BLE001
            continue
        txt = json.dumps(d.get("ProgramArguments", []))
        if "scheduled_refresh.py" in txt or ("trendradar" in txt and "refresh" in txt):
            out.append(f.name)
    return out


def install() -> int:
    if not local_zone_ok():
        print("The Mac's time zone is not Asia/Kolkata: launchd reads calendar times in local time, so the Friday 18:30 IST slot would be wrong. Not installed.", file=sys.stderr)
        return 1
    dup = other_jobs()
    if dup:
        print(f"Another job already runs the refresh: {dup}. Not installed (no duplicate jobs).", file=sys.stderr)
        return 1
    AGENTS.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps(plist_dict()))
    PLIST.chmod(0o644)
    if launchctl("print", f"gui/{uid()}/{LABEL}").returncode == 0:
        launchctl("bootout", f"gui/{uid()}/{LABEL}")           # replace the same label: never two copies
    r = launchctl("bootstrap", f"gui/{uid()}", str(PLIST))
    if r.returncode != 0:
        print("launchctl bootstrap failed:", r.stderr.strip(), file=sys.stderr)
        return 1
    return status()


def status() -> int:
    loaded = launchctl("print", f"gui/{uid()}/{LABEL}")
    nf = next_fire(dt.datetime.now(IST))
    d = {"label": LABEL, "plist": str(PLIST), "plist_exists": PLIST.exists(), "loaded": loaded.returncode == 0, "schedule": "every Friday 18:30 Asia/Kolkata", "next_run_ist": nf.isoformat(timespec="minutes"),
         "next_run_local_weekday": nf.strftime("%A"), "other_jobs_running_the_refresh": other_jobs()}
    if loaded.returncode == 0:
        for line in loaded.stdout.splitlines():
            s = line.strip()
            if s.startswith(("state =", "runs =", "last exit code =", "path =")) or "Weekday" in s or "Hour" in s or "Minute" in s:
                d.setdefault("launchctl", []).append(s)
    print(json.dumps(d, indent=1))
    return 0 if d["loaded"] else 1


def uninstall() -> int:
    launchctl("bootout", f"gui/{uid()}/{LABEL}")
    PLIST.unlink(missing_ok=True)
    print(json.dumps({"label": LABEL, "removed": not PLIST.exists(), "loaded": launchctl("print", f"gui/{uid()}/{LABEL}").returncode == 0}))
    return 0


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "install":
        return install()
    if cmd == "uninstall":
        return uninstall()
    if cmd == "next":
        print(next_fire(dt.datetime.now(IST)).isoformat(timespec="minutes"))
        return 0
    return status()


if __name__ == "__main__":
    raise SystemExit(main())
