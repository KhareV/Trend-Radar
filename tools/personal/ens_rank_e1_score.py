#!/usr/bin/env python3
"""ENS_RANK_E1 scoring (protocol <research>/ens-rank-e1/protocol.json, sha 741d8333...). Stage 1 writes the prediction-only diversity check
(diversity.json) BEFORE any outcome is read; stage 2 scores members and the fixed equal-weight rank ensembles. EXPLORATORY_HISTORICAL."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import rankdata, spearmanr

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
OUT = RES / "ens-rank-e1"
A1 = RES / "agg-all-signals-a1"
RT = 0.426                                                              # BASE round trip at Rs 5 lakh (costs.py), as in A1


def rk(v):
    out = np.full(len(v), np.nan)
    ok = np.isfinite(v)
    if ok.sum() > 1:
        out[ok] = (rankdata(v[ok]) - 0.5) / ok.sum() - 0.5
    return out


def main():
    import liquid250_benchmark_20261125 as L
    from app.forecast import inference as INF
    prot = json.loads((OUT / "protocol.json").read_text())
    body = {k: v for k, v in prot.items() if k not in ("sha256", "registered_utc")}
    assert hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == prot["sha256"]
    meta = pd.read_csv(A1 / "rows.csv.gz")
    P = pd.read_csv(A1 / "predictions.csv.gz")
    d = np.load(A1 / "features.npz", allow_pickle=True)
    mom = d["X"][:, list(d["names"]).index("mom12_1")]
    sq = np.load(OUT / "predictions-seq.npz")
    assert np.array_equal(sq["i"], meta["i"].to_numpy())
    iv = meta["i"].to_numpy()
    exposed = sorted({int(x) for x in meta[meta.origin.isin(L.exposed())]["i"]})
    # member scores as within-origin ranks; sequence members averaged over seeds by rank
    S = {k: np.full(len(meta), np.nan) for k in ("ALL_RIDGE", "ALL_GBT", "MOM12_1", "TCN", "GRU")}
    for s in exposed:
        m = np.where(iv == s)[0]
        S["ALL_RIDGE"][m] = rk(P["ALL_RIDGE"].to_numpy()[m])
        S["ALL_GBT"][m] = rk(P["ALL_GBT"].to_numpy()[m])
        S["MOM12_1"][m] = rk(mom[m])
        for a in ("TCN", "GRU"):
            S[a][m] = rk(np.nanmean(np.vstack([rk(sq[a][k, m]) for k in range(sq[a].shape[0])]), axis=0))
    stack = 0.5 * (S["ALL_RIDGE"] + S["ALL_GBT"])
    # ---- stage 1: diversity from predictions only (no outcome read) ----
    div = {}
    for k in ("TCN", "GRU", "MOM12_1"):
        cs = []
        for s in exposed:
            m = (iv == s) & np.isfinite(S[k]) & np.isfinite(stack)
            if m.sum() > 20:
                cs.append(spearmanr(S[k][m], stack[m]).correlation)
        div[k] = float(np.mean(cs))
    pair = {}
    for a in S:
        for b in S:
            if a < b:
                cs = [spearmanr(S[a][(iv == s)], S[b][(iv == s)], nan_policy="omit").correlation for s in exposed]
                pair[f"{a}|{b}"] = float(np.nanmean(cs))
    diverse = [k for k, v in div.items() if v < 0.80]
    (OUT / "diversity.json").write_text(json.dumps({"corr_with_STACK": div, "pairwise": pair, "passes_rule_lt_0.80": diverse}, indent=1))
    print("diversity (prediction-only):", {k: round(v, 3) for k, v in div.items()}, "->", diverse, flush=True)
    ens = {"STACK": ["ALL_RIDGE", "ALL_GBT"], "ENS_SEQ": ["ALL_RIDGE", "ALL_GBT", "TCN", "GRU"], "ENS_FULL": ["ALL_RIDGE", "ALL_GBT", "TCN", "GRU", "MOM12_1"],
           "ENS_DIVERSE": ["ALL_RIDGE", "ALL_GBT"] + diverse}
    scores = {**{k: S[k] for k in S}, **{e: np.nanmean(np.vstack([S[k] for k in mem]), axis=0) for e, mem in ens.items()}}
    # ---- stage 2: outcomes ----
    y = meta["y"].to_numpy()
    per = {k: {"ic": [], "top": []} for k in scores}
    for s in exposed:
        m = (iv == s) & np.isfinite(y)
        yy = y[m]
        for k, v in scores.items():
            vv = v[m]
            ok = np.isfinite(vv)
            per[k]["ic"].append(spearmanr(vv[ok], yy[ok]).correlation)
            top = np.argsort(-np.where(ok, vv, -np.inf), kind="mergesort")[:20]
            per[k]["top"].append(yy[top].mean() - yy.mean())

    def st(x, h0=0.0):
        x = np.asarray(x, float)
        lo, hi = INF.block_ci_mean(x, 0.95, 26, 3000)
        return {"mean": float(x.mean()), "ci95": [float(lo), float(hi)], "p": float(INF.conservative_stack(x - h0, n_boot=1500, block_len=26)["p_max"]), "neff": float(INF.effective_n(x))}
    res = {"protocol_sha256": prot["sha256"], "diversity": json.loads((OUT / "diversity.json").read_text()), "ensembles": ens, "origins": len(exposed),
           "ic": {k: st(v["ic"]) for k, v in per.items()}, "top20_gross": {k: st(v["top"]) for k, v in per.items()}, "top20_net": {k: st(np.array(v["top"]) - RT) for k, v in per.items()}}
    prim = {e: st(np.array(per[e]["ic"]) - np.array(per["STACK"]["ic"])) for e in ("ENS_SEQ", "ENS_FULL", "ENS_DIVERSE")}
    order = sorted(prim, key=lambda e: prim[e]["p"])
    run, holm = 0.0, {}
    for r_, e in enumerate(order):
        run = max(run, min(1.0, (len(order) - r_) * prim[e]["p"]))
        holm[e] = run
    res["primary_ic_gain_vs_STACK"] = prim
    res["holm"] = holm
    keep, cur = [], ["ALL_RIDGE", "ALL_GBT"]
    for k in ("TCN", "GRU", "MOM12_1"):
        before = np.nanmean(np.vstack([S[x] for x in cur]), axis=0)
        after = np.nanmean(np.vstack([S[x] for x in cur + [k]]), axis=0)
        icb, ica, tb, ta = [], [], [], []
        for s in exposed:
            m = (iv == s) & np.isfinite(y)
            yy = y[m]
            icb.append(spearmanr(before[m], yy).correlation)
            ica.append(spearmanr(after[m], yy).correlation)
            tb.append(yy[np.argsort(-before[m])[:20]].mean() - yy.mean())
            ta.append(yy[np.argsort(-after[m])[:20]].mean() - yy.mean())
        dic, dtop = float(np.mean(ica) - np.mean(icb)), float(np.mean(ta) - np.mean(tb))
        kept = dic > 0 and dtop >= 0
        keep.append({"member": k, "delta_ic": dic, "delta_top20": dtop, "kept": kept})
        if kept:
            cur = cur + [k]
    res["sequential_admission"] = keep
    res["final_ensemble"] = cur
    (OUT / "results.json").write_text(json.dumps(res, indent=1))
    for k in scores:
        print(k, "IC %.4f [%.4f,%.4f]" % (res["ic"][k]["mean"], *res["ic"][k]["ci95"]), "top20 net %.3f [%.3f,%.3f]" % (res["top20_net"][k]["mean"], *res["top20_net"][k]["ci95"]))
    print("primary", {e: (round(v["mean"], 4), [round(x, 4) for x in v["ci95"]], round(v["p"], 4)) for e, v in prim.items()}, "holm", holm)
    print("admission", keep, "final", cur)


if __name__ == "__main__":
    main()
