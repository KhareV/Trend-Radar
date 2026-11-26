#!/usr/bin/env python3
"""Top-selection experiment (docs/forecasting/preregistration-long-v12-topselect.json): the SAME frozen learners and features trained on three distinctly versioned targets and scored on identical origins, universes and
executable metrics. C0 = rank(Y_CC_v1) (the frozen ensemble), E1 = rank(Y_EXEC_v1) (alignment only), T1 = top-decile membership of Y_EXEC_v1 (top objective). Y_CC_v1 = adjusted close(t+1) -> close(t+1+H); Y_EXEC_v1 =
adjusted open(t+1) -> close(t+H). Incumbents: frozen v1 and twelve-minus-one momentum. Picks are chosen from the scores BEFORE any outcome is looked at; picks with no resolved outcome are counted, never silently dropped.
EXPLORATORY_HISTORICAL; local files only. Output: private-data/research/v12/v12-results.json (+ scores-<universe>-<arm>.npz)."""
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
from app.forecast import execsim as EX                   # noqa: E402
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from long_run import BASE, ensemble_scores, model_specs  # noqa: E402
from long_v3 import FAMILIES, START, UStudy              # noqa: E402
from pit_rescore import PIT, annualised, load_panel      # noqa: E402

STRIDE = int(os.environ.get("TR_V12_STRIDE", "1"))                      # >1 only for the mechanics smoke test: output goes to v12-smoke, never to the results directory
OUT = BASE / ("v12" if STRIDE == 1 else "v12-smoke")
PREREG = ROOT / "docs/forecasting/preregistration-long-v12-topselect.json"
MARGIN = 0.0025
N_PICK = 20
ARMS = ("C0", "E1", "T1")
BONF = 0.05 / 8


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class TargetStudy(UStudy):
    """UStudy whose TRAINING target is selectable: 'cc' (unchanged), 'exec_rank', 'exec_top10'. Maturity rules are those of Study.train (the label must have ended before the refit, plus the embargo)."""

    def __init__(self, p, feat, stage, stage_end, universe, target: str):
        self._target = target
        super().__init__(p, feat, stage, stage_end, universe, ())

    def pooled(self, j: int, h: int):
        if self._target == "cc":
            return super().pooled(j, h)
        k = (j, h)
        if k not in self.ycache:
            idx, Xr, ctx, _ = self.origin(j)
            end = j + h
            if j + 1 + h >= self.stage_end:
                raise LR.StageLeak(f"label of origin {j} reaches session {j + 1 + h}; stage '{self.stage}' ends at {self.stage_end}")
            with np.errstate(invalid="ignore", divide="ignore"):
                y = (self.p.close[:, end] / self.p.open[:, j + 1] - 1.0)[idx]
            ok = np.isfinite(y)
            n = int(ok.sum())
            pct = (rankdata(y[ok], method="average") - 0.5) / n
            target = pct - 0.5 if self._target == "exec_rank" else (pct >= 0.90).astype(float) - 0.10
            self.ycache[k] = (Xr[idx][ok], target, (y[ok] > 0).astype(float), np.tile(ctx, (ok.sum(), 1)))
        return self.ycache[k]


def exec_return(data: EX.ExecData, t: int) -> np.ndarray:
    with np.errstate(all="ignore"):
        return data.close_adj[:, t + 20] / data.open_adj[:, t + 1] - 1.0


def pick_metrics(data: EX.ExecData, cc_close: np.ndarray, scores: dict, um: dict, origins: list[int]) -> dict:
    """per origin: M1 mean executable return of the top-20 (finite outcomes only, picks chosen first), precision against the realised top decile and upper half, rank IC on both targets, turnover, unresolved picks."""
    out: dict = {}
    prev = None
    for t in origins:
        sc = scores.get(t)
        if sc is None:
            continue
        ret = exec_return(data, t)
        adv = data.adv[:, t + 1]
        cand = np.where(um[t] & np.isfinite(sc) & np.isfinite(adv) & (adv > 0))[0]
        if len(cand) < 100:
            continue
        order = cand[np.argsort(-sc[cand], kind="mergesort")]
        picks = order[:N_PICK]
        res = picks[np.isfinite(ret[picks])]
        if len(res) < N_PICK // 2:
            continue
        pool = cand[np.isfinite(ret[cand])]
        d90, d50 = np.quantile(ret[pool], 0.90), np.quantile(ret[pool], 0.50)
        m = np.isfinite(sc) & np.isfinite(ret) & um[t]
        with np.errstate(all="ignore"):
            cc = cc_close[:, t + 21] / cc_close[:, t + 1] - 1.0
        m2 = np.isfinite(sc) & np.isfinite(cc) & um[t]
        row = {"m1": float(ret[res].mean()), "p10": float((ret[res] >= d90).mean()), "p50": float((ret[res] >= d50).mean()), "unresolved": float(1 - len(res) / N_PICK),
               "ic_exec": LR.spearman(np.where(m, sc, np.nan), np.where(m, ret, np.nan)), "ic_cc": LR.spearman(np.where(m2, sc, np.nan), np.where(m2, cc, np.nan)),
               "coverage": float(np.isfinite(sc[um[t]]).mean()) if um[t].any() else 0.0, "picks": [int(x) for x in picks]}
        row["turnover"] = None if prev is None else float(1 - len(set(picks.tolist()) & set(prev)) / N_PICK)
        prev = picks.tolist()
        out[t] = row
    return out


