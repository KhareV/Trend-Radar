#!/usr/bin/env python3
"""CLOCKFIX_R1 description (no forecast error is read): per-year D, old-vs-corrected prediction statistics, and two stock-date traces (one origin
whose lookback crosses a provider-missing regular session, one control without calendar anomalies in its 21/63-session windows)."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend")); sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome
R = trhome.research(); OUT = R / "clockfix-r1"
mp = pd.read_csv(OUT / "member_predictions.csv.gz")
tab = pd.read_csv(R / "point-combo-c1/issued_table.csv.gz")[["origin", "a", "m", "cls"]]
lab = pd.read_csv(R / "benchmark-verify-20261125/labels-v2.csv.gz")[["origin", "a", "v2"]]
t = mp.merge(tab, on=["origin", "a"]).merge(lab, on=["origin", "a"])
sc = t[np.isfinite(t.v2)].copy()                       # recorded scored rows (only the label's existence is used, not its value)
for k in ("PRICE_RIDGE", "ALL_RIDGE"):
    sc[f"d_{k}"] = sc[f"{k}_corrected"] - sc[f"{k}_saved"]
    sc[f"down_{k}"] = sc[f"{k}_own"] - sc[f"{k}_saved"]
sc["D"] = np.maximum(sc.d_PRICE_RIDGE.abs(), sc.d_ALL_RIDGE.abs())
sc["D_own"] = np.maximum(sc.down_PRICE_RIDGE.abs(), sc.down_ALL_RIDGE.abs())
yr = sc.assign(y=sc.origin.str[:4]).groupby(["y", "i"]).agg(D=("D", "mean"), D_own=("D_own", "mean")).groupby("y").mean()
stats = {}
for k in ("PRICE_RIDGE", "ALL_RIDGE"):
    a, b = sc[f"{k}_saved"], sc[f"{k}_corrected"]
    stats[k] = {"saved_mean": float(a.mean()), "corrected_mean": float(b.mean()), "saved_sd": float(a.std()), "corrected_sd": float(b.std()), "corr": float(np.corrcoef(a, b)[0, 1]),
                "mean_abs_change_date_balanced": float(sc.assign(x=(b - a).abs()).groupby("i").x.mean().mean()),
                "mean_abs_change_own_lookback": float(sc.assign(x=sc[f"down_{k}"].abs()).groupby("i").x.mean().mean()),
                "within_origin_rank_corr_mean": float(sc.groupby("i").apply(lambda g: g[f"{k}_saved"].rank().corr(g[f"{k}_corrected"].rank())).mean())}
top = sc.groupby(["origin"]).D.mean().sort_values(ascending=False).head(8)
# traces
import liquid250_benchmark_20261125 as L
c = L.ctx(); bp, info, row_of = c["bp"], c["info"], c["row_of"]
F0 = np.load(R / "agg-all-signals-a1/features.npz", allow_pickle=True); F1 = np.load(OUT / "features_regular.npz", allow_pickle=True)
names = [str(x) for x in F0["names"]]
meta = pd.read_csv(R / "agg-all-signals-a1/rows.csv.gz")
pd_ = list(bp.dates); reg = json.loads((OUT / "build_audit.json").read_text())
def trace(origin, sym):
    a = next(a for a, x in enumerate(info) if sym in x["symbols"] and row_of[a] >= 0 and ((meta.origin == origin) & (meta.a == a)).any())
    n = meta.index[(meta.origin == origin) & (meta.a == a)][0]
    r = sc[(sc.origin == origin) & (sc.a == a)].iloc[0]
    i = pd_.index(origin)
    return {"origin": origin, "symbol": sym, "a": int(a), "panel_window_mom21": [pd_[i - 21], pd_[i]],
            "anomalies_in_63_panel_sessions": [d for d in reg["regular_not_in_panel"] + reg["panel_not_regular"] if pd_[i - 63] <= d <= origin],
            "features_saved": {f: float(F0["X"][n, names.index(f)]) for f in ("mom21", "mom63", "vol63", "rev5", "vol_ewma20", "bench_mom63", "asof_breadth")},
            "features_corrected": {f: float(F1["X"][n, names.index(f)]) for f in ("mom21", "mom63", "vol63", "rev5", "vol_ewma20", "bench_mom63", "asof_breadth")},
            "PRICE_RIDGE": {"saved": r.PRICE_RIDGE_saved, "own_lookback_only": r.PRICE_RIDGE_own, "corrected": r.PRICE_RIDGE_corrected},
            "ALL_RIDGE": {"saved": r.ALL_RIDGE_saved, "own_lookback_only": r.ALL_RIDGE_own, "corrected": r.ALL_RIDGE_corrected}, "D": r.D, "D_own": r.D_own}
res = {"per_year_mean_D": yr.to_dict(), "prediction_stats": stats, "largest_origins": top.to_dict(),
       "trace_affected": trace("2019-04-08", "RELIANCE"), "trace_control": trace("2023-06-12", "RELIANCE")}
(OUT / "description.json").write_text(json.dumps(res, indent=1, default=float)); print(json.dumps(res, indent=1, default=float))
