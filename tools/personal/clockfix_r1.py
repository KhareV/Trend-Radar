#!/usr/bin/env python3
"""CLOCKFIX_R1: rebuild the A1 numerical ridge members (PRICE_RIDGE, ALL_RIDGE) on the NSE regular-session feature clock and measure whether the
correction can matter for the C1 point combination (owner instruction 2026-11-25). EXPLORATORY_HISTORICAL, offline; A1, C1, the benchmark, the
website, DIST_RISK_v1, RANGE_IV_v1, both journals and the scheduler are untouched (A1 and C1 artifacts are read, never written).

  spec      freeze the comparison (written once; its canonical hash is checked by every later stage)
  repro     reproduce the saved provider-clock ridge predictions from the saved features, saved per-block alphas and the A1 code path
  build     corrected exchange panel on the regular-session index + every A1 feature recomputed on it (same rows, same identities)
  fit       corrected predictions: (own) the ORIGINAL fitted models applied to corrected features; (full) models refit on corrected features
  headroom  D = max(|dPRICE_RIDGE|, |dALL_RIDGE|) on the recorded scored rows; bound = certified C1 upper gain + mean(D); the gate

Clock: the regular sessions of the documented policy (benchmark_verify_20261125.file_sessions: Mon-Fri held exchange files, Muhurat-only weekdays
excluded; Saturday/special sessions never regular). The A1 panel placed each exchange file on the provider (^NSEI) calendar and skipped files off
it, so a skipped session's return fell out of the chained price (each later return is close/PREVCLOSE). Here every held exchange file is chained in
date order with the original identities (off-calendar rows attached by symbol to the identity holding that symbol on the nearest earlier panel
session), and the chained series is sampled on regular sessions only: a special session's move is carried into the next regular session, a regular
session the provider lacked becomes a real bar, and a stock with no bar on a regular session stays missing (never a zero return)."""
from __future__ import annotations

import bisect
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

