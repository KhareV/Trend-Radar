#!/usr/bin/env python3
"""SLB_CENSUS_20261125: outcome-blind reach census of NSE securities lending and borrowing (SLBS) public daily files (lending-fee bhavcopy and open
positions) for the session before each of the 407 exposed liquid-250 origins. ADR-FC-01 (c) conduct: honest user agent, 1.2 s pacing, stop on
401/403/429; raw files kept with sha256 in private-data/research/nse-slb/. No return, label or outcome is read.
  fetch   download SLBM_BC_<ddmmyyyy>.DAT and slb_openpos_<ddmmyyyy>.csv for each previous session
  reach   per origin: share of issued liquid-250 names with any lending trade (fee observed) and with an open position"""
import json, sys, time, hashlib, csv
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import pandas as pd
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal")); sys.path.insert(0, str(ROOT / "backend"))
import trhome
R = trhome.research(); OUT = R / "nse-slb"; UA = "TrendRadar-personal-research/1.0 (local, single-user)"
BASE = "https://nsearchives.nseindia.in/archives/slbs/"

def prev_sessions():
    tab = pd.read_csv(R / "point-combo-c1" / "issued_table.csv.gz", usecols=["origin"])
    origins = sorted(tab.origin.unique())
    held = sorted(f.stem for f in (R / "nse-bhavcopy").glob("2*.zip"))
    import bisect
    return {o: held[bisect.bisect_left(held, o) - 1] for o in origins}

def fetch():
    man_p = OUT / "manifest.json"
    man = json.loads(man_p.read_text()) if man_p.exists() else {}
    for o, d in prev_sessions().items():
        dd = d[8:10] + d[5:7] + d[0:4]
        for rel in (f"bhavcopy/SLBM_BC_{dd}.DAT", f"open_pos/slb_openpos_{dd}.csv"):
            if rel in man and man[rel]["state"] in ("ok", "404"):
                continue
            try:
                with urlopen(Request(BASE + rel, headers={"User-Agent": UA}), timeout=40) as r:
                    data = r.read()
                (OUT / Path(rel).name).write_bytes(data)
                man[rel] = {"state": "ok", "session": d, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
            except HTTPError as e:
                man[rel] = {"state": str(e.code), "session": d}
                if e.code in (401, 403, 429):
                    man_p.write_text(json.dumps(man, indent=1)); raise SystemExit(f"stopping: HTTP {e.code}")
            except Exception as e:  # noqa: BLE001
                man[rel] = {"state": type(e).__name__, "session": d}
            time.sleep(1.2)
        man_p.write_text(json.dumps(man, indent=1))
    from collections import Counter
    print(Counter(v["state"] for v in man.values()))

def reach():
    import liquid250_benchmark_20261125 as L
    info = L.ctx()["info"]
    issued = L.load_issued()
    out = []
    for o, d in prev_sessions().items():
        dd = d[8:10] + d[5:7] + d[0:4]
        bc, op = OUT / f"SLBM_BC_{dd}.DAT", OUT / f"slb_openpos_{dd}.csv"
        fee = set()
        if bc.exists():
            for l in bc.read_text(encoding="latin-1").splitlines():
                p = [x.strip() for x in l.split(",")]
                if len(p) > 12 and p[1] and p[11].replace(".", "").isdigit() and float(p[11] or 0) > 0:
                    fee.add(p[1])
        pos = set()
        if op.exists():
            r = list(csv.reader(open(op, encoding="latin-1")))
            for row in r[1:]:
                if len(row) >= 4 and row[-1].strip().replace(".", "").isdigit() and float(row[-1]) > 0:
                    pos.add(row[1].strip())
        names = [set(info[int(a)]["symbols"]) for a in issued[o]]
        out.append({"origin": o, "session": d, "issued": len(names), "files": bc.exists() + op.exists(),
                    "with_fee_trade": sum(bool(s & fee) for s in names), "with_open_position": sum(bool(s & pos) for s in names)})
    df = pd.DataFrame(out); df.to_csv(OUT / "reach.csv", index=False)
    df["fee_share"] = df.with_fee_trade / df.issued; df["pos_share"] = df.with_open_position / df.issued
    y = df.assign(y=df.origin.str[:4]).groupby("y")[["fee_share", "pos_share"]].mean().round(3)
    print(y.to_string()); print("overall fee", round(df.fee_share.mean(), 3), "pos", round(df.pos_share.mean(), 3), "origins with both files", int((df.files == 2).sum()))

if __name__ == "__main__":
    {"fetch": fetch, "reach": reach}[sys.argv[1]]()
