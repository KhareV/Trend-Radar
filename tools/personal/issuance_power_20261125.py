#!/usr/bin/env python3
"""ISSUANCE_POWER_20261125: power of the v11/v15 ranking decision rule for the net-share-issuance increment, from pre-existing comparator
diagnostics only (no issuance forward return is read). Normal approximation for the paired mean IC difference over origins.

Comparator diagnostics (outcome results of OTHER, already-run studies):
  OPT_A1 primary gain: 95% block CI half-width 0.0058 over 407 origins -> SE 0.00296 -> sigma_eff = SE * sqrt(407) = 0.0597
  SHP_A1 primary gain: 95% block CI [-0.015, +0.003] over 251 origins -> SE 0.00459 -> sigma_eff = 0.0727
Conservative-p inflation k (the decision uses inference.conservative_stack, more conservative than the block CI):
  OPT_A1 top-20 gain: CI-SE z 2.71 vs conservative p 0.0127 (z 2.24) -> k = 1.21;  A1 STACK IC: z 3.81 vs p 0.0023 (z 2.83) -> k = 1.35
Quarterly-repeat design effect on the variance of the mean for quarterly-sourced origins: 1.0 (none) or 1.5 (sensitivity).

Quantities (one-sided 2.5% test as in v11):
  P_reject0   = P(mean > 1.96 k SE)
  P_v11       = P(mean >= 0.010 and mean > 1.96 k SE)          (upper bound: v11's share-positive and calendar-year conditions ignored)
  P_lb_gt_m   = P(mean - 1.96 k SE > 0.010)
  P_futile    = P(mean + 1.645 SE < 0.010)                       (v11 futility: one-sided 95% upper bound below the margin)"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

R = trhome.research()
OUT = R / "issuance-decision-20261125"
SIGMA = {"OPT_A1": 0.00296 * np.sqrt(407), "SHP_A1": 0.00459 * np.sqrt(251)}
K = (1.0, 1.21, 1.35)
DELTAS = (0.0, 0.004, 0.010, 0.015, 0.020, 0.030)
M = 0.010


def table(n_daily, n_qtr, deff_q, sigma, k):
    n_eff = n_daily + n_qtr / deff_q
    se = sigma / np.sqrt(n_eff)
    out = {}
    for d in DELTAS:
        crit = 1.96 * k * se
        out[d] = {"P_reject0": 1 - norm.cdf((crit - d) / se), "P_v11": 1 - norm.cdf((max(M, crit) - d) / se),
                  "P_lb_gt_margin": 1 - norm.cdf((M + crit - d) / se), "P_futile": norm.cdf((M - 1.645 * se - d) / se)}
    mde = {"reject0_80": (1.96 * k + 0.8416) * se, "v11_80": max(M, 1.96 * k * se) + 0.8416 * se, "lb_gt_margin_80": M + (1.96 * k + 0.8416) * se}
    return se, n_eff, out, mde


def main():
    per = pd.read_csv(OUT / "origins.csv", index_col=0)
    ok = per[per.usable >= 40]
    n_dd = int((ok.regime == "DAILY_DAILY").sum())
    n_br = int((ok.regime == "BRIDGE_DAILY_NOW_QTR_OLD").sum())
    n_qq = int((ok.regime == "QTR_QTR").sum())
    scen = {"daily_only": (n_dd, 0), "actual_mixed": (n_dd + n_br, n_qq), "all_407_if_history_existed": (407, 0)}
    rows = []
    for name, (nd, nq) in scen.items():
        for deff in ((1.0, 1.5) if nq else (1.0,)):
            for sname, sig in SIGMA.items():
                for k in K:
                    se, ne, tab, mde = table(nd, nq, deff, sig, k)
                    for d, v in tab.items():
                        rows.append({"scenario": name, "origins": nd + nq, "qtr_origins": nq, "deff_qtr": deff, "sigma_source": sname, "k": k, "n_eff": round(ne, 1),
                                     "SE": round(se, 4), "delta": d, **{kk: round(vv, 3) for kk, vv in v.items()},
                                     "MDE80_reject0": round(mde["reject0_80"], 4), "MDE80_v11": round(mde["v11_80"], 4), "MDE80_lb_gt_margin": round(mde["lb_gt_margin_80"], 4)})
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "power.csv", index=False)
    key = df[(df.k.isin([1.0, 1.35])) & (df.deff_qtr == df.groupby("scenario").deff_qtr.transform("max"))]
    print(json.dumps({"origins": {"daily_daily_ge40": n_dd, "bridge_ge40": n_br, "qtr_qtr_ge40": n_qq}}, indent=1))
    print(key.to_string(index=False))


if __name__ == "__main__":
    main()