R = trhome.research()
OUT = R / "clockfix-r1"
A1 = R / "agg-all-signals-a1"
C1 = R / "point-combo-c1"
IST = ZoneInfo("Asia/Kolkata")
MARGIN = 0.10


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def canon(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def check_spec():
    s = json.loads((OUT / "spec.json").read_text())
    body = {k: v for k, v in s.items() if k != "sha256"}
    assert canon(body) == s["sha256"], "spec hash"
    for k, v in s["inputs_sha256"].items():
        assert sha(ROOT / k if k.startswith(("tools/", "backend/")) else R / k) == v, f"input changed: {k}"
    return s


def stage_spec():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "spec.json").exists():
        raise SystemExit("spec already frozen")
    cert = json.loads((C1 / "certify" / "certificate.json").read_text())
    ins = {k: sha(R / k) for k in ("agg-all-signals-a1/features.npz", "agg-all-signals-a1/rows.csv.gz", "agg-all-signals-a1/predictions.csv.gz", "agg-all-signals-a1/fits.json",
                                   "agg-all-signals-a1/families.json", "agg-all-signals-a1/protocol.json", "benchmark-verify-20261125/labels-v2.csv.gz",
                                   "benchmark-verify-20261125/clock.json", "benchmark-verify-20261125/BENCHMARK_V2_FREEZE.json", "point-combo-c1/issued_table.csv.gz",
                                   "point-combo-c1/spec.json", "point-combo-c1/certify/certificate.json")}
    ins.update({k: sha(ROOT / k) for k in ("tools/personal/agg_all_signals_a1.py", "tools/personal/benchmark_verify_20261125.py", "tools/personal/point_combo_c1_certify.py",
                                           "backend/app/forecast/bhavpanel.py", "backend/app/forecast/panelfeat.py")})
    spec = {"schema": "TR_CLOCKFIX_R1_SPEC", "version": 1, "status": "EXPLORATORY_HISTORICAL",
            "frozen_before": "any corrected forecast or corrected forecast error exists",
            "benchmark": "TR_LIQ250_BENCHMARK_V2", "population": {"origins": 407, "issued_rows": 95927, "recorded_scored_rows": 95893, "join": "(origin, permanent identity a)"},
            "label": "v2 simple return in pp, next regular open to the 20th regular close", "median": "the C1 issued table's matured median m (unchanged)",
            "metric": "date-balanced MAE in pp (stocks equal within an origin, origins equal)",
            "members": ["PRICE_RIDGE", "ALL_RIDGE"],
            "fixed": ["A1 rows (origin, i, a, k) and labels", "training rows: A1 panel rule j + 22 <= s on the A1 index (verified safe under the policy clock)", "refit every 13 exposed origins",
                      "per-block ridge alpha = the alpha A1 selected (fits.json); clip bounds from the same training labels", "design(): per-origin ranks, missing -> 0, family indicators",
                      "disclosure inputs (earnings, announcements, insider, orders) and their cutoffs at the origin date 15:30 IST", "C1 issued table: m, event flags, constraints, blocks"],
            "changed": "every calendar-dependent feature (price/volatility lookbacks, sector peers, delivery, session-indexed disclosure windows, benchmark context, as-of breadth) recomputed on the regular-session index",
            "origin_session": "the origin date if regular, else the latest regular session before it",
            "missing_member_fallback": "a corrected member prediction that is not finite is replaced by the median m and flagged (expected count 0: the design maps missing features to 0)",
            "decomposition": {"own": "original fitted models applied to the corrected features of the scored row", "refit": "full corrected minus own"},
            "headroom_gate": {"D": "max(|corrected PRICE_RIDGE - saved|, |corrected ALL_RIDGE - saved|) per recorded scored row", "aggregate": "mean within origin, then equal over origins, full precision",
                              "bound": "C1 primary certified upper gain (scored denominators) + mean(D)", "c1_primary_certified_upper_gain_pp": cert["variants"]["first"]["certified_upper_gain_pp"],
                              "rule": "bound < 0.10 -> the corrected primary combination is closed on this replay (recorded labels only); else run the joint hindsight LP on corrected members; if its certified upper gain < 0.10 stop; else ONE walk-forward candidate"},
            "walk_forward_if_reached": {"events": "first-origin", "weights": "shared convex ridge weights", "event_coefficients": "[-2, 2] pp", "training_min_origins": 52, "refit_every": 13,
                                        "fallback": "median", "penalty": "0.01 x (|w1| + |w2| + sum|beta|)", "objective": "date-balanced absolute error in pp",
                                        "interval": "26-origin moving block, 20,000 draws, seed 612", "comparator_also": "the same candidate built from the saved provider-clock members"},
            "inputs_sha256": ins}
    spec["sha256"] = canon(spec)
    (OUT / "spec.json").write_text(json.dumps(spec, indent=1))
    log("spec", spec["sha256"])


def a1_fit_predict(Zs, meta, y, alphas_by_block, exposed_i, grid, keep_models=False):
    import agg_all_signals_a1 as A
    iv = meta["i"].to_numpy()
    pred = {k: np.full(len(meta), np.nan) for k in ("PRICE_RIDGE", "ALL_RIDGE")}
    models, block_models = None, {}
    for n_, s in enumerate(exposed_i):
        if n_ % A.REFIT == 0 or models is None:
            tr_o = [j for j in grid if j + 22 <= s]
            tr = np.isin(iv, tr_o) & np.isfinite(y)
            lo, hi = np.nanpercentile(y[tr], [1, 99])
            yc = np.clip(y, lo, hi)
            models = {}
            for key, (Z, _) in Zs.items():
                models[f"{key}_RIDGE"] = A.ridge(Z[tr], yc[tr], alphas_by_block[(int(s), key)])
            block_models[int(s)] = models
        m = iv == s
        for key in ("PRICE", "ALL"):
            pred[f"{key}_RIDGE"][m] = A.rpred(models[f"{key}_RIDGE"], Zs[key][0][m])
    return (pred, block_models) if keep_models else pred


