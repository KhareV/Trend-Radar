#!/usr/bin/env python3
"""SLB_FEE_A1: lending-FEE overlay on the options-informed ranking comparator (closure-audit continuation, 25 Nov 2026). EXPLORATORY_HISTORICAL:
all 407 origins were inspected by earlier studies; a pass here is at most PROMISING_UNCONFIRMED and needs prospective confirmation before any use.
Distinct from the closed SLB_A1 (open-position ratio). Inputs: slb-fee-feasibility-20261125/rows.csv.gz (outcome-blind, built before this protocol).
Stages: protocol | run."""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
OUT = R / "slb-fee-a1"
FEAS = R / "slb-fee-feasibility-20261125"
WEIGHT, MIN_NAMES, STRESS = 0.20, 20, 10.0


def canon(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def protocol():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "protocol.json").exists():
        raise SystemExit("frozen")
    feas = json.loads((FEAS / "feasibility.json").read_text())
    p = {"schema": "TR_SLB_FEE_A1_PROTOCOL", "grade": "EXPLORATORY_HISTORICAL (all 407 v2 origins exposed; no promotion without prospective confirmation)",
         "inputs_sha256": hashlib.sha256((FEAS / "rows.csv.gz").read_bytes()).hexdigest(),
         "feasibility_basis": {"fee_observed_share": feas["fee_observed_share"], "ann_fee>=10%": feas["events"]["ann_fee>=10%"]},
         "feature": "ann_fee = quantity-weighted close lending price / cash close x 365 / days to expiry (percent per year), from the SLBS bhavcopy of the "
                    "session before the origin; MISSING when no lending trade (never zero)",
         "hypothesis": "high lending fee (costly to short) predicts lower next-20-session returns (fixed negative sign; shorting-premium literature)",
         "comparator": "base = mean of the within-origin centred ranks of OPT_RIDGE and OPT_GBT (OPT_A1 walk-forward), identical rows",
         "primary": f"FEE_LEVEL: base - {WEIGHT} x centred rank of ann_fee among fee-observed rows (missing -> 0); overlay only on origins with >= {MIN_NAMES} fee-observed names",
         "secondary": f"FEE_STRESS: base - {WEIGHT} x (1 if ann_fee >= {STRESS:g}% else 0, centred within origin over all rows); same origins",
         "population": "all issued rows of the 407 origins; rows without a fee keep the comparator rank; scored on every row with a label",
         "target": "v2 label (next regular open -> 20th regular close), within-origin Spearman",
         "multiplicity": "Holm over {FEE_LEVEL, FEE_STRESS} on the conservative stack p",
         "decision_v11": "PROMISING_UNCONFIRMED only if mean paired IC gain >= +0.010, Holm p < 0.025, share of positive origins > 0.55 and positive in >= 60% of "
                         "calendar years; FUTILE if the one-sided 95% upper block bound < +0.010; else NOT_SUPPORTED",
         "descriptive": ["univariate IC of -ann_fee on fee-observed rows", "top-20 paired change", "gain by year"],
         "no_tuning": "no other sign, weight, threshold, normalisation or window after the result"}
    p["sha256"] = canon(p)
    (OUT / "protocol.json").write_text(json.dumps(p, indent=1))
    print("protocol", p["sha256"])


