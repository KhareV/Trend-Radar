#!/usr/bin/env python3
"""TRADE_STRUCTURE_A1: trade-count / average-trade-size and overnight-intraday decomposition from the HELD exchange bhavcopy archive
(owner's research-frontier directive, 26 Nov 2026). The current panel parser (bhavpanel.parse_zip) drops the trade-count field; this tool
reads it directly (TOTALTRADES in the old format, TtlNbOfTxsExctd in UDiFF; present from mid-2011, census in trade-structure-a1/census_files.csv).
No new download. EXPLORATORY_HISTORICAL. Stages:
  features   per (A1 row = origin x issuer) features as of the origin close; issuer-session -> bhavcopy row by symbol AND exact raw close
  gate4      outcome-blind redundancy vs the 53 A1 features (within-origin rank correlations and rank-space R^2)
  protocol   freeze the single Gate-5 experiment (only if gates 1, 2 and 4 pass)
  run        the frozen experiment (owner: after the Friday 27 Nov operations); refuses to repeat"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
OUT = R / "trade-structure-a1"
A1D = R / "agg-all-signals-a1"
BHAV = R / "nse-bhavcopy"
FEATS = ("ats_lvl63", "ats_chg21", "trd_chg21", "on21", "id21", "oid_contrast21")
W_SHORT, W_LONG, JUMP = 21, 63, 0.4
MIN_SHORT, MIN_LONG = 18, 55
SEED = 20261126
NOT_BEFORE = dt.datetime(2026, 11, 30, 6, 30, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def canon(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def read_day(raw: bytes) -> pd.DataFrame:
    """one day's EQ/BE/BZ rows: symbol, close, value (INR), trades. Trades must be a positive integer not above quantity, else missing."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    df = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), encoding="latin-1", low_memory=False)
    df.columns = [c.strip() for c in df.columns]
    if "TckrSymb" in df.columns:
        m = {"TckrSymb": "symbol", "SctySrs": "series", "ClsPric": "close", "TtlTrfVal": "value", "TtlTradgVol": "qty", "TtlNbOfTxsExctd": "trades"}
    else:
        m = {"SYMBOL": "symbol", "SERIES": "series", "CLOSE": "close", "TOTTRDVAL": "value", "TOTTRDQTY": "qty", "TOTALTRADES": "trades"}
    if not all(k in df.columns for k in m):
        return pd.DataFrame(columns=["symbol", "close", "value", "trades"])
    df = df[list(m)].rename(columns=m)
    df["symbol"] = df.symbol.astype(str).str.strip()
    df = df[df.series.astype(str).str.strip().isin(["EQ", "BE", "BZ"])]
    for c in ("close", "value", "qty", "trades"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    ok = (df.trades > 0) & (df.trades % 1 == 0) & (df.trades <= df.qty) & (df.value > 0) & (df.close > 0)
    df.loc[~ok, "trades"] = np.nan
    return df[["symbol", "close", "value", "trades"]]


def window_feats(A: np.ndarray, T: np.ndarray, on: np.ndarray, idr: np.ndarray, i: int) -> dict:
    """features at origin session i from per-session arrays (one issuer): A avg trade value, T trades, on/idr overnight/intraday log returns.
    Short window [i-20, i]; long (previous, disjoint) window [i-83, i-21]; level window [i-62, i]."""
    s0, l0, l1 = i - W_SHORT + 1, i - W_SHORT - W_LONG + 1, i - W_SHORT
    out = {f: np.nan for f in FEATS}
    if l0 < 0:
        return out
    a_s, a_l, a_lv = A[s0:i + 1], A[l0:l1 + 1], A[i - W_LONG + 1:i + 1]
    t_s, t_l = T[s0:i + 1], T[l0:l1 + 1]
    if np.isfinite(a_lv).sum() >= MIN_LONG:
        out["ats_lvl63"] = float(np.log(np.nanmedian(a_lv)))
    if np.isfinite(a_s).sum() >= MIN_SHORT and np.isfinite(a_l).sum() >= MIN_LONG:
        out["ats_chg21"] = float(np.log(np.nanmedian(a_s) / np.nanmedian(a_l)))
    if np.isfinite(t_s).sum() >= MIN_SHORT and np.isfinite(t_l).sum() >= MIN_LONG:
        out["trd_chg21"] = float(np.log(np.nanmedian(t_s) / np.nanmedian(t_l)))
    o_s, d_s = on[s0:i + 1], idr[s0:i + 1]
    okd = np.isfinite(o_s) & np.isfinite(d_s)
    if okd.sum() >= MIN_SHORT:
        sc = W_SHORT / okd.sum()                                         # scale to a full window when a few sessions are missing
        out["on21"] = float(np.nansum(o_s[okd]) * sc)
        out["id21"] = float(np.nansum(d_s[okd]) * sc)
        out["oid_contrast21"] = out["id21"] - out["on21"]
    return out


def stage_features():
    import liquid250_benchmark_20261125 as L
    OUT.mkdir(parents=True, exist_ok=True)
    c = L.ctx()
    bp, row_of, info = c["bp"], c["row_of"], c["info"]
    dates = tuple(bp.dates)
    meta = pd.read_csv(A1D / "rows.csv.gz", usecols=["origin", "a", "i"])
    ids = sorted(set(meta.a.astype(int)))
    syms = {s_ for a in ids for s_ in info[a]["symbols"]}
    rows = []
    for f in sorted(BHAV.glob("2*.zip")):
        if f.stem < "2011-01-01" or f.stem not in set(dates):
            continue
        d = read_day(f.read_bytes())
        d = d[d.symbol.isin(syms)]
        d["date"] = f.stem
        rows.append(d)
    B = pd.concat(rows, ignore_index=True)
    log("bhav rows for issued symbols", len(B))
    ix = {d: k for k, d in enumerate(dates)}
    B["j"] = B.date.map(ix)
    by_sym = {s_: g for s_, g in B.groupby("symbol")}
    D = len(dates)
    with np.errstate(all="ignore"):
        on_all = np.log(bp.open[:, 1:] / bp.close[:, :-1])
        id_all = np.log(bp.close / bp.open)
    feats = []
    match_stats = {"sessions": 0, "matched": 0, "ambiguous": 0}
    for a in ids:
        pr = row_of[a]
        A = np.full(D, np.nan)
        T = np.full(D, np.nan)
        on = np.full(D, np.nan)
        idr = np.full(D, np.nan)
        if pr >= 0:
            on[1:] = on_all[pr]
            idr[:] = id_all[pr]
            on[np.abs(on) > JUMP] = np.nan
            idr[np.abs(idr) > JUMP] = np.nan
            rc = bp.raw_close[pr]
            cand = pd.concat([by_sym[s_] for s_ in info[a]["symbols"] if s_ in by_sym]) if any(s_ in by_sym for s_ in info[a]["symbols"]) else None
            if cand is not None:
                cand = cand[cand.j.notna()]
                jj = cand.j.astype(int).to_numpy()
                ok = np.isfinite(rc[jj]) & (np.abs(cand.close.to_numpy() / rc[jj] - 1) < 1e-6)   # identity check: exact raw close on that session
                cand = cand[ok]
                dup = cand.j.duplicated(keep=False)
                match_stats["ambiguous"] += int(dup.sum())
                cand = cand[~dup]
                j2 = cand.j.astype(int).to_numpy()
                T[j2] = cand.trades.to_numpy()
                A[j2] = cand.value.to_numpy() / cand.trades.to_numpy()
                match_stats["sessions"] += int(np.isfinite(rc).sum())
                match_stats["matched"] += int(len(j2))
        for r in meta[meta.a == a].itertuples():
            feats.append({"origin": r.origin, "a": a, **window_feats(A, T, on, idr, int(r.i))})
    F = pd.DataFrame(feats)
    F = meta[["origin", "a"]].merge(F, on=["origin", "a"], how="left", validate="one_to_one")
    F.to_csv(OUT / "features.csv.gz", index=False)
    cov = F.assign(yr=F.origin.str[:4]).groupby("yr")[list(FEATS)].apply(lambda g: g.notna().mean()).round(3)
    (OUT / "features_meta.json").write_text(json.dumps({"match": match_stats, "coverage_by_year": json.loads(cov.to_json())}, indent=1))
    log("match", match_stats, "\n", cov.to_string())


def stage_gate4():
    import liquid250_benchmark_20261125 as L
    F = pd.read_csv(OUT / "features.csv.gz")
    A = np.load(A1D / "features.npz", allow_pickle=True)
    nm = [str(x) for x in A["names"]]
    meta = pd.read_csv(A1D / "rows.csv.gz", usecols=["origin", "a"])
    X = pd.DataFrame(A["X"], columns=nm)
    df = pd.concat([meta, X], axis=1).merge(F, on=["origin", "a"], how="left", validate="one_to_one")
    df = df[df.origin.isin(set(L.exposed()))]
    rk = lambda s: (s.rank() - 0.5) / s.count() - 0.5  # noqa: E731
    res = {"exposed_rows": int(len(df)), "coverage": {f: float(df[f].notna().mean()) for f in FEATS}, "features": {}}
    g = df.groupby("origin")
    R_ = {c: g[c].transform(rk) for c in nm + list(FEATS)}
    Rk = pd.DataFrame(R_)
    for f in FEATS:
        corr = {}
        for c in nm:
            r = df.assign(_f=Rk[f], _c=Rk[c]).groupby("origin").apply(lambda h: h._f.corr(h._c) if h[["_f", "_c"]].notna().all(axis=1).sum() >= 30 else np.nan).median()
            corr[c] = float(r)
        top = sorted(corr.items(), key=lambda kv: -abs(kv[1]) if np.isfinite(kv[1]) else 0)[:5]
        r2 = []
        for o, h in df.assign(**{c: Rk[c] for c in nm + [f]}).groupby("origin"):
            Z = h[nm].fillna(0.0).to_numpy()
            y = h[f].to_numpy()
            ok = np.isfinite(y)
            if ok.sum() < 60:
                continue
            Zo = np.column_stack([np.ones(ok.sum()), Z[ok]])
            beta, *_ = np.linalg.lstsq(Zo, y[ok], rcond=None)
            e = y[ok] - Zo @ beta
            r2.append(1 - e.var() / y[ok].var())
        res["features"][f] = {"top5_abs_median_rank_corr": top, "max_abs_rank_corr": float(abs(top[0][1])),
                              "median_R2_on_53_A1_ranks": float(np.median(r2)), "unique_share": float(1 - np.median(r2))}
    gate = {"G4_coverage": all(res["coverage"][f] >= 0.90 for f in ("ats_chg21", "trd_chg21", "oid_contrast21")),
            "G4_trade_novelty": res["features"]["ats_chg21"]["max_abs_rank_corr"] <= 0.7 and res["features"]["ats_chg21"]["median_R2_on_53_A1_ranks"] <= 0.6,
            "G4_overnight_novelty": res["features"]["oid_contrast21"]["max_abs_rank_corr"] <= 0.7 and res["features"]["oid_contrast21"]["median_R2_on_53_A1_ranks"] <= 0.6}
    res["gates"] = {"G4_coverage": ">= 90% of exposed issued rows for ats_chg21, trd_chg21, oid_contrast21",
                    "G4_*_novelty": "max |median within-origin rank corr| with any A1 feature <= 0.7 and median rank-space R^2 on all 53 A1 features <= 0.6"}
    res["gate_results"] = gate
    res["decision"] = "PASS" if all(gate.values()) else "STOP: " + ", ".join(k for k, v in gate.items() if not v)
    (OUT / "gate4.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


TRADE = ("ats_lvl63", "ats_chg21", "trd_chg21")         # Gate 4: overnight/intraday contrast failed novelty (R^2 0.602 > 0.6) -> excluded


def design_aug():
    import agg_all_signals_a1 as A
    d = np.load(A1D / "features.npz", allow_pickle=True)
    X, names = d["X"], list(d["names"])
    meta = pd.read_csv(A1D / "rows.csv.gz")
    fam = json.loads((A1D / "families.json").read_text())
    Z, _ = A.design(X, meta, fam, names, list(fam))
    F = meta[["origin", "a"]].merge(pd.read_csv(OUT / "features.csv.gz"), on=["origin", "a"], how="left", validate="one_to_one")
    rk = lambda s: (s.rank() - 0.5) / s.count() - 0.5  # noqa: E731
    T = np.column_stack([F.groupby(meta["i"].to_numpy())[f].transform(rk).fillna(0.0).to_numpy() for f in TRADE])
    return A, Z, T, meta


def fit_loop(A, Z, meta, rank_obj: bool):
    """A1's walk-forward loop (refit every 13 exposed origins, train j + 22 <= i, last-25% validation). rank_obj=False: A1's own objective
    (ridge on clipped returns, alpha by MSE; GBT absolute loss). rank_obj=True: RANK_OBJ_A1's objective (date-balanced rank target)."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    import liquid250_benchmark_20261125 as L
    import rank_obj_a1 as RO
    y = meta["y"].to_numpy()
    iv = meta["i"].to_numpy()
    grid = sorted(set(iv.tolist()))
    exposed = sorted({int(x) for x in meta[meta.origin.isin(L.exposed())]["i"]})
    yr = RO.centred_rank_by_origin(y, iv)
    w = 1.0 / pd.Series(iv).map(pd.Series(iv).value_counts()).to_numpy().astype(float)
    pr, pg = np.full(len(meta), np.nan), np.full(len(meta), np.nan)
    mr = mg = None
    for n_, s_ in enumerate(exposed):
        if n_ % A.REFIT == 0 or mr is None:
            tr_o = [j for j in grid if j + 22 <= s_]
            tr = np.isin(iv, tr_o) & np.isfinite(y)
            cut = tr_o[int(0.75 * len(tr_o))]
            fit_m, val_m = tr & (iv + 22 <= cut), tr & (iv >= cut)
            best, bl = None, np.inf
            if rank_obj:
                for a in A.ALPHAS:
                    m = RO.wridge(Z[fit_m], yr[fit_m], w[fit_m], a)
                    e = float(np.sum(w[val_m] * (A.rpred(m, Z[val_m]) - yr[val_m]) ** 2))
                    if e <= bl:
                        best, bl = a, e
                mr = RO.wridge(Z[tr], yr[tr], w[tr], best)
                mg = HistGradientBoostingRegressor(loss="squared_error", **A.GBT).fit(Z[tr], yr[tr], sample_weight=w[tr] / w[tr].mean())
            else:
                lo, hi = np.nanpercentile(y[tr], [1, 99])
                yc = np.clip(y, lo, hi)
                for a in A.ALPHAS:
                    m = A.ridge(Z[fit_m], yc[fit_m], a)
                    e = float(np.mean((A.rpred(m, Z[val_m]) - y[val_m]) ** 2))
                    if e <= bl:
                        best, bl = a, e
                mr = A.ridge(Z[tr], yc[tr], best)
                mg = HistGradientBoostingRegressor(loss="absolute_error", **A.GBT).fit(Z[tr], yc[tr])
            log("refit", s_, "alpha", best, "rank" if rank_obj else "a1")
        m = iv == s_
        pr[m], pg[m] = A.rpred(mr, Z[m]), mg.predict(Z[m])
    return pr, pg


PROTOCOL_BODY = {
    "schema": "TR_TRADE_STRUCTURE_A1_PROTOCOL", "grade": "EXPLORATORY_HISTORICAL (407 exposed origins; about 55 earlier looks)",
    "family": {"ats_lvl63": "log median (turnover / trades) over sessions [i-62, i]", "ats_chg21": "log(median A [i-20,i] / median A [i-83,i-21]), disjoint windows",
               "trd_chg21": "log(median trades [i-20,i] / median trades [i-83,i-21])",
               "source": "held exchange bhavcopy TOTALTRADES / TtlNbOfTxsExctd (positive integer <= quantity); issuer-session by symbol AND exact raw close",
               "excluded": "overnight/intraday decomposition: Gate 4 novelty failed (contrast R^2 0.602 > 0.6); not tested here"},
    "design": "A1 design matrix (agg_all_signals_a1.design, 53 features) + the 3 trade features as within-origin centred ranks (coverage ~100%, no missingness indicator)",
    "primary": "TRADE_STACK = 0.5 x (ridge + GBT) with A1's own objective on the augmented design, vs the saved STACK; paired within-origin Spearman IC on the 407 exposed origins",
    "secondary": "TRADE_C = 0.5 x (ridge + GBT) with RANK_OBJ_A1's objective on the augmented design (raw average, as variant C), vs C (exploratory comparator)",
    "decision_v11": "PROMISING_UNCONFIRMED only if mean gain >= +0.010, conservative p < 0.025, positive origins > 0.55, positive years >= 0.6; FUTILE if the one-sided 95% "
                    "upper block bound < +0.010; else NOT_SUPPORTED. Holm over {primary, secondary}",
    "controls": {"machinery": "the loop without trade columns reproduces the saved ALL_RIDGE exactly (shown in rank_obj_a1 feasibility)",
                 "placebo": "trade features permuted within origin, refit with A1's objective: |gain| < 0.003",
                 "top20": "executable top-20 on issued predictions before labels (precision a3b rule), descriptive"},
    "inference": "ADR-FC-02 conservative p, 26-origin block bootstrap", "no_tuning": "no other window, feature, weight or hyper-parameter after the result",
    "schedule": "run only after the Friday 27 Nov - Monday 30 Nov 06:30 IST operations window (owner directive); never overlapping it; enforced by NOT_BEFORE and the weekly window guard",
    "freeze_note": "first freeze 61841c0a... (script 9470546d...) superseded before any evaluation: an accidental run at 22:45 IST 26 Nov was stopped during fitting, no prediction or result file written, no outcome read; re-frozen with the NOT_BEFORE guard", "seed": SEED}


def stage_protocol():
    g4 = json.loads((OUT / "gate4.json").read_text())
    if not (g4["gate_results"]["G4_coverage"] and g4["gate_results"]["G4_trade_novelty"]):
        raise SystemExit("trade-family gates did not pass")
    if (OUT / "protocol.json").exists():
        raise SystemExit("frozen")
    p = {**PROTOCOL_BODY, "gate4": g4["gate_results"], "inputs_sha256": {n: hashlib.sha256((OUT / n).read_bytes()).hexdigest() for n in ("features.csv.gz", "gate4.json", "census_files.csv")},
         "a1_inputs_sha256": {n: hashlib.sha256((A1D / n).read_bytes()).hexdigest() for n in ("features.npz", "rows.csv.gz", "families.json", "predictions.csv.gz")},
         "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    p["sha256"] = canon(p)
    (OUT / "protocol.json").write_text(json.dumps(p, indent=1))
    print("protocol", p["sha256"])


def stage_run():
    from scipy.stats import spearmanr
    from app.forecast import inference as INF
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30)))
    wd = now.weekday()
    if (wd == 4 and now.hour >= 16) or wd in (5, 6) or (wd == 0 and (now.hour, now.minute) < (6, 30)):
        raise SystemExit("inside the Friday 16:00 - Monday 06:30 IST operations window: heavy job refused")
    if now < NOT_BEFORE:
        raise SystemExit(f"owner schedule: not before {NOT_BEFORE.isoformat()} (after the first Friday operations)")
    p = json.loads((OUT / "protocol.json").read_text())
    assert canon({k: v for k, v in p.items() if k != "sha256"}) == p["sha256"], "protocol hash"
    assert hashlib.sha256(Path(__file__).read_bytes()).hexdigest() == p["script_sha256"], "script changed after freeze"
    for n, h in p["inputs_sha256"].items():
        assert hashlib.sha256((OUT / n).read_bytes()).hexdigest() == h, n
    for n, h in p["a1_inputs_sha256"].items():
        assert hashlib.sha256((A1D / n).read_bytes()).hexdigest() == h, n
    if (OUT / "results.json").exists():
        raise SystemExit("already run")
    A, Z, T, meta = design_aug()
    Za = np.column_stack([Z, T])
    r1, g1 = fit_loop(A, Za, meta, rank_obj=False)
    r2, g2 = fit_loop(A, Za, meta, rank_obj=True)
    rng = np.random.default_rng(SEED)
    Tp = T.copy()
    for idx in pd.Series(np.arange(len(meta))).groupby(meta["i"].to_numpy()).indices.values():
        Tp[idx] = Tp[rng.permutation(idx)]
    r3, g3 = fit_loop(A, np.column_stack([Z, Tp]), meta, rank_obj=False)
    P = pd.read_csv(A1D / "predictions.csv.gz")
    Rr = pd.read_csv(R / "rank-obj-a1" / "predictions.csv.gz")
    df = meta[["origin", "a"]].assign(STACK=P.STACK, C=0.5 * (Rr.RANK_RIDGE + Rr.RANK_GBT), TRADE_STACK=0.5 * (r1 + g1), TRADE_C=0.5 * (r2 + g2), PLACEBO=0.5 * (r3 + g3))
    df.to_csv(OUT / "predictions.csv.gz", index=False)
    import liquid250_benchmark_20261125 as L
    lab = pd.read_csv(R / "benchmark-verify-20261125" / "labels-v2.csv.gz", usecols=["origin", "a", "v2"])
    x = df[df.origin.isin(set(L.exposed()))].merge(lab, on=["origin", "a"], how="left", validate="one_to_one").dropna(subset=["v2"])
    x["y"] = np.expm1(x.v2) * 100
    ic = {k: pd.Series({o: spearmanr(h[k], h.y).correlation for o, h in x.groupby("origin")}).sort_index() for k in ("STACK", "C", "TRADE_STACK", "TRADE_C", "PLACEBO")}

    def st(s_):
        a = s_.dropna().to_numpy()
        return {"mean": float(a.mean()), "ci95": [float(v) for v in INF.block_ci_mean(a, 0.95, 26, 3000)],
                "p": float(INF.conservative_stack(a, n_boot=1500, block_len=26)["p_max"]), "n": int(len(a))}
    res = {"protocol": p["sha256"], "ic": {k: st(v) for k, v in ic.items()}}
    ps = {}
    for name, cand, base in (("primary", "TRADE_STACK", "STACK"), ("secondary", "TRADE_C", "C")):
        gs = ic[cand] - ic[base]
        yrs = gs.groupby(gs.index.str[:4]).mean()
        r_ = {"gain": st(gs), "futility_vs_0.010": INF.futility(gs.to_numpy(), 0.010, level=0.95, block_len=26, n_boot=4000),
              "positive_share": float((gs > 0).mean()), "years_positive_share": float((yrs > 0).mean()), "by_year": yrs.round(4).to_dict()}
        ps[name] = r_["gain"]["p"]
        res[name] = r_
    o_ = sorted(ps, key=ps.get)
    holm = {o_[0]: min(1.0, 2 * ps[o_[0]]), o_[1]: max(min(1.0, 2 * ps[o_[0]]), ps[o_[1]])}
    for name in ("primary", "secondary"):
        r_ = res[name]
        r_["holm_p"] = holm[name]
        r_["decision"] = ("PROMISING_UNCONFIRMED" if r_["gain"]["mean"] >= 0.010 and holm[name] < 0.025 and r_["positive_share"] > 0.55 and r_["years_positive_share"] >= 0.6
                          else ("FUTILE" if r_["futility_vs_0.010"]["futile"] else "NOT_SUPPORTED"))
    res["control_placebo"] = st(ic["PLACEBO"] - ic["STACK"])
    res["controls_pass"] = {"placebo": abs(res["control_placebo"]["mean"]) < 0.003}
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("features", "gate4", "protocol", "run"))
    globals()["stage_" + ap.parse_args().stage]()


if __name__ == "__main__":
    main()
