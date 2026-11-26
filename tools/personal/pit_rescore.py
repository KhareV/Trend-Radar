#!/usr/bin/env python3
"""Re-scores the frozen v1 composite and the frozen learners (settings from frozen-choices.json, NOTHING retuned) on the survivorship-free historical panel (private-data/research/pit/panel.npz built by pit_build.py), in the
as-of ALL and PIT250 universes, and evaluates them two ways: (1) per-origin rank IC with the conservative inference stack, size gate and paired comparisons against v1; (2) the EXECUTABLE long-only portfolio simulation
(backend/app/forecast/execsim.py) with paired daily net-return comparisons against aligned baselines and terminal-event haircut scenarios. Exploratory (EXPLORATORY_HISTORICAL): the learners' settings were chosen on survivor
data, and the period 2023-2025 is exposed. Local files only. Output: private-data/research/pit/pit-results.json."""
from __future__ import annotations

import json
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
from app.forecast.longhist import LongPanel              # noqa: E402
from app.forecast.v1_asof import composite_many          # noqa: E402
from long_run import BASE, ensemble_scores, model_specs  # noqa: E402
from long_v3 import FAMILIES, START, UStudy              # noqa: E402

PIT = BASE / "pit"
HAIRCUTS = (0.0, -0.30, -0.55)
RANDOM_SEEDS = 20


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def load_panel(name: str = "panel.npz") -> LongPanel:
    z = np.load(PIT / name, allow_pickle=False)
    return LongPanel(tuple(z["dates"].tolist()), tuple(z["tickers"].tolist()), z["open"], z["high"], z["low"], z["close"], z["raw_close"], z["volume"], z["bench"], z["bench500"], z["first_valid"])


def p_fn_daily(x):
    return max(INF.newey_west_p(x, 25), INF.ewc_p(x), INF.block_t_p(x, 8))


def annualised(nav_first: float, nav_last: float, n: int) -> float:
    return float((nav_last / nav_first) ** (252.0 / max(n, 1)) - 1.0)


