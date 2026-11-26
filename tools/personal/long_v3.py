#!/usr/bin/env python3
"""Extension study (docs/forecasting/preregistration-long-v3.json), part A: a long walk-forward OUT-OF-SAMPLE record 2012 -> 2025-09 with the FROZEN hyper-parameters of the earlier run, evaluated in three
universes (ALL survivors, PIT250 and PIT150 = the N most liquid eligible names AS OF each origin) and with the `log_traded_value` ablation. Local files only.

Honest framing: every security survives to today, in every universe; PIT universes reduce size/liquidity confounding but do not remove survivorship. Hyper-parameters were chosen on 2019-22, so earlier
years carry a mild look-ahead (disclosed). The consumed locked block is part of this record and is NOT treated as confirmation."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR      # noqa: E402
from app.forecast import panelfeat as PF    # noqa: E402
from long_run import BASE, load_all, model_specs, ensemble_scores, v1_cache   # noqa: E402

START = "2012-01-02"
FAMILIES = ("RIDGE", "ELASTICNET", "GBT", "NN3")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class UStudy(LR.Study):
    """Study whose cross-section is a point-in-time universe (top-N by as-of traded value) and which can zero named feature columns."""
    COLS = PF.FEATURES                       # a subclass may widen the feature set (long_v5)
    FILL_NEUTRAL: tuple = ()                  # columns whose NaN is replaced by the neutral rank 0 after ranking
    def __init__(self, p, feat, stage, stage_end, universe="ALL", ablate=()):
        self._universe, self._ablate = universe, tuple(ablate)
        super().__init__(p, feat, stage, stage_end)

    def origin(self, i):
        if i not in self.cache:
            M = np.stack([self.feat["X"][k][:, i] for k in self.COLS], axis=1)
            mask = self.feat["eligible"][:, i].copy()
            if self._universe != "ALL":
                n = int(self._universe.replace("PIT", ""))
                tv = np.where(mask, self.feat["tv"][:, i], -np.inf)
                if mask.sum() > n:
                    cut = np.sort(tv)[::-1][n - 1]
                    mask &= tv >= cut
            Xr = PF.rank_norm_cols(M, mask)
            for k in self.FILL_NEUTRAL:
                j = self.COLS.index(k)
                Xr[mask, j] = np.where(np.isfinite(Xr[mask, j]), Xr[mask, j], 0.0)
            for d in self._ablate:
                j = self.COLS.index(d)
                Xr[:, j] = np.where(np.isfinite(Xr[:, j]), 0.0, np.nan)
            ctx = np.array([self.feat["context"][k][i] for k in PF.CONTEXT])
            self.cache[i] = (np.where(mask)[0], Xr, ctx, self.feat["tv"][:, i])
        return self.cache[i]

    def universe_mask(self, i):
        return self.feat["eligible"][:, i] & np.isin(np.arange(len(self.p.tickers)), self.origin(i)[0])


def run_variant(p, f, fr, end, v1, origins, universe, ablate, eval_universe=None):
    st = UStudy(p, f, "dev", end, universe, ablate)
    specs = {**model_specs(None), **{fam: {"kind": fam, "setting": fr["chosen"][fam]["setting"]} for fam in FAMILIES}}
    sc = st.scores(specs, 20, origins, v1)
    sc.update(ensemble_scores(sc, fr["ensemble_members"], origins))
    ev = UStudy(p, f, "dev", end, eval_universe or universe, ())
    um = {i: ev.universe_mask(i) & np.isfinite(v1[i]) for i in origins}
    names = sorted({n for n, _ in sc})
    ics = LR.ic_series(st, sc, names, origins, 20, um)
    return st, sc, ics, names


def yearly(p, origins, ics):
    out = {}
    for n, (idx, vals) in ics.items():
        by = {}
        for i, v in zip(idx, vals):
            by.setdefault(p.dates[i][:4], []).append(v)
        out[n] = {y: float(np.mean(v)) for y, v in sorted(by.items())}
    return out


def main(run: Path) -> None:
    fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
    p, f = load_all(BASE / "history-max")
    probe = LR.Study(p, f, "x", 1)
    end = probe.date_idx(LR.EXPOSED_START)
    run.mkdir(parents=True, exist_ok=True)
    origins = [i for i in LR.Study(p, f, "dev", end).origins if p.dates[i] >= START and i + 21 < end]
    log("origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]])
    v1 = v1_cache(p, f, run, START)
    out = {"schema": "TR_LONG_V3_A", "origins": len(origins), "first": p.dates[origins[0]], "last": p.dates[origins[-1]], "frozen_sha256": fr["sha256"], "variants": {}}
    plans = {"ALL": ("ALL", (), None), "PIT250_trained": ("PIT250", (), None), "PIT150_trained": ("PIT150", (), None), "ALL_eval_PIT250": ("ALL", (), "PIT250"),
             "ALL_no_liquidity_feature": ("ALL", ("log_traded_value",), None), "PIT250_no_liquidity_feature": ("PIT250", ("log_traded_value",), None)}
    for name, (uni, abl, evu) in plans.items():
        log("variant", name)
        st, sc, ics, names = run_variant(p, f, fr, end, v1, origins, uni, abl, evu)
        res = {"models": {n: LR.summarise_ic(*ics[n], 20) for n in names}, "paired_vs_v1": {n: LR.paired(ics[n], ics["V1"], 20) for n in names if n != "V1"}, "yearly_mean_ic": yearly(p, origins, ics)}
        # random-score null (99th percentile of the mean IC) in this universe
        rng = np.random.default_rng(3)
        ev = UStudy(p, f, "dev", end, evu or uni, ())
        means = []
        for _ in range(60):
            ls = []
            for i in origins[::2]:
                idx = ev.origin(i)[0]
                y = ev.label(i, 20)
                s = np.full(len(p.tickers), np.nan)
                s[idx] = rng.standard_normal(len(idx))
                m = np.isfinite(s) & np.isfinite(y) & np.isfinite(v1[i])
                ic = LR.spearman(np.where(m, s, np.nan), np.where(m, y, np.nan))
                if ic is not None:
                    ls.append(ic)
            means.append(float(np.mean(ls)))
        res["random_score_mean_ic_p99"] = float(np.percentile(means, 99))
        out["variants"][name] = res
        (run / "v3a-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
        m = res["models"]
        log(name, {k: round(m[k]["mean_ic"], 4) for k in ("V1", "MOM12_1", "RIDGE", "GBT", "NN3", "ENSEMBLE") if k in m})
    log("part A done")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
