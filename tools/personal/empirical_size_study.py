#!/usr/bin/env python3
"""Rejection rates (nominal 5%, one-sided) of the inference tests under nulls that share the MEASURED dependence of the project's own per-origin series: phase-randomised surrogates of the demeaned IC series
(ic-series.json, weekly origins) and of the QLIKE paired-difference series (v9-series-*.json). Phase randomisation preserves the autocovariance (the spectrum) and removes the mean. Local files only."""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.forecast import inference as INF     # noqa: E402

R = Path.home() / "Library/Application Support/TrendRadar/private-data/research/v9"
rng = np.random.default_rng(2026)


def surrogate(x, kind="phase"):
    """a null series with the same dependence as x and mean zero IN EXPECTATION (its sample mean still varies, as it must). `phase`: random-phase surrogate of the demeaned series with the zero-frequency amplitude
    set to the mean of the lowest non-zero amplitudes and a random sign (demeaning would otherwise force the surrogate's sample mean to exactly 0 and no test could ever reject). `circ`: circular moving-block
    bootstrap (block 26 weekly origins) of the demeaned series."""
    d = np.asarray(x) - np.mean(x)
    n = len(d)
    if kind == "circ":
        L = 26
        starts = rng.integers(0, n, int(np.ceil(n / L)))
        idx = (starts[:, None] + np.arange(L)[None, :]).ravel()[:n] % n
        return d[idx]
    F = np.fft.rfft(d)
    amp = np.abs(F)
    amp[0] = amp[1:4].mean() * np.sqrt(n) / np.sqrt(n)                   # smooth continuation of the low-frequency amplitudes
    ph = rng.uniform(0, 2 * np.pi, len(F))
    ph[0] = 0.0 if rng.random() < 0.5 else np.pi
    if n % 2 == 0:
        ph[-1] = 0.0
    return np.fft.irfft(amp * np.exp(1j * ph), n=n)


def rates(x, reps=400, kind="phase"):
    c = {"nw3": 0, "nw8": 0, "ewc": 0, "im8": 0, "boot_L8": 0, "boot_L13": 0, "stack": 0}
    for _ in range(reps):
        y = surrogate(x, kind)
        p = {"nw3": INF.newey_west_p(y, 3), "nw8": INF.newey_west_p(y, 8), "ewc": INF.ewc_p(y), "im8": INF.block_t_p(y, 8), "boot_L8": INF.block_bootstrap_p(y, 8, 300, 1), "boot_L13": INF.block_bootstrap_p(y, 13, 300, 1)}
        for k, v in p.items():
            c[k] += v < 0.05
        c["stack"] += max(p["nw3"], p["ewc"], p["im8"], p["boot_L13"]) < 0.05
    return {k: round(v / reps, 3) for k, v in c.items()}


out = {}
ic = json.loads((R / "ic-series.json").read_text())
for uni in ("ALL", "PIT250"):
    for name in ("V1", "ENSEMBLE", "ENSEMBLE-V1"):
        for kind in ("phase", "circ"):
            out[f"IC {uni} {name} (n={len(ic[uni][name])}) [{kind}]"] = rates(ic[uni][name], kind=kind)
for uni in ("ALL", "PIT250"):
    s = json.loads((R / f"v9-series-{uni}.json").read_text())
    for a, b in (("RIDGE:VAR20", "HAR:VAR20"), ("RIDGE:VAR20", "EWMA:VAR20")):
        ks = sorted(set(s[a]) & set(s[b]))
        x = np.array([s[b][k] - s[a][k] for k in ks])
        for kind in ("phase", "circ"):
            out[f"QLIKE {uni} {a} vs {b} (n={len(x)}) [{kind}]"] = rates(x, kind=kind)
for k, v in out.items():
    print(k, v, flush=True)
(R / "empirical-size-study.json").write_text(json.dumps(out, indent=1))
