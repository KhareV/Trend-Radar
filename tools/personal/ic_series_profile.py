#!/usr/bin/env python3
"""Measures (does not assume) the per-origin rank-IC series of frozen v1 and the learned ENSEMBLE on the survivor panel: mean, SD, autocorrelation, effective number of independent observations, and the paired difference
ENSEMBLE - V1. Output: private-data/research/v9/ic-series-profile.json and the per-origin series (ic-series.json). Inputs are cached comparator scores (nn_eval.comparators); local files only."""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR            # noqa: E402
from long_run import BASE, load_all               # noqa: E402
from long_v3 import UStudy                        # noqa: E402
from nn_eval import comparators                   # noqa: E402

fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
p, f = load_all(BASE / "history-max")
D = len(p.dates)
v1 = {int(k): v for k, v in np.load(sorted(BASE.glob("v3-*"))[-1] / "v1_composite.npz").items()}
stall = UStudy(p, f, "dev", D, "ALL", ())
st250 = UStudy(p, f, "dev", D, "PIT250", ())
origins = [i for i in LR.Study(p, f, "dev", D).origins if i in v1 and i + 21 < D and p.dates[i] >= "2012-01-01"]
comp = comparators(p, f, fr, stall, origins, v1)


def series(name, st):
    out = {}
    for i in origins:
        s = comp[name].get(i)
        if s is None:
            continue
        m = st.universe_mask(i) & np.isfinite(s) & np.isfinite(v1[i])
        ic = LR.spearman(np.where(m, s, np.nan), np.where(m, st.label(i, 20), np.nan))
        if ic is not None:
            out[i] = ic
    return out


def acf(x, k):
    x = np.asarray(x) - np.mean(x)
    return float((x[:-k] @ x[k:]) / (x @ x))


def eff_n(x, K=26):
    n = len(x)
    s = 1.0 + 2.0 * sum((1 - k / (K + 1)) * acf(x, k) for k in range(1, K + 1))
    return float(n / max(s, 1.0))


res, ser = {}, {}
for uni, st in (("ALL", stall), ("PIT250", st250)):
    sv, se = series("V1", st), series("ENSEMBLE", st)
    ks = sorted(set(sv) & set(se))
    x = {"V1": np.array([sv[k] for k in ks]), "ENSEMBLE": np.array([se[k] for k in ks])}
    x["ENSEMBLE-V1"] = x["ENSEMBLE"] - x["V1"]
    ser[uni] = {"dates": [p.dates[k] for k in ks], **{k: v.tolist() for k, v in x.items()}}
    res[uni] = {}
    for k, v in x.items():
        res[uni][k] = {"n_origins": len(v), "mean": float(v.mean()), "sd": float(v.std(ddof=1)), "acf_lag_1_4_13_26": [acf(v, l) for l in (1, 4, 13, 26)], "effective_independent_origins": eff_n(v),
                       "effective_20session_blocks": eff_n(v) * 5 / 20}
    print(uni, {k: (round(r["mean"], 4), round(r["sd"], 3), [round(a, 2) for a in r["acf_lag_1_4_13_26"]], round(r["effective_independent_origins"], 1)) for k, r in res[uni].items()})
(BASE / "v9/ic-series-profile.json").write_text(json.dumps(res, indent=1))
(BASE / "v9/ic-series.json").write_text(json.dumps(ser))
