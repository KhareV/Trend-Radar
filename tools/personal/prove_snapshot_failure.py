#!/usr/bin/env python3
"""Fault injection for input retention (mandate task of 22 Nov 2026), through the NORMAL issuance path with a DISPOSABLE journal and the real provider history (read only).
 A. retention FAILS (the journal's `inputs` path is a regular file, so no blob can be written): the weekly emit must still issue every record, every record must state the failure,
    the replay status must read SNAPSHOT_FAILED, the refresh step note must say so, and the stock view must carry the status;
 B. retention SUCCEEDS: in a FRESH process (a restart) the replay status resolves to the retained manifest and all its blobs (RETAINED_VERIFIED); removing one blob makes it RETAINED_INCOMPLETE.
Usage: backend/.venv312/bin/python tools/personal/prove_snapshot_failure.py [--workdir DIR]   (two emits, about 90 s; writes DIR/snapshot-failure-report.json)"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = str(ROOT / "backend/.venv312/bin/python")
SR = str(ROOT / "tools/personal/shadow_run.py")
BASE = Path.home() / "Library/Application Support/TrendRadar/private-data/research"


def sh(args, env=None):
    return subprocess.run(args, capture_output=True, text=True, env={**os.environ, **(env or {})})


def jtail(text):                        # the last top-level JSON object (a "input snapshot <sha> {cost}" line may precede it)
    start = text.rfind("\n{")
    return json.loads(text[(0 if start < 0 else start + 1):])


def status_in_fresh_process(journal: Path, origin: str) -> dict:
    code = f"import sys; sys.path.insert(0, {str(ROOT / 'backend')!r}); from app.forecast import replaystatus as R; import json; print(json.dumps({{'origin': R.for_origin(__import__('pathlib').Path({str(journal)!r}), {origin!r}), 'summary': R.summary(__import__('pathlib').Path({str(journal)!r}))}}))"
    return json.loads(sh([PY, "-c", code]).stdout.strip().splitlines()[-1])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", type=Path, default=Path("/private/tmp/trendradar-snapshot-failure"))
    a = ap.parse_args()
    W = a.workdir
    if W.exists():
        shutil.rmtree(W)
    W.mkdir(parents=True)
    run = sorted(BASE.glob("long-2*"))[0]
    rep: dict = {}
    # A. retention fails
    JA = W / "journal-failed"
    JA.mkdir()
    (JA / "inputs").write_text("not a directory: blob writes must fail")
    r = sh([PY, SR, "emit", "--run", str(run), "--journal", str(JA)])
    out = jtail(r.stdout) if "{" in r.stdout else {}
    origin = out.get("origin") or next(l for l in r.stdout.splitlines() if l.startswith("origin")).split()[1]
    recs = [json.loads(l)["body"] for l in (JA / "predictions.ndjson").read_text().splitlines()] if (JA / "predictions.ndjson").exists() else []
    stated = [b for b in recs if b.get("origin_session") == origin]
    sys.path.insert(0, str(ROOT / "tools/personal"))
    import refresh_all
    rep["A_retention_fails"] = {
        "emit_exit_code": r.returncode, "stderr_line": next((l for l in r.stderr.splitlines() if "NOT retained" in l), None)[:200] if "NOT retained" in r.stderr else None,
        "records_written": out.get("records_written"), "price_records_for_origin": len(stated), "every_record_states_failure": bool(stated) and all(str(b.get("input_snapshot", "")).startswith("FAILED") and b.get("input_manifest_sha256") is None for b in stated),
        "display_file_kept": (JA / "displays" / f"forecast-{origin}.json").is_file(), "emit_result_snapshot": out.get("input_snapshot"),
        "refresh_step_note": refresh_all.snapshot_note(out), "replay_status": status_in_fresh_process(JA, origin)["origin"],
        "grade_of_first_record": stated[0].get("evidence_grade") if stated else None}
    # stock view carries the status
    code = f'''
import os, sys, json, datetime
sys.path.insert(0, {str(ROOT / "backend")!r})
os.environ["TR_SHADOW_JOURNAL"] = {str(JA)!r}; os.environ["TR_FORECAST_CURRENT"] = {str(JA / "forecast-current.json")!r}
from app.forecast import service
d = service.stock_forecast("RELIANCE", now=datetime.datetime(2026, 11, 22, 12, 0, tzinfo=datetime.timezone.utc))
print(json.dumps({{"state": d["state"], "replay_status": d["as_of"].get("replay_status"), "origin": d["as_of"]["origin_session"]}}))
'''
    v = sh([PY, "-c", code])
    rep["A_retention_fails"]["stock_view"] = json.loads(v.stdout.strip().splitlines()[-1]) if v.returncode == 0 else {"error": v.stderr[-300:]}
    # B. retention succeeds, status resolves after a restart, damage is detected
    JB = W / "journal-retained"
    r = sh([PY, SR, "emit", "--run", str(run), "--journal", str(JB)])
    outb = jtail(r.stdout)
    st = status_in_fresh_process(JB, origin)
    blob = sorted((JB / "inputs" / "blobs").rglob("*.gz"))[1234]
    keep = blob.read_bytes()
    blob.unlink()
    damaged = status_in_fresh_process(JB, origin)["origin"]
    blob.write_bytes(keep)
    rep["B_retention_succeeds"] = {"emit_exit_code": r.returncode, "refresh_step_note": refresh_all.snapshot_note(outb), "replay_status_after_restart": st["origin"], "after_one_blob_removed": damaged, "restored_blob_status": status_in_fresh_process(JB, origin)["origin"]["status"]}
    A, B = rep["A_retention_fails"], rep["B_retention_succeeds"]
    rep["proved"] = bool(A["emit_exit_code"] == 0 and A["every_record_states_failure"] and A["display_file_kept"] and A["replay_status"]["status"] == "SNAPSHOT_FAILED" and "NOT RETAINED" in A["refresh_step_note"]
                         and (A["stock_view"].get("replay_status") or {}).get("status") == "SNAPSHOT_FAILED" and A["grade_of_first_record"] == (json.loads((JB / "predictions.ndjson").read_text().splitlines()[0])["body"].get("evidence_grade"))
                         and B["replay_status_after_restart"]["status"] == "RETAINED_VERIFIED" and B["after_one_blob_removed"]["status"] == "RETAINED_INCOMPLETE" and B["restored_blob_status"] == "RETAINED_VERIFIED")
    (W / "snapshot-failure-report.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1)[:3500])
    print("PROVED" if rep["proved"] else "NOT PROVED", "report:", W / "snapshot-failure-report.json")
    return 0 if rep["proved"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
