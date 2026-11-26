#!/usr/bin/env python3
"""Builds the survivorship-free historical research panel from the NSE daily bhavcopy archive (backend/app/forecast/bhavpanel.py) and writes a cache plus an integrity report:
coverage by year, identities, rename joins, extreme-return counts, and an INTERSECTION CHECK against the survivor panel (same securities, same sessions: if the two price sources disagree, the difference is a data
change, not survivorship). Output: private-data/research/pit/{panel.npz, pit-report.json}. Local files only."""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import bhavpanel as BP         # noqa: E402
from app.forecast.longhist import load_store     # noqa: E402
from long_run import BASE                        # noqa: E402

OUT = BASE / "pit"
OUT.mkdir(parents=True, exist_ok=True)
sc = BP.load_symbol_changes(BASE / "nse-master/symbolchange.csv", "2007-06-01")
p, info = BP.build_panel(BASE / "nse-bhavcopy", BASE / "history-max", symbol_changes=sc)
np.savez_compressed(OUT / "panel.npz", dates=np.array(p.dates), tickers=np.array(p.tickers), open=p.open, high=p.high, low=p.low, close=p.close, raw_close=p.raw_close, volume=p.volume, bench=p.bench, bench500=p.bench500,
                    first_valid=p.first_valid)
pn, infon = BP.build_panel(BASE / "nse-bhavcopy", BASE / "history-max", symbol_changes=sc, neutralize_threshold=0.35)        # bracket variant: all single-day moves beyond 35% neutralised (optimistic bound)
assert pn.tickers == p.tickers and pn.dates == p.dates
np.savez_compressed(OUT / "panel_neutral.npz", dates=np.array(pn.dates), tickers=np.array(pn.tickers), open=pn.open, high=pn.high, low=pn.low, close=pn.close, raw_close=pn.raw_close, volume=pn.volume, bench=pn.bench,
                    bench500=pn.bench500, first_valid=pn.first_valid)
print("neutral variant built", infon, flush=True)
print("panel", info, "shape", p.close.shape, flush=True)
D = len(p.dates)
valid = np.isfinite(p.close)
by_year = {y: int(valid[:, [i for i, d in enumerate(p.dates) if d.startswith(str(y))]].any(axis=1).sum()) for y in range(2007, 2027)}
with np.errstate(all="ignore"):
    r = p.close[:, 1:] / p.close[:, :-1] - 1.0
ext = int((np.abs(r[np.isfinite(r)]) > 0.35).sum())
rep = {"build": info, "securities_with_bars_by_year": by_year, "daily_returns_beyond_35pct": ext, "total_daily_returns": int(np.isfinite(r).sum())}
# intersection check against the survivor panel
s = load_store(BASE / "history-max")
sym_s = {t[:-3] if t.endswith(".NS") else t: k for k, t in enumerate(s.tickers)}
pos_s = {d: i for i, d in enumerate(s.dates)}
common_dates = [(i, pos_s[d]) for i, d in enumerate(p.dates) if d in pos_s]
diffs, n_cmp, matched = [], 0, 0
for k, t in enumerate(p.tickers):
    j = sym_s.get(t)
    if j is None:
        continue
    matched += 1
    a = np.array([p.close[k, i] for i, _ in common_dates])
    b = np.array([s.close[j, jj] for _, jj in common_dates])
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 100:
        continue
    ra, rb = np.diff(np.log(a[ok])), np.diff(np.log(b[ok]))
    n = min(len(ra), len(rb))
    d = np.abs(ra[:n] - rb[:n])
    diffs.append((float(np.median(d)), float(np.mean(d > 0.02)), int(ok.sum())))
if diffs:
    arr = np.array(diffs)
    rep["intersection_check"] = {"panel_securities_matched_to_survivors": matched, "compared": len(diffs), "median_of_median_abs_daily_logreturn_diff": float(np.median(arr[:, 0])),
                                 "median_share_of_days_differing_by_more_than_2pct": float(np.median(arr[:, 1])), "securities_with_more_than_5pct_days_differing": int((arr[:, 1] > 0.05).sum())}
(OUT / "pit-report.json").write_text(json.dumps(rep, indent=1, default=float))
print(json.dumps(rep, indent=1, default=float)[:2500])
