#!/usr/bin/env python3
"""Earnings pilot (docs/forecasting/preregistration-long-v11-earnings.json): F30 (price + sector + delivery, frozen learners) versus F38E (F30 + eight as-filed earnings features) on MATCHED observations, ALL and PIT250,
weekly origins from 2012. Verdict is mechanical (registered decision rule); everything else is a secondary report. Variants: primary, single-stamp delay +2 sessions, consolidated only. EXPLORATORY_HISTORICAL; local files
only. Output: <run>/v11-results.json."""
from __future__ import annotations

import gzip
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import delivery as DV                     # noqa: E402
from app.forecast import earnings as EA                     # noqa: E402
from app.forecast import execsim as EX                      # noqa: E402
from app.forecast import hindcast as HC                     # noqa: E402
from app.forecast import inference as INF                   # noqa: E402
from app.forecast import longrun as LR                      # noqa: E402
from app.forecast import panelfeat as PF                    # noqa: E402
from app.forecast import panelfeat_sector as PS             # noqa: E402
from app.data.universe import load_universe                  # noqa: E402
from long_run import BASE, load_all, ensemble_scores         # noqa: E402
from long_v3 import UStudy, FAMILIES, START                  # noqa: E402

MIN_MATCHED = 40
MARGIN = 0.010
EARN_DIR = Path(os.environ.get("TR_EARN_DIR") or BASE / "earnings")        # TR_EARN_DIR only for the mechanics smoke test with synthetic records


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class S30(UStudy):
    COLS = PF.FEATURES + PS.NEW_FEATURES + DV.NEW_FEATURES
    FILL_NEUTRAL = PS.NEW_FEATURES + DV.NEW_FEATURES


class S38(UStudy):
    COLS = PF.FEATURES + PS.NEW_FEATURES + DV.NEW_FEATURES + EA.FEATURES
    FILL_NEUTRAL = PS.NEW_FEATURES + DV.NEW_FEATURES + EA.FEATURES


def yearly_mean(p, idx, vals) -> dict:
    by: dict = {}
    for i, v in zip(idx, vals):
        by.setdefault(p.dates[i][:4], []).append(v)
    return {y: float(np.mean(v)) for y, v in sorted(by.items())}


def paired_stats(p, idx: list[int], d: np.ndarray) -> dict:
    ym = yearly_mean(p, idx, d)
    st = INF.conservative_stack(d, n_boot=1500, block_len=26)
    gate = INF.gate_p(d, INF.fast_p_max, reps=120)
    fut = INF.futility(d, MARGIN, 0.95, 26, 3000)
    return {"n": int(len(d)), "mean_diff": float(d.mean()), "sd": float(d.std(ddof=1)) if len(d) > 1 else None, "effective_n": INF.effective_n(d), "stack": st, "gate": gate, "futility": fut,
            "share_positive": float((d > 0).mean()), "yearly_mean_diff": ym, "share_years_positive": float(np.mean([v > 0 for v in ym.values()])) if ym else None}


def decision(res: dict) -> dict:
    out = {}
    for uni, r in res.items():
        s = r["ens_F38E_minus_F30"]
        if s.get("n", 0) < 30:
            out[uni] = {"status": "NOT_EVALUABLE", "reason": f"only {s.get('n', 0)} matched origins"}
            continue
        p_ok = s["gate"]["status"] == "OK" and s["stack"]["p_max"] < 0.025
        out[uni] = {"1_mean_ge_margin": bool(s["mean_diff"] >= MARGIN), "2_stack_p_lt_0.025_and_size_gate_ok": bool(p_ok), "3_share_positive_gt_0.55": bool(s["share_positive"] > 0.55),
                    "4_years_positive_ge_0.60": bool(s["share_years_positive"] is not None and s["share_years_positive"] >= 0.60), "futile": bool(s["futility"]["futile"])}
    if any(v.get("status") == "NOT_EVALUABLE" for v in out.values()):
        return {"verdict": "NOT_EVALUABLE", "per_universe": out}
    if any(v["futile"] for v in out.values()):
        verdict = "FUTILE"
    elif all(all(v[k] for k in v if k != "futile") for v in out.values()):
        verdict = "PROMISING_UNCONFIRMED"
    else:
        verdict = "NOT_SUPPORTED"
    return {"verdict": verdict, "per_universe": out}


