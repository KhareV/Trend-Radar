#!/usr/bin/env python3
"""PIT closeout diagnostic (25 Nov 2026): dump, for one origin, the exact inputs of A1's sector-relative features for every exchange-panel row, from
whichever store HOME points at (the real store, read-only, or a truncated scratch mirror). No label, return after the origin, or journal is read.

  pit_peer_diag_20261125.py dump <origin> <out.csv.gz>
Columns: k, ticker label, all symbols, all ISINs, sector label (current static table by the row's symbol), panel eligibility, as-of top-700 roster
mask, 60-session median traded value and its rank among all identities, observed sessions, mom63 / mom126 / mom12_1 at the origin, and the
resulting sec_mom63 and sec_breadth for the row's sector."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))


def dump(origin: str, out: str):
    import liquid250_benchmark_20261125 as L
    from app.data.universe import load_universe
    from app.forecast import panelfeat_sector as PS
    from app.forecast import pitroster as PR
    c = L.ctx()
    bp, bf, info, row_of, V = c["bp"], c["bf"], c["info"], c["row_of"], c["V"]
    dates = list(bp.dates)
    i = dates.index(origin)
    N = len(bp.tickers)
    ident_of_row = np.full(N, -1)
    for a in range(len(info)):
        if row_of[a] >= 0:
            ident_of_row[row_of[a]] = a
    med = PR.trailing_value_median(V, 60)                                   # identical to agg_all_signals_a1.stage_features
    obs = np.cumsum(np.isfinite(V), axis=1)
    rank = np.argsort(np.argsort(-np.where(np.isfinite(med), med, -np.inf), axis=0, kind="mergesort"), axis=0)
    roster_ident = (rank < 700) & np.isfinite(med) & (obs >= 120)
    roster_row = roster_ident[ident_of_row]
    sym = [t.split("#")[0] for t in bp.tickers]
    secmap = {u.ticker[:-3] if u.ticker.endswith(".NS") else u.ticker: u.sector for u in load_universe()}
    sectors = [secmap.get(s, "Unknown") for s in sym]
    sec = PS.compute(bp, {**bf, "eligible": bf["eligible"] & roster_row}, sectors)
    X = bf["X"]
    rows = []
    for k in range(N):
        a = int(ident_of_row[k])
        rows.append({"k": k, "label": bp.tickers[k], "symbol": sym[k], "symbols": "|".join(info[a]["symbols"]) if a >= 0 else "",
                     "isins": "|".join(info[a].get("isins") or []) if a >= 0 else "", "sector": sectors[k],
                     "panel_eligible": bool(bf["eligible"][k, i]), "roster_700": bool(roster_row[k, i]),
                     "med60_value": float(med[a, i]) if a >= 0 and np.isfinite(med[a, i]) else np.nan, "rank_all_idents": int(rank[a, i]) if a >= 0 else -1,
                     "observed": int(obs[a, i]) if a >= 0 else 0, "close": float(bp.close[k, i]) if np.isfinite(bp.close[k, i]) else np.nan,
                     "mom63": float(X["mom63"][k, i]), "mom126": float(X["mom126"][k, i]), "mom12_1": float(X["mom12_1"][k, i]),
                     "sec_mom63": float(sec["sec_mom63"][k, i]), "sec_breadth": float(sec["sec_breadth"][k, i])})
    df = pd.DataFrame(rows)
    df.to_csv(out, index=False)
    print(json.dumps({"origin": origin, "panel_rows": N, "identities": len(info), "last_date": dates[-1], "out": out}))


if __name__ == "__main__":
    {"dump": dump}[sys.argv[1]](*sys.argv[2:])