def run():
    from scipy.stats import spearmanr
    from app.forecast import inference as INF
    p = json.loads((OUT / "protocol.json").read_text())
    assert canon({k: v for k, v in p.items() if k != "sha256"}) == p["sha256"]
    assert hashlib.sha256((FEAS / "rows.csv.gz").read_bytes()).hexdigest() == p["inputs_sha256"]
    df = pd.read_csv(FEAS / "rows.csv.gz", usecols=["origin", "a", "ann_fee"])
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz", usecols=["origin", "a"])
    O = pd.read_csv(R / "opt-a1" / "predictions.csv.gz")
    assert np.array_equal(O["a"].to_numpy(), meta["a"].to_numpy())
    O = pd.concat([meta, O[["OPT_RIDGE", "OPT_GBT"]]], axis=1)
    df = df.merge(O, on=["origin", "a"], how="left", validate="one_to_one")
    lab = pd.read_csv(R / "benchmark-verify-20261125" / "labels-v2.csv.gz", usecols=["origin", "a", "v2"])
    df = df.merge(lab, on=["origin", "a"], how="left", validate="one_to_one")
    df["y"] = np.expm1(df.v2) * 100
    rk = lambda s: (s.rank(method="average") - 0.5) / s.count() - 0.5          # noqa: E731
    g = df.groupby("origin")
    df["base"] = 0.5 * (g.OPT_RIDGE.transform(rk) + g.OPT_GBT.transform(rk))
    active = g.ann_fee.transform("count") >= MIN_NAMES
    df["ov_level"] = (-g.ann_fee.transform(rk)).fillna(0.0).where(active, 0.0)
    flag = (df.ann_fee >= STRESS).astype(float)
    df["ov_stress"] = (-(flag - flag.groupby(df.origin).transform("mean"))).where(active, 0.0)
    df["FEE_LEVEL"] = df.base + WEIGHT * df.ov_level
    df["FEE_STRESS"] = df.base + WEIGHT * df.ov_stress
    per = []
    for o, x in df.dropna(subset=["y"]).groupby("origin"):
        b = spearmanr(x.base, x.y).correlation
        row = {"origin": o, "base": b}
        for c in ("FEE_LEVEL", "FEE_STRESS"):
            row[c] = spearmanr(x[c], x.y).correlation - b
            t_old = x.sort_values(["base", "a"], ascending=[False, True]).head(20).y.mean()
            row[c + "_top20"] = x.sort_values([c, "a"], ascending=[False, True]).head(20).y.mean() - t_old
        cov = x[x.ann_fee.notna()]
        row["uni"] = spearmanr(-cov.ann_fee, cov.y).correlation if len(cov) >= MIN_NAMES else np.nan
        per.append(row)
    d = pd.DataFrame(per)

    def st(s):
        a = s.dropna().to_numpy()
        return {"mean": float(a.mean()), "ci95": [float(v) for v in INF.block_ci_mean(a, 0.95, 26, 3000)],
                "p": float(INF.conservative_stack(a, n_boot=1500, block_len=26)["p_max"]), "n": int(len(a))}
    res = {"protocol": p["sha256"], "origins": int(len(d)), "active_origins": int(df[active].origin.nunique()), "base_ic": st(d.base)}
    ps = {}
    for c in ("FEE_LEVEL", "FEE_STRESS"):
        s_ = st(d[c])
        yrs = d[c].groupby(d.origin.str[:4]).mean()
        res[c] = {"gain_ic": s_, "futility_vs_0.010": INF.futility(d[c].to_numpy(), 0.010, level=0.95, block_len=26, n_boot=4000),
                  "positive_share": float((d[c] > 0).mean()), "by_year": yrs.round(4).to_dict(), "years_positive_share": float((yrs > 0).mean()),
                  "top20_change_pp": st(d[c + "_top20"])}
        ps[c] = s_["p"]
    order = sorted(ps, key=ps.get)
    holm, run_max = {}, 0.0
    for k, nm in enumerate(order):
        run_max = max(run_max, min(1.0, (len(order) - k) * ps[nm]))
        holm[nm] = run_max
    for c in ("FEE_LEVEL", "FEE_STRESS"):
        r_ = res[c]
        r_["holm_p"] = holm[c]
        r_["decision"] = ("PROMISING_UNCONFIRMED" if r_["gain_ic"]["mean"] >= 0.010 and holm[c] < 0.025 and r_["positive_share"] > 0.55 and r_["years_positive_share"] >= 0.6
                          else ("FUTILE" if r_["futility_vs_0.010"]["futile"] else "NOT_SUPPORTED"))
    res["univariate_neg_fee_ic_observed_rows"] = st(d.uni)
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    {"protocol": protocol, "run": run}[sys.argv[1]]()
