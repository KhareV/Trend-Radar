#!/usr/bin/env python3
"""End-to-end proof that an issued forecast can be reproduced OFFLINE after the provider revises its history, through the normal forecast path with a DISPOSABLE journal and real data.
 1. copy the provider history to a working copy (the real store and the real journals are never written);
 2. issue two weekly origins with `shadow_run.py emit` into a disposable journal (the normal path: input snapshot retained, artifacts saved, display file kept per origin);
 3. CHANGE the working copy of the provider history (re-adjusted history for 60 securities with a new dividend, revised last bars, a deleted security, the correction sidecar removed);
 4. controls: a re-issue from the changed copy differs (inputs and records), so the revision matters;
 5. in FRESH processes forbidden from reading the working copy and the live research store, `shadow_run.py reproduce` rebuilds each origin from the retained snapshot and compares field for field (input hash, eligibility, records, displayed values);
 6. the displayed values are also compared through the real API function `service.stock_forecast`;
 7. tamper controls: a corrupted and a missing retained blob must make the reproduction fail.
Usage: backend/.venv312/bin/python tools/personal/prove_reproducibility.py [--workdir DIR]   (about ten minutes; writes DIR/proof-report.json)"""
from __future__ import annotations

import argparse
import datetime
import gzip
import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = str(ROOT / "backend/.venv312/bin/python")
SR = str(ROOT / "tools/personal/shadow_run.py")
BASE = Path.home() / "Library/Application Support/TrendRadar/private-data/research"


def sh(args: list[str], env=None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, env={**os.environ, **(env or {})})


def jload(text: str) -> dict:
    return json.loads(text[text.index("{"): text.rindex("}") + 1])


