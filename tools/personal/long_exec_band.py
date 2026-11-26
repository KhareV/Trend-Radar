#!/usr/bin/env python3
"""EXEC_BAND_v1 on frozen rankings (docs/forecasting/preregistration-exec-band-v1.json). Runs the REGISTERED design only: band (K=40) versus ROLL_ALL (K=0) for V1 and MOM12_1 in ALL and PIT250, same dates, scores, fills, sizing and costs; the sensitivities are descriptive.
EXPLORATORY_HISTORICAL for an execution policy; local files only. Output: private-data/research/execband/exec-band-results.json. TR_BAND_SMOKE=1 runs a short window (own directory, never a result)."""
from __future__ import annotations

import dataclasses
import json
import os
import sys
import time

import numpy as np

ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import execsim as EX                   # noqa: E402
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from long_run import BASE                                # noqa: E402
from long_v3 import START, UStudy                        # noqa: E402
from pit_rescore import PIT, load_panel                  # noqa: E402

SMOKE = bool(os.environ.get("TR_BAND_SMOKE"))
OUT = BASE / ("execband-smoke" if SMOKE else "execband")
PREREG = ROOT / "docs/forecasting/preregistration-exec-band-v1.json"
K, MARGIN, FAMILIES = 40, 0.005, 4
LEVEL_ADJ = 1 - 0.05 / FAMILIES
CAPITAL, BLOCK, BOOT = 2.5e6, 63, 2000


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def cfg_for(first, slip=10.0, haircut=0.0, gross=False):
    if gross:
        return EX.ExecConfig(capital=CAPITAL, n_names=20, slippage_bps_per_side=0.0, terminal_haircut=haircut, scenario=EX.zero_cost_scenario(), start=first)
    return EX.ExecConfig(capital=CAPITAL, n_names=20, slippage_bps_per_side=slip, terminal_haircut=haircut, start=first)


def daily(r: dict, lo: int, hi: int) -> np.ndarray:
    return np.diff(r["nav"][lo:hi + 1]) / r["nav"][lo:hi]


def common(*runs):
    lo = max(r["first_session"] for r in runs)
    hi = min(int(np.where(np.isfinite(r["nav"]))[0].max()) for r in runs)
    return lo, hi


def ann(nav0, nav1, n):
    return float((nav1 / nav0) ** (252.0 / max(n, 1)) - 1.0)


def drawdown(nav):
    x = nav[np.isfinite(nav)]
    return float(np.max(1 - x / np.maximum.accumulate(x)))


def paired_block(d: np.ndarray, level: float) -> dict:
    lo, hi = INF.block_ci_mean(d, level, BLOCK, BOOT)
    return {"annualised_diff": float(d.mean() * 252), "ci": [float(lo * 252), float(hi * 252)], "level": level, "n_days": int(len(d))}


