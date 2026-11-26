#!/usr/bin/env python3
"""ENS_RANK_E1 input tensor (protocol <research>/ens-rank-e1/protocol.json, sha 741d8333...): for every AGG_ALL_SIGNALS_A1 row (same order), the last
60 sessions of 4 channels from the exchange-adjusted archive panel, each rank-normalised across the origin's issued stocks per session (causal: data up
to the origin only), plus the within-origin rank target of the v2 label. Runs in the main venv; the trainer (ens_rank_e1_train.py) runs in the torch venv."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import rankdata

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
OUT = RES / "ens-rank-e1"
T = 60


def rank01(v):
    ok = np.isfinite(v)
    out = np.zeros(len(v))
    if ok.sum() > 1:
        out[ok] = (rankdata(v[ok]) - 0.5) / ok.sum() - 0.5
    return out


def main():
    import liquid250_benchmark_20261125 as L
    prot = json.loads((OUT / "protocol.json").read_text())
    body = {k: v for k, v in prot.items() if k not in ("sha256", "registered_utc")}
    assert hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == prot["sha256"]
    c = L.ctx()
    bp = c["bp"]
    C, O, Hh, Lw, Vv = bp.close, bp.open, bp.high, bp.low, bp.volume
    with np.errstate(all="ignore"):
        ret = np.full(C.shape, np.nan); ret[:, 1:] = np.clip(np.log(C[:, 1:] / C[:, :-1]), -0.35, 0.35)
        gap = np.full(C.shape, np.nan); gap[:, 1:] = np.clip(np.log(O[:, 1:] / C[:, :-1]), -0.35, 0.35)
        rng = (Hh - Lw) / C
        medv = pd.DataFrame(Vv.T).rolling(63, min_periods=40).median().shift(1).to_numpy().T
        lvol = np.log(Vv / medv)
    ch = [ret, gap, rng, lvol]
    meta = pd.read_csv(RES / "agg-all-signals-a1" / "rows.csv.gz")
    X = np.zeros((len(meta), T, 4), np.float16)
    lab = np.full(len(meta), np.nan, np.float32)
    for i, g in meta.groupby("i").indices.items():
        ks = meta["k"].to_numpy()[g]
        lo = i - T + 1
        for c_, A in enumerate(ch):
            W = A[ks, lo: i + 1]                                     # (n, T): sessions up to and including the origin
            for t in range(W.shape[1]):
                X[g, t, c_] = rank01(W[:, t])
        lab[g] = rank01(meta["y"].to_numpy()[g])
        lab[g[~np.isfinite(meta["y"].to_numpy()[g])]] = np.nan
    exposed = sorted({int(x) for x in meta[meta.origin.isin(L.exposed())]["i"]})
    np.savez_compressed(OUT / "tensor.npz", X=X, i=meta["i"].to_numpy(), lab=lab, exposed=np.array(exposed))
    print("tensor", X.shape, "labels", int(np.isfinite(lab).sum()), "exposed origins", len(exposed), flush=True)


if __name__ == "__main__":
    main()
