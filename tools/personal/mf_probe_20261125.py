#!/usr/bin/env python3
"""MF_PROBE_20261125: outcome-blind feasibility probe of point-in-time stock-level mutual-fund demand from official AMC monthly portfolio
disclosures (owner instruction 2026-11-25, part B). Reads the parsed sample (private-data research/mf-probe-20261125/holdings.json, produced from the
raw AMC workbooks by parse_untrusted.py in an isolated interpreter), maps ISIN -> exchange identity with the exchange's own daily file at the
portfolio date, and measures reach, update share, share-vs-price decomposition, cross-sectional variation and overlap with existing features
(momentum, quarterly shareholding MF %). No forward return or label is read."""
from __future__ import annotations

import datetime as dt
import io
import json
import sys
import zipfile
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

R = trhome.research()
OUT = R / "mf-probe-20261125"
IST = ZoneInfo("Asia/Kolkata")
MONTHS = {"2026-06-30": "NIMF-MONTHLY-PORTFOLIO-30-Jun-26.xls", "2026-07-31": "NIMF-MONTHLY-PORTFOLIO-31-July-26.xls",
          "2026-08-31": "NIMF-MONTHLY-PORTFOLIO-31-Aug-26.xls", "2026-09-30": "NIMF-MONTHLY-PORTFOLIO-30-Sep-26.xls",
          "2026-10-31": "NIMF-MONTHLY-PORTFOLIO-31-Oct-26.xls", "2019-06-30": "Reliance-Monthly-Portfolios-30-06-2019.xls"}
# exchange file used for the ISIN map: the last session of the portfolio month
BHAV_DAY = {"2026-06-30": "2026-06-30", "2026-07-31": "2026-07-31", "2026-08-31": "2026-08-31", "2026-09-30": "2026-09-30", "2026-10-31": "2026-10-30",
            "2019-06-30": "2019-06-28"}


def isin_map(day):
    z = zipfile.ZipFile(R / "nse-bhavcopy" / f"{day}.zip")
    df = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), dtype=str)
    df.columns = [c.strip() for c in df.columns]
    if "TckrSymb" in df.columns:
        df = df.rename(columns={"TckrSymb": "SYMBOL", "SctySrs": "SERIES", "ClsPric": "CLOSE"})
    df = df[df.SERIES.isin(["EQ", "BE", "BZ", "SM", "ST"])]
    return {r.ISIN.strip(): (r.SYMBOL.strip(), float(r.CLOSE)) for r in df.itertuples()}


def availability_rule(month_end: str) -> dt.datetime:
    """SEBI Master Circular for Mutual Funds 5.1.1: disclosure within 10 days of the close of the month. Proposed conservative availability:
    the end of the 10th calendar day (23:59 IST), never the month end."""
    d = dt.date.fromisoformat(month_end) + dt.timedelta(days=10)
    return dt.datetime.combine(d, dt.time(23, 59)).replace(tzinfo=IST)


def main():
    import liquid250_benchmark_20261125 as L
    c = L.ctx()
    info, p = c["info"], c["p"]
    panel = list(p.dates)
    ixp = {d: i for i, d in enumerate(panel)}
    issued = L.load_issued()
    grid = sorted(issued, key=ixp.get)
    sym2a = defaultdict(set)
    for a, x in enumerate(info):
        for s_ in x["symbols"]:
            sym2a[s_].add(a)
    H = json.loads((OUT / "holdings.json").read_text())
    SC = json.loads((OUT / "sheet_classes.json").read_text())
    res_all = {}
    for scope, keep in (("ALL_SCHEMES", None), ("ACTIVE_SCHEMES", {"ACTIVE_OR_OTHER"})):
        res_all[scope] = run_scope(scope, keep, H, SC, info, p, panel, ixp, issued, grid, sym2a, L)
    (OUT / "probe.json").write_text(json.dumps(res_all, indent=1, default=str))
    print(json.dumps(res_all, indent=1, default=str))