def halves(d: np.ndarray, dates, lo: int) -> dict:
    out = {}
    for tag, a, b in (("2012-2018", "2012", "2018"), ("2019-2026", "2019", "2026")):
        idx = np.array([a <= dates[lo + 1 + k][:4] <= b for k in range(len(d))])
        out[tag] = float(d[idx].mean() * 252) if idx.any() else None
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    prereg = json.loads(PREREG.read_text())
    p = load_panel()
    D = len(p.dates)
    f = PF.compute(p)
    z = np.load(PIT / "v1_composite.npz")
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D and str(i) in z.files]
    if SMOKE:
        origins = origins[:120]
    mom = f["X"]["mom12_1"]
    data = EX.ExecData(p.dates, p.open, p.close, p.raw_close, p.volume)
    res = {"schema": "TR_EXEC_BAND_RESULTS", "prereg": PREREG.name, "prereg_sha256": prereg["sha256_of_body_without_hash"], "grade": "EXPLORATORY_HISTORICAL_EXECUTION_POLICY" if not SMOKE else "MECHANICS_SMOKE_NOT_A_RESULT",
           "origins": len(origins), "first": p.dates[origins[0]], "last": p.dates[origins[-1]], "K": K, "margin_pp_per_year": MARGIN * 100, "families": {}}
    for uni in ("ALL", "PIT250"):
        st = UStudy(p, f, "dev", D, uni, ())
        for sname in ("V1", "MOM12_1"):
            um = {t: st.universe_mask(t) & np.isfinite(z[str(t)] if sname == "V1" else mom[:, t]) for t in origins}
            sc = {t: np.where(um[t], z[str(t)] if sname == "V1" else mom[:, t], np.nan) for t in origins}
            fam = f"{sname}/{uni}"
            c = cfg_for(origins[0])
            t0 = time.time()
            band, roll = EX.simulate_roll(data, sc, um, c, K), EX.simulate_roll(data, sc, um, c, 0)
            gband, groll = EX.simulate_roll(data, sc, um, cfg_for(origins[0], gross=True), K), EX.simulate_roll(data, sc, um, cfg_for(origins[0], gross=True), 0)
            ref = EX.simulate(data, sc, um, dataclasses.replace(c, spacing=5))
            lo, hi = common(band, roll, gband, groll)
            net = daily(band, lo, hi) - daily(roll, lo, hi)
            gross = daily(gband, lo, hi) - daily(groll, lo, hi)
            years = (hi - lo) / 252.0
            avg_nav = {n: float(np.nanmean(r["nav"][lo:hi + 1])) for n, r in (("band", band), ("roll", roll))}
            avg_nav["roll_all"] = avg_nav["roll"]
            cost_pct = {n: r["stats"]["cost_paid"] / avg_nav[n] / years for n, r in (("band", band), ("roll", roll))}
            saved_pct = cost_pct["roll"] - cost_pct["band"]
            net_ci95, net_adj = paired_block(net, 0.95), paired_block(net, LEVEL_ADJ)
            gross_diff = float(gross.mean() * 252)
            r = {"common_sessions": [p.dates[lo], p.dates[hi]], "years": years,
                 "turnover_per_year": {"band": band["turnover_per_year"], "roll_all": roll["turnover_per_year"], "reference_exact_20_session": ref["turnover_per_year"]},
                 "turnover_per_year_of_average_nav": {n_: r_["stats"]["traded_value"] / avg_nav[n_] / years / 2.0 for n_, r_ in (("band", band), ("roll_all", roll))},          # added after the first run: the registered figure divides by STARTING capital, which compounding inflates over 14.5 years (disclosed in the report)
                 "turnover_change_pct": float((band["turnover_per_year"] / roll["turnover_per_year"] - 1) * 100),
                 "costs": {"paid_inr": {"band": band["stats"]["cost_paid"], "roll_all": roll["stats"]["cost_paid"], "saved": roll["stats"]["cost_paid"] - band["stats"]["cost_paid"]}, "pct_of_average_nav_per_year": cost_pct, "saved_pct_of_average_nav_per_year": float(saved_pct)},
                 "gross_return_forgone_annualised_pp": float(-gross_diff * 100) if gross_diff < 0 else None, "gross_diff_annualised_pp": gross_diff * 100,
                 "net_benefit": {"annualised_pp": net_ci95["annualised_diff"] * 100, "ci95_pp": [x * 100 for x in net_ci95["ci"]], "ci_bonferroni_pp": [x * 100 for x in net_adj["ci"]], "bonferroni_level": LEVEL_ADJ, "n_days": net_ci95["n_days"]},
                 "decomposition_check_pp": {"gross_diff_plus_cost_saved": gross_diff * 100 + saved_pct * 100, "net": net_ci95["annualised_diff"] * 100},
                 "halves_net_pp": {k: (None if v is None else v * 100) for k, v in halves(net, p.dates, lo).items()},
                 "annualised_net_return_pct": {"band": ann(band["nav"][lo], band["nav"][hi], hi - lo) * 100, "roll_all": ann(roll["nav"][lo], roll["nav"][hi], hi - lo) * 100, "reference": ann(ref["nav"][max(lo, ref["first_session"])], ref["nav"][hi], hi - max(lo, ref["first_session"])) * 100},
                 "diagnostics": {"band": {k: band["stats"][k] for k in ("retained_share", "holding_sessions", "unfilled", "terminal_exits", "mean_cash_share", "max_single_name_weight", "buys", "sells", "end_liquidation_cost")} | {"max_drawdown": drawdown(band["nav"])},
                                 "roll_all": {k: roll["stats"][k] for k in ("holding_sessions", "unfilled", "terminal_exits", "mean_cash_share", "max_single_name_weight", "buys", "sells", "end_liquidation_cost")} | {"max_drawdown": drawdown(roll["nav"])}},
                 "sensitivity_descriptive": {}}
            for kk in (20, 30, 60):
                b2 = EX.simulate_roll(data, sc, um, c, kk)
                l2, h2 = common(b2, roll)
                d2 = daily(b2, l2, h2) - daily(roll, l2, h2)
                r["sensitivity_descriptive"][f"K={kk}"] = {"net_pp": float(d2.mean() * 252 * 100), "turnover_per_year": b2["turnover_per_year"]}
            for slip in (0.0, 20.0, 40.0):
                cs = cfg_for(origins[0], slip=slip)
                b2, r2 = EX.simulate_roll(data, sc, um, cs, K), EX.simulate_roll(data, sc, um, cs, 0)
                l2, h2 = common(b2, r2)
                r["sensitivity_descriptive"][f"slippage={slip:g}bps"] = {"net_pp": float((daily(b2, l2, h2) - daily(r2, l2, h2)).mean() * 252 * 100)}
            for hc in (-0.3, -0.55):
                ch = cfg_for(origins[0], haircut=hc)
                b2, r2 = EX.simulate_roll(data, sc, um, ch, K), EX.simulate_roll(data, sc, um, ch, 0)
                l2, h2 = common(b2, r2)
                r["sensitivity_descriptive"][f"terminal_haircut={hc}"] = {"net_pp": float((daily(b2, l2, h2) - daily(r2, l2, h2)).mean() * 252 * 100)}
            nb = r["net_benefit"]
            crit = {"1_margin": nb["annualised_pp"] / 100 >= MARGIN, "2_lower_bonferroni_above_zero": nb["ci_bonferroni_pp"][0] > 0, "3_both_halves_positive": all(v is not None and v > 0 for v in r["halves_net_pp"].values()),
                    "4_cash_share_not_higher_by_5pp": r["diagnostics"]["band"]["mean_cash_share"] - r["diagnostics"]["roll_all"]["mean_cash_share"] <= 0.05}
            futile = nb["ci95_pp"][1] / 100 < MARGIN
            r["decision"] = {"criteria": {k: bool(v) for k, v in crit.items()}, "verdict": "SUPPORTED_AS_EXECUTION_POLICY" if all(crit.values()) else ("FUTILE" if futile else "INCONCLUSIVE"), "note": "criterion 5 (hand-verified ledger) is the test file backend/tests/test_execsim_roll.py"}
            res["families"][fam] = r
            log(fam, "turnover", {k: round(v, 2) for k, v in r["turnover_per_year"].items()}, "net pp", round(nb["annualised_pp"], 2), [round(x, 2) for x in nb["ci_bonferroni_pp"]], "gross pp", round(r["gross_diff_plus_cost_saved"] if False else r["gross_diff_annualised_pp"], 2), "saved pp", round(saved_pct * 100, 2), r["decision"]["verdict"], f"{time.time() - t0:.0f}s")
            (OUT / "exec-band-results.json").write_text(json.dumps(res, indent=1, default=float))
    log("done")


if __name__ == "__main__":
    main()
