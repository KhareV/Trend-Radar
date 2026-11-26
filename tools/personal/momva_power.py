#!/usr/bin/env python3
"""Development-only information-and-power screen for a PROSPECTIVE volatility-adjusted momentum candidate (queue item 2 of RESIDUAL_MOMENTUM_AND_QUEUE.md; task of 22 Nov 2026). No new score, window or parameter: C1 = mom12_1 / sd of the 231 formation-window daily returns, C0 = mom12_1,
the v16/v19 validity rules, the executable top-20 return M1 and the rank IC on both targets exactly as `long_v12_topselect.pick_metrics`. Computes the paired development series C1-C0 and C1-V1 and the number of weekly origins a prospective test would need.
Output: private-data/research/momva/power.json."""
from __future__ import annotations

import json
import sys

import numpy as np

ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import execsim as EX                   # noqa: E402
from app.forecast import inference as INF                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from long_run import BASE                                # noqa: E402
from long_v3 import START, UStudy                        # noqa: E402
from long_v12_topselect import pick_metrics              # noqa: E402
from long_v16_pathquality import Formation              # noqa: E402
from pit_rescore import PIT, load_panel                  # noqa: E402

MIN_FORM, MARGIN, DELTA_IC = 185, 0.0025, 0.03          # M1 margin of v12/v16/v19; delta_IC is the provisional value of FORECAST_VALIDATION_AND_PROMOTION_STANDARD.md section 4
Z80 = 1.645 + 0.84


def stats(d: np.ndarray, margin: float) -> dict:
    sd, neff = float(d.std(ddof=1)), INF.effective_n(d)
    ratio = neff / len(d)
    return {"n_origins": len(d), "mean": float(d.mean()), "sd": sd, "effective_n": neff, "effective_share": ratio, "margin": margin, "mde_80_one_sided_05_over_dev_window": float(Z80 * sd / np.sqrt(neff)),
            "upper95_one_sided_of_mean_over_dev_window": float(d.mean() + 1.645 * sd / np.sqrt(neff)), "weekly_origins_needed_for_80pct_power_at_margin": float((Z80 * sd / margin) ** 2 / ratio)}


def main() -> None:
    p = load_panel()
    D = len(p.dates)
    f = PF.compute(p)
    z = np.load(PIT / "v1_composite.npz")
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D and str(i) in z.files]
    FM = Formation(p.close)
    mom = f["X"]["mom12_1"]
    data = EX.ExecData(p.dates, p.open, p.close, p.raw_close, p.volume)
    out = {"schema": "TR_MOMVA_POWER_SCREEN", "origins": len(origins), "first": p.dates[origins[0]], "last": p.dates[origins[-1]], "margin_M1": MARGIN, "universes": {}}
    for uni in ("ALL", "PIT250"):
        st = UStudy(p, f, "dev", D, uni, ())
        sc = {"C0": {}, "C1": {}, "V1": {}}
        um = {}
        for t in origins:
            F = FM.at(t)
            valid = st.universe_mask(t) & np.isfinite(mom[:, t]) & (F["n"] >= MIN_FORM) & (F["big"] == 0) & np.isfinite(F["sd"]) & (F["sd"] > 0)
            um[t] = valid
            sc["C0"][t] = np.where(valid, mom[:, t], np.nan)
            sc["C1"][t] = np.where(valid, mom[:, t] / F["sd"], np.nan)
            sc["V1"][t] = np.where(valid & np.isfinite(z[str(t)]), z[str(t)], np.nan)
        pm = {k: pick_metrics(data, p.close, sc[k], um, origins) for k in sc}
        u = {}
        for a, b in (("C1", "C0"), ("C1", "V1")):
            common = sorted(set(pm[a]) & set(pm[b]))
            for key, nm in (("m1", "M1"), ("ic_cc", "IC_cc")):
                d = np.array([pm[a][i][key] - pm[b][i][key] for i in common])
                u[f"{a}-{b} {nm}"] = stats(d, MARGIN if key == "m1" else DELTA_IC)
        u["means"] = {k: float(np.mean([r["m1"] for r in v.values()])) for k, v in pm.items()}
        u["mean_picks_turnover_C1"] = float(np.mean([r["turnover"] for r in pm["C1"].values() if r["turnover"] is not None]))
        out["universes"][uni] = u
        print(uni, "done", flush=True)
    d = BASE / "momva"
    d.mkdir(parents=True, exist_ok=True)
    (d / "power.json").write_text(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    main()
