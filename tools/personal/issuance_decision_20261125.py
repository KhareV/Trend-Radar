#!/usr/bin/env python3
"""ISSUANCE_DECISION_20261125: outcome-blind origin reconciliation and feature verification for the net-share-issuance ranking hypothesis
(owner instruction 2026-11-25). No forward return or label is read.

Sources and availability (never a quarter-end date as an availability date):
  DAILY   exchange PR zip -> MCAP issue size, file of session d posted ~16:35 IST on d (NSE archive Last-Modified 11:05-11:06 UTC, two samples):
          origin o uses the file of the latest session strictly before o.
  QTR     exchange shareholding-pattern XBRL (raw kept for pre-2025-taxonomy filings): total fully paid-up equity shares as of the period end;
          available from its exchange broadcastDate (for 2021 periods this is the January 2022 batch re-broadcast, later than submission:
          conservative); the latest broadcast for a period that is <= the cutoff is used (revisions honoured as-of).
Feature: x = log(S_now / (S_12m * F)) with F the split/bonus factor between the two as-of dates; S_12m is the count as of the date 365 days
before S_now's as-of date (daily file at or before it; else the quarter-end filing within +-46 days of it, broadcast by the cutoff).
Source priority: DAILY for either end whenever a daily file exists for that end; QTR otherwise.
Split/bonus factor F: exchange Bc records (FVSPLT / BONUS) over the span; on daily-covered parts also the price-continuity re-basing test
(observed re-basing wins). A span whose raw ratio is within 3% of a standard split/bonus ratio with neither signal is UNRESOLVED -> missing."""
from __future__ import annotations

import bisect
import datetime as dt
import gzip
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402
import issuance_probe_20261125 as IP            # noqa: E402

R = trhome.research()
OUT = R / "issuance-decision-20261125"
IST = ZoneInfo("Asia/Kolkata")
QEND = {"03-31", "06-30", "09-30", "12-31"}
STD_RATIOS = (2.0, 5.0, 10.0, 1.5, 3.0, 1.25, 4.0, 2.5, 1.333333)


