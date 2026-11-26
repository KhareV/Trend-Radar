#!/usr/bin/env python3
"""Runs the pre-registered long-history study in stages (docs/forecasting/preregistration-long.json). Local files only; no network.

  validation : origins 2019-01 .. before 2023-01 (labels must end before the locked period). Chooses one setting per family on validation RankIC at 20 sessions, picks the ensemble, then WRITES AND HASHES
               frozen-choices.json. It never touches a session on or after 2023-01-02.
  locked     : refuses to run without frozen-choices.json. Evaluates once on origins 2023-01-02 .. (labels end before 2025-10-16). Nothing is tuned.
  exposed    : the recent already-seen year, reported separately and never as confirmation.
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.forecast import costs as C                                                    # noqa: E402
from app.forecast import longrun as LR                                                 # noqa: E402
from app.forecast import panelfeat as PF                                               # noqa: E402
from app.forecast.hindcast import Ledger, hac_mean, logit_fit_predict, verify_ledger   # noqa: E402
from app.forecast.hindcast import Data                                                 # noqa: E402
from app.forecast.hindcast_run import _simulate, rebalance_schedule                    # noqa: E402
from app.forecast.longhist import coverage_summary, load_store                         # noqa: E402
from app.forecast.v1_asof import composite_many                                        # noqa: E402

BASE = Path.home() / "Library/Application Support/TrendRadar/private-data/research"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def prereg_sha() -> str:
    import hashlib
    d = json.loads((ROOT / "docs/forecasting/preregistration-long.json").read_text())
    body = {k: v for k, v in d.items() if k != "sha256_of_body_without_hash"}
    calc = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()       # recomputed, not trusted
    if calc != d.get("sha256_of_body_without_hash"):
        raise SystemExit("the pre-registration file does not match its recorded hash")
    return calc


def code_and_store_digest(store: Path) -> dict:
    import hashlib
    h = hashlib.sha256()
    for name in ("longrun", "panelfeat", "longhist", "v1_asof", "hindcast", "hindcast_run", "costs"):
        h.update((ROOT / f"backend/app/forecast/{name}.py").read_bytes())
    man = store / "manifest.ndjson"
    return {"code_sha256": h.hexdigest(), "store_manifest_sha256": hashlib.sha256(man.read_bytes()).hexdigest() if man.exists() else None}


def load_all(store: Path):
    p = load_store(store)
    log("panel", coverage_summary(p))
    f = PF.compute(p)
    log("features computed; eligible per origin (median)", int(np.median(f["eligible"].sum(axis=0)[f["eligible"].sum(axis=0) > 0])))
    return p, f


def v1_cache(p, f, run: Path, lo: str) -> dict:
    fn = run / "v1_composite.npz"
    st = LR.Study(p, f, "setup", len(p.dates))
    origins = [i for i in st.origins if p.dates[i] >= lo]
    if fn.exists():
        z = np.load(fn)
        return {int(k): z[k] for k in z.files}
    log("v1 as-of composite at", len(origins), "origins (parallel)")
    out = composite_many(p, origins, workers=8)
    np.savez_compressed(fn, **{str(k): v for k, v in out.items()})
    return out


def model_specs(choice: dict | None):
    specs = {f"{k}": {"kind": "BASELINE", "name": k} for k in LR.BASELINES}
    specs["RANDOM_CONTROL"] = {"kind": "RANDOM"}
    specs["V1"] = {"kind": "V1"}
    return specs


def stage_validation(p, f, run: Path):
    probe = LR.Study(p, f, "setup", len(p.dates))
    st = LR.Study(p, f, "validation", probe.date_idx(LR.LOCKED_START))
    v1 = v1_cache(p, f, run, LR.VAL_START)
    h = 20
    origins = st.stage_origins(LR.VAL_START, st.stage_end, h)
    log("validation H20 origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]])
    specs = model_specs(None)
    for fam, grid in LR.GRIDS.items():
        for k, s in enumerate(grid):
            specs[f"{fam}#{k}"] = {"kind": fam, "setting": s}
    specs["ELASTICNET_SHUFFLED"] = {"kind": "ELASTICNET_SHUFFLED", "setting": {"alpha": 0.01, "l1": 0.5}}
    sc = st.scores(specs, h, origins, v1)
    um = {i: np.isfinite(v1[i]) for i in origins}                       # matched cohort: only securities v1 could score, for every model
    ics = LR.ic_series(st, sc, list(specs), origins, h, um)
    summ = {n: LR.summarise_ic(*ics[n], h) for n in specs}
    chosen = {}
    for fam in LR.GRIDS:
        best = max((k for k in range(len(LR.GRIDS[fam]))), key=lambda k: summ[f"{fam}#{k}"].get("mean_ic", -9))
        chosen[fam] = {"index": best, "setting": LR.GRIDS[fam][best], "validation_mean_ic_h20": summ[f"{fam}#{best}"].get("mean_ic")}
    ranked = sorted(chosen, key=lambda k: -(chosen[k]["validation_mean_ic_h20"] or -9))
    members = [k for k in ranked if (chosen[k]["validation_mean_ic_h20"] or 0) > 0][:3]
    log("chosen", {k: (v["index"], round(v["validation_mean_ic_h20"] or 0, 4)) for k, v in chosen.items()}, "ensemble", members)
    val = {"H20": {"summary": summ, "paired_vs_v1": {n: LR.paired(ics[n], ics["V1"], h) for n in specs if n != "V1"}}}
    # H5 / H60 with the chosen settings only
    final_specs = {**model_specs(None), **{fam: {"kind": fam, "setting": chosen[fam]["setting"]} for fam in chosen}, "ELASTICNET_SHUFFLED": specs["ELASTICNET_SHUFFLED"]}
    for hh in (5, 60):
        o2 = st.stage_origins(LR.VAL_START, st.stage_end, hh)
        s2 = st.scores(final_specs, hh, o2, v1)
        i2 = LR.ic_series(st, s2, list(final_specs), o2, hh, {i: np.isfinite(v1[i]) for i in o2})
        val[f"H{hh}"] = {"summary": {n: LR.summarise_ic(*i2[n], hh) for n in final_specs}}
    frozen = {"schema": "TR_FROZEN_CHOICES_V1", "frozen_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "prereg_sha256": prereg_sha(), "chosen": chosen, "ensemble_members": members,
              "validation_results_sha256": LR.sha_of(val), **code_and_store_digest(BASE / "history-max"), "validation_origins": [p.dates[origins[0]], p.dates[origins[-1]]], "trials": {"grid_fits": sum(len(g) for g in LR.GRIDS.values()), "families": list(LR.GRIDS)}}
    frozen["sha256"] = LR.sha_of({k: v for k, v in frozen.items()})
    (run / "validation-results.json").write_text(json.dumps(val, indent=1, sort_keys=True, default=float, allow_nan=False))
    (run / "frozen-choices.json").write_text(json.dumps(frozen, indent=1, sort_keys=True))
    log("validation done; choices frozen", frozen["sha256"][:12])


def ensemble_scores(sc: dict, members: list[str], origins: list[int]) -> dict:
    out = {}
    for i in origins:
        parts = []
        for m in members:
            s = sc.get((m, i))
            if s is not None:
                parts.append(PF.rank_norm_cols(s[:, None], np.isfinite(s))[:, 0])
        if len(parts) == len(members) and parts:
            out[("ENSEMBLE", i)] = np.nanmean(np.stack(parts), axis=0)
    return out


def track_b(st, origins, h, seed_base=0):
    from sklearn.ensemble import HistGradientBoostingClassifier
    rows = {"base": [], "logit": [], "hgb": []}
    cal = {"logit": [], "hgb": []}
    refit_at, models = None, None
    per = []
    for i in origins:
        if refit_at is None or i - refit_at >= LR.REFIT:
            refit_at = i
            tr = st.train(i, h, seed=i + h)
            models = None
            if tr is not None:
                X, _, yb, cx = tr
                Z = np.hstack([X, cx])
                clf = HistGradientBoostingClassifier(max_leaf_nodes=8, learning_rate=0.05, max_iter=80, min_samples_leaf=2000, l2_regularization=1.0, random_state=i)
                clf.fit(Z, yb)
                models = {"base": float(yb.mean()), "logit_w": None, "Z": Z, "yb": yb, "hgb": clf}
        if models is None:
            continue
        idx, Xr, ctx, _ = st.origin(i)
        y = st.label(i, h)[idx]
        ok = np.isfinite(y) & ~np.isnan(Xr[idx]).any(axis=1)
        if ok.sum() < 30:
            continue
        Zt = np.hstack([Xr[idx][ok], np.tile(ctx, (ok.sum(), 1))])
        yt = (y[ok] > 0).astype(float)
        p_lo = logit_fit_predict(models["Z"][:, :], models["yb"], Zt) if models["logit_w"] is None else None
        p_h = models["hgb"].predict_proba(Zt)[:, 1]
        per.append({"i": i, "base": float(np.mean((models["base"] - yt) ** 2)), "logit": float(np.mean((p_lo - yt) ** 2)), "hgb": float(np.mean((p_h - yt) ** 2)),
                    "p_logit": p_lo, "p_hgb": p_h, "y": yt, "base_rate": models["base"]})
    return per


def calib(per, key):
    p = np.concatenate([x[key] for x in per]); y = np.concatenate([x["y"] for x in per])
    z = np.log(np.clip(p, 1e-4, 1 - 1e-4) / (1 - np.clip(p, 1e-4, 1 - 1e-4)))
    A = np.column_stack([np.ones_like(z), z]); w = np.zeros(2)
    for _ in range(25):
        mu = 1 / (1 + np.exp(-np.clip(A @ w, -30, 30)))
        g = A.T @ (mu - y); Hh = A.T @ (A * (mu * (1 - mu))[:, None]) + 1e-9 * np.eye(2)
        w -= np.linalg.solve(Hh, g)
    return {"intercept": float(w[0]), "slope": float(w[1]), "n": int(len(y)), "mean_pred": float(p.mean()), "realised": float(y.mean())}


def stage_eval(p, f, run: Path, stage: str):
    frozen_path = run / "frozen-choices.json"
    if not frozen_path.exists():
        raise SystemExit("frozen-choices.json is missing: run the validation stage first (the locked stage never runs without frozen choices)")
    if (run / f"{stage}-results.json").exists():
        raise SystemExit(f"{stage}-results.json already exists: a locked/exposed stage is evaluated ONCE; use a fresh run directory (and say so) rather than overwrite")
    fr = json.loads(frozen_path.read_text())
    body = {k: v for k, v in fr.items() if k != "sha256"}
    if LR.sha_of(body) != fr["sha256"] or fr["prereg_sha256"] != prereg_sha():
        raise SystemExit("frozen-choices.json does not verify against itself / the pre-registration")
    probe = LR.Study(p, f, "x", 1)
    end = probe.date_idx(LR.EXPOSED_START) if stage == "locked" else len(p.dates)
    lo = LR.LOCKED_START if stage == "locked" else LR.EXPOSED_START
    st = LR.Study(p, f, stage, end)
    v1 = v1_cache(p, f, run, LR.VAL_START)
    specs = {**model_specs(None), **{fam: {"kind": fam, "setting": fr["chosen"][fam]["setting"]} for fam in fr["chosen"]}, "ELASTICNET_SHUFFLED": {"kind": "ELASTICNET_SHUFFLED", "setting": {"alpha": 0.01, "l1": 0.5}}}
    res = {"stage": stage, "frozen_sha256": fr["sha256"], "prereg_sha256": prereg_sha(), "horizons": {}}
    led_p, led_o = Ledger(run / f"{stage}-predictions.ndjson"), Ledger(run / f"{stage}-outcomes.ndjson")
    led_p.append({"kind": "HEADER", "tickers": list(p.tickers), "stage": stage, "evidence_grade": "RECONSTRUCTED_PRICE_HINDCAST", "frozen_sha256": fr["sha256"]})
    store_for_sim = {}
    for h in LR.HORIZONS:
        origins = st.stage_origins(lo, end, h)
        if len(origins) < 5:
            res["horizons"][f"H{h}"] = {"state": "NOT_EVALUABLE", "origins": len(origins)}
            continue
        log(stage, "H", h, "origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]])
        sc = st.scores(specs, h, origins, v1)
        sc.update(ensemble_scores(sc, fr["ensemble_members"], origins))
        names = sorted({n for n, _ in sc})
        ics = LR.ic_series(st, sc, names, origins, h, {i: np.isfinite(v1[i]) for i in origins})
        block = {"origins": len(origins), "first": p.dates[origins[0]], "last": p.dates[origins[-1]], "models": {}, "paired_vs_v1": {}, "paired_vs_MOM63": {}, "halves": {}}
        half = len(origins) // 2
        for n in names:
            block["models"][n] = LR.summarise_ic(*ics[n], h)
            if n != "V1":
                block["paired_vs_v1"][n] = LR.paired(ics[n], ics["V1"], h)
            if n not in ("MOM63", "V1"):
                block["paired_vs_MOM63"][n] = LR.paired(ics[n], ics["MOM63"], h)
            ia, ib = ics[n]
            block["halves"][n] = {"first_half_mean_ic": float(np.mean([x for i, x in zip(ia, ib) if i <= origins[half]])), "second_half_mean_ic": float(np.mean([x for i, x in zip(ia, ib) if i > origins[half]]))}
        res["horizons"][f"H{h}"] = block
        if stage == "locked" or stage == "exposed":
            for (n, i), s in sc.items():
                if n in ("V1", "MOM63", "RIDGE", "ELASTICNET", "GBT", "NN3", "ENSEMBLE", "RANDOM_CONTROL", "ELASTICNET_SHUFFLED") and h == 20:
                    keep = np.where(np.isfinite(s))[0]
                    pid = led_p.append({"kind": "PREDICTION", "model": n, "horizon": h, "origin_session": p.dates[i], "eligible_idx": keep.tolist(), "scores": [round(float(s[k]), 6) for k in keep], "frozen_sha256": fr["sha256"]})
                    led_o.append({"kind": "OUTCOME", "prediction_chain": pid, "model": n, "horizon": h, "origin_session": p.dates[i], "ic": float(ics[n][1][ics[n][0].index(i)]) if i in ics[n][0] else None})
        if h == 20:
            for (n, i), s in sc.items():
                store_for_sim[(n, 20, i)] = (s, f["tv"][:, i])
            tb = track_b(st, origins, h)
            if tb:
                bb = {k: float(np.mean([x[k] for x in tb])) for k in ("base", "logit", "hgb")}
                d = [x["base"] - x["hgb"] for x in tb]
                m_, se_, t_ = hac_mean(d, 3)
                res["track_b_h20"] = {"origins": len(tb), "mean_brier": bb, "brier_skill_hgb": 1 - bb["hgb"] / bb["base"], "brier_skill_logit": 1 - bb["logit"] / bb["base"], "paired_hgb_t_hac_overconfident": t_,
                                      "calibration_hgb": calib(tb, "p_hgb"), "calibration_logit": calib(tb, "p_logit"), "calibration_hgb_first_half": calib(tb[: len(tb) // 2], "p_hgb"), "calibration_hgb_second_half": calib(tb[len(tb) // 2:], "p_hgb")}
    # economics (H20 only)
    if store_for_sim:
        data = Data(p.dates, p.tickers, p.open, p.close, p.volume)
        o20 = st.stage_origins(lo, end, 20)
        sched = rebalance_schedule(o20, 20, end - 1)
        econ = {"rebalance_origins": [p.dates[i] for i in sched], "periods": len(sched), "scenarios": {}}
        for sc_id, scen in C.SCENARIOS.items():
            for k in (10, 20, 30):
                key = f"{sc_id}/K{k}"
                econ["scenarios"][key] = {}
                for m in ("V1", "MOM63", "RIDGE", "ELASTICNET", "GBT", "NN3", "ENSEMBLE", "RANDOM_CONTROL"):
                    if all((m, 20, i) in store_for_sim for i in sched):
                        store_m = {(m, 20, i): store_for_sim[(m, 20, i)] for i in sched} | {("MOM63", 20, i): store_for_sim[("MOM63", 20, i)] for i in sched}
                        econ["scenarios"][key][m] = _simulate(data, store_m, sched, m, scen, k, 20)
                ewk = {("MOM63", 20, i): store_for_sim[("MOM63", 20, i)] for i in sched}
                econ["scenarios"][key]["EW_UNIVERSE_net"] = _simulate(data, ewk, sched, "EW_UNIVERSE", scen, k, 20, ew_costs=True)
                econ["scenarios"][key]["EW_UNIVERSE_gross"] = _simulate(data, ewk, sched, "EW_UNIVERSE", scen, k, 20)
        bi = [st.date_idx(d) for d in econ["rebalance_origins"]]
        econ["nsei_price_index_reference_total_return"] = float(p.bench[bi[-1] + 21] / p.bench[bi[0] + 1] - 1) if bi else None
        res["economics"] = econ
    res["ledgers"] = {"predictions": {"records": led_p.count, "head_sha256": led_p.head}, "outcomes": {"records": led_o.count, "head_sha256": led_o.head}}
    (run / f"{stage}-results.json").write_text(json.dumps(res, indent=1, sort_keys=True, default=float, allow_nan=False))
    log(stage, "done")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=("validation", "locked", "exposed"), required=True)
    ap.add_argument("--store", type=Path, default=BASE / "history-max")
    ap.add_argument("--run", type=Path, required=True, help="run directory under private-data/research (created for validation, reused by later stages)")
    a = ap.parse_args()
    if not a.run.resolve().is_relative_to(BASE.resolve()):
        raise SystemExit("--run must be inside the private research directory")
    a.run.mkdir(parents=True, exist_ok=True)
    p, f = load_all(a.store)
    if a.stage == "validation":
        stage_validation(p, f, a.run)
    else:
        stage_eval(p, f, a.run, a.stage)


if __name__ == "__main__":
    main()
