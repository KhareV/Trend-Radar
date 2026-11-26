"""Reproducible P18 false-adoption calibration; never investment validation.

Run from the repository root:  backend/.venv312/bin/python tools/p18_calibration.py OUTPUT.json [--worlds N] [--workers K] [--cells NAME_SUBSTRING]

Each world runs the REAL P18 search -> selection -> locked-test code (candidates.service._run_trial/_select/_evaluate_test) on an archive-free synthetic panel. Null worlds contain NO
predictable relation between the factors and the forward labels; the claim measured is the share of null worlds that reach UNVERIFIED_SHADOW_ONLY (a false adoption) with a Wilson 95%
upper bound, plus the share of alternative worlds that do (descriptive power). Worlds that share a cell share a seed schedule; these are not independent empirical studies. No p-value or
confidence interval is produced by P18, so nothing here validates an estimator, a real alpha or an investment result.
"""
import json
import math
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

CELLS = [("null_iid", dict(kind="iid", signal=0.0), dict(horizon=5, every=5)), ("null_overlap10", dict(kind="iid", signal=0.0), dict(horizon=10, every=5)),
         ("null_ar08", dict(kind="ar08", signal=0.0), dict(horizon=5, every=5)), ("null_heavy_t3", dict(kind="heavy_t3", signal=0.0), dict(horizon=5, every=5)),
         ("null_sector_shock", dict(kind="sector_shock", signal=0.0), dict(horizon=5, every=5)), ("null_regime_shift", dict(kind="regime", signal=0.0), dict(horizon=5, every=5)), ("null_persistent_factors_and_listing_effects", dict(kind="persistent_null", signal=0.0), dict(horizon=5, every=5)),
         ("null_persistent_rho0.99_drift0.4", dict(kind="persistent_null", signal=0.0, rho=0.99, drift_sd=0.4), dict(horizon=5, every=5)),
         ("null_persistent_rho0.999_drift0.6", dict(kind="persistent_null", signal=0.0, rho=0.999, drift_sd=0.6), dict(horizon=5, every=5)),
         ("null_persistent_sector_level_cross_section_only", dict(kind="persistent_null", signal=0.0, rho=0.999, drift_sd=0.6, sector_level=True), dict(horizon=5, every=5, cohort={"sector_policy": "CROSS_SECTION_ONLY"})),
         ("null_persistent_sector_level_sector_relative", dict(kind="persistent_null", signal=0.0, rho=0.999, drift_sd=0.6, sector_level=True), dict(horizon=5, every=5)),
         ("null_persistent_long_window_rho0.999_sector_relative", dict(kind="persistent_null", signal=0.0, rho=0.999, drift_sd=0.6, sessions=700), dict(sessions=700, test=350, cohort={"sector_policy": "SECTOR_RELATIVE", "min_cohort_size": 5})),
         ("null_persistent_long_window_rho0.999_cross_section_only", dict(kind="persistent_null", signal=0.0, rho=0.999, drift_sd=0.6, sessions=700), dict(sessions=700, test=350, cohort={"sector_policy": "CROSS_SECTION_ONLY", "min_cohort_size": 5})),
         ("null_persistent_long_window_rho0.995_cross_section_only_sector_level", dict(kind="persistent_null", signal=0.0, rho=0.995, drift_sd=0.6, sector_level=True, sessions=700), dict(sessions=700, test=350, cohort={"sector_policy": "CROSS_SECTION_ONLY", "min_cohort_size": 5})),
         ("alt_signal_0.10", dict(kind="iid", signal=0.10), dict(horizon=5, every=5)), ("alt_signal_0.25", dict(kind="iid", signal=0.25), dict(horizon=5, every=5)),
         ("alt_overlap10_signal_0.25", dict(kind="iid", signal=0.25), dict(horizon=10, every=5))]


def wilson_upper(k, n, z=1.959964):
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    return (p + z * z / (2 * n) + z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d


def one(args):
    cell, world, specargs, seed = args
    from tests import p18_synth as SY
    out = SY.run_pipeline(SY.make_spec(**specargs), seed=seed, **world)
    return cell, out["state"], out["selection"]["reasons"] if not out["selection"]["selected"] else out["test"]["adoption"].get("failed", []) + out["test"]["adoption"].get("blocked", [])


def main():
    path = Path(sys.argv[1])
    worlds = int(sys.argv[sys.argv.index("--worlds") + 1]) if "--worlds" in sys.argv else 150
    workers = int(sys.argv[sys.argv.index("--workers") + 1]) if "--workers" in sys.argv else 4
    seed_start = int(sys.argv[sys.argv.index("--seed-start") + 1]) if "--seed-start" in sys.argv else 910000
    only = sys.argv[sys.argv.index("--cells") + 1] if "--cells" in sys.argv else ""
    jobs = [(name, world, specargs, seed_start + i) for name, world, specargs in CELLS if only in name for i in range(worlds)]
    with Pool(workers) as pool:
        results = pool.map(one, jobs, chunksize=4)
    cells = {}
    for name, state, reasons in results:
        c = cells.setdefault(name, {"worlds": 0, "states": {}, "reasons": {}})
        c["worlds"] += 1
        c["states"][state] = c["states"].get(state, 0) + 1
        for r in reasons:
            c["reasons"][r] = c["reasons"].get(r, 0) + 1
    for name, c in cells.items():
        k = c["states"].get("UNVERIFIED_SHADOW_ONLY", 0)
        c.update(adopted=k, adoption_rate=k / c["worlds"], wilson95_upper=wilson_upper(k, c["worlds"]), kind="NULL" if name.startswith("null") else "ALTERNATIVE")
    path.write_text(json.dumps({"worlds_per_cell": worlds, "cells": cells, "interpretation": "false-adoption rate in NULL worlds with Wilson 95% upper bound; ALTERNATIVE rows are descriptive power only"}, indent=1, sort_keys=True))
    print(json.dumps({k: (v["adopted"], v["worlds"], round(v["wilson95_upper"], 4)) for k, v in sorted(cells.items())}))


if __name__ == "__main__":
    main()