def paired(a: dict, b: dict, key: str, dates, scale: float = 1.0) -> dict:
    common = sorted(set(a) & set(b))
    d = np.array([a[i][key] - b[i][key] for i in common], dtype=float)
    yrs = np.array([dates[i][:4] for i in common])
    ypos = [float(d[yrs == y].mean() > 0) for y in sorted(set(yrs))]
    sd, neff = float(d.std(ddof=1)), INF.effective_n(d)
    return {"n": len(d), "mean_diff": float(d.mean()), "sd": sd, "effective_n": neff, "mde_80pct_power_one_sided_05": float((1.645 + 0.84) * sd / np.sqrt(max(neff, 1.0))),
            "share_positive": float((d > 0).mean()), "years_positive": float(np.mean(ypos)), "stack": INF.conservative_stack(d, n_boot=1500, block_len=26), "gate": INF.gate_p(d, INF.fast_p_max, reps=120),
            "futility_upper95": INF.futility(d, MARGIN, 0.95, 26, 2000)["upper_one_sided"]}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    prereg = json.loads(PREREG.read_text())
    fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
    p, pn = load_panel(), load_panel("panel_neutral.npz")
    D = len(p.dates)
    f = PF.compute(p)
    origins0 = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D]
    z = np.load(PIT / "v1_composite.npz")
    v1 = {int(k): z[k] for k in z.files}
    origins = [i for i in origins0 if i in v1][::STRIDE]
    log("panel", p.close.shape, "origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]])
    learners = {fam: {"kind": fam, "setting": fr["chosen"][fam]["setting"]} for fam in FAMILIES}
    specs_c0 = {**model_specs(None), **learners, "V1": {"kind": "V1"}}
    datas = {"kept": EX.ExecData(p.dates, p.open, p.close, p.raw_close, p.volume), "neutralised": EX.ExecData(pn.dates, pn.open, pn.close, pn.raw_close, pn.volume)}
    res: dict = {"schema": "TR_LONG_V12_TOPSELECT", "prereg": PREREG.name, "prereg_sha256": prereg["sha256_of_body_without_hash"], "grade": "EXPLORATORY_HISTORICAL" if STRIDE == 1 else "MECHANICS_SMOKE_NOT_A_RESULT", "origins": len(origins), "first": p.dates[origins[0]], "last": p.dates[origins[-1]],
                 "margin_m1": MARGIN, "universes": {}}
    for uni in ("ALL", "PIT250"):
        target_of = {"C0": "cc", "E1": "exec_rank", "T1": "exec_top10"}
        scores: dict[str, dict] = {}
        um = None
        for arm in ARMS:
            t0 = time.time()
            st = TargetStudy(p, f, "dev", D, uni, target_of[arm])
            sc = st.scores(specs_c0 if arm == "C0" else learners, 20, origins, v1 if arm == "C0" else None)
            sc.update(ensemble_scores(sc, fr["ensemble_members"], origins))
            scores[arm] = {i: sc[("ENSEMBLE", i)] for i in origins if ("ENSEMBLE", i) in sc}
            if arm == "C0":
                um = {i: st.universe_mask(i) & np.isfinite(v1[i]) for i in origins}
                scores["V1"] = {i: np.where(um[i], v1[i], np.nan) for i in origins}
                scores["MOM12_1"] = {i: sc[("MOM12_1", i)] for i in origins if ("MOM12_1", i) in sc}
            np.savez_compressed(OUT / f"scores-{uni}-{arm}.npz", **{str(i): v.astype(np.float32) for i, v in scores[arm].items()})
            log(uni, arm, "scored in", round(time.time() - t0), "s")
        names = ("V1", "MOM12_1", *ARMS)
        ur: dict = {"picks": {}, "paired_m1": {}, "paired_p10": {}, "paired_ic_exec": {}, "exec": {}}
        for panel_name, data in datas.items():
            pm = {n: pick_metrics(data, p.close, scores[n], um, origins) for n in names}
            if panel_name == "kept":
                pm_main = pm
            ur["picks"][panel_name] = {n: {"origins": len(pm[n]), "mean_m1": float(np.mean([r["m1"] for r in pm[n].values()])), "mean_p10": float(np.mean([r["p10"] for r in pm[n].values()])),
                                           "mean_p50": float(np.mean([r["p50"] for r in pm[n].values()])), "mean_ic_exec": float(np.mean([r["ic_exec"] for r in pm[n].values() if r["ic_exec"] is not None])),
                                           "mean_ic_cc": float(np.mean([r["ic_cc"] for r in pm[n].values() if r["ic_cc"] is not None])), "mean_unresolved_picks": float(np.mean([r["unresolved"] for r in pm[n].values()])),
                                           "mean_turnover": float(np.mean([r["turnover"] for r in pm[n].values() if r["turnover"] is not None])), "mean_score_coverage": float(np.mean([r["coverage"] for r in pm[n].values()]))} for n in names}
            log(uni, panel_name, {n: round(v["mean_m1"] * 100, 3) for n, v in ur["picks"][panel_name].items()})
        for arm in ("E1", "T1"):
            for base in ("V1", "MOM12_1", "C0"):
                ur["paired_m1"][f"{arm} minus {base}"] = paired(pm_main[arm], pm_main[base], "m1", p.dates)
                ur["paired_p10"][f"{arm} minus {base}"] = paired(pm_main[arm], pm_main[base], "p10", p.dates)
        for panel_name, data in datas.items():
            og = origins
            elig = {i: um[i] for i in og}
            cfg = EX.ExecConfig(capital=2.5e6, n_names=20, spacing=5, slippage_bps_per_side=10.0, terminal_haircut=0.0, start=og[0])
            runs = {n: EX.simulate(data, {i: s[i] for i in og if i in s}, elig, cfg) for n, s in scores.items()}
            first = max(r["first_session"] for r in runs.values())
            end = min(int(np.where(np.isfinite(r["nav"]))[0].max()) for r in runs.values())
            summ = {n: {"annualised_net": annualised(r["nav"][first], r["nav"][end], end - first), "cost_paid_over_capital": r["stats"]["cost_paid"] / cfg.capital, "turnover_per_year": r["turnover_per_year"], "unfilled": r["stats"]["unfilled"]} for n, r in runs.items()}
            pairs = {}
            for arm in ("E1", "T1"):
                for base in ("V1", "MOM12_1", "C0"):
                    ra = np.diff(runs[arm]["nav"][first:end + 1]) / runs[arm]["nav"][first:end]
                    rb = np.diff(runs[base]["nav"][first:end + 1]) / runs[base]["nav"][first:end]
                    d = ra - rb
                    pairs[f"{arm} minus {base}"] = {"annualised_diff": float(d.mean() * 252), "ci95_block": [float(x * 252) for x in INF.block_ci_mean(d, 0.95, 63, 2000)]}
            ur["exec"][panel_name] = {"summary": summ, "paired": pairs, "first": p.dates[first], "last": p.dates[end]}
            log(uni, "exec", panel_name, {n: round(v["annualised_net"], 4) for n, v in summ.items()})
        res["universes"][uni] = ur
        (OUT / "v12-results.json").write_text(json.dumps(res, indent=1, default=float))
    res["decision"] = decide(res)
    (OUT / "v12-results.json").write_text(json.dumps(res, indent=1, default=float))
    log("verdict", json.dumps(res["decision"]))


def decide(res: dict) -> dict:
    """the registered rule, applied mechanically."""
    out = {}
    for arm in ("E1", "T1"):
        supportive, futile, detail = True, True, {}
        for uni, ur in res["universes"].items():
            for base in ("V1", "MOM12_1"):
                t = ur["paired_m1"][f"{arm} minus {base}"]
                ex = ur["exec"]["kept"]["paired"][f"{arm} minus {base}"]["annualised_diff"]
                ok = (t["mean_diff"] >= MARGIN and t["stack"]["p_max"] < BONF and t["gate"]["status"] == "OK" and t["share_positive"] > 0.55 and t["years_positive"] >= 0.60 and ex > 0)
                supportive &= ok
                futile &= t["futility_upper95"] < MARGIN
                detail[f"{uni}|vs {base}"] = {"mean_diff": t["mean_diff"], "p": t["stack"]["p_max"], "ok": bool(ok), "futility_upper95": t["futility_upper95"], "exec_net_annual_diff_kept": ex}
        out[arm] = {"verdict": "DEVELOPMENT_SUPPORTIVE" if supportive else ("FUTILE" if futile else "INCONCLUSIVE"), "tests": detail}
    return out


if __name__ == "__main__":
    main()