def run_variant(name, p, f30, v1, origins, fr, specs, records, delay, scores30, label_study) -> dict:
    recs = [r for r in records if (name != "cons_only" or r["basis"] == "CONSOLIDATED")]
    e, cov = EA.compute(recs, p.tickers, p.dates, single_stamp_delay=delay)
    f38 = {**f30, "X": {**f30["X"], **e}}
    D = len(p.dates)
    res: dict = {}
    for uni in ("ALL", "PIT250"):
        st38 = S38(p, f38, "dev", D, uni, ())
        sc38 = st38.scores(specs, 20, origins, v1)
        sc38.update(ensemble_scores(sc38, fr["ensemble_members"], origins))
        sc30 = scores30[uni]
        um_full = {i: label_study[uni].universe_mask(i) & np.isfinite(v1[i]) for i in origins}
        matched = {i: um_full[i] & cov[:, i] for i in origins}
        og = [i for i in origins if matched[i].sum() >= MIN_MATCHED]
        r: dict = {"matched_origins": len(og), "first_matched_origin": p.dates[og[0]] if og else None, "last_matched_origin": p.dates[og[-1]] if og else None,
                   "coverage_by_year": {}}
        by: dict = {}
        for i in origins:
            n_el = int(um_full[i].sum())
            if n_el:
                by.setdefault(p.dates[i][:4], []).append(matched[i].sum() / n_el)
        r["coverage_by_year"] = {y: float(np.mean(v)) for y, v in sorted(by.items())}
        if len(og) < 3:
            res[uni] = {**r, "ens_F38E_minus_F30": {"n": len(og)}}
            continue
        names = sorted({n for n, _ in sc38})
        ic38 = LR.ic_series(st38, sc38, names, og, 20, matched)
        ic30 = LR.ic_series(label_study[uni], sc30, sorted({n for n, _ in sc30}), og, 20, matched)

        def diff(a, b):
            da, db = dict(zip(*a)), dict(zip(*b))
            common = sorted(set(da) & set(db))
            return common, np.array([da[i] - db[i] for i in common])
        fam = {}
        for n in [*FAMILIES, "ENSEMBLE"]:
            idx, d = diff(ic38[n], ic30[n])
            fam[n] = {"n": len(d), "mean_diff": float(d.mean()) if len(d) else None, "share_positive": float((d > 0).mean()) if len(d) else None, "mean_ic_F38E": float(np.mean(ic38[n][1])), "mean_ic_F30": float(np.mean(ic30[n][1]))}
        idx, d = diff(ic38["ENSEMBLE"], ic30["ENSEMBLE"])
        r["ens_F38E_minus_F30"] = paired_stats(p, idx, d)
        r["per_family"] = fam
        idx_v, d_v = diff(ic38["ENSEMBLE"], ic30["V1"])
        r["ens_F38E_minus_V1"] = {"n": len(d_v), "mean_diff": float(d_v.mean()), "stack_p_max": INF.conservative_stack(d_v, n_boot=1000, block_len=26)["p_max"]}
        idx_b, d_b = diff(ic30["ENSEMBLE"], ic30["V1"])
        r["ens_F30_minus_V1"] = {"n": len(d_b), "mean_diff": float(d_b.mean())}
        # each earnings feature alone: matched rank IC against y_stat at H20
        fe = {}
        for k in EA.FEATURES:
            vals = []
            for i in og:
                y = label_study[uni].label(i, 20)
                m = matched[i] & np.isfinite(e[k][:, i]) & np.isfinite(y)
                s = HC.spearman(np.where(m, e[k][:, i], np.nan), np.where(m, y, np.nan))
                if s is not None:
                    vals.append(s)
            fe[k] = {"n": len(vals), "mean_ic": float(np.mean(vals)) if vals else None, "share_positive": float(np.mean(np.array(vals) > 0)) if vals else None}
        r["single_feature_ic"] = fe
        res[uni] = r
        log(name, uni, "matched origins", len(og), "ENS diff", round(r["ens_F38E_minus_F30"]["mean_diff"], 4), "p_max", round(r["ens_F38E_minus_F30"]["stack"]["p_max"], 4), "gate", r["ens_F38E_minus_F30"]["gate"]["status"])
        if name == "primary":
            r["executable"] = executable(p, sc38, sc30, v1, matched, og)
    return {"coverage_overall": float(cov.sum() / max(1, cov.size)), "records_used": len(recs), "universes": res, "decision": decision(res)}


