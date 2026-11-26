#!/usr/bin/env python3
"""BR1 amendment 1 (recorded before any pilot result was read; amendment-1.json): scale-free and unpenalised W1, rank-copula hindsight feasibility
curves, a planted-signal injection test of the W1 machinery, row-alignment assertions, and one-sided futility bounds for every pilot.
EXPLORATORY_HISTORICAL; HINDSIGHT parts use realised labels and are diagnostics, never forecasts."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm, spearmanr

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import br1_complementarity as B                 # noqa: E402

OUT = B.OUT


def assert_alignment():
    meta = pd.read_csv(B.A1 / "rows.csv.gz")
    for f in ("predictions.csv.gz",):
        for src in (B.A1, B.OPT):
            P = pd.read_csv(src / f, usecols=["i", "a"]) if "a" in pd.read_csv(src / f, nrows=1).columns else pd.read_csv(src / f, usecols=["i"])
            assert np.array_equal(P["i"].to_numpy(), meta["i"].to_numpy()), src
            if "a" in P.columns:
                assert np.array_equal(P["a"].to_numpy(), meta["a"].to_numpy()), src
    S = pd.read_csv(B.SHP / "predictions.csv.gz", usecols=["i"])
    assert np.array_equal(S["i"].to_numpy(), meta["i"].to_numpy()), "SHP i"
    E = np.load(B.ENS / "predictions-seq.npz")
    assert np.array_equal(E["i"], meta["i"].to_numpy()), "ENS i"
    return {"A1_OPT_i_a": True, "SHP_i": True, "ENS_i": True, "note": "SHP predictions carry no `a` column; alignment is by row order with identical i sequence"}


def futility_all(d, preds):
    from app.forecast import inference as INF
    out = {}
    for name, p in preds.items():
        g = B.per_date_gain(d, p).g.to_numpy()
        fu = INF.futility(g, B.MARGIN, level=0.95, block_len=26, n_boot=4000)
        out[name] = fu
    return out


def main():
    res = {"alignment": assert_alignment()}
    df = pd.read_pickle(OUT / "assembled.pkl")
    d = df[df.exposed].copy().reset_index(drop=True)
    X = B.decompose(d)
    d = pd.concat([d, X], axis=1)
    xcols = [f"x_{e}" for e in B.EXPERTS]
    # W1 variants
    lam_saved = B.LAM
    B.LAM = 0.0
    p0, c0 = B.walk(d, xcols)
    B.LAM = lam_saved
    sd = d.groupby("i")[xcols].transform("std").replace(0, np.nan)
    for c in xcols:
        d[c + "_s"] = (d[c] / sd[c]).fillna(0.0)
    p1, c1 = B.walk(d, [c + "_s" for c in xcols])
    variants = {"W1_lam0": p0, "W1_std": p1}
    # rank-copula hindsight curves (Spearman IC -> best scaled gain)
    ok = d[np.isfinite(d.y)].copy()
    ok["e_xs"] = ok.y - ok.groupby("i").y.transform("median")
    ok["sd_xs"] = ok.groupby("i").e_xs.transform("std")
    zr = norm.ppf((ok.groupby("i").e_xs.rank() - 0.5) / ok.groupby("i").e_xs.transform("count"))
    rng = np.random.default_rng(612)
    curve = {}
    for ic in (0.05, 0.10, 0.15, 0.20, 0.25):
        r = 2 * np.sin(np.pi * ic / 6)
        best_runs = []
        for _ in range(5):
            s = r * zr + np.sqrt(1 - r * r) * rng.standard_normal(len(ok))
            best = max(B.per_date_gain(ok, ok.m + k * ok.sd_xs * s).g.mean() for k in (0.02, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5))
            best_runs.append(best)
        realised_ic = float(np.nanmean([spearmanr(g.s, g.e_xs).correlation for _, g in ok.assign(s=s).groupby("i")]))
        curve[str(ic)] = {"gain_pp": float(np.mean(best_runs)), "realised_spearman_ic_last_seed": realised_ic}
    res["rank_copula_curve_HINDSIGHT"] = curve
    # injection test: plant a score expert with Spearman IC ~0.20 to the realised residual (machinery check only)
    r = 2 * np.sin(np.pi * 0.20 / 6)
    dz = d.copy()
    e_all = dz.y - dz.groupby("i").y.transform("median")
    zr_all = norm.ppf(((e_all.groupby(dz.i).rank() - 0.5) / e_all.groupby(dz.i).transform("count")).clip(1e-6, 1 - 1e-6))
    plant = r * np.nan_to_num(np.asarray(zr_all, float)) + np.sqrt(1 - r * r) * np.random.default_rng(7).standard_normal(len(dz))
    dz["x_PLANT"] = plant
    B.LAM = 0.0
    pp, cp = B.walk(dz, xcols + ["x_PLANT"])
    B.LAM = lam_saved
    variants["INJECTION_TEST_W1_plus_planted_IC0.20"] = pp
    # evaluation of variants + futility for all pilots
    pil = pd.read_csv(OUT / "pilot_predictions.csv.gz") if (OUT / "pilot_predictions.csv.gz").exists() else None
    allp = dict(variants)
    if pil is not None:
        assert np.array_equal(pil.a.to_numpy(), d.a.to_numpy()) and np.array_equal(pil.origin.to_numpy(), d.origin.to_numpy())
        for c in ("W1_primary", "W2", "W3", "W4"):
            allp[c] = pd.Series(pil[c].to_numpy(), index=d.index)
    ev = {}
    for name, p in allp.items():
        pg = B.per_date_gain(d, p)
        ev[name] = {"mae_pp": float(pg.e1.mean()), "gain": B.stat(pg.g)}
    fu = futility_all(d, allp)
    for k in ev:
        ev[k]["futility_vs_0.10"] = fu[k]
    res["evaluation"] = ev
    res["coefs"] = {"W1_lam0": c0[-1] if c0 else None, "W1_std": c1[-1] if c1 else None, "INJECTION": cp[-1] if cp else None, "order": xcols + ["x_PLANT"]}
    (OUT / "amendment-1-results.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps({k: v for k, v in res.items() if k != "coefs"}, indent=1, default=float)[:6000])


if __name__ == "__main__":
    main()
