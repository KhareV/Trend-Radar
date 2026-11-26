#!/usr/bin/env python3
"""RATING_CENSUS_20261125: outcome-blind census of credit-rating actions disclosed by listed issuers to NSE (SEBI LODR Reg 30), from the held
announcement store (store issuers), per year and per action class, with reach on the liquid-250 issued rows (20-session persistence) and a
2 pp-cap point-MAE bound. No return, label or outcome is read."""
import gzip, json, re, sys, datetime as dt
from collections import Counter, defaultdict
from pathlib import Path
import pandas as pd
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal")); sys.path.insert(0, str(ROOT / "backend"))
import trhome
R = trhome.research(); OUT = R / "rating-census-20261125"
CLS = [("DOWNGRADE", r"downgrad|revised (?:downward|from [a-z+\- ]*aa[a-z+\-]* to [a-z+\- ]*a\b)|lowered"),
       ("WATCH_NEG", r"watch with negative|rating watch.{0,20}negative|credit watch.{0,20}negative"),
       ("OUTLOOK_NEG", r"outlook.{0,30}(?:revised|changed).{0,30}negative|negative outlook"),
       ("UPGRADE", r"upgrad|revised upward|raised"),
       ("OUTLOOK_POS", r"outlook.{0,30}(?:revised|changed).{0,30}positive|positive outlook"),
       ("WITHDRAWN", r"withdraw"), ("REAFFIRM", r"reaffirm|re-affirm|assigned|assign")]

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ev = []
    for p in sorted((R / "nse-announcements").glob("*.json.gz")):
        s = p.name[:-8]
        for r in json.loads(gzip.decompress(p.read_bytes())):
            desc = str(r.get("desc") or "").lower()
            txt = (desc + " | " + str(r.get("attchmntText") or "")).lower()
            if "credit rating" not in desc and "credit rating" not in txt[:200]:
                continue
            try:
                t = max(dt.datetime.strptime(str(r[k]).strip(), "%d-%b-%Y %H:%M:%S") for k in ("an_dt", "exchdisstime"))
            except (KeyError, ValueError):
                continue
            cls = next((c for c, pat in CLS if re.search(pat, txt)), "UNCLASSIFIED")
            ev.append((s, t, cls))
    df = pd.DataFrame(ev, columns=["symbol", "t", "cls"]).drop_duplicates(["symbol", "t"])
    df["year"] = df.t.dt.year
    by = df[(df.year >= 2016) & (df.year <= 2026)].groupby(["year", "cls"]).size().unstack(fill_value=0)
    # reach on liquid-250 issued rows: an adverse action (downgrade / negative watch / negative outlook) disclosed before the origin's 15:30 cutoff
    # and within the 20 sessions (~28 calendar days) before it
    import liquid250_benchmark_20261125 as L
    info = L.ctx()["info"]; issued = L.load_issued()
    adverse = df[df.cls.isin(["DOWNGRADE", "WATCH_NEG", "OUTLOOK_NEG"])]
    anyact = df[~df.cls.isin(["REAFFIRM", "WITHDRAWN"])]
    idx_adv, idx_any = defaultdict(list), defaultdict(list)
    for r in adverse.itertuples(): idx_adv[r.symbol].append(r.t)
    for r in anyact.itertuples(): idx_any[r.symbol].append(r.t)
    rows = []
    for o in sorted(issued):
        if o < "2019-01-07": continue
        cut = dt.datetime.fromisoformat(o + "T15:30:00"); lo = cut - dt.timedelta(days=28)
        n = len(issued[o]); a_adv = a_any = 0
        for a in issued[o]:
            syms = info[int(a)]["symbols"]
            if any(lo < t <= cut for s in syms for t in idx_adv.get(s, ())): a_adv += 1
            if any(lo < t <= cut for s in syms for t in idx_any.get(s, ())): a_any += 1
        rows.append((o, n, a_adv, a_any))
    rc = pd.DataFrame(rows, columns=["origin", "issued", "adverse_rows", "nonreaffirm_rows"])
    rc["adv_share"], rc["any_share"] = rc.adverse_rows / rc.issued, rc.nonreaffirm_rows / rc.issued
    res = {"events_total": int(len(df)), "store_symbols_with_events": int(df.symbol.nunique()),
           "by_year_class": by.to_dict(orient="index"),
           "reach_exposed_origins": {"origins": int(len(rc)), "mean_share_rows_with_adverse_action_last_28d": float(rc.adv_share.mean()),
                                     "mean_share_rows_with_any_non_reaffirm_action_last_28d": float(rc.any_share.mean())},
           "point_bound_pp_at_2pp_cap_adverse": float(2.0 * rc.adv_share.mean()),
           "point_bound_pp_at_2pp_cap_any_nonreaffirm": float(2.0 * rc.any_share.mean()),
           "classifier_note": "keyword classes on the announcement description and attachment text; UNCLASSIFIED = intimation without a recognisable action word"}
    (OUT / "census.json").write_text(json.dumps(res, indent=1, default=int)); rc.to_csv(OUT / "reach.csv", index=False)
    print(json.dumps({k: v for k, v in res.items() if k != "by_year_class"}, indent=1)); print(by.to_string())

if __name__ == "__main__":
    main()
