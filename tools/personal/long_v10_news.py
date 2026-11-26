#!/usr/bin/env python3
"""News pilot, RISK target (docs/forecasting/preregistration-long-v10-news-risk.json): matched ablation B1 (the v9 ridge risk model) versus G (B1 + scheduled-FOMC proximity features). Same origins, universes, maturity rule
and refit schedule as long_v9.py. Output: private-data/research/v10/v10-results.json and per-origin loss series. Local files only."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import newsfeat as NF                  # noqa: E402
from app.forecast import riskfeat as RF                  # noqa: E402
from app.forecast.nnprotocol import matured              # noqa: E402
from long_run import BASE, load_all                      # noqa: E402
from long_v3 import UStudy, START                        # noqa: E402

REFIT = 63
CRASH = ("2020-02-17", "2020-03-23")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def fit(X: np.ndarray, y: np.ndarray):
    from sklearn.linear_model import Ridge
    mu, sd = X.mean(0), X.std(0) + 1e-9
    m = Ridge(alpha=10.0).fit((X - mu) / sd, y)
    return mu, sd, m, float(np.var(y - m.predict((X - mu) / sd)))


def main(run: Path) -> None:
    prereg = json.loads((ROOT / "docs/forecasting/preregistration-long-v10-news-risk.json").read_text())
    p, f = load_all(BASE / "history-max")
    D = len(p.dates)
    ret = RF.daily_log_returns(p.close)
    fe = RF.features(p, ret)
    var20, _, clean = RF.targets(ret)
    ew, nv = RF.ewma(ret), RF.naive(ret)
    meetings = json.loads((BASE / "news/fomc-schedule.json").read_text())["meetings"]
    nf = NF.features(meetings, p.dates)
    F = np.stack([fe[k] for k in RF.FEATURES], axis=2)
    iv = RF.FEATURES.index("lvr21")
    F[:, :, iv] = np.where(np.isfinite(F[:, :, iv]), F[:, :, iv], 0.0)
    G = np.concatenate([F, np.stack([np.broadcast_to(nf[k][None, :], F.shape[:2]) for k in NF.FEATURES], axis=2)], axis=2)
    ok = np.isfinite(F).all(axis=2) & np.isfinite(var20) & clean & np.isfinite(ew) & np.isfinite(nv) & np.isfinite(np.stack([fe[k] for k in RF.HAR_FEATURES], axis=2)).all(axis=2)
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + RF.H + 1 < D]
    out = {"schema": "TR_LONG_V10_NEWS_RISK", "prereg": "preregistration-long-v10-news-risk.json", "prereg_sha256": prereg["sha256_of_body_without_hash"], "origins": len(origins), "universes": {}}
    for uni in ("ALL", "PIT250"):
        st = UStudy(p, f, "dev", D, uni, ())
        um = {i: st.universe_mask(i) & ok[:, i] for i in origins}
        series = {"B1": {}, "G": {}}
        models = {}
        last = None
        for t in origins:
            if last is None or t - last >= REFIT:
                tr = [origins[k] for k in matured(np.array(origins), t, RF.H, 1) if um[origins[k]].any()]
                assert all(s + RF.H + 2 <= t for s in tr)
                if len(tr) >= 52:
                    ys = np.concatenate([np.log(var20[um[s], s]) for s in tr])
                    models = {"B1": fit(np.vstack([F[um[s], s] for s in tr]), ys), "G": fit(np.vstack([G[um[s], s] for s in tr]), ys)}
                    last = t
            if not models or not um[t].any():
                continue
            m = um[t]
            h = var20[m, t]
            for name, X in (("B1", F[m, t]), ("G", G[m, t])):
                mu, sd, mod, res = models[name]
                fc = np.exp(mod.predict((X - mu) / sd) + 0.5 * res)
                series[name][t] = float(np.mean(RF.qlike(h, fc)))
        common = sorted(set(series["B1"]) & set(series["G"]))
        d = np.array([series["B1"][i] - series["G"][i] for i in common])
        dates = [p.dates[i] for i in common]
        crash = [k for k, dd in enumerate(dates) if CRASH[0] <= dd <= CRASH[1]]
        w = INF.winsorize(d, 0.05)
        yearly = {}
        for dd, v in zip(dates, d):
            yearly.setdefault(dd[:4], []).append(v)
        ym = {y: float(np.mean(v)) for y, v in sorted(yearly.items())}
        res = {"n_origins": len(d), "mean_qlike": {k: float(np.mean([series[k][i] for i in common])) for k in series}, "raw_mean_diff": float(d.mean()), "winsorised_mean_diff": float(w.mean()),
               "share_G_better": float((d > 0).mean()), "sign_p": INF.block_sign_p(d, 26, 2000), "winsorised_boot_p": INF.block_bootstrap_p(w, 26, 3000), "raw_gate": INF.gate_p(d, INF.fast_p_max, reps=150),
               "yearly_mean_diff": ym, "share_years_positive": float(np.mean([v > 0 for v in ym.values()])),
               "crash_origins": {"n": len(crash), "mean_qlike_B1": float(np.mean([series["B1"][common[k]] for k in crash])) if crash else None, "mean_qlike_G": float(np.mean([series["G"][common[k]] for k in crash])) if crash else None}}
        res["registered_tests"] = {"criteria_1_winsorised_mean_positive_p_lt_0.025": bool(w.mean() > 0 and res["winsorised_boot_p"] < 0.025), "criteria_2_sign_share_gt_0.55_p_lt_0.025": bool(res["share_G_better"] > 0.55 and res["sign_p"] < 0.025),
                                   "criteria_3_years_positive_ge_0.60": bool(res["share_years_positive"] >= 0.60),
                                   "criteria_4_crash_G_not_worse_than_B1": bool(crash and res["crash_origins"]["mean_qlike_G"] <= res["crash_origins"]["mean_qlike_B1"])}
        out["universes"][uni] = res
        log(uni, {k: (round(v, 4) if isinstance(v, float) else v) for k, v in res.items() if k in ("raw_mean_diff", "winsorised_mean_diff", "share_G_better", "sign_p", "winsorised_boot_p", "share_years_positive")}, res["registered_tests"])
    ok_all = all(all(u["registered_tests"].values()) for u in out["universes"].values())
    out["verdict"] = "PROMISING_UNCONFIRMED" if ok_all else "NOT_SUPPORTED"
    run.mkdir(parents=True, exist_ok=True)
    (run / "v10-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    log("verdict", out["verdict"])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
