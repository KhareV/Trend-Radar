#!/usr/bin/env python3
"""Named-stock return-DISTRIBUTION study (docs/forecasting/preregistration-long-v13-distribution.json). Target Y_EXEC_LOG_v1 = log(adjusted close(t+20) / adjusted open(t+1)). Models: D_RISK (ridge risk-model scale x pooled
standardised quantiles), D_EWMA (same with EWMA scale), B_POOL (pooled unconditional quantiles), B_HIST (the stock's own trailing quantiles). All scored on the SAME observations with pinball loss at five levels, interval
coverage and width, and the median error against the zero-return point forecast. Training uses matured rows only. EXPLORATORY_HISTORICAL; local files only. Output: private-data/research/v13/v13-results.json."""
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
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from app.forecast import riskshadow as RS                # noqa: E402
from long_run import BASE                                # noqa: E402
from long_v3 import START, UStudy                        # noqa: E402
from pit_rescore import PIT, load_panel                  # noqa: E402

STRIDE = int(os.environ.get("TR_V13_STRIDE", "1"))                      # >1 only for the mechanics smoke test: output goes to v13-smoke
OUT = BASE / ("v13" if STRIDE == 1 else "v13-smoke")
PREREG = ROOT / "docs/forecasting/preregistration-long-v13-distribution.json"
QS = np.array([0.05, 0.25, 0.5, 0.75, 0.95])
H = 20
REFIT = 63
HIST_SPAN, HIST_STEP, HIST_MIN = 756, 5, 60
REL_MARGIN = 0.01
MODELS = ("D_RISK", "D_EWMA", "B_POOL", "B_HIST")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def pinball(y: np.ndarray, Q: np.ndarray) -> np.ndarray:
    d = y[:, None] - Q
    return np.maximum(QS * d, (QS - 1.0) * d)                              # (n, 5)


def metrics(y: np.ndarray, Q: np.ndarray) -> dict:
    pb = pinball(y, Q)
    return {"n": int(len(y)), "pin": float(pb.mean()), "pin_by_q": pb.mean(0).tolist(), "cov90": float(((y >= Q[:, 0]) & (y <= Q[:, 4])).mean()), "cov50": float(((y >= Q[:, 1]) & (y <= Q[:, 3])).mean()),
            "w90": float((Q[:, 4] - Q[:, 0]).mean()), "mae_median": float(np.abs(y - Q[:, 2]).mean()), "mae_zero": float(np.abs(y).mean())}


def exec_log_returns(p) -> np.ndarray:
    D = len(p.dates)
    out = np.full(p.close.shape, np.nan)
    with np.errstate(all="ignore"):
        out[:, : D - H] = np.log(p.close[:, H:] / p.open[:, 1: D - H + 1])
    return np.where(np.isfinite(out), out, np.nan)


def paired(d: np.ndarray, base_mean: float, years: np.ndarray) -> dict:
    ypos = [float(d[years == y].mean() > 0) for y in sorted(set(years.tolist()))]
    sd, neff = float(d.std(ddof=1)), INF.effective_n(d)
    return {"n": len(d), "mean_diff": float(d.mean()), "relative_improvement": float(d.mean() / base_mean), "sd": sd, "effective_n": neff, "mde_relative_80pct_one_sided_05": float((1.645 + 0.84) * sd / np.sqrt(max(neff, 1.0)) / base_mean),
            "share_positive": float((d > 0).mean()), "years_positive": float(np.mean(ypos)), "stack": INF.conservative_stack(d, n_boot=1500, block_len=26), "gate": INF.gate_p(d, INF.fast_p_max, reps=120),
            "futility_upper95_relative": INF.futility(d, REL_MARGIN * base_mean, 0.95, 26, 2000)["upper_one_sided"] / base_mean}