def mutate(store: Path) -> dict:
    import pandas as pd
    random.seed(20261123)
    files = sorted(f for f in os.listdir(store) if f.endswith(".NS.csv.gz"))
    adj = random.sample(files, 60)
    rev = random.sample([f for f in files if f not in adj], 5)
    gone = random.choice([f for f in files if f not in adj and f not in rev])

    def rw(fn, edit):
        p = store / fn
        df = pd.read_csv(gzip.open(p, "rt"), index_col=0, parse_dates=True)
        with gzip.open(p, "wt") as fh:
            edit(df).to_csv(fh)

    def readj(df):
        cut = pd.Timestamp("2026-06-01")
        m = df.index < cut
        df.loc[m, "Adj Close"] = df.loc[m, "Adj Close"] * 0.93
        df.loc[df.index == cut, "Dividends"] = 25.0
        return df

    def revise(df):
        df.iloc[-1, df.columns.get_loc("Close")] = df.iloc[-1]["Close"] * 1.03
        df.iloc[-1, df.columns.get_loc("Adj Close")] = df.iloc[-1]["Adj Close"] * 1.03
        return df
    for f in adj:
        rw(f, readj)
    for f in rev:
        rw(f, revise)
    (store / gone).unlink()
    lines = [l for l in (store / "manifest.ndjson").read_text().splitlines() if json.loads(l)["symbol"] != gone[:-7]]
    (store / "manifest.ndjson").write_text("\n".join(lines) + "\n")
    sc = store / "price-basis-corrections.json"
    if sc.exists():
        sc.unlink()
    return {"history_re_adjusted_for": len(adj), "last_bar_revised": [r[:-7] for r in rev], "security_deleted": gone[:-7], "correction_sidecar_removed": True}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", type=Path, default=Path("/private/tmp/trendradar-repro-proof"))
    a = ap.parse_args()
    W = a.workdir
    if W.exists():
        shutil.rmtree(W)
    W.mkdir(parents=True)
    run = sorted(BASE.glob("long-2*"))[0]
    store, journal = W / "store", W / "journal"
    shutil.copytree(BASE / "history-max", store)
    rep: dict = {"generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "working_copy": str(store), "disposable_journal": str(journal), "steps": {}}
    # origins: five sessions before the last and the last (same working copy)
    import gzip as gz
    cal = [l.split(",")[0] for l in gz.open(store / "^NSEI.csv.gz", "rt").read().splitlines()[1:] if l.strip()]
    last, earlier = cal[-1][:10], cal[-6][:10]
    rep["origins"] = [earlier, last]
    cost = {}
    for o, extra in ((earlier, ["--asof", earlier]), (last, [])):
        r = sh([PY, SR, "emit", "--run", str(run), "--store", str(store), "--journal", str(journal), *extra])
        line = next((l for l in r.stdout.splitlines() if l.startswith("input snapshot")), "")
        cost[o] = json.loads(line.split(" ", 3)[3]) if line else None
        if r.returncode:
            print(r.stderr[-800:])
            return 1
    rep["steps"]["issue"] = {"disk_cost_by_origin": cost, "records_per_origin": {o: sum(1 for l in (journal / "predictions.ndjson").read_text().splitlines() if json.loads(l)["body"].get("origin_session") == o) for o in (earlier, last)}}
    inputs = journal / "inputs"
    rep["steps"]["storage"] = {"logical_stored_bytes_first_origin": cost[earlier]["new_stored_bytes"], "logical_stored_bytes_second_origin_incremental": cost[last]["new_stored_bytes"], "blobs_new_second": cost[last]["new_blobs"], "blobs_reused_second": cost[last]["reused_blobs"],
                               "du_inputs_bytes": int(subprocess.run(["du", "-sk", str(inputs)], capture_output=True, text=True).stdout.split()[0]) * 1024, "display_files_bytes": sum(f.stat().st_size for f in (journal / "displays").glob("*"))}
    rep["steps"]["provider_history_changed"] = mutate(store)
    # control 1: a re-issue from the changed copy differs
    r = sh([PY, SR, "emit", "--run", str(run), "--store", str(store), "--journal", str(W / "journal-changed"), "--no-snapshot"])

    def recs(j):
        out = {}
        for l in (Path(j) / "predictions.ndjson").read_text().splitlines():
            b = json.loads(l)["body"]
            if b.get("kind") == "PREDICTION" and b["origin_session"] == last:
                out[(b.get("candidate_version"), b["model"], b["horizon"])] = b
        return out
    ia, ib = recs(journal), recs(W / "journal-changed")
    rep["steps"]["control_reissue_from_changed_copy"] = {"input_hash_issued": next(iter(ia.values()))["data_sha256"][:16], "input_hash_reissued": next(iter(ib.values()))["data_sha256"][:16], "records_differing": sum(1 for k in ia if k in ib and (ia[k]["scores"] != ib[k]["scores"] or ia[k]["tickers"] != ib[k]["tickers"])), "of": len(ia)}
    # reproduce each origin in a fresh, guarded process
    rep["steps"]["reproduce"] = {}
    for o in (earlier, last):
        r = sh([PY, SR, "reproduce", "--journal", str(journal), "--origin", o, "--workdir", str(W / f"work-{o}"), "--forbid", str(store)])
        d = jload(r.stdout) if "{" in r.stdout else {"error": (r.stderr or r.stdout)[-600:]}
        rep["steps"]["reproduce"][o] = d
    # API comparison for the latest origin
    code = f'''
import os, sys, json, datetime
sys.path.insert(0, {str(ROOT / "backend")!r})
from app.forecast import service
now = datetime.datetime(2026, 11, 21, 12, 0, tzinfo=datetime.timezone.utc)
def view(jdir, disp, t):
    os.environ["TR_SHADOW_JOURNAL"] = jdir; os.environ["TR_FORECAST_CURRENT"] = disp
    for k in ("TR_REPLAY_SUMMARY","TR_REPLAY_EXAMPLE","TR_CONTEXT_STUDIES","TR_FED_EVENTS","TR_SYNC_STATUS","TR_LONG_SUMMARY","TR_HINDCAST_SUMMARY"): os.environ.pop(k, None)
    d = json.loads(json.dumps(service.stock_forecast(t, now=now)))
    d["as_of"].pop("timeline", None); d["as_of"].pop("forecast_created_utc", None)
    d["history"] = [h for h in d["history"] if h["origin_session"] == {last!r}]
    for h in d["history"]: h.pop("written_utc", None)
    return d
out = {{}}
for t in ("RELIANCE", "INFY", "TRENT", "HDFCBANK", "ZENSARTECH"):
    a = view({str(journal)!r}, {str(journal / "displays" / f"forecast-{last}.json")!r}, t)
    b = view({str(W / f"work-{last}" / "reproduced-journal")!r}, {str(W / f"work-{last}" / "reproduced-journal" / "forecast-current.json")!r}, t)
    out[t] = {{"identical": a == b, "state": a["state"], "combo_pct": (a["ranking"] or {{}}).get("combo_pct"), "interval90": (a["distribution"] or {{}}).get("interval90_percent")}}
print(json.dumps(out))
'''
    r = sh([PY, "-c", code])
    rep["steps"]["api_views_identical"] = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else {"error": r.stderr[-500:]}
    # tamper controls: a corrupted blob, then a missing blob
    man = json.loads((journal / "inputs" / "manifests.ndjson").read_text().splitlines()[-1])["manifest_sha256"]
    blobs = sorted((inputs / "blobs").rglob("*.gz"))
    victim = blobs[len(blobs) // 2]
    keep = victim.read_bytes()
    victim.write_bytes(keep[:-5] + bytes([keep[-5] ^ 0xFF]) + keep[-4:])
    t1 = sh([PY, SR, "reproduce", "--journal", str(journal), "--origin", last, "--workdir", str(W / "work-tamper"), "--forbid", str(store)])
    victim.unlink()
    t2 = sh([PY, SR, "reproduce", "--journal", str(journal), "--origin", last, "--workdir", str(W / "work-tamper2"), "--forbid", str(store)])
    victim.write_bytes(keep)
    rep["steps"]["tamper_controls"] = {"corrupted_blob_reproduction_fails": t1.returncode != 0, "corrupted_error": (t1.stderr.strip().splitlines() or [""])[-1][:160], "missing_blob_reproduction_fails": t2.returncode != 0, "missing_error": (t2.stderr.strip().splitlines() or [""])[-1][:160]}
    # offline guard control
    g = sh([PY, "-c", f"import sys; sys.path.insert(0, {str(ROOT / 'backend')!r}); from app.forecast import inputstore as IS; IS.offline_guard([{str(store)!r}]);\ntry:\n    open({str(store / 'manifest.ndjson')!r}).read(); print('READ')\nexcept PermissionError as e:\n    print('REFUSED')"])
    rep["steps"]["offline_guard_control"] = g.stdout.strip()
    ok = all(rep["steps"]["reproduce"][o].get("all_pass") for o in (earlier, last)) and all(v["identical"] for v in rep["steps"]["api_views_identical"].values()) and rep["steps"]["tamper_controls"]["corrupted_blob_reproduction_fails"] \
        and rep["steps"]["tamper_controls"]["missing_blob_reproduction_fails"] and rep["steps"]["offline_guard_control"] == "REFUSED" and rep["steps"]["control_reissue_from_changed_copy"]["records_differing"] > 0
    rep["proved"] = bool(ok)
    (W / "proof-report.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps({k: (v if k != "reproduce" else {o: {"all_pass": d.get("all_pass"), "checks": d.get("checks"), "records": {f: (x["issued"], x["identical"]) for f, x in d.get("records", {}).items()}} for o, d in v.items()}) for k, v in rep["steps"].items()}, indent=1, default=str)[:6000])
    print("PROVED" if ok else "NOT PROVED", "report:", W / "proof-report.json")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
