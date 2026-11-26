#!/usr/bin/env python3
"""Delivery-percentage feature study (docs/forecasting/preregistration-long-v6.json): the SAME frozen learners (settings from frozen-choices.json) with 18 vs 22 (delivery) and 30 (sector + delivery) features, walk-forward weekly origins from 2012,
trained and evaluated in ALL and in PIT250. Local files only."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR                      # noqa: E402
from app.forecast import panelfeat as PF                    # noqa: E402
from app.forecast import panelfeat_sector as PS             # noqa: E402
from app.forecast import delivery as DV                     # noqa: E402
from app.data.universe import load_universe                  # noqa: E402
from long_run import BASE, load_all, model_specs, ensemble_scores   # noqa: E402
from long_v3 import UStudy, FAMILIES, START, yearly          # noqa: E402


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class S22(UStudy):
    COLS = PF.FEATURES + DV.NEW_FEATURES
    FILL_NEUTRAL = DV.NEW_FEATURES


class S30(UStudy):
    COLS = PF.FEATURES + PS.NEW_FEATURES + DV.NEW_FEATURES
    FILL_NEUTRAL = PS.NEW_FEATURES + DV.NEW_FEATURES


def main(run: Path) -> None:
    fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
    p, f = load_all(BASE / "history-max")
    sec = {u.ticker: u.sector for u in load_universe()}
    sectors = [sec.get(t, "Unknown") for t in p.tickers]
    log("sectors", len(set(sectors)), "unknown", sum(s == "Unknown" for s in sectors))
    traded, deliv = DV.load_arrays(BASE / "nse-mto", p.dates, p.tickers)
    log("delivery coverage: share of (security, session) cells with a row, by year", {y: round(float(np.isfinite(traded[:, [k for k, d in enumerate(p.dates) if d[:4] == y]]).mean()), 3) for y in ("2012", "2016", "2020", "2024")})
    dvf = DV.compute(p, traded, deliv)
    f22 = {**f, "X": {**f["X"], **dvf}}
    f30 = {**f, "X": {**f["X"], **PS.compute(p, f, sectors), **dvf}}
    D = len(p.dates)
    run.mkdir(parents=True, exist_ok=True)
    v1 = {int(k): v for k, v in np.load(sorted(BASE.glob("v3-*"))[-1] / "v1_composite.npz").items()}
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D and i in v1]
    log("origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]])
    specs = {**{fam: {"kind": fam, "setting": fr["chosen"][fam]["setting"]} for fam in FAMILIES}, "V1": {"kind": "V1"}}
    out = {"schema": "TR_LONG_V6", "prereg": "preregistration-long-v6.json", "origins": len(origins), "first": p.dates[origins[0]], "last": p.dates[origins[-1]], "universes": {}}
    for uni in ("ALL", "PIT250"):
        ics, scs = {}, {}
        for tag, cls, feat in (("F18", UStudy, f), ("F22", S22, f22), ("F30", S30, f30)):
            st = cls(p, feat, "dev", D, uni, ())
            sc = st.scores(specs, 20, origins, v1)
            sc.update(ensemble_scores(sc, fr["ensemble_members"], origins))
            names = sorted({n for n, _ in sc})
            um = {i: st.universe_mask(i) & np.isfinite(v1[i]) for i in origins}
            ic = LR.ic_series(st, sc, names, origins, 20, um)
            for n in names:
                if n != "V1" or tag == "F18":
                    ics[(tag, n)] = ic[n]
            log(uni, tag, {n: round(float(np.mean(ic[n][1])), 4) for n in names})
        res = {"models": {f"{t}:{n}": LR.summarise_ic(*v, 20) for (t, n), v in ics.items()}, "yearly_mean_ic": {f"{t}:{n}": yearly(p, origins, {n: v})[n] for (t, n), v in ics.items()}, "paired_vs_F18": {}, "paired_vs_V1": {}}
        for tag in ("F22", "F30"):
            for n in [*FAMILIES, "ENSEMBLE"]:
                k = f"{tag}:{n}"
                res["paired_vs_F18"][k] = LR.paired(ics[(tag, n)], ics[("F18", n)], 20)
                ya, yb = res["yearly_mean_ic"][k], res["yearly_mean_ic"][f"F18:{n}"]
                res["paired_vs_F18"][k]["share_years_positive"] = float(np.mean([ya[y] > yb[y] for y in ya if y in yb]))
                res["paired_vs_V1"][k] = LR.paired(ics[(tag, n)], ics[("F18", "V1")], 20)
        out["universes"][uni] = res
        (run / "v6-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    log("done")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
