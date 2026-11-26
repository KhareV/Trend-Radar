#!/usr/bin/env python3
"""Interval-score decomposition of the v13 return-range models (docs/forecasting/preregistration-long-v17-interval-decomposition.json). The v13 models are RE-DERIVED with the identical code and settings (per-observation
quantiles were not saved), checked against the saved v13 aggregates first, then decomposed: weighted interval score (width, lower-miss and upper-miss penalties), miss rates and coverage by forecast year, trailing-volatility
tercile, liquidity tercile and a calendar results-season flag. DIAGNOSTIC; changes no rule and signs nothing off. EXPLORATORY_HISTORICAL; local files only. Output: private-data/research/v17/v17-results.json.
TR_V17_STRIDE>1 = mechanics smoke test (separate directory, never a result)."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from app.forecast import riskshadow as RS                # noqa: E402
from long_run import BASE                                # noqa: E402
from long_v3 import START, UStudy                        # noqa: E402
from long_v13_distribution import H, HIST_MIN, HIST_SPAN, HIST_STEP, MODELS, QS, REFIT, exec_log_returns    # noqa: E402
from pit_rescore import PIT, load_panel                  # noqa: E402

STRIDE = int(os.environ.get("TR_V17_STRIDE", "1"))
OUT = BASE / ("v17" if STRIDE == 1 else "v17-smoke")
PREREG = ROOT / "docs/forecasting/preregistration-long-v17-interval-decomposition.json"
V13 = BASE / "v13/v13-results.json"
MIN_CELL = 15
SEASONS = ((1, 15, 2, 14), (4, 15, 5, 14), (7, 15, 8, 14), (10, 15, 11, 14))
KEYS = ("wis90", "w90", "lo90", "up90", "missL", "missU", "wis50", "pin", "cov90", "cov50")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def in_season(entry: str, exit_: str) -> bool:
    a, b = dt.date.fromisoformat(entry), dt.date.fromisoformat(exit_)
    for y in {a.year, b.year}:
        for m1, d1, m2, d2 in SEASONS:
            if dt.date(y, m1, d1) <= b and a <= dt.date(y, m2, d2):
                return True
    return False


def cell(y: np.ndarray, Q: np.ndarray) -> dict:
    l, u = Q[:, 0], Q[:, 4]
    l5, u5 = Q[:, 1], Q[:, 3]
    pb = np.maximum(QS * (y[:, None] - Q), (QS - 1.0) * (y[:, None] - Q)).mean(1)
    lo, up = 20.0 * np.maximum(l - y, 0), 20.0 * np.maximum(y - u, 0)
    return {"wis90": float((u - l + lo + up).mean()), "w90": float((u - l).mean()), "lo90": float(lo.mean()), "up90": float(up.mean()), "missL": float((y < l).mean()), "missU": float((y > u).mean()),
            "wis50": float((u5 - l5 + 4.0 * np.maximum(l5 - y, 0) + 4.0 * np.maximum(y - u5, 0)).mean()), "pin": float(pb.mean()), "cov90": float(((y >= l) & (y <= u)).mean()), "cov50": float(((y >= l5) & (y <= u5)).mean()), "n": int(len(y))}


def terciles(v: np.ndarray) -> np.ndarray:
    out = np.full(len(v), -1)
    ok = np.isfinite(v)
    if ok.sum() >= 3 * MIN_CELL:
        c = np.quantile(v[ok], [1 / 3, 2 / 3])
        out[ok] = np.digitize(v[ok], c)
    return out


def derive(p, f, b, ylog, origins, uni: str) -> dict[int, dict]:
    D = len(p.dates)
    st = UStudy(p, f, "dev", D, uni, ())
    N = len(p.tickers)
    elig = np.zeros((N, D), dtype=bool)
    um = {}
    for i in origins:
        um[i] = st.universe_mask(i)
        elig[:, i] = um[i]
    ltv = f["X"]["log_traded_value"]
    per: dict[int, dict] = {}
    refit_at, params, zq = None, None, None
    for i in origins:
        if refit_at is None or i - refit_at >= REFIT:
            try:
                params = RS.fit_risk(b, elig, i, origins)
            except ValueError:
                continue
            refit_at = i
            zr, ze, yy = [], [], []
            for j in RS.train_origins(origins, i):
                m = elig[:, j] & b.x_ok[:, j] & b.clean[:, j] & np.isfinite(ylog[:, j])
                if not m.any():
                    continue
                fc = RS.predict_risk(params, b, elig, j)
                vr, ve = fc["RIDGE_RISK"][m], fc["EWMA"][m]
                good = np.isfinite(vr) & np.isfinite(ve) & (vr > 0) & (ve > 0)
                y = ylog[m, j][good]
                zr.append(y / np.sqrt(H * vr[good]))
                ze.append(y / np.sqrt(H * ve[good]))
                yy.append(y)
            zr, ze, yy = np.concatenate(zr), np.concatenate(ze), np.concatenate(yy)
            zq = {"r": np.quantile(zr, QS), "e": np.quantile(ze, QS), "pool": np.quantile(yy, QS)}
        if params is None:
            continue
        fc = RS.predict_risk(params, b, elig, i)
        y = ylog[:, i]
        hc = np.arange(max(0, i - 22 - HIST_SPAN), i - 22 + 1)[::-1][::HIST_STEP]
        hist = ylog[:, hc]
        nh = np.isfinite(hist).sum(1)
        base = um[i] & np.isfinite(y) & b.x_ok[:, i] & np.isfinite(fc["RIDGE_RISK"]) & np.isfinite(fc["EWMA"]) & (fc["RIDGE_RISK"] > 0) & (fc["EWMA"] > 0) & (nh >= HIST_MIN)
        idx = np.where(base & b.clean[:, i])[0]                                    # the registered 'clean' variant, the v13 primary
        if len(idx) < 100:
            continue
        Q = {"D_RISK": np.sqrt(H * fc["RIDGE_RISK"][idx])[:, None] * zq["r"][None, :], "D_EWMA": np.sqrt(H * fc["EWMA"][idx])[:, None] * zq["e"][None, :],
             "B_POOL": np.tile(zq["pool"], (len(idx), 1)), "B_HIST": np.nanquantile(hist[idx], QS, axis=1).T}
        per[i] = {"y": y[idx], "Q": Q, "vol": terciles(np.sqrt(H * fc["EWMA"][idx])), "liq": terciles(ltv[idx, i]), "season": in_season(p.dates[i + 1], p.dates[i + H]), "year": p.dates[i][:4]}
    return per


def cohort_tables(per: dict[int, dict], origins: list[int]) -> dict:
    """cell[model][cohort-name][origin] -> metrics; cohorts ALL, year:Y, vol:T, liq:T, season:in/out."""
    tab: dict = {m: {} for m in MODELS}
    for i in origins:
        r = per.get(i)
        if r is None:
            continue
        masks = {"ALL": np.ones(len(r["y"]), bool), f"year:{r['year']}": np.ones(len(r["y"]), bool), f"season:{'in' if r['season'] else 'out'}": np.ones(len(r["y"]), bool)}
        for k in range(3):
            masks[f"vol:T{k + 1}"] = r["vol"] == k
            masks[f"liq:T{k + 1}"] = r["liq"] == k
        for name, mk in masks.items():
            if mk.sum() < MIN_CELL:
                continue
            for m in MODELS:
                tab[m].setdefault(name, {})[i] = cell(r["y"][mk], r["Q"][m][mk])
    return tab


def vec(tab: dict, m: str, name: str, key: str, ois: list[int]) -> np.ndarray:
    return np.array([tab[m].get(name, {}).get(i, {}).get(key, np.nan) for i in ois])


def summarise(tab: dict, ois: list[int]) -> dict:
    out: dict = {}
    names = sorted({n for m in MODELS for n in tab[m]})
    for n in names:
        out[n] = {"origins": int(sum(1 for i in ois if i in tab["D_RISK"].get(n, {}))), "models": {m: {k: float(np.nanmean(vec(tab, m, n, k, ois))) for k in KEYS} for m in MODELS}}
        pairs = {}
        for a, b_ in (("D_RISK", "B_HIST"), ("D_RISK", "D_EWMA"), ("D_RISK", "B_POOL")):
            for key in ("pin", "wis90"):
                d = vec(tab, b_, n, key, ois) - vec(tab, a, n, key, ois)           # positive = D_RISK better
                d = d[np.isfinite(d)]
                if len(d) >= 20:
                    ci = INF.block_ci_mean(d, 0.95, 26, 1500)
                    pairs[f"{a} better than {b_} in {key}"] = {"mean_diff": float(d.mean()), "relative": float(d.mean() / np.nanmean(vec(tab, b_, n, key, ois))), "ci95_block": [float(ci[0]), float(ci[1])], "share_positive": float((d > 0).mean()), "n": len(d)}
        out[n]["paired"] = pairs
    return out


def matched_width(per: dict[int, dict]) -> dict:
    """descriptive: inflate B_HIST's central-90 half-widths about its median by one factor so its pooled coverage equals D_RISK's; and the reverse. Fitted on the evaluated data: NOT a claim."""
    ys = np.concatenate([r["y"] for r in per.values()])
    Q = {m: np.concatenate([r["Q"][m] for r in per.values()]) for m in ("D_RISK", "B_HIST")}
    w = np.concatenate([np.full(len(r["y"]), 1.0) for r in per.values()])

    def cov(q, k):
        mid = q[:, 2]
        return float(((ys >= mid + k * (q[:, 0] - mid)) & (ys <= mid + k * (q[:, 4] - mid))).mean())

    def fit(q, target):
        lo, hi = 0.3, 3.0
        for _ in range(60):
            m = 0.5 * (lo + hi)
            lo, hi = (m, hi) if cov(q, m) < target else (lo, m)
        return 0.5 * (lo + hi)

    cr, ch = cov(Q["D_RISK"], 1.0), cov(Q["B_HIST"], 1.0)
    k_h = fit(Q["B_HIST"], cr)
    k_r = fit(Q["D_RISK"], ch)
    wid = lambda q, k: float(np.mean(k * (q[:, 4] - q[:, 0])))     # noqa: E731
    return {"pooled_cov90_observation_weighted": {"D_RISK": cr, "B_HIST": ch}, "B_HIST_inflation_factor_to_match_D_RISK_coverage": k_h, "width90": {"D_RISK": wid(Q["D_RISK"], 1.0), "B_HIST": wid(Q["B_HIST"], 1.0), "B_HIST_inflated_to_D_RISK_coverage": wid(Q["B_HIST"], k_h),
            "D_RISK_deflated_to_B_HIST_coverage": wid(Q["D_RISK"], k_r)}, "D_RISK_deflation_factor_to_match_B_HIST_coverage": k_r, "observations": int(len(ys))}


def check_v13(tab: dict, ois: list[int], uni: str) -> dict:
    v13 = json.loads(V13.read_text())["universes"][uni]["clean"]["models"]
    diffs, bad = {}, []
    n_w = np.array([tab["B_HIST"]["ALL"][i]["n"] for i in ois], dtype=float)
    for m in MODELS:
        mine = {"mean_pinball": float(np.mean(vec(tab, m, "ALL", "pin", ois))), "mean_width90": float(np.mean(vec(tab, m, "ALL", "w90", ois))),
                "pooled_cov90": float(np.average(vec(tab, m, "ALL", "cov90", ois), weights=n_w)), "pooled_cov50": float(np.average(vec(tab, m, "ALL", "cov50", ois), weights=n_w))}
        for k, v in mine.items():
            rel = abs(v - v13[m][k]) / abs(v13[m][k])
            diffs[f"{m}.{k}"] = rel
            if rel > 1e-9:
                bad.append(f"{m}.{k}: {v} vs saved {v13[m][k]}")
    return {"max_relative_difference": max(diffs.values()), "ok": not bad, "mismatches": bad[:8]}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    prereg = json.loads(PREREG.read_text())
    p = load_panel()
    D = len(p.dates)
    f = PF.compute(p)
    z = np.load(PIT / "v1_composite.npz")
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D and str(i) in z.files][::STRIDE]
    log("panel", p.close.shape, "origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]])
    b = RS.Built(p)
    ylog = exec_log_returns(p)
    res = {"schema": "TR_LONG_V17_INTERVAL_DECOMPOSITION", "prereg": PREREG.name, "prereg_sha256": prereg["sha256_of_body_without_hash"], "grade": "EXPLORATORY_HISTORICAL" if STRIDE == 1 else "MECHANICS_SMOKE_NOT_A_RESULT", "universes": {}}
    for uni in ("ALL", "PIT250"):
        t0 = time.time()
        per = derive(p, f, b, ylog, origins, uni)
        ois = sorted(per)
        log(uni, "re-derived", len(ois), "origins in", round(time.time() - t0), "s")
        tab = cohort_tables(per, ois)
        chk = check_v13(tab, ois, uni) if STRIDE == 1 else {"ok": None, "note": "smoke run: v13 aggregates are full-sample, not comparable"}
        log(uni, "check against saved v13:", chk)
        if STRIDE == 1 and not chk["ok"]:
            res["universes"][uni] = {"STOPPED": "the re-derivation does not reproduce the saved v13 aggregates", "check": chk}
            (OUT / "v17-results.json").write_text(json.dumps(res, indent=1, default=float))
            raise SystemExit(f"v17 stopped: {chk}")
        half = len(ois) // 2
        res["universes"][uni] = {"origins": len(ois), "check_against_v13": chk, "full": summarise(tab, ois), "first_half": summarise(tab, ois[:half]), "second_half": summarise(tab, ois[half:]), "matched_width": matched_width(per)}
        (OUT / "v17-results.json").write_text(json.dumps(res, indent=1, default=float))
    log("done")


if __name__ == "__main__":
    main()
