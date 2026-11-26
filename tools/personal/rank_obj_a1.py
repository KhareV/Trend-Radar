#!/usr/bin/env python3
"""RANK_OBJ_A1: objective-aligned refit of the incumbent STACK (owner's research-reset blueprint, work package 4; 26 Nov 2026).
Same 53 A1 features, same design matrix (agg_all_signals_a1.design), same walk-forward blocks (refit every 13 exposed origins, train origin
j + 22 <= i, last-25% validation), same ridge penalty scale and GBT hyper-parameters. ONLY the objective changes: the target is the within-origin
centred rank of the label (what the rank-IC evaluation scores), every origin weighs the same (date-balanced), and the GBT uses squared loss on
that rank target. EXPLORATORY_HISTORICAL: all 407 origins exposed. Stages: feasibility (machinery reproduces the saved ALL_RIDGE) | protocol | run."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
OUT = R / "rank-obj-a1"
A1D = R / "agg-all-signals-a1"
SEED = 20261126


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def canon(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def centred_rank_by_origin(y: np.ndarray, iv: np.ndarray) -> np.ndarray:
    from scipy.stats import rankdata
    out = np.full(len(y), np.nan)
    for g in pd.Series(np.arange(len(y))).groupby(iv).indices.values():
        v = y[g]
        ok = np.isfinite(v)
        if ok.sum() > 1:
            col = np.full(len(v), np.nan)
            col[ok] = (rankdata(v[ok]) - 0.5) / ok.sum() - 0.5
            out[g] = col
    return out


def wridge(Z, y, w, alpha):
    """weighted ridge with the A1 penalty scale (alpha x n / 1000) and weighted centring."""
    w = w / w.mean()
    xm = (Z * w[:, None]).sum(0) / w.sum()
    ym = float((y * w).sum() / w.sum())
    Zc = Z - xm
    A = (Zc * w[:, None]).T @ Zc + (alpha * len(Z) / 1000.0) * np.eye(Z.shape[1])
    return np.linalg.solve(A, (Zc * w[:, None]).T @ (y - ym)), xm, ym


def inputs():
    import agg_all_signals_a1 as A
    d = np.load(A1D / "features.npz", allow_pickle=True)
    X, names = d["X"], list(d["names"])
    meta = pd.read_csv(A1D / "rows.csv.gz")
    fam = json.loads((A1D / "families.json").read_text())
    Z, _ = A.design(X, meta, fam, names, list(fam))
    return A, Z, meta


def loop(A, Z, meta, rank_obj: bool, with_gbt: bool):
    from sklearn.ensemble import HistGradientBoostingRegressor
    import liquid250_benchmark_20261125 as L
    y = meta["y"].to_numpy()
    iv = meta["i"].to_numpy()
    grid = sorted(set(iv.tolist()))
    exposed = sorted({int(x) for x in meta[meta.origin.isin(L.exposed())]["i"]})
    yr = centred_rank_by_origin(y, iv)
    nper = pd.Series(iv).map(pd.Series(iv).value_counts()).to_numpy().astype(float)
    w_all = 1.0 / nper
    pr, pg = np.full(len(meta), np.nan), np.full(len(meta), np.nan)
    mr = mg = None
    fits = []
    for n_, s in enumerate(exposed):
        if n_ % A.REFIT == 0 or mr is None:
            tr_o = [j for j in grid if j + 22 <= s]
            tr = np.isin(iv, tr_o) & np.isfinite(y)
            cut = tr_o[int(0.75 * len(tr_o))]
            fit_m, val_m = tr & (iv + 22 <= cut), tr & (iv >= cut)
            if rank_obj:
                best, bl = None, np.inf
                for a in A.ALPHAS:
                    m = wridge(Z[fit_m], yr[fit_m], w_all[fit_m], a)
                    e = float(np.sum(w_all[val_m] * (A.rpred(m, Z[val_m]) - yr[val_m]) ** 2))
                    if e <= bl:
                        best, bl = a, e
                mr = wridge(Z[tr], yr[tr], w_all[tr], best)
                if with_gbt:
                    mg = HistGradientBoostingRegressor(loss="squared_error", **A.GBT).fit(Z[tr], yr[tr], sample_weight=w_all[tr] / w_all[tr].mean())
            else:                                                      # A1's own objective, for the machinery reproduction
                lo, hi = np.nanpercentile(y[tr], [1, 99])
                yc = np.clip(y, lo, hi)
                best, bl = None, np.inf
                for a in A.ALPHAS:
                    m = A.ridge(Z[fit_m], yc[fit_m], a)
                    e = float(np.mean((A.rpred(m, Z[val_m]) - y[val_m]) ** 2))
                    if e <= bl:
                        best, bl = a, e
                mr = A.ridge(Z[tr], yc[tr], best)
            fits.append({"refit_origin": int(s), "alpha": best, "train_rows": int(tr.sum())})
            log("refit", s, "alpha", best)
        m = iv == s
        pr[m] = A.rpred(mr, Z[m])
        if with_gbt and rank_obj:
            pg[m] = mg.predict(Z[m])
    return pr, pg, fits


def stage_feasibility():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "protocol.json").exists():
        raise SystemExit("frozen")
    A, Z, meta = inputs()
    pr, _, _ = loop(A, Z, meta, rank_obj=False, with_gbt=False)
    P = pd.read_csv(A1D / "predictions.csv.gz")
    ok = np.isfinite(P.ALL_RIDGE.to_numpy()) & np.isfinite(pr)
    diff = float(np.max(np.abs(P.ALL_RIDGE.to_numpy()[ok] - pr[ok])))
    r = {"rows_compared": int(ok.sum()), "max_abs_diff_vs_saved_ALL_RIDGE": diff, "gate": "machinery reproduces the saved A1 ALL_RIDGE to <= 1e-8",
         "decision": "FEASIBLE" if diff <= 1e-8 and ok.sum() > 90000 else "STOP: machinery does not reproduce A1"}
    (OUT / "feasibility.json").write_text(json.dumps(r, indent=1))
    print(json.dumps(r, indent=1))


def stage_protocol():
    f = json.loads((OUT / "feasibility.json").read_text())
    if f["decision"] != "FEASIBLE":
        raise SystemExit("feasibility failed")
    if (OUT / "protocol.json").exists():
        raise SystemExit("frozen")
    p = {"schema": "TR_RANK_OBJ_A1_PROTOCOL", "grade": "EXPLORATORY_HISTORICAL (407 exposed origins)", "feasibility": f,
         "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
         "inputs_sha256": {n: hashlib.sha256((A1D / n).read_bytes()).hexdigest() for n in ("features.npz", "rows.csv.gz", "families.json", "predictions.csv.gz")},
         "candidate": "RANK_STACK = mean of within-origin centred ranks of RANK_RIDGE (weighted ridge, rank target, date-balanced, alpha by weighted validation MSE "
                      "on the rank target, A1 grid) and RANK_GBT (A1 GBT hyper-parameters, squared loss on the rank target, date-balanced sample weights)",
         "comparator": "STACK (saved A1 predictions), identical rows and origins",
         "primary": "paired within-origin Spearman IC gain RANK_STACK - STACK on the 407 exposed origins; v11 rule: PROMISING_UNCONFIRMED only if mean >= +0.010, "
                    "conservative p < 0.025, positive origins > 0.55, positive years >= 0.6; FUTILE if the one-sided 95% upper block bound < +0.010; else NOT_SUPPORTED",
         "attribution": ["RANK_RIDGE - ALL_RIDGE", "RANK_GBT - ALL_GBT", "top-20 mean v2 return minus origin mean, paired (descriptive)"],
         "inference": "ADR-FC-02 conservative p, 26-origin block bootstrap (seed 0, as A1)",
         "controls": "machinery reproduction gate (feasibility); the only change vs A1 is the objective, so the paired comparison is its own control",
         "no_tuning": "no other target transform, weights, grid or hyper-parameter after the result", "seed": SEED,
         "trial_count": "1 primary; about 53 earlier looks at these origins (CONSOLIDATION_20261126.md, CPEER_A1, FUND_PIT_A1)"}
    p["sha256"] = canon(p)
    (OUT / "protocol.json").write_text(json.dumps(p, indent=1))
    print("protocol", p["sha256"])


def stage_run():
    from scipy.stats import spearmanr
    from app.forecast import inference as INF
    p = json.loads((OUT / "protocol.json").read_text())
    assert canon({k: v for k, v in p.items() if k != "sha256"}) == p["sha256"]
    assert hashlib.sha256(Path(__file__).read_bytes()).hexdigest() == p["script_sha256"], "script changed"
    for n, h in p["inputs_sha256"].items():
        assert hashlib.sha256((A1D / n).read_bytes()).hexdigest() == h, n
    if (OUT / "results.json").exists():
        raise SystemExit("already run")
    A, Z, meta = inputs()
    pr, pg, fits = loop(A, Z, meta, rank_obj=True, with_gbt=True)
    P = pd.read_csv(A1D / "predictions.csv.gz")
    df = pd.DataFrame({"origin": meta.origin, "a": meta.a, "RANK_RIDGE": pr, "RANK_GBT": pg, "STACK": P.STACK, "ALL_RIDGE": P.ALL_RIDGE, "ALL_GBT": P.ALL_GBT})
    df.to_csv(OUT / "predictions.csv.gz", index=False)
    (OUT / "fits.json").write_text(json.dumps(fits, indent=1))
    lab = pd.read_csv(R / "benchmark-verify-20261125" / "labels-v2.csv.gz", usecols=["origin", "a", "v2"])
    x = df.merge(lab, on=["origin", "a"], how="inner", validate="one_to_one").dropna(subset=["v2", "STACK", "RANK_RIDGE", "RANK_GBT"])
    x["y"] = np.expm1(x.v2) * 100
    g = x.groupby("origin")
    rk = lambda s: (s.rank() - 0.5) / s.count() - 0.5  # noqa: E731
    x["RANK_STACK"] = 0.5 * (g.RANK_RIDGE.transform(rk) + g.RANK_GBT.transform(rk))
    ics = {c: pd.Series({o: spearmanr(gg[c], gg.y).correlation for o, gg in x.groupby("origin")}) for c in ("STACK", "RANK_STACK", "ALL_RIDGE", "RANK_RIDGE", "ALL_GBT", "RANK_GBT")}

    def st(s):
        a = s.dropna().to_numpy()
        return {"mean": float(a.mean()), "ci95": [float(v) for v in INF.block_ci_mean(a, 0.95, 26, 3000)],
                "p": float(INF.conservative_stack(a, n_boot=1500, block_len=26)["p_max"]), "n": int(len(a))}
    gain = (ics["RANK_STACK"] - ics["STACK"]).sort_index()
    yrs = gain.groupby(gain.index.str[:4]).mean()
    res = {"protocol": p["sha256"], "ic": {k: st(v) for k, v in ics.items()}, "gain_primary": st(gain),
           "futility_vs_0.010": INF.futility(gain.to_numpy(), 0.010, level=0.95, block_len=26, n_boot=4000),
           "positive_share": float((gain > 0).mean()), "by_year": yrs.round(4).to_dict(), "years_positive_share": float((yrs > 0).mean()),
           "attribution": {"RANK_RIDGE-ALL_RIDGE": st(ics["RANK_RIDGE"] - ics["ALL_RIDGE"]), "RANK_GBT-ALL_GBT": st(ics["RANK_GBT"] - ics["ALL_GBT"])},
           "corr_with_STACK_median": float(x.groupby("origin").apply(lambda gg: gg.RANK_STACK.corr(gg.STACK, method="spearman")).median())}
    top = {}
    for c in ("STACK", "RANK_STACK"):
        top[c] = x.groupby("origin").apply(lambda gg: gg.nlargest(20, c).y.mean() - gg.y.mean())
    res["top20_excess_pp"] = {"STACK": st(top["STACK"]), "RANK_STACK": st(top["RANK_STACK"]), "gain": st(top["RANK_STACK"] - top["STACK"])}
    r_ = res
    r_["decision"] = ("PROMISING_UNCONFIRMED" if r_["gain_primary"]["mean"] >= 0.010 and r_["gain_primary"]["p"] < 0.025 and r_["positive_share"] > 0.55 and r_["years_positive_share"] >= 0.6
                      else ("FUTILE" if r_["futility_vs_0.010"]["futile"] else "NOT_SUPPORTED"))
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("feasibility", "protocol", "run"))
    globals()["stage_" + ap.parse_args().stage]()


if __name__ == "__main__":
    main()
