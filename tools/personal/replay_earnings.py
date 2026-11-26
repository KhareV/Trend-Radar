#!/usr/bin/env python3
"""Historical replay of the as-filed earnings features inside a simple regularised RETURN model (docs/forecasting/preregistration-long-v18-replay-earnings-return.json + amendment 1).
Stages (repeatable): generate -> score -> example.  GENERATE fits R_BASE / R_EARN / R_AVAIL / R_SHUF (and the +2-session-delay sensitivity R_EARN_D2) walk-forward on matured labels only and PERSISTS every
prediction (hash-chained manifest) before SCORE reads a single outcome. Native unit of every prediction: natural-log return over the holding period open(t+1) -> close(t+20).
Usage: backend/.venv312/bin/python tools/personal/replay_earnings.py [generate|score|example|all]   (TR_REPLAY_SMOKE=YYYY-MM-DD:YYYY-MM-DD limits the evaluated origins for a MECHANICS check; own directory)
EXPLORATORY_HISTORICAL; local files only; writes only into private-data/research/replay-v18/ (the weekly confirmation journal is never touched)."""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np
from scipy.stats import rankdata

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import announce as AN                  # noqa: E402
from app.forecast import delivery as DV                  # noqa: E402
from app.forecast import distshadow as DS                # noqa: E402
from app.forecast import earnings as EA                  # noqa: E402
from app.forecast import execsim as EX                   # noqa: E402
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from app.forecast import panelfeat_sector as PS          # noqa: E402
from app.forecast import riskshadow as RS                # noqa: E402
from app.forecast.hindcast import Ledger                 # noqa: E402
from app.data.universe import load_universe              # noqa: E402
from long_run import BASE, load_all                      # noqa: E402
from long_v3 import START, UStudy                        # noqa: E402
from long_v12_topselect import pick_metrics              # noqa: E402
from pit_rescore import annualised                       # noqa: E402

H = 20
SMOKE = os.environ.get("TR_REPLAY_SMOKE")
VARIANT_DIR = os.environ.get("TR_REPLAY_DIR")                       # a separately versioned replay (for example replay-v18b: exchange-verified price-basis corrections); the original directory is never written by it
CORRECTIONS = None                                                   # price-basis corrections now come from the store's sidecar through app.forecast.longhist.load_store (TR_PRICE_BASIS=off reproduces the uncorrected panel)
OUT = BASE / (VARIANT_DIR if VARIANT_DIR else ("replay-v18" if not SMOKE else "replay-v18-smoke"))
PREREG = ROOT / "docs/forecasting/preregistration-long-v18-replay-earnings-return.json"
AMEND = ROOT / "docs/forecasting/preregistration-long-v18-amendment-1.json"
EVAL_START = "2019-01-01"
RESTORED_START = "2025-04-01"
REFIT_EVERY = 13
ALPHAS = (1, 10, 100, 1000, 10000)
MIN_MATCHED = 40
MARGIN_REL = 0.001
SEED = 20261122
MODELS = ("R_BASE", "R_EARN", "R_AVAIL", "R_SHUF", "R_EARN_D2")
UNIVERSES = ("ALL", "TOP250")
AV_COLS = ("a_has", "a_recent")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class SBase(UStudy):
    COLS = PF.FEATURES + PS.NEW_FEATURES + DV.NEW_FEATURES
    FILL_NEUTRAL = PS.NEW_FEATURES + DV.NEW_FEATURES


class SEarn(UStudy):
    COLS = PF.FEATURES + PS.NEW_FEATURES + DV.NEW_FEATURES + EA.FEATURES
    FILL_NEUTRAL = PS.NEW_FEATURES + DV.NEW_FEATURES + EA.FEATURES


class SAvail(UStudy):
    COLS = PF.FEATURES + PS.NEW_FEATURES + DV.NEW_FEATURES + AV_COLS
    FILL_NEUTRAL = PS.NEW_FEATURES + DV.NEW_FEATURES


class SShuf(SEarn):
    """the earnings columns permuted across the stocks that HAVE earnings content, within each origin (training and prediction)."""
    cov: np.ndarray = None
    _done: set = None

    def origin(self, i):
        idx, Xr, ctx, tv = super().origin(i)
        if self._done is None:
            self._done = set()
        if i in self._done:
            return idx, Xr, ctx, tv
        j0 = len(SBase.COLS)
        rows = idx[self.cov[idx, i]]
        if len(rows) > 1:
            perm = np.random.default_rng(SEED + i).permutation(len(rows))
            Xr = Xr.copy()
            Xr[rows, j0:] = Xr[rows[perm], j0:]
        self._done.add(i)
        self.cache[i] = (idx, Xr, ctx, tv)
        return self.cache[i]


def exec_log(p) -> np.ndarray:
    D = len(p.dates)
    out = np.full(p.close.shape, np.nan)
    with np.errstate(all="ignore"):
        out[:, : D - H] = np.log(p.close[:, H:] / p.open[:, 1: D - H + 1])
    return np.where(np.isfinite(out), out, np.nan)


def ridge_fit(X: np.ndarray, y: np.ndarray, alpha: float) -> tuple[np.ndarray, np.ndarray, float]:
    xm, ym = X.mean(0), float(y.mean())
    Xc = X - xm
    A = Xc.T @ Xc + (alpha * len(X) / 1000.0) * np.eye(X.shape[1])
    return np.linalg.solve(A, Xc.T @ (y - ym)), xm, ym


def predict(model, X: np.ndarray) -> np.ndarray:
    w, xm, ym = model
    return (X - xm) @ w + ym


def model_sha(model) -> str:
    w, xm, ym = model
    return hashlib.sha256(np.ascontiguousarray(w).tobytes() + np.ascontiguousarray(xm).tobytes() + np.float64(ym).tobytes()).hexdigest()


class Trainer:
    def __init__(self, st: UStudy, ylog: np.ndarray, origins: list[int]):
        self.st, self.ylog, self.origins, self.pairs = st, ylog, origins, {}

    def pair(self, j: int):
        if j not in self.pairs:
            idx, Xr, _, _ = self.st.origin(j)
            X, y = Xr[idx], self.ylog[idx, j]
            ok = np.isfinite(y) & np.isfinite(X).all(1)
            self.pairs[j] = (X[ok], y[ok])
        return self.pairs[j]

    def fit(self, s: int):
        tr = [j for j in self.origins if j + H + 2 <= s]
        if len(tr) < 40:
            return None
        cut = int(0.75 * len(tr))
        fit_o = [j for j in tr[:cut] if j + 22 <= tr[cut]]
        val_o = tr[cut:]
        Xf, yf = (np.concatenate([self.pair(j)[k] for j in fit_o]) for k in (0, 1))
        Xv, yv = (np.concatenate([self.pair(j)[k] for j in val_o]) for k in (0, 1))
        lo, hi = np.quantile(yf, [0.005, 0.995])
        best, bl = None, np.inf
        for a in ALPHAS:
            m = ridge_fit(Xf, np.clip(yf, lo, hi), a)
            loss = float(np.mean((predict(m, Xv) - yv) ** 2))
            if loss <= bl:
                best, bl = a, loss
        X = np.concatenate([self.pair(j)[0] for j in tr])
        y = np.concatenate([self.pair(j)[1] for j in tr])
        lo, hi = np.quantile(y, [0.005, 0.995])
        return {"model": ridge_fit(X, np.clip(y, lo, hi), best), "alpha": best, "n_rows": int(len(y)), "train_origins": len(tr), "last_train_origin": tr[-1], "mean_label": float(y.mean()), "inner_val_mse": bl}


def _corrected(p):
    return p


def _load_all():
    from shadow_run import load_store
    p = _corrected(load_store(BASE / "history-max"))
    return p, PF.compute(p)


