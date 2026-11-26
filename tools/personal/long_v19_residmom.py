#!/usr/bin/env python3
"""Residual (market-neutral) momentum versus raw and volatility-adjusted momentum (docs/forecasting/preregistration-long-v19-residual-momentum.json). Learner-free; the same stocks, picks, fills and costs for every method; nothing is tuned.
RESID = sum of daily regression residuals (stock on bench500, 756-session OLS with intercept) over the 12-1 formation window, divided by the residual standard deviation. EXPLORATORY_HISTORICAL; local files only.
Output: private-data/research/v19/v19-results.json. TR_V19_STRIDE>1 = mechanics smoke test (own directory, never a result)."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import execsim as EX                   # noqa: E402
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from long_run import BASE                                # noqa: E402
from long_v3 import START, UStudy                        # noqa: E402
from long_v12_topselect import pick_metrics, paired      # noqa: E402
from long_v16_pathquality import Formation               # noqa: E402
from pit_rescore import PIT, annualised, load_panel      # noqa: E402

STRIDE = int(os.environ.get("TR_V19_STRIDE", "1"))
OUT = BASE / ("v19" if STRIDE == 1 else "v19-smoke")
PREREG = ROOT / "docs/forecasting/preregistration-long-v19-residual-momentum.json"
EST, FORM_LAG, FORM_LEN = 756, 21, 231
MIN_EST, MIN_FORM = 600, 185
MARGIN, BONF = 0.0025, 0.05 / 4


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Resid:
    """cumulative sums of the pair-valid daily returns of every stock against the market, for O(1) window regressions."""

    def __init__(self, close: np.ndarray, mkt: np.ndarray):
        with np.errstate(all="ignore"):
            R = np.full(close.shape, np.nan)
            R[:, 1:] = close[:, 1:] / close[:, :-1] - 1.0
            M = np.full(len(mkt), np.nan)
            M[1:] = mkt[1:] / mkt[:-1] - 1.0
        v = np.isfinite(R) & np.isfinite(M)[None, :]
        r, m = np.where(v, R, 0.0), np.where(v, M[None, :], 0.0)
        cs = lambda a: np.concatenate([np.zeros((a.shape[0], 1)), np.cumsum(a, axis=1)], axis=1)      # noqa: E731
        self.c = {"n": cs(v.astype(float)), "x": cs(m), "y": cs(r), "xy": cs(m * r), "xx": cs(m * m), "yy": cs(r * r)}
        self.M = np.where(np.isfinite(M), M, 0.0)

    def win(self, k: str, a: int, b: int) -> np.ndarray:
        return self.c[k][:, b + 1] - self.c[k][:, a]

    def at(self, t: int) -> dict:
        a, b = t - EST + 1, t
        n = self.win("n", a, b)
        Sx, Sy, Sxy, Sxx, Syy = (self.win(k, a, b) for k in ("x", "y", "xy", "xx", "yy"))
        with np.errstate(all="ignore"):
            beta = (n * Sxy - Sx * Sy) / (n * Sxx - Sx ** 2)
            alpha = (Sy - beta * Sx) / n
            sse = Syy - alpha * Sy - beta * Sxy
            sd_e = np.sqrt(np.maximum(sse, 0) / (n - 2))
        fa, fb = t - FORM_LAG - FORM_LEN + 1, t - FORM_LAG
        nf, Sxf, Syf = self.win("n", fa, fb), self.win("x", fa, fb), self.win("y", fa, fb)
        resid = Syf - alpha * nf - beta * Sxf
        with np.errstate(all="ignore"):
            explained = beta * Sxf
        return {"n_est": n, "n_form": nf, "beta": beta, "resid_raw": resid, "resid": resid / sd_e, "explained_share": explained / Syf, "sd_form": None}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    prereg = json.loads(PREREG.read_text())
    p, pn = load_panel(), load_panel("panel_neutral.npz")
    D = len(p.dates)
    f = PF.compute(p)
    z = np.load(PIT / "v1_composite.npz")
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D and str(i) in z.files][::STRIDE]
    log("panel", p.close.shape, "origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]])
    FM, RS_ = Formation(p.close), Resid(p.close, p.bench500)
    mom = f["X"]["mom12_1"]
    data = {"kept": EX.ExecData(p.dates, p.open, p.close, p.raw_close, p.volume), "neutralised": EX.ExecData(pn.dates, pn.open, pn.close, pn.raw_close, pn.volume)}
    names = ("C0", "C1", "RESID", "RESID_RAW")
    res: dict = {"schema": "TR_LONG_V19_RESIDUAL_MOMENTUM", "prereg": PREREG.name, "prereg_sha256": prereg["sha256_of_body_without_hash"], "grade": "EXPLORATORY_HISTORICAL" if STRIDE == 1 else "MECHANICS_SMOKE_NOT_A_RESULT", "origins": len(origins), "universes": {}}
    feats, rfe = {}, {}
    for t in origins:
        feats[t], rfe[t] = FM.at(t), RS_.at(t)
    for uni in ("ALL", "PIT250"):
        st = UStudy(p, f, "dev", D, uni, ())
        scores = {n: {} for n in names}
        masks, nel = {}, {}
        for t in origins:
            F, Rr = feats[t], rfe[t]
            good = (F["n"] >= MIN_FORM) & (F["big"] == 0) & np.isfinite(mom[:, t]) & np.isfinite(F["sd"]) & (F["sd"] > 0) & (Rr["n_est"] >= MIN_EST) & (Rr["n_form"] >= MIN_FORM) & np.isfinite(Rr["resid"])
            um = st.universe_mask(t) & np.isfinite(mom[:, t])
            masks[t], nel[t] = um & good, int(um.sum())
            for n, v in (("C0", mom[:, t]), ("C1", mom[:, t] / F["sd"]), ("RESID", Rr["resid"]), ("RESID_RAW", Rr["resid_raw"])):
                scores[n][t] = np.where(masks[t], v, np.nan)
        cover = float(np.mean([masks[t].sum() / max(1, nel[t]) for t in origins]))
        log(uni, "scores built; mean share of eligible with a valid score", round(cover, 3))
        ur: dict = {"valid_share": cover, "picks": {}, "paired": {}, "exec": {}, "diagnostics": {}}
        pm = {n: pick_metrics(data["kept"], p.close, scores[n], masks, origins) for n in names}
        pmn = {n: pick_metrics(data["neutralised"], p.close, scores[n], masks, origins) for n in names}
        for tag, blk in (("kept", pm), ("neutralised", pmn)):
            ur["picks"][tag] = {n: {"origins": len(blk[n]), "mean_m1": float(np.mean([r["m1"] for r in blk[n].values()])), "mean_p10": float(np.mean([r["p10"] for r in blk[n].values()])), "mean_p50": float(np.mean([r["p50"] for r in blk[n].values()])),
                                   "mean_turnover": float(np.mean([r["turnover"] for r in blk[n].values() if r["turnover"] is not None]))} for n in names}
        for base in ("C0", "C1", "RESID_RAW"):
            ur["paired"][f"RESID minus {base}"] = paired(pm["RESID"], pm[base], "m1", p.dates)
        ur["paired"]["RESID minus C0 (neutralised panel)"] = paired(pmn["RESID"], pmn["C0"], "m1", p.dates)
        for lo, hi, tag in (("2012", "2018", "2012-2018"), ("2019", "2026", "2019-2026")):
            ids = [i for i in pm["RESID"] if lo <= p.dates[i][:4] <= hi and i in pm["C0"]]
            dd = np.array([pm["RESID"][i]["m1"] - pm["C0"][i]["m1"] for i in ids])
            ur["paired"][f"RESID minus C0, {tag} (descriptive)"] = {"n": len(dd), "mean_diff": float(dd.mean()), "ci95_block": [float(x) for x in INF.block_ci_mean(dd, 0.95, 26, 2000)]}
        for n in ("C0", "C1", "RESID"):                      # market-exposure diagnostic of the picks
            bt, ex_, ub = [], [], []
            for t, r in pm[n].items():
                pk = np.array(r["picks"])
                Rr = rfe[t]
                bt.append(float(np.nanmean(Rr["beta"][pk])))
                ex_.append(float(np.nanmedian(Rr["explained_share"][pk])))
                ub.append(float(np.nanmean(Rr["beta"][masks[t]])))
            ur["diagnostics"][n] = {"mean_beta_of_picks": float(np.mean(bt)), "mean_beta_of_valid_universe": float(np.mean(ub)), "median_share_of_formation_return_explained_by_market": float(np.nanmedian(ex_))}
        elig = masks
        for tag, d in data.items():
            cfg = EX.ExecConfig(capital=2.5e6, n_names=20, spacing=5, slippage_bps_per_side=10.0, terminal_haircut=0.0, start=origins[0])
            runs = {n: EX.simulate(d, {i: scores[n][i] for i in origins}, elig, cfg) for n in ("C0", "C1", "RESID")}
            first = max(r["first_session"] for r in runs.values())
            end = min(int(np.where(np.isfinite(r["nav"]))[0].max()) for r in runs.values())
            summ = {n: {"annualised_net": annualised(r["nav"][first], r["nav"][end], end - first), "turnover_per_year": r["turnover_per_year"]} for n, r in runs.items()}
            prs = {}
            for base in ("C0", "C1"):
                ra, rb = (np.diff(runs[x]["nav"][first:end + 1]) / runs[x]["nav"][first:end] for x in ("RESID", base))
                prs[f"RESID minus {base}"] = {"annualised_diff": float((ra - rb).mean() * 252), "ci95_block": [float(x * 252) for x in INF.block_ci_mean(ra - rb, 0.95, 63, 2000)]}
            ur["exec"][tag] = {"summary": summ, "paired": prs}
        res["universes"][uni] = ur
        log(uni, {n: round(v["mean_m1"] * 100, 2) for n, v in ur["picks"]["kept"].items()}, {k: round(v["annualised_net"] * 100, 1) for k, v in ur["exec"]["kept"]["summary"].items()})
        (OUT / "v19-results.json").write_text(json.dumps(res, indent=1, default=float))
    res["decision"] = decide(res)
    (OUT / "v19-results.json").write_text(json.dumps(res, indent=1, default=float))
    log("verdict", res["decision"]["verdict"])


def decide(res: dict) -> dict:
    ok_all, fut_all, detail = True, True, {}
    for uni, ur in res["universes"].items():
        c0, c1 = ur["paired"]["RESID minus C0"], ur["paired"]["RESID minus C1"]
        k, nn = ur["exec"]["kept"]["summary"], ur["exec"]["neutralised"]["summary"]
        crit = {"1_margin_vs_C0_and_C1": c0["mean_diff"] >= MARGIN and c1["mean_diff"] >= MARGIN,
                "2_p_and_size_gate": all(t["stack"]["p_max"] < BONF and t["gate"]["status"] == "OK" for t in (c0, c1)),
                "3_share_and_years_vs_C0": c0["share_positive"] > 0.55 and c0["years_positive"] >= 0.60,
                "4_net_exec_kept_above_both": k["RESID"]["annualised_net"] > max(k["C0"]["annualised_net"], k["C1"]["annualised_net"]),
                "5_net_exec_neutralised_above_both": nn["RESID"]["annualised_net"] > max(nn["C0"]["annualised_net"], nn["C1"]["annualised_net"])}
        ok_all &= all(crit.values())
        fut_all &= c0["futility_upper95"] < MARGIN
        detail[uni] = {"criteria": {a: bool(b) for a, b in crit.items()}, "mean_diff_vs_C0": c0["mean_diff"], "p_vs_C0": c0["stack"]["p_max"], "mean_diff_vs_C1": c1["mean_diff"], "p_vs_C1": c1["stack"]["p_max"], "futility_upper95_vs_C0": c0["futility_upper95"], "mde_vs_C0": c0["mde_80pct_power_one_sided_05"]}
    return {"verdict": "DEVELOPMENT_SUPPORTIVE" if ok_all else ("FUTILE" if fut_all else "INCONCLUSIVE"), "per_universe": detail}


if __name__ == "__main__":
    main()