def main() -> None:
    fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
    p = load_panel()
    D = len(p.dates)
    log("panel", p.close.shape, p.dates[0], p.dates[-1])
    f = PF.compute(p)
    log("features computed; eligible per origin (median)", int(np.median(f["eligible"].sum(axis=0)[f["eligible"].sum(axis=0) > 0])))
    origins0 = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D]
    fn = PIT / "v1_composite.npz"
    if fn.exists():
        z = np.load(fn)
        v1 = {int(k): z[k] for k in z.files}
    else:
        log("v1 as-of composite at", len(origins0), "origins")
        v1 = composite_many(p, origins0, workers=8)
        np.savez_compressed(fn, **{str(k): v for k, v in v1.items()})
    origins = [i for i in origins0 if i in v1]
    log("origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]])
    specs = {**model_specs(None), **{fam: {"kind": fam, "setting": fr["chosen"][fam]["setting"]} for fam in FAMILIES}, "V1": {"kind": "V1"}}
    out: dict = {"schema": "TR_PIT_RESCORE_V1", "grade": "EXPLORATORY_HISTORICAL", "origins": len(origins), "first": p.dates[origins[0]], "last": p.dates[origins[-1]], "universes": {}}
    # liquidity-only score: trailing 60-session median traded value (data up to the origin)
    import pandas as pd
    liq = pd.DataFrame((p.raw_close * p.volume).T).rolling(60, min_periods=40).median().to_numpy().T
    pn = load_panel("panel_neutral.npz")
    datas = {"keeps_unresolved_big_moves": EX.ExecData(p.dates, p.open, p.close, p.raw_close, p.volume), "neutralises_moves_over_35pct": EX.ExecData(pn.dates, pn.open, pn.close, pn.raw_close, pn.volume)}
    for uni in ("ALL", "PIT250"):
        st = UStudy(p, f, "dev", D, uni, ())
        t0 = time.time()
        sc = st.scores(specs, 20, origins, v1)
        sc.update(ensemble_scores(sc, fr["ensemble_members"], origins))
        names = sorted({n for n, _ in sc})
        um = {i: st.universe_mask(i) & np.isfinite(v1[i]) for i in origins}
        ic = LR.ic_series(st, sc, names, origins, 20, um)
        log(uni, "scored in", round(time.time() - t0), "s", {n: round(float(np.mean(ic[n][1])), 4) for n in names})
        res: dict = {"mean_ic": {n: float(np.mean(ic[n][1])) for n in names}, "n_origins": {n: len(ic[n][1]) for n in names}, "paired_vs_V1": {}, "exec": {}}
        for n in names:
            if n == "V1" or n.startswith("RANDOM"):
                continue
            common = sorted(set(ic[n][0]) & set(ic["V1"][0]))
            a = {i: v for i, v in zip(*ic[n])}
            b = {i: v for i, v in zip(*ic["V1"])}
            d = np.array([a[i] - b[i] for i in common])
            res["paired_vs_V1"][n] = {"mean_diff": float(d.mean()), "sd": float(d.std(ddof=1)), "effective_n": INF.effective_n(d), "stack": INF.conservative_stack(d, n_boot=1500, block_len=26), "gate": INF.gate_p(d, INF.fast_p_max, reps=120)}
        # ---- executable evaluation ----
        elig = {i: um[i] for i in origins}
        cand = {"V1": {i: np.where(um[i], v1[i], np.nan) for i in origins}, "ENSEMBLE": {i: sc[("ENSEMBLE", i)] for i in origins if ("ENSEMBLE", i) in sc}, "MOM12_1": {i: sc[("MOM12_1", i)] for i in origins if ("MOM12_1", i) in sc},
                "LIQUIDITY": {i: np.where(um[i], liq[:, i], np.nan) for i in origins}}
        rng = np.random.default_rng(1)
        for (vname, data), hc in [(v, h) for v in datas.items() for h in HAIRCUTS]:
            cfg = EX.ExecConfig(terminal_haircut=hc, start=origins[0])
            runs = {k: EX.simulate(data, s, elig, cfg) for k, s in cand.items()}
            rnd = []
            for _ in range(RANDOM_SEEDS):
                rs = {i: np.where(um[i], rng.random(len(p.tickers)), np.nan) for i in origins}
                rnd.append(EX.simulate(data, rs, elig, cfg))
            first = max(r["first_session"] for r in runs.values())
            end = min(int(np.where(np.isfinite(r["nav"]))[0].max()) for r in runs.values())
            summ = {}
            for k, r in {**runs, "RANDOM_MEAN": None}.items():
                if r is None:
                    navs = np.mean([x["nav"][first:end + 1] for x in rnd], axis=0)
                    summ[k] = {"annualised_net": annualised(navs[0], navs[-1], len(navs) - 1), "final_value": float(navs[-1])}
                else:
                    nv = r["nav"][first:end + 1]
                    summ[k] = {"annualised_net": annualised(nv[0], nv[-1], len(nv) - 1), "final_value": float(nv[-1]), "cost_paid": r["stats"]["cost_paid"], "turnover_per_year": r["turnover_per_year"],
                               "buys": r["stats"]["buys"], "unfilled": r["stats"]["unfilled"], "terminal_exits": r["stats"]["terminal_exits"]}
            pairs = {}
            rnd_ret = np.mean([np.diff(x["nav"][first:end + 1]) / x["nav"][first:end] for x in rnd], axis=0)
            for k in ("V1", "ENSEMBLE", "MOM12_1"):
                for base in ("RANDOM_MEAN", "LIQUIDITY", "V1"):
                    if base == k or (base == "V1" and k == "V1"):
                        continue
                    ra = np.diff(runs[k]["nav"][first:end + 1]) / runs[k]["nav"][first:end]
                    rb = rnd_ret if base == "RANDOM_MEAN" else np.diff(runs[base]["nav"][first:end + 1]) / runs[base]["nav"][first:end]
                    d = ra - rb
                    pairs[f"{k} minus {base}"] = {"mean_daily_diff": float(d.mean()), "annualised_diff": float(d.mean() * 252), "ci95_block": INF.block_ci_mean(d, 0.95, 63, 2000), "futility_upper95": INF.futility(d, 0.0, 0.95, 63, 2000)["upper_one_sided"],
                                                  "gate": INF.gate_p(d, p_fn_daily, reps=80)}
            res["exec"][f"{vname}|haircut_{int(hc * 100)}"] = {"summary": summ, "paired": pairs, "first": p.dates[first], "last": p.dates[end]}
            log(uni, vname, "haircut", hc, {k: round(v["annualised_net"], 4) for k, v in summ.items()})
        out["universes"][uni] = res
        (PIT / "pit-results.json").write_text(json.dumps(out, indent=1, default=float))
    log("done")


if __name__ == "__main__":
    main()
