#!/usr/bin/env python3
"""SLB_FEE_FEASIBILITY_20261125: outcome-blind feasibility of securities-lending FEE features (level, spike, tenor-normalised stress) for the liquid-250
benchmark rows, from the 814 held SLBS files (session before each origin). Distinct from the closed SLB_A1 open-position ratio. No return, label or
outcome is read. A missing lending trade is MISSING, never a zero fee.

Per issued row (origin, issuer): the quantity-weighted close lending price over all series traded that session, normalised by the cash close and the
days to each series' expiry: ann_fee = sum(q * fee / cash_close * 365 / days) / sum(q) (percent per year). Spike = ann_fee / the issuer's median
ann_fee over its previous observed samples (>= 3 samples, previous 26 weekly origins). Stress events at fixed, pre-stated thresholds."""
from __future__ import annotations

import bisect
import datetime as dt
import json
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
SLB = R / "nse-slb"
OUT = R / "slb-fee-feasibility-20261125"
B_LAPLACE = 8.24                      # matured-median MAE scale on TR_LIQ250_BENCHMARK_V2 (Laplace b), planning only
LEVELS = (5.0, 10.0, 20.0)            # annualised fee thresholds, percent per year (stated before any computation)
SPIKES = (3.0, 5.0)


@lru_cache(maxsize=None)
def cash_close(day):
    from app.forecast import bhavpanel as BP
    df = BP.parse_zip((R / "nse-bhavcopy" / f"{day}.zip").read_bytes())
    return dict(zip(df["symbol"], df["close"]))


def fees(day: str) -> dict:
    """symbol -> (ann_fee %, total qty, series count) from SLBM_BC for `day`; only series with a trade."""
    f = SLB / f"SLBM_BC_{day[8:10]}{day[5:7]}{day[:4]}.DAT"
    if not f.exists():
        return {}
    cc = cash_close(day)
    d0 = dt.date.fromisoformat(day)
    acc = {}
    for line in f.read_text(encoding="latin-1").splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) < 17:
            continue
        sym, exp = p[1], p[3]
        try:
            fee, qty = float(p[9]), float(p[11] or 0)
            days = (dt.datetime.strptime(exp, "%d-%b-%Y").date() - d0).days
        except ValueError:
            continue
        px = cc.get(sym)
        if qty <= 0 or fee <= 0 or days <= 0 or not px:
            continue
        a = acc.setdefault(sym, [0.0, 0.0, 0])
        a[0] += qty * fee / px * 365.0 / days * 100.0
        a[1] += qty
        a[2] += 1
    return {s: (v[0] / v[1], v[1], v[2]) for s, v in acc.items()}


def main():
    import liquid250_benchmark_20261125 as L
    OUT.mkdir(parents=True, exist_ok=True)
    info = L.ctx()["info"]
    issued = L.load_issued()
    held = sorted(f.stem for f in (R / "nse-bhavcopy").glob("2*.zip"))
    tab = pd.read_csv(R / "point-combo-c1" / "issued_table.csv.gz", usecols=["origin", "a"])
    rows, hist = [], {}
    for o in sorted(tab.origin.unique()):
        d = held[bisect.bisect_left(held, o) - 1]
        fz = fees(d)
        for a in issued[o]:
            sym = next((s for s in reversed(info[int(a)]["symbols"]) if s in fz), None)
            ident = info[int(a)]["ident"]
            prev = hist.get(ident, [])
            base = float(np.median([x for _, x in prev[-26:]])) if len([1 for _ in prev[-26:]]) >= 3 else np.nan
            if sym is None:
                rows.append((o, int(a), ident, np.nan, np.nan, 0, base))
                continue
            af, q, ns = fz[sym]
            rows.append((o, int(a), ident, af, q, ns, base))
            hist.setdefault(ident, []).append((o, af))
    df = pd.DataFrame(rows, columns=["origin", "a", "ident", "ann_fee", "qty", "series", "base"])
    df["spike"] = df.ann_fee / df.base
    df.to_csv(OUT / "rows.csv.gz", index=False)
    n_or = df.origin.nunique()
    cov = df.ann_fee.notna()
    res = {"rows": int(len(df)), "origins": int(n_or), "fee_observed_share": float(cov.mean()),
           "fee_observed_share_by_year": df.assign(y=df.origin.str[:4]).groupby("y").ann_fee.apply(lambda s: round(float(s.notna().mean()), 3)).to_dict(),
           "ann_fee_pct_quantiles_observed": {str(q): float(df.ann_fee.quantile(q)) for q in (0.1, 0.25, 0.5, 0.75, 0.9, 0.99)},
           "spike_defined_share": float(df.spike.notna().mean())}
    ev = {}
    for name, m in [*[(f"ann_fee>={t:g}%", df.ann_fee >= t) for t in LEVELS], *[(f"spike>={k:g}x", df.spike >= k) for k in SPIKES]]:
        e = df[m.fillna(False)]
        q = len(e) / len(df)
        months = e.assign(m=e.origin.str[:7]).groupby(["ident", "m"]).ngroups
        ev[name] = {"rows": int(len(e)), "share_of_rows": q, "issuers": int(e.ident.nunique()), "origins_with_event": int(e.origin.nunique()),
                    "issuer_month_clusters": int(months),
                    "point_mae_needed_true_shift_pp_for_0.10": float(np.sqrt(0.2 * B_LAPLACE / q)) if q > 0 else None,
                    "rank_ic_increment_0.010_needs_mean_shift_pp": float(0.010 * 9.4 / np.sqrt(q * (1 - q))) if 0 < q < 1 else None}
    res["events"] = ev
    # novelty vs the closed SLB_A1 short-interest ratio and the OPT comparator's borrow-sensitive features (covered rows only)
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz", usecols=["origin", "a"])
    F = np.load(R / "opt-a1" / "features-new.npz", allow_pickle=True)
    of = pd.concat([meta, pd.DataFrame(F["X"], columns=list(F["names"]))], axis=1)
    x = df.merge(of, on=["origin", "a"], how="left")
    nov = {}
    for c in ("fut_basis", "cp_spread", "iv_skew", "iv_atm", "log_mcap"):
        t = x[["origin", "ann_fee", c]].dropna()
        per = t.groupby("origin").apply(lambda g: g.ann_fee.rank().corr(g[c].rank()) if len(g) >= 15 else np.nan).dropna()
        nov[c] = {"origins": int(len(per)), "median_within_origin_spearman": float(per.median()) if len(per) else None}
    res["novelty_within_origin_spearman_vs_OPT_features"] = nov
    res["note"] = ("planning formulas: point-MAE gain ~ q * delta^2 / (2b) for a correctly signed shift delta on a share q of rows (Laplace b = 8.24); "
                   "rank-IC from a flag on share q with mean shift delta ~ delta * sqrt(q(1-q)) / 9.4 (within-date SD 9.4 pp)")
    (OUT / "feasibility.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
