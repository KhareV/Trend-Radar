#!/usr/bin/env python3
"""Risk-target study (docs/forecasting/preregistration-long-v9.json): do fixed learners forecast the next 20 sessions' variance / downside semivariance better than NAIVE, EWMA and HAR? Walk-forward weekly origins from 2012,
ALL and PIT250 trained and evaluated separately, matured rows only (origin + 1 + 20 + 1 <= decision session), refit every 63 sessions. Local files only."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy.stats import rankdata

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR                      # noqa: E402
from app.forecast import riskfeat as RF                     # noqa: E402
from app.forecast.nnprotocol import matured                 # noqa: E402
from long_run import BASE, load_all                         # noqa: E402
from long_v3 import UStudy, START                           # noqa: E402

REFIT = 63
PERIODS = {"B_2019_2022": ("2019-01-01", "2023-01-02"), "C_2023_2025_09": ("2023-01-02", LR.EXPOSED_START), "D_exposed": (LR.EXPOSED_START, "2100-01-01")}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def spearman(a: np.ndarray, b: np.ndarray) -> float | None:
    if len(a) < 20:
        return None
    ra, rb = rankdata(a), rankdata(b)
    ra, rb = ra - ra.mean(), rb - rb.mean()
    d = np.sqrt((ra ** 2).sum() * (rb ** 2).sum())
    return float((ra * rb).sum() / d) if d > 0 else None


def fit_models(X: np.ndarray, H: np.ndarray, y_log: dict[str, np.ndarray]) -> dict:
    """X: rows x len(FEATURES) standardised features, H: rows x 3 HAR features. y_log: target name -> ln(target)."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    out = {}
    for tname, y in y_log.items():
        rid = Ridge(alpha=10.0).fit(X, y)
        res_r = float(np.var(y - rid.predict(X)))
        Ha = np.c_[np.ones(len(H)), H]
        beta = np.linalg.lstsq(Ha, y, rcond=None)[0]
        res_h = float(np.var(y - Ha @ beta))
        out[f"RIDGE_{tname}"] = (("ridge", rid), res_r)
        out[f"HAR_{tname}"] = (("har", beta), res_h)
        if tname == "VAR20":
            gbt = HistGradientBoostingRegressor(max_depth=3, learning_rate=0.05, max_iter=100, l2_regularization=1.0, random_state=0).fit(X, y)
            out["GBT_VAR20"] = (("gbt", gbt), float(np.var(y - gbt.predict(X))))
    return out


def predict(model, X: np.ndarray, H: np.ndarray) -> np.ndarray:
    kind, m = model[0]
    if kind == "har":
        return np.exp(np.c_[np.ones(len(H)), H] @ m + 0.5 * model[1])
    return np.exp(m.predict(X) + 0.5 * model[1])


