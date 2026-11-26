#!/usr/bin/env python3
"""Outcome-blind reach of NSE bulk/block deals on the liquid-250 benchmark rows: a row is EXPOSED if its symbol had a deal dated within the 28 calendar
days before the origin (deal date <= origin - 1: deals are published after the close). No return or label is read."""
import json, sys
from collections import defaultdict
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent)); import trhome
R = trhome.research(); D = R / "nse-deals"
ev = defaultdict(list)
n = {"bulk_deals": 0, "block_deals": 0}
for f in sorted(D.glob("*_deals-*.json")):
    kind = f.name.split("-")[0]
    for r in json.loads(f.read_text()).get("data", []):
        try:
            d = pd.Timestamp(pd.to_datetime(r["BD_DT_DATE"], format="%d-%b-%Y")).date().isoformat()
        except Exception:
            continue
        ev[r["BD_SYMBOL"].strip()].append((d, kind, r.get("BD_BUY_SELL"), float(r.get("BD_QTY_TRD") or 0), r.get("BD_CLIENT_NAME", "")))
        n[kind] += 1
tags = json.loads((R / "liquid250-benchmark-20261125" / "issuance.json").read_text())["issued"]
exposed = sorted(pd.read_csv(R / "point-combo-c1" / "issued_table.csv.gz", usecols=["origin"]).origin.unique())
rows = []
for o in exposed:
    lo = (pd.Timestamp(o) - pd.Timedelta(days=28)).date().isoformat(); hi = (pd.Timestamp(o) - pd.Timedelta(days=1)).date().isoformat()
    for t in tags[o]:
        s = t.rsplit("#", 1)[0]
        e = [x for x in ev.get(s, ()) if lo <= x[0] <= hi]
        rows.append((o, s, len(e), sum(1 for x in e if x[1] == "block_deals"), len({x[0] for x in e})))
df = pd.DataFrame(rows, columns=["origin", "symbol", "deal_rows", "block_rows", "deal_days"])
exp = df[df.deal_rows > 0]
res = {"deal_records": n, "symbols_with_deals": len(ev), "issued_rows": len(df), "exposed_row_share": float((df.deal_rows > 0).mean()),
       "exposed_rows": int(len(exp)), "issuers_exposed": int(exp.symbol.nunique()), "issuer_months": int(exp.assign(m=exp.origin.str[:7]).groupby(["symbol", "m"]).ngroups),
       "block_exposed_row_share": float((df.block_rows > 0).mean()), "by_year": df.assign(y=df.origin.str[:4]).groupby("y").deal_rows.apply(lambda s: round(float((s > 0).mean()), 4)).to_dict(),
       "planning_point_shift_needed_pp": float(np.sqrt(0.2 * 8.24 / max(1e-9, (df.deal_rows > 0).mean()))),
       "planning_ic0.010_shift_needed_pp": float(0.010 * 9.4 / np.sqrt((df.deal_rows > 0).mean() * (1 - (df.deal_rows > 0).mean())))}
(D / "feasibility.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))
