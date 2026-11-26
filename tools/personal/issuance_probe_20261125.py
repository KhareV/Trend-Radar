#!/usr/bin/env python3
"""ISSUANCE_PROBE_20261125: outcome-blind provenance-and-coverage probe of net share issuance from the exchange's own daily market-cap file
(PR zip -> MCAP<ddmmyyyy>.csv: Symbol, Series, Issue Size, Close, Market Cap), held from 2024-02 in private-data research/nse-pr (owner
instruction 2026-11-25, part B step 11). Splits and bonuses (exchange Bc records, same PR zip) are removed so that only new or extinguished shares
count. Availability: the PR file of session d is posted about 16:35 IST on d (NSE archive Last-Modified 11:05-11:06 UTC on 2026-08-19 and
2026-11-20), after the 15:30 cutoff, so an origin uses the file of the PREVIOUS session. No forward return or label is read."""
from __future__ import annotations

import gzip
import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

R = trhome.research()
PR = R / "nse-pr"
OUT = R / "issuance-probe-20261125"
LOOKBACK = 252                                   # sessions (about 12 months)
EQ_SERIES = {"EQ", "BE", "BZ"}


def load_mcap():
    days = {}
    for f in sorted(PR.glob("*-mcap.csv.gz")):
        df = pd.read_csv(io.BytesIO(gzip.decompress(f.read_bytes())), dtype=str)
        df.columns = [c.strip() for c in df.columns]
        df = df[df["Series"].str.strip().isin(EQ_SERIES)]
        days[f.name[:10]] = {r.Symbol.strip(): (float(r._3), float(r._4)) for r in df.itertuples() if str(r._3).strip() not in ("", "nan") and str(r._4).strip() not in ("", "nan")}
    return days


def share_factors():
    """symbol -> list of (ex_date, factor): split 'FROM RS a TO RS b' -> a/b; bonus 'x:y' -> (x + y)/y (x new for every y held)."""
    out = defaultdict(dict)
    for f in sorted(PR.glob("*-bc.csv")):
        try:
            df = pd.read_csv(f, dtype=str)
        except Exception:                       # noqa: BLE001
            continue
        for r in df.itertuples():
            if str(r.SERIES).strip() not in EQ_SERIES:
                continue
            pur = str(r.PURPOSE).upper()
            ex = str(r.EX_DT).strip()
            try:
                exd = pd.to_datetime(ex, format="%d/%m/%Y").strftime("%Y-%m-%d")
            except ValueError:
                continue
            fac = None
            m = re.search(r"(?:SPLI?T|SUB.?DIV).*?(?:RS\.?|RE\.?)\s*([\d.]+).*?(?:RS\.?|RE\.?)\s*([\d.]+)", pur)       # 'FVSPLT FRM RS 10 TO RS 2'

            if m and float(m.group(2)) > 0:
                fac = float(m.group(1)) / float(m.group(2))
            m2 = re.search(r"BONUS\s*(\d+)\s*:\s*(\d+)", pur)
            if m2 and float(m2.group(2)) > 0:
                fac = (fac or 1.0) * (float(m2.group(1)) + float(m2.group(2))) / float(m2.group(2))
            if fac and fac != 1.0:
                out[str(r.SYMBOL).strip()][exd] = fac
    return out


def continuity_factors(mc, mdays):
    """symbol -> {day: factor}: a day-over-day issue-size ratio >= 1.2 (or <= 1/1.2) with the market cap nearly unchanged
    (|log(size ratio x price ratio)| < 0.15) is a split, bonus or consolidation, not new shares. Independent of the Bc records, which miss some splits."""
    out = defaultdict(dict)
    for d0, d1 in zip(mdays, mdays[1:]):
        a0, a1 = mc[d0], mc[d1]
        for s_, (z1, c1) in a1.items():
            v = a0.get(s_)
            if v is None or v[0] <= 0 or c1 <= 0 or v[1] <= 0:
                continue
            r = z1 / v[0]
            if (r >= 1.2 or r <= 1 / 1.2) and abs(np.log(r * c1 / v[1])) < 0.15:
                out[s_][d1] = r
    return out


