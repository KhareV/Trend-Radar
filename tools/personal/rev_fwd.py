#!/usr/bin/env python3
"""REV_FWD_v1: forward-only prospective ranking record of FREE analyst-expectation revisions (Yahoo Finance analysis data; analyst_snapshot.py).
Yahoo keeps no history, so this signal cannot be backtested: it is tested only on records written before each origin's next open. Own registration
(docs/forecasting/preregistration-rev-fwd-v1.json) and own hash-chained journal (private-data/research/rev-fwd/); never reads or writes
DIST_RISK_v1, RANGE_IV_v1, STACK_FWD_v1, the refresh or the scheduler. Manual weekly step, after the Friday exchange files are held.

  register   write the frozen registration (refuses to overwrite)
  emit       snapshot (if absent) + score the as-of liquid-250 roster for the latest held session; grade PROSPECTIVE / LATE / PILOT
  score      matured outcomes (RANGE_IV_v1 scorer: next regular open -> 20th regular close, share multiplier); complete issues only
  status     counts only"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome  # noqa: E402

RES = trhome.research()
OUT = RES / "rev-fwd"
EXCH = RES / "nse-bhavcopy"
REG = ROOT / "docs" / "forecasting" / "preregistration-rev-fwd-v1.json"
MIN_ANALYSTS = 3
COMPONENTS = ("rev30_0y", "net_rev30_0y", "rec_change_1m")


def canon(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def register():
    if REG.exists():
        raise SystemExit("registration exists; never rewritten")
    r = {"schema": "TR_PREREGISTRATION", "candidate_version": "REV_FWD_v1", "registered_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
         "status": "PROSPECTIVE_RECORD (no forward record exists at registration; a pilot snapshot of 2026-11-25 informed coverage only, no return was read)",
         "question": "Do free analyst-expectation revisions rank liquid-250 stocks by their next-20-session return on genuinely fresh weekly origins?",
         "source": "Yahoo Finance analysis data via yfinance (eps_trend 0y current and 30daysAgo; eps_revisions 0y up/down last 30 days; earnings_estimate 0y "
                   "numberOfAnalysts; recommendations 0m and -1m); owner authorisation 25 Nov 2026 for free official or unofficial sources",
         "score": "REV = mean of the within-origin percentile ranks of the available components among scored names: rev30_0y = (EPS0y current - 30 days ago) / "
                  "|30 days ago|; net_rev30_0y = (up - down last 30 days) / analysts; rec_change_1m = net buy share (strongBuy+buy-sell-strongSell)/total at 0m minus -1m. "
                  f"A name is scored only with >= {MIN_ANALYSTS} analysts (0y) and >= 1 component; others are recorded UNSCORED (never zero)",
         "roster": "as-of liquid-250 members at the origin (app.forecast.pitroster.roster_at on exchange traded value, liquid_top 250, min_observed 120) with a "
                   "finite exchange close at the origin",
         "origin_and_grade": "origin = the last regular session of the ISO week; PROSPECTIVE only if the snapshot fetch and the complete issue are both before the next "
                             "regular open (09:15 IST); otherwise LATE; any other session PILOT; one complete issue per origin (ISSUE_COMPLETE marker)",
         "target": "log(exchange close at the 20th regular session after the origin x share multiplier / exchange open of the first regular session after it) "
                   "(RANGE_IV_v1 scorer); unresolved outcomes recorded and excluded",
         "evaluation": {"when": "once, after 156 counted origins have matured (about three years; not before 2029-11-30)",
                        "primary": "mean within-origin Spearman IC of REV vs the realised target over counted origins (scored names); CLAIM if the conservative "
                                   "stack p (app.forecast.inference.conservative_stack, block 26) < 0.025 and the mean > 0",
                        "secondary_descriptive": ["paired IC of (STACK_FWD_v1 rank + REV rank)/2 vs STACK_FWD_v1 rank alone on common names and origins",
                                                  "each component's IC", "IC on names with >= 10 analysts"],
                        "power_stated_in_advance": "with the A1 per-origin uncertainty (SE ~0.0139 at 407 overlapping origins) power ~0.61 at a true IC 0.05 and ~0.27 "
                                                   "at 0.03 for 156 origins; the incremental comparison over STACK is not powered",
                        "no_interim_look": "status shows counts only; no IC, loss or outcome is displayed or used before the evaluation"},
         "separation": "own journal (private-data/research/rev-fwd/); no other forward study is read or written; STACK_FWD_v1 forecasts are read only at evaluation"}
    r["sha256"] = canon(r)
    REG.write_text(json.dumps(r, indent=1))
    print("registered", r["sha256"])


def registration() -> dict:
    r = json.loads(REG.read_text())
    assert canon({k: v for k, v in r.items() if k != "sha256"}) == r["sha256"], "registration hash"
    return r


@contextlib.contextmanager
def run_lock():
    OUT.mkdir(parents=True, exist_ok=True)
    fh = open(OUT / ".run.lock", "a")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        yield False
        return
    try:
        yield True
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def score_frame(feat: pd.DataFrame) -> pd.DataFrame:
    f = feat[feat.n_analysts_0y.fillna(0) >= MIN_ANALYSTS].copy()
    for c in COMPONENTS:
        f[c + "_r"] = f[c].rank(pct=True)
    f["rev"] = f[[c + "_r" for c in COMPONENTS]].mean(axis=1, skipna=True)
    return f[f.rev.notna()]


def emit() -> dict:
    with run_lock() as got:
        if not got:
            return {"records_written": 0, "reason": "LOCKED"}
        return _emit()


def _emit() -> dict:
    import analyst_snapshot as AS
    import liquid250_benchmark_20261125 as L
    import range_iv_shadow as RV
    from app.forecast import pitroster as PR
    from app.forecast.hindcast import Ledger
    reg = registration()
    c = L.ctx()
    dates = list(c["bp"].dates)
    origin = dates[-1]
    od = dt.date.fromisoformat(origin)
    cal = RV.cal()
    led_p = OUT / "predictions.ndjson"
    prior = [json.loads(x)["body"] for x in led_p.read_text().splitlines() if x.strip()] if led_p.exists() else []
    if any(r.get("kind") == "ISSUE_COMPLETE" and r["origin"] == origin for r in prior):
        return {"origin": origin, "records_written": 0, "reason": "already issued for this origin"}
    if od < cal.last_final_session(dt.datetime.now(dt.timezone.utc)):
        return {"origin": origin, "records_written": 0, "reason": f"STALE_INPUTS: panel ends {origin}; finish the Friday refresh and the RANGE_IV_v1 emit, then retry"}
    if not (EXCH / f"{origin}.zip").exists():
        return {"origin": origin, "records_written": 0, "reason": f"STALE_INPUTS: exchange file for {origin} not held"}
    i = len(dates) - 1
    ros = PR.roster_at(c["V"], i, liquid_top=L.TOP, min_observed=L.MIN_OBS)
    row_of, bp, info = c["row_of"], c["bp"], c["info"]
    members = [int(a) for a in ros["members"] if row_of[a] >= 0 and np.isfinite(bp.close[row_of[a], i])]
    if not members:
        return {"origin": origin, "records_written": 0, "reason": "EMPTY_ROSTER"}
    syms = {a: info[a]["symbols"][-1] for a in members}
    sl = OUT / f"roster-{origin}.json"
    sl.parent.mkdir(parents=True, exist_ok=True)
    sl.write_text(json.dumps(sorted(set(syms.values()))))
    AS.snapshot(origin, str(sl))
    man = json.loads((AS.OUT / origin / "manifest.json").read_text())
    last_fetch = max(v["fetched_utc"] for v in man.values() if v.get("state") == "ok")
    feat = AS.features(origin)
    sc = score_frame(feat).set_index("symbol")
    win = cal.planned_window(od, 20)
    deadline = cal.open_after(od)
    written = dt.datetime.now(dt.timezone.utc)
    counted = cal.week_origin(od) == od
    on_time = written < deadline.astimezone(dt.timezone.utc) and dt.datetime.fromisoformat(last_fetch) < deadline.astimezone(dt.timezone.utc)
    grade = ("PROSPECTIVE" if on_time else "LATE") if counted else "PILOT"
    led = Ledger(led_p)
    issue_id = hashlib.sha256(f"{origin}|{written.isoformat()}".encode()).hexdigest()[:16]
    n_scored = 0
    for a in members:
        s = syms[a]
        row = sc.loc[s] if s in sc.index else None
        led.append({"kind": "FORECAST", "candidate_version": "REV_FWD_v1", "registration_sha256": reg["sha256"], "issue_id": issue_id, "origin": origin, "a": a,
                    "ident": info[a]["ident"], "symbol": s, "state": "SCORED" if row is not None else "UNSCORED",
                    "rev": float(row["rev"]) if row is not None else None,
                    "components": {k: (float(row[k]) if row is not None and pd.notna(row[k]) else None) for k in COMPONENTS},
                    "n_analysts_0y": float(row["n_analysts_0y"]) if row is not None else None, "snapshot_sha256": (man.get(s) or {}).get("sha256"),
                    "entry_session": str(win.get("entry")), "exit_session": str(win.get("exit")), "grade": grade, "written_utc": written.isoformat(timespec="seconds")})
        n_scored += row is not None
    led.append({"kind": "ISSUE_COMPLETE", "origin": origin, "issue_id": issue_id, "records": len(members), "scored": n_scored, "grade": grade,
                "snapshot_last_fetch_utc": last_fetch, "exchange_sha256": hashlib.sha256((EXCH / f"{origin}.zip").read_bytes()).hexdigest()})
    return {"origin": origin, "records_written": len(members), "scored": n_scored, "grade": grade}


def score() -> dict:
    with run_lock() as got:
        if not got:
            return {"scored": 0, "reason": "LOCKED"}
        import range_iv_shadow as RV
        from app.forecast.hindcast import Ledger
        p = OUT / "predictions.ndjson"
        if not p.exists():
            return {"scored": 0}
        allr = [json.loads(x)["body"] for x in p.read_text().splitlines() if x.strip()]
        done_issues = {r["issue_id"] for r in allr if r.get("kind") == "ISSUE_COMPLETE"}
        recs = [r for r in allr if r.get("kind") == "FORECAST" and r.get("issue_id") in done_issues and r.get("state") == "SCORED"]
        op = OUT / "outcomes.ndjson"
        done = {(json.loads(x)["body"]["origin"], json.loads(x)["body"]["symbol"]) for x in op.read_text().splitlines() if x.strip()} if op.exists() else set()
        held = {f.stem for f in EXCH.glob("2*.zip")}
        led = Ledger(op)
        n = 0
        for r in recs:
            if (r["origin"], r["symbol"]) in done or r["exit_session"] not in held or r["entry_session"] not in held:
                continue
            e, x = RV.cm_frame(r["entry_session"]), RV.cm_frame(r["exit_session"])
            if r["symbol"] not in e.index or r["symbol"] not in x.index:
                led.append({"kind": "OUTCOME", "origin": r["origin"], "symbol": r["symbol"], "state": "UNRESOLVED_NO_BAR", "y": None})
            else:
                mult, unres = RV.share_effect(r["symbol"], r["entry_session"], r["exit_session"])
                y = math.log(float(x.loc[r["symbol"], "close"]) * mult / float(e.loc[r["symbol"], "open"]))
                led.append({"kind": "OUTCOME", "origin": r["origin"], "symbol": r["symbol"], "state": "UNRESOLVED_ENTITLEMENT" if unres else "SCORED", "y": None if unres else y})
            n += 1
        return {"scored": n}


def status() -> dict:
    p, o = OUT / "predictions.ndjson", OUT / "outcomes.ndjson"
    recs = [json.loads(x)["body"] for x in p.read_text().splitlines() if x.strip()] if p.exists() else []
    comp = [r for r in recs if r.get("kind") == "ISSUE_COMPLETE"]
    return {"complete_issues": [{"origin": r["origin"], "grade": r["grade"], "records": r["records"], "scored": r["scored"]} for r in comp],
            "counted_origins": len({r["origin"] for r in comp if r["grade"] == "PROSPECTIVE"}), "needed": 156,
            "outcomes_recorded": sum(1 for x in o.read_text().splitlines() if x.strip()) if o.exists() else 0,
            "evaluation": "once, after 156 counted origins have matured; not before 2029-11-30; no IC or outcome is shown before then"}


if __name__ == "__main__":
    out = {"register": register, "emit": emit, "score": score, "status": status}[sys.argv[1]]()
    if out is not None:
        print(json.dumps(out, default=str))