def run_universe(p, f, b, ylog, origins, uni: str) -> dict:
    D = len(p.dates)
    st = UStudy(p, f, "dev", D, uni, ())
    N = len(p.tickers)
    elig = np.zeros((N, D), dtype=bool)
    um = {}
    for i in origins:
        um[i] = st.universe_mask(i)
        elig[:, i] = um[i]
    rows: dict[str, dict[int, dict]] = {"clean": {}, "all": {}}
    refit_at, params, zq = None, None, None
    t0 = time.time()
    for i in origins:
        if refit_at is None or i - refit_at >= REFIT:
            try:
                params = RS.fit_risk(b, elig, i, origins)
            except ValueError:
                continue
            refit_at = i
            tr = RS.train_origins(origins, i)
            zr, ze, yy = [], [], []
            for j in tr:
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
            log(uni, "refit at", p.dates[i], "train rows", len(yy), "z_r", np.round(zq["r"], 3).tolist())
        if params is None:
            continue
        fc = RS.predict_risk(params, b, elig, i)
        y = ylog[:, i]
        hc = np.arange(max(0, i - 22 - HIST_SPAN), i - 22 + 1)[::-1][::HIST_STEP]
        hist = ylog[:, hc]
        nh = np.isfinite(hist).sum(1)
        base = um[i] & np.isfinite(y) & b.x_ok[:, i] & np.isfinite(fc["RIDGE_RISK"]) & np.isfinite(fc["EWMA"]) & (fc["RIDGE_RISK"] > 0) & (fc["EWMA"] > 0) & (nh >= HIST_MIN)
        for variant, rowmask in (("clean", base & b.clean[:, i]), ("all", base)):
            idx = np.where(rowmask)[0]
            if len(idx) < 100:
                continue
            Q = {"D_RISK": np.sqrt(H * fc["RIDGE_RISK"][idx])[:, None] * zq["r"][None, :], "D_EWMA": np.sqrt(H * fc["EWMA"][idx])[:, None] * zq["e"][None, :],
                 "B_POOL": np.tile(zq["pool"], (len(idx), 1)), "B_HIST": np.nanquantile(hist[idx], QS, axis=1).T}
            rows[variant][i] = {m: metrics(y[idx], Q[m]) for m in MODELS} | {"_elig": int(um[i].sum()), "_resolved_share": float(np.isfinite(y[um[i]]).mean())}
    log(uni, "scored", len(rows["clean"]), "origins in", round(time.time() - t0), "s")
    out: dict = {"origins": {k: len(v) for k, v in rows.items()}}
    for variant, rv in rows.items():
        ois = sorted(rv)
        if len(ois) < 20:
            out[variant] = {"origins": len(ois)}
            continue
        years = np.array([p.dates[i][:4] for i in ois])
        w = np.array([rv[i]["B_HIST"]["n"] for i in ois], dtype=float)
        summ = {m: {"mean_pinball": float(np.mean([rv[i][m]["pin"] for i in ois])), "pooled_cov90": float(np.average([rv[i][m]["cov90"] for i in ois], weights=w)), "pooled_cov50": float(np.average([rv[i][m]["cov50"] for i in ois], weights=w)),
                    "mean_width90": float(np.mean([rv[i][m]["w90"] for i in ois])), "mae_median": float(np.mean([rv[i][m]["mae_median"] for i in ois])),
                    "pinball_by_level": np.mean([rv[i][m]["pin_by_q"] for i in ois], axis=0).tolist(),
                    "cov90_by_year": {y: float(np.average([rv[i][m]["cov90"] for i, yy in zip(ois, years) if yy == y], weights=[rv[i][m]["n"] for i, yy in zip(ois, years) if yy == y])) for y in sorted(set(years.tolist()))}} for m in MODELS}
        summ["B_ZERO_POINT"] = {"mae": float(np.mean([rv[i]["B_HIST"]["mae_zero"] for i in ois]))}
        base_mean = summ["B_HIST"]["mean_pinball"]
        pairs = {}
        for m in ("D_RISK", "D_EWMA", "B_POOL"):
            d = np.array([rv[i]["B_HIST"]["pin"] - rv[i][m]["pin"] for i in ois])
            pairs[f"{m} vs B_HIST"] = paired(d, base_mean, years)
        d = np.array([rv[i]["D_EWMA"]["pin"] - rv[i]["D_RISK"]["pin"] for i in ois])
        pairs["D_RISK vs D_EWMA"] = paired(d, summ["D_EWMA"]["mean_pinball"], years)
        dm = np.array([rv[i]["D_RISK"]["mae_zero"] - rv[i]["D_RISK"]["mae_median"] for i in ois])
        pairs["median: D_RISK vs zero-return (MAE, positive = model better)"] = {"mean_diff": float(dm.mean()), "relative": float(dm.mean() / summ["B_ZERO_POINT"]["mae"]), "stack": INF.conservative_stack(dm, n_boot=1500, block_len=26)}
        out[variant] = {"origins": len(ois), "first": p.dates[ois[0]], "last": p.dates[ois[-1]], "mean_observations_per_origin": float(w.mean()), "mean_eligible_per_origin": float(np.mean([rv[i]["_elig"] for i in ois])),
                        "mean_resolved_share_of_eligible": float(np.mean([rv[i]["_resolved_share"] for i in ois])), "models": summ, "paired": pairs}
    return out


