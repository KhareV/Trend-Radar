#!/usr/bin/env python3
"""Capital / cost / concentration sensitivity and a decile diagnostic for the executable evaluation of pit_rescore.py. Same frozen scores (nothing retuned), same simulator (backend/app/forecast/execsim.py), same two
panel variants. Purpose: explain why a higher rank IC did not give a better top-20 net return and show how much of the executable result is the cost structure at small capital. EXPLORATORY_HISTORICAL; local files only.
Output: private-data/research/pit/pit-sensitivity.json."""
from __future__ import annotations

import dataclasses
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import execsim as EX                   # noqa: E402
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from long_run import BASE, ensemble_scores, model_specs  # noqa: E402
from long_v3 import FAMILIES, START, UStudy              # noqa: E402
from pit_rescore import PIT, annualised, load_panel      # noqa: E402

# (label, capital, n_names, origin stride k (spacing = 5k sessions), slippage bps per side)
GRID = [("base_5L_20n_w5_10bp", 5e5, 20, 1, 10.0), ("cap_25L", 25e5, 20, 1, 10.0), ("cap_1cr", 1e7, 20, 1, 10.0),
        ("25L_10names", 25e5, 10, 1, 10.0), ("25L_40names", 25e5, 40, 1, 10.0),
        ("25L_spacing10", 25e5, 20, 2, 10.0), ("25L_spacing20", 25e5, 20, 4, 10.0),
        ("25L_slip5", 25e5, 20, 1, 5.0), ("25L_slip25", 25e5, 20, 1, 25.0), ("25L_slip0", 25e5, 20, 1, 0.0)]
RANDOM_SEEDS = 6


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def deciles(data: EX.ExecData, scores: dict, um: dict, origins: list[int]) -> dict:
    """mean realised executable 20-session return (open t+1 -> close t+20, exchange-adjusted) by score bucket, plus the liquidity of the top-20, averaged over origins; equal weight, no costs."""
    D = len(data.dates)
    buckets = {f"D{k}": [] for k in range(1, 11)}
    top20, adv_top, adv_all, bot_third = [], [], [], []
    for t in origins:
        if t + 20 >= D or t not in scores:
            continue
        sc = scores[t]
        with np.errstate(all="ignore"):
            ret = data.close_adj[:, t + 20] / data.open_adj[:, t + 1] - 1.0
        adv = data.adv[:, t + 1]
        ok = np.where(um[t] & np.isfinite(sc) & np.isfinite(ret) & np.isfinite(adv) & (adv > 0))[0]
        if len(ok) < 100:
            continue
        order = ok[np.argsort(-sc[ok], kind="mergesort")]
        for k, part in enumerate(np.array_split(order, 10), 1):
            buckets[f"D{k}"].append(float(np.mean(ret[part])))
        top20.append(float(np.mean(ret[order[:20]])))
        adv_top.append(float(np.median(adv[order[:20]])))
        adv_all.append(float(np.median(adv[ok])))
        thr = np.quantile(adv[ok], 1 / 3)
        bot_third.append(float(np.mean(adv[order[:20]] <= thr)))
    return {"mean_return_by_decile_D1_best": {k: (float(np.mean(v)) if v else None) for k, v in buckets.items()}, "top20_mean_return": float(np.mean(top20)), "median_adv_top20": float(np.median(adv_top)), "median_adv_universe": float(np.median(adv_all)),
            "share_of_top20_in_lowest_liquidity_third": float(np.mean(bot_third)), "origins": len(top20)}


