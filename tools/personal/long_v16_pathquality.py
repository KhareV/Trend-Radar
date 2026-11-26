#!/usr/bin/env python3
"""Path-quality tie-break inside momentum bands (docs/forecasting/preregistration-long-v16-path-quality.json). Learner-free: the same stocks, picks, fills and costs for plain 12-minus-1 momentum (C0), single-window
volatility-adjusted momentum (C1), the continuity rule (momentum bands, lower ID first), a volatility tie-break control (C3) and a random-within-band control. The band width is chosen on the 2012-2018 block; the 2019-2026
block is scored once with it. EXPLORATORY_HISTORICAL; local files only. Output: private-data/research/v16/v16-results.json. TR_V16_STRIDE>1 = mechanics smoke test (separate directory, never a result)."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np
from scipy.stats import rankdata

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.data.universe import load_universe              # noqa: E402
from app.forecast import execsim as EX                   # noqa: E402
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from long_run import BASE                                # noqa: E402
from long_v3 import START, UStudy                        # noqa: E402
from long_v12_topselect import N_PICK, pick_metrics, paired    # noqa: E402
from pit_rescore import PIT, annualised, load_panel      # noqa: E402

STRIDE = int(os.environ.get("TR_V16_STRIDE", "1"))
OUT = BASE / ("v16" if STRIDE == 1 else "v16-smoke")
PREREG = ROOT / "docs/forecasting/preregistration-long-v16-path-quality.json"
WIDTHS = (5, 10, 20)
SELECTION_END = "2019-01-01"
MIN_VALID, WINDOW_LAG, WINDOW_LEN = 185, 21, 231
BIG = 0.35
MARGIN = 0.0025
BONF = 0.05 / 4


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Formation:
    """per-origin formation-window statistics from cumulative sums (daily returns j = t-251 .. t-21)."""

    def __init__(self, close: np.ndarray):
        with np.errstate(all="ignore"):
            R = np.full(close.shape, np.nan)
            R[:, 1:] = close[:, 1:] / close[:, :-1] - 1.0
        v = np.isfinite(R)
        Z = np.where(v, R, 0.0)
        near = lambda x: (np.abs(np.abs(Z) - x) < 0.003) & v                # noqa: E731
        band = near(0.05) | near(0.10) | near(0.20)
        cs = lambda a: np.concatenate([np.zeros((a.shape[0], 1)), np.cumsum(a, axis=1)], axis=1)      # noqa: E731
        self.c = {"n": cs(v.astype(float)), "neg": cs(((Z < 0) & v).astype(float)), "pos": cs(((Z > 0) & v).astype(float)), "zero": cs(((Z == 0) & v).astype(float)), "big": cs(((np.abs(Z) > BIG) & v).astype(float)),
                  "s1": cs(Z), "s2": cs(Z * Z), "band": cs(band.astype(float))}

    def at(self, t: int) -> dict:
        a, b = t - 252 + 1, t - WINDOW_LAG                                    # return indices a..b inclusive (cumsum index shifted by one)
        g = lambda k: self.c[k][:, b + 1] - self.c[k][:, a]                    # noqa: E731
        n = g("n")
        with np.errstate(all="ignore"):
            sd = np.sqrt(np.maximum(g("s2") - g("s1") ** 2 / n, 0) / (n - 1))
            return {"n": n, "neg": g("neg") / n, "pos": g("pos") / n, "zero": g("zero") / n, "big": g("big"), "sd": sd, "band": g("band")}


def scores_for(t: int, mom: np.ndarray, F: dict, mask: np.ndarray, seed: int) -> dict[str, np.ndarray]:
    idx = np.where(mask)[0]
    out = {k: np.full(len(mom), np.nan) for k in ("C0", "C1")}
    out["C0"][idx] = mom[idx]
    out["C1"][idx] = mom[idx] / F["sd"][idx]
    pct = (rankdata(mom[idx], method="average") - 0.5) / len(idx)
    ID = np.sign(mom[idx]) * (F["neg"][idx] - F["pos"][idx])
    sd = F["sd"][idx]
    rnd = np.random.default_rng(seed + t).random(len(idx))
    for w in WIDTHS:
        band = np.minimum(np.floor(pct * 100.0 / w), 100 // w - 1)
        for name, key in (("ID", -ID * 0.9), ("VOL", -sd / sd.max() * 0.9), ("RND", rnd * 0.9)):
            v = np.full(len(mom), np.nan)
            v[idx] = 10.0 * band + key
            out[f"{name}{w}"] = v
    return out


def metrics_block(data, close, sc: dict, um: dict, origins: list[int], names) -> dict:
    return {n: pick_metrics(data, close, sc[n], um, origins) for n in names}


def mean_m1(pm: dict, origins) -> float:
    return float(np.mean([pm[i]["m1"] for i in origins if i in pm]))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    prereg = json.loads(PREREG.read_text())
    p, pn = load_panel(), load_panel("panel_neutral.npz")
    D = len(p.dates)
    f = PF.compute(p)
    z = np.load(PIT / "v1_composite.npz")
    origins0 = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D and str(i) in z.files][::STRIDE]
    log("panel", p.close.shape, "origins", len(origins0), p.dates[origins0[0]], p.dates[origins0[-1]])
    FM = Formation(p.close)
    mom = f["X"]["mom12_1"]
    data = {"kept": EX.ExecData(p.dates, p.open, p.close, p.raw_close, p.volume), "neutralised": EX.ExecData(pn.dates, pn.open, pn.close, pn.raw_close, pn.volume)}
    sec = {u.ticker: u.sector for u in load_universe()}
    sector_of = np.array([sec.get(t, "Unknown") or "Unknown" for t in p.tickers])
    sel = [i for i in origins0 if p.dates[i] < SELECTION_END]
    ev = [i for i in origins0 if p.dates[i] >= SELECTION_END]
    res: dict = {"schema": "TR_LONG_V16_PATH_QUALITY", "prereg": PREREG.name, "prereg_sha256": prereg["sha256_of_body_without_hash"], "grade": "EXPLORATORY_HISTORICAL" if STRIDE == 1 else "MECHANICS_SMOKE_NOT_A_RESULT",
                 "selection_origins": len(sel), "evaluation_origins": len(ev), "universes": {}}
    feats: dict[int, dict] = {}
    scores: dict[str, dict[str, dict[int, np.ndarray]]] = {}
    masks: dict[str, dict[int, np.ndarray]] = {}
    eligible_n: dict[str, dict[int, int]] = {}
    for uni in ("ALL", "PIT250"):
        st = UStudy(p, f, "dev", D, uni, ())
        scores[uni], masks[uni], eligible_n[uni] = {}, {}, {}
        for t in origins0:
            if t not in feats:
                feats[t] = FM.at(t)
            F = feats[t]
            good = (F["n"] >= MIN_VALID) & (F["big"] == 0) & np.isfinite(mom[:, t]) & np.isfinite(F["sd"]) & (F["sd"] > 0)
            um = st.universe_mask(t) & np.isfinite(mom[:, t])
            masks[uni][t] = um & good
            eligible_n[uni][t] = int(um.sum())
            sc = scores_for(t, mom[:, t], F, um & good, 7)
            for k, v in sc.items():
                scores[uni].setdefault(k, {})[t] = v
        log(uni, "scores built; mean share of eligible with a valid formation window", round(float(np.mean([masks[uni][t].sum() / max(1, eligible_n[uni][t]) for t in origins0])), 3))
    # ---- selection block: choose the band width ----
    sel_adv = {}
    for w in WIDTHS:
        advs = []
        for uni in ("ALL", "PIT250"):
            names = ("C0", f"ID{w}")
            pm = {n: pick_metrics(data["kept"], p.close, scores[uni][n], masks[uni], sel) for n in names}
            advs.append(mean_m1(pm[f"ID{w}"], sel) - mean_m1(pm["C0"], sel))
        sel_adv[w] = float(np.mean(advs))
    res["selection_block_average_m1_advantage_over_momentum"] = {str(w): v for w, v in sel_adv.items()}
    best = max(sel_adv, key=sel_adv.get)
    log("selection block", sel_adv, "best width", best)
    if sel_adv[best] <= 0:
        res["decision"] = {"verdict": "CLOSED", "reason": "no band width has a positive average advantage over plain momentum on the selection block; the evaluation block was not scored"}
        (OUT / "v16-results.json").write_text(json.dumps(res, indent=1, default=float))
        log("CLOSED")
        return
    W = best
    res["chosen_width"] = W
    names = ("C0", "C1", f"ID{W}", f"VOL{W}", f"RND{W}")
    for uni in ("ALL", "PIT250"):
        ur: dict = {"picks": {}, "paired": {}, "exec": {}, "diagnostics": {}}
        pm_k = metrics_block(data["kept"], p.close, scores[uni], masks[uni], ev, names)
        for pn_name, d in data.items():
            pm = pm_k if pn_name == "kept" else metrics_block(d, p.close, scores[uni], masks[uni], ev, names)
            ur["picks"][pn_name] = {n: {"origins": len(pm[n]), "mean_m1": mean_m1(pm[n], ev), "mean_p10": float(np.mean([r["p10"] for r in pm[n].values()])), "mean_p50": float(np.mean([r["p50"] for r in pm[n].values()])),
                                        "mean_turnover": float(np.mean([r["turnover"] for r in pm[n].values() if r["turnover"] is not None])), "mean_unresolved": float(np.mean([r["unresolved"] for r in pm[n].values()]))} for n in names}
        for base in ("C0", "C1", f"VOL{W}", f"RND{W}"):
            ur["paired"][f"ID{W} minus {base}"] = paired(pm_k[f"ID{W}"], pm_k[base], "m1", p.dates)
        # diagnostics: stale prices, price-band-like days, illiquidity, concentration, breadth of the picks
        for n in (f"ID{W}", "C0", "C1"):
            zero, band, advr, hhi, picked = [], [], [], [], set()
            for t, r in pm_k[n].items():
                pk = np.array(r["picks"])
                F = feats[t]
                zero.append(float(np.nanmean(F["zero"][pk])))
                band.append(float(np.nanmean(F["band"][pk])))
                adv = data["kept"].adv[:, t + 1]
                med = np.nanmedian(adv[masks[uni][t]])
                advr.append(float(np.nanmedian(adv[pk]) / med) if med > 0 else np.nan)
                sh = np.array([np.mean(sector_of[pk] == s) for s in set(sector_of[pk])])
                hhi.append(float((sh ** 2).sum()))
                picked |= set(pk.tolist())
            ur["diagnostics"][n] = {"mean_zero_return_share": float(np.mean(zero)), "mean_band_like_days": float(np.mean(band)), "median_traded_value_vs_universe": float(np.nanmean(advr)), "sector_hhi": float(np.mean(hhi)), "distinct_stocks_bought": len(picked),
                                    "mean_share_of_eligible_with_valid_window": float(np.mean([masks[uni][t].sum() / max(1, eligible_n[uni][t]) for t in ev]))}
        elig = {t: masks[uni][t] for t in ev}
        for pn_name, d in data.items():
            cfg = EX.ExecConfig(capital=2.5e6, n_names=20, spacing=5, slippage_bps_per_side=10.0, terminal_haircut=0.0, start=ev[0])
            runs = {n: EX.simulate(d, {i: scores[uni][n][i] for i in ev}, elig, cfg) for n in names}
            first = max(r["first_session"] for r in runs.values())
            end = min(int(np.where(np.isfinite(r["nav"]))[0].max()) for r in runs.values())
            summ = {n: {"annualised_net": annualised(r["nav"][first], r["nav"][end], end - first), "turnover_per_year": r["turnover_per_year"], "cost_over_capital": r["stats"]["cost_paid"] / cfg.capital} for n, r in runs.items()}
            prs = {}
            for base in ("C0", "C1"):
                ra = np.diff(runs[f"ID{W}"]["nav"][first:end + 1]) / runs[f"ID{W}"]["nav"][first:end]
                rb = np.diff(runs[base]["nav"][first:end + 1]) / runs[base]["nav"][first:end]
                dd = ra - rb
                prs[f"ID{W} minus {base}"] = {"annualised_diff": float(dd.mean() * 252), "ci95_block": [float(x * 252) for x in INF.block_ci_mean(dd, 0.95, 63, 2000)]}
            ur["exec"][pn_name] = {"summary": summ, "paired": prs, "first": p.dates[first], "last": p.dates[end]}
        res["universes"][uni] = ur
        log(uni, {n: round(v["mean_m1"] * 100, 3) for n, v in ur["picks"]["kept"].items()}, {k: round(v["annualised_net"] * 100, 1) for k, v in ur["exec"]["kept"]["summary"].items()})
        (OUT / "v16-results.json").write_text(json.dumps(res, indent=1, default=float))
    res["decision"] = decide(res, W)
    (OUT / "v16-results.json").write_text(json.dumps(res, indent=1, default=float))
    log("verdict", res["decision"]["verdict"])


def decide(res: dict, W: int) -> dict:
    ok_all, fut_all, detail = True, True, {}
    for uni, ur in res["universes"].items():
        c0, c1 = ur["paired"][f"ID{W} minus C0"], ur["paired"][f"ID{W} minus C1"]
        vol, rnd = ur["paired"][f"ID{W} minus VOL{W}"], ur["paired"][f"ID{W} minus RND{W}"]
        ex = ur["exec"]["kept"]["summary"]
        dg = ur["diagnostics"]
        crit = {"1_margin_vs_C0_and_C1": c0["mean_diff"] >= MARGIN and c1["mean_diff"] >= MARGIN,
                "2_p_and_size_gate": all(t["stack"]["p_max"] < BONF and t["gate"]["status"] == "OK" for t in (c0, c1)),
                "3_share_and_years_vs_C0": c0["share_positive"] > 0.55 and c0["years_positive"] >= 0.60,
                "4_controls": vol["mean_diff"] >= 0 and rnd["mean_diff"] >= MARGIN,
                "5_net_exec_above_both": ex[f"ID{W}"]["annualised_net"] > ex["C0"]["annualised_net"] and ex[f"ID{W}"]["annualised_net"] > ex["C1"]["annualised_net"],
                "6_no_artefact": dg[f"ID{W}"]["mean_zero_return_share"] <= 1.25 * dg["C0"]["mean_zero_return_share"] and dg[f"ID{W}"]["mean_band_like_days"] <= 1.25 * max(dg["C0"]["mean_band_like_days"], 1e-9)}
        ok_all &= all(crit.values())
        fut_all &= c0["futility_upper95"] < MARGIN
        detail[uni] = {"criteria": {k: bool(v) for k, v in crit.items()}, "mean_diff_vs_C0": c0["mean_diff"], "p_vs_C0": c0["stack"]["p_max"], "mean_diff_vs_C1": c1["mean_diff"], "futility_upper95_vs_C0": c0["futility_upper95"]}
    return {"verdict": "DEVELOPMENT_SUPPORTIVE" if ok_all else ("FUTILE" if fut_all else "INCONCLUSIVE"), "per_universe": detail}


if __name__ == "__main__":
    main()