def decide(res: dict) -> dict:
    sup, fut, detail = True, True, {}
    cal_ok = True
    for uni, ur in res["universes"].items():
        c = ur["clean"]
        t = c["paired"]["D_RISK vs B_HIST"]
        m = c["models"]["D_RISK"]
        by_year_ok = np.mean([abs(v - 0.90) <= 0.05 for v in m["cov90_by_year"].values()]) >= 0.80
        cal = 0.87 <= m["pooled_cov90"] <= 0.93 and 0.45 <= m["pooled_cov50"] <= 0.55 and bool(by_year_ok)
        narrow = m["mean_width90"] <= c["models"]["B_HIST"]["mean_width90"]
        ok = (t["relative_improvement"] >= REL_MARGIN and t["stack"]["p_max"] < 0.025 and t["gate"]["status"] == "OK" and t["share_positive"] > 0.55 and t["years_positive"] >= 0.60 and cal and narrow)
        sup &= bool(ok)
        fut &= t["futility_upper95_relative"] < REL_MARGIN
        cal_ok &= cal
        detail[uni] = {"relative_improvement": t["relative_improvement"], "p": t["stack"]["p_max"], "share_positive": t["share_positive"], "years_positive": t["years_positive"], "cov90": m["pooled_cov90"], "cov50": m["pooled_cov50"],
                       "cov90_years_within_0.05": float(by_year_ok), "width90_vs_hist": [m["mean_width90"], c["models"]["B_HIST"]["mean_width90"]], "calibrated": bool(cal), "ok": bool(ok), "futility_upper95_relative": t["futility_upper95_relative"]}
    verdict = "DEVELOPMENT_SUPPORTIVE" if sup else ("MISCALIBRATED" if not cal_ok else ("FUTILE" if fut else "INCONCLUSIVE"))
    return {"verdict": verdict, "per_universe": detail}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    prereg = json.loads(PREREG.read_text())
    p = load_panel()
    D = len(p.dates)
    f = PF.compute(p)
    origins0 = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D]
    z = np.load(PIT / "v1_composite.npz")
    origins = [i for i in origins0 if str(i) in z.files][::STRIDE]
    log("panel", p.close.shape, "origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]])
    b = RS.Built(p)
    ylog = exec_log_returns(p)
    res = {"schema": "TR_LONG_V13_DISTRIBUTION", "prereg": PREREG.name, "prereg_sha256": prereg["sha256_of_body_without_hash"], "grade": "EXPLORATORY_HISTORICAL" if STRIDE == 1 else "MECHANICS_SMOKE_NOT_A_RESULT",
           "target": prereg["target"]["id"], "quantile_levels": QS.tolist(), "universes": {}}
    for uni in ("ALL", "PIT250"):
        res["universes"][uni] = run_universe(p, f, b, ylog, origins, uni)
        (OUT / "v13-results.json").write_text(json.dumps(res, indent=1, default=float))
    res["decision"] = decide(res)
    (OUT / "v13-results.json").write_text(json.dumps(res, indent=1, default=float))
    log("verdict", json.dumps(res["decision"], default=float)[:1500])


if __name__ == "__main__":
    main()