def load_a1():
    import agg_all_signals_a1 as A
    import liquid250_benchmark_20261125 as L
    meta = pd.read_csv(A1 / "rows.csv.gz")
    fam = json.loads((A1 / "families.json").read_text())
    fits = json.loads((A1 / "fits.json").read_text())
    alphas = {(f["refit_origin"], f["set"]): f["ridge_alpha"] for f in fits}
    y = meta["y"].to_numpy()
    grid = sorted(set(meta["i"].tolist()))
    exposed_i = sorted({int(x) for x in meta[meta.origin.isin(L.exposed())]["i"]})
    sets = {"PRICE": ["PRICE", "VOL", "CONTEXT"], "ALL": list(fam)}
    return A, meta, fam, alphas, y, grid, exposed_i, sets


def stage_repro():
    check_spec()
    A, meta, fam, alphas, y, grid, exposed_i, sets = load_a1()
    d = np.load(A1 / "features.npz", allow_pickle=True)
    X, names = d["X"], list(d["names"])
    Zs = {k: A.design(X, meta, fam, names, v) for k, v in sets.items()}
    pred = a1_fit_predict(Zs, meta, y, alphas, exposed_i, grid)
    P = pd.read_csv(A1 / "predictions.csv.gz")
    ex = meta.origin.isin(set(meta.loc[meta.i.isin(exposed_i), "origin"]))
    res = {}
    for k in ("PRICE_RIDGE", "ALL_RIDGE"):
        a, b = pred[k][ex.to_numpy()], P[k].to_numpy()[ex.to_numpy()]
        res[k] = {"rows": int(ex.sum()), "max_abs_diff_pp": float(np.nanmax(np.abs(a - b))), "identical_bits": bool(np.array_equal(a, b)),
                  "saved_mean_pp": float(np.nanmean(b)), "saved_sd_pp": float(np.nanstd(b))}
    # aggregate errors of the saved members (date-balanced MAE on recorded scored rows), the identities and units
    t = pd.read_csv(C1 / "issued_table.csv.gz").merge(pd.read_csv(R / "benchmark-verify-20261125/labels-v2.csv.gz")[["origin", "a", "v2"]], on=["origin", "a"])
    t["y"] = np.expm1(t.v2) * 100
    sc = t[np.isfinite(t.y)]
    for k in ("m", "PRICE_RIDGE", "ALL_RIDGE"):
        res.setdefault("saved_mae_pp", {})[k] = float(sc.assign(e=np.abs(sc.y - sc[k])).groupby("i").e.mean().mean())
    jj = pd.concat([meta[["origin", "a"]], P[["PRICE_RIDGE", "ALL_RIDGE"]]], axis=1).merge(t[["origin", "a", "PRICE_RIDGE", "ALL_RIDGE"]], on=["origin", "a"], suffixes=("_a1", "_c1"))
    res["c1_table_vs_a1"] = {k: float(np.max(np.abs(jj[k + "_a1"] - jj[k + "_c1"]))) for k in ("PRICE_RIDGE", "ALL_RIDGE")}
    res["fit_blocks"] = {"refits": len({s for s, _ in alphas}), "first_refit_i": min(s for s, _ in alphas), "exposed_origins": len(exposed_i),
                         "training_rule": "j + 22 <= s on the A1 index; verified 0 policy-clock maturity violations in BENCHMARK_VERIFICATION"}
    res["units"] = "pp: meta.y = expm1(v2) x 100 is the ridge target (clipped at the training 1/99 percentiles)"
    (OUT / "repro.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


# ---- corrected panel -----------------------------------------------------------------------------------------------------------------------------------
def build_regular_panel(c):
    import benchmark_verify_20261125 as BV
    import coverage_audit_20261125 as CA
    from app.forecast import bhavpanel as BP
    from app.forecast.longhist import LongPanel
    bp, aud = c["bp"], c["aud"]
    pdates = list(bp.dates)
    ppos = {d: i for i, d in enumerate(pdates)}
    regular, muhurat, _, _ = BV.file_sessions()
    regular = [d for d in regular if pdates[0] <= d <= pdates[-1]]
    _, _, _, sc = CA.bhav(c["p"])
    files = sorted(f for f in (R / "nse-bhavcopy").glob("2*.zip") if pdates[0] <= f.stem <= pdates[-1])
    on_cal, off_cal = [], []
    for fn in files:
        try:
            df = BP.parse_zip(fn.read_bytes())
        except Exception:                       # noqa: BLE001
            continue
        if len(df) < 50:
            continue
        df["date"] = fn.stem
        (on_cal if fn.stem in ppos else off_cal).append(df)
    # 1. the ORIGINAL identity streams on the panel calendar (same frames, same positions, same renames as BP.build_panel)
    fr = pd.concat(on_cal, ignore_index=True)
    fr["s"] = fr["date"].map(ppos).astype(np.int32)
    renames = []
    for r in sc.itertuples():
        i = ppos.get(r.date) if r.date in ppos else next((k for k, d in enumerate(pdates) if d >= r.date), None)
        if i is not None:
            renames.append((str(r.old).strip(), str(r.new).strip(), i))
    rows, _ = BP.identities(fr.drop(columns=["series"]), renames)
    kept = list(aud["kept_idents"])
    kpos = {int(v): k for k, v in enumerate(kept)}
    # symbol -> ident on each panel session (for attaching off-calendar rows)
    rk = rows[rows["ident"].isin(kpos)]
    sym_hist = defaultdict(list)
    for s_, g in rk.groupby("symbol"):
        sym_hist[s_] = sorted(zip(g["s"].tolist(), g["ident"].tolist()))
    att, unatt = [], 0
    for df in off_cal:
        d = df["date"].iloc[0]
        s_prev = bisect.bisect_left(pdates, d) - 1
        for r in df.itertuples():
            h = sym_hist.get(r.symbol)
            if not h:
                unatt += 1
                continue
            k = bisect.bisect_right([x[0] for x in h], s_prev) - 1
            if k < 0:
                k = 0                                                   # listed only after: the nearest later stream of that symbol
            att.append((r.symbol, d, r.open, r.high, r.low, r.close, r.prevclose, r.qty, r.value, h[k][1]))
    off = pd.DataFrame(att, columns=["symbol", "date", "open", "high", "low", "close", "prevclose", "qty", "value", "ident"])
    cols = ["symbol", "date", "open", "high", "low", "close", "prevclose", "qty", "value", "ident"]

    def chain(df):
        """the A1 panel's split signature and close/PREVCLOSE chain (BP.build_panel), applied per identity in date order."""
        df = df.sort_values(["ident", "date"], kind="mergesort").reset_index(drop=True)
        df["ex_ratio"] = df["close"] / df["prevclose"]
        med_ = df.groupby("ident")["qty"].transform(lambda x: x.shift(1).rolling(20, min_periods=10).median())
        vr_ = df["qty"] / med_
        mv = (df["ex_ratio"] <= 0.65) | (df["ex_ratio"] >= 1.6)
        sg = mv & np.isfinite(vr_) & (np.abs(np.log(vr_) - np.log(1.0 / df["ex_ratio"])) < np.log(1.6))
        df.loc[sg, "prevclose"] = df.loc[sg, "close"]
        rt = (df["close"] / df["prevclose"]).to_numpy()
        rt = np.where((df["ident"] != df["ident"].shift()).to_numpy(), 1.0, rt)
        df["adj"] = 100.0 * pd.Series(rt).groupby(df["ident"].to_numpy()).cumprod().to_numpy()
        return df, int(sg.sum())
    # control: the same code on the ORIGINAL on-calendar rows must reproduce the A1 panel's chained close exactly
    ctl, _ = chain(rk[cols].copy())
    Cc = np.full(bp.close.shape, np.nan)
    Cc[ctl["ident"].map(kpos).to_numpy(), ctl["date"].map(ppos).to_numpy()] = ctl["adj"].to_numpy()
    control = {"finite_pattern_equal": bool(np.array_equal(np.isfinite(Cc), np.isfinite(bp.close))),
               "max_rel_diff": float(np.nanmax(np.abs(Cc / bp.close - 1)))}
    assert control["finite_pattern_equal"] and control["max_rel_diff"] < 1e-9, control
    # 2. the same chain over EVERY held file in date order (special and provider-missing sessions included)
    allr, n_sig = chain(pd.concat([rk[cols], off], ignore_index=True))
    # 3. sample on regular sessions
    rpos = {d: t for t, d in enumerate(regular)}
    reg = allr[allr["date"].isin(rpos)]
    N, D = len(kept), len(regular)
    O, H, Lo, C, RC, V, VAL = (np.full((N, D), np.nan) for _ in range(7))
    ai = reg["ident"].map(kpos).to_numpy()
    ti = reg["date"].map(rpos).to_numpy()
    f = reg["adj"].to_numpy() / reg["close"].to_numpy()
    O[ai, ti], H[ai, ti], Lo[ai, ti], C[ai, ti] = reg["open"].to_numpy() * f, reg["high"].to_numpy() * f, reg["low"].to_numpy() * f, reg["adj"].to_numpy()
    RC[ai, ti], V[ai, ti], VAL[ai, ti] = reg["close"].to_numpy(), reg["qty"].to_numpy(), reg["value"].to_numpy()
    first = np.array([int(np.argmax(np.isfinite(C[k]))) if np.isfinite(C[k]).any() else -1 for k in range(N)])
    bench = pd.Series(bp.bench, index=pdates).reindex(regular).to_numpy(float)          # a regular session the provider lacked: NaN, never filled
    b500 = pd.Series(bp.bench500, index=pdates).reindex(regular).to_numpy(float) if getattr(bp, "bench500", None) is not None else np.full(D, np.nan)
    panel = LongPanel(tuple(regular), bp.tickers, O, H, Lo, C, RC, V, bench, b500, first)
    audit = {"regular_sessions": D, "panel_sessions": len(pdates), "regular_not_in_panel": sorted(set(regular) - set(pdates)),
             "panel_not_regular": sorted(set(pdates) - set(regular)), "off_calendar_files": len(off_cal), "off_calendar_rows_attached": len(off), "off_calendar_rows_unattached": unatt,
             "split_signature_rows": n_sig, "muhurat": sorted(muhurat), "control_original_chain": control}
    return panel, VAL, audit


def stage_build():
    check_spec()
    import liquid250_benchmark_20261125 as L
    import agg_all_signals_a1 as A
    from app.data.universe import load_universe
    from app.forecast import announce as AN
    from app.forecast import delivery as DV
    from app.forecast import earnings as EA
    from app.forecast import panelfeat as PF
    from app.forecast import panelfeat_sector as PS
    from app.forecast import pitroster as PR
    from app.forecast import riskfeat as RF
    c = L.ctx()
    info, row_of = c["info"], c["row_of"]
    # 0. the original panel's chain is reproduced first (control): same identities sampled on the panel calendar must equal bp.close
    bp, VAL, aud = build_regular_panel(c)
    log("regular panel", aud)
    dates = tuple(bp.dates)
    D, N = len(dates), len(bp.tickers)
    sym = [t.split("#")[0] for t in bp.tickers]
    tick_ns = tuple(s + ".NS" for s in sym)
    bf = PF.compute(bp)
    ident_of_row = np.full(N, -1)
    for a in range(len(info)):
        if row_of[a] >= 0:
            ident_of_row[row_of[a]] = a
    # identity-indexed traded value on the regular index (roster mask for sector peers), as A1 used c["V"]
    Vid = np.full((len(info), D), np.nan)
    ok = row_of >= 0
    Vid[ok] = VAL[row_of[ok]]
    med = PR.trailing_value_median(Vid, 60)
    obs = np.cumsum(np.isfinite(Vid), axis=1)
    rank = np.argsort(np.argsort(-np.where(np.isfinite(med), med, -np.inf), axis=0, kind="mergesort"), axis=0)
    roster_ident = (rank < 700) & np.isfinite(med) & (obs >= 120)
    roster_row = roster_ident[ident_of_row]
    store_syms = {t[:-3] for t in c["p"].tickers}
    secmap = {u.ticker[:-3] if u.ticker.endswith(".NS") else u.ticker: u.sector for u in load_universe()}
    sectors = [secmap.get(s, "Unknown") for s in sym]
    sec = PS.compute(bp, {**bf, "eligible": bf["eligible"] & roster_row}, sectors)
    traded, deliv = DV.load_arrays(R / "nse-mto", dates, tick_ns)
    t2, d2 = np.full_like(traded, np.nan), np.full_like(deliv, np.nan)
    t2[:, 1:], d2[:, 1:] = traded[:, :-1], deliv[:, :-1]
    dv = DV.compute(bp, t2, d2)
    recs = json.loads(gzip.decompress((R / "earnings" / "records.json.gz").read_bytes()))
    ea, _ = EA.compute(recs, tick_ns, dates)
    an = AN.compute(bp, AN.load_events(R / "nse-announcements", tick_ns, dates))
    with np.errstate(all="ignore"):
        lr = np.full(bp.close.shape, np.nan)
        lr[:, 1:] = np.log(bp.close[:, 1:] / bp.close[:, :-1])
    vol = np.sqrt(A.H * RF.ewma(lr))
    log("features computed")
    pit = defaultdict(list)
    for f in sorted((R / "news" / "nse-pit").glob("*.json.gz")):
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
    for e in json.loads((R / "order-feasibility-20261125" / "feasibility.json").read_text())["events_all"]:
        orders[e["symbol"]].append((dt.datetime.fromisoformat(e["first_avail"]), float(e["z"])))
    # as-of breadth: the frozen benchmark roster members at the origin, corrected mom63 at the origin's regular session
    mom_id = np.full((len(info), D), np.nan)
    mom_id[ok] = bf["X"]["mom63"][row_of[ok]]
    pidx = {d: i for i, d in enumerate(c["bp"].dates)}
    meta = pd.read_csv(A1 / "rows.csv.gz")
    fam = json.loads((A1 / "families.json").read_text())
    names = [f for v in fam.values() for f in v]
    src = {**{f: bf["X"][f] for f in PF.FEATURES}, **sec, **dv, **ea, **an}
    cut = lambda d: dt.datetime.fromisoformat(d + "T15:30:00").replace(tzinfo=IST)    # noqa: E731
    X = np.full((len(meta), len(names)), np.nan)
    sess_of = {}
    breadth = {}
    for o in meta.origin.unique():
        t = bisect.bisect_right(dates, o) - 1                         # the origin's session on the regular index (the origin itself if regular)
        sess_of[o] = t
        mem = PR.roster_at(c["V"], pidx[o], liquid_top=L.TOP, min_observed=L.MIN_OBS)["members"]
        breadth[o] = PR.peer_breadth(mom_id, {"origin_session": t, "members": mem})
    for n_, r in enumerate(meta.itertuples()):
        o, a = r.origin, int(r.a)
        t = sess_of[o]
        k = int(row_of[a])
        s_ = sym[k]
        co, c63, c126, c20 = cut(o), cut(dates[max(0, t - 63)]), cut(dates[max(0, t - 126)]), cut(dates[max(0, t - 20)])
        v = [src[f][k, t] for f in PF.FEATURES] + [vol[k, t]] + [src[f][k, t] for f in PS.NEW_FEATURES] + [src[f][k, t] for f in DV.NEW_FEATURES] + \
            [src[f][k, t] for f in EA.FEATURES] + [src[f][k, t] if s_ in store_syms else np.nan for f in AN.NEW_FEATURES]
        if s_ in store_syms:
            ev = pit.get(s_, ())
            ns = sum(-d for tt, cat, m, ty, d in ev if c126 < tt <= co and cat in A.PROMO and m in ("Market Sale", "Market Purchase"))
            pc = sum(1 for tt, cat, m, ty, d in ev if c63 < tt <= co and cat in A.PROMO and m == "Pledge Creation")
            pi = sum(1 for tt, cat, m, ty, d in ev if c126 < tt <= co and cat in A.PROMO and (ty == "Pledge Invoke" or m == "Invocation of pledge"))
            nt = sum((1 if m == "Market Purchase" else -1) for tt, cat, m, ty, d in ev if c63 < tt <= co and m in ("Market Sale", "Market Purchase"))
            oz = sum(z for tt, z in orders.get(s_, ()) if c20 < tt <= co)
            v += [ns, pc, pi, nt, oz]
        else:
            v += [np.nan] * 5
        v += [float(bf["context"]["bench_mom63"][t]), float(bf["context"]["bench_vol21"][t]), breadth[o]]
        X[n_] = v
    np.savez_compressed(OUT / "features_regular.npz", X=X, names=np.array(names))
    (OUT / "build_audit.json").write_text(json.dumps({**aud, "origin_session_differs": {o: dates[t] for o, t in sess_of.items() if dates[t] != o}}, indent=1, default=str))
    log("corrected features saved", X.shape)


def stage_fit():
    check_spec()
    A, meta, fam, alphas, y, grid, exposed_i, sets = load_a1()
    d0 = np.load(A1 / "features.npz", allow_pickle=True)
    d1 = np.load(OUT / "features_regular.npz", allow_pickle=True)
    names = list(d0["names"])
    assert names == list(d1["names"])
    X0, X1 = d0["X"], d1["X"]
    Z0 = {k: A.design(X0, meta, fam, names, v) for k, v in sets.items()}
    Z1 = {k: A.design(X1, meta, fam, names, v) for k, v in sets.items()}
    base, bm0 = a1_fit_predict(Z0, meta, y, alphas, exposed_i, grid, keep_models=True)
    full = a1_fit_predict(Z1, meta, y, alphas, exposed_i, grid)
    own = {k: np.full(len(meta), np.nan) for k in ("PRICE_RIDGE", "ALL_RIDGE")}       # original fitted models x corrected features
    iv = meta["i"].to_numpy()
    blocks = sorted(bm0)
    for s in exposed_i:
        b = blocks[bisect.bisect_right(blocks, s) - 1]
        m = iv == s
        for key in ("PRICE", "ALL"):
            own[f"{key}_RIDGE"][m] = A.rpred(bm0[b][f"{key}_RIDGE"], Z1[key][0][m])
    P = pd.read_csv(A1 / "predictions.csv.gz")
    out = meta[["origin", "i", "a"]].copy()
    for k in ("PRICE_RIDGE", "ALL_RIDGE"):
        out[f"{k}_saved"] = P[k].to_numpy()
        out[f"{k}_repro"] = base[k]
        out[f"{k}_own"] = own[k]
        out[f"{k}_corrected"] = full[k]
    ex = out.i.isin(exposed_i)
    out = out[ex].reset_index(drop=True)
    # feature-level change counts on exposed rows
    exm = ex.to_numpy()
    chg = {}
    for j, f in enumerate(names):
        a, b = X0[exm, j], X1[exm, j]
        both = np.isfinite(a) & np.isfinite(b)
        chg[f] = {"changed": int((both & (np.abs(a - b) > 1e-12 * np.maximum(1, np.abs(a)))).sum()), "finite_to_missing": int((np.isfinite(a) & ~np.isfinite(b)).sum()),
                  "missing_to_finite": int((~np.isfinite(a) & np.isfinite(b)).sum())}
    out.to_csv(OUT / "member_predictions.csv.gz", index=False)
    (OUT / "feature_changes.json").write_text(json.dumps(chg, indent=1))
    log("predictions saved", len(out), "repro max diff", {k: float(np.nanmax(np.abs(out[f"{k}_repro"] - out[f"{k}_saved"]))) for k in ("PRICE_RIDGE", "ALL_RIDGE")})


def stage_headroom():
    s = check_spec()
    tab = pd.read_csv(C1 / "issued_table.csv.gz").merge(pd.read_csv(R / "benchmark-verify-20261125/labels-v2.csv.gz")[["origin", "a", "v2"]], on=["origin", "a"], validate="one_to_one")
    mp = pd.read_csv(OUT / "member_predictions.csv.gz")
    t = tab.merge(mp, on=["origin", "a"], how="left", validate="one_to_one", suffixes=("", "_mp"))
    assert len(t) == 95927
    assert np.allclose(t.PRICE_RIDGE, t.PRICE_RIDGE_saved) and np.allclose(t.ALL_RIDGE, t.ALL_RIDGE_saved), "C1 table vs A1 saved"
    fb = {}
    for k in ("PRICE_RIDGE", "ALL_RIDGE"):
        bad = ~np.isfinite(t[f"{k}_corrected"])
        fb[k] = int(bad.sum())
        t[f"{k}_effective"] = np.where(bad, t["m"], t[f"{k}_corrected"])          # the predefined fallback
    t["y"] = np.expm1(t.v2) * 100
    sc = t[np.isfinite(t.y)].copy()
    assert len(sc) == 95893
    sc["D"] = np.maximum(np.abs(sc.PRICE_RIDGE_effective - sc.PRICE_RIDGE), np.abs(sc.ALL_RIDGE_effective - sc.ALL_RIDGE))
    sc["D_own"] = np.maximum(np.abs(sc.PRICE_RIDGE_own - sc.PRICE_RIDGE), np.abs(sc.ALL_RIDGE_own - sc.ALL_RIDGE))
    per = sc.groupby("i").agg(D=("D", "mean"), D_own=("D_own", "mean"))
    meanD, meanD_own = float(per.D.mean()), float(per.D_own.mean())
    cert = s["headroom_gate"]["c1_primary_certified_upper_gain_pp"]
    bound = cert + meanD
    # fixture: for any convex weights, |pred_new - pred_old| <= w1|dr1| + w2|dr2| <= D, so each row's gain moves by at most D
    rng = np.random.default_rng(612)
    worst = 0.0
    for _ in range(20000):
        y_, m_, r1, r2, d1, d2 = rng.normal(0, 8, 6)
        w = rng.dirichlet([1, 1, 1])[:2]
        beta = rng.uniform(-2, 2)
        old = m_ + w[0] * (r1 - m_) + w[1] * (r2 - m_) + beta
        new = m_ + w[0] * (r1 + d1 - m_) + w[1] * (r2 + d2 - m_) + beta
        gain_old, gain_new = abs(y_ - m_) - abs(y_ - old), abs(y_ - m_) - abs(y_ - new)
        worst = max(worst, gain_new - gain_old - max(abs(d1), abs(d2)))
    assert worst <= 1e-12
    res = {"spec_sha256": s["sha256"], "fallback_rows": fb, "rows_scored": int(len(sc)),
           "mean_D_pp": meanD, "mean_D_own_lookback_only_pp": meanD_own, "c1_primary_certified_upper_gain_pp": cert, "bound_pp": bound,
           "bound_minus_margin_pp": bound - MARGIN, "headroom_needed_D_pp": MARGIN - cert, "fixture_max_excess": worst,
           "gate": "CLOSED_ON_RECORDED_LABELS" if bound < MARGIN else "BOUND_REACHES_MARGIN_RUN_JOINT_LP",
           "D_quantiles_pp": {q: float(sc.D.quantile(q)) for q in (0.5, 0.9, 0.99, 1.0)},
           "rows_changed_any_member_gt_1e-9": int((sc.D > 1e-9).sum()), "rows_changed_gt_0.01pp": int((sc.D > 0.01).sum()), "rows_changed_gt_0.1pp": int((sc.D > 0.1).sum()),
           "origins_with_mean_D_gt_0.05": int((per.D > 0.05).sum()), "largest_origins": per.D.sort_values(ascending=False).head(8).to_dict(),
           "member_mae_pp": {k: float(sc.assign(e=np.abs(sc.y - sc[k])).groupby("i").e.mean().mean()) for k in ("m", "PRICE_RIDGE", "ALL_RIDGE")}}
    (OUT / "headroom.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


def main():
    st = sys.argv[1]
    {"spec": stage_spec, "repro": stage_repro, "build": stage_build, "fit": stage_fit, "headroom": stage_headroom}[st]()


if __name__ == "__main__":
    main()