def main():
    import liquid250_benchmark_20261125 as L
    OUT.mkdir(parents=True, exist_ok=True)
    c = L.ctx()
    info, p = c["info"], c["p"]
    panel = list(p.dates)
    ixp = {d: i for i, d in enumerate(panel)}
    issued = L.load_issued()
    grid = sorted(issued, key=ixp.get)
    mc = load_mcap()
    mdays = sorted(mc)
    fac_bc = share_factors()
    fac_ct = continuity_factors(mc, mdays)
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz")
    F = np.load(R / "agg-all-signals-a1" / "features.npz", allow_pickle=True)
    names = [str(x) for x in F["names"]]
    X = F["X"]                                                           # load once (NpzFile decompresses on every access)
    fidx = {(o, int(a)): k for k, (o, a) in enumerate(zip(meta.origin, meta.a))}

    def size_at(a, day):
        for s_ in reversed(info[a]["symbols"]):
            v = mc.get(day, {}).get(s_)
            if v is not None:
                return s_, v[0]
        return None, None
    rows = []
    for o in grid:
        if o <= mdays[0]:
            continue
        prev = max(d for d in mdays if d < o)                       # previous session's file (posted ~16:35 IST that day)
        i_prev = ixp.get(prev)
        old = None
        if i_prev is not None and i_prev - LOOKBACK >= 0:
            cand = panel[i_prev - LOOKBACK]
            old = cand if cand in mc else max((d for d in mdays if d <= cand), default=None)
        prev_o = grid[grid.index(o) - 1]
        prev_o_file = max((d for d in mdays if d < prev_o), default=None)
        for a in issued[o]:
            a = int(a)
            s_, v = size_at(a, prev)
            r = {"origin": o, "a": a, "file": prev, "symbol": s_, "size": v}
            if v is not None and old is not None and old >= mdays[0]:
                s0, v0 = size_at(a, old)
                if v0:
                    f_bc, f_ct = 1.0, 1.0
                    for sym in info[a]["symbols"]:
                        for exd, x in fac_bc.get(sym, {}).items():
                            if old < exd <= prev:
                                f_bc *= x
                        for d_, x in fac_ct.get(sym, {}).items():
                            if old < d_ <= prev:
                                f_ct *= x
                    f_ = f_ct if f_ct != 1.0 else f_bc            # the observed re-basing wins; the Bc record is the fallback
                    r.update({"size_12m": v0, "factor_bc": f_bc, "factor_continuity": f_ct, "split_bonus_factor": f_, "net_issuance": float(np.log(v / (v0 * f_)))})
            if v is not None and prev_o_file is not None:
                _, vp = size_at(a, prev_o_file)
                r["changed_since_prev_origin"] = (vp is not None and abs(v - vp) > 0.5)
            k = fidx.get((o, a))
            if k is not None:
                for col in ("log_traded_value", "mom63", "mom12_1", "ins_promo_netsell126", "e_rev_yoy", "vol63"):
                    r[col] = float(X[k, names.index(col)])
            rows.append(r)
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "rows.csv.gz", index=False)
    ex = df[df.origin.isin(L.exposed())]
    yr = ex.assign(y=ex.origin.str[:4]).groupby("y").agg(rows=("a", "size"), with_size=("size", lambda s: float(s.notna().mean())),
                                                         with_12m=("net_issuance", lambda s: float(s.notna().mean())),
                                                         nonzero=("net_issuance", lambda s: float((s.abs() > 0.001).mean())))
    ni = ex.net_issuance.dropna()
    res = {"mcap_files": len(mdays), "first_file": mdays[0], "last_file": mdays[-1],
           "availability": "PR zip of session d posted ~16:35 IST on d (NSE archive Last-Modified 2026-08-19 11:06:04 UTC, 2026-11-20 11:05:04 UTC); origin o uses the PR file of the previous session",
           "exposed_rows_from_first_file": int(len(ex)), "origins": int(ex.origin.nunique()),
           "coverage_by_year": yr.reset_index().to_dict("records"),
           "fresh_change_share_per_origin": float(ex.changed_since_prev_origin.mean()),
           "net_issuance": {"rows": int(len(ni)), "share_nonzero_abs_gt_0.1pct": float((ni.abs() > 0.001).mean()), "share_abs_gt_1pct": float((ni.abs() > 0.01).mean()),
                            "share_negative_lt_-0.1pct": float((ni < -0.001).mean()), "quantiles": {q: float(ni.quantile(q)) for q in (0.01, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99)},
                            "within_origin_sd_median": float(ex.dropna(subset=["net_issuance"]).groupby("origin").net_issuance.std().median()),
                            "rows_with_split_or_bonus_removed": int((ex.split_bonus_factor.fillna(1) != 1).sum()),
                            "rows_factor_bc_only": int(((ex.factor_bc.fillna(1) != 1) & (ex.factor_continuity.fillna(1) == 1)).sum()),
                            "rows_factor_continuity_only": int(((ex.factor_bc.fillna(1) == 1) & (ex.factor_continuity.fillna(1) != 1)).sum()),
                            "rows_factor_both_agree_5pct": int(((ex.factor_bc.fillna(1) != 1) & (ex.factor_continuity.fillna(1) != 1) & (np.abs(np.log(ex.factor_bc.fillna(1) / ex.factor_continuity.fillna(1))) < 0.05)).sum()),
                            "rows_factor_both_disagree": int(((ex.factor_bc.fillna(1) != 1) & (ex.factor_continuity.fillna(1) != 1) & (np.abs(np.log(ex.factor_bc.fillna(1) / ex.factor_continuity.fillna(1))) >= 0.05)).sum()),
                            "rows_abs_gt_0.18_after_removal": int((ni.abs() > 0.18).sum())},
           "overlap_spearman_pooled": {}}
    m = ex.dropna(subset=["net_issuance"])
    for col in ("log_traded_value", "mom63", "mom12_1", "ins_promo_netsell126", "e_rev_yoy", "vol63"):
        ok = m[col].notna()
        per = [spearmanr(g.net_issuance[g[col].notna()], g[col][g[col].notna()]).correlation for _, g in m[ok].groupby("origin") if g[col].notna().sum() > 30]
        res["overlap_spearman_pooled"][col] = {"mean_within_origin": float(np.nanmean(per)), "origins": len(per)}
    # worked example: the largest positive 12-month net issuance on the last exposed origin
    last = ex[ex.origin == ex.origin.max()].dropna(subset=["net_issuance"]).sort_values("net_issuance", ascending=False)
    w = last.iloc[0]
    a = int(w.a)
    res["worked_example"] = {"origin": w.origin, "a": a, "ident": info[a]["ident"], "symbols": info[a]["symbols"], "file_used": w.file, "issue_size": w["size"],
                             "issue_size_12m_earlier": w.size_12m, "split_bonus_factor": w.split_bonus_factor, "net_issuance_log": w.net_issuance,
                             "bc_records": {s_: fac_bc.get(s_, {}) for s_ in info[a]["symbols"]}, "continuity_events": {s_: fac_ct.get(s_, {}) for s_ in info[a]["symbols"]},
                             "existing_features": {k: (None if pd.isna(w[k]) else float(w[k])) for k in ("log_traded_value", "mom63", "mom12_1", "ins_promo_netsell126", "e_rev_yoy")}}
    res["history"] = {"exposed_origins_with_12m_issuance": int(m.origin.nunique()), "first_origin_with_12m_issuance": m.origin.min() if len(m) else None}
    (OUT / "probe.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
