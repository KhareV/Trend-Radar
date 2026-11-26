#!/usr/bin/env python3
"""BR1 (breakthrough cycle 1): can the independently measured increments combine? Complementarity diagnostics, hindsight feasibility curves and a
small pre-declared family of walk-forward combination pilots on TR_LIQ250_BENCHMARK_V2 (owner mandate 2026-11-25). EXPLORATORY_HISTORICAL: all 407
origins were inspected by earlier studies. No live journal, sealed outcome or prospective record is read; nothing live is changed.

  protocol   freeze the family (refuses to overwrite)
  assemble   experts on the 95,927 issued rows (+ the matured median for every grid row, for the residual model)
  diagnose   per-expert common/cross-sectional gains, correlation and overlap matrices, hindsight feasibility curves
  pilots     W1..W4 walk-forward; H1 per-block hindsight of the W1 class (diagnostic only)"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import linprog
from scipy.sparse import csr_matrix, hstack, identity, vstack
from scipy.stats import spearmanr

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

R = trhome.research()
OUT = R / "breakthrough-20261125" / "br1"
A1, OPT, SHP, ENS, CF, C1 = (R / x for x in ("agg-all-signals-a1", "opt-a1", "shp-a1", "ens-rank-e1", "clockfix-r1", "point-combo-c1"))
EXPERTS = ["PRICE_RIDGE", "ALL_RIDGE", "ALL_GBT", "OPT_RIDGE", "OPT_GBT", "PRICE_RIDGE_CF", "ALL_RIDGE_CF", "SHP_RIDGE", "SHP_GBT", "TCN", "GRU"]
SCORE_ONLY = {"TCN", "GRU"}                     # rank-trained sequence scores: cross-sectional information only
REFIT, MIN_ORIGINS, LAM, MARGIN = 13, 52, 0.01, 0.10


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def canon(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def stage_protocol():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "protocol.json").exists():
        raise SystemExit("protocol frozen")
    p = {"schema": "TR_BR1_PROTOCOL", "grade": "EXPLORATORY_HISTORICAL (every origin was inspected by earlier studies; nothing here is confirmation)",
         "population": "TR_LIQ250_BENCHMARK_V2: 407 exposed origins, 95,927 issued rows, 95,893 scored; label v2 simple return in pp; next regular open -> 20th regular close",
         "baseline": "matured median m (C1 issued table); every pilot falls back to m when it cannot issue",
         "experts": EXPERTS, "expert_sources": "saved walk-forward out-of-sample predictions: A1 (PRICE/ALL ridge, ALL GBT), OPT_A1 (ridge, GBT), CLOCKFIX_R1 (clock-corrected ridges), SHP_A1 (2022+, 61.6% of rows), ENS_RANK_E1 (TCN, GRU seed-mean scores)",
         "decomposition": "for expert j at origin t: common c_jt = mean_t(p_j) - m_t ; cross-sectional x_j = p_j - mean_t(p_j) ; score experts: x_j = within-date z-score",
         "diagnostics": ["per-expert paired gain vs m: raw, m + x_j (cross-sectional only), m + c_j (common only)", "within-date correlation of x_j; date-balanced Spearman IC of x_j; correlation of row gains; overlap",
                         "HINDSIGHT_DIAGNOSTIC feasibility curves on actual labels: a synthetic signal with correlation rho to the realised cross-sectional residual (or to the realised common miss), optimally scaled (rho x sigma), 10 noise seeds; NOT a forecast"],
         "pilots": {"W1_primary": "m + sum_j w_j x_j ; w >= 0 ; date-balanced LAD + 0.01 x sum w ; missing x -> 0",
                    "W2": "W1 + sum_j v_j c_j (v >= 0)",
                    "W3": "m + lambda x demean_t(f) ; f = HistGradientBoosting(absolute_error) of clip(y - m) on the A1 53-feature design, trained on all matured grid rows; lambda in {0, .25, .5, 1, 2} by nested validation (last 25% of training origins, 22-session gap)",
                    "W4": "W1 with separate weights per within-date vol63 tercile (low / mid / high)"},
         "schedule": "refit every 13 exposed origins; training rows: exposed (W1, W2, W4) or all grid (W3) origins j with j + 22 <= s on the A1 index and a finite label; fallback m until 52 training origins exist",
         "evaluation": "date-balanced MAE (pp); paired gain vs m with 26-origin block 95% CI (3,000 draws); conservative stack p vs 0; Holm over the 4 pilots; by year; coverage; Spearman IC of (p - m)",
         "decision": "development pass only if the one-sided 95% lower bound of the gain exceeds +0.10 pp (still exploratory; confirmation needs fresh origins)",
         "hindsight_H1": "per 13-origin block, in-sample LAD of the W1 class on that block's own outcomes: an upper diagnostic, never a forecast"}
    p["sha256"] = canon(p)
    (OUT / "protocol.json").write_text(json.dumps(p, indent=1))
    log("protocol", p["sha256"])


def check():
    p = json.loads((OUT / "protocol.json").read_text())
    assert canon({k: v for k, v in p.items() if k != "sha256"}) == p["sha256"]
    return p


def stage_assemble():
    check()
    import liquid250_benchmark_20261125 as L
    meta = pd.read_csv(A1 / "rows.csv.gz")
    P = pd.read_csv(A1 / "predictions.csv.gz")
    O = pd.read_csv(OPT / "predictions.csv.gz")
    S = pd.read_csv(SHP / "predictions.csv.gz")
    E = np.load(ENS / "predictions-seq.npz")
    df = meta[["origin", "i", "a", "v2"]].copy()
    for c in ("PRICE_RIDGE", "ALL_RIDGE", "ALL_GBT"):
        df[c] = P[c].to_numpy()
    df["OPT_RIDGE"], df["OPT_GBT"] = O["OPT_RIDGE"].to_numpy(), O["OPT_GBT"].to_numpy()
    df["SHP_RIDGE"], df["SHP_GBT"] = S["SHP_RIDGE"].to_numpy(), S["SHP_GBT"].to_numpy()
    df["TCN"], df["GRU"] = np.nanmean(E["TCN"], axis=0), np.nanmean(E["GRU"], axis=0)
    cf = pd.read_csv(CF / "member_predictions.csv.gz")[["origin", "a", "PRICE_RIDGE_corrected", "ALL_RIDGE_corrected"]]
    df = df.merge(cf.rename(columns={"PRICE_RIDGE_corrected": "PRICE_RIDGE_CF", "ALL_RIDGE_corrected": "ALL_RIDGE_CF"}), on=["origin", "a"], how="left")
    # matured median for every grid origin (same function and pool as the benchmark)
    pool = {int(i): g["v2"].to_numpy()[np.isfinite(g["v2"].to_numpy())] for i, g in df.groupby("i")}
    grid = sorted(pool)
    hm = L.matured_median(pool, grid)
    df["m"] = df["i"].map(lambda i: hm.get(i, (np.nan,))[0])
    df["y"] = np.expm1(df["v2"]) * 100.0
    tab = pd.read_csv(C1 / "issued_table.csv.gz")[["origin", "a", "m"]].rename(columns={"m": "m_c1"})
    chk = df.merge(tab, on=["origin", "a"], how="inner")
    assert len(chk) == 95927 and np.allclose(chk.m, chk.m_c1), "matured median differs from the frozen issued table"
    df["exposed"] = df.set_index(["origin", "a"]).index.isin(tab.set_index(["origin", "a"]).index)
    F = np.load(A1 / "features.npz", allow_pickle=True)
    df["vol63"] = F["X"][:, list(F["names"]).index("vol63")]
    df.to_pickle(OUT / "assembled.pkl")
    ex = df[df.exposed]
    log("assembled", len(df), "grid rows;", len(ex), "exposed; scored", int(np.isfinite(ex.y).sum()), "; expert coverage", {e: round(float(np.isfinite(ex[e]).mean()), 3) for e in EXPERTS})


def decompose(d):
    """common and cross-sectional parts per expert (within origin, over issued rows with a finite expert value)."""
    out = {}
    g = d.groupby("i")
    for e in EXPERTS:
        v = d[e]
        mu = g[e].transform("mean")
        if e in SCORE_ONLY:
            sd = g[e].transform("std")
            out[f"x_{e}"] = ((v - mu) / sd).fillna(0.0)
            out[f"c_{e}"] = 0.0
        else:
            out[f"x_{e}"] = (v - mu).fillna(0.0)
            out[f"c_{e}"] = (mu - d["m"]).fillna(0.0)
    return pd.DataFrame(out, index=d.index)


def per_date_gain(d, pred):
    e0 = (d.y - d.m).abs()
    e1 = (d.y - pred).abs()
    ok = np.isfinite(d.y)
    t = pd.DataFrame({"i": d.i[ok], "g": (e0 - e1)[ok], "e1": e1[ok], "e0": e0[ok]})
    return t.groupby("i").agg(g=("g", "mean"), e1=("e1", "mean"), e0=("e0", "mean"))


def stat(series):
    from app.forecast import inference as INF
    x = np.asarray(series, float)
    lo, hi = INF.block_ci_mean(x, 0.95, 26, 3000)
    p = INF.conservative_stack(x, n_boot=1500, block_len=26)["p_max"]
    return {"mean": float(x.mean()), "ci95": [float(lo), float(hi)], "p_vs_0": float(p)}


def stage_diagnose():
    check()
    df = pd.read_pickle(OUT / "assembled.pkl")
    d = df[df.exposed].copy()
    X = decompose(d)
    res = {"experts": {}}
    for e in EXPERTS:
        raw = d[e].where(np.isfinite(d[e]), d.m) if e not in SCORE_ONLY else None
        r = {"coverage": float(np.isfinite(d[e]).mean())}
        if raw is not None:
            r["raw_gain"] = stat(per_date_gain(d, raw).g)
            r["common_only_gain"] = stat(per_date_gain(d, d.m + X[f"c_{e}"]).g)
        r["xs_only_gain"] = stat(per_date_gain(d, d.m + X[f"x_{e}"] * (1.0 if e not in SCORE_ONLY else 0.0)).g) if e not in SCORE_ONLY else None
        ic = [spearmanr(g[f"x_{e}"], g.y).correlation for _, g in pd.concat([d[["i", "y"]], X], axis=1).dropna(subset=["y"]).groupby("i") if g[f"x_{e}"].std() > 0]
        r["xs_ic"] = float(np.nanmean(ic))
        res["experts"][e] = r
        log(e, {k: (round(v["mean"], 4) if isinstance(v, dict) else v) for k, v in r.items()})
    xs = X[[f"x_{e}" for e in EXPERTS]]
    res["xs_correlation"] = xs.corr().round(3).to_dict()
    gains = pd.DataFrame({e: (d.y - d.m).abs() - (d.y - d[e]).abs() for e in EXPERTS if e not in SCORE_ONLY}).dropna()
    res["row_gain_correlation"] = gains.corr().round(3).to_dict()
    # hindsight feasibility curves (actual labels; synthetic signals; NOT forecasts)
    ok = d[np.isfinite(d.y)].copy()
    ok["med_t"] = ok.groupby("i").y.transform("median")
    ok["e_xs"] = ok.y - ok.med_t
    ok["sd_xs"] = ok.groupby("i").e_xs.transform("std")
    u = ok.groupby("i").agg(u=("med_t", "first"), m=("m", "first"))
    u["miss"] = u.u - u.m
    sd_c = float(u.miss.std())
    rng = np.random.default_rng(612)
    curves = {"xs": {}, "common": {}, "sd_common_pp": sd_c, "sd_xs_median_pp": float(ok.groupby("i").e_xs.std().median())}
    for rho in (0.03, 0.05, 0.07, 0.10, 0.14, 0.20, 0.30):
        gx, gc = [], []
        for _ in range(10):
            z = ok.e_xs / ok.sd_xs
            s = rho * z + np.sqrt(1 - rho ** 2) * rng.standard_normal(len(ok))
            gx.append(per_date_gain(ok, ok.m + rho * ok.sd_xs * s).g.mean())
            zc = (u.miss - u.miss.mean()) / sd_c
            sc = rho * zc + np.sqrt(1 - rho ** 2) * rng.standard_normal(len(u))
            adj = ok.i.map(rho * sd_c * sc)
            gc.append(per_date_gain(ok, ok.m + adj).g.mean())
        curves["xs"][str(rho)] = float(np.mean(gx))
        curves["common"][str(rho)] = float(np.mean(gc))
    res["feasibility_curves_HINDSIGHT"] = curves
    log("curves", curves)
    (OUT / "diagnose.json").write_text(json.dumps(res, indent=1))


def lad(Xm, r, w, lam):
    """min sum w_i |r_i - X_i b| + lam sum b, b >= 0 (HiGHS)."""
    n, k = Xm.shape
    A = csr_matrix(Xm)
    I = identity(n, format="csr")
    Aub = vstack([hstack([A, -I]), hstack([-A, -I])]).tocsr()
    bub = np.r_[r, -r]
    c = np.r_[np.full(k, lam), w]
    res = linprog(c, A_ub=Aub, b_ub=bub, bounds=[(0, None)] * (k + n), method="highs-ipm")
    if res.status != 0:
        raise RuntimeError(res.message)
    return res.x[:k]


def walk(d, Xcols, terciles=False):
    """W1/W2/W4: walk-forward LAD on exposed rows; returns prediction, coefficients per refit."""
    exp_i = sorted(d.i.unique())
    pred = d.m.copy()
    coefs = []
    b = None
    if terciles:
        tr = d.groupby("i").vol63.rank(pct=True)
        terc = np.where(tr <= 1 / 3, 0, np.where(tr <= 2 / 3, 1, 2))
        base = d[Xcols].to_numpy()
        Xall = np.zeros((len(d), 3 * len(Xcols)))
        for t in range(3):
            Xall[terc == t, t * len(Xcols):(t + 1) * len(Xcols)] = base[terc == t]
    else:
        Xall = d[Xcols].to_numpy()
    r_all = (d.y - d.m).to_numpy()
    iv = d.i.to_numpy()
    for n_, s in enumerate(exp_i):
        if n_ % REFIT == 0:
            tr_o = [j for j in exp_i if j + 22 <= s]
            if len(tr_o) >= MIN_ORIGINS:
                msk = np.isin(iv, tr_o) & np.isfinite(r_all)
                cnt = pd.Series(iv[msk]).map(pd.Series(iv[msk]).value_counts()).to_numpy()
                w = 1.0 / (cnt * len(tr_o))
                rr = np.clip(r_all[msk], *np.percentile(r_all[msk], [1, 99]))
                b = lad(Xall[msk], rr, w, LAM)
                coefs.append({"refit_i": int(s), "train_origins": len(tr_o), "b": b.round(5).tolist()})
            else:
                b = None
        m = iv == s
        if b is not None:
            pred[m] = d.m[m] + Xall[m] @ b
    return pred, coefs


def stage_pilots():
    check()
    from sklearn.ensemble import HistGradientBoostingRegressor
    import agg_all_signals_a1 as A
    df = pd.read_pickle(OUT / "assembled.pkl")
    d = df[df.exposed].copy().reset_index(drop=True)
    X = decompose(d)
    d = pd.concat([d, X], axis=1)
    xcols = [f"x_{e}" for e in EXPERTS]
    ccols = [f"c_{e}" for e in EXPERTS if e not in SCORE_ONLY]
    out, preds = {}, {}
    for name, cols, terc in (("W1_primary", xcols, False), ("W2", xcols + ccols, False), ("W4", xcols, True)):
        p, co = walk(d, cols, terc)
        preds[name] = p
        out[name] = {"coefs": co}
        log(name, "done", len(co), "refits")
    # W3: residual GBT on the A1 design, all grid rows for training
    meta = pd.read_csv(A1 / "rows.csv.gz")
    F = np.load(A1 / "features.npz", allow_pickle=True)
    fam = json.loads((A1 / "families.json").read_text())
    Z, _ = A.design(F["X"], meta, fam, list(F["names"]), list(fam))
    iv = df.i.to_numpy()
    r = (df.y - df.m).to_numpy()
    grid = sorted(set(iv.tolist()))
    exp_i = sorted(d.i.unique())
    exrows = np.flatnonzero(df.exposed.to_numpy())
    f_ex = pd.Series(np.nan, index=d.index)
    lam_hist = []
    model, lam = None, 0.0
    pos = {k: n for n, k in enumerate(exrows)}
    for n_, s in enumerate(exp_i):
        if n_ % REFIT == 0:
            tr_o = [j for j in grid if j + 22 <= s]
            tr = np.isin(iv, tr_o) & np.isfinite(r)
            lo, hi = np.nanpercentile(r[tr], [1, 99])
            rc = np.clip(r, lo, hi)
            cut = tr_o[int(0.75 * len(tr_o))]
            fit_m, val_m = tr & (iv + 22 <= cut), tr & (iv >= cut)
            mv = HistGradientBoostingRegressor(loss="absolute_error", max_iter=200, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=200, l2_regularization=1.0, random_state=0).fit(Z[fit_m], rc[fit_m])
            fv = pd.Series(mv.predict(Z[val_m]))
            vi = iv[val_m]
            fv = (fv - fv.groupby(vi).transform("mean")).to_numpy()
            yv, mv_ = df.y.to_numpy()[val_m], df.m.to_numpy()[val_m]
            best, bl = 0.0, np.inf
            for L_ in (0.0, 0.25, 0.5, 1.0, 2.0):
                e = pd.Series(np.abs(yv - (mv_ + L_ * fv))).groupby(vi).mean().mean()
                if e < bl - 1e-12:
                    best, bl = L_, e
            lam = best
            model = HistGradientBoostingRegressor(loss="absolute_error", max_iter=200, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=200, l2_regularization=1.0, random_state=0).fit(Z[tr], rc[tr])
            lam_hist.append({"refit_i": int(s), "lambda": lam, "train_rows": int(tr.sum())})
            log("W3 refit", s, "lambda", lam)
        rows = exrows[iv[exrows] == s]
        f = model.predict(Z[rows])
        f_ex.iloc[[pos[k] for k in rows]] = f - f.mean()
        idx = [pos[k] for k in rows]
        f_ex.iloc[idx] = lam * f_ex.iloc[idx]
    preds["W3"] = d.m + f_ex.fillna(0.0)
    out["W3"] = {"lambda_by_refit": lam_hist}
    # H1: per-block hindsight of the W1 class (diagnostic)
    h1, blocks = [], [exp_i[k:k + 13] for k in range(0, len(exp_i), 13)]
    for blk in blocks:
        msk = d.i.isin(blk).to_numpy() & np.isfinite(d.y.to_numpy())
        cnt = d.i[msk].map(d.i[msk].value_counts()).to_numpy()
        b = lad(d.loc[msk, xcols].to_numpy(), (d.y - d.m).to_numpy()[msk], 1.0 / (cnt * len(blk)), 0.0)
        g = per_date_gain(d[msk], d.m[msk] + d.loc[msk, xcols].to_numpy() @ b).g
        h1.append((len(blk), float(g.mean())))
    out["H1_hindsight_W1_class_gain_pp"] = float(sum(n * g for n, g in h1) / sum(n for n, _ in h1))
    # evaluation
    from app.forecast import inference as INF          # noqa: F401
    pv = {}
    for name, p in preds.items():
        pg = per_date_gain(d, p)
        st = stat(pg.g)
        dd = d.assign(adj=p - d.m)
        ic = [spearmanr(g.adj, g.y).correlation for _, g in dd.dropna(subset=["y"]).groupby("i") if g.adj.std() > 0]
        yr = pg.g.groupby(d.groupby("i").origin.first().str[:4]).mean().round(4).to_dict()
        out[name].update({"mae_pp": float(pg.e1.mean()), "median_mae_pp": float(pg.e0.mean()), "gain": st, "issued_share_non_fallback": float((p != d.m).mean()),
                          "adj_ic_dates": len(ic), "adj_ic_mean": float(np.nanmean(ic)) if ic else None, "by_year": yr,
                          "dev_pass_lower_bound_gt_0.10": bool(st["ci95"][0] > MARGIN)})
        pv[name] = st["p_vs_0"]
        log(name, round(out[name]["mae_pp"], 4), st)
    order = sorted(pv, key=pv.get)
    holm = {}
    for k_, nm in enumerate(order):
        holm[nm] = min(1.0, max(holm.get(order[k_ - 1], 0) if k_ else 0, (len(order) - k_) * pv[nm]))
    out["holm_p"] = holm
    pd.DataFrame({k: v for k, v in preds.items()}).assign(origin=d.origin, a=d.a).to_csv(OUT / "pilot_predictions.csv.gz", index=False)
    (OUT / "pilots.json").write_text(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    {"protocol": stage_protocol, "assemble": stage_assemble, "diagnose": stage_diagnose, "pilots": stage_pilots}[sys.argv[1]]()
