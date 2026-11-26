#!/usr/bin/env python3
"""India VIX as an input of the registered named-stock return range (docs/forecasting/preregistration-long-v24-india-vix-range.json). Comparator D_RISK (= v13 / DIST_RISK_v1 model), candidate D_RISK_VIX (one extra ridge feature), eight shifted-VIX placebos.
STAGE 1 (always): D_RISK and the placebos, then the power gate (minimum detectable relative improvement from the placebo paired differences must be <= the margin in both universes). STAGE 2 only if the gate passes: the candidate.
Same rows, refits, quantile construction and inference as v13. EXPLORATORY_HISTORICAL; local files only. Output: private-data/research/v24/v24-results.json. TR_V24_STRIDE>1 = mechanics smoke test (own directory, never a result)."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import sys
import time

import numpy as np

ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from app.forecast import riskshadow as RS                # noqa: E402
import long_v13_distribution as V13                      # noqa: E402
from long_run import BASE                                # noqa: E402
from long_v3 import START, UStudy                        # noqa: E402
from pit_rescore import PIT, load_panel                  # noqa: E402

STRIDE = int(os.environ.get("TR_V24_STRIDE", "1"))
N_PLACEBO = int(os.environ.get("TR_V24_PLACEBOS", "8"))
OUT = BASE / ("v24" if STRIDE == 1 else "v24-smoke")
PREREG = ROOT / "docs/forecasting/preregistration-long-v24-india-vix-range.json"
MARGIN = 0.005
H, QS = V13.H, V13.QS


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def load_lvix(dates) -> np.ndarray:
    doc = json.load(gzip.open(BASE / "vix" / "india-vix.json.gz", "rt"))
    by = {dt.datetime.strptime(r["EOD_TIMESTAMP"], "%d-%b-%Y").strftime("%Y-%m-%d"): float(r["EOD_CLOSE_INDEX_VAL"]) for q in doc["requests"] for r in q["rows"]}
    v = np.array([by.get(d, np.nan) for d in dates])
    with np.errstate(all="ignore"):
        return np.where(np.isfinite(v) & (v > 0), np.log((v / 100.0) ** 2 / 252.0), np.nan)


class BuiltVix(RS.Built):
    """the registered risk-model arrays; `lvix` (length D) is appended as ONE extra ridge feature when given. Rows without an ORIGINAL VIX value are unusable for every variant so all variants score identical rows."""

    def __init__(self, panel, vix_mask: np.ndarray, lvix: np.ndarray | None):
        super().__init__(panel)
        if lvix is not None:
            self.F = np.concatenate([self.F, np.broadcast_to(lvix[None, :, None], self.F.shape[:2] + (1,))], axis=2)
        self.x_ok &= vix_mask[None, :]
        if lvix is not None:
            self.x_ok &= np.isfinite(self.F).all(axis=2)


def shifted(lvix: np.ndarray, shift: int) -> np.ndarray:
    span = np.where(np.isfinite(lvix))[0]
    out = np.full(len(lvix), np.nan)
    out[span] = np.roll(lvix[span], shift)
    return out


def score_rows(p, f, b, ylog, origins, uni: str) -> dict[int, dict]:
    """per-origin metrics of the ridge-scale range model (v13 rows of D_RISK on the v13 'clean' mask)."""
    D = len(p.dates)
    st = UStudy(p, f, "dev", D, uni, ())
    elig = np.zeros((len(p.tickers), D), dtype=bool)
    um = {}
    for i in origins:
        um[i] = st.universe_mask(i)
        elig[:, i] = um[i]
    rows: dict[int, dict] = {}
    refit_at, params, zr_q = None, None, None
    for i in origins:
        if refit_at is None or i - refit_at >= V13.REFIT:
            try:
                params = RS.fit_risk(b, elig, i, origins)
            except ValueError:
                continue
            refit_at = i
            zr = []
            for j in RS.train_origins(origins, i):
                m = elig[:, j] & b.x_ok[:, j] & b.clean[:, j] & np.isfinite(ylog[:, j])
                if not m.any():
                    continue
                fc = RS.predict_risk(params, b, elig, j)
                vr, ve = fc["RIDGE_RISK"][m], fc["EWMA"][m]
                good = np.isfinite(vr) & np.isfinite(ve) & (vr > 0) & (ve > 0)
                zr.append(ylog[m, j][good] / np.sqrt(H * vr[good]))
            zr_q = np.quantile(np.concatenate(zr), QS)
        if params is None:
            continue
        fc = RS.predict_risk(params, b, elig, i)
        y = ylog[:, i]
        hc = np.arange(max(0, i - 22 - V13.HIST_SPAN), i - 22 + 1)[::-1][::V13.HIST_STEP]
        nh = np.isfinite(ylog[:, hc]).sum(1)
        mask = um[i] & np.isfinite(y) & b.x_ok[:, i] & np.isfinite(fc["RIDGE_RISK"]) & np.isfinite(fc["EWMA"]) & (fc["RIDGE_RISK"] > 0) & (fc["EWMA"] > 0) & (nh >= V13.HIST_MIN) & b.clean[:, i]
        idx = np.where(mask)[0]
        if len(idx) < 100:
            continue
        rows[i] = V13.metrics(y[idx], np.sqrt(H * fc["RIDGE_RISK"][idx])[:, None] * zr_q[None, :])
    return rows


def compare(base: dict[int, dict], other: dict[int, dict], dates) -> dict | None:
    ois = sorted(set(base) & set(other))
    if len(ois) < 20:
        return None
    years = np.array([dates[i][:4] for i in ois])
    d = np.array([base[i]["pin"] - other[i]["pin"] for i in ois])
    bm = float(np.mean([base[i]["pin"] for i in ois]))
    out = V13.paired(d, bm, years)
    out["origins"] = len(ois)
    return out


def summary(rows: dict[int, dict], dates) -> dict:
    ois = sorted(rows)
    w = np.array([rows[i]["n"] for i in ois], dtype=float)
    years = np.array([dates[i][:4] for i in ois])
    return {"origins": len(ois), "mean_pinball": float(np.mean([rows[i]["pin"] for i in ois])), "pooled_cov90": float(np.average([rows[i]["cov90"] for i in ois], weights=w)), "pooled_cov50": float(np.average([rows[i]["cov50"] for i in ois], weights=w)),
            "mean_width90": float(np.mean([rows[i]["w90"] for i in ois])),
            "cov90_by_year": {y: float(np.average([rows[i]["cov90"] for i, yy in zip(ois, years) if yy == y], weights=[rows[i]["n"] for i, yy in zip(ois, years) if yy == y])) for y in sorted(set(years.tolist()))}}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    prereg = json.loads(PREREG.read_text())
    p = load_panel()
    D = len(p.dates)
    f = PF.compute(p)
    z = np.load(PIT / "v1_composite.npz")
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D and str(i) in z.files][::STRIDE]
    lvix = load_lvix(p.dates)
    vmask = np.isfinite(lvix)
    log("panel", p.close.shape, "origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]], "sessions with VIX", int(vmask.sum()))
    ylog = V13.exec_log_returns(p)
    res = {"schema": "TR_LONG_V24_INDIA_VIX_RANGE", "prereg": PREREG.name, "prereg_sha256": prereg["sha256_of_body_without_hash"], "grade": "EXPLORATORY_HISTORICAL" if STRIDE == 1 else "MECHANICS_SMOKE_NOT_A_RESULT", "margin_relative_pinball": MARGIN, "stage1": {}, "stage2": None}
    rng = np.random.default_rng(20261122)
    shifts = [int(rng.integers(250, 1501)) for _ in range(N_PLACEBO)]
    res["placebo_shifts_sessions"] = shifts
    b0 = BuiltVix(p, vmask, None)
    base, plc = {}, {}
    gate_ok = True
    for uni in ("ALL", "PIT250"):
        t0 = time.time()
        base[uni] = score_rows(p, f, b0, ylog, origins, uni)
        plc[uni] = []
        for k, s in enumerate(shifts):
            plc[uni].append(score_rows(p, f, BuiltVix(p, vmask, shifted(lvix, s)), ylog, origins, uni))
            log(uni, "placebo", k + 1, "of", len(shifts), "shift", s, f"{time.time() - t0:.0f}s")
        cmp_ = [compare(base[uni], r, p.dates) for r in plc[uni]]
        imps = [c["relative_improvement"] for c in cmp_]
        mdes = [c["mde_relative_80pct_one_sided_05"] for c in cmp_]
        ok = float(np.median(mdes)) <= MARGIN
        gate_ok &= ok
        res["stage1"][uni] = {"D_RISK": summary(base[uni], p.dates), "placebo_relative_improvements": imps, "placebo_mean": float(np.mean(imps)), "placebo_max": float(np.max(imps)), "placebo_sd": float(np.std(imps, ddof=1)),
                              "placebo_mde_relative_median": float(np.median(mdes)), "placebo_effective_n_median": float(np.median([c["effective_n"] for c in cmp_])), "gate_mde_le_margin": bool(ok)}
        (OUT / "v24-results.json").write_text(json.dumps(res, indent=1, default=float))
        log(uni, "stage 1: placebo gains", [round(x * 100, 3) for x in imps], "% | median MDE", round(float(np.median(mdes)) * 100, 3), "% | gate", ok)
    res["stage1_gate"] = "PASS" if gate_ok else "UNDERPOWERED"
    if not gate_ok:
        res["decision"] = {"verdict": "UNDERPOWERED", "note": "stage-1 power gate failed: the candidate was NOT fitted"}
        (OUT / "v24-results.json").write_text(json.dumps(res, indent=1, default=float))
        log("verdict UNDERPOWERED; candidate not fitted")
        return
    res["stage2"] = {}
    b1 = BuiltVix(p, vmask, lvix)
    detail, sup, fut = {}, True, True
    for uni in ("ALL", "PIT250"):
        cand = score_rows(p, f, b1, ylog, origins, uni)
        c = compare(base[uni], cand, p.dates)
        sb, sc = summary(base[uni], p.dates), summary(cand, p.dates)
        by_dev = lambda s_: float(np.mean([abs(v - 0.90) <= 0.05 for v in s_["cov90_by_year"].values()]))      # noqa: E731
        stress = {y: float((sb["cov90_by_year"][y] - 0.90)) for y in ("2013", "2018", "2020") if y in sb["cov90_by_year"]}
        stress_c = {y: float((sc["cov90_by_year"][y] - 0.90)) for y in ("2013", "2018", "2020") if y in sc["cov90_by_year"]}
        pl_max = res["stage1"][uni]["placebo_max"]
        crit = {"1_margin": c["relative_improvement"] >= MARGIN, "2_p_and_gate": c["stack"]["p_max"] < 0.025 and c["gate"]["status"] == "OK", "3_share_and_years": c["share_positive"] > 0.55 and c["years_positive"] >= 0.60,
                "4_calibration_and_width": 0.87 <= sc["pooled_cov90"] <= 0.93 and 0.45 <= sc["pooled_cov50"] <= 0.55 and by_dev(sc) >= 0.80 and sc["mean_width90"] <= 1.03 * sb["mean_width90"],
                "5_beats_every_placebo": c["relative_improvement"] > pl_max}
        sup &= all(crit.values())
        fut &= c["futility_upper95_relative"] < MARGIN
        res["stage2"][uni] = {"D_RISK_VIX": sc, "paired_vs_D_RISK": c, "criteria": {k: bool(v) for k, v in crit.items()}, "stress_year_coverage_minus_0.90": {"D_RISK": stress, "D_RISK_VIX": stress_c}}
        detail[uni] = {"relative_improvement": c["relative_improvement"], "p_max": c["stack"]["p_max"], "criteria": res["stage2"][uni]["criteria"]}
        (OUT / "v24-results.json").write_text(json.dumps(res, indent=1, default=float))
        log(uni, "candidate gain", round(c["relative_improvement"] * 100, 3), "% p", round(c["stack"]["p_max"], 4), "placebo max", round(pl_max * 100, 3), "%", res["stage2"][uni]["criteria"])
    res["decision"] = {"verdict": "DEVELOPMENT_SUPPORTIVE" if sup else ("FUTILE" if fut else "INCONCLUSIVE"), "per_universe": detail}
    (OUT / "v24-results.json").write_text(json.dumps(res, indent=1, default=float))
    log("verdict", res["decision"]["verdict"])


if __name__ == "__main__":
    main()