def run_scope(scope, keep, H, SC, info, p, panel, ixp, issued, grid, sym2a, L):
    agg = {}
    unmapped = {}
    for me, fn in MONTHS.items():
        im = isin_map(BHAV_DAY[me])
        q, v, isins = defaultdict(float), defaultdict(float), defaultdict(set)
        miss = set()
        for r in H[fn]["rows"]:
            if keep is not None and SC[fn].get(r["sheet"], {}).get("class") not in keep:
                continue
            if r["isin"] not in im:
                miss.add(r["isin"])                       # debt, unlisted, or not an exchange equity on that day
                continue
            sym, _ = im[r["isin"]]
            al = sym2a.get(sym, set())
            if len(al) != 1:
                miss.add(r["isin"])
                continue
            a = next(iter(al))
            if r["qty"] is not None:
                q[a] += r["qty"]
            if r["value_lakh"] is not None:
                v[a] += r["value_lakh"]
            isins[a].add(r["isin"])
        agg[me] = {"q": dict(q), "v": dict(v), "isins": {a: sorted(s) for a, s in isins.items()}, "close": {a: im[next(iter(isins[a]))][1] for a in isins}}
        unmapped[me] = len(miss)
    res = {"scope": scope, "sample": "Nippon India Mutual Fund only (one of 53 fund houses on the AMFI list); months 2026-06..2026-10 plus 2019-06", "unmapped_isins": unmapped}
    # reach on the liquid-250 roster: the first eligible benchmark origin after each disclosure's availability rule
    reach = {}
    for me in MONTHS:
        av = availability_rule(me)
        o1 = next((o for o in grid if dt.datetime.fromisoformat(o + "T15:30:00").replace(tzinfo=IST) >= av), None)
        if o1 is None:
            reach[me] = {"availability_rule": av.isoformat(), "first_eligible_origin": None, "note": "after the last issued origin 2026-10-19"}
            o_r = grid[-1]
        else:
            o_r = o1
        roster = [int(a) for a in issued[o_r]]
        held = [a for a in roster if agg[me]["q"].get(a, 0) > 0]
        reach[me] = {**reach.get(me, {}), "availability_rule": av.isoformat(), "first_eligible_origin": o1, "roster_origin_used": o_r, "roster": len(roster), "held_by_any_scheme": len(held),
                     "share_held": len(held) / len(roster)}
    res["reach"] = reach
    # month-to-month changes on the latest roster
    roster = [int(a) for a in issued[grid[-1]]]
    seq = ["2026-06-30", "2026-07-31", "2026-08-31", "2026-09-30", "2026-10-31"]
    ch = {}
    for m0, m1 in zip(seq, seq[1:]):
        A, B = agg[m0], agg[m1]
        rows = []
        for a in roster:
            q0, q1 = A["q"].get(a, 0.0), B["q"].get(a, 0.0)
            if q0 == 0 and q1 == 0:
                continue
            isin_changed = set(A["isins"].get(a, [])) != set(B["isins"].get(a, [])) and q0 > 0 and q1 > 0
            p0, p1 = A["close"].get(a), B["close"].get(a)
            v0, v1 = A["v"].get(a, 0.0), B["v"].get(a, 0.0)
            share_part = (q1 - q0) * (p1 or 0) / 1e5 if p1 else np.nan                                  # INR lakh
            price_part = q0 * ((p1 or 0) - (p0 or 0)) / 1e5 if (p0 and p1) else np.nan
            rows.append({"a": a, "q0": q0, "q1": q1, "dlogq": np.log(q1 / q0) if q0 > 0 and q1 > 0 else np.nan, "entry": q0 == 0, "exit": q1 == 0,
                         "isin_changed": isin_changed, "dv": v1 - v0, "share_part": share_part, "price_part": price_part})
        df = pd.DataFrame(rows)
        both = df[~df.entry & ~df.exit & ~df.isin_changed]
        ch[f"{m0}->{m1}"] = {"held_either_month": int(len(df)), "entries": int(df.entry.sum()), "exits": int(df.exit.sum()), "isin_changed": int(df.isin_changed.sum()),
                             "share_count_unchanged": float((both.q1 == both.q0).mean()), "abs_dlogq_ge_1pct": float((both.dlogq.abs() >= 0.01).mean()),
                             "dlogq_sd": float(both.dlogq.std()), "dlogq_iqr": [float(both.dlogq.quantile(.25)), float(both.dlogq.quantile(.75))],
                             "value_rise_with_no_share_increase": int(((both.dv > 0) & (both.q1 <= both.q0)).sum()),
                             "value_rise_rows": int((both.dv > 0).sum()),
                             "median_abs_price_part_share_of_dv": float(np.nanmedian(np.abs(both.price_part) / (np.abs(both.price_part) + np.abs(both.share_part))))}
        ch[f"{m0}->{m1}"]["_rows"] = df
    res["changes_on_latest_roster"] = {k: {kk: vv for kk, vv in v.items() if kk != "_rows"} for k, v in ch.items()}
    # overlap with existing features on the 2026-10-12 roster (first eligible origin for the September file): A1 momentum features, SHP MF %
    o_ex = "2026-10-12"
    i_ex = ixp[o_ex]
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz")
    F = np.load(R / "agg-all-signals-a1" / "features.npz", allow_pickle=True)
    names = [str(x) for x in F["names"]]
    rows_ex = meta.index[meta.origin == o_ex].to_numpy()
    fx = pd.DataFrame(F["X"][rows_ex], columns=names)
    fx["a"] = meta.loc[rows_ex, "a"].to_numpy()
    shp = defaultdict(list)
    cut = dt.datetime.fromisoformat(o_ex + "T15:30:00").replace(tzinfo=IST)
    for f in (R / "news" / "nse-shp" / "parsed").glob("*.json"):
        r = json.loads(f.read_text())
        vals = r.get("pct_canon") or ({k.lower(): float(v) * 100 for k, v in r["shares_pct"].items()} if r.get("shares_pct") else None)
        if not vals:
            continue
        try:
            b = dt.datetime.strptime(r["broadcast"], "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
            per = dt.datetime.strptime(r["period"], "%d-%b-%Y").date()
        except (KeyError, TypeError, ValueError):
            continue
        shp[r["symbol"]].append((b, per, vals.get("mutualfundsoruti")))

    def shp_asof(a, when):
        fl = [x for s_ in info[a]["symbols"] for x in shp.get(s_, ()) if x[0] <= when]
        if not fl:
            return None
        per = {}
        for b, pe, m in fl:
            if pe not in per or b > per[pe][0]:
                per[pe] = (b, m)
        ps = sorted(per)
        return {"period": str(ps[-1]), "broadcast": per[ps[-1]][0].isoformat(), "mf_pct": per[ps[-1]][1],
                "d_mf": (per[ps[-1]][1] - per[ps[-2]][1]) if len(ps) > 1 and per[ps[-1]][1] is not None and per[ps[-2]][1] is not None else None}
    d_sep = ch["2026-08-31->2026-09-30"]["_rows"].set_index("a")
    fx = fx.set_index("a")
    m_ = [a for a in fx.index if a in d_sep.index and np.isfinite(d_sep.loc[a, "dlogq"])]
    ov = {}
    for col in ("mom21", "mom63", "mom12_1", "rev5", "dp_signed21", "log_traded_value"):
        x, y = fx.loc[m_, col].to_numpy(float), d_sep.loc[m_, "dlogq"].to_numpy(float)
        ok = np.isfinite(x) & np.isfinite(y)
        ov[col] = {"spearman": float(spearmanr(x[ok], y[ok]).correlation), "n": int(ok.sum())}
    # quarterly overlap: Nippon Jun->Sep share change vs SHP d_mf for the Sep-2026 quarter (filings known by 2026-11-23, descriptive only)
    jun, sep = agg["2026-06-30"]["q"], agg["2026-09-30"]["q"]
    late = dt.datetime(2026, 11, 23, 15, 30, tzinfo=IST)
    xs, ys = [], []
    for a in roster:
        if jun.get(a, 0) > 0 and sep.get(a, 0) > 0:
            s_ = shp_asof(a, late)
            if s_ and s_["period"] == "2026-09-30" and s_["d_mf"] is not None:
                xs.append(np.log(sep[a] / jun[a]))
                ys.append(s_["d_mf"])
    ov["quarterly_dlogq_vs_shp_d_mf_sep2026"] = {"spearman": float(spearmanr(xs, ys).correlation), "n": len(xs)}
    res["overlap_2026_10_12"] = ov
    # worked example: the liquid-250 stock with the largest absolute Aug->Sep share change among matched rows
    cand = d_sep.loc[m_].assign(absd=lambda t: t.dlogq.abs()).sort_values("absd", ascending=False)
    a = int(cand.index[0])
    fn_sep = MONTHS["2026-09-30"]
    tag = lambda fn, r: {**r, "scheme_name": SC[fn].get(r["sheet"], {}).get("name"), "scheme_class": SC[fn].get(r["sheet"], {}).get("class")}   # noqa: E731
    raw = [tag(fn_sep, r) for r in H[fn_sep]["rows"] if r["isin"] in agg["2026-09-30"]["isins"].get(a, []) and (keep is None or SC[fn_sep].get(r["sheet"], {}).get("class") in keep)]
    fa = MONTHS["2026-08-31"]
    raw_aug = [tag(fa, r) for r in H[fa]["rows"] if r["isin"] in agg["2026-08-31"]["isins"].get(a, []) and (keep is None or SC[fa].get(r["sheet"], {}).get("class") in keep)]
    res["worked_example"] = {"identity_a": a, "ident": info[a]["ident"], "symbols": info[a]["symbols"], "isins_sep": agg["2026-09-30"]["isins"][a],
                             "source": f"https://mf.nipponindiaim.com/InvestorServices/FactsheetsDocuments/{fn_sep}", "portfolio_date": "2026-09-30",
                             "first_availability_evidence": "server Last-Modified Fri 09 Oct 2026 14:25:28 GMT (19:55 IST); Wayback first capture 2026-10-09 19:11:51 UTC, digest 7LXSXZLS... equal to the file fetched 2026-11-25",
                             "availability_rule": availability_rule("2026-09-30").isoformat(), "first_eligible_origin": "2026-10-12",
                             "raw_rows_sep": raw[:12], "raw_rows_aug": raw_aug[:12], "q_aug": agg["2026-08-31"]["q"].get(a), "q_sep": agg["2026-09-30"]["q"].get(a),
                             "close_aug": agg["2026-08-31"]["close"].get(a), "close_sep": agg["2026-09-30"]["close"].get(a),
                             "dlogq": float(d_sep.loc[a, "dlogq"]), "dv_lakh": float(d_sep.loc[a, "dv"]), "share_part_lakh": float(d_sep.loc[a, "share_part"]), "price_part_lakh": float(d_sep.loc[a, "price_part"]),
                             "existing_features_at_origin": {k: float(fx.loc[a, k]) for k in ("mom21", "mom63", "mom12_1", "dp_signed21", "log_traded_value")},
                             "shp_known_at_origin": shp_asof(a, cut)}
    # carry-forward: share of 2026 grid origins that receive a newly disclosed month
    firsts = set()
    for me in ("2026-06-30", "2026-07-31", "2026-08-31", "2026-09-30"):
        firsts.add(reach[me]["first_eligible_origin"])
    span = [o for o in grid if "2026-07-13" <= o <= "2026-10-19"]
    res["carry_forward"] = {"origins_2026-07-13..2026-10-19": len(span), "origins_with_a_new_month": sorted(f for f in firsts if f in span),
                            "share_new": len([f for f in firsts if f in span]) / len(span)}
    return res


if __name__ == "__main__":
    main()