def executable(p, sc38, sc30, v1, matched, og) -> dict:
    data = EX.ExecData(p.dates, p.open, p.close, p.raw_close, p.volume)
    cfg = EX.ExecConfig(capital=25e5, n_names=20, slippage_bps_per_side=10.0, start=og[0])
    cand = {"V1": {i: np.where(matched[i], v1[i], np.nan) for i in og}, "ENS_F30": {i: np.where(matched[i], sc30[("ENSEMBLE", i)], np.nan) for i in og if ("ENSEMBLE", i) in sc30},
            "ENS_F38E": {i: np.where(matched[i], sc38[("ENSEMBLE", i)], np.nan) for i in og if ("ENSEMBLE", i) in sc38}}
    runs = {k: EX.simulate(data, s, matched, cfg) for k, s in cand.items()}
    first = max(r["first_session"] for r in runs.values())
    end = min(int(np.where(np.isfinite(r["nav"]))[0].max()) for r in runs.values())
    out = {"first": p.dates[first], "last": p.dates[end], "annualised_net": {}, "paired": {}}
    ret = {k: np.diff(r["nav"][first:end + 1]) / r["nav"][first:end] for k, r in runs.items()}
    for k, r in runs.items():
        nv = r["nav"][first:end + 1]
        out["annualised_net"][k] = float((nv[-1] / nv[0]) ** (252.0 / max(len(nv) - 1, 1)) - 1.0)
    for a, b in (("ENS_F38E", "ENS_F30"), ("ENS_F38E", "V1"), ("ENS_F30", "V1")):
        d = ret[a] - ret[b]
        out["paired"][f"{a} minus {b}"] = {"annualised_diff": float(d.mean() * 252), "ci95_annualised": [float(x * 252) for x in INF.block_ci_mean(d, 0.95, 63, 2000)]}
    return out


def main(run: Path) -> None:
    prereg = json.loads((ROOT / "docs/forecasting/preregistration-long-v11-earnings.json").read_text())
    fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
    p, f = load_all(BASE / "history-max")
    run.mkdir(parents=True, exist_ok=True)
    records = json.loads(gzip.decompress((EARN_DIR / "records.json.gz").read_bytes()))
    log("records", len(records), "usable", sum(1 for r in records if EA.usable(r)))
    sec = {u.ticker: u.sector for u in load_universe()}
    sectors = [sec.get(t, "Unknown") for t in p.tickers]
    traded, deliv = DV.load_arrays(BASE / "nse-mto", p.dates, p.tickers)
    base30 = {**f["X"], **PS.compute(p, f, sectors), **DV.compute(p, traded, deliv)}
    f30 = {**f, "X": base30}
    D = len(p.dates)
    v1 = {int(k): v for k, v in np.load(sorted(BASE.glob("v3-*"))[-1] / "v1_composite.npz").items()}
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D and i in v1]
    smoke = os.environ.get("TR_V11_SMOKE_RANGE")                  # mechanics check ONLY ("YYYY-MM-DD:YYYY-MM-DD"): output goes to a scratch directory and is never read as a result
    if smoke:
        lo, hi = smoke.split(":")
        origins = [i for i in origins if lo <= p.dates[i] <= hi]
    specs = {**{fam: {"kind": fam, "setting": fr["chosen"][fam]["setting"]} for fam in FAMILIES}, "V1": {"kind": "V1"}}
    out = {"schema": "TR_LONG_V11_EARNINGS", "prereg": "preregistration-long-v11-earnings.json", "prereg_sha256": prereg["sha256_of_body_without_hash"], "parser": EA.PARSER_VERSION, "origins": len(origins), "variants": {}}
    study = {u: S30(p, f30, "dev", D, u, ()) for u in ("ALL", "PIT250")}
    scores30 = {}
    for u, st in study.items():
        sc = st.scores(specs, 20, origins, v1)
        sc.update(ensemble_scores(sc, fr["ensemble_members"], origins))
        scores30[u] = sc
        log("F30 scored", u)
    for name, delay in (("primary", 0), ("delay2", 2), ("cons_only", 0)):
        out["variants"][name] = run_variant(name, p, f30, v1, origins, fr, specs, records, delay, scores30, study)
        (run / "v11-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
        log(name, "verdict", out["variants"][name]["decision"]["verdict"])
    out["verdict"] = out["variants"]["primary"]["decision"]["verdict"]
    (run / "v11-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    log("done", out["verdict"])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
