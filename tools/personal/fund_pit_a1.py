#!/usr/bin/env python3
"""FUND_PIT_A1: point-in-time balance-sheet / cash-flow / valuation characteristics from the AS-FILED exchange XBRL results already held
(research/nse-results-docs), as a ranking input next to the registered incumbent STACK (A1). Owner's research-reset blueprint, work package 1
(26 Nov 2026). EXPLORATORY_HISTORICAL: all 407 benchmark origins are exposed (holdout_exposure.json, exposure_update_20261126).

Why this source and not a third-party panel: every fact here is the filer's own as-published number with the exchange's dissemination stamp,
so there is no hindsight repair, restatement or later fill. Coverage limits are the filings' own: cash-flow statements in the half-year (Sep)
and annual (Mar) filings from H1 FY2021 (Sep 2020); full balance sheets from H1 FY2023 (Sep 2022); profit and loss in every filing (2018+).

Stages (each idempotent, outcome-blind until `run`):
  facts        parse every held XBRL document into one bitemporal fact record (no outcome, no price)
  qa           field-level gates: implied shares vs exchange issue size (MCAP files), balance-sheet identity, timestamps, units
  features     characteristics as of each benchmark origin close (documents whose dissemination session <= origin only)
  feasibility  coverage / novelty / placebo-MDE gates (labels read only with a within-origin shuffled feature)
  protocol     freeze and hash (only if feasibility passed)
  run          one scored run under the frozen protocol with controls (includes the walk-forward JOINT_RANK ridge)"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
DOCS = R / "nse-results-docs"
OUT = R / "fund-pit-a1"
A1 = R / "agg-all-signals-a1"
PARSER = "FUND_XBRL_V1"
SEED = 20261126
WEIGHT, MIN_NAMES = 0.20, 40
NSX = "{http://www.xbrl.org/2003/instance}"

INSTANT = ("Assets", "Equity", "EquityAttributableToOwnersOfParent", "EquityAndLiabilities", "CapitalAndLiabilities", "Capital", "ReservesAndSurplus",
           "PaidUpEquityShareCapital", "EquityShareCapital", "BorrowingsCurrent", "BorrowingsNoncurrent", "Borrowings", "CurrentAssets", "CurrentLiabilities",
           "CashAndCashEquivalents", "Deposits", "Advances", "AssetsHeldToCoverLinkedLiabilities")
FLOW = ("CashFlowsFromUsedInOperatingActivities", "CashFlowsFromUsedInInvestingActivities", "CashFlowsFromUsedInFinancingActivities",
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
        "DividendsPaidClassifiedAsFinancingActivities", "ProfitLossForPeriod", "ProfitLossForThePeriod", "ProfitOrLossAttributableToOwnersOfParent",
        "RevenueFromOperations", "Income", "InterestEarned")
SCALAR = ("PaidUpValueOfEquityShareCapital", "FaceValueOfEquityShareCapital", "ReserveExcludingRevaluationReserves", "DateOfStartOfFinancialYear",
          "DateOfEndOfFinancialYear", "DescriptionOfPresentationCurrency")
WANT = set(INSTANT) | set(FLOW) | set(SCALAR) | {"DateOfStartOfReportingPeriod", "DateOfEndOfReportingPeriod"}

# signed economic priors, fixed before any outcome (literature direction; + = higher value predicts higher return)
FEATS = {"ey": ("VALUE", +1), "bm": ("VALUE", +1), "cfy": ("VALUE", +1), "roe": ("QUALITY", +1), "accr": ("QUALITY", -1),
         "capex_int": ("INVESTMENT", -1), "agr": ("INVESTMENT", -1), "dy": ("PAYOUT", +1)}
NONFIN_ONLY = ("cfy", "accr", "capex_int", "agr")
STALE_DAYS = 456                     # a period older than 15 months at the origin is not used
MCAP_RANGE = (1e8, 5e13)             # INR: outside = unit error -> missing (domain rule, fixed)
CF_ITEMS = ("cfo", "div", "capex_ppe", "capex_int")
# financial-sector rule (fixed): a document with bank/NBFC/insurer elements, the listing's bank flag, or the static sector table's
# "Financial Services" label (backend/data/nifty500.csv, the same table A1 uses; not point-in-time, already qualified in A1)
FIN_LABEL = {r["Symbol"]: r["Industry"] == "Financial Services" for r in pd.read_csv(ROOT / "backend/data/nifty500.csv").to_dict("records")}


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def canon(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _num(s):
    try:
        v = float(str(s).strip().replace(",", ""))
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def _d(s):
    for f in ("%Y-%m-%d", "%d-%b-%Y"):
        try:
            return dt.datetime.strptime(str(s).strip(), f).date()
        except ValueError:
            pass
    return None


# ------------------------------------------------------------------------------------------------------------------------------- facts
def parse_doc(raw: bytes) -> dict:
    """{'facts': {tag: {period_key: value}}, 'flags': [...]}; period_key 'I:<date>' (instant) or 'D:<start>:<end>' (duration); non-dimensional
    contexts only; the same tag twice in one period with different values -> None (ambiguous, never guessed)."""
    out = {"facts": {}, "flags": []}
    if b"<!doctype" in raw[:4000].lower() or b"<!entity" in raw[:20000].lower():
        out["flags"].append("UNPARSEABLE")
        return out
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        out["flags"].append("UNPARSEABLE")
        return out
    ctx = {}
    for c in root.iter(NSX + "context"):
        if c.find(f".//{NSX}segment") is not None or c.find(f".//{NSX}scenario") is not None:
            ctx[c.get("id")] = None
            continue
        i_, s_, e_ = c.find(f".//{NSX}instant"), c.find(f".//{NSX}startDate"), c.find(f".//{NSX}endDate")
        if i_ is not None and i_.text:
            ctx[c.get("id")] = ("I", _d(i_.text), None)
        elif s_ is not None and e_ is not None and s_.text and e_.text:
            ctx[c.get("id")] = ("D", _d(s_.text), _d(e_.text))
        else:
            ctx[c.get("id")] = ("?", None, None)
    raw_f = defaultdict(dict)
    for el in root:
        if not isinstance(el.tag, str) or el.get("contextRef") is None:
            continue
        name = el.tag.rsplit("}", 1)[-1]
        if name in WANT:
            raw_f[name].setdefault(el.get("contextRef"), set()).add((el.text or "").strip())
    sd = {c: _d(next(iter(v))) for c, v in raw_f.get("DateOfStartOfReportingPeriod", {}).items() if len(v) == 1}
    ed = {c: _d(next(iter(v))) for c, v in raw_f.get("DateOfEndOfReportingPeriod", {}).items() if len(v) == 1}

    def key(cid):
        k = ctx.get(cid, ("?", None, None)) if cid not in ctx else ctx[cid]
        if k is None:
            return None                                                 # dimensional context
        if k[0] == "I" and k[1]:
            return f"I:{k[1]}"
        st, en = sd.get(cid) or k[1], ed.get(cid) or k[2]          # the column's own stated period wins over the context definition
        return f"D:{st}:{en}" if st and en else None
    for name, by in raw_f.items():
        if name in ("DateOfStartOfReportingPeriod", "DateOfEndOfReportingPeriod"):
            continue
        dst = out["facts"].setdefault(name, {})
        for cid, vals in by.items():
            if name in SCALAR:
                pk = "S"
            else:
                pk = key(cid)
                if pk is None:
                    continue
            if name in ("DateOfStartOfFinancialYear", "DateOfEndOfFinancialYear", "DescriptionOfPresentationCurrency"):
                v = next(iter(vals)) if len(vals) == 1 else None
            else:
                nv = {_num(x) for x in vals} - {None}
                v = nv.pop() if len(nv) == 1 else None
            if pk in dst and dst[pk] != v:
                dst[pk] = None                                          # two columns of one period disagree (e.g. a scalar repeated with different values)
                out["flags"].append(f"AMBIGUOUS_{name}")
            else:
                dst[pk] = v
    return out


def stage_facts():
    import nse_results_docs_sync as S
    from app.forecast import earnings as E
    OUT.mkdir(parents=True, exist_ok=True)
    listing = {r["seqNumber"]: r for r in S.load_listing()}
    recs, n_skip = [], 0
    for line in (DOCS / "manifest.ndjson").read_text().splitlines():
        m = json.loads(line)
        if m.get("status") != "ok" or m.get("format") != "New":
            continue
        fn = DOCS / f"{m['seq']}.xml.gz"
        meta = listing.get(m["seq"])
        if meta is None or not fn.exists():
            n_skip += 1
            continue
        raw = gzip.decompress(fn.read_bytes())
        p = parse_doc(raw)
        t, q = E.publish_time(meta)
        recs.append({"seq": m["seq"], "symbol": meta["symbol"], "isin": meta.get("isin"), "basis": "C" if meta["consolidated"] == "Consolidated" else "S",
                     "period_start": str(_d(meta["fromDate"])), "period_end": str(_d(meta["toDate"])), "publish": t.strftime("%Y-%m-%d %H:%M:%S") if t else None,
                     "publish_quality": q, "bank": meta.get("bank"), "doc_sha256": hashlib.sha256(raw).hexdigest(), "parser": PARSER, **p})
    path = OUT / "facts.json.gz"
    path.write_bytes(gzip.compress(json.dumps(recs, separators=(",", ":")).encode()))
    log("facts", len(recs), "docs; skipped (no listing row)", n_skip, "sha", hashlib.sha256(path.read_bytes()).hexdigest()[:16])


def load_facts() -> list[dict]:
    return json.loads(gzip.decompress((OUT / "facts.json.gz").read_bytes()))


# ------------------------------------------------------------------------------------------------------------------------------- doc summary
def months(a: dt.date, b: dt.date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month + (1 if b.day >= 27 else 0) - (0 if a.day <= 5 else 1)


def summarise(r: dict) -> dict | None:
    """one document -> its own-period quantities (no cross-document arithmetic): balance sheet at the period end, year-to-date flows, shares."""
    f, pe = r["facts"], _d(r["period_end"])
    if pe is None or r.get("publish") is None:
        return None
    cur = (f.get("DescriptionOfPresentationCurrency") or {}).get("S")
    if cur and str(cur).strip().upper() != "INR":
        return None
    fy0 = _d((f.get("DateOfStartOfFinancialYear") or {}).get("S") or "")
    ytd = None
    if fy0 is None:                                                     # fall back to the longest duration ending at the period end that starts on a 1st
        durs = sorted({k for t in FLOW for k in (f.get(t) or {}) if k.startswith("D:") and k.endswith(str(pe))})
        starts = [_d(k.split(":")[1]) for k in durs]
        starts = [s for s in starts if s and s.day == 1]
        fy0 = min(starts) if starts else None
    if fy0 is not None:
        ytd = f"D:{fy0}:{pe}"
    I = f"I:{pe}"

    def g(tag, k):
        return (f.get(tag) or {}).get(k)
    s = {"seq": r["seq"], "symbol": r["symbol"], "basis": r["basis"], "pe": pe, "publish": r["publish"], "fy0": fy0,
         "ytd_months": months(fy0, pe) if fy0 else None}
    eq = g("EquityAttributableToOwnersOfParent", I)
    if eq is None:
        eq = g("Equity", I)
    if eq is None and g("ReservesAndSurplus", I) is not None:
        cap = g("Capital", I) if g("Capital", I) is not None else g("PaidUpEquityShareCapital", I)
        eq = cap + g("ReservesAndSurplus", I) if cap is not None else None
    s["book"] = eq
    s["book_src"] = "BS" if eq is not None else None
    s["assets"] = g("Assets", I)
    s["fin_doc"] = any(t in f for t in ("InterestEarned", "AssetsHeldToCoverLinkedLiabilities", "Deposits", "Advances")) or r.get("bank") in ("B", "A", "Y", "F")
    s["nonfin_doc"] = g("CurrentAssets", I) is not None and not s["fin_doc"]
    for nm, tags in (("cfo", ("CashFlowsFromUsedInOperatingActivities",)), ("np", ("ProfitLossForPeriod", "ProfitLossForThePeriod")),
                     ("np_own", ("ProfitOrLossAttributableToOwnersOfParent",)), ("div", ("DividendsPaidClassifiedAsFinancingActivities",)),
                     ("capex_ppe", ("PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",)),
                     ("capex_int", ("PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",))):
        v = None
        if ytd:
            for t in tags:
                if g(t, ytd) is not None:
                    v = g(t, ytd)
                    break
        if v is None and nm in CF_ITEMS and s["ytd_months"] in (6, 12):
            q = f"D:{r['period_start']}:{pe}"                           # older taxonomy (in-bse-fin): the half-year / annual cash-flow statement is tagged
            for t in tags:                                              # in the main (quarter) column; SEBI requires no quarterly cash-flow statement
                if g(t, q) is not None:
                    v = g(t, q)
                    s.setdefault("flags", []).append("CF_IN_MAIN_COLUMN")
                    break
        s[nm] = v
    if s["np_own"] is None:
        s["np_own"] = s["np"]
    for nm in ("np", "np_own", "cfo", "book", "assets"):
        if s.get(nm) == 0:
            s[nm] = None                                                # an exact zero annual/half-year total is a filing placeholder, not an observation
    pu, fv = g("PaidUpValueOfEquityShareCapital", "S"), g("FaceValueOfEquityShareCapital", "S")
    s["shares"] = pu / fv if (pu and fv and pu > 0 and fv > 0) else None
    s["paidup"] = pu
    rs = g("ReserveExcludingRevaluationReserves", "S")
    if s["book"] is None and rs is not None and pu is not None and s["ytd_months"] == 12 and rs > 0.05 * pu:
        s["book"], s["book_src"] = rs + pu, "RESERVES"                  # annual filing: paid-up capital + reserves excluding revaluation (pre-2022 taxonomy)
    s["bs_ok"] = None
    el = g("EquityAndLiabilities", I) if g("EquityAndLiabilities", I) is not None else g("CapitalAndLiabilities", I)
    if s["assets"] and el:
        s["bs_ok"] = abs(s["assets"] - el) <= 0.005 * abs(s["assets"])
    return s


def summaries() -> dict[str, list[dict]]:
    by = defaultdict(list)
    for r in load_facts():
        s = summarise(r)
        if s:
            by[s["symbol"]].append(s)
    for v in by.values():
        v.sort(key=lambda x: x["publish"])
    return by


# ------------------------------------------------------------------------------------------------------------------------------- qa
def stage_qa():
    by = summaries()
    allS = [s for v in by.values() for s in v]
    res = {"docs": len(allS), "symbols": len(by)}
    # Q1 shares vs exchange issue size (MCAP files from 2024-02; same symbol, nearest file on/after the period end within 10 days)
    import nse_pit_gg as G
    chk = []
    for s in allS:
        if s["shares"] is None or s["pe"] < dt.date(2024, 3, 1):
            continue
        iss = G.issue_size(s["symbol"], (s["pe"] + dt.timedelta(days=1)).isoformat())
        if iss:
            chk.append(s["shares"] / iss)
    chk = np.array(chk)
    res["Q1_shares_vs_issue_size"] = {"n": int(len(chk)), "within_2pct": float(np.mean(np.abs(chk - 1) <= 0.02)) if len(chk) else None,
                                      "within_10pct": float(np.mean(np.abs(chk - 1) <= 0.10)) if len(chk) else None,
                                      "off_by_1e5_or_more": float(np.mean((chk > 1e4) | (chk < 1e-4))) if len(chk) else None}
    bs = [s["bs_ok"] for s in allS if s["bs_ok"] is not None]
    res["Q2_assets_eq_liabilities"] = {"n": len(bs), "share_ok": float(np.mean(bs)) if bs else None}
    res["Q3_publish_time"] = {"share_with_time": float(np.mean([s["publish"] is not None for s in allS]))}
    yr = defaultdict(lambda: [0, 0, 0, 0])
    for s in allS:
        if s["ytd_months"] in (6, 12):
            k = s["pe"].year
            yr[k][0] += 1
            yr[k][1] += s["cfo"] is not None
            yr[k][2] += s["book"] is not None
            yr[k][3] += s["assets"] is not None
    res["Q4_halfyear_annual_docs_by_year"] = {str(k): {"docs": v[0], "cfo": v[1], "book": v[2], "assets": v[3]} for k, v in sorted(yr.items())}
    # Q5 internal unit check: book / paid-up capital and net profit / book within plausible ranges
    bpu = np.array([s["book"] / s["paidup"] for s in allS if s["book"] and s["paidup"]])
    res["Q5_book_over_paidup"] = {"n": int(len(bpu)), "p01": float(np.nanpercentile(bpu, 1)), "median": float(np.median(bpu)), "p99": float(np.nanpercentile(bpu, 99)),
                                  "share_outside_[0.01,1e4]": float(np.mean((bpu < 0.01) | (bpu > 1e4)))}
    res["gates"] = {"Q1": "shares within 2% of exchange issue size on >= 0.90 of checked filings, off-by-1e5 <= 0.01",
                    "Q2": "assets == equity+liabilities (0.5%) on >= 0.98", "Q3": "publish time on >= 0.99",
                    "Q5": "book/paid-up outside [0.01, 1e4] <= 0.02"}
    q1 = res["Q1_shares_vs_issue_size"]
    res["gate_results"] = {"Q1": bool(q1["n"] and q1["within_2pct"] >= 0.90 and q1["off_by_1e5_or_more"] <= 0.01),
                           "Q2": bool(res["Q2_assets_eq_liabilities"]["share_ok"] and res["Q2_assets_eq_liabilities"]["share_ok"] >= 0.98),
                           "Q3": res["Q3_publish_time"]["share_with_time"] >= 0.99, "Q5": res["Q5_book_over_paidup"]["share_outside_[0.01,1e4]"] <= 0.02}
    (OUT / "qa.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


# ------------------------------------------------------------------------------------------------------------------------------- features
def ttm(known: list[dict], key: str, ref: dict) -> float | None:
    """trailing twelve months of a year-to-date flow as of document `ref`: annual value if ref is an annual filing; else
    YTD(ref) + annual(previous FY) - YTD(same months a year earlier); every component from documents already known; else None."""
    v = ref.get(key)
    if v is None or ref["ytd_months"] not in (3, 6, 9, 12):
        return None                                                     # odd YTD lengths (fiscal-year changes, mis-stated starts) are not summed
    if ref["ytd_months"] == 12:
        return v
    prev_end = ref["fy0"] - dt.timedelta(days=1)
    ann = [k for k in known if k["basis"] == ref["basis"] and k["ytd_months"] == 12 and abs((k["pe"] - prev_end).days) <= 3 and k.get(key) is not None]
    ago = [k for k in known if k["basis"] == ref["basis"] and k["ytd_months"] == ref["ytd_months"] and abs((k["pe"] - (ref["pe"] - dt.timedelta(days=365))).days) <= 5 and k.get(key) is not None]
    if not ann or not ago:
        return None
    return v + ann[-1][key] - ago[-1][key]


def latest_with(known, pred):
    for k in reversed(known):
        if pred(k):
            return k
    return None


def char_at(known: list[dict], o_date: dt.date, price_ratio) -> dict:
    """characteristics of one issuer at one origin from the documents known by then (`known` sorted by publish). price_ratio(pe) -> (mcap at
    origin / shares at pe) i.e. raw close at pe x adjusted(o)/adjusted(pe), or None."""
    out = {f: np.nan for f in FEATS}
    if not known:
        return out
    # versions: the latest-published document of each (period end, ytd length) supersedes earlier ones. Staleness applies to the REFERENCE
    # document of each characteristic (older documents are still used as the year-ago / previous-year components of a trailing sum)
    ver = {}
    for k in known:
        ver[(k["pe"], k["ytd_months"])] = k
    known = sorted(ver.values(), key=lambda k: (k["pe"], k["publish"]))
    ok_age = lambda k: (o_date - k["pe"]).days <= STALE_DAYS  # noqa: E731

    def ref_doc(kn, pred):                                              # reference documents must be fresh
        return latest_with(kn, lambda k: ok_age(k) and pred(k))
    sh = ref_doc(known, lambda k: k["shares"])
    mcap = None
    if sh is not None:
        pr = price_ratio(sh["pe"])
        if pr is not None:
            mcap = sh["shares"] * pr
            if not (MCAP_RANGE[0] <= mcap <= MCAP_RANGE[1]):
                mcap = None
    fin = any(k["fin_doc"] for k in known) or any(FIN_LABEL.get(k["symbol"]) for k in known)
    nonfin = not fin
    def ttm_latest(key, months_ok):                                     # newest fresh reference document whose trailing sum is computable
        for k in reversed(known):
            if ok_age(k) and k.get(key) is not None and k["ytd_months"] in months_ok:
                v = ttm(known, key, k)
                if v is not None:
                    return v
        return None
    np_ttm = ttm_latest("np_own", (3, 6, 9, 12))
    bk = ref_doc(known, lambda k: k["book"] is not None)
    book = bk["book"] if bk else None
    if mcap:
        if np_ttm is not None:
            out["ey"] = np_ttm / mcap
        if book is not None and book > 0:
            out["bm"] = book / mcap
    if np_ttm is not None and book is not None and book > 0:
        out["roe"] = np_ttm / book
    cfo = ttm_latest("cfo", (6, 12))
    div = ttm_latest("div", (6, 12))
    if mcap and div is not None:
        out["dy"] = abs(div) / mcap                                     # filers sign dividends paid either way; payout is a magnitude
    if nonfin:
        if mcap and cfo is not None:
            out["cfy"] = cfo / mcap
        a = ref_doc(known, lambda k: k["assets"])
        if a is not None and a["assets"] > 0:
            ref = a
            np_a, cfo_a = ttm(known, "np", ref), ttm(known, "cfo", ref)
            if np_a is not None and cfo_a is not None:
                out["accr"] = (np_a - cfo_a) / ref["assets"]
            cx = ttm(known, "capex_ppe", ref)
            if cx is not None:
                ci = ttm(known, "capex_int", ref)
                out["capex_int"] = (abs(cx) + (abs(ci) if ci is not None else 0.0)) / ref["assets"]
            ago = [k for k in known if k["assets"] and k["basis"] == ref["basis"] and abs((k["pe"] - (ref["pe"] - dt.timedelta(days=365))).days) <= 5]
            if ago:
                out["agr"] = ref["assets"] / ago[-1]["assets"] - 1
    for f, lim in (("ey", 2.0), ("bm", 20.0), ("cfy", 2.0), ("roe", 5.0), ("accr", 2.0), ("capex_int", 2.0), ("agr", 10.0), ("dy", 1.0)):
        if np.isfinite(out[f]) and abs(out[f]) > lim:
            out[f] = np.nan                                             # implausible magnitude = unit/extraction error -> missing (fixed limits)
    return out


def known_docs(by: dict, symbols, i: int) -> list[dict]:
    """documents of an issuer (any of its symbols) whose dissemination session is at or before origin session i, by publish time."""
    docs = [s for sym in symbols for s in by.get(sym, ()) if s.get("sess") is not None and s["sess"] <= i]
    return sorted(docs, key=lambda s: s["publish"])


def stage_features():
    import liquid250_benchmark_20261125 as L
    from app.forecast import announce as AN
    c = L.ctx()
    bp, row_of, info = c["bp"], c["row_of"], c["info"]
    dates = tuple(bp.dates)
    ixp = {d: i for i, d in enumerate(dates)}
    global DATES_ARR
    DATES_ARR = np.array(dates)
    raw = getattr(bp, "raw_close", None)
    adj = bp.close
    assert raw is not None, "panel has no raw_close"
    by = summaries()
    for v in by.values():
        for s in v:
            t = dt.datetime.strptime(s["publish"], "%Y-%m-%d %H:%M:%S")
            s["sess"] = AN.assign_session(t, dates)
    meta = pd.read_csv(A1 / "rows.csv.gz", usecols=["origin", "a"])
    exposed = set(L.exposed())
    rows = []
    for o, grp in meta.groupby("origin"):
        if o not in exposed:
            continue
        i = ixp[o]
        od = dt.date.fromisoformat(o)
        for a in grp.a.to_numpy():
            a = int(a)
            docs = known_docs(by, info[a]["symbols"], i)
            pr_ = row_of[a]

            def price_ratio(pe, pr_=pr_, i=i):
                if pr_ < 0:
                    return None
                j = int(np.searchsorted(DATES_ARR, str(pe), side="right")) - 1
                if j < 0 or j > i or i - j > 400:
                    return None
                rc, aj, ao = raw[pr_, j], adj[pr_, j], adj[pr_, i]
                if not (np.isfinite(rc) and np.isfinite(aj) and np.isfinite(ao)) or aj <= 0:
                    return None
                return rc * ao / aj
            ch = char_at(docs, od, price_ratio)
            rows.append({"origin": o, "a": a, **ch, "n_docs": len(docs)})
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "features.csv.gz", index=False)
    cov = df.assign(yr=df.origin.str[:4]).groupby("yr")[list(FEATS)].apply(lambda g: g.notna().mean()).round(3)
    log("rows", len(df), "\n", cov.to_string())
    (OUT / "coverage.json").write_text(cov.to_json(indent=1))


# ------------------------------------------------------------------------------------------------------------------------------- scoring helpers
def rk(s: pd.Series) -> pd.Series:
    return (s.rank(method="average") - 0.5) / s.count() - 0.5


def theme(x: pd.DataFrame, feats) -> pd.Series:
    """equal-weight signed mean of available within-origin centred ranks (NaN if none of the features is available)."""
    g = x.groupby("origin")
    parts = [FEATS[f][1] * g[f].transform(rk) for f in feats]
    return pd.concat(parts, axis=1).mean(axis=1, skipna=True)


def frame(df: pd.DataFrame) -> pd.DataFrame:
    meta = pd.read_csv(A1 / "rows.csv.gz", usecols=["origin", "a"])
    P = pd.read_csv(A1 / "predictions.csv.gz", usecols=["STACK", "PRICE_RIDGE", "a"])
    assert np.array_equal(P["a"].to_numpy(), meta["a"].to_numpy())
    x = df.merge(pd.concat([meta, P[["STACK", "PRICE_RIDGE"]]], axis=1), on=["origin", "a"], how="left", validate="one_to_one")
    lab = pd.read_csv(R / "benchmark-verify-20261125" / "labels-v2.csv.gz", usecols=["origin", "a", "v2"])
    x = x.merge(lab, on=["origin", "a"], how="left", validate="one_to_one")
    x["y"] = np.expm1(x.v2) * 100
    x["base"] = x.groupby("origin").STACK.transform(rk)
    for nm, fs in VARIANTS.items():
        x[nm] = theme(x, fs)
    return x


EXT_INPUTS = (A1 / "predictions.csv.gz", A1 / "rows.csv.gz", A1 / "features.npz", R / "benchmark-verify-20261125" / "labels-v2.csv.gz",
              ROOT / "backend/data/nifty500.csv", R / "liquid250-benchmark-20261125" / "issuance.npz")
VARIANTS = {"FUND_ALL": tuple(FEATS), "VALUE": ("ey", "bm", "cfy"), "QUALITY": ("roe", "accr"), "INVESTMENT": ("capex_int", "agr"), "PAYOUT": ("dy",)}


def gains(x: pd.DataFrame, col: str, origins=None) -> pd.Series:
    from scipy.stats import spearmanr
    g = x.groupby("origin")
    active = g[col].transform("count") >= MIN_NAMES
    ov = g[col].transform(rk).fillna(0.0).where(active, 0.0)
    cand = x.base + WEIGHT * ov
    out = {}
    for o, idx in x.dropna(subset=["y", "base"]).groupby("origin").groups.items():
        if origins is not None and o not in origins:
            continue
        yy = x.y.loc[idx]
        out[o] = spearmanr(cand.loc[idx], yy).correlation - spearmanr(x.base.loc[idx], yy).correlation
    return pd.Series(out).sort_index()


def mde80(s: pd.Series) -> float:
    from scipy.stats import norm
    from app.forecast import inference as INF
    lo, hi = INF.block_ci_mean(s.to_numpy(), 0.90, 26, 3000)
    return float((hi - lo) / (2 * 1.645) * (norm.ppf(0.95) + norm.ppf(0.80)))


def stage_feasibility():
    if (OUT / "protocol.json").exists():
        raise SystemExit("protocol already frozen")
    qa = json.loads((OUT / "qa.json").read_text())
    df = pd.read_csv(OUT / "features.csv.gz")
    cov_o = df.assign(has=df[list(FEATS)].notna().any(axis=1)).groupby("origin").has.mean()
    win = sorted(cov_o[cov_o >= 0.60].index)
    first = win[0] if win else None
    window = [o for o in sorted(cov_o.index) if first and o >= first]
    x = frame(df)
    A = np.load(A1 / "features.npz", allow_pickle=True)
    nm = list(A["names"])
    meta = pd.read_csv(A1 / "rows.csv.gz", usecols=["origin", "a"])
    for f in ("mom63", "e_np_yoy", "e_margin"):
        if f in nm:
            meta[f] = A["X"][:, nm.index(f)]
    x = x.merge(meta, on=["origin", "a"], how="left")
    novelty = {}
    xw = x[x.origin.isin(window)]
    for f in ("FUND_ALL", "VALUE", "QUALITY"):
        for ref in ("mom63", "e_np_yoy", "e_margin", "base"):
            if ref in xw:
                r = xw.groupby("origin").apply(lambda g: g[f].rank().corr(g[ref].rank()) if g[f].notna().sum() >= 30 else np.nan).dropna()
                novelty[f"{f}~{ref}"] = float(r.median())
    rng = np.random.default_rng(SEED)
    def perm_cov(s):                                                    # permute among covered rows only (missingness kept)
        v = s.to_numpy().copy()
        ok = np.isfinite(v)
        v[ok] = rng.permutation(v[ok])
        return pd.Series(v, index=s.index)
    x["placebo"] = x.groupby("origin").FUND_ALL.transform(perm_cov)
    pl = gains(x, "placebo", set(window))
    r = {"qa_gates": qa["gate_results"], "window_first_origin": first, "window_origins": len(window),
         "row_coverage_in_window": {f: float(xw[f].notna().mean()) for f in list(FEATS) + list(VARIANTS)},
         "novelty_median_rank_corr": novelty, "placebo_gain_mean": float(pl.mean()), "placebo_mde80": mde80(pl), "seed": SEED}
    g = {"G0_qa": all(qa["gate_results"].values()), "G1_window": len(window) >= 150, "G2_coverage": r["row_coverage_in_window"]["FUND_ALL"] >= 0.70,
         "G3_novelty": all(abs(v) <= 0.6 for v in novelty.values()), "G4_power": r["placebo_mde80"] <= 0.010}
    r["gates"] = {"G0_qa": "every QA gate passed", "G1_window": ">= 150 origins with >= 60% of issued rows covered", "G2_coverage": "FUND_ALL on >= 70% of window rows",
                  "G3_novelty": "|median within-origin rank corr| <= 0.6 vs mom63, e_np_yoy, e_margin and the STACK base", "G4_power": "placebo one-sided 80% MDE of the overlay IC gain <= 0.010"}
    r["gate_results"] = g
    r["decision"] = "FEASIBLE" if all(g.values()) else "STOP: " + ", ".join(k for k, v in g.items() if not v)
    (OUT / "feasibility.json").write_text(json.dumps(r, indent=1, default=float))
    print(json.dumps(r, indent=1, default=float))



# ------------------------------------------------------------------------------------------------------------------------------- protocol / joint / run
JOINT = {"name": "JOINT_RANK", "features": ["base"] + list(FEATS), "target": "within-origin centred rank of the v2 label (date-balanced: each origin weight 1)",
         "model": "ridge on within-origin centred ranks, missing -> 0, no missingness indicator, no tree (a tree could isolate the missing bin, "
                  "which marks later-delisted names: see feasibility survivorship diagnostic)", "alphas": [0.1, 1.0, 10.0, 100.0],
         "alpha_rule": "validation MSE on the last 25% of the training origins (A1 mechanics)", "refit_every": 13, "embargo": "train origin session j + 22 <= i",
         "min_train_origins": 52, "before_min": "origin not scored for JOINT_RANK (no fitted model); n_joint_origins recorded in the protocol"}


def joint_fitted_origins(window: list[str]) -> list[str]:
    """window origins with >= min_train_origins embargoed exposed origins before them (depends on dates only, no outcome)."""
    meta = pd.read_csv(A1 / "rows.csv.gz", usecols=["origin", "i"]).drop_duplicates("origin").set_index("origin").i
    import liquid250_benchmark_20261125 as L
    ex = sorted(set(L.exposed()))
    return [o for o in window if sum(int(meta[q]) + 22 <= int(meta[o]) for q in ex) >= JOINT["min_train_origins"]]


def joint_scores(x: pd.DataFrame, window: list[str], sess: pd.Series | None = None) -> pd.Series:
    """walk-forward learned linear combination of the incumbent rank and the fundamental ranks (rank target, date-balanced).
    `sess` maps origin -> session index (default: the A1 rows file)."""
    meta = sess if sess is not None else pd.read_csv(A1 / "rows.csv.gz", usecols=["origin", "i"]).drop_duplicates("origin").set_index("origin").i
    g = x.groupby("origin")
    Z = pd.DataFrame({f: (g[f].transform(rk).fillna(0.0) if f != "base" else x.base) for f in JOINT["features"]}, index=x.index)
    yr = g.y.transform(rk)
    oi = x.origin.map(meta).to_numpy()
    w = 1.0 / g.origin.transform("size").to_numpy()
    out = pd.Series(np.nan, index=x.index)
    beta, n_since = None, 10 ** 9
    allo = sorted(x.origin.unique())
    Zm, ym = Z.to_numpy(), yr.to_numpy()
    for o in window:
        i = int(meta[o])
        if beta is None or n_since >= JOINT["refit_every"]:
            tr_o = [q for q in allo if int(meta[q]) + 22 <= i]
            beta = None
            if len(tr_o) >= JOINT["min_train_origins"]:
                cut = tr_o[int(0.75 * len(tr_o))]
                tr = np.isin(x.origin.to_numpy(), tr_o) & np.isfinite(ym)
                fit_m = tr & (oi + 22 <= int(meta[cut]))
                val_m = tr & (oi >= int(meta[cut]))

                def fit(m, a):
                    W = w[m]
                    A_ = (Zm[m] * W[:, None]).T @ Zm[m] + a * np.eye(Zm.shape[1])
                    return np.linalg.solve(A_, (Zm[m] * W[:, None]).T @ ym[m])
                best, bl = None, np.inf
                for a in JOINT["alphas"]:
                    b = fit(fit_m, a)
                    e = float(np.sum(w[val_m] * (Zm[val_m] @ b - ym[val_m]) ** 2))
                    if e <= bl:
                        best, bl = a, e
                beta = fit(tr, best)
            n_since = 0
        m = (x.origin == o).to_numpy()
        if beta is not None:
            out[m] = Zm[m] @ beta                                       # origins without a fitted model stay NaN and are not scored
        n_since += 1
    return out


def stage_protocol():
    f = json.loads((OUT / "feasibility.json").read_text())
    if f["decision"] != "FEASIBLE":
        raise SystemExit("feasibility did not pass; no protocol")
    if (OUT / "protocol.json").exists():
        raise SystemExit("frozen")
    df_ = pd.read_csv(OUT / "features.csv.gz", usecols=["origin"])
    jf = joint_fitted_origins([o for o in sorted(df_.origin.unique()) if o >= f["window_first_origin"]])
    p = {"schema": "TR_FUND_PIT_A1_PROTOCOL", "grade": "EXPLORATORY_HISTORICAL (all 407 origins exposed; register exposure_update_20261126)",
         "inputs_sha256": {n: hashlib.sha256((OUT / n).read_bytes()).hexdigest() for n in ("facts.json.gz", "features.csv.gz", "qa.json")},
         "external_inputs_sha256": {str(q.relative_to(R) if q.is_relative_to(R) else q.relative_to(ROOT)): hashlib.sha256(q.read_bytes()).hexdigest() for q in EXT_INPUTS},
         "joint_scored_origins": {"n": len(jf), "first": jf[0] if jf else None},
         "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "feasibility": {k: v for k, v in f.items() if k != "gates"},
         "source": "as-filed exchange XBRL results (research/nse-results-docs), exchange dissemination stamp -> first session whose close is at/after it",
         "features": {k: {"family": v[0], "sign": v[1]} for k, v in FEATS.items()}, "nonfin_only": list(NONFIN_ONLY),
         "definitions": {"mcap": "shares (paid-up value / face value, latest fresh filing) x raw close at its period end x adjusted(origin)/adjusted(period end), exchange panel",
                         "ttm": "annual, or YTD + previous annual - YTD a year earlier (same basis, all known at the origin); newest computable fresh reference",
                         "book": "owners' equity at the period end (balance sheet); before Sep 2022 annual paid-up + reserves excl. revaluation when reserves > 5% of paid-up",
                         "ey": "ttm owners' profit / mcap", "bm": "book / mcap (book > 0)", "cfy": "ttm operating cash flow / mcap", "roe": "ttm owners' profit / book",
                         "accr": "(ttm profit - ttm CFO) / assets", "capex_int": "ttm (PPE + intangible purchases) / assets", "agr": "assets / assets a year earlier - 1",
                         "dy": "|ttm dividends paid| / mcap", "stale": f"reference period end <= {STALE_DAYS} days before the origin",
                         "domain": "exact-zero totals missing; implausible magnitudes missing; mcap outside [1e8, 5e13] INR missing"},
         "window": {"first_origin": f["window_first_origin"], "n_origins": f["window_origins"], "rule": "first exposed origin with >= 60% of issued rows carrying any feature; all later exposed origins"},
         "comparator": "base = within-origin centred rank of the saved A1 STACK prediction (registered incumbent), identical rows",
         "primary_family": {"FUND_ALL": f"base + {WEIGHT} x centred rank of the equal-weight signed mean of available feature ranks (fixed, no fit)",
                            "JOINT_RANK": JOINT},
         "secondary_family": {k: f"base + {WEIGHT} x centred rank of the signed {k} theme" for k in ("VALUE", "QUALITY", "INVESTMENT", "PAYOUT")},
         "overlay_rule": f"only on origins with >= {MIN_NAMES} names carrying the score; rows without it keep the base rank",
         "target": "v2 label (next regular open -> 20th regular close), within-origin Spearman; point MAE not tested (ranking increment only)",
         "multiplicity": "Holm within the primary family (2) and separately within the secondary family (4); ADR-FC-02 conservative p, 26-origin block bootstrap",
         "decision_v11": "PROMISING_UNCONFIRMED only if mean paired IC gain >= +0.010, Holm p < 0.025, positive origins > 0.55, positive years >= 0.6; "
                         "FUTILE if the one-sided 95% upper block bound < +0.010; else NOT_SUPPORTED",
         "controls": {"shuffled_label": "y permuted within origin: FUND_ALL gain centres on 0; JOINT_RANK refitted on the permuted labels: |gain| < 0.003",
                      "placebo": "FUND_ALL permuted within origin among rows that carry it (missingness kept): gain centres on 0",
                      "planted_signal": "FUND_ALL (overlay) and the ey column (JOINT_RANK, refitted) replaced on covered rows by a Gaussian-copula signal with rank corr 0.15 to the label: lower bound > 0",
                      "availability_only": "diagnostic: two-level +1 covered / -1 uncovered tilt, no noise (measures the survivorship channel the designs exclude; not a candidate)"},
         "covered_only": "also reported: paired gain of base vs base + overlay restricted to rows carrying FUND_ALL (secondary, survivorship-conditioned)",
         "qualification": "any PROMISING result is QUALIFIED (survivorship) if the availability-only gain exceeds +0.005 or the placebo gain's 95% CI excludes 0",
         "joint_scoring": "JOINT_RANK is scored only on origins with a fitted model; positive share and years over those origins",
         "descriptive": ["univariate IC of each feature on covered rows", "per-year gains", "coverage by year"],
         "no_tuning": "no other weight, sign, feature, window or alpha grid after the result", "seed": SEED,
         "trial_count": "2 primary + 4 secondary; about 52 earlier registered looks at these 407 origins (CONSOLIDATION_20261126.md + CPEER_A1)"}
    p["sha256"] = canon(p)
    (OUT / "protocol.json").write_text(json.dumps(p, indent=1, default=str))
    print("protocol", p["sha256"])


def stage_run():
    from scipy.stats import norm, spearmanr
    from app.forecast import inference as INF
    p = json.loads((OUT / "protocol.json").read_text())
    assert canon({k: v for k, v in p.items() if k != "sha256"}) == p["sha256"], "protocol hash"
    for n, h in p["inputs_sha256"].items():
        assert hashlib.sha256((OUT / n).read_bytes()).hexdigest() == h, f"input hash {n}"
    assert hashlib.sha256(Path(__file__).read_bytes()).hexdigest() == p["script_sha256"], "script changed after freeze"
    if (OUT / "results.json").exists():
        raise SystemExit("already run (one run only)")
    x = frame(pd.read_csv(OUT / "features.csv.gz"))
    win = [o for o in sorted(x.origin.unique()) if o >= p["window"]["first_origin"]]
    assert len(win) == p["window"]["n_origins"]
    W = set(win)
    rng = np.random.default_rng(SEED + 1)

    def st(s):
        a = s.dropna().to_numpy()
        return {"mean": float(a.mean()), "ci95": [float(v) for v in INF.block_ci_mean(a, 0.95, 26, 3000)],
                "p": float(INF.conservative_stack(a, n_boot=1500, block_len=26)["p_max"]), "n": int(len(a))}

    def ic_by_df(df_, col, origins):
        return pd.Series({o: spearmanr(g[col], g.y).correlation for o, g in df_.dropna(subset=["y", "base"]).groupby("origin") if o in origins}).sort_index()

    def ic_by(col, origins):
        return ic_by_df(x, col, origins)
    res = {"protocol": p["sha256"], "window_origins": len(win), "first": win[0]}
    res["base_ic"] = st(ic_by("base", W))
    x["JOINT_RANK"] = joint_scores(x, win)
    G = {}
    for c in ("FUND_ALL", "VALUE", "QUALITY", "INVESTMENT", "PAYOUT"):
        G[c] = gains(x, c, W)
    JW = set(o for o in win if x.loc[x.origin == o, "JOINT_RANK"].notna().any())
    assert len(JW) == p["joint_scored_origins"]["n"], "fitted origins differ from the protocol"
    G["JOINT_RANK"] = ic_by("JOINT_RANK", JW) - ic_by("base", JW)

    def holm(ps):
        order, run_max, h = sorted(ps, key=ps.get), 0.0, {}
        for k, nm in enumerate(order):
            run_max = max(run_max, min(1.0, (len(order) - k) * ps[nm]))
            h[nm] = run_max
        return h
    for fam in (("FUND_ALL", "JOINT_RANK"), ("VALUE", "QUALITY", "INVESTMENT", "PAYOUT")):
        ps = {}
        for c in fam:
            gs = G[c]
            s_ = st(gs)
            yrs = gs.groupby(gs.index.str[:4]).mean()
            res[c] = {"gain_ic": s_, "futility_vs_0.010": INF.futility(gs.to_numpy(), 0.010, level=0.95, block_len=26, n_boot=4000),
                      "positive_share": float((gs > 0).mean()), "by_year": yrs.round(4).to_dict(), "years_positive_share": float((yrs > 0).mean())}
            ps[c] = s_["p"]
        h = holm(ps)
        for c in fam:
            r_ = res[c]
            r_["holm_p"] = h[c]
            r_["decision"] = ("PROMISING_UNCONFIRMED" if r_["gain_ic"]["mean"] >= 0.010 and h[c] < 0.025 and r_["positive_share"] > 0.55 and r_["years_positive_share"] >= 0.6
                              else ("FUTILE" if r_["futility_vs_0.010"]["futile"] else "NOT_SUPPORTED"))
    res["univariate_ic"] = {}
    for f in FEATS:
        cov = x[x.origin.isin(W)].dropna(subset=[f, "y"])
        s = pd.Series({o: FEATS[f][1] * spearmanr(g[f], g.y).correlation for o, g in cov.groupby("origin") if len(g) >= MIN_NAMES})
        res["univariate_ic"][f] = st(s) if len(s) >= 30 else {"n": int(len(s))}
    # controls
    xs = x.copy()
    xs["y"] = xs.groupby("origin").y.transform(lambda s: pd.Series(rng.permutation(s.to_numpy()), index=s.index))
    res["control_shuffled_label"] = st(gains(xs, "FUND_ALL", W))
    xp = x.copy()

    def perm_cov(s):
        v = s.to_numpy().copy()
        ok = np.isfinite(v)
        v[ok] = rng.permutation(v[ok])
        return pd.Series(v, index=s.index)
    xp["placebo"] = xp.groupby("origin").FUND_ALL.transform(perm_cov)
    res["control_placebo"] = st(gains(xp, "placebo", W))

    def plant(df_):
        s, yv = df_.FUND_ALL, df_.y
        out = pd.Series(np.nan, index=s.index)
        ok = s.notna() & yv.notna()
        if ok.sum() < 3:
            return out
        u = (yv[ok].rank(method="average") - 0.5) / ok.sum()
        z = norm.ppf(u.clip(1e-6, 1 - 1e-6))
        rho = 2 * np.sin(np.pi * 0.15 / 6)
        out[ok] = rho * z + np.sqrt(1 - rho ** 2) * rng.standard_normal(int(ok.sum()))
        return out
    xq = x.copy()
    xq["planted"] = pd.concat([plant(g) for _, g in xq.groupby("origin")])
    res["control_planted_ic0.15"] = st(gains(xq, "planted", W))
    xa = x.copy()
    xa["avail"] = np.where(x.FUND_ALL.notna(), 1.0, -1.0)
    res["diagnostic_availability_only"] = st(gains(xa, "avail", W))
    xs["JOINT_RANK"] = joint_scores(xs, win)
    res["control_shuffled_label_joint"] = st(ic_by_df(xs, "JOINT_RANK", JW) - ic_by_df(xs, "base", JW))
    xj = x.copy()
    xj["ey"] = xq["planted"]
    xj["JOINT_RANK"] = joint_scores(xj, win)
    res["control_planted_ic0.15_joint"] = st(ic_by_df(xj, "JOINT_RANK", JW) - ic_by_df(xj, "base", JW))
    xc = x[x.FUND_ALL.notna()].copy()
    res["covered_only_FUND_ALL"] = st(gains(xc, "FUND_ALL", W))
    res["controls_pass"] = {"shuffled_label": abs(res["control_shuffled_label"]["mean"]) < 0.003, "placebo": abs(res["control_placebo"]["mean"]) < 0.003,
                            "planted": res["control_planted_ic0.15"]["ci95"][0] > 0,
                            "shuffled_label_joint": abs(res["control_shuffled_label_joint"]["mean"]) < 0.003,
                            "planted_joint": res["control_planted_ic0.15_joint"]["ci95"][0] > 0}
    pl_ci = res["control_placebo"]["ci95"]
    res["qualified_survivorship"] = bool(res["diagnostic_availability_only"]["mean"] > 0.005 or pl_ci[0] > 0 or pl_ci[1] < 0)
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("facts", "qa", "features", "feasibility", "protocol", "run"))
    a = ap.parse_args()
    fn = globals().get("stage_" + a.stage)
    if fn is None:
        raise SystemExit(f"stage {a.stage} not written yet")
    fn()


if __name__ == "__main__":
    main()
