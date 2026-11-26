#!/usr/bin/env python3
"""POINT_COMBO_C1 certification (owner instruction 2026-11-25): the blockwise hindsight bound solved JOINTLY as a linear program per 13-origin refit
block, with a Lagrangian dual lower bound as a numerical certificate, the earlier sequential grid reproduced beside it, a hand fixture where the
sequential search misses the joint optimum, coverage and label sensitivity, and the decision rule. Uses only the locked C1 inputs (spec 77421662...);
the original receipt and outputs are not modified. Offline; nothing live is touched.

Class (per block, shared by all stock-dates of the block):  pred = m + w1 (PRICE_RIDGE - m) + w2 (ALL_RIDGE - m) + sum_k beta_k flag_k,
w1, w2 >= 0, w1 + w2 <= 1, -2 <= beta_k <= 2 (pp). Loss = date-balanced absolute error (stocks equal within an origin, origins equal within the block);
the replay bound weights each block by its number of origins (the short final block by its actual count). No penalty in the bound."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import linprog
from scipy.sparse import csr_matrix, hstack, identity, vstack

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

R = trhome.research()
C1 = R / "point-combo-c1"
OUT = C1 / "certify"
FAMS = ("PROMOTER_SALE", "PLEDGE_CREATION", "PLEDGE_INVOCATION", "ORDER_Q0")
MARGIN = 0.10
TOL = 1e-7


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def solve_block(d1, d2, F, r, w, extra_ub=None):
    """min sum w_i e_i  s.t.  +(w1 d1 + w2 d2 + F beta) - e <= r,  -(...) - e <= -r,  w1 + w2 <= 1; boxes. r = y - m. Returns primal, dual bound, x."""
    n, K = len(r), F.shape[1]
    A_sig = csr_matrix(np.column_stack([d1, d2, F]))
    I = identity(n, format="csr")
    A = vstack([hstack([A_sig, -I]), hstack([-A_sig, -I]), csr_matrix(np.r_[[1.0, 1.0], np.zeros(K + n)][None, :])]).tocsr()
    b = np.r_[r, -r, 1.0]
    c = np.r_[np.zeros(2 + K), w]
    bounds = [(0, 1), (0, 1)] + [(-2, 2)] * K + [(0, None)] * n
    res = linprog(c, A_ub=A, b_ub=b, bounds=bounds, method="highs")
    if res.status != 0:
        return {"status": res.message}
    lam = np.maximum(-res.ineqlin.marginals, 0.0)                       # multipliers of A x <= b (scipy marginals are <= 0)
    lp, lm = lam[:n], lam[n: 2 * n]
    s = lp + lm
    scale = np.where(s > w, w / np.where(s > 0, s, 1), 1.0)            # project so that every e coefficient w_i - lp_i - lm_i >= 0 (dual feasibility)
    lp, lm = lp * scale, lm * scale
    lam = np.r_[lp, lm, lam[2 * n]]
    red = c + A.T @ lam                                                 # Lagrangian coefficients
    lo = np.r_[[0, 0], [-2] * K]
    hi = np.r_[[1, 1], [2] * K]
    rb = red[: 2 + K]
    dual = -lam @ b + float(np.sum(np.where(rb >= 0, rb * lo, rb * hi))) + float(np.sum(np.minimum(red[2 + K:], 0.0) * 0.0))
    assert np.all(red[2 + K:] >= -1e-12)
    return {"status": "OPTIMAL", "primal": float(res.fun), "dual_lower_bound": float(dual), "gap": float(res.fun - dual), "w1": float(res.x[0]), "w2": float(res.x[1]),
            "beta": [float(x) for x in res.x[2: 2 + K]]}


def loss_of(params, d1, d2, F, r, w):
    pred = params[0] * d1 + params[1] * d2 + F @ np.asarray(params[2:])
    return float(np.sum(w * np.abs(r - pred)))


def fixture():
    """one origin, two stocks, m = 0: stock A has an event flag. y = [-1, +1], PRICE_RIDGE - m = [1, 1], ALL_RIDGE - m = [0, 0].
    Sequential (weights first, ties toward the median, then the event): w1 = 0 (|-1 - w1| + |1 - w1| = 2 for every w1 in [0, 1]), then beta = -1 fixes A:
    loss (0 + 1)/2 = 0.5. Joint: w1 = 1 and beta = -2 give A: |-1 - 1 + 2| = 0, B: |1 - 1| = 0: loss 0."""
    d1, d2, F, r, w = np.array([1.0, 1.0]), np.zeros(2), np.array([[1.0], [0.0]]), np.array([-1.0, 1.0]), np.array([0.5, 0.5])
    seq = loss_of([0.0, 0.0, -1.0], d1, d2, F, r, w)
    j = solve_block(d1, d2, F, r, w)
    assert abs(seq - 0.5) < 1e-12 and j["primal"] < 1e-9 and j["dual_lower_bound"] > -1e-9
    return {"sequential_loss": seq, "joint_loss": j["primal"], "joint_w1": j["w1"], "joint_beta": j["beta"], "dual_lower_bound": j["dual_lower_bound"]}


def proxy_mask(tab):
    ev = json.loads((R / "ca-reconcile-20261125" / "evidence.json").read_text())
    import liquid250_benchmark_20261125 as L
    panel = list(L.ctx()["bp"].dates)
    ixp = {d: i for i, d in enumerate(panel)}
    held = set(ev["gap_files_held_off_calendar"])
    gaps = ev["gap_dates"]

    def unarchived(o):
        i = ixp[o]
        lo, hi = panel[i + 1], panel[i + 20]
        for g in gaps:
            if lo < g <= hi:
                prev = panel[ixp[g] - 1] if g in ixp else None
                if not any(prev and prev < f < g for f in held):
                    return True
        return False
    ug = {o: unarchived(o) for o in tab.origin.unique()}
    st = tab.status.astype(str)
    return (st.str.contains("PROVIDER_RECORD") | (st.str.contains("SESSION_GAP_RESTORED") & tab.origin.map(ug))).to_numpy()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    spec = json.loads((C1 / "spec.json").read_text())
    checks = {"spec_canonical": spec["sha256"]}
    for k, p in (("issued_table.csv.gz", C1 / "issued_table.csv.gz"), ("agg-all-signals-a1/predictions.csv.gz", R / "agg-all-signals-a1/predictions.csv.gz"),
                 ("benchmark-verify-20261125/labels-v2.csv.gz", R / "benchmark-verify-20261125/labels-v2.csv.gz")):
        checks[k] = sha(p) == spec["inputs_sha256"][k]
    assert all(v for k, v in checks.items() if k != "spec_canonical")
    tab = pd.read_csv(C1 / "issued_table.csv.gz").merge(pd.read_csv(R / "benchmark-verify-20261125/labels-v2.csv.gz")[["origin", "a", "v2"]], on=["origin", "a"], validate="one_to_one")
    tab["y"] = np.expm1(tab.v2) * 100.0
    tab["scored"] = np.isfinite(tab.y)
    tab["d1"], tab["d2"] = tab.PRICE_RIDGE - tab.m, tab.ALL_RIDGE - tab.m
    tab["n_sc"] = tab.groupby("i").scored.transform("sum")
    tab["n_iss"] = tab.groupby("i").a.transform("size")
    sc = tab[tab.scored].copy()
    mae = sc.assign(e=np.abs(sc.y - sc.m)).groupby("i").e.mean().mean()
    checks["median_mae_pp"] = round(float(mae), 4)
    assert abs(mae - 8.2362) < 5e-5
    unc = ((tab.cls == "UNRESOLVED") | (tab.clock_tag == "CLOCK_UNRESOLVED_KEPT_V1")).to_numpy()
    prox = proxy_mask(tab) & ~unc
    tab["unc"], tab["prox"] = unc, prox
    origins = sorted(tab.i.unique())
    blocks = [origins[k: k + 13] for k in range(0, len(origins), 13)]
    W = [(a, b) for a in np.arange(0, 1.0001, 0.05) for b in np.arange(0, 1.0001 - a, 0.05)]          # the earlier grid (median weight = 1 - a - b)
    S = np.arange(-2, 2.0001, 0.25)
    out = {"inputs_verified": checks, "clock": "A1 member features on the provider-derived panel calendar (BENCHMARK_VERIFICATION section 1); saved member forecasts on v2 targets",
           "fixture": fixture(), "variants": {}}
    for pers in ("first", "persist"):
        rows = []
        for bi, b in enumerate(blocks):
            nb = len(b)
            d = tab[tab.i.isin(b)]
            s_ = d[d.scored]
            w = (1.0 / (nb * s_.n_sc)).to_numpy()                                       # date-balanced within the block, scored denominators
            F = np.column_stack([s_[f"{k}_{pers}"].to_numpy(float) for k in FAMS])
            r_, d1, d2 = (s_.y - s_.m).to_numpy(), s_.d1.to_numpy(), s_.d2.to_numpy()
            base = float(np.sum(w * np.abs(r_)))
            # the earlier sequential grid, reproduced (weights first with strict improvement, then each family in order)
            best, bw = np.inf, (0.0, 0.0)
            for a_, b_ in W:
                v = float(np.sum(w * np.abs(r_ - a_ * d1 - b_ * d2)))
                if v < best:
                    best, bw = v, (a_, b_)
            beta = [0.0] * len(FAMS)
            for k in range(len(FAMS)):
                if F[:, k].sum() == 0:
                    continue
                cur = loss_of([bw[0], bw[1], *beta], d1, d2, F, r_, w)
                for sv in S:
                    trial = beta.copy()
                    trial[k] = sv
                    v = loss_of([bw[0], bw[1], *trial], d1, d2, F, r_, w)
                    if v < cur:
                        cur, beta = v, trial
            grid_params = [bw[0], bw[1], *beta]
            grid_loss = loss_of(grid_params, d1, d2, F, r_, w)
            grid_feasible = bw[0] >= 0 and bw[1] >= 0 and bw[0] + bw[1] <= 1 + 1e-12 and all(-2 <= x <= 2 for x in beta)
            j = solve_block(d1, d2, F, r_, w)
            # sensitivity pieces: D_r = worst-case class disagreement |pred - m| <= max(|d1|, |d2|) + 2 x active families
            Dr = np.maximum(np.abs(d1), np.abs(d2)) + 2.0 * F.sum(1)
            cert = ~(s_.unc.to_numpy() | s_.prox.to_numpy())
            jc = solve_block(d1[cert], d2[cert], F[cert], r_[cert], w[cert])                 # trusted labels only, same weights
            add_unc = float(np.sum((w * Dr)[s_.unc.to_numpy()]))
            add_prox = float(np.sum((w * Dr)[s_.prox.to_numpy()]))
            base_cert = float(np.sum((w * np.abs(r_))[cert]))
            # issued denominators: unscored rows contribute at most D_r (any label)
            u_ = d[~d.scored]
            wi_s = (1.0 / (nb * s_.n_iss)).to_numpy()
            ji = solve_block(d1, d2, F, r_, wi_s)
            Fu = np.column_stack([u_[f"{k}_{pers}"].to_numpy(float) for k in FAMS]) if len(u_) else np.zeros((0, len(FAMS)))
            Du = np.maximum(np.abs(u_.d1.to_numpy()), np.abs(u_.d2.to_numpy())) + 2.0 * Fu.sum(1) if len(u_) else np.zeros(0)
            add_unscored = float(np.sum(Du / (nb * u_.n_iss.to_numpy()))) if len(u_) else 0.0
            rows.append({"block": bi, "origins": nb, "rows": int(len(s_)), "first_origin": int(b[0]), "baseline_loss": base, "solver": j["status"],
                         "primal_loss": j["primal"], "dual_lower_bound": j["dual_lower_bound"], "gap": j["gap"], "w1": j["w1"], "w2": j["w2"], "beta": j["beta"],
                         "joint_gain": base - j["primal"], "upper_gain_certified": base - j["dual_lower_bound"],
                         "grid_params": grid_params, "grid_loss": grid_loss, "grid_feasible": grid_feasible, "grid_gain": base - grid_loss,
                         "joint_not_worse_than_grid": j["primal"] <= grid_loss + TOL,
                         "trusted_only_upper_gain": base_cert - jc["dual_lower_bound"], "add_uncertain_worstcase": add_unc, "add_proxy_worstcase": add_prox,
                         "issued_scored_upper_gain": float(np.sum(wi_s * np.abs(r_))) - ji["dual_lower_bound"], "add_unscored_worstcase": add_unscored})
        df = pd.DataFrame(rows)
        wt = df.origins / df.origins.sum()
        agg = lambda col: float((df[col] * wt).sum())                    # noqa: E731
        res = {"blocks": len(df), "all_optimal": bool((df.solver == "OPTIMAL").all()), "max_gap": float(df.gap.max()),
               "grid_gain_pp": agg("grid_gain"), "joint_gain_pp": agg("joint_gain"), "certified_upper_gain_pp": agg("upper_gain_certified"),
               "grid_all_feasible": bool(df.grid_feasible.all()), "joint_not_worse_everywhere": bool(df.joint_not_worse_than_grid.all()),
               "sensitivity_pp": {"scored_rows_certified": agg("upper_gain_certified"),
                                  "trusted_rows_plus_uncertain_worstcase": agg("trusted_only_upper_gain") + agg("add_uncertain_worstcase"),
                                  "trusted_rows_plus_uncertain_and_proxy_worstcase": agg("trusted_only_upper_gain") + agg("add_uncertain_worstcase") + agg("add_proxy_worstcase"),
                                  "issued_population_with_unscored_worstcase": agg("issued_scored_upper_gain") + agg("add_unscored_worstcase"),
                                  "add_unscored_worstcase": agg("add_unscored_worstcase"), "add_uncertain_worstcase": agg("add_uncertain_worstcase"), "add_proxy_worstcase": agg("add_proxy_worstcase")},
               "rows": {"scored": int(tab.scored.sum()), "issued": int(len(tab)), "unscored": int((~tab.scored).sum()), "uncertain": int(tab.unc.sum()), "proxy": int(tab.prox.sum())}}
        df.to_csv(OUT / f"blocks-{pers}.csv", index=False)
        out["variants"][pers] = res
    p = out["variants"]["first"]
    s_ = p["sensitivity_pp"]
    worst = max(s_["trusted_rows_plus_uncertain_and_proxy_worstcase"], s_["issued_population_with_unscored_worstcase"])
    out["decision_primary_rowwise_no_corroboration"] = ("CERTIFIED CLOSED ON THIS REPLAY" if worst <= MARGIN else
                                            ("DATA-LIMITED" if p["certified_upper_gain_pp"] <= MARGIN else "RUN THE PREDECLARED WALK-FORWARD FIT"))
    q = out["variants"]["persist"]["sensitivity_pp"]
    out["decision_persistence_rowwise_no_corroboration"] = ("closed" if max(q["trusted_rows_plus_uncertain_and_proxy_worstcase"], q["issued_population_with_unscored_worstcase"]) <= MARGIN
                                               else ("data-limited" if out["variants"]["persist"]["certified_upper_gain_pp"] <= MARGIN else "above margin (sensitivity only; not promoted)"))
    (OUT / "certificate.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
