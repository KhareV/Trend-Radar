#!/usr/bin/env python3
"""Unattended finish of the earnings pilot once the document collection has completed: wait for the collector process (by PID, never by pattern), rebuild the parsed records and the coverage report, run the registered v11
study (preregistration-long-v11-earnings.json), write the context-study summary, journal the earnings candidate (shadow_run emit + score). Each step is recorded in earnings/pipeline-state.json; a failed step stops the
pipeline and says so (nothing is skipped silently). The collection must have ended WITHOUT a block (status 'done' in its log); a stopped collection is reported, not studied. Local files only."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
PY = ROOT / "backend" / ".venv312" / "bin" / "python"
STATE = RES / "earnings" / "pipeline-state.json"


def note(step: str, status: str, **kw) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    d = json.loads(STATE.read_text()) if STATE.exists() else {}
    d[step] = {"status": status, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **kw}
    STATE.write_text(json.dumps(d, indent=1))
    print(time.strftime("%H:%M:%S"), step, status, kw, flush=True)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def run(step: str, cmd: list[str]) -> bool:
    note(step, "RUNNING")
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(ROOT))
    if r.returncode != 0:
        note(step, "FAILED", rc=r.returncode, tail=(r.stderr.strip().splitlines() or r.stdout.strip().splitlines() or ["?"])[-1][:200])
        return False
    note(step, "OK")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--collector-pid", type=int, default=0, help="wait for this collector process first; 0 = the collection already ended (its log must end with 'done N')")
    a = ap.parse_args()
    while a.collector_pid > 0 and alive(a.collector_pid):
        time.sleep(30)
    log = (RES / "nse-results-docs" / "collector.log").read_text().strip().splitlines()
    if not log or not log[-1].startswith("done"):
        note("collection", "NOT_COMPLETE", last=log[-1][:160] if log else "")
        return 2
    note("collection", "OK", last=log[-1][:80])
    if not run("build_records", [str(PY), "tools/personal/earn_build.py"]):
        return 3
    if not run("study_v11", [str(PY), "tools/personal/long_v11_earnings.py", str(RES / "v11")]):
        return 4
    if not run("context_report", [str(PY), "tools/personal/context_report.py"]):
        return 5
    run_dir = sorted(RES.glob("long-2*"))[-1]
    if not run("journal_emit", [str(PY), "tools/personal/shadow_run.py", "emit", "--run", str(run_dir)]):
        return 6
    run("journal_score", [str(PY), "tools/personal/shadow_run.py", "score"])
    run("write_results_section", [str(PY), "tools/personal/earn_summary.py"])
    note("pipeline", "DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