def main(run: Path) -> None:
    p, f = load_all(BASE / "history-max")
    D, N = len(p.dates), len(p.tickers)
    ret = RF.daily_log_returns(p.close)
    fe = RF.features(p, ret)
    var20, down20, clean = RF.targets(ret)
    ew, nv = RF.ewma(ret), RF.naive(ret)
    F = np.stack([fe[k] for k in RF.FEATURES], axis=2)                    # N x D x K
    iv = RF.FEATURES.index("lvr21")
    F[:, :, iv] = np.where(np.isfinite(F[:, :, iv]), F[:, :, iv], 0.0)      # the registered rule: a missing volume ratio is neutral
    Hf = np.stack([fe[k] for k in RF.HAR_FEATURES], axis=2)
    base_ok = np.isfinite(F).all(axis=2) & np.isfinite(Hf).all(axis=2) & np.isfinite(var20) & np.isfinite(down20) & clean & np.isfinite(ew) & np.isfinite(nv)
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + RF.H + 1 < D]
    log("origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]], "stock-origin rows ok", int(base_ok[:, origins].sum()))
    out = {"schema": "TR_LONG_V9", "prereg": "preregistration-long-v9.json", "origins": len(origins), "first": p.dates[origins[0]], "last": p.dates[origins[-1]], "universes": {}}
    for uni in ("ALL", "PIT250"):
        st = UStudy(p, f, "dev", D, uni, ())
        um = {i: st.universe_mask(i) & base_ok[:, i] for i in origins}
        series: dict[str, dict[int, float]] = {}
        desc: dict[str, dict[str, list]] = {}
        models: dict = {}
        last_fit = None
        t0 = time.time()
        for t in origins:
            if last_fit is None or t - last_fit >= REFIT:
                tr = [origins[k] for k in matured(np.array(origins), t, RF.H, 1) if um[origins[k]].any()]
                assert all(s + RF.H + 2 <= t for s in tr), "an unmatured origin entered the training set"
                if len(tr) >= 52:
                    Xs, Hs, y1, y2 = [], [], [], []
                    for s in tr:
                        m = um[s]
                        Xs.append(F[m, s]); Hs.append(Hf[m, s]); y1.append(np.log(var20[m, s])); y2.append(np.log(down20[m, s]))
                    X, Hh = np.vstack(Xs), np.vstack(Hs)
                    mu, sd = X.mean(0), X.std(0) + 1e-9
                    models = {"mu": mu, "sd": sd, "fit": fit_models((X - mu) / sd, Hh, {"VAR20": np.concatenate(y1), "DOWN20": np.concatenate(y2)})}
                    last_fit = t
            if not models or not um[t].any():
                continue
            m = um[t]
            Xt, Ht = (F[m, t] - models["mu"]) / models["sd"], Hf[m, t]
            hv, hd = var20[m, t], down20[m, t]
            forecasts = {"VAR20": {"NAIVE": nv[m, t], "EWMA": ew[m, t]}, "DOWN20": {}}
            for name, mod in models["fit"].items():
                tn = name.split("_")[-1]
                forecasts[tn][name.split("_")[0]] = predict(mod, Xt, Ht)
            for tn, h in (("VAR20", hv), ("DOWN20", hd)):
                for mn, fc in forecasts[tn].items():
                    key = f"{mn}:{tn}"
                    series.setdefault(key, {})[t] = float(np.mean(RF.qlike(h, fc)))
                    d = desc.setdefault(key, {"ic": [], "bias": []})
                    ic = spearman(fc, h)
                    if ic is not None:
                        d["ic"].append(ic)
                    d["bias"].append(float(h.mean() / fc.mean()))
        log(uni, "series done", round(time.time() - t0), "s", {k: round(float(np.mean(list(v.values()))), 4) for k, v in series.items()})
        res: dict = {"mean_qlike": {k: float(np.mean(list(v.values()))) for k, v in series.items()}, "n_origins": {k: len(v) for k, v in series.items()},
                     "cross_sectional_rank_ic": {k: float(np.mean(d["ic"])) for k, d in desc.items() if d["ic"]}, "bias_ratio": {k: float(np.mean(d["bias"])) for k, d in desc.items()}, "paired": {}}
        pairs = [("RIDGE:VAR20", "HAR:VAR20"), ("RIDGE:VAR20", "EWMA:VAR20"), ("GBT:VAR20", "HAR:VAR20"), ("RIDGE:DOWN20", "HAR:DOWN20"), ("RIDGE:VAR20", "NAIVE:VAR20"), ("HAR:VAR20", "EWMA:VAR20")]
        for a, b in pairs:
            common = sorted(set(series[a]) & set(series[b]))
            ia = (common, [-series[a][i] for i in common])
            ib = (common, [-series[b][i] for i in common])
            pv = LR.paired(ia, ib, RF.H)                                    # positive = candidate (a) has the LOWER QLIKE
            diff = {i: series[b][i] - series[a][i] for i in common}
            yr: dict[str, list] = {}
            per: dict[str, list] = {k: [] for k in PERIODS}
            for i, v in diff.items():
                yr.setdefault(p.dates[i][:4], []).append(v)
                for k, (lo, hi) in PERIODS.items():
                    if lo <= p.dates[i] < hi:
                        per[k].append(v)
            ym = {y: float(np.mean(v)) for y, v in sorted(yr.items())}
            pv["share_years_positive"] = float(np.mean([v > 0 for v in ym.values()]))
            pv["yearly_mean_diff"] = ym
            pv["period_mean_diff"] = {k: {"mean": float(np.mean(v)) if v else None, "n": len(v)} for k, v in per.items()}
            res["paired"][f"{a} vs {b}"] = pv
        out["universes"][uni] = res
        run.mkdir(parents=True, exist_ok=True)
        (run / f"v9-series-{uni}.json").write_text(json.dumps({k: {p.dates[i]: v for i, v in sorted(s.items())} for k, s in series.items()}, allow_nan=False))      # per-origin mean QLIKE, for later inference
        (run / "v9-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    log("done")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
