#!/usr/bin/env python3
"""POINT_COMBO_C1 certification: proxy-label sensitivity with independent corroboration (owner instruction 2026-11-25).
A row whose label is uncertain contributes at most D_r = max(|PRICE_RIDGE - m|, |ALL_RIDGE - m|) + 2 x active families to the gain for ANY label
(|y - m| - |y - pred| <= |pred - m| <= D_r). Bound = joint LP (with its Lagrangian certificate) on the TRUSTED rows + sum over the other rows of w_r D_r.
TRUSTED = documentary rows, plus restored-session proxy rows whose clock was not shifted (v2 == v1) and whose label agrees with the independent
provider-adjusted executable return within TOL_PP (the corroboration used in CORPORATE_ACTION_RECONCILIATION section 4). Proxy rows with no provider series or with disagreement, provider-terms
rows, uncertain rows and unscored rows all keep the worst case. A stricter variant with no corroboration is the certificate's own row-wise result."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend")); sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome, point_combo_c1_certify as PC
import liquid250_benchmark_20261125 as L, replay_earnings as RE
R = trhome.research(); C1 = R / "point-combo-c1"; OUT = C1 / "certify"
TOL_PP = 0.10
c = L.ctx(); st_of = c["st_of"]; yP = RE.exec_log(c["p"])
panel = list(c["bp"].dates); ixp = {d: i for i, d in enumerate(panel)}
lab = pd.read_csv(R / "benchmark-verify-20261125/labels-v2.csv.gz")[["origin", "a", "v1", "v2"]]
tab = pd.read_csv(C1 / "issued_table.csv.gz").merge(lab, on=["origin", "a"])
tab["y"] = np.expm1(tab.v2) * 100; tab["scored"] = np.isfinite(tab.y)
tab["n_sc"] = tab.groupby("i").scored.transform("sum")
unc = ((tab.cls == "UNRESOLVED") | (tab.clock_tag == "CLOCK_UNRESOLVED_KEPT_V1")).to_numpy()
prox = PC.proxy_mask(tab) & ~unc
provider_terms = prox & tab.status.astype(str).str.contains("PROVIDER_RECORD").to_numpy()
gap_proxy = prox & ~provider_terms
s = st_of[tab.a.to_numpy()]
prov = np.array([yP[k, ixp[o]] if k >= 0 else np.nan for k, o in zip(s, tab.origin)])
same_clock = (np.abs(tab.v2 - tab.v1) < 1e-12).to_numpy()
agree = same_clock & np.isfinite(prov) & (np.abs(np.expm1(tab.v1) * 100 - np.expm1(prov) * 100) <= TOL_PP)
corroborated = gap_proxy & agree
worst = (unc | provider_terms | (gap_proxy & ~agree)) & tab.scored.to_numpy()
trusted = tab.scored.to_numpy() & ~worst
origins = sorted(tab.i.unique()); blocks = [origins[k:k + 13] for k in range(0, len(origins), 13)]
res = {"tolerance_pp": TOL_PP, "rows": {"gap_proxy": int((gap_proxy & tab.scored).sum()), "gap_proxy_corroborated": int((corroborated & tab.scored).sum()),
       "gap_proxy_worstcase": int((gap_proxy & ~agree & tab.scored).sum()), "provider_terms_worstcase": int((provider_terms & tab.scored).sum()), "uncertain_worstcase": int((unc & tab.scored).sum()),
       "trusted": int(trusted.sum()), "scored": int(tab.scored.sum())}}
cert = json.loads((OUT / "certificate.json").read_text())
for pers in ("first", "persist"):
    tot_trust, tot_add, gaps = 0.0, 0.0, []
    parts = {"uncertain": 0.0, "provider_terms": 0.0, "gap_proxy_uncorroborated": 0.0}
    masks = {"uncertain": unc, "provider_terms": provider_terms, "gap_proxy_uncorroborated": gap_proxy & ~agree}
    for b in blocks:
        nb = len(b)
        d = tab[tab.i.isin(b)]
        sc = d.scored.to_numpy()
        tr = trusted[d.index.to_numpy()]
        wo = worst[d.index.to_numpy()]
        w = np.where(sc, 1.0 / (nb * d.n_sc.to_numpy()), 0.0)
        F = np.column_stack([d[f"{k}_{pers}"].to_numpy(float) for k in PC.FAMS])
        d1, d2 = (d.PRICE_RIDGE - d.m).to_numpy(), (d.ALL_RIDGE - d.m).to_numpy()
        r_ = np.nan_to_num((d.y - d.m).to_numpy())
        Dr = np.maximum(np.abs(d1), np.abs(d2)) + 2 * F.sum(1)
        j = PC.solve_block(d1[tr], d2[tr], F[tr], r_[tr], w[tr])
        base_tr = float(np.sum((w * np.abs(r_))[tr]))
        tot_trust += nb * (base_tr - j["dual_lower_bound"]); gaps.append(j["gap"])
        tot_add += nb * float(np.sum((w * Dr)[wo]))
        for k_, mk in masks.items():
            parts[k_] += nb * float(np.sum((w * Dr)[mk[d.index.to_numpy()] & sc]))
    n = len(origins)
    unscored_add = cert["variants"][pers]["sensitivity_pp"]["add_unscored_worstcase"]
    res[pers] = {"trusted_rows_certified_gain_pp": tot_trust / n, "worstcase_rows_add_pp": tot_add / n, "worstcase_add_by_type_pp": {k_: v / n for k_, v in parts.items()}, "unscored_add_pp": unscored_add,
                 "total_upper_bound_pp": tot_trust / n + tot_add / n + unscored_add, "max_duality_gap": float(max(gaps)),
                 "no_corroboration_bound_pp": cert["variants"][pers]["sensitivity_pp"]["trusted_rows_plus_uncertain_and_proxy_worstcase"] + unscored_add}
(OUT / "proxy_bound.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))
