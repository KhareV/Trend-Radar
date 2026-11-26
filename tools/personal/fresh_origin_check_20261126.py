#!/usr/bin/env python3
"""FRESH_ORIGIN_CHECK (26 Nov 2026): one never-exposed weekly origin (2026-10-26) evaluated as it could have been run on that day.
Descriptive only (ONE date: rank-IC standard error ~0.065); not a registered test, not counted by any forward study, no sealed record read.

  parent: builds a scratch mirror whose provider history, exchange files and delivery files end at the origin; runs the child; computes realised
          targets from the real exchange files with the RANGE_IV_v1 scorer (next regular open -> 20th regular close, share multiplier)
  child (HOME = mirror): A1 features for the live origin (stack_fwd.build_features), A1 ridge + GBT refitted on rows matured by the origin
          (stack_fwd.fit_models), STACK = mean of the two; frozen issuance mapped by the issuer's symbols (a rename after the origin cannot be known)"""
from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
REAL = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
PY = ROOT / "backend/.venv312/bin/python"

CHILD = r'''
import sys, json, numpy as np, pandas as pd
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, "%(root)s/backend"); sys.path.insert(0, "%(root)s/tools/personal")
import trhome, stack_fwd as SF, liquid250_benchmark_20261125 as L
from app.forecast import pitroster as PR
O, out, syms_path = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
assert "fresh-mirror" in str(trhome.research())
SF.OUT = out
c = L.ctx(); dates = list(c["bp"].dates); assert dates[-1] == O, dates[-1]
_fr = L.load_issued(); L.load_issued = lambda: {k: v for k, v in _fr.items() if k <= O}
fsyms = json.load(open(syms_path))
def map_multi(info, row_of, close, ix, issued, tags):
    by = defaultdict(list)
    for a, x in enumerate(info):
        for s_ in set(x["symbols"]): by[s_].append(a)
    o_, rows = {}, []
    for o, arr in issued.items():
        i = ix[o]; now = []
        for a0 in arr:
            cand = sorted({a for s_ in fsyms[str(int(a0))] for a in by.get(s_, ()) if row_of[a] >= 0 and np.isfinite(close[row_of[a], i])})
            if len(cand) != 1: raise SystemExit(f"UNRESOLVED {o} {a0} {len(cand)}")
            now.append(cand[0]); rows.append((o, cand[0], int(a0)))
        o_[o] = np.array(now)
    m = pd.DataFrame(rows, columns=["origin", "a", "a_frozen"])
    return o_, m, bool((m.a == m.a_frozen).all())
SF.map_frozen_ids = map_multi
i = len(dates) - 1
ros = PR.roster_at(c["V"], i, liquid_top=L.TOP, min_observed=L.MIN_OBS)
info, row_of, bp = c["info"], c["row_of"], c["bp"]
members = [int(a) for a in ros["members"] if row_of[a] >= 0 and np.isfinite(bp.close[row_of[a], i])]
work = SF.build_features(O, members)
blob, Z, meta = SF.fit_models(work, i)
import pickle, agg_all_signals_a1 as A
mdl = pickle.loads(blob)
live = (meta["origin"] == O).to_numpy()
ridge = A.rpred(mdl["ridge"], Z[live]); gbt = mdl["gbt"].predict(Z[live])
F = np.load(work / "features.npz", allow_pickle=True)
mom = F["X"][live, list(F["names"]).index("mom12_1")]
a_live = meta.loc[live, "a"].to_numpy()
pd.DataFrame({"symbol": [info[int(a)]["symbols"][-1] for a in a_live], "ridge": ridge, "gbt": gbt, "stack": 0.5 * (ridge + gbt), "mom12_1": mom}).to_csv(out / "live_predictions.csv", index=False)
print(json.dumps({"origin": O, "members": len(members), "live_rows": int(live.sum()), "train_rows": mdl["train_rows"], "alpha": mdl["alpha"]}))
'''


