#!/usr/bin/env python3
"""AGG_ALL_SIGNALS_A1: every held signal family combined in one model, scored on point error, ranking and probability of gain (owner request
2026-11-25). The protocol (<research>/agg-all-signals-a1/protocol.json, sha 1b00454f...) was frozen before this file computed anything; the script
refuses to run if the hash does not verify. EXPLORATORY_HISTORICAL on previously exposed origins. DIST_RISK_v1, the live journal, the Friday issuance,
the confirmation contract and TR_LIQ250_BENCHMARK_V2 are read only or not read at all.

  features   as-of feature matrix for every issued grid row (2012-) of the frozen benchmark issuance, with v2 labels
  fit        expanding-window out-of-sample predictions (refit every 13 evaluation origins, training rows matured j + 22 <= s)
  score      E1 point MAE vs the matured median, E2 ranking (IC, top-20 net), E3 probability (Brier), increments over price-only"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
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
OUT = RES / "agg-all-signals-a1"
IST = ZoneInfo("Asia/Kolkata")
H, REFIT, ALPHAS = 20, 13, (1, 10, 100, 1000, 10000)
PROMO = {"Promoters", "Promoter Group"}
GBT = dict(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=200, l2_regularization=1.0, random_state=0)


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def check_protocol():
    prot = json.loads((OUT / "protocol.json").read_text())
    body = {k: v for k, v in prot.items() if k not in ("sha256", "registered_utc")}
    if hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != prot["sha256"]:
        raise SystemExit("protocol hash does not verify")
    return prot


# ---- features --------------------------------------------------------------------------------------------------------------------------------------
def stage_features():
    import liquid250_benchmark_20261125 as L
    from app.data.universe import load_universe
    from app.forecast import announce as AN
    from app.forecast import delivery as DV
    from app.forecast import earnings as EA
    from app.forecast import panelfeat as PF
    from app.forecast import panelfeat_sector as PS
    from app.forecast import pitroster as PR
    from app.forecast import riskfeat as RF
    check_protocol()
    c = L.ctx()
    bp, bf, info, row_of, V = c["bp"], c["bf"], c["info"], c["row_of"], c["V"]
    dates = tuple(bp.dates)
    D, N = len(dates), len(bp.tickers)
    ixp = {d: i for i, d in enumerate(dates)}
    sym = [t.split("#")[0] for t in bp.tickers]
    tick_ns = tuple(s + ".NS" for s in sym)
    ident_of_row = np.full(N, -1)
    for a in range(len(info)):
        if row_of[a] >= 0:
            ident_of_row[row_of[a]] = a
    # as-of top-700 roster mask per session (peer statistics use members only)
    med = PR.trailing_value_median(V, 60)
    obs = np.cumsum(np.isfinite(V), axis=1)
    rank = np.argsort(np.argsort(-np.where(np.isfinite(med), med, -np.inf), axis=0, kind="mergesort"), axis=0)
    roster_ident = (rank < 700) & np.isfinite(med) & (obs >= 120)
    roster_row = roster_ident[ident_of_row]
    log("roster mask built")
    store_syms = {t[:-3] for t in c["p"].tickers}
    secmap = {u.ticker[:-3] if u.ticker.endswith(".NS") else u.ticker: u.sector for u in load_universe()}
    sectors = [secmap.get(s, "Unknown") for s in sym]
    sec = PS.compute(bp, {**bf, "eligible": bf["eligible"] & roster_row}, sectors)
    traded, deliv = DV.load_arrays(RES / "nse-mto", dates, tick_ns)
    t2, d2 = np.full_like(traded, np.nan), np.full_like(deliv, np.nan)
    t2[:, 1:], d2[:, 1:] = traded[:, :-1], deliv[:, :-1]                 # lagged one session: historical receipt time unknown
    dv = DV.compute(bp, t2, d2)
    log("sector + delivery")
    recs = json.loads(gzip.decompress((RES / "earnings" / "records.json.gz").read_bytes()))
    ea, _ = EA.compute(recs, tick_ns, dates)
    log("earnings")
    an = AN.compute(bp, AN.load_events(RES / "nse-announcements", tick_ns, dates))
    log("announcements")
    with np.errstate(all="ignore"):
        lr = np.full(bp.close.shape, np.nan)
        lr[:, 1:] = np.log(bp.close[:, 1:] / bp.close[:, :-1])
    vol = np.sqrt(H * RF.ewma(lr))
    # insider and order events (store issuers only)
    pit = defaultdict(list)
    for f in sorted((RES / "news" / "nse-pit").glob("*.json.gz")):
        try:
            items = json.loads(gzip.decompress(f.read_bytes()))
        except Exception:       # noqa: BLE001
            continue
        for x in items:
            try:
                t = dt.datetime.strptime(str(x["date"]).strip(), "%d-%b-%Y %H:%M").replace(tzinfo=IST)
                b, a_ = float(str(x.get("befAcqSharesPer")).replace(",", "")), float(str(x.get("afterAcqSharesPer")).replace(",", ""))
                delta = a_ - b
            except (KeyError, ValueError, TypeError):
                try:
                    t = dt.datetime.strptime(str(x["date"]).strip(), "%d-%b-%Y %H:%M").replace(tzinfo=IST)
                except (KeyError, ValueError):
                    continue
                delta = 0.0
            pit[x.get("symbol")].append((t, x.get("personCategory"), x.get("acqMode"), x.get("tdpTransactionType"), delta))
    orders = defaultdict(list)
    for e in json.loads((RES / "order-feasibility-20261125" / "feasibility.json").read_text())["events_all"]:
        orders[e["symbol"]].append((dt.datetime.fromisoformat(e["first_avail"]), float(e["z"])))
    issuance = json.loads((L.OUT / "issuance.json").read_text())
    breadth = {r["origin"]: r["asof_breadth_mom63"] for r in issuance["per_origin"]}
    lab = pd.read_csv(RES / "benchmark-verify-20261125" / "labels-v2.csv.gz")
    issued = L.load_issued()
    fam = {"PRICE": list(PF.FEATURES), "VOL": ["vol_ewma20"], "SECTOR": list(PS.NEW_FEATURES), "DELIVERY": list(DV.NEW_FEATURES), "EARNINGS": list(EA.FEATURES),
           "ANNOUNCEMENTS": list(AN.NEW_FEATURES), "INSIDER": ["ins_promo_netsell126", "ins_pledge_create63", "ins_pledge_invoke126", "ins_net_trades63"], "ORDERS": ["ord_z20"],
           "CONTEXT": ["bench_mom63", "bench_vol21", "asof_breadth"]}
    names = [f for v in fam.values() for f in v]
    src = {**{f: bf["X"][f] for f in PF.FEATURES}, **sec, **dv, **ea, **an}
    cut = lambda d: dt.datetime.fromisoformat(d + "T15:30:00").replace(tzinfo=IST)    # noqa: E731
    rows = []
    for o in sorted(issued, key=ixp.get):
        i = ixp[o]
        co, c63, c126, c20 = cut(o), cut(dates[max(0, i - 63)]), cut(dates[max(0, i - 126)]), cut(dates[max(0, i - 20)])
        ctx_v = [float(bf["context"]["bench_mom63"][i]), float(bf["context"]["bench_vol21"][i]), breadth.get(o)]
        for a in issued[o]:
            a = int(a)
            k = int(row_of[a])
            s_ = sym[k]
            v = [src[f][k, i] for f in PF.FEATURES] + [vol[k, i]] + [src[f][k, i] for f in PS.NEW_FEATURES] + [src[f][k, i] for f in DV.NEW_FEATURES] + \
                [src[f][k, i] for f in EA.FEATURES] + [src[f][k, i] if s_ in store_syms else np.nan for f in AN.NEW_FEATURES]
            if s_ in store_syms:
                ev = pit.get(s_, ())
                ns = sum(-d for t, cat, m, ty, d in ev if c126 < t <= co and cat in PROMO and m in ("Market Sale", "Market Purchase"))
                pc = sum(1 for t, cat, m, ty, d in ev if c63 < t <= co and cat in PROMO and m == "Pledge Creation")
                pi = sum(1 for t, cat, m, ty, d in ev if c126 < t <= co and cat in PROMO and (ty == "Pledge Invoke" or m == "Invocation of pledge"))
                nt = sum((1 if m == "Market Purchase" else -1) for t, cat, m, ty, d in ev if c63 < t <= co and m in ("Market Sale", "Market Purchase"))
                oz = sum(z for t, z in orders.get(s_, ()) if c20 < t <= co)
                v += [ns, pc, pi, nt, oz]
            else:
                v += [np.nan] * 5
            v += ctx_v
            rows.append((o, i, a, k, v))
    X = np.array([r[4] for r in rows], float)
    meta = pd.DataFrame({"origin": [r[0] for r in rows], "i": [r[1] for r in rows], "a": [r[2] for r in rows], "k": [r[3] for r in rows]})
    meta = meta.merge(lab[["origin", "a", "v2", "cls"]], on=["origin", "a"], how="left")
    meta["y"] = np.expm1(meta["v2"]) * 100.0
    np.savez_compressed(OUT / "features.npz", X=X, names=np.array(names))
    meta.to_csv(OUT / "rows.csv.gz", index=False)
    (OUT / "families.json").write_text(json.dumps(fam, indent=1))
    cov = {f: float(np.isfinite(X[:, j]).mean()) for j, f in enumerate(names)}
    (OUT / "coverage.json").write_text(json.dumps(cov, indent=1))
    log("features", X.shape, "rows with label", int(np.isfinite(meta["y"]).sum()))


# ---- fit --------------------------------------------------------------------------------------------------------------------------------------------
STORE_ONLY = ("EARNINGS", "ANNOUNCEMENTS", "INSIDER", "ORDERS")


def design(X, meta, fam, names, use):
    """per-origin ranks of cross-sectional features in (-0.5, 0.5), missing -> 0, a missing indicator per store-only / sparse family, context raw."""
    from scipy.stats import rankdata
    cols = [f for g in use for f in fam[g] if g != "CONTEXT"]
    ix = [names.index(f) for f in cols]
    Z = np.zeros((len(X), len(ix)))
    for i, g in meta.groupby("i").indices.items():
        sub = X[np.ix_(g, ix)]
        for j in range(sub.shape[1]):
            v = sub[:, j]
            ok = np.isfinite(v)
            if ok.sum() > 1:
                r = rankdata(v[ok])
                col = np.zeros(len(v))
                col[ok] = (r - 0.5) / ok.sum() - 0.5
                Z[g, j] = col
    ind = []
    for g in use:
        if g in STORE_ONLY + ("SECTOR", "DELIVERY"):
            jj = [names.index(f) for f in fam[g]]
            ind.append((~np.isfinite(X[:, jj])).all(1).astype(float))
    ctx = X[:, [names.index(f) for f in fam["CONTEXT"]]] if "CONTEXT" in use else np.zeros((len(X), 0))
    ctx = np.where(np.isfinite(ctx), ctx, 0.0)
    return np.column_stack([Z] + ind + [ctx]), len(ix) + len(ind)


def stage_fit():
    from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
    from sklearn.linear_model import LogisticRegression
    import liquid250_benchmark_20261125 as L
    check_protocol()
    d = np.load(OUT / "features.npz", allow_pickle=True)
    X, names = d["X"], list(d["names"])
    meta = pd.read_csv(OUT / "rows.csv.gz")
    fam = json.loads((OUT / "families.json").read_text())
    sets = {"PRICE": ["PRICE", "VOL", "CONTEXT"], "ALL": list(fam)}
    Zs = {k: design(X, meta, fam, names, v) for k, v in sets.items()}
    log("designs", {k: v[0].shape for k, v in Zs.items()})
    y = meta["y"].to_numpy()
    iv = meta["i"].to_numpy()
    grid = sorted(set(iv.tolist()))
    exposed = sorted({int(x) for x in meta[meta.origin.isin(L.exposed())]["i"]})
    pred = {k: np.full(len(meta), np.nan) for k in ("PRICE_RIDGE", "ALL_RIDGE", "ALL_GBT", "PRICE_LOGIT", "ALL_LOGIT", "ALL_GBTC")}
    fits = []
    models = None
    for n_, s in enumerate(exposed):
        if n_ % REFIT == 0 or models is None:
            tr_o = [j for j in grid if j + 22 <= s]
            tr = np.isin(iv, tr_o) & np.isfinite(y)
            cut = tr_o[int(0.75 * len(tr_o))]
            fit_m = tr & (iv + 22 <= cut)
            val_m = tr & (iv >= cut)
            lo, hi = np.nanpercentile(y[tr], [1, 99])
            yc = np.clip(y, lo, hi)
            models = {}
            for key, (Z, ncs) in Zs.items():
                # ridge: alpha by validation MSE, then refit on all training rows
                best, bl = None, np.inf
                for a in ALPHAS:
                    m = ridge(Z[fit_m], yc[fit_m], a)
                    e = float(np.mean((rpred(m, Z[val_m]) - y[val_m]) ** 2))
                    if e <= bl:
                        best, bl = a, e
                models[f"{key}_RIDGE"] = ridge(Z[tr], yc[tr], best)
                yb = (y > 0).astype(int)
                bc, bll = None, np.inf
                for C in (0.01, 0.1, 1.0, 10.0):
                    lg = LogisticRegression(C=C, max_iter=500).fit(Z[fit_m], yb[fit_m])
                    pv = np.clip(lg.predict_proba(Z[val_m])[:, 1], 1e-6, 1 - 1e-6)
                    ll = float(-np.mean(yb[val_m] * np.log(pv) + (1 - yb[val_m]) * np.log(1 - pv)))
                    if ll <= bll:
                        bc, bll = C, ll
                models[f"{key}_LOGIT"] = LogisticRegression(C=bc, max_iter=500).fit(Z[tr], yb[tr])
                fits.append({"refit_origin": int(s), "set": key, "ridge_alpha": best, "logit_C": bc, "train_rows": int(tr.sum())})
            Za = Zs["ALL"][0]
            models["ALL_GBT"] = HistGradientBoostingRegressor(loss="absolute_error", **GBT).fit(Za[tr], yc[tr])
            models["ALL_GBTC"] = HistGradientBoostingClassifier(**GBT).fit(Za[tr], (y[tr] > 0).astype(int))
            log("refit", s, "train rows", int(tr.sum()))
        m = iv == s
        for key in ("PRICE", "ALL"):
            Z = Zs[key][0]
            pred[f"{key}_RIDGE"][m] = rpred(models[f"{key}_RIDGE"], Z[m])
            pred[f"{key}_LOGIT"][m] = models[f"{key}_LOGIT"].predict_proba(Z[m])[:, 1]
        pred["ALL_GBT"][m] = models["ALL_GBT"].predict(Zs["ALL"][0][m])
        pred["ALL_GBTC"][m] = models["ALL_GBTC"].predict_proba(Zs["ALL"][0][m])[:, 1]
    pred["STACK"] = 0.5 * (pred["ALL_RIDGE"] + pred["ALL_GBT"])
    pred["STACK_PROB"] = 0.5 * (pred["ALL_LOGIT"] + pred["ALL_GBTC"])
    pd.DataFrame(pred).assign(i=iv, a=meta["a"]).to_csv(OUT / "predictions.csv.gz", index=False)
    (OUT / "fits.json").write_text(json.dumps(fits, indent=1))
    # importance proxy: ridge coefficients of the last ALL fit
    m_all = models["ALL_RIDGE"]
    fam_cols = [f for g in sets["ALL"] for f in fam[g] if g != "CONTEXT"]
    (OUT / "last_ridge_coef.json").write_text(json.dumps({f: float(c) for f, c in zip(fam_cols, m_all[0][:len(fam_cols)])}, indent=1))
    log("fit done")


def ridge(Z, y, alpha):
    xm, ym = Z.mean(0), float(y.mean())
    Zc = Z - xm
    A = Zc.T @ Zc + (alpha * len(Z) / 1000.0) * np.eye(Z.shape[1])
    return np.linalg.solve(A, Zc.T @ (y - ym)), xm, ym


def rpred(m, Z):
    return (Z - m[1]) @ m[0] + m[2]


# ---- score ------------------------------------------------------------------------------------------------------------------------------------------
def stage_score():
    import liquid250_benchmark_20261125 as L
    from scipy.stats import spearmanr
    from app.forecast import costs as CO
    from app.forecast import inference as INF
    prot = check_protocol()
    meta = pd.read_csv(OUT / "rows.csv.gz")
    P = pd.read_csv(OUT / "predictions.csv.gz")
    d = np.load(OUT / "features.npz", allow_pickle=True)
    X, names = d["X"], list(d["names"])
    y = meta["y"].to_numpy()
    iv = meta["i"].to_numpy()
    grid = sorted(set(iv.tolist()))
    exposed = sorted({int(x) for x in meta[meta.origin.isin(L.exposed())]["i"]})
    pool = {j: y[(iv == j) & np.isfinite(y)] for j in grid}
    pool_log = {j: np.log1p(v / 100.0) for j, v in pool.items()}
    hm = L.matured_median(pool_log, grid)
    rt = CO.round_trip_pct(CO.SCENARIOS["BASE"], 500000.0)
    mom = X[:, names.index("mom12_1")]
    unc = (meta["cls"] == "UNRESOLVED").to_numpy()
    point = ("STACK", "ALL_RIDGE", "ALL_GBT", "PRICE_RIDGE")
    per = defaultdict(list)
    for s in exposed:
        m = (iv == s) & np.isfinite(y) & np.isfinite(P["STACK"].to_numpy())
        if m.sum() < 40 or s not in hm:
            continue
        yy = y[m]
        med = hm[s][0]
        n = int(m.sum())
        per["i"].append(s)
        per["n"].append(n)
        per["mae_MEDIAN"].append(float(np.abs(yy - med).mean()))
        per["mae_ZERO"].append(float(np.abs(yy).mean()))
        for k in point:
            f = P[k].to_numpy()[m]
            per[f"mae_{k}"].append(float(np.abs(yy - f).mean()))
            per[f"ic_{k}"].append(float(spearmanr(f, yy).correlation))
            top = np.argsort(-f, kind="mergesort")[:20]
            per[f"top20_{k}"].append(float(yy[top].mean() - yy.mean()))
            per[f"allow_{k}"].append(float(2 * np.abs(f - med)[unc[m]].sum() / n))
        mm = mom[m]
        okm = np.isfinite(mm)
        per["ic_MOM12_1"].append(float(spearmanr(mm[okm], yy[okm]).correlation))
        top = np.argsort(-np.where(okm, mm, -np.inf), kind="mergesort")[:20]
        per["top20_MOM12_1"].append(float(yy[top].mean() - yy.mean()))
        tr = [j for j in grid if j + 22 <= s]
        p0 = float(np.mean(np.concatenate([pool[j] for j in tr]) > 0))
        yb = (yy > 0).astype(float)
        per["brier_BASE"].append(float(np.mean((p0 - yb) ** 2)))
        for k in ("STACK_PROB", "ALL_LOGIT", "ALL_GBTC", "PRICE_LOGIT"):
            pv = P[k].to_numpy()[m]
            per[f"brier_{k}"].append(float(np.mean((pv - yb) ** 2)))
        per["probs"].append((P["STACK_PROB"].to_numpy()[m].tolist(), yb.tolist()))
    A = {k: np.array(v) for k, v in per.items() if k != "probs"}

    def stat(series, h0=0.0):
        lo, hi = INF.block_ci_mean(series, 0.95, 26, 3000)
        lo90, _ = INF.block_ci_mean(series, 0.90, 26, 3000)
        p = INF.conservative_stack(series - h0, n_boot=1500, block_len=26)["p_max"]
        return {"mean": float(series.mean()), "ci95": [float(lo), float(hi)], "one_sided_95_lower": float(lo90), "p_conservative_vs_h0": float(p), "h0": h0, "effective_n": float(INF.effective_n(series))}
    res = {"protocol_sha256": prot["sha256"], "origins_scored": int(len(A["i"])), "rows_scored": int(A["n"].sum()), "round_trip_cost_pct_BASE_5lakh": rt}
    res["E1_POINT"] = {"mae": {k.replace("mae_", ""): float(A[k].mean()) for k in A if k.startswith("mae_")},
                       "STACK_gain_vs_median": stat(A["mae_MEDIAN"] - A["mae_STACK"]), "label_allowance_STACK": float(A["allow_STACK"].mean()),
                       "ALL_RIDGE_gain_vs_median": stat(A["mae_MEDIAN"] - A["mae_ALL_RIDGE"]), "ALL_GBT_gain_vs_median": stat(A["mae_MEDIAN"] - A["mae_ALL_GBT"]),
                       "PRICE_RIDGE_gain_vs_median": stat(A["mae_MEDIAN"] - A["mae_PRICE_RIDGE"]), "STACK_minus_PRICE_gain": stat(A["mae_PRICE_RIDGE"] - A["mae_STACK"]),
                       "ALL_RIDGE_minus_PRICE_gain": stat(A["mae_PRICE_RIDGE"] - A["mae_ALL_RIDGE"])}
    e1 = res["E1_POINT"]["STACK_gain_vs_median"]
    res["E1_POINT"]["claim"] = bool(e1["one_sided_95_lower"] > 0.10 + res["E1_POINT"]["label_allowance_STACK"])
    res["E2_RANK"] = {"ic": {k.replace("ic_", ""): stat(A[k]) for k in A if k.startswith("ic_")},
                      "top20_gross": {k.replace("top20_", ""): stat(A[k]) for k in A if k.startswith("top20_")},
                      "top20_net_STACK": stat(A["top20_STACK"] - rt), "top20_net_PRICE_RIDGE": stat(A["top20_PRICE_RIDGE"] - rt), "top20_net_MOM12_1": stat(A["top20_MOM12_1"] - rt),
                      "STACK_minus_PRICE_ic": stat(A["ic_STACK"] - A["ic_PRICE_RIDGE"]), "STACK_minus_MOM_ic": stat(A["ic_STACK"] - A["ic_MOM12_1"]),
                      "ALL_RIDGE_minus_PRICE_ic": stat(A["ic_ALL_RIDGE"] - A["ic_PRICE_RIDGE"])}
    res["E3_PROB"] = {"brier": {k.replace("brier_", ""): float(A[k].mean()) for k in A if k.startswith("brier_")},
                      "STACK_skill_vs_base": stat(A["brier_BASE"] - A["brier_STACK_PROB"]), "STACK_minus_PRICE_skill": stat(A["brier_PRICE_LOGIT"] - A["brier_STACK_PROB"]),
                      "ALL_LOGIT_skill_vs_base": stat(A["brier_BASE"] - A["brier_ALL_LOGIT"])}
    pv = np.concatenate([np.array(p) for p, _ in per["probs"]])
    yv = np.concatenate([np.array(b) for _, b in per["probs"]])
    bins = np.clip((pv * 10).astype(int), 0, 9)
    res["E3_PROB"]["reliability"] = [{"bin": b / 10, "n": int((bins == b).sum()), "mean_p": float(pv[bins == b].mean()), "freq": float(yv[bins == b].mean())} for b in range(10) if (bins == b).sum() > 50]
    claims = {"E1": (res["E1_POINT"]["STACK_gain_vs_median"]["p_conservative_vs_h0"] if res["E1_POINT"]["claim"] else 1.0),
              "E2a": res["E2_RANK"]["ic"]["STACK"]["p_conservative_vs_h0"], "E2b": res["E2_RANK"]["top20_net_STACK"]["p_conservative_vs_h0"],
              "E3": res["E3_PROB"]["STACK_skill_vs_base"]["p_conservative_vs_h0"]}
    order = sorted(claims, key=claims.get)
    holm, run = {}, 0.0
    for r_, k in enumerate(order):
        run = max(run, min(1.0, (len(order) - r_) * claims[k]))
        holm[k] = run
    res["holm"] = holm
    res["claims"] = {"E1_POINT": res["E1_POINT"]["claim"], "E2a_IC": holm["E2a"] < 0.05 and res["E2_RANK"]["ic"]["STACK"]["mean"] > 0,
                     "E2b_TOP20_NET": holm["E2b"] < 0.05 and res["E2_RANK"]["top20_net_STACK"]["one_sided_95_lower"] > 0, "E3_PROB": holm["E3"] < 0.05 and res["E3_PROB"]["STACK_skill_vs_base"]["mean"] > 0}
    (OUT / "results.json").write_text(json.dumps(res, indent=1))
    log("claims", res["claims"], "holm", holm)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("features", "fit", "score"))
    a = ap.parse_args()
    {"features": stage_features, "fit": stage_fit, "score": stage_score}[a.stage]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
