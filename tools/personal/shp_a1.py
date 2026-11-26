#!/usr/bin/env python3
"""SHP_A1 (protocol <research>/shp-a1/protocol.json, sha 2157aae7...): quarterly ownership (promoter, FPI, MF, domestic institutions) as a new ranking
input on top of the OPT_A1 design. EXPLORATORY_HISTORICAL; DIST_RISK_v1, the live journal, the Friday issuance, the confirmation contract and the
RANGE_IV_v1 shadow are not read or changed.  Stages: features | fit | score."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
OUT = RES / "shp-a1"
A1, OPT = RES / "agg-all-signals-a1", RES / "opt-a1"
SHP = RES / "news" / "nse-shp" / "parsed"
IST = ZoneInfo("Asia/Kolkata")
FEATS = ("fpi_pct", "mf_pct", "dii_pct", "promoter_pct", "d_fpi", "d_mf", "d_dii", "d_promoter", "age_days")
KEYS = {"fpi_pct": "institutionsforeign", "mf_pct": "mutualfundsoruti", "dii_pct": "institutionsdomestic", "promoter_pct": "shareholdingofpromoterandpromotergroup"}
EVAL_START = "2022-01-03"


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def check():
    prot = json.loads((OUT / "protocol.json").read_text())
    body = {k: v for k, v in prot.items() if k not in ("sha256", "registered_utc")}
    if hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != prot["sha256"]:
        raise SystemExit("protocol hash does not verify")
    return prot


def stage_features():
    import liquid250_benchmark_20261125 as L
    check()
    c = L.ctx()
    info = c["info"]
    meta = pd.read_csv(A1 / "rows.csv.gz")
    by_sym = defaultdict(list)
    for f in SHP.glob("*.json"):
        r = json.loads(f.read_text())
        if r.get("pct_canon"):
            vals = r["pct_canon"]                                          # percent, lower-cased keys (both taxonomies)
        elif r.get("shares_pct"):
            vals = {k.lower(): float(v) * 100.0 for k, v in r["shares_pct"].items()}     # first-pass parses of 2025+ filings: fractions
        else:
            continue
        r["shares_pct"] = vals
        try:
            b = dt.datetime.strptime(r["broadcast"], "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
            per = dt.datetime.strptime(r["period"], "%d-%b-%Y").date()
        except (KeyError, TypeError, ValueError):
            continue
        by_sym[r["symbol"]].append((b, per, r["shares_pct"]))
    log("issuers with filings", len(by_sym), "filings", sum(len(v) for v in by_sym.values()))
    X = np.full((len(meta), len(FEATS)), np.nan)
    for n_, r in enumerate(meta.itertuples()):
        cut = dt.datetime.fromisoformat(r.origin + "T15:30:00").replace(tzinfo=IST)
        fl = [x for s_ in info[int(r.a)]["symbols"] for x in by_sym.get(s_, ()) if x[0] <= cut]
        if not fl:
            continue
        per = {}
        for b, p, v in fl:
            if p not in per or b > per[p][0]:
                per[p] = (b, v)
        ps = sorted(per)
        cur = per[ps[-1]][1]
        row = [cur.get(KEYS[k], np.nan) for k in ("fpi_pct", "mf_pct", "dii_pct", "promoter_pct")]
        if len(ps) >= 2:
            prev = per[ps[-2]][1]
            row += [cur.get(KEYS[k], np.nan) - prev.get(KEYS[k], np.nan) for k in ("fpi_pct", "mf_pct", "dii_pct", "promoter_pct")]
        else:
            row += [np.nan] * 4
        row.append((cut.date() - per[ps[-1]][0].date()).days)
        X[n_] = row
    np.savez_compressed(OUT / "features-shp.npz", X=X, names=np.array(FEATS))
    ev = (meta["origin"] >= EVAL_START).to_numpy()
    cov = {f: float(np.isfinite(X[ev, j]).mean()) for j, f in enumerate(FEATS)}
    (OUT / "coverage.json").write_text(json.dumps(cov, indent=1))
    log("coverage on evaluation origins", {k: round(v, 3) for k, v in cov.items()})


def stage_fit():
    from sklearn.ensemble import HistGradientBoostingRegressor
    import agg_all_signals_a1 as A
    import opt_a1 as O
    import liquid250_benchmark_20261125 as L
    check()
    d = np.load(A1 / "features.npz", allow_pickle=True)
    dn = np.load(OPT / "features-new.npz", allow_pickle=True)
    ds = np.load(OUT / "features-shp.npz", allow_pickle=True)
    X = np.column_stack([d["X"], dn["X"], ds["X"]])
    names = list(d["names"]) + list(dn["names"]) + list(ds["names"])
    meta = pd.read_csv(A1 / "rows.csv.gz")
    fam = json.loads((A1 / "families.json").read_text())
    fam["OPTIONS"], fam["CORP"], fam["SHP"] = list(O.OPT_FEATS), list(O.CORP_FEATS), list(FEATS)
    A.STORE_ONLY = A.STORE_ONLY + ("OPTIONS", "CORP", "SHP")
    Z, _ = A.design(X, meta, fam, names, list(fam))
    y = meta["y"].to_numpy()
    iv = meta["i"].to_numpy()
    grid = sorted(set(iv.tolist()))
    ev = sorted({int(x) for x in meta[meta.origin.isin(L.exposed()) & (meta.origin >= EVAL_START)]["i"]})
    pr, pg = np.full(len(meta), np.nan), np.full(len(meta), np.nan)
    m_r = m_g = None
    for n_, s in enumerate(ev):
        if n_ % A.REFIT == 0 or m_r is None:
            tr_o = [j for j in grid if j + 22 <= s]
            tr = np.isin(iv, tr_o) & np.isfinite(y)
            cut = tr_o[int(0.75 * len(tr_o))]
            fit_m, val_m = tr & (iv + 22 <= cut), tr & (iv >= cut)
            lo, hi = np.nanpercentile(y[tr], [1, 99])
            yc = np.clip(y, lo, hi)
            best, bl = None, np.inf
            for a in A.ALPHAS:
                mm = A.ridge(Z[fit_m], yc[fit_m], a)
                e = float(np.mean((A.rpred(mm, Z[val_m]) - y[val_m]) ** 2))
                if e <= bl:
                    best, bl = a, e
            m_r = A.ridge(Z[tr], yc[tr], best)
            m_g = HistGradientBoostingRegressor(loss="absolute_error", **A.GBT).fit(Z[tr], yc[tr])
            log("refit", s, "alpha", best)
        m = iv == s
        pr[m], pg[m] = A.rpred(m_r, Z[m]), m_g.predict(Z[m])
    pd.DataFrame({"SHP_RIDGE": pr, "SHP_GBT": pg, "i": iv}).to_csv(OUT / "predictions.csv.gz", index=False)
    log("fit done")


def stage_score():
    import liquid250_benchmark_20261125 as L
    from scipy.stats import rankdata, spearmanr
    from app.forecast import inference as INF
    check()
    meta = pd.read_csv(A1 / "rows.csv.gz")
    Po = pd.read_csv(OPT / "predictions.csv.gz")
    Ps = pd.read_csv(OUT / "predictions.csv.gz")
    Xs = np.load(OUT / "features-shp.npz", allow_pickle=True)["X"]
    y = meta["y"].to_numpy()
    iv = meta["i"].to_numpy()
    ev = sorted({int(x) for x in meta[meta.origin.isin(L.exposed()) & (meta.origin >= EVAL_START)]["i"]})

    def rk(v):
        out = np.full(len(v), np.nan)
        ok = np.isfinite(v)
        if ok.sum() > 1:
            out[ok] = (rankdata(v[ok]) - 0.5) / ok.sum() - 0.5
        return out
    per = defaultdict(list)
    for s in ev:
        m = (iv == s) & np.isfinite(y)
        yy = y[m]
        so = 0.5 * (rk(Po["OPT_RIDGE"].to_numpy()[m]) + rk(Po["OPT_GBT"].to_numpy()[m]))
        sn = 0.5 * (rk(Ps["SHP_RIDGE"].to_numpy()[m]) + rk(Ps["SHP_GBT"].to_numpy()[m]))
        per["ic_opt"].append(spearmanr(so, yy).correlation)
        per["ic_shp"].append(spearmanr(sn, yy).correlation)
        has = np.isfinite(Xs[m, 4])
        if has.sum() > 30:
            per["ic_opt_has"].append(spearmanr(so[has], yy[has]).correlation)
            per["ic_shp_has"].append(spearmanr(sn[has], yy[has]).correlation)
            for j, f in enumerate(FEATS[4:8]):
                v = Xs[m, 4 + j]
                ok = np.isfinite(v)
                if ok.sum() > 30:
                    per[f"uni_{f}"].append(spearmanr(v[ok], yy[ok]).correlation)
        per["top_opt"].append(yy[np.argsort(-so)[:20]].mean() - yy.mean() - 0.426)
        per["top_shp"].append(yy[np.argsort(-sn)[:20]].mean() - yy.mean() - 0.426)

    def st(x):
        x = np.asarray(x, float)
        lo, hi = INF.block_ci_mean(x, 0.95, 26, 3000)
        return {"mean": float(x.mean()), "ci95": [float(lo), float(hi)], "p": float(INF.conservative_stack(x, n_boot=1500, block_len=26)["p_max"]), "n": int(len(x))}
    A_ = {k: np.array(v) for k, v in per.items()}
    res = {"origins": len(ev), "first": meta.loc[meta.i == ev[0], "origin"].iloc[0],
           "ic": {"STACK_OPT": st(A_["ic_opt"]), "STACK_SHP": st(A_["ic_shp"]), "gain_primary": st(A_["ic_shp"] - A_["ic_opt"]),
                  "rows_with_filing_gain": st(A_["ic_shp_has"] - A_["ic_opt_has"])},
           "univariate_ic": {k[4:]: st(v) for k, v in A_.items() if k.startswith("uni_")},
           "top20_net": {"STACK_OPT": st(A_["top_opt"]), "STACK_SHP": st(A_["top_shp"]), "gain": st(A_["top_shp"] - A_["top_opt"])},
           "coverage": json.loads((OUT / "coverage.json").read_text())}
    (OUT / "results.json").write_text(json.dumps(res, indent=1))
    log(json.dumps(res)[:2500])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("features", "fit", "score"))
    {"features": stage_features, "fit": stage_fit, "score": stage_score}[ap.parse_args().stage]()


if __name__ == "__main__":
    main()