def build_inputs(panel_hook=None, records_hook=None):
    """panel_hook(p) -> p' and records_hook(records, p) -> records' are for the invariance / sensitivity checks only (disposable copies; nothing on disk changes)."""
    from shadow_run import load_store
    p = _corrected(load_store(BASE / "history-max"))
    if panel_hook is not None:
        p = panel_hook(p)
    f = PF.compute(p)
    records = json.loads(gzip.decompress((BASE / "earnings" / "records.json.gz").read_bytes()))
    if records_hook is not None:
        records = records_hook(records, p)
    sec = {u.ticker: u.sector for u in load_universe()}
    traded, deliv = DV.load_arrays(BASE / "nse-mto", p.dates, p.tickers)
    f30 = {**f, "X": {**f["X"], **PS.compute(p, f, [sec.get(t, "Unknown") for t in p.tickers]), **DV.compute(p, traded, deliv)}}
    e0, cov0 = EA.compute(records, p.tickers, p.dates)
    e2, cov2 = EA.compute(records, p.tickers, p.dates, single_stamp_delay=2)
    D, N = len(p.dates), len(p.tickers)
    lastf = np.full((N, D), -10_000.0)
    idx = {(t[:-3] if t.endswith(".NS") else t): k for k, t in enumerate(p.tickers)}
    for r in records:
        k = idx.get(r["symbol"])
        if k is None or not EA.usable(r):
            continue
        s = AN.assign_session(dt.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S"), p.dates)
        if s is not None and s < D:
            lastf[k, s] = max(lastf[k, s], s)
    lastf = np.maximum.accumulate(lastf, axis=1)
    recent = (np.arange(D)[None, :] - lastf) <= 10
    return p, f30, records, e0, cov0, e2, cov2, recent


def generate(universe: str, inputs) -> dict:
    p, f30, records, e0, cov0, e2, cov2, recent = inputs
    D = len(p.dates)
    ylog = exec_log(p)
    probe = LR.Study(p, f30, "dev", D)
    origins = [i for i in probe.origins if p.dates[i] >= START]
    ev = [i for i in origins if p.dates[i] >= EVAL_START and i + H <= D - 1]
    if SMOKE:
        lo, hi = SMOKE.split(":")
        ev = [i for i in ev if lo <= p.dates[i] <= hi]
    f_e0 = {**f30, "X": {**f30["X"], **e0}}
    f_e2 = {**f30, "X": {**f30["X"], **e2}}
    f_av = {**f30, "X": {**f30["X"], "a_has": cov0.astype(float), "a_recent": (recent & cov0).astype(float)}}
    studies = {"R_BASE": SBase(p, f30, "dev", D, universe.replace("TOP", "PIT"), ()), "R_EARN": SEarn(p, f_e0, "dev", D, universe.replace("TOP", "PIT"), ()), "R_AVAIL": SAvail(p, f_av, "dev", D, universe.replace("TOP", "PIT"), ()),
               "R_SHUF": SShuf(p, f_e0, "dev", D, universe.replace("TOP", "PIT"), ()), "R_EARN_D2": SEarn(p, f_e2, "dev", D, universe.replace("TOP", "PIT"), ())}
    studies["R_SHUF"].cov = cov0
    trainers = {m: Trainer(st, ylog, origins) for m, st in studies.items()}
    d = OUT / universe
    (d / "gen").mkdir(parents=True, exist_ok=True)
    led = Ledger(d / "generation.ndjson")
    done = {json.loads(l)["body"]["origin_session"] for l in (d / "generation.ndjson").read_text().splitlines() if l.strip()} if (d / "generation.ndjson").exists() else set()
    fits: dict = {}
    t0 = time.time()
    replay_utc = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    for n, i in enumerate(ev):
        if p.dates[i] in done:
            continue
        if n % REFIT_EVERY == 0 or not fits:
            fits = {m: trainers[m].fit(i) for m in MODELS}
            log(universe, "refit at", p.dates[i], {m: (fits[m] or {}).get("alpha") for m in MODELS}, "rows", (fits["R_BASE"] or {}).get("n_rows"))
        if any(v is None for v in fits.values()):
            continue
        idx, _, _, tv = studies["R_BASE"].origin(i)
        preds, shas = {}, {}
        for m in MODELS:
            ix, Xr, _, _ = studies[m].origin(i)
            assert np.array_equal(ix, idx)
            X = Xr[idx]
            ok = np.isfinite(X).all(1)
            pr = np.full(len(idx), np.nan)
            pr[ok] = predict(fits[m]["model"], X[ok])
            preds[m], shas[m] = pr, model_sha(fits[m]["model"])
        snap = hashlib.sha256(np.nan_to_num(e0[EA.FEATURES[0]][:, i]).tobytes() + b"".join(np.nan_to_num(e0[k][:, i]).tobytes() for k in EA.FEATURES[1:]) + cov0[:, i].tobytes()).hexdigest()
        fn = d / "gen" / f"{i}.npz"
        np.savez_compressed(fn, rows=idx, tickers=np.array([p.tickers[k] for k in idx]), tv=tv[idx], matched=cov0[idx, i], matched_d2=cov2[idx, i], recent=recent[idx, i], c_mean=np.array([fits["R_BASE"]["mean_label"]]), **{f"pred_{m}": preds[m] for m in MODELS})
        led.append({"kind": "REPLAY_GENERATION", "origin_session": p.dates[i], "origin_index": i, "decision_cutoff": f"{p.dates[i]}T15:30+05:30", "replay_utc": replay_utc, "universe": universe, "target_version": "Y_EXEC_LOG_v1",
                    "prereg_sha256": json.loads(PREREG.read_text())["sha256_of_body_without_hash"], "amendment_sha256": json.loads(AMEND.read_text())["sha256_of_body_without_hash"], "model_sha256": shas, "alphas": {m: fits[m]["alpha"] for m in MODELS},
                    "train_rows": fits["R_BASE"]["n_rows"], "last_train_origin_session": p.dates[fits["R_BASE"]["last_train_origin"]], "earnings_snapshot_sha256": snap, "predictions_file": fn.name, "predictions_sha256": hashlib.sha256(fn.read_bytes()).hexdigest(),
                    "stocks": int(len(idx)), "matched": int(cov0[idx, i].sum()), "labels_read": False})
    log(universe, "generated", len(ev), "origins in", round(time.time() - t0), "s;", "head", led.head[:12])
    return {"origins": len(ev)}


def per_origin_stats(pred, y, mask, extra=None):
    m = mask & np.isfinite(pred) & np.isfinite(y)
    if m.sum() < 10:
        return None
    pr, yy = pred[m], y[m]
    err = (pr - pr.mean()) - (yy - yy.mean())
    out = {"n": int(m.sum()), "mse_rel": float(np.mean(err ** 2)), "se_raw": float(np.mean((pr - yy) ** 2)), "ae_raw": float(np.mean(np.abs(pr - yy)))}
    out["ic"] = float(np.corrcoef(rankdata(pr), rankdata(yy))[0, 1]) if m.sum() >= 10 and np.ptp(pr) > 1e-12 else None
    return out


def block_stats(d: np.ndarray, base_mean: float) -> dict:
    sd, neff = float(d.std(ddof=1)), INF.effective_n(d)
    lo, hi = INF.block_ci_mean(d, 0.95, 26, 3000)
    fut = INF.futility(d, MARGIN_REL * base_mean, 0.95, 26, 3000)
    return {"n": int(len(d)), "mean_diff": float(d.mean()), "relative": float(d.mean() / base_mean), "ci95_block_relative": [float(lo / base_mean), float(hi / base_mean)], "sd": sd, "effective_n": neff,
            "mde_relative_80pct_one_sided_05": float((1.645 + 0.84) * sd / np.sqrt(max(neff, 1.0)) / base_mean), "share_positive": float((d > 0).mean()), "stack": INF.conservative_stack(d, n_boot=1500, block_len=26),
            "gate": INF.gate_p(d, INF.fast_p_max, reps=120), "futility_upper95_relative": float(fut["upper_one_sided"] / base_mean), "futile": bool(fut["futile"])}


def score(universe: str, p, f30, records) -> dict:
    d = OUT / universe
    ylog = exec_log(p)
    D = len(p.dates)
    from app.forecast.hindcast import verify_ledger
    ok_chain, chain_head, chain_n = verify_ledger(d / "generation.ndjson")             # the hash chain itself, not only the file hashes
    assert ok_chain, "the generation manifest failed chain verification"
    man = [json.loads(l)["body"] for l in (d / "generation.ndjson").read_text().splitlines() if l.strip()]
    assert chain_n == len(man)
    ev = [r["origin_index"] for r in man]
    # integrity: every persisted prediction file must equal its manifest hash BEFORE any label is read
    for r in man:
        assert hashlib.sha256((d / "gen" / r["predictions_file"]).read_bytes()).hexdigest() == r["predictions_sha256"], "prediction file changed after generation"
    per: dict[str, dict[int, dict]] = {m: {} for m in (*MODELS, "C_MEAN", "C_ZERO", "D2_BASE", "D2_EARN")}
    allel: dict[str, dict[int, dict]] = {m: {} for m in MODELS}
    sub: dict[str, dict] = {}
    scores_full = {m: {} for m in MODELS}
    umask = {}
    for i in ev:
        z = np.load(d / "gen" / f"{i}.npz")
        rows, y = z["rows"], ylog[z["rows"], i]
        N = len(p.tickers)
        um = np.zeros(N, bool)
        um[rows] = True
        umask[i] = um
        for m in MODELS:
            sc = np.full(N, np.nan)
            sc[rows] = z[f"pred_{m}"]
            scores_full[m][i] = sc
        matched = z["matched"]
        if matched.sum() < MIN_MATCHED:
            continue
        for m in MODELS:
            if m == "R_EARN_D2":
                continue
            per[m][i] = per_origin_stats(z[f"pred_{m}"], y, matched)
            a = per_origin_stats(z[f"pred_{m}"], y, np.ones(len(rows), bool))
            if a:
                allel[m][i] = a
        per["C_MEAN"][i] = per_origin_stats(np.full(len(rows), z["c_mean"][0]), y, matched)
        per["C_ZERO"][i] = per_origin_stats(np.zeros(len(rows)), y, matched)
        both = matched & z["matched_d2"]
        if both.sum() >= MIN_MATCHED:
            per["D2_BASE"][i] = per_origin_stats(z["pred_R_BASE"], y, both)
            per["D2_EARN"][i] = per_origin_stats(z["pred_R_EARN_D2"], y, both)
        # descriptive sub-groups of the matched stocks: event versus ordinary, liquidity tercile; error vs the matched means
        ok = matched & np.isfinite(y) & np.isfinite(z["pred_R_BASE"]) & np.isfinite(z["pred_R_EARN"])
        if ok.sum() >= MIN_MATCHED:
            ter = np.digitize(z["tv"], np.quantile(z["tv"][ok], [1 / 3, 2 / 3]))
            groups = {"event": ok & z["recent"], "ordinary": ok & ~z["recent"], **{f"liq_T{k + 1}": ok & (ter == k) for k in range(3)}}
            e = {}
            for m in ("R_BASE", "R_EARN"):
                pr = z[f"pred_{m}"]
                e[m] = ((pr - pr[ok].mean()) - (y - y[ok].mean())) ** 2
            for g, mk in groups.items():
                if mk.sum() >= 8:
                    sub.setdefault(g, []).append((i, float(e["R_BASE"][mk].mean() - e["R_EARN"][mk].mean()), float(e["R_BASE"][mk].mean()), int(mk.sum())))
    oi = sorted(i for i in per["R_BASE"] if per["R_BASE"][i] and per["R_EARN"].get(i))
    res: dict = {"universe": universe, "manifest_chain_head": chain_head, "manifest_records": chain_n, "scoring_script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "evaluated_origins_generated": len(ev), "matched_origins": len(oi), "first": p.dates[oi[0]] if oi else None, "last": p.dates[oi[-1]] if oi else None}
    if len(oi) < 30:
        res["state"] = "NOT_EVALUABLE"
        return res
    arr = lambda m, k, ids=oi: np.array([per[m][i][k] for i in ids])         # noqa: E731
    base_mean = float(arr("R_BASE", "mse_rel").mean())
    res["mean_mse_rel"] = {m: float(arr(m, "mse_rel").mean()) for m in (*MODELS[:4], "C_MEAN", "C_ZERO") if all(i in per[m] and per[m][i] for i in oi)}
    res["mean_raw_se"] = {m: float(arr(m, "se_raw").mean()) for m in res["mean_mse_rel"]}
    res["mean_raw_ae"] = {m: float(arr(m, "ae_raw").mean()) for m in res["mean_mse_rel"]}
    res["mean_rank_ic"] = {m: float(np.nanmean([per[m][i]["ic"] for i in oi if per[m][i]["ic"] is not None])) for m in MODELS[:4]}
    years = np.array([p.dates[i][:4] for i in oi])

    def paired_vs(m1: str, m0: str) -> dict:
        dd = arr(m0, "mse_rel") - arr(m1, "mse_rel")
        out = block_stats(dd, base_mean)
        ypos = [float(dd[years == y].mean() > 0) for y in sorted(set(years))]
        out["years_positive"] = float(np.mean(ypos))
        ic = np.array([per[m1][i]["ic"] - per[m0][i]["ic"] for i in oi if per[m1][i]["ic"] is not None and per[m0][i]["ic"] is not None])
        ic = ic[np.isfinite(ic)]
        if len(ic) >= 30:                                                 # a constant comparator has no rank correlation
            out["rank_ic_diff"] = {"mean": float(ic.mean()), "ci95_block": [float(x) for x in INF.block_ci_mean(ic, 0.95, 26, 2000)], "share_positive": float((ic > 0).mean())}
        return out
    res["paired_primary"] = {"R_EARN vs R_BASE": paired_vs("R_EARN", "R_BASE"), "R_EARN vs R_AVAIL": paired_vs("R_EARN", "R_AVAIL"), "R_EARN vs R_SHUF": paired_vs("R_EARN", "R_SHUF"), "R_AVAIL vs R_BASE": paired_vs("R_AVAIL", "R_BASE"),
                             "R_SHUF vs R_BASE": paired_vs("R_SHUF", "R_BASE"), "R_BASE vs C_MEAN": paired_vs("R_BASE", "C_MEAN")}
    o2 = sorted(i for i in per["D2_BASE"] if per["D2_BASE"][i] and per["D2_EARN"].get(i))
    if len(o2) >= 30:
        dd = np.array([per["D2_BASE"][i]["mse_rel"] - per["D2_EARN"][i]["mse_rel"] for i in o2])
        res["delay_2_sensitivity"] = block_stats(dd, float(np.mean([per["D2_BASE"][i]["mse_rel"] for i in o2])))
    # time blocks
    blocks = {"2019-21": ("2019", "2021"), "2022-24": ("2022", "2024"), "2025-26": ("2025", "2026")}
    res["by_time_block"] = {}
    for name, (a, b) in blocks.items():
        sel = [k for k, i in enumerate(oi) if a <= p.dates[i][:4] <= b]
        if len(sel) >= 10:
            dd = (arr("R_BASE", "mse_rel") - arr("R_EARN", "mse_rel"))[sel]
            res["by_time_block"][name] = {"n": len(sel), "relative": float(dd.mean() / base_mean), "ci95_block_relative": [float(x / base_mean) for x in INF.block_ci_mean(dd, 0.95, 13, 2000)], "mean_matched": float(np.mean([per["R_BASE"][oi[k]]["n"] for k in sel]))}
    res["by_subgroup_descriptive"] = {g: {"origin_cells": len(v), "mean_relative_reduction": float(np.mean([x[1] for x in v]) / np.mean([x[2] for x in v])), "mean_stocks_per_cell": float(np.mean([x[3] for x in v]))} for g, v in sub.items()}
    # all eligible (fallback policy), raw errors
    ai = sorted(set.intersection(*[set(allel[m]) for m in ("R_BASE", "R_EARN")]))
    res["all_eligible_fallback"] = {"origins": len(ai), "mean_se_raw": {m: float(np.mean([allel[m][i]["se_raw"] for i in ai])) for m in ("R_BASE", "R_EARN")}, "mean_ae_raw": {m: float(np.mean([allel[m][i]["ae_raw"] for i in ai])) for m in ("R_BASE", "R_EARN")},
                                    "mean_stocks": float(np.mean([allel["R_BASE"][i]["n"] for i in ai]))}
    dd = np.array([allel["R_BASE"][i]["se_raw"] - allel["R_EARN"][i]["se_raw"] for i in ai])
    res["all_eligible_fallback"]["paired_raw_se_relative"] = block_stats(dd, float(np.mean([allel["R_BASE"][i]["se_raw"] for i in ai])))
    # counts
    idx_k = {(t[:-3] if t.endswith(".NS") else t): k for k, t in enumerate(p.tickers)}
    lo_i, hi_i = oi[0], oi[-1]
    rel = set()
    for r in records:
        k = idx_k.get(r["symbol"])
        if k is None or not EA.usable(r):
            continue
        s = AN.assign_session(dt.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S"), p.dates)
        if s is not None and lo_i <= s <= hi_i:
            rel.add((r["symbol"], r["basis"], r["period_end"], r["seq"]))
    matched_stocks = set()
    for i in oi:
        z = np.load(d / "gen" / f"{i}.npz")
        matched_stocks |= set(z["tickers"][z["matched"]].tolist())
    res["counts"] = {"distinct_origins": len(oi), "distinct_dates_first_last": [p.dates[oi[0]], p.dates[oi[-1]]], "distinct_matched_stocks": len(matched_stocks), "distinct_filing_versions_published_in_window": len(rel), "distinct_issuers_with_filings": len({r[0] for r in rel}),
                     "mean_matched_per_origin": float(np.mean([per["R_BASE"][i]["n"] for i in oi])), "mean_eligible_per_origin": float(np.mean([len(np.load(d / 'gen' / f'{i}.npz')['rows']) for i in oi]))}
    # portfolio: top-20 by predicted log return among ALL eligible, executable simulator
    data = EX.ExecData(p.dates, p.open, p.close, p.raw_close, p.volume)
    pm = {m: pick_metrics(data, p.close, scores_full[m], umask, oi) for m in ("R_BASE", "R_EARN", "R_AVAIL", "R_SHUF")}
    res["top20"] = {m: {"origins": len(v), "mean_m1": float(np.mean([r["m1"] for r in v.values()])), "mean_precision_top_decile": float(np.mean([r["p10"] for r in v.values()])), "mean_turnover": float(np.mean([r["turnover"] for r in v.values() if r["turnover"] is not None]))} for m, v in pm.items()}
    com = sorted(set(pm["R_EARN"]) & set(pm["R_BASE"]))
    dm = np.array([pm["R_EARN"][i]["m1"] - pm["R_BASE"][i]["m1"] for i in com])
    res["top20_paired_m1_earn_minus_base"] = {"n": len(dm), "mean_diff": float(dm.mean()), "ci95_block": [float(x) for x in INF.block_ci_mean(dm, 0.95, 26, 2000)], "share_positive": float((dm > 0).mean())}
    cfg = EX.ExecConfig(capital=2.5e6, n_names=20, spacing=5, slippage_bps_per_side=10.0, terminal_haircut=0.0, start=oi[0])
    runs = {m: EX.simulate(data, {i: scores_full[m][i] for i in oi}, {i: umask[i] for i in oi}, cfg) for m in ("R_BASE", "R_EARN", "R_AVAIL", "R_SHUF")}
    first = max(r["first_session"] for r in runs.values())
    end = min(int(np.where(np.isfinite(r["nav"]))[0].max()) for r in runs.values())
    res["net_execution_kept_panel"] = {"first": p.dates[first], "last": p.dates[end], "annualised_net": {m: annualised(r["nav"][first], r["nav"][end], end - first) for m, r in runs.items()},
                                       "turnover_per_year": {m: r["turnover_per_year"] for m, r in runs.items()}, "cost_over_capital": {m: r["stats"]["cost_paid"] / cfg.capital for m, r in runs.items()}}
    ra = np.diff(runs["R_EARN"]["nav"][first:end + 1]) / runs["R_EARN"]["nav"][first:end]
    rb = np.diff(runs["R_BASE"]["nav"][first:end + 1]) / runs["R_BASE"]["nav"][first:end]
    res["net_execution_kept_panel"]["paired_annualised_earn_minus_base"] = {"mean": float((ra - rb).mean() * 252), "ci95_block": [float(x * 252) for x in INF.block_ci_mean(ra - rb, 0.95, 63, 2000)]}
    return res


def decide(res_by_u: dict) -> dict:
    out, ok_all, fut_all = {}, True, True
    for u, r in res_by_u.items():
        if r.get("state") == "NOT_EVALUABLE":
            return {"verdict": "NOT_EVALUABLE", "universe": u}
        pe, pa, ps = r["paired_primary"]["R_EARN vs R_BASE"], r["paired_primary"]["R_EARN vs R_AVAIL"], r["paired_primary"]["R_EARN vs R_SHUF"]
        d2 = r.get("delay_2_sensitivity", {})
        crit = {"1_margin": pe["relative"] >= MARGIN_REL, "2_p_and_gate": pe["stack"]["p_max"] < 0.0125 and pe["gate"]["status"] == "OK", "3_share_years": pe["share_positive"] > 0.55 and pe["years_positive"] >= 0.60,
                "4_content_not_coverage": pa["relative"] >= 0.0005 and ps["relative"] >= 0.0005, "5_delay_keeps_margin": bool(d2) and d2["relative"] >= MARGIN_REL,
                "6_net_top20_above_base": r["net_execution_kept_panel"]["annualised_net"]["R_EARN"] > r["net_execution_kept_panel"]["annualised_net"]["R_BASE"]}
        ok_all &= all(crit.values())
        fut_all &= pe["futility_upper95_relative"] < MARGIN_REL
        out[u] = {"criteria": {k: bool(v) for k, v in crit.items()}, "relative_reduction": pe["relative"], "ci95": pe["ci95_block_relative"], "p": pe["stack"]["p_max"], "futility_upper95_relative": pe["futility_upper95_relative"], "mde_relative": pe["mde_relative_80pct_one_sided_05"]}
    return {"verdict": "DEVELOPMENT_SUPPORTIVE" if ok_all else ("FUTILE" if fut_all else "INCONCLUSIVE"), "per_universe": out}


MEANINGFUL_PP = 0.10                     # fixed BEFORE any accuracy number was read: a mean-absolute-error improvement of 0.10 percentage points of the 20-session return (about 1.2% of a typical 8 pp error) counts as meaningful
FORECASTS = ("R_BASE", "R_EARN", "ZERO", "HIST_MEAN")
FORECAST_LABELS = {"R_BASE": "Model without earnings", "R_EARN": "Model with earnings", "ZERO": "Forecast of zero return", "HIST_MEAN": "Historical average (outcomes known at the date)"}


def expanding_log_mean(p, universe: str, f30, ylog, origins: list[int]):
    """cumulative sums over the origins of the matured log returns of the universe's rows, so the historical average at a forecast date uses only outcomes known at that date (origin j counts once j + H + 2 <= date index)."""
    study = SBase(p, f30, "dev", len(p.dates), universe.replace("TOP", "PIT"), ())
    sl, sn, ss = [], [], []
    for j in origins:
        idx = study.origin(j)[0]
        y = ylog[idx, j]
        y = y[np.isfinite(y)]
        sl.append(float(y.sum()))
        ss.append(float((np.exp(y) - 1.0).sum()))
        sn.append(int(len(y)))
    return np.array(origins), np.cumsum(sl), np.cumsum(ss), np.cumsum(sn)


def accuracy(universe: str, p, f30, inputs_ylog) -> dict:
    d = OUT / universe
    ylog = inputs_ylog
    man = [json.loads(l)["body"] for l in (d / "generation.ndjson").read_text().splitlines() if l.strip()]
    for r in man:
        assert hashlib.sha256((d / "gen" / r["predictions_file"]).read_bytes()).hexdigest() == r["predictions_sha256"], "prediction file changed after generation"
    probe = LR.Study(p, f30, "dev", len(p.dates))
    origins = [i for i in probe.origins if p.dates[i] >= START]
    og, cum_l, cum_s, cum_n = expanding_log_mean(p, universe, f30, ylog, origins)
    cells: dict[str, list] = {f: [] for f in FORECASTS}
    cells_matched: dict[str, list] = {f: [] for f in FORECASTS}
    common: dict[str, list] = {f: [] for f in FORECASTS}
    cf_mae: dict[str, list] = {f: [] for f in FORECASTS}
    arith_alt: list = []
    cover = []
    dates_used = []
    for r in man:
        i = r["origin_index"]
        z = np.load(d / "gen" / r["predictions_file"])
        rows = z["rows"]
        y = ylog[rows, i]
        k = int(np.searchsorted(og, i - H - 2, side="right"))              # origins j <= i - H - 2 are matured by the decision at i
        if k == 0 or cum_n[k - 1] < 1000:
            continue
        mu_log = cum_l[k - 1] / cum_n[k - 1]
        mu_simple = cum_s[k - 1] / cum_n[k - 1]
        ok = np.isfinite(y) & np.isfinite(z["pred_R_BASE"]) & np.isfinite(z["pred_R_EARN"])
        if ok.sum() < 40:
            continue
        act = (np.exp(y[ok]) - 1.0) * 100.0
        fc = {"R_BASE": (np.exp(z["pred_R_BASE"][ok]) - 1.0) * 100.0, "R_EARN": (np.exp(z["pred_R_EARN"][ok]) - 1.0) * 100.0, "ZERO": np.zeros(int(ok.sum())), "HIST_MEAN": np.full(int(ok.sum()), (np.exp(mu_log) - 1.0) * 100.0)}
        m_t = float(act.mean())
        mt = z["matched"][ok]
        for f, v in fc.items():
            e = v - act
            cells[f].append((i, float(np.abs(e).mean()), float(e.mean()), float((e ** 2).mean())))
            if mt.sum() >= MIN_MATCHED:
                em = e[mt]
                cells_matched[f].append((i, float(np.abs(em).mean()), float(em.mean()), float((em ** 2).mean())))
            c_t = float(v.mean() - m_t)                                   # error in the shared (cross-sectional average) move
            common[f].append((i, c_t ** 2, float((e ** 2).mean())))
            cf_mae[f].append(float(np.abs((v - v.mean()) - (act - m_t)).mean()))      # MAE if the date's shared move had been known exactly
        arith_alt.append((i, float(np.abs(mu_simple * 100.0 - act).mean())))
        cover.append((int(len(rows)), int(ok.sum()), int(z["matched"][ok].sum())))
        dates_used.append(i)
    if len(dates_used) < 30:
        return {"state": "NOT_EVALUABLE", "dates": len(dates_used)}
    ids = np.array([c[0] for c in cells["R_BASE"]])
    years = np.array([p.dates[i][:4] for i in ids])

    def arr(store, k):
        return np.array([c[k] for c in store])
    out: dict = {"universe": universe, "dates": len(ids), "first": p.dates[ids[0]], "last": p.dates[ids[-1]], "stocks_per_date": {"eligible_mean": float(np.mean([c[0] for c in cover])), "scored_mean": float(np.mean([c[1] for c in cover])), "with_as_filed_earnings_mean": float(np.mean([c[2] for c in cover])),
                 "coverage_of_eligible_with_outcome": float(np.mean([c[1] / c[0] for c in cover]))}, "forecasts": {}, "paired": {}, "common_move": {}, "meaningful_pp": MEANINGFUL_PP}
    for f in FORECASTS:
        a, b, c = arr(cells[f], 1), arr(cells[f], 2), arr(cells[f], 3)
        out["forecasts"][f] = {"label": FORECAST_LABELS[f], "mae_pp": float(a.mean()), "bias_pp": float(b.mean()), "rmse_pp": float(np.sqrt(c.mean())), "mae_ci95_block": [float(x) for x in INF.block_ci_mean(a, 0.95, 26, 3000)]}
        cm = arr(common[f], 1)
        tot = arr(common[f], 2)
        out["common_move"][f] = {"share_of_squared_error_from_missing_the_shared_move": float(cm.sum() / tot.sum()), "mae_pp_if_shared_move_were_known": float(np.mean(cf_mae[f])), "rmse_of_shared_move_error_pp": float(np.sqrt(cm.mean()))}
        if cells_matched[f]:
            am, bm, cmm = arr(cells_matched[f], 1), arr(cells_matched[f], 2), arr(cells_matched[f], 3)
            out["forecasts"][f]["matched_only"] = {"dates": len(am), "mae_pp": float(am.mean()), "bias_pp": float(bm.mean()), "rmse_pp": float(np.sqrt(cmm.mean()))}
    for m, base in (("R_EARN", "R_BASE"), ("R_EARN", "ZERO"), ("R_EARN", "HIST_MEAN"), ("R_BASE", "ZERO"), ("R_BASE", "HIST_MEAN"), ("HIST_MEAN", "ZERO")):
        am, ab = arr(cells[m], 1), arr(cells[base], 1)
        dd = ab - am                                                      # positive = the first forecast has the smaller error
        sm, sb = arr(cells[m], 3), arr(cells[base], 3)
        lo, hi = INF.block_ci_mean(dd, 0.95, 26, 3000)
        st = INF.conservative_stack(dd, n_boot=1500, block_len=26)
        ypos = [float(dd[years == y_].mean() > 0) for y_ in sorted(set(years))]
        out["paired"][f"{m} vs {base}"] = {"mae_improvement_pp": float(dd.mean()), "ci95_block_pp": [float(lo), float(hi)], "conservative_p": st["p_max"], "share_of_dates_better": float((dd > 0).mean()), "years_better": float(np.mean(ypos)), "effective_n": INF.effective_n(dd),
                                           "rmse_improvement_pp": float(np.sqrt(sb.mean()) - np.sqrt(sm.mean())), "meaningful": bool(lo >= MEANINGFUL_PP), "point_estimate_reaches_meaningful_margin": bool(dd.mean() >= MEANINGFUL_PP)}
    # three further descriptive cuts: by year (MAE of each forecast), and the alternative historical average of simple returns
    out["by_year_mae_pp"] = {y_: {f: float(arr(cells[f], 1)[years == y_].mean()) for f in FORECASTS} for y_ in sorted(set(years))}
    out["alt_hist_mean_arithmetic_simple_returns_mae_pp"] = float(np.mean([a[1] for a in arith_alt]))
    return out


MS_PREREG = ROOT / "docs/forecasting/preregistration-long-v21-market-plus-stock.json"
MS_LAMBDA = 10.0
MS_FORECASTS = ("ZERO", "HIST_MEAN", "HIST_MEDIAN", "R_BASE", "R_EARN", "TILT", "MS")


def market_stock(universe: str, p, f30, ylog) -> dict:
    """v21 (preregistration-long-v21-market-plus-stock.json): MS = walk-forward market-state forecast of the date's cross-sectional average return + the model's cross-sectional tilt, against the same baselines on identical stock-date pairs."""
    d = OUT / universe
    man = [json.loads(l)["body"] for l in (d / "generation.ndjson").read_text().splitlines() if l.strip()]
    for r in man:
        assert hashlib.sha256((d / "gen" / r["predictions_file"]).read_bytes()).hexdigest() == r["predictions_sha256"], "prediction file changed after generation"
    study = SBase(p, f30, "dev", len(p.dates), universe.replace("TOP", "PIT"), ())
    origins = [i for i in LR.Study(p, f30, "dev", len(p.dates)).origins if p.dates[i] >= START]
    ctx = np.stack([f30["context"][k] for k in PF.CONTEXT], axis=1)
    rets, m_by, lg_sum, lg_n = {}, {}, {}, {}
    for j in origins:
        idx = study.origin(j)[0]
        y = ylog[idx, j]
        y = y[np.isfinite(y)]
        if len(y) >= 40:
            rets[j] = (np.exp(y) - 1.0) * 100.0
            m_by[j] = float(rets[j].mean())
            lg_sum[j], lg_n[j] = float(y.sum()), int(len(y))
    ev = [r["origin_index"] for r in man]
    cells = {f: [] for f in MS_FORECASTS}
    shared_err = {"MS": [], "HIST_MEAN_MKT": []}
    fit, fit_at = None, None
    mhat_all, m_all, bench_all = [], [], []
    for n, r in enumerate(man):
        i = r["origin_index"]
        tr = [j for j in origins if j in m_by and j + H + 2 <= i and np.isfinite(ctx[j]).all()]
        if len(tr) < 100:
            continue
        if fit is None or n % REFIT_EVERY == 0:
            X = np.array([ctx[j] for j in tr])
            mu, sd = X.mean(0), X.std(0) + 1e-12
            Z = (X - mu) / sd
            yv = np.array([m_by[j] for j in tr])
            w = np.linalg.solve(Z.T @ Z + MS_LAMBDA * np.eye(3), Z.T @ (yv - yv.mean()))
            fit = (mu, sd, w, float(yv.mean()))
        mu, sd, w, ym = fit
        mhat = float(((ctx[i] - mu) / sd) @ w + ym) if np.isfinite(ctx[i]).all() else ym
        z = np.load(d / "gen" / r["predictions_file"])
        rows = z["rows"]
        y = ylog[rows, i]
        ok = np.isfinite(y) & np.isfinite(z["pred_R_BASE"]) & np.isfinite(z["pred_R_EARN"])
        if ok.sum() < 40:
            continue
        act = (np.exp(y[ok]) - 1.0) * 100.0
        k = [j for j in origins if j in m_by and j + H + 2 <= i]
        mu_log = sum(lg_sum[j] for j in k) / sum(lg_n[j] for j in k)
        hm = (np.exp(mu_log) - 1.0) * 100.0
        hmed = float(np.median(np.concatenate([rets[j] for j in k])))
        rb = (np.exp(z["pred_R_BASE"][ok]) - 1.0) * 100.0
        re_ = (np.exp(z["pred_R_EARN"][ok]) - 1.0) * 100.0
        dev = rb - rb.mean()
        fc = {"ZERO": np.zeros(len(act)), "HIST_MEAN": np.full(len(act), hm), "HIST_MEDIAN": np.full(len(act), hmed), "R_BASE": rb, "R_EARN": re_, "TILT": hm + dev, "MS": mhat + dev}
        for f, v in fc.items():
            e = v - act
            cells[f].append((i, float(np.abs(e).mean()), float(e.mean()), float((e ** 2).mean())))
        mean_act = float(act.mean())
        mhat_all.append(mhat)
        m_all.append(mean_act)
        bench_all.append(float(np.mean([m_by[j] for j in k])))
    if len(cells["MS"]) < 30:
        return {"state": "NOT_EVALUABLE"}
    ids = np.array([c[0] for c in cells["MS"]])
    years = np.array([p.dates[i][:4] for i in ids])
    A = lambda f, k: np.array([c[k] for c in cells[f]])             # noqa: E731
    out: dict = {"universe": universe, "dates": len(ids), "first": p.dates[ids[0]], "last": p.dates[ids[-1]], "forecasts": {f: {"mae_pp": float(A(f, 1).mean()), "bias_pp": float(A(f, 2).mean()), "rmse_pp": float(np.sqrt(A(f, 3).mean())), "mae_ci95_block": [float(x) for x in INF.block_ci_mean(A(f, 1), 0.95, 26, 3000)]} for f in MS_FORECASTS}, "paired": {}}
    for m, base in (("MS", "HIST_MEAN"), ("MS", "HIST_MEDIAN"), ("MS", "R_BASE"), ("MS", "R_EARN"), ("MS", "ZERO"), ("MS", "TILT"), ("TILT", "HIST_MEAN"), ("HIST_MEDIAN", "HIST_MEAN"), ("HIST_MEDIAN", "ZERO")):
        dd = A(base, 1) - A(m, 1)
        lo, hi = INF.block_ci_mean(dd, 0.95, 26, 3000)
        sd_, neff = float(dd.std(ddof=1)), INF.effective_n(dd)
        out["paired"][f"{m} vs {base}"] = {"mae_improvement_pp": float(dd.mean()), "ci95_block_pp": [float(lo), float(hi)], "share_of_dates_better": float((dd > 0).mean()), "conservative_p": INF.conservative_stack(dd, n_boot=1500, block_len=26)["p_max"], "mde_pp_80pct_one_sided_05": float((1.645 + 0.84) * sd_ / np.sqrt(max(neff, 1.0))),
                                          "rmse_improvement_pp": float(np.sqrt(A(base, 3).mean()) - np.sqrt(A(m, 3).mean())), "years_better": float(np.mean([float(dd[years == y_].mean() > 0) for y_ in sorted(set(years))]))}
    mh, ma, mb = np.array(mhat_all), np.array(m_all), np.array(bench_all)
    out["market_state_forecast"] = {"out_of_sample_r2_vs_historical_average_market_forecast": float(1 - ((mh - ma) ** 2).sum() / ((mb - ma) ** 2).sum()), "rmse_shared_move_error_pp": {"MS": float(np.sqrt(((mh - ma) ** 2).mean())), "historical_average": float(np.sqrt(((mb - ma) ** 2).mean()))}, "mean_forecast_pp": float(mh.mean()), "std_of_forecast_pp": float(mh.std()), "std_of_realised_shared_move_pp": float(ma.std())}
    return out


def ms_decide(res: dict) -> dict:
    out, ok_all, fut_all = {}, True, True
    for u, r in res.items():
        if r.get("state") == "NOT_EVALUABLE":
            return {"verdict": "NOT_EVALUABLE", "universe": u}
        pm = r["paired"]
        crit = {f"lower_bound_vs_{b}_ge_0.10pp": pm[f"MS vs {b}"]["ci95_block_pp"][0] >= MEANINGFUL_PP for b in ("HIST_MEAN", "HIST_MEDIAN", "R_BASE")}
        crit["share_of_dates_better_gt_55pct_vs_all"] = all(pm[f"MS vs {b}"]["share_of_dates_better"] > 0.55 for b in ("HIST_MEAN", "HIST_MEDIAN", "R_BASE"))
        ok_all &= all(crit.values())
        fut_all &= pm["MS vs HIST_MEAN"]["ci95_block_pp"][1] < MEANINGFUL_PP
        out[u] = {"criteria": {k: bool(v) for k, v in crit.items()}, "ms_vs_hist_mean_pp": pm["MS vs HIST_MEAN"]["mae_improvement_pp"], "ci95": pm["MS vs HIST_MEAN"]["ci95_block_pp"], "mde_pp": pm["MS vs HIST_MEAN"]["mde_pp_80pct_one_sided_05"]}
    return {"verdict": "DEVELOPMENT_SUPPORTIVE" if ok_all else ("FUTILE" if fut_all else "INCONCLUSIVE"), "per_universe": out}


def pct_of(rank: int, n: int) -> float:
    return round(100.0 * (n - rank) / (n - 1), 1) if n > 1 else 50.0


def latest_state_record(records, sym, p, i, cutoff_ok):
    """the record(s) defining the stock's as-filed state at the close of session i: latest period, consolidated preferred, latest version published by then."""
    best = None
    for r in records:
        if r["symbol"] != sym or not EA.usable(r):
            continue
        s = AN.assign_session(dt.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S"), p.dates)
        if s is None or s > i:
            continue
        key = (EA.month_index(r["period_end"]), r["basis"] == "CONSOLIDATED", r["publish"])
        if best is None or key > best[0]:
            best = (key, r, s)
    return best


def crore(x):
    return None if x is None else round(float(x) / 1e7, 2)


def example(p, f30, records, e0) -> dict:
    d = OUT / "ALL"
    man = [json.loads(l)["body"] for l in (d / "generation.ndjson").read_text().splitlines() if l.strip()]
    D = len(p.dates)
    pool = [r for r in man if r["origin_session"] >= RESTORED_START and r["origin_index"] + H <= D - 1]
    origin_rec = pool[(len(pool) - 1) // 2]                                   # the lower median of the evaluated origins of the restored window: fixed by the registered rule, no outcome read
    i = origin_rec["origin_index"]
    z = np.load(d / "gen" / origin_rec["predictions_file"])
    tick = [str(t) for t in z["tickers"]]
    kmap = {t: p.tickers.index(t) for t in tick}
    cands = []
    for t, mt in zip(tick, z["matched"]):
        if not mt:
            continue
        sym = t[:-3] if t.endswith(".NS") else t
        st = latest_state_record(records, sym, p, i, True)
        if st is None:
            continue
        if (dt.date.fromisoformat(p.dates[i]) - dt.datetime.strptime(st[1]["publish"], "%Y-%m-%d %H:%M:%S").date()).days > 120:
            continue                                                      # registered rule 2(a): the usable filing was published at or before the cutoff AND within 120 days of it
        later = []
        for r in records:
            if r["symbol"] != sym or not EA.usable(r) or EA.month_index(r["period_end"]) <= EA.month_index(st[1]["period_end"]):
                continue
            s = AN.assign_session(dt.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S"), p.dates)
            if s is not None and i < s <= i + H:
                later.append((s, r["publish"], r))
        if later:
            cands.append((sym, t, st, sorted(later, key=lambda x: (x[0], x[1]))[0]))
    cands.sort(key=lambda c: c[0])
    sym, t, st, lat = cands[len(cands) // 2]                                   # alphabetically sorted candidates, element floor(n/2): fixed by the registered rule
    k = kmap[t]
    rec, s_used = st[1], st[2]
    ylog = exec_log(p)
    y = ylog[z["rows"], i]
    row = tick.index(t)
    ok_y = np.isfinite(y)
    models_out = []
    names = {"R_BASE": "R_BASE: price + sector + delivery features, no earnings", "R_EARN": "R_EARN: the same plus eight as-filed earnings features", "R_AVAIL": "R_AVAIL: control that knows only THAT a recent filing exists (no values)", "R_SHUF": "R_SHUF: control with earnings content permuted across stocks"}
    for m in ("R_BASE", "R_EARN", "R_AVAIL", "R_SHUF"):
        pr = z[f"pred_{m}"]
        fin = np.isfinite(pr)
        rank = int(1 + (pr[fin] > pr[row]).sum())
        models_out.append({"model": m, "description": names[m], "predicted_log_return": round(float(pr[row]), 6), "predicted_simple_return_percent": round((math.exp(float(pr[row])) - 1) * 100, 3), "rank": rank, "of": int(fin.sum()), "percentile": pct_of(rank, int(fin.sum()))})
    ry = float(y[row])
    rrank = int(1 + (y[ok_y] > ry).sum())
    pb, pe = float(z["pred_R_BASE"][row]), float(z["pred_R_EARN"][row])
    ent_i, ex_i = i + 1, i + H
    out_ = {"realised_log_return": round(ry, 6), "realised_simple_return_percent": round((math.exp(ry) - 1) * 100, 3), "entry_session": p.dates[ent_i], "entry_open_adjusted": round(float(p.open[k, ent_i]), 4), "exit_session": p.dates[ex_i], "exit_close_adjusted": round(float(p.close[k, ex_i]), 4),
            "cross_sectional_rank": rrank, "of": int(ok_y.sum()), "cross_sectional_percentile": pct_of(rrank, int(ok_y.sum())), "universe_median_simple_return_percent": round((math.exp(float(np.median(y[ok_y]))) - 1) * 100, 3),
            "target": "Y_EXEC_LOG_v1: natural log of adjusted close(exit) / adjusted open(entry); entry = first session open after the origin, exit = close of the 20th session after the origin (count starts at the origin; the origin itself is session 0)"}
    # the price-only range under its own name (DIST_RISK_v1), recomputed on the stored panel at the origin
    b = RS.Built(p)
    risk_o = [j for j in LR.Study(p, f30, "shadow", D).origins if p.dates[j] >= "2012-01-01"]
    yl = DS.exec_log_returns(p.close, p.open)
    prm = RS.fit_risk(b, f30["eligible"], i, risk_o)
    zq = DS.standardised_quantiles(b, yl, f30["eligible"], prm, risk_o, i)
    qq = DS.quantiles_from(prm, zq, b, f30["eligible"], yl, i)
    rq = [float(x) for x in qq["D_RISK"][k]]
    hq = [float(x) for x in qq["B_HIST"][k]] if np.isfinite(qq["B_HIST"][k]).all() else None
    lv = ["5%", "25%", "50%", "75%", "95%"]
    pos = "below the 5% quantile" if ry < rq[0] else ("above the 95% quantile" if ry > rq[4] else "between the " + lv[max(j for j in range(5) if rq[j] <= ry)] + " and " + lv[min(j for j in range(5) if rq[j] >= ry)] + " quantiles" if any(rq[j] > ry for j in range(5)) else "at the 95% quantile")
    rng = {"model": "DIST_RISK_v1 (D_RISK): PRICE-ONLY risk-scaled range; it does not use earnings, so it is not evidence for a news-conditioned interval", "quantile_levels": lv, "log_return": [round(x, 5) for x in rq], "simple_return_percent": [round((math.exp(x) - 1) * 100, 2) for x in rq],
           "history_baseline_simple_return_percent": None if hq is None else [round((math.exp(x) - 1) * 100, 2) for x in hq], "realised_simple_return_percent": out_["realised_simple_return_percent"], "realised_position": pos, "inside_90_interval": bool(rq[0] <= ry <= rq[4])}
    # source facts and the excluded release
    def facts(r, session):
        it, yg = r["items"], dict((r.get("comp") or {}).get("yago") or {})
        ya_src = "the filer's own as-filed comparative column in the same document" if yg.get("sales") is not None or yg.get("net_profit") is not None else None
        if ya_src is None:
            ago = [x for x in records if x["symbol"] == r["symbol"] and x["basis"] == r["basis"] and EA.month_index(x["period_end"]) == EA.month_index(r["period_end"]) - 12 and EA.usable(x) and x["publish"] <= r["publish"]]
            if ago:
                a = max(ago, key=lambda x: x["publish"])
                yg = {"sales": a["items"].get("sales"), "net_profit": a["items"].get("net_profit")}
                ya_src = f"the stored filing of the same quarter one year earlier (document {a['seq']}, period ending {a['period_end']}, published {a['publish']} IST)"
        return {"document_id": r["seq"], "document_sha256": r["doc_sha256"][:16], "issuer": r["symbol"], "basis": r["basis"].lower(), "period": f"{r['period_start']} to {r['period_end']}", "published_ist": r["publish"], "publish_quality": r["publish_quality"], "assigned_session": p.dates[session],
                "revenue_crore": crore(it.get("sales")), "total_income_crore": crore(it.get("total_income")), "net_profit_crore": crore(it.get("net_profit")), "year_ago_base": {"revenue_crore": crore(yg.get("sales")), "net_profit_crore": crore(yg.get("net_profit")), "source": ya_src}, "parser": r["parser"], "units": "rupee crore (1 crore = 10 million rupees); the filing itself is in rupees"}
    feats_now = {fk: (None if not np.isfinite(e0[fk][k, i]) else round(float(e0[fk][k, i]), 4)) for fk in EA.FEATURES}
    sf = facts(rec, s_used)
    sf["features_at_cutoff"] = feats_now
    sf["feature_rules"] = "revenue growth = revenue / the filer's own as-filed year-ago comparative - 1 (clipped -100% to +500%); profit growth = (profit - year-ago profit) / |year-ago profit| (clipped +-300%; missing when the year-ago profit is zero or absent); margin = profit / top line; loss flag; accelerations are differences from the previous quarter's values"
    ls, lpub, lrec = lat
    ex = facts(lrec, ls)
    ex["why_excluded"] = f"It was published {lpub} IST, after the cutoff of the origin ({p.dates[i]}, 15:30 IST market close); it is assigned to the close of session {p.dates[ls]}, so it can first be used by the forecast made at that session's close, never by this one"
    ex["feature_value_after_release_not_used"] = {fk: (None if not np.isfinite(e0[fk][k, ls]) else round(float(e0[fk][k, ls]), 4)) for fk in EA.FEATURES}
    # source-version note: other versions of the displayed period published after the cutoff
    after = [r["publish"] for r in records if r["symbol"] == sym and r["period_end"] == rec["period_end"] and r["basis"] == rec["basis"] and r["publish"] > rec["publish"] and AN.assign_session(dt.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S"), p.dates) not in (None,) and AN.assign_session(dt.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S"), p.dates) > i]
    tl = {"decision_cutoff_ist": f"{p.dates[i]} 15:30 (market close of the origin session)", "origin_session": p.dates[i], "entry_session": p.dates[ent_i], "exit_session": p.dates[ex_i], "last_training_label_origin": origin_rec["last_train_origin_session"], "last_training_label_exit_session": p.dates[p.dates.index(origin_rec["last_train_origin_session"]) + H],
          "training_rule": "labels admitted only when their exit close was known at least one session before this origin (origin + 22 sessions); refit every 13 weekly origins; penalty chosen on the chronologically last quarter of the training origins", "training_labels_first_origin": START, "training_rows": origin_rec["train_rows"], "chosen_penalty_alpha": origin_rec["alphas"],
          "model_sha256": {m: v[:16] for m, v in origin_rec["model_sha256"].items()}, "earnings_snapshot_sha256": origin_rec["earnings_snapshot_sha256"][:16], "generation_replay_utc": origin_rec["replay_utc"],
          "outcome_read_after_predictions_persisted": True, "evaluation_block": f"{EVAL_START} to the last origin with a known exit", "news_source": "NSE integrated-filing results (as-filed XBRL), 2025-04 onward; earlier quarters from the NSE results listing"}
    return {"schema": "TR_REPLAY_EXAMPLE_V1", "label": "HISTORICAL REPLAY, made on " + dt.date.today().isoformat() + ": the origin lies in the past and its outcome was known when this replay was made. It is not a forecast issued on that date and is not part of the prospective journal.",
            "ticker": t, "issuer": sym, "origin_session": p.dates[i], "selection": {"rule": json.loads(PREREG.read_text())["example_selection_rule"]["fixed_before_any_prediction_was_viewed"], "origins_in_window": len(pool), "candidates": len(cands), "chosen_index": len(cands) // 2, "candidates_alphabetical_first_last": [cands[0][0], cands[-1][0]]},
            "timeline": tl, "source_facts": sf, "excluded_release": ex, "later_versions_of_the_displayed_filing_after_cutoff": after, "predictions": models_out, "constant_comparators": {"training_mean_log_return": round(float(z["c_mean"][0]), 6), "zero_log_return": 0.0},
            "outcome": out_, "paired_comparison": {"abs_error_log_R_BASE": round(abs(pb - ry), 6), "abs_error_log_R_EARN": round(abs(pe - ry), 6), "earnings_model_closer": bool(abs(pe - ry) < abs(pb - ry)), "difference_in_predicted_log_return": round(pe - pb, 6),
            "note": "One stock-date is an illustration, not evidence; the evidence is the aggregate over all eligible origins"}, "price_only_range": rng,
            "not_run": "the F30/F38E ensemble ranks of this stock-date were not stored by v15 (only aggregates) and were not reproduced; the v15 verdict (FUTILE) stands. No news-conditioned interval exists."}


def summary(res: dict, p) -> dict:
    keep = ("matched_origins", "first", "last", "counts", "mean_mse_rel", "mean_raw_ae", "mean_rank_ic", "paired_primary", "delay_2_sensitivity", "by_time_block", "by_subgroup_descriptive", "all_eligible_fallback", "top20", "top20_paired_m1_earn_minus_base", "net_execution_kept_panel")
    acc_file, aud_file = OUT / "accuracy.json", OUT / "audit-compact.json"
    return {"audit": json.loads(aud_file.read_text()) if aud_file.exists() else None, "accuracy": json.loads(acc_file.read_text()) if acc_file.exists() else None, "schema": "TR_REPLAY_SUMMARY_V1", "label": "HISTORICAL REPLAY (exploratory development evidence, not a forecast and not confirmation)", "grade": res["grade"], "prereg_sha256": res["prereg_sha256"], "amendment_sha256": res["amendment_sha256"], "scored_utc": res["scored_utc"], "target": res["target"],
            "question": "Do the eight as-filed earnings features improve a simple regularised model of a stock's 20-session executable log return, beyond the same model without them, a model that only knows a filing exists, and one given the same content shuffled across stocks?",
            "decision": res["decision"], "universes": {u: {k: v[k] for k in keep if k in v} for u, v in res["universes"].items()}}


def main() -> None:
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    OUT.mkdir(parents=True, exist_ok=True)
    if stage in ("generate", "all"):
        inputs = build_inputs()
        for u in UNIVERSES:
            generate(u, inputs)
        del inputs
    if stage in ("score", "all"):
        p, f30, records = None, None, json.loads(gzip.decompress((BASE / "earnings" / "records.json.gz").read_bytes()))
        p, f = _load_all()
        res = {"schema": "TR_REPLAY_V18_EARNINGS_RETURN", "prereg": PREREG.name, "prereg_sha256": json.loads(PREREG.read_text())["sha256_of_body_without_hash"], "amendment_sha256": json.loads(AMEND.read_text())["sha256_of_body_without_hash"],
               "grade": "EXPLORATORY_HISTORICAL" if not SMOKE else "MECHANICS_SMOKE_NOT_A_RESULT", "target": "Y_EXEC_LOG_v1 (natural-log return open(t+1) -> close(t+20))", "scored_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "universes": {}}
        for u in UNIVERSES:
            res["universes"][u] = score(u, p, f, records)
            log(u, {k: res["universes"][u].get(k) for k in ("matched_origins", "first", "last")}, res["universes"][u].get("paired_primary", {}).get("R_EARN vs R_BASE", {}).get("relative"))
        res["decision"] = decide(res["universes"])
        (OUT / "v18-results.json").write_text(json.dumps(res, indent=1, default=float, allow_nan=False))
        (OUT / "replay-summary.json").write_text(json.dumps(summary(res, p), indent=1, default=float, allow_nan=False))
        log("verdict", res["decision"]["verdict"])
    if stage in ("accuracy", "all"):
        inputs = build_inputs()
        p_, f30_ = inputs[0], inputs[1]
        yl = exec_log(p_)
        acc = {"schema": "TR_REPLAY_ACCURACY_V1", "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "units": "percentage points of the simple 20-session return open(t+1) -> close(t+20) (exchange-adjusted): log predictions and log outcomes are converted with exp(x) - 1 before any error is computed; errors are on the actual stock returns, before subtracting any market or cross-sectional average",
               "error_definition": "error = forecast - actual; MAE = mean over stocks within a date, then mean over dates (every date weighs the same); bias = mean signed error; RMSE = square root of the date-averaged mean squared error; the historical average uses only outcomes matured by the forecast date (origin j counts once j + 22 sessions <= the forecast date) and is converted from the mean log return like the models", "universes": {}}
        for u in UNIVERSES:
            acc["universes"][u] = accuracy(u, p_, f30_, yl)
            a_ = acc["universes"][u]
            log(u, a_.get("dates"), {f: round(a_["forecasts"][f]["mae_pp"], 3) for f in FORECASTS} if "forecasts" in a_ else a_)
        (OUT / "accuracy.json").write_text(json.dumps(acc, indent=1, default=float, allow_nan=False))
        sm = OUT / "replay-summary.json"
        if sm.exists():
            sj = json.loads(sm.read_text())
            sj["accuracy"] = acc
            sm.write_text(json.dumps(sj, indent=1, default=float, allow_nan=False))
    if stage in ("marketstock", "all"):
        inputs = build_inputs()
        yl = exec_log(inputs[0])
        ms = {"schema": "TR_V21_MARKET_PLUS_STOCK", "prereg": MS_PREREG.name, "prereg_sha256": json.loads(MS_PREREG.read_text())["sha256_of_body_without_hash"], "grade": "EXPLORATORY_HISTORICAL", "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "universes": {}}
        for u in UNIVERSES:
            ms["universes"][u] = market_stock(u, inputs[0], inputs[1], yl)
            log(u, {f: round(v["mae_pp"], 3) for f, v in ms["universes"][u]["forecasts"].items()})
        ms["decision"] = ms_decide(ms["universes"])
        (OUT / "v21-results.json").write_text(json.dumps(ms, indent=1, default=float, allow_nan=False))
        log("verdict", ms["decision"]["verdict"])
    if stage in ("example", "all"):
        p, f = _load_all()
        records = json.loads(gzip.decompress((BASE / "earnings" / "records.json.gz").read_bytes()))
        sec = {u.ticker: u.sector for u in load_universe()}
        traded, deliv = DV.load_arrays(BASE / "nse-mto", p.dates, p.tickers)
        f30 = {**f, "X": {**f["X"], **PS.compute(p, f, [sec.get(t, "Unknown") for t in p.tickers]), **DV.compute(p, traded, deliv)}}
        e0, _ = EA.compute(records, p.tickers, p.dates)
        ex = example(p, f30, records, e0)
        (OUT / "replay-example.json").write_text(json.dumps(ex, indent=1, default=float, allow_nan=False))
        log("example", ex["ticker"], ex["origin_session"], "realised", ex["outcome"]["realised_simple_return_percent"], "%")


if __name__ == "__main__":
    main()