def main() -> None:
    fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
    p = load_panel()
    pn = load_panel("panel_neutral.npz")
    D = len(p.dates)
    f = PF.compute(p)
    origins0 = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D]
    z = np.load(PIT / "v1_composite.npz")
    v1 = {int(k): z[k] for k in z.files}
    origins = [i for i in origins0 if i in v1]
    specs = {**model_specs(None), **{fam: {"kind": fam, "setting": fr["chosen"][fam]["setting"]} for fam in FAMILIES}, "V1": {"kind": "V1"}}
    liq = pd.DataFrame((p.raw_close * p.volume).T).rolling(60, min_periods=40).median().to_numpy().T
    datas = {"keeps_unresolved_big_moves": EX.ExecData(p.dates, p.open, p.close, p.raw_close, p.volume), "neutralises_moves_over_35pct": EX.ExecData(pn.dates, pn.open, pn.close, pn.raw_close, pn.volume)}
    out: dict = {"schema": "TR_PIT_SENSITIVITY_V1", "grade": "EXPLORATORY_HISTORICAL", "grid": {g[0]: {"capital": g[1], "n_names": g[2], "origin_stride": g[3], "slippage_bps_per_side": g[4]} for g in GRID}, "universes": {}}
    for uni in ("ALL", "PIT250"):
        st = UStudy(p, f, "dev", D, uni, ())
        sc = st.scores(specs, 20, origins, v1)
        sc.update(ensemble_scores(sc, fr["ensemble_members"], origins))
        um = {i: st.universe_mask(i) & np.isfinite(v1[i]) for i in origins}
        cand = {"V1": {i: np.where(um[i], v1[i], np.nan) for i in origins}, "ENSEMBLE": {i: sc[("ENSEMBLE", i)] for i in origins if ("ENSEMBLE", i) in sc},
                "MOM12_1": {i: sc[("MOM12_1", i)] for i in origins if ("MOM12_1", i) in sc}, "LIQUIDITY": {i: np.where(um[i], liq[:, i], np.nan) for i in origins}}
        res: dict = {"deciles": {}, "grid": {}}
        for vname, data in datas.items():
            res["deciles"][vname] = {k: deciles(data, s, um, origins) for k, s in cand.items()}
            log(uni, vname, "deciles", {k: round(v["top20_mean_return"], 4) for k, v in res["deciles"][vname].items()})
        rng = np.random.default_rng(7)
        for label, capital, n_names, stride, slip in GRID:
            og = origins[::stride]
            elig = {i: um[i] for i in og}
            for vname, data in datas.items():
                cfg = EX.ExecConfig(capital=capital, n_names=n_names, spacing=5 * stride, slippage_bps_per_side=slip, terminal_haircut=0.0, start=og[0])
                runs = {k: EX.simulate(data, {i: s[i] for i in og if i in s}, elig, cfg) for k, s in cand.items()}
                rnd = []
                for _ in range(RANDOM_SEEDS):
                    rs = {i: np.where(um[i], rng.random(len(p.tickers)), np.nan) for i in og}
                    rnd.append(EX.simulate(data, rs, elig, cfg))
                first = max(r["first_session"] for r in runs.values())
                end = min(int(np.where(np.isfinite(r["nav"]))[0].max()) for r in runs.values())
                summ = {}
                for k, r in runs.items():
                    nv = r["nav"][first:end + 1]
                    summ[k] = {"annualised_net": annualised(nv[0], nv[-1], len(nv) - 1), "cost_paid_over_capital": r["stats"]["cost_paid"] / capital, "turnover_per_year": r["turnover_per_year"], "unfilled": r["stats"]["unfilled"],
                               "mean_cash_share": r["stats"]["mean_cash_share"], "holding": r["stats"]["holding_sessions"]}
                navs = np.mean([x["nav"][first:end + 1] for x in rnd], axis=0)
                summ["RANDOM_MEAN"] = {"annualised_net": annualised(navs[0], navs[-1], len(navs) - 1)}
                rb = np.mean([np.diff(x["nav"][first:end + 1]) / x["nav"][first:end] for x in rnd], axis=0)
                pairs = {}
                for k in ("V1", "ENSEMBLE", "MOM12_1"):
                    ra = np.diff(runs[k]["nav"][first:end + 1]) / runs[k]["nav"][first:end]
                    for base, rbv in (("RANDOM_MEAN", rb), ("V1", np.diff(runs["V1"]["nav"][first:end + 1]) / runs["V1"]["nav"][first:end])):
                        if base == k:
                            continue
                        d = ra - rbv
                        pairs[f"{k} minus {base}"] = {"annualised_diff": float(d.mean() * 252), "ci95_block": [float(x * 252) for x in INF.block_ci_mean(d, 0.95, 63, 2000)]}
                res["grid"].setdefault(label, {})[vname] = {"summary": summ, "paired": pairs, "first": p.dates[first], "last": p.dates[end]}
                log(uni, label, vname, {k: round(v["annualised_net"], 4) for k, v in summ.items()})
        out["universes"][uni] = res
        (PIT / "pit-sensitivity.json").write_text(json.dumps(out, indent=1, default=float))
    log("done")


if __name__ == "__main__":
    main()
