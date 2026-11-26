#!/usr/bin/env python3
"""STACK_FWD_v2 design study, outcome-blind (25 Nov 2026): how much would a point-in-time-valid label rule change the sector-relative features and
the frozen v1 model's rankings? No label, return after an origin, or journal is read; nothing is registered or issued.

v1 rule (registered, unchanged): an identity's sector = static universe table looked up by its LATEST symbol in the held files.
v2 candidate rule: at date t, use the symbol in force at t (dated by the exchange symbol-change list); if it is not in the table, fall back to that
identity's EARLIER symbols only (never later ones); identities whose ISINs are mutual-fund units (prefix INF: ETFs) are not sector peers.
The sector table itself is today's snapshot in both rules (no dated vintage is held: a stated gap)."""
from __future__ import annotations

import json
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome  # noqa: E402

R = trhome.research()
OUT = R / "stack-v2-design-20261125"
SEC_COLS = ("sec_mom63", "rel_mom63", "rel_mom126", "rel_mom12_1", "sec_breadth")


def main():
    import agg_all_signals_a1 as A
    import liquid250_benchmark_20261125 as L
    from app.data.universe import load_universe
    from app.forecast import pitroster as PR
    from scipy.stats import spearmanr
    OUT.mkdir(parents=True, exist_ok=True)
    c = L.ctx()
    bp, bf, info, row_of, V = c["bp"], c["bf"], c["info"], c["row_of"], c["V"]
    dates = list(bp.dates)
    N = len(bp.tickers)
    ident_of_row = np.full(N, -1)
    for a in range(len(info)):
        if row_of[a] >= 0:
            ident_of_row[row_of[a]] = a
    med = PR.trailing_value_median(V, 60)
    obs = np.cumsum(np.isfinite(V), axis=1)
    rank = np.argsort(np.argsort(-np.where(np.isfinite(med), med, -np.inf), axis=0, kind="mergesort"), axis=0)
    roster_row = ((rank < 700) & np.isfinite(med) & (obs >= 120))[ident_of_row]
    elig = bf["eligible"] & roster_row
    secmap = {u.ticker[:-3] if u.ticker.endswith(".NS") else u.ticker: u.sector for u in load_universe()}
    sc = pd.read_csv(R / "nse-master" / "symbolchange.csv", encoding="latin-1")
    sc.columns = [x.strip().lower() for x in sc.columns]
    sc["d"] = pd.to_datetime(sc["effective date"].astype(str).str.strip(), errors="coerce", dayfirst=True).dt.strftime("%Y-%m-%d")
    chg = {(str(o).strip(), str(n).strip()): d for o, n, d in zip(sc["old symbol"], sc["new symbol"], sc["d"])}
    sym_last = [t.split("#")[0] for t in bp.tickers]
    timeline, unresolved, etf = [], 0, np.zeros(N, bool)
    for k in range(N):
        a = int(ident_of_row[k])
        syms = info[a]["symbols"] if a >= 0 else [sym_last[k]]
        etf[k] = a >= 0 and any(str(x).startswith("INF") for x in (info[a].get("isins") or []))
        tl = [("0000-00-00", syms[0])]
        for j in range(1, len(syms)):
            d = chg.get((syms[j - 1], syms[j]))
            if d is None or d == "NaT" or not isinstance(d, str):
                unresolved += 1
                d = "9999-99-99"                       # start date unknown: never used before it is proven (conservative, PIT)
            tl.append((d, syms[j]))
        timeline.append(tl)

    def label_v2(k, day):
        known = [s for d0, s in timeline[k] if d0 <= day]
        cur = known[-1]
        if cur in secmap:
            return secmap[cur]
        for s in reversed(known[:-1]):
            if s in secmap:
                return secmap[s]
        return "Unknown"

    lab_v1 = np.array([secmap.get(s, "Unknown") for s in sym_last])
    X = bf["X"]

    def sector_cols(i, labels, use_etf_rule):
        out = {f: np.full(N, np.nan) for f in SEC_COLS}
        ok = elig[:, i] & np.isfinite(X["mom63"][:, i])
        if use_etf_rule:
            ok &= ~etf
        for s in set(labels):
            if s == "Unknown":
                continue
            g = labels == s
            for src, f in (("mom63", "sec_mom63"), ("mom126", "rel_mom126"), ("mom12_1", "rel_mom12_1")):
                v = X[src][g & elig[:, i] & (~etf if use_etf_rule else True), i]
                v = v[np.isfinite(v)]
                if len(v) >= 3:
                    m = np.median(v)
                    out[f][g] = m if f == "sec_mom63" else X[src][g, i] - m
            v = X["mom63"][g & elig[:, i] & (~etf if use_etf_rule else True), i]
            v = v[np.isfinite(v)]
            if len(v) >= 3:
                out["sec_breadth"][g] = np.mean(v > 0)
        out["rel_mom63"] = X["mom63"][:, i] - out["sec_mom63"]
        return out

    A1 = R / "agg-all-signals-a1"
    meta = pd.read_csv(A1 / "rows.csv.gz")
    F = np.load(A1 / "features.npz", allow_pickle=True)
    names = list(F["names"])
    fam = json.loads((A1 / "families.json").read_text())
    mdl = pickle.loads((R / "stack-fwd/models/1ba5b2d964f147d8abd519deb66289bde7baece93b581a49e34e73d295902042.pkl").read_bytes())
    exposed = sorted(pd.read_csv(R / "point-combo-c1" / "issued_table.csv.gz", usecols=["origin"]).origin.unique())
    w = R / "stack-fwd" / "work"
    sources = [(o, meta, F["X"]) for o in exposed]
    mw = pd.read_csv(w / "rows.csv.gz")
    sources.append(("2026-11-20", mw, np.load(w / "features.npz", allow_pickle=True)["X"]))
    per, repro_bad = [], 0
    for o, mt, XX in sources:
        i = dates.index(o)
        rows = mt.index[mt.origin == o].to_numpy()
        ks = mt.loc[rows, "k"].to_numpy()
        x1 = XX[rows].astype(float).copy()
        v1 = sector_cols(i, lab_v1, False)
        for f in SEC_COLS:
            ref = x1[:, names.index(f)]
            new = v1[f][ks]
            repro_bad += int((~(np.isclose(ref, new, rtol=0, atol=1e-12) | (np.isnan(ref) & np.isnan(new)))).sum())
        lab2 = np.array([label_v2(k, o) for k in range(N)])
        v2 = sector_cols(i, lab2, True)
        x2 = x1.copy()
        for f in SEC_COLS:
            x2[:, names.index(f)] = v2[f][ks]
        m_ = pd.DataFrame({"i": 0}, index=range(len(rows)))
        z1, _ = A.design(x1, m_, fam, names, list(fam))
        z2, _ = A.design(x2, m_, fam, names, list(fam))
        p1 = 0.5 * (A.rpred(mdl["ridge"], z1) + mdl["gbt"].predict(z1))
        p2 = 0.5 * (A.rpred(mdl["ridge"], z2) + mdl["gbt"].predict(z2))
        t1, t2 = set(np.argsort(-p1)[:20]), set(np.argsort(-p2)[:20])
        changed_lab = int((lab_v1[ks] != lab2[ks]).sum())
        per.append({"origin": o, "rows": len(rows), "label_changed_rows": changed_lab, "unknown_v1": int((lab_v1[ks] == "Unknown").sum()),
                    "unknown_v2": int((lab2[ks] == "Unknown").sum()), "etf_rows": int(etf[ks].sum()),
                    "rows_feature_changed": int((~((x1 == x2) | (np.isnan(x1) & np.isnan(x2)))).any(1).sum()),
                    "rank_spearman": float(spearmanr(p1, p2).correlation), "top20_overlap": len(t1 & t2),
                    "mean_abs_pp": float(np.mean(np.abs(p1 - p2)))})
    d = pd.DataFrame(per)
    d.to_csv(OUT / "per_origin.csv", index=False)
    yr = d.assign(y=d.origin.str[:4]).groupby("y").agg(rank_spearman_median=("rank_spearman", "median"), top20_min=("top20_overlap", "min"),
                                                       label_changed_mean=("label_changed_rows", "mean"), unknown_v1=("unknown_v1", "mean"), unknown_v2=("unknown_v2", "mean"))
    res = {"scope": "outcome-blind; frozen v1 model 1ba5b2d9 on v1 vs v2-rule sector features; 407 exposed origins + the 2026-11-20 pipeline-test origin",
           "v1_reproduction_cells_differing": repro_bad, "identity_symbol_steps_without_a_dated_change": unresolved,
           "etf_identities_in_panel": int(etf.sum()), "by_year": yr.round(4).to_dict(orient="index"),
           "live_like_2026_11_20": per[-1], "last_13_exposed": d.iloc[-14:-1][["rank_spearman", "top20_overlap", "label_changed_rows"]].describe().round(4).to_dict()}
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
