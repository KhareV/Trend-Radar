#!/usr/bin/env python3
"""OPT_A1 (protocol <research>/opt-a1/protocol.json, sha 93d9c97a...): exchange derivatives and corporate-action/market-cap inputs added to the
AGG_ALL_SIGNALS_A1 design. EXPLORATORY_HISTORICAL on the frozen v2 rows; DIST_RISK_v1, the live journal, the Friday issuance and the confirmation
contract are not read or changed.

  features  option / futures / corporate-action / market-cap features for every A1 row (same order), as of the origin session
  fit       walk-forward ridge + GBT on A1 features + the new families (refit every 13 origins, matured rows only)
  score     primary IC gain of STACK_OPT over A1 STACK; F&O-row IC; top-20 net; point MAE (no claim); implied-vol range vs the EWMA range"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import io
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
OUT = RES / "opt-a1"
A1 = RES / "agg-all-signals-a1"
R_FREE = 0.065
OPT_FEATS = ("iv_atm", "iv_term", "iv_skew", "cp_spread", "vrp", "fut_basis", "oi_fut_chg5", "pcr_oi", "opt_activity")
CORP_FEATS = ("div_yield_12m", "log_mcap", "issuance_252")


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def check():
    prot = json.loads((OUT / "protocol.json").read_text())
    body = {k: v for k, v in prot.items() if k not in ("sha256", "registered_utc")}
    if hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != prot["sha256"]:
        raise SystemExit("protocol hash does not verify")
    return prot


def _ncdf(x):
    from scipy.special import ndtr
    return ndtr(x)


def bs_price(S, K, T, sig, call):
    d1 = (np.log(S / K) + (R_FREE + 0.5 * sig ** 2) * T) / (sig * np.sqrt(T))
    d2 = d1 - sig * np.sqrt(T)
    c = S * _ncdf(d1) - K * np.exp(-R_FREE * T) * _ncdf(d2)
    return np.where(call, c, c - S + K * np.exp(-R_FREE * T))


def implied_vol(price, S, K, T, call):
    lo, hi = np.full(len(price), 0.01), np.full(len(price), 3.0)
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        v = bs_price(S, K, T, mid, call)
        hi = np.where(v > price, mid, hi)
        lo = np.where(v > price, lo, mid)
    iv = 0.5 * (lo + hi)
    intrinsic = np.where(call, np.maximum(S - K * np.exp(-R_FREE * T), 0), np.maximum(K * np.exp(-R_FREE * T) - S, 0))
    return np.where((price > intrinsic + 1e-6) & (iv > 0.011) & (iv < 2.99), iv, np.nan)


def day_features(df: pd.DataFrame, spot: dict, d: dt.date) -> dict:
    out = {}
    df = df.copy()
    df["expiry"] = pd.to_datetime(df["expiry"]).dt.date
    for sym, g in df.groupby("symbol"):
        S = spot.get(sym)
        o = g[g["inst"] == "OPTSTK"]
        fut = g[g["inst"] == "FUTSTK"].sort_values("expiry")
        rec = {"oi_fut_total": float(fut["oi"].sum()) if len(fut) else np.nan, "opt_contracts": float(o["volume"].sum()) if len(o) else np.nan}
        if S and S > 0 and len(o):
            exps = sorted(e for e in o["expiry"].unique() if (e - d).days >= 7)
            ivs = {}
            for tag_, e in zip(("near", "next"), exps[:2]):
                oe = o[o["expiry"] == e]
                T = max((e - d).days, 1) / 365.0
                ks = np.sort(oe["strike"].unique())
                if not len(ks):
                    continue
                atm = ks[np.argmin(np.abs(ks - S))]
                row = {}
                for typ, call in (("CE", True), ("PE", False)):
                    x = oe[(oe["strike"] == atm) & (oe["otype"] == typ)]
                    row[typ] = float(implied_vol(x["settle"].to_numpy()[:1], np.array([S]), np.array([atm]), T, np.array([call]))[0]) if len(x) else np.nan
                ivs[tag_] = row
                if tag_ == "near":
                    kp, kc = ks[np.argmin(np.abs(ks - 0.9 * S))], ks[np.argmin(np.abs(ks - 1.1 * S))]
                    p_ = oe[(oe["strike"] == kp) & (oe["otype"] == "PE")]
                    c_ = oe[(oe["strike"] == kc) & (oe["otype"] == "CE")]
                    ivp = float(implied_vol(p_["settle"].to_numpy()[:1], np.array([S]), np.array([kp]), T, np.array([False]))[0]) if len(p_) else np.nan
                    ivc = float(implied_vol(c_["settle"].to_numpy()[:1], np.array([S]), np.array([kc]), T, np.array([True]))[0]) if len(c_) else np.nan
                    rec["iv_skew"] = ivp - ivc
                    ne = o[o["expiry"] == e]
                    co, po = ne[ne["otype"] == "CE"]["oi"].sum(), ne[ne["otype"] == "PE"]["oi"].sum()
                    rec["pcr_oi"] = float(po / co) if co > 0 else np.nan
            if "near" in ivs:
                n_ = ivs["near"]
                rec["iv_atm"] = np.nanmean([n_.get("CE", np.nan), n_.get("PE", np.nan)])
                rec["cp_spread"] = n_.get("CE", np.nan) - n_.get("PE", np.nan)
                if "next" in ivs:
                    rec["iv_term"] = np.nanmean([ivs["next"].get("CE", np.nan), ivs["next"].get("PE", np.nan)]) - rec["iv_atm"]
        if S and S > 0 and len(fut):
            f0 = fut.iloc[0]
            days = max((f0["expiry"] - d).days, 1)
            rec["fut_basis"] = (f0["settle"] / S - 1.0) * 365.0 / days - R_FREE
        out[sym] = rec
    return out


DIV = re.compile(r"(?:DIV|DV)[^R]*R[SE]\.?\s*-?\s*([\d.]+)", re.I)


def stage_features():
    import liquid250_benchmark_20261125 as L
    check()
    c = L.ctx()
    bp, info, row_of = c["bp"], c["info"], c["row_of"]
    dates = list(bp.dates)
    ixp = {d: i for i, d in enumerate(dates)}
    meta = pd.read_csv(A1 / "rows.csv.gz")
    sym_rows = defaultdict(list)
    for a, x in enumerate(info):
        if row_of[a] >= 0:
            for s_ in x["symbols"]:
                sym_rows[s_].append(int(row_of[a]))
    with np.errstate(all="ignore"):
        lr = np.full(bp.close.shape, np.nan)
        lr[:, 1:] = np.log(bp.close[:, 1:] / bp.close[:, :-1])
    rv21 = pd.DataFrame(lr.T).rolling(21, min_periods=15).std().to_numpy().T * math.sqrt(252)

    def row_for(sym, i):
        for k in sym_rows.get(sym, ()):
            if np.isfinite(bp.raw_close[k, i]):
                return k
        return None
    # per-day aggregates for every held F&O file; full option features on the grid origins
    fo_dir = RES / "nse-fo"
    held = sorted(f.name[:10] for f in fo_dir.glob("*.csv.gz"))
    origins = sorted(set(meta["origin"]))
    agg = {}                                                           # (date) -> {sym: {oi_fut_total, opt_contracts}}
    feats = {}                                                         # (origin, panel row) -> dict
    need = set(origins)
    for ds in held:
        df = pd.read_csv(fo_dir / f"{ds}.csv.gz")
        i = ixp.get(ds)
        if i is None:
            continue
        spot = {}
        for s_ in df["symbol"].unique():
            k = row_for(s_, i)
            if k is not None:
                spot[s_] = float(bp.raw_close[k, i])
        d = dt.date.fromisoformat(ds)
        if ds in need:
            f = day_features(df, spot, d)
        else:
            f = {}
            for s_, g in df.groupby("symbol"):
                fut = g[g["inst"] == "FUTSTK"]
                o = g[g["inst"] == "OPTSTK"]
                f[s_] = {"oi_fut_total": float(fut["oi"].sum()) if len(fut) else np.nan, "opt_contracts": float(o["volume"].sum()) if len(o) else np.nan}
        agg[ds] = {s_: (v.get("oi_fut_total", np.nan), v.get("opt_contracts", np.nan)) for s_, v in f.items()}
        if ds in need:
            for s_, v in f.items():
                k = row_for(s_, i)
                if k is not None:
                    feats[(ds, k)] = v
    log("F&O days", len(held), "origins with options", len({o for o, _ in feats}))
    # corporate actions: unique (symbol, ex date, purpose) over every held Bc file; dividend cash per share
    divs = defaultdict(list)
    seen = set()
    for f in sorted((RES / "nse-pr").glob("*-bc.csv")):
        try:
            bc = pd.read_csv(f, dtype=str)
        except Exception:       # noqa: BLE001
            continue
        bc.columns = [x.strip() for x in bc.columns]
        for r in bc.itertuples():
            try:
                ex = dt.datetime.strptime(str(r.EX_DT).strip(), "%d/%m/%Y").date()
            except ValueError:
                continue
            key = (str(r.SYMBOL).strip(), ex, str(r.PURPOSE).strip())
            if key in seen:
                continue
            seen.add(key)
            amt = sum(float(x) for x in DIV.findall(key[2]) if x.replace(".", "", 1).isdigit())
            if amt > 0:
                divs[key[0]].append((ex, amt))
    mc = {}
    for f in sorted((RES / "nse-pr").glob("*-mcap.csv.gz")):
        m = pd.read_csv(f)
        mc[f.name[:10]] = {str(r[0]).strip(): (float(r[2]), float(r[4])) for r in m.itertuples(index=False) if str(r[1]).strip() in ("EQ", "BE", "BZ")}
    mdays = sorted(mc)
    log("corporate actions", len(seen), "dividend issuers", len(divs), "mcap days", len(mdays), mdays[:1], mdays[-1:])
    X = np.full((len(meta), len(OPT_FEATS) + len(CORP_FEATS)), np.nan)
    agg_days = sorted(agg)
    apos = {d: n for n, d in enumerate(agg_days)}
    for n_, r in enumerate(meta.itertuples()):
        o, k, i = r.origin, int(r.k), int(r.i)
        sym = bp.tickers[k].split("#")[0]
        syms = [s_ for s_ in info[int(r.a)]["symbols"]]
        v = feats.get((o, k), {})
        row = [v.get("iv_atm", np.nan), v.get("iv_term", np.nan), v.get("iv_skew", np.nan), v.get("cp_spread", np.nan),
               (v.get("iv_atm", np.nan) - rv21[k, i]) if np.isfinite(v.get("iv_atm", np.nan)) else np.nan,
               v.get("fut_basis", np.nan), np.nan, v.get("pcr_oi", np.nan), np.nan]
        if o in apos and apos[o] >= 21:
            cur = next((agg[o][s_] for s_ in syms if s_ in agg[o]), None)
            past5 = next((agg[agg_days[apos[o] - 5]][s_] for s_ in syms if s_ in agg[agg_days[apos[o] - 5]]), None)
            if cur and past5 and cur[0] > 0 and past5[0] > 0:
                row[6] = math.log(cur[0] / past5[0])
            vols = [next((agg[agg_days[apos[o] - j]][s_][1] for s_ in syms if s_ in agg[agg_days[apos[o] - j]]), np.nan) for j in range(1, 22)]
            mv = np.nanmean(vols) if np.isfinite(vols).any() else np.nan
            if cur and np.isfinite(cur[1]) and np.isfinite(mv) and mv > 0 and cur[1] > 0:
                row[8] = math.log(cur[1] / mv)
        d0 = dt.date.fromisoformat(o)
        price = bp.raw_close[k, i]
        dv = sum(a_ for s_ in syms for ex, a_ in divs.get(s_, ()) if d0 - dt.timedelta(days=365) < ex <= d0)
        row.append(dv / price if np.isfinite(price) and price > 0 and any(s_ in divs for s_ in syms) else (0.0 if np.isfinite(price) else np.nan))
        md = [x for x in mdays if x <= o]
        if md:
            cur = next((mc[md[-1]][s_] for s_ in syms if s_ in mc[md[-1]]), None)
            row.append(math.log(cur[1]) if cur and cur[1] > 0 else np.nan)
            old = [x for x in mdays if x <= dates[max(0, i - 252)]]
            prev = next((mc[old[-1]][s_] for s_ in syms if s_ in mc[old[-1]]), None) if old else None
            row.append(math.log(cur[0] / prev[0]) if cur and prev and cur[0] > 0 and prev[0] > 0 and (dt.date.fromisoformat(md[-1]) - dt.date.fromisoformat(old[-1])).days > 300 else np.nan)
        else:
            row += [np.nan, np.nan]
        X[n_] = row
    np.savez_compressed(OUT / "features-new.npz", X=X, names=np.array(OPT_FEATS + CORP_FEATS))
    cov = {f: float(np.isfinite(X[:, j]).mean()) for j, f in enumerate(OPT_FEATS + CORP_FEATS)}
    ex = meta.origin.isin(L.exposed()).to_numpy()
    cov_ex = {f: float(np.isfinite(X[ex, j]).mean()) for j, f in enumerate(OPT_FEATS + CORP_FEATS)}
    (OUT / "coverage.json").write_text(json.dumps({"all_grid": cov, "exposed": cov_ex}, indent=1))
    log("coverage exposed", {k: round(v, 3) for k, v in cov_ex.items()})


def stage_fit():
    from sklearn.ensemble import HistGradientBoostingRegressor
    import agg_all_signals_a1 as A
    import liquid250_benchmark_20261125 as L
    check()
    d = np.load(A1 / "features.npz", allow_pickle=True)
    Xa, names = d["X"], list(d["names"])
    dn = np.load(OUT / "features-new.npz", allow_pickle=True)
    X = np.column_stack([Xa, dn["X"]])
    names = names + list(dn["names"])
    meta = pd.read_csv(A1 / "rows.csv.gz")
    fam = json.loads((A1 / "families.json").read_text())
    fam["OPTIONS"] = list(OPT_FEATS)
    fam["CORP"] = list(CORP_FEATS)
    A.STORE_ONLY = A.STORE_ONLY + ("OPTIONS", "CORP")
    Z, _ = A.design(X, meta, fam, names, list(fam))
    y = meta["y"].to_numpy()
    iv = meta["i"].to_numpy()
    grid = sorted(set(iv.tolist()))
    exposed = sorted({int(x) for x in meta[meta.origin.isin(L.exposed())]["i"]})
    pr, pg = np.full(len(meta), np.nan), np.full(len(meta), np.nan)
    m_r = m_g = None
    for n_, s in enumerate(exposed):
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
    pd.DataFrame({"OPT_RIDGE": pr, "OPT_GBT": pg, "i": iv, "a": meta["a"]}).to_csv(OUT / "predictions.csv.gz", index=False)
    log("fit done")


def stage_score():
    import liquid250_benchmark_20261125 as L
    from scipy.stats import rankdata, spearmanr
    from app.forecast import inference as INF
    check()
    meta = pd.read_csv(A1 / "rows.csv.gz")
    Pa = pd.read_csv(A1 / "predictions.csv.gz")
    Po = pd.read_csv(OUT / "predictions.csv.gz")
    dn = np.load(OUT / "features-new.npz", allow_pickle=True)
    ivol = dn["X"][:, 0]
    y = meta["y"].to_numpy()
    ylog = meta["v2"].to_numpy()
    iv = meta["i"].to_numpy()
    grid = sorted(set(iv.tolist()))
    exposed = sorted({int(x) for x in meta[meta.origin.isin(L.exposed())]["i"]})

    def rk(v):
        out = np.full(len(v), np.nan)
        ok = np.isfinite(v)
        if ok.sum() > 1:
            out[ok] = (rankdata(v[ok]) - 0.5) / ok.sum() - 0.5
        return out
    per = defaultdict(list)
    rt = 0.426
    for s in exposed:
        m = (iv == s) & np.isfinite(y)
        yy = y[m]
        st_old = 0.5 * (rk(Pa["ALL_RIDGE"].to_numpy()[m]) + rk(Pa["ALL_GBT"].to_numpy()[m]))
        st_new = 0.5 * (rk(Po["OPT_RIDGE"].to_numpy()[m]) + rk(Po["OPT_GBT"].to_numpy()[m]))
        fo = np.isfinite(ivol[m])
        per["ic_old"].append(spearmanr(st_old, yy).correlation)
        per["ic_new"].append(spearmanr(st_new, yy).correlation)
        if fo.sum() > 30:
            per["ic_old_fo"].append(spearmanr(st_old[fo], yy[fo]).correlation)
            per["ic_new_fo"].append(spearmanr(st_new[fo], yy[fo]).correlation)
        per["top_old"].append(yy[np.argsort(-st_old)[:20]].mean() - yy.mean() - rt)
        per["top_new"].append(yy[np.argsort(-st_new)[:20]].mean() - yy.mean() - rt)
    # implied-vol range vs EWMA range on identical F&O rows (R1 method: pooled date-equal residual bank of matured rows)
    from app.forecast import riskfeat as RF
    c = L.ctx()
    bp = c["bp"]
    with np.errstate(all="ignore"):
        lr = np.full(bp.close.shape, np.nan)
        lr[:, 1:] = np.log(bp.close[:, 1:] / bp.close[:, :-1])
    S_ew = np.sqrt(20 * RF.ewma(lr))
    s_ew = S_ew[meta["k"].to_numpy(), iv]
    s_iv = ivol * math.sqrt(20 / 252)
    QS = np.array([0.05, 0.25, 0.5, 0.75, 0.95])

    def wq(v, w):
        o = np.argsort(v, kind="mergesort")
        cw = np.cumsum(w[o]); cw /= cw[-1]
        return v[o][np.minimum(np.searchsorted(cw, QS), len(v) - 1)]

    def pin(yv, Q):
        dd = yv[:, None] - Q
        return np.maximum(QS * dd, (QS - 1) * dd).mean(1)
    rng_old, rng_new, cov_o, cov_n, w_o, w_n, nn = [], [], [], [], [], [], []
    ok_all = np.isfinite(ylog) & np.isfinite(s_ew) & (s_ew > 0) & np.isfinite(s_iv) & (s_iv > 0)
    for s in exposed:
        mat = np.isin(iv, [j for j in grid if j + 22 <= s]) & ok_all
        if mat.sum() < 1000:
            continue
        w = np.array([1.0 / max(1, (iv == j).sum()) for j in iv[mat]]) if False else 1.0 / pd.Series(iv[mat]).map(pd.Series(iv[mat]).value_counts()).to_numpy()
        q_ew, q_iv = wq(ylog[mat] / s_ew[mat], w), wq(ylog[mat] / s_iv[mat], w)
        m = (iv == s) & ok_all
        if m.sum() < 20:
            continue
        Qo, Qn = s_ew[m][:, None] * q_ew[None, :], s_iv[m][:, None] * q_iv[None, :]
        yy = ylog[m]
        rng_old.append(pin(yy, Qo).mean()); rng_new.append(pin(yy, Qn).mean())
        cov_o.append(((yy >= Qo[:, 0]) & (yy <= Qo[:, 4])).mean()); cov_n.append(((yy >= Qn[:, 0]) & (yy <= Qn[:, 4])).mean())
        w_o.append((Qo[:, 4] - Qo[:, 0]).mean()); w_n.append((Qn[:, 4] - Qn[:, 0]).mean()); nn.append(int(m.sum()))

    def stv(x, h0=0.0):
        x = np.asarray(x, float)
        lo, hi = INF.block_ci_mean(x, 0.95, 26, 3000)
        return {"mean": float(x.mean()), "ci95": [float(lo), float(hi)], "p": float(INF.conservative_stack(x - h0, n_boot=1500, block_len=26)["p_max"])}
    A_ = {k: np.array(v) for k, v in per.items()}
    rng_old, rng_new = np.array(rng_old), np.array(rng_new)
    base = rng_old.mean()
    res = {"origins": len(exposed),
           "ic": {"STACK_A1": stv(A_["ic_old"]), "STACK_OPT": stv(A_["ic_new"]), "gain_primary": stv(A_["ic_new"] - A_["ic_old"]),
                  "fo_rows_STACK_A1": stv(A_["ic_old_fo"]), "fo_rows_STACK_OPT": stv(A_["ic_new_fo"]), "fo_rows_gain": stv(A_["ic_new_fo"] - A_["ic_old_fo"])},
           "top20_net": {"STACK_A1": stv(A_["top_old"]), "STACK_OPT": stv(A_["top_new"]), "gain": stv(A_["top_new"] - A_["top_old"])},
           "range_fo_rows": {"dates": len(rng_old), "rows": int(np.sum(nn)), "pinball_EWMA": float(base), "pinball_IV": float(rng_new.mean()),
                             "gain_relative": stv((rng_old - rng_new) / base, 0.005), "cov90_EWMA": float(np.mean(cov_o)), "cov90_IV": float(np.mean(cov_n)),
                             "width90_EWMA": float(np.mean(w_o)), "width90_IV": float(np.mean(w_n))}}
    ps = {"IC": res["ic"]["gain_primary"]["p"], "RANGE": res["range_fo_rows"]["gain_relative"]["p"]}
    o_ = sorted(ps, key=ps.get)
    holm, run = {}, 0.0
    for r_, k in enumerate(o_):
        run = max(run, min(1.0, (2 - r_) * ps[k]))
        holm[k] = run
    res["holm"] = holm
    (OUT / "results.json").write_text(json.dumps(res, indent=1))
    log(json.dumps(res, indent=0)[:3000])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("features", "fit", "score"))
    {"features": stage_features, "fit": stage_fit, "score": stage_score}[ap.parse_args().stage]()


if __name__ == "__main__":
    main()
