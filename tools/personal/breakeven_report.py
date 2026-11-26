#!/usr/bin/env python3
"""Measures the cross-sectional standard deviation of 20-session returns on the research panel (ALL and PIT250 as-of universes, weekly origins from 2012) and prints/writes the net-of-cost breakeven table of
backend/app/forecast/breakeven.py. Survivor-only panel: dispersion is understated relative to a survivorship-free universe. Local files only."""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import breakeven as BE          # noqa: E402
from app.forecast import longrun as LR            # noqa: E402
from long_run import BASE, load_all               # noqa: E402
from long_v3 import UStudy, START                 # noqa: E402

p, f = load_all(BASE / "history-max")
D = len(p.dates)
H = 20
origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 1 + H < D]
out = {"origins": len(origins), "sigma_20d": {}, "table": {}}
for uni in ("ALL", "PIT250"):
    st = UStudy(p, f, "dev", D, uni, ())
    sd = []
    for i in origins:
        m = st.universe_mask(i)
        r = p.close[m, i + 1 + H] / p.close[m, i + 1] - 1.0
        r = r[np.isfinite(r)]
        if len(r) >= 50:
            sd.append(float(np.std(r, ddof=1)))
    a = np.array(sd)
    out["sigma_20d"][uni] = {"median": float(np.median(a)), "mean": float(a.mean()), "p10": float(np.percentile(a, 10)), "p90": float(np.percentile(a, 90)), "n": len(a)}
    out["table"][uni] = BE.table(float(np.median(a)))
    print(uni, "cross-sectional SD of 20-session returns: median %.3f mean %.3f p10 %.3f p90 %.3f (n=%d origins)" % (np.median(a), a.mean(), np.percentile(a, 10), np.percentile(a, 90), len(a)))
    for r in out["table"][uni]:
        print("  turnover %.0f%%  assumed spread+impact %2.0f bps -> total round trip %.1f bps  breakeven IC %.4f   net excess at IC 0.03: %+.2f%%  at IC 0.05: %+.2f%% per 20 sessions"
              % (100 * r["turnover_per_period"], r["assumed_spread_impact_round_trip_bps"], r["total_round_trip_bps"], r["breakeven_ic"], 100 * r["net_excess_at_ic_0.03"], 100 * r["net_excess_at_ic_0.05"]))
(BASE / "v9/breakeven.json").write_text(json.dumps(out, indent=1))
