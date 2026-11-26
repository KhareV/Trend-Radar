#!/usr/bin/env python3
"""POINT_COMBO_C1 class bound (hindsight, NOT a forecast): the best date-balanced MAE gain over the median achievable by the step-3 model class
(convex weights on m, PRICE_RIDGE, ALL_RIDGE; each event family shifted by a constant in [-2, +2] pp) when the weights and shifts are chosen WITH
HINDSIGHT separately in every 13-origin refit block, i.e. on the very outcomes they are scored on. Any penalised or walk-forward fit of the same class,
whatever the brief's penalty, can do no better on these rows. Reads the locked table (spec 77421662...) and the v2 labels."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal")); sys.path.insert(0, str(ROOT / "backend"))
import trhome
R = trhome.research(); OUT = R / "point-combo-c1"
FAMS = ("PROMOTER_SALE", "PLEDGE_CREATION", "PLEDGE_INVOCATION", "ORDER_Q0")
t = pd.read_csv(OUT / "issued_table.csv.gz").merge(pd.read_csv(R / "benchmark-verify-20261125" / "labels-v2.csv.gz")[["origin", "a", "v2"]], on=["origin", "a"])
t = t[np.isfinite(t.v2)].copy(); t["y"] = np.expm1(t.v2) * 100
origins = sorted(t.i.unique()); blocks = [origins[k:k + 13] for k in range(0, len(origins), 13)]
W = [(a, b, round(1 - a - b, 2)) for a in np.arange(0, 1.0001, 0.05) for b in np.arange(0, 1.0001 - a, 0.05)]
S = np.arange(-2, 2.0001, 0.25)
def dbm(df, f):  # date-balanced MAE
    return df.assign(e=np.abs(df.y - f)).groupby("i").e.mean().mean()
res = {}
for pers in ("first", "persist"):
    tot, tot_num = [], []
    for b in blocks:
        d = t[t.i.isin(b)]
        y, m, r1, r2 = d.y.to_numpy(), d.m.to_numpy(), d.PRICE_RIDGE.to_numpy(), d.ALL_RIDGE.to_numpy()
        base = dbm(d, m)
        best_w, best = None, np.inf
        for w in W:
            v = dbm(d, w[2] * m + w[0] * r1 + w[1] * r2)
            if v < best: best, best_w = v, w
        f = best_w[2] * m + best_w[0] * r1 + best_w[1] * r2
        num_gain = base - best
        for fam in FAMS:
            fl = d[f"{fam}_{pers}"].to_numpy() > 0
            if fl.sum() == 0: continue
            bs, bv = 0.0, dbm(d, f)
            for s in S:
                v = dbm(d, f + s * fl)
                if v < bv: bv, bs = v, s
            f = f + bs * fl
        tot.append((len(b), base - dbm(d, f))); tot_num.append((len(b), num_gain))
    w = np.array([n for n, _ in tot]); g = np.array([x for _, x in tot]); gn = np.array([x for _, x in tot_num])
    res[pers] = {"blocks": len(blocks), "numerical_component_block_oracle_pp": float((gn * w).sum() / w.sum()), "full_class_block_oracle_pp": float((g * w).sum() / w.sum()),
                 "events_increment_block_oracle_pp": float(((g - gn) * w).sum() / w.sum()), "blocks_with_full_gain_over_0_10": int((g > 0.10).sum())}
# one constant hindsight combination over all 407 origins
y, m, r1, r2 = t.y.to_numpy(), t.m.to_numpy(), t.PRICE_RIDGE.to_numpy(), t.ALL_RIDGE.to_numpy()
base = dbm(t, m); bw, bv = None, np.inf
for w in W:
    v = dbm(t, w[2] * m + w[0] * r1 + w[1] * r2)
    if v < bv: bv, bw = v, w
res["constant_weights_full_period"] = {"weights_price_all_median": bw, "gain_pp": float(base - bv)}
(OUT / "class_bound.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))