def mirror(O: str, base: Path) -> Path:
    home = base / f"fresh-mirror-{O}"
    res = home / "Library/Application Support/TrendRadar/private-data/research"
    if res.exists():
        return home
    res.mkdir(parents=True)
    for e in REAL.iterdir():
        if e.name not in ("history-max", "nse-bhavcopy", "nse-mto", "stack-fwd", "rev-fwd", "range-iv-shadow", "shadow"):
            (res / e.name).symlink_to(e)
    for d in ("nse-bhavcopy", "nse-mto", "history-max"):
        (res / d).mkdir()
    for f in (REAL / "nse-bhavcopy").iterdir():
        if f.name[:10] <= O:
            (res / "nse-bhavcopy" / f.name).symlink_to(f)
    for f in (REAL / "nse-mto").iterdir():
        if f.name[:10] <= O:
            (res / "nse-mto" / f.name).symlink_to(f)
    for f in (REAL / "history-max").iterdir():
        if f.name.endswith(".csv.gz"):
            lines = gzip.open(f, "rt").read().splitlines()
            (res / "history-max" / f.name).write_bytes(gzip.compress(("\n".join([lines[0]] + [x for x in lines[1:] if x[:10] <= O]) + "\n").encode()))
        else:
            (res / "history-max" / f.name).symlink_to(f)
    return home


def main(O: str, base: str):
    import math
    from scipy.stats import spearmanr
    sys.path.insert(0, str(ROOT / "backend"))
    sys.path.insert(0, str(ROOT / "tools/personal"))
    import liquid250_benchmark_20261125 as L
    import range_iv_shadow as RV
    import datetime as dt
    base = Path(base)
    syms_path = base / "frozen_symbols.json"
    if not syms_path.exists():                                      # each frozen issuer's full symbol list from today's table (verified identical to the freeze)
        c = L.ctx()
        used = sorted({int(a) for v in L.load_issued().values() for a in v})
        syms_path.write_text(json.dumps({str(a): c["info"][a]["symbols"] for a in used}))
    home = mirror(O, base)
    out = base / f"fresh-out-{O}"
    out.mkdir(exist_ok=True)
    env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
    env.update({"HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1", "DISABLE_SCHEDULER": "1"})
    if not (out / "live_predictions.csv").exists():
        r = subprocess.run([str(PY), "-c", CHILD % {"root": ROOT}, O, str(out), str(syms_path)], env=env, capture_output=True, text=True, cwd=base)
        if r.returncode != 0:
            raise SystemExit(r.stderr[-2500:])
        (out / "build.json").write_text(r.stdout.strip().splitlines()[-1])
    info = json.loads((out / "build.json").read_text()) if (out / "build.json").exists() else {"note": "first run's build summary not captured; predictions reused"}
    p = pd.read_csv(out / "live_predictions.csv")
    cal = RV.cal()
    win = cal.planned_window(dt.date.fromisoformat(O), 20)
    ent, ext = str(win["entry"]), str(win["exit"])
    held = {f.stem for f in (REAL / "nse-bhavcopy").glob("2*.zip")}
    if ext not in held:
        raise SystemExit(f"exit session {ext} not held yet")
    e, x = RV.cm_frame(ent), RV.cm_frame(ext)
    ys = []
    for s in p.symbol:
        if s in e.index and s in x.index:
            mult, unres = RV.share_effect(s, ent, ext)
            ys.append(np.nan if unres else math.expm1(math.log(float(x.loc[s, "close"]) * mult / float(e.loc[s, "open"]))) * 100)
        else:
            ys.append(np.nan)
    p["y_pp"] = ys
    q = p.dropna(subset=["y_pp"])
    med = float(q.y_pp.median())
    res = {"origin": O, "entry": ent, "exit": ext, "build": info, "scored": int(len(q)), "of": int(len(p)),
           "realised": {"median_pp": med, "mean_pp": float(q.y_pp.mean()), "cross_sectional_sd_pp": float(q.y_pp.std()), "share_positive": float((q.y_pp > 0).mean())},
           "rank_ic": {k: float(spearmanr(q[k], q.y_pp).correlation) for k in ("stack", "ridge", "gbt", "mom12_1")},
           "top20_minus_all_pp": float(q.sort_values("stack", ascending=False).head(20).y_pp.mean() - q.y_pp.mean()),
           "bottom20_minus_all_pp": float(q.sort_values("stack").head(20).y_pp.mean() - q.y_pp.mean()),
           "point_mae_pp": {"stack": float((q["stack"] - q["y_pp"]).abs().mean()), "zero": float(q["y_pp"].abs().mean())},
           "note": "ONE fresh origin; rank-IC SE ~0.065; descriptive only; matured-median baseline not recomputed for a single date"}
    (base / f"fresh-result-{O}.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main(*sys.argv[1:])
