#!/usr/bin/env python3
"""Scores-only inventory for the buy/hold band (docs/forecasting/preregistration-exec-band-v1.json): how much of a cohort's top-20 is still inside a rank band at the next roll of the same sleeve chain. Uses ONLY the frozen scores and the universe masks of the origins: no price return, outcome or cost is read here, so this is an inventory and cannot be tuned on results.
Chain step = four consecutive weekly origins (about 20 sessions). Output: private-data/research/execband/band-inventory.json"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from long_run import BASE                                # noqa: E402
from long_v3 import START, UStudy                        # noqa: E402
from pit_rescore import PIT, load_panel                  # noqa: E402

N_NAMES, CHAINS, BANDS = 20, 4, (20, 30, 40, 60)


def ranks(sc: np.ndarray) -> np.ndarray:
    """1 = best; NaN scores unranked; ties by index (mergesort), the order the simulator uses."""
    r = np.full(len(sc), np.nan)
    ok = np.where(np.isfinite(sc))[0]
    order = ok[np.argsort(-sc[ok], kind="mergesort")]
    r[order] = np.arange(1, len(order) + 1)
    return r


def main() -> None:
    p = load_panel()
    D = len(p.dates)
    f = PF.compute(p)
    z = np.load(PIT / "v1_composite.npz")
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D and str(i) in z.files]
    mom = f["X"]["mom12_1"]
    out = {"schema": "TR_EXEC_BAND_INVENTORY", "scores_only": True, "origins": len(origins), "first": p.dates[origins[0]], "last": p.dates[origins[-1]], "chain_origins": CHAINS, "by": {}}
    for uni in ("ALL", "PIT250"):
        st = UStudy(p, f, "dev", D, uni, ())
        for sname in ("V1", "MOM12_1"):
            sc = {}
            for t in origins:
                um = st.universe_mask(t)
                v = z[str(t)] if sname == "V1" else mom[:, t]
                sc[t] = np.where(um & np.isfinite(v), v, np.nan)
            rk = {t: ranks(sc[t]) for t in origins}
            top = {t: set(np.where(rk[t] <= N_NAMES)[0].tolist()) for t in origins}
            rows = {b: [] for b in BANDS}
            valid_gone = []
            for j in range(CHAINS, len(origins)):
                a, b = origins[j - CHAINS], origins[j]
                prev = top[a]
                for B in BANDS:
                    rows[B].append(sum(1 for i in prev if rk[b][i] <= B) / N_NAMES)           # still inside the band at the next roll (NaN rank compares False)
                valid_gone.append(sum(1 for i in prev if not np.isfinite(rk[b][i])) / N_NAMES)   # no valid score at the roll
            out["by"][f"{sname}/{uni}"] = {"rolls": len(valid_gone), "mean_share_of_top20_inside_band": {str(B): float(np.mean(v)) for B, v in rows.items()}, "mean_share_without_valid_score_at_roll": float(np.mean(valid_gone)),
                                           "mean_valid_names_per_origin": float(np.mean([np.isfinite(sc[t]).sum() for t in origins]))}
            print(f"{sname}/{uni}", {str(B): round(float(np.mean(v)), 3) for B, v in rows.items()}, "no score:", round(float(np.mean(valid_gone)), 3), flush=True)
    d = BASE / "execband"
    d.mkdir(parents=True, exist_ok=True)
    (d / "band-inventory.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