def shp_totals():
    raw = R / "news" / "nse-shp" / "raw"
    tot = {}
    for f in raw.glob("*.xml.gz"):
        t = gzip.decompress(f.read_bytes()).decode("utf-8", "ignore")
        v = [int(x) for x in re.findall(r"<in-bse-shp:NumberOfFullyPaidUpEquityShares[^>]*>(\d+)<", t)]
        if v:
            tot[f.name.split(".")[0]] = max(v)
    recs = defaultdict(list)                     # symbol -> [(period_date, broadcast_dt, recordId, total or None)]
    for f in (R / "news" / "nse-shp" / "parsed").glob("*.json"):
        r = json.loads(f.read_text())
        try:
            per = dt.datetime.strptime(r["period"], "%d-%b-%Y").date()
            b = dt.datetime.strptime(r["broadcast"], "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
        except (KeyError, TypeError, ValueError):
            continue
        recs[r["symbol"]].append((per, b, str(r["recordId"]), tot.get(str(r["recordId"]))))
    return recs, len(tot)


def main():
    import liquid250_benchmark_20261125 as L
    OUT.mkdir(parents=True, exist_ok=True)
    c = L.ctx()
    info = c["info"]
    issued = L.load_issued()
    exposed = sorted(L.exposed())
    mc = IP.load_mcap()
    mdays = sorted(mc)
    first_daily = mdays[0]
    fac_bc = IP.share_factors()
    fac_ct = IP.continuity_factors(mc, mdays)
    recs, n_raw = shp_totals()

    def daily_at(a, day_max, strict):
        k = (bisect.bisect_left if strict else bisect.bisect_right)(mdays, day_max)
        if k == 0:
            return None
        d = mdays[k - 1]
        for s_ in reversed(info[a]["symbols"]):
            v = mc[d].get(s_)
            if v is not None:
                return (d, v[0], s_)
        return None

    def qtr_at(a, cut, target=None):
        """latest quarter-end filing broadcast by the cutoff (target=None), or the quarter-end filing nearest to `target` within 46 days."""
        best = {}
        for s_ in info[a]["symbols"]:
            for per, b, rid, tot in recs.get(s_, ()):
                if b > cut or per.strftime("%m-%d") not in QEND:
                    continue
                if per not in best or b > best[per][0]:
                    best[per] = (b, rid, tot, s_)
        if not best:
            return None
        if target is None:
            per = max(best)
        else:
            cand = [p for p in best if abs((p - target).days) <= 46]
            if not cand:
                return None
            per = min(cand, key=lambda p: abs((p - target).days))
        b, rid, tot, s_ = best[per]
        return (per.isoformat(), tot, rid, b.isoformat(), s_)

    def factor(a, d0, d1):
        f_bc, f_ct = 1.0, 1.0
        for s_ in info[a]["symbols"]:
            for exd, x in fac_bc.get(s_, {}).items():
                if d0 < exd <= d1:
                    f_bc *= x
            for d_, x in fac_ct.get(s_, {}).items():
                if d0 < d_ <= d1:
                    f_ct *= x
        return f_bc, f_ct

    rows = []
    prev_key = {}
    for o in exposed:
        cut = dt.datetime.fromisoformat(o + "T15:30:00").replace(tzinfo=IST)
        for a in issued[o]:
            a = int(a)
            r = {"origin": o, "a": a}
            cur = daily_at(a, o, strict=True) if o > first_daily else None
            if cur:
                r.update(cur_src="DAILY", cur_asof=cur[0], cur_avail=f"{cur[0]}T16:35+05:30 (assumed from two Last-Modified samples)", s_now=cur[1], cur_key=("D", cur[1]))
            else:
                q = qtr_at(a, cut)
                if q and q[1]:
                    r.update(cur_src="QTR", cur_asof=q[0], cur_avail=q[3], s_now=q[1], cur_key=("Q", q[2]))
                elif q:
                    r.update(cur_src="QTR_NO_TOTAL", cur_asof=q[0], cur_avail=q[3])
                else:
                    r.update(cur_src="NONE")
            if r.get("s_now"):
                tgt = dt.date.fromisoformat(r["cur_asof"]) - dt.timedelta(days=365)
                if tgt.isoformat() >= first_daily:
                    old = daily_at(a, tgt.isoformat(), strict=False)
                    if old:
                        r.update(old_src="DAILY", old_asof=old[0], s_old=old[1])
                if "s_old" not in r:
                    q = qtr_at(a, cut, target=tgt)
                    if q and q[1]:
                        r.update(old_src="QTR", old_asof=q[0], old_avail=q[3], s_old=q[1])
                    elif q:
                        r.update(old_src="QTR_NO_TOTAL")
                    else:
                        r.update(old_src="NONE")
                if r.get("s_old"):
                    f_bc, f_ct = factor(a, r["old_asof"], r["cur_asof"])
                    f = f_ct if f_ct != 1.0 else f_bc
                    raw_ratio = r["s_now"] / r["s_old"]
                    unresolved = (f == 1.0 and any(abs(raw_ratio / k - 1) < 0.03 for k in STD_RATIOS) and r["old_src"] == "QTR")
                    conflict = f_bc != 1.0 and f_ct != 1.0 and abs(np.log(f_bc / f_ct)) >= 0.05
                    r.update(f_bc=f_bc, f_ct=f_ct, factor=f, raw_ratio=raw_ratio, unresolved=unresolved, conflict=conflict,
                             x=(np.nan if (unresolved or conflict) else float(np.log(raw_ratio / f))))
            k = r.get("cur_key")
            r["fresh"] = bool(k is not None and prev_key.get(a) is not None and k != prev_key.get(a))
            r["first_seen"] = k is not None and prev_key.get(a) is None
            if k is not None:
                prev_key[a] = k
            r.pop("cur_key", None)
            rows.append(r)
    df = pd.DataFrame(rows)
    df["usable"] = df.x.notna()
    df.to_csv(OUT / "rows.csv.gz", index=False)
    g = df.groupby("origin")
    per = pd.DataFrame({
        "eligible": g.size(), "usable": g.usable.sum(),
        "cur_src": g.cur_src.agg(lambda s: "+".join(f"{k}:{v}" for k, v in s.value_counts().items())),
        "old_src": g.old_src.agg(lambda s: "+".join(f"{k}:{v}" for k, v in s.dropna().value_counts().items())),
        "cur_asof_range": g.cur_asof.agg(lambda s: f"{s.dropna().min()}..{s.dropna().max()}" if s.notna().any() else ""),
        "old_asof_range": g.old_asof.agg(lambda s: f"{s.dropna().min()}..{s.dropna().max()}" if s.notna().any() else ""),
        "fresh_share_of_usable": g.apply(lambda t: float(t.loc[t.usable, "fresh"].mean()) if t.usable.any() else np.nan),
        "unresolved": g.unresolved.sum(), "conflict": g.conflict.sum()})
    per["usable_share"] = per.usable / per.eligible

    def regime(row):
        if row.usable == 0:
            return "NONE"
        if row.cur_src.startswith("DAILY") and row.old_src.startswith("DAILY"):
            return "DAILY_DAILY"
        if row.cur_src.startswith("DAILY"):
            return "BRIDGE_DAILY_NOW_QTR_OLD"
        return "QTR_QTR"
    per["regime"] = per.apply(regime, axis=1)
    per.to_csv(OUT / "origins.csv")
    summ = {"exposed_origins": len(exposed), "raw_shp_totals": n_raw, "first_daily_file": first_daily,
            "origins_by_regime": per.regime.value_counts().to_dict(),
            "origins_usable_ge1": int((per.usable >= 1).sum()), "origins_usable_ge40": int((per.usable >= 40).sum()),
            "origins_usable_share_ge80pct": int((per.usable_share >= 0.8).sum()),
            "first_origin_usable_ge40": per[per.usable >= 40].index.min(), "usable_rows": int(df.usable.sum()), "eligible_rows": int(len(df)),
            "rows_unresolved": int(df.unresolved.fillna(False).sum()), "rows_conflict": int(df.conflict.fillna(False).sum()),
            "regime_detail": {k: {"origins": int((per.regime == k).sum()), "first": per[per.regime == k].index.min(), "last": per[per.regime == k].index.max(),
                                  "mean_usable_share": float(per[per.regime == k].usable_share.mean()), "mean_fresh_share": float(per[per.regime == k].fresh_share_of_usable.mean())}
                              for k in per.regime.unique()}}
    # overlap reconciliation: quarter-end SHP total vs the exchange issue size on the last daily file <= the period end
    rec = []
    for s_, lst in recs.items():
        for per_d, b, rid, tot in lst:
            p_ = per_d.isoformat()
            if tot is None or p_ < first_daily or per_d.strftime("%m-%d") not in QEND:
                continue
            ds = [d for d in mdays if d <= p_]
            v = mc[ds[-1]].get(s_) if ds else None
            if v:
                rec.append({"symbol": s_, "period": p_, "recordId": rid, "shp_total": tot, "daily_issue_size": v[0], "daily_file": ds[-1], "ratio": tot / v[0]})
    rc = pd.DataFrame(rec)
    rc.to_csv(OUT / "overlap_reconciliation.csv", index=False)
    lr = np.abs(np.log(rc.ratio))
    summ["overlap_reconciliation"] = {"pairs": int(len(rc)), "periods": sorted(rc.period.unique().tolist()), "exact": float((rc.shp_total == rc.daily_issue_size).mean()),
                                      "within_0.1pct": float((lr < 0.001).mean()), "within_1pct": float((lr < 0.01).mean()), "beyond_5pct": int((lr >= 0.05).sum()),
                                      "shp_above_daily_share": float((rc.ratio > 1.0005).mean()), "shp_below_daily_share": float((rc.ratio < 0.9995).mean()),
                                      "largest": rc.assign(l=lr).sort_values("l", ascending=False).head(8)[["symbol", "period", "shp_total", "daily_issue_size", "ratio"]].to_dict("records")}
    # the 58 conflicting stock-date rows of the earlier probe: distinct corporate actions
    pr = pd.read_csv(R / "issuance-probe-20261125" / "rows.csv.gz")
    pr = pr[pr.origin.isin(exposed)]
    cf = pr[(pr.factor_bc.fillna(1) != 1) & (pr.factor_continuity.fillna(1) != 1) & (np.abs(np.log(pr.factor_bc.fillna(1) / pr.factor_continuity.fillna(1))) >= 0.05)]
    ev = cf.groupby(["symbol", "factor_bc", "factor_continuity"]).agg(rows=("origin", "size"), first=("origin", "min"), last=("origin", "max")).reset_index()
    detail = []
    for e in ev.itertuples():
        bc = {d: x for d, x in fac_bc.get(e.symbol, {}).items()}
        ct = {d: x for d, x in fac_ct.get(e.symbol, {}).items()}
        detail.append({"symbol": e.symbol, "rows": int(e.rows), "origins": f"{e.first}..{e.last}", "factor_bc": e.factor_bc, "factor_continuity": e.factor_continuity,
                       "bc_records": bc, "continuity_events": ct})
    summ["probe_conflicts"] = {"rows": int(len(cf)), "distinct_events": int(len(ev)), "events": detail}
    # overlap with actual market capitalisation (daily era, current end), mean within-origin Spearman
    d2 = df[df.usable & (df.cur_src == "DAILY")].copy()
    d2["log_mcap"] = [np.log(mc[r.cur_asof][s][0] * mc[r.cur_asof][s][1]) if (s := next((x for x in reversed(info[r.a]["symbols"]) if x in mc[r.cur_asof]), None)) else np.nan
                      for r in d2.itertuples()]
    sp = [spearmanr(t.x, t.log_mcap).correlation for _, t in d2.groupby("origin") if t.log_mcap.notna().sum() > 30]
    summ["overlap_log_market_cap"] = {"mean_within_origin_spearman": float(np.nanmean(sp)), "origins": len(sp)}
    xs = df[df.usable]
    summ["distribution_usable"] = {"rows": int(len(xs)), "share_nonzero_gt_0.1pct": float((xs.x.abs() > 0.001).mean()), "share_gt_1pct": float((xs.x.abs() > 0.01).mean()),
                                   "share_negative": float((xs.x < -0.001).mean()), "tie_share_at_zero_band": float((xs.x.abs() <= 0.001).mean()),
                                   "top5pct_rows_share_of_abs_sum": float(np.sort(xs.x.abs().to_numpy())[::-1][: int(0.05 * len(xs))].sum() / xs.x.abs().sum())}
    (OUT / "summary.json").write_text(json.dumps(summ, indent=1, default=str))
    print(json.dumps(summ, indent=1, default=str))


if __name__ == "__main__":
    main()
