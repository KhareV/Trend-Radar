#!/usr/bin/env python3
"""Unconditional baseline for the announcement event study (docs/forecasting/preregistration-long-v8.json): the mean 1/5/20-session return in excess of ^NSEI over ALL stock-sessions of the 499 survivors from 2013, with the same
entry convention (close(s+1) -> close(s+1+k)). An event group's raw excess return only means something relative to this survivor drift. Descriptive; adds no test."""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from long_run import BASE, load_all    # noqa: E402

p, _ = load_all(BASE / "history-max")
D = len(p.dates)
first = next(i for i, d in enumerate(p.dates) if d >= "2013-01-01")
out = {}
for w in (1, 5, 20):
    with np.errstate(all="ignore"):
        ar = (p.close[:, first + 1 + w: D] / p.close[:, first + 1: D - w] - 1.0) - (p.bench[first + 1 + w: D] / p.bench[first + 1: D - w] - 1.0)
    out[f"W{w}"] = {"mean": float(np.nanmean(ar)), "n": int(np.isfinite(ar).sum())}
(BASE / "v8/v8-baseline.json").write_text(json.dumps(out, indent=1))
print(out)
