#!/usr/bin/env python3
"""Pre-registered final combination (docs/forecasting/preregistration-long-v7.json). Members chosen ONLY from origins whose labels end before 2019-01-01; evaluated from 2019-01-01 in separate periods and in the pooled 2023-onward block.
Equal-weight rank average; no fitted weights. Local files only."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR      # noqa: E402
from long_run import BASE, load_all         # noqa: E402
from long_v3 import UStudy                  # noqa: E402
import nn_eval as NE                        # noqa: E402

CUT = "2019-01-01"


def main(run: Path) -> None:
    fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
    p, f = load_all(BASE / "history-max")
    D = len(p.dates)
    neural, _ = NE.load_neural("base")
    scored = sorted(set.intersection(*[set(v) for v in neural.values()]))
    v1 = {int(k): v for k, v in np.load(sorted(BASE.glob("v3-*"))[-1] / "v1_composite.npz").items()}
    origins = [i for i in scored if i + 21 < D and i in v1]
    stall, st250 = UStudy(p, f, "dev", D, "ALL", ()), UStudy(p, f, "dev", D, "PIT250", ())
    comp = NE.comparators(p, f, fr, stall, origins, v1)
    sig = {"V1": comp["V1"], "ENSEMBLE": comp["ENSEMBLE"], **neural}
    cutidx = stall.date_idx(CUT)
    sel_origins = [i for i in origins if i + 21 < cutidx]
    um_all = {i: stall.universe_mask(i) & np.isfinite(v1[i]) for i in origins}

    def mean_ic(by, orgs, um):
        v = []
        for i in orgs:
            s = by.get(i)
            if s is None:
                continue
            m = um[i] & np.isfinite(s)
            ic = LR.spearman(np.where(m, s, np.nan), np.where(m, stall.label(i, 20), np.nan))
            if ic is not None:
                v.append(ic)
        return float(np.mean(v)) if v else float("nan")

    base_v1 = mean_ic(sig["V1"], sel_origins, um_all)
    members = ["ENSEMBLE", "V1"]
    selection = {"V1": base_v1, "ENSEMBLE": mean_ic(sig["ENSEMBLE"], sel_origins, um_all)}
    for a in ("SM", "SM_NOSTOCK", "SM_NOLIQ", "MASTER", "GRU", "DIVINE_STYLE"):
        selection[a] = mean_ic(sig[a], sel_origins, um_all)
        if selection[a] > base_v1:
            members.append(a)
    print("selection origins", len(sel_origins), "members", members, {k: round(v, 4) for k, v in selection.items()}, flush=True)
    combo = {}
    for i in origins:
        if all(i in sig[m] for m in members):
            parts = [NE.rk(sig[m][i], um_all[i]) for m in members]
            combo[i] = np.nanmean(np.stack(parts), axis=0)
    sig["FINAL_COMBO"] = combo
    ev_origins = [i for i in origins if p.dates[i] >= CUT]
    periods = {"2019_2022": (CUT, "2023-01-02"), "2023_2025_09": ("2023-01-02", LR.EXPOSED_START), "2025_10_onward": (LR.EXPOSED_START, "2100-01-01"), "POOLED_2023_onward": ("2023-01-02", "2100-01-01")}
    out = {"schema": "TR_FINAL_COMBO_V7", "prereg": "preregistration-long-v7.json", "members": members, "selection_mean_ic_ALL_before_2019": selection, "selection_origins": len(sel_origins), "universes": {}}
    for uname, ev in (("ALL", stall), ("PIT250", st250)):
        um = {i: ev.universe_mask(i) & np.isfinite(v1[i]) for i in origins}
        res = {}
        for pname, (lo, hi) in periods.items():
            orgs = [i for i in ev_origins if lo <= p.dates[i] < hi]
            ics = {}
            for n in ("V1", "ENSEMBLE", "FINAL_COMBO", *[m for m in members if m not in ("V1", "ENSEMBLE")]):
                idxs, vals = [], []
                for i in orgs:
                    s = sig[n].get(i)
                    if s is None:
                        continue
                    m = um[i] & np.isfinite(s)
                    ic = LR.spearman(np.where(m, s, np.nan), np.where(m, stall.label(i, 20), np.nan))
                    if ic is not None:
                        idxs.append(i)
                        vals.append(ic)
                if len(vals) >= 3:
                    ics[n] = (idxs, vals)
            if "FINAL_COMBO" not in ics:
                continue
            r = {"origins": len(orgs), "signals": {n: LR.summarise_ic(*v, 20) for n, v in ics.items()}, "uplift_vs_V1": LR.paired(ics["FINAL_COMBO"], ics["V1"], 20), "uplift_vs_ENSEMBLE": LR.paired(ics["FINAL_COMBO"], ics["ENSEMBLE"], 20)}
            yr = {}
            for nm in ("FINAL_COMBO", "V1", "ENSEMBLE"):
                d = {}
                for i, v in zip(*ics[nm]):
                    d.setdefault(p.dates[i][:4], []).append(v)
                yr[nm] = {y: float(np.mean(v)) for y, v in sorted(d.items())}
            r["yearly_mean_ic"] = yr
            r["share_years_positive_vs_V1"] = float(np.mean([yr["FINAL_COMBO"][y] > yr["V1"][y] for y in yr["FINAL_COMBO"] if y in yr["V1"]]))
            res[pname] = r
        out["universes"][uname] = res
        pr = res.get("POOLED_2023_onward")
        if pr:
            print(uname, "pooled 2023+: combo", round(pr["signals"]["FINAL_COMBO"]["mean_ic"], 4), "V1", round(pr["signals"]["V1"]["mean_ic"], 4), "ENS", round(pr["signals"]["ENSEMBLE"]["mean_ic"], 4),
                  "uplift vs V1", round(pr["uplift_vs_V1"]["mean_diff"], 4), "p", round(pr["uplift_vs_V1"]["p_conservative"], 3), "yrs+", round(pr["share_years_positive_vs_V1"], 2), flush=True)
    run.mkdir(parents=True, exist_ok=True)
    (run / "final-combo-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    np.savez_compressed(run / "final-combo-scores.npz", **{str(i): s for i, s in combo.items()})


if __name__ == "__main__":
    main(Path(sys.argv[1]))
