#!/usr/bin/env python3
"""Evaluates the neural candidates of docs/forecasting/preregistration-long-v4.json against frozen v1 and the earlier learned models (main venv; local files only). Weights of combinations are equal and fixed;
nothing is selected on any result. Universes: ALL (as-of eligible survivors, matched to securities v1 can score) and PIT250 (as-of top-250 by traded value)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR      # noqa: E402
from long_run import BASE, load_all, model_specs, ensemble_scores   # noqa: E402
from long_v3 import UStudy, FAMILIES        # noqa: E402

NN = BASE / "nn"
ARCHS = ("SM", "SM_NOSTOCK", "SM_NOLIQ", "MASTER", "GRU", "DIVINE_STYLE")
PERIODS = {"A_2013_2018": ("2000-01-01", "2019-01-01"), "B_2019_2022": ("2019-01-01", "2023-01-02"), "C_2023_2025_09": ("2023-01-02", LR.EXPOSED_START), "D_exposed": (LR.EXPOSED_START, "2100-01-01")}


def rk(s: np.ndarray, m: np.ndarray) -> np.ndarray:
    from scipy.stats import rankdata
    out = np.full(s.shape, np.nan)
    ok = m & np.isfinite(s)
    if ok.sum() > 2:
        out[ok] = (rankdata(s[ok]) - 0.5) / ok.sum() - 0.5
    return out


def load_neural(profile: str = "base") -> tuple[dict[str, dict[int, np.ndarray]], dict[str, dict[int, list[np.ndarray]]]]:
    avg, seeds = {}, {}
    for a in ARCHS:
        fn = NN / ("scores" if profile == "base" else "scores_long") / f"{a}.npz"
        if not fn.exists():
            continue
        z = np.load(fn)
        sc, origins = z["scores"], z["origins"]
        avg[a], seeds[a] = {}, {}
        for k, i in enumerate(origins):
            if np.isfinite(sc[:, k]).any():
                seeds[a][int(i)] = [sc[s, k] for s in range(sc.shape[0])]
                avg[a][int(i)] = np.nanmean(sc[:, k], axis=0)
    return avg, seeds


def period_of(d: str) -> str:
    for n, (lo, hi) in PERIODS.items():
        if lo <= d < hi:
            return n
    return "?"


def comparators(p, f, fr, stall, origins, v1) -> dict[str, dict[int, np.ndarray]]:
    """earlier frozen learners + baselines on the weekly origins, trained in ALL; cached because it is deterministic and slow (digest = origins + frozen hash)."""
    import hashlib
    key = hashlib.sha256((fr["sha256"] + str(origins[0]) + str(origins[-1]) + str(len(origins))).encode()).hexdigest()[:16]
    fn = NN / f"comparators-{key}.npz"
    if fn.exists():
        z = np.load(fn)
        out: dict[str, dict[int, np.ndarray]] = {}
        for k in z.files:
            n, i = k.rsplit("|", 1)
            out.setdefault(n, {})[int(i)] = z[k]
        return out
    specs = {**model_specs(None), **{fam: {"kind": fam, "setting": fr["chosen"][fam]["setting"]} for fam in FAMILIES}}
    sc = stall.scores(specs, 20, origins, v1)
    sc.update(ensemble_scores(sc, fr["ensemble_members"], origins))
    out = {}
    for (n, i), s in sc.items():
        out.setdefault(n, {})[i] = s
    np.savez_compressed(fn, **{f"{n}|{i}": s for n, by in out.items() for i, s in by.items()})
    return out


def main(run: Path, profile: str = "base") -> None:
    fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
    p, f = load_all(BASE / "history-max")
    D = len(p.dates)
    z = np.load(NN / "inputs.npz", allow_pickle=False)
    neural, seeds = load_neural(profile)
    if not neural:
        raise SystemExit("no neural scores found")
    scored = sorted(set.intersection(*[set(v) for v in neural.values()]))
    origins = [i for i in scored if i + 21 < D]
    v1 = {int(k): v for k, v in np.load(sorted(BASE.glob("v3-*"))[-1] / "v1_composite.npz").items()}
    stall, st250 = UStudy(p, f, "dev", D, "ALL", ()), UStudy(p, f, "dev", D, "PIT250", ())
    origins = [i for i in origins if i in v1]
    print("origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]], flush=True)
    # comparators on the same weekly origins (earlier frozen settings, trained on ALL)
    comp = comparators(p, f, fr, stall, origins, v1)
    sig: dict[str, dict[int, np.ndarray]] = {**{n: comp[n] for n in ("V1", "MOM12_1", "MOM63", "RANDOM_CONTROL", "RIDGE", "ENSEMBLE") if n in comp}, **neural}
    # equal-weight rank-average combinations (fixed in the pre-registration)
    allnn = [a for a in ("SM", "MASTER", "GRU", "DIVINE_STYLE") if a in neural]
    def combo(names):
        out = {}
        for i in origins:
            parts = [rk(sig[n][i], stall.universe_mask(i) & np.isfinite(v1[i])) for n in names if i in sig[n]]
            if len(parts) == len(names):
                out[i] = np.nanmean(np.stack(parts), axis=0)
        return out
    sig["COMBO_ENS_V1"] = combo(["ENSEMBLE", "V1"])
    sig["COMBO_ALLNN_ENS_V1"] = combo(["ENSEMBLE", "V1", *allnn])
    sig["COMBO_ALLNN"] = combo(allnn)
    out: dict = {"schema": "TR_NN_V4", "prereg": "preregistration-long-v4.json", "profile": profile, "origins": len(origins), "first": p.dates[origins[0]], "last": p.dates[origins[-1]], "universes": {}}
    for uname, ev in (("ALL", stall), ("PIT250", st250)):
        um = {i: ev.universe_mask(i) & np.isfinite(v1[i]) for i in origins}
        res: dict = {"signals": {}, "paired_vs_v1": {}, "paired_vs_ensemble": {}, "yearly_mean_ic": {}, "period_mean_ic": {}, "seed_mean_ic": {}}
        ics = {}
        for n, by in sig.items():
            idxs, vals = [], []
            for i in origins:
                s = by.get(i)
                if s is None:
                    continue
                m = um[i] & np.isfinite(s)
                y = stall.label(i, 20)
                ic = LR.spearman(np.where(m, s, np.nan), np.where(m, y, np.nan))
                if ic is not None:
                    idxs.append(i)
                    vals.append(ic)
            if len(vals) >= 3:
                ics[n] = (idxs, vals)
                res["signals"][n] = LR.summarise_ic(idxs, vals, 20)
                yr = {}
                for i, v in zip(idxs, vals):
                    yr.setdefault(p.dates[i][:4], []).append(v)
                res["yearly_mean_ic"][n] = {y_: float(np.mean(v)) for y_, v in sorted(yr.items())}
                pr = {}
                for i, v in zip(idxs, vals):
                    pr.setdefault(period_of(p.dates[i]), []).append(v)
                res["period_mean_ic"][n] = {k: {"mean": float(np.mean(v)), "n": len(v)} for k, v in sorted(pr.items())}
        for n in ics:
            if n != "V1" and "V1" in ics:
                pv = LR.paired(ics[n], ics["V1"], 20)
                pv["share_years_positive"] = None
                yrs_n, yrs_v = res["yearly_mean_ic"][n], res["yearly_mean_ic"]["V1"]
                common = [y_ for y_ in yrs_n if y_ in yrs_v]
                if common:
                    pv["share_years_positive"] = float(np.mean([yrs_n[y_] > yrs_v[y_] for y_ in common]))
                res["paired_vs_v1"][n] = pv
            if n != "ENSEMBLE" and "ENSEMBLE" in ics:
                res["paired_vs_ensemble"][n] = LR.paired(ics[n], ics["ENSEMBLE"], 20)
        for a, by in seeds.items():
            res["seed_mean_ic"][a] = []
            for sd in range(3):
                vals = []
                for i in origins:
                    if i not in by:
                        continue
                    s = by[i][sd]
                    m = um[i] & np.isfinite(s)
                    ic = LR.spearman(np.where(m, s, np.nan), np.where(m, stall.label(i, 20), np.nan))
                    if ic is not None:
                        vals.append(ic)
                res["seed_mean_ic"][a].append(float(np.mean(vals)) if vals else None)
        rng = np.random.default_rng(4)
        means = []
        for _ in range(100):
            ls = []
            for i in origins[::2]:
                s = np.where(um[i], rng.standard_normal(len(p.tickers)), np.nan)
                ic = LR.spearman(s, np.where(um[i], stall.label(i, 20), np.nan))
                if ic is not None:
                    ls.append(ic)
            means.append(float(np.mean(ls)))
        res["random_score_mean_ic_p99"] = float(np.percentile(means, 99))
        out["universes"][uname] = res
        print(uname, {k: round(v["mean_ic"], 4) for k, v in res["signals"].items()}, flush=True)
    run.mkdir(parents=True, exist_ok=True)
    (run / f"nn-results-{profile}.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "base")
