#!/usr/bin/env python3
"""OUTCOME-BLIND feasibility of binding order awards and cancellations scaled by issuer revenue for the TR_LIQ250_BENCHMARK_V2 endpoint (owner
instruction 2026-11-25). Reads held exchange announcement metadata (nse-announcements: category, one-line text, announcement and dissemination time),
as-filed quarterly sales (earnings records with publication time) and the frozen benchmark issuance. NO price, return or label is read; the frozen
benchmark, the live confirmation stream and the scheduler are not touched. Output: <research>/order-feasibility-20261125/.

Existing headline tag (v8/v8.1, NOT_SUPPORTED): exchange category 'Bagging/Receiving of orders/contracts' or 'Awarding of orders/contracts', or the
POS_LEXICON order stems (bagging, awarded, new order, order win).

Quantitative rule ORDER_Q0 (fixed here, before any count): a tagged record is SCORABLE only if all hold
  binding        an order, work order, purchase order, letter of award or contract RECEIVED/WON/SIGNED; never a letter of intent, L1 / lowest-bidder
                 status, MoU, bid submission or 'emerged as'
  amount         an explicit INR amount (Rs/INR/crore/lakh); a foreign-currency amount is unknown (no dated FX series is held); 'approx.' accepted
  attributable   not a consortium / JV award unless the text states the company's own share; a subsidiary's award counts against consolidated revenue
  not a repeat   the same issuer and the same amount within 30 days (an intimation and its press release) is one economic event
  denominator    trailing four as-filed quarterly sales (consolidated where available, else standalone) published before the event's availability
z = amount / trailing-four-quarter sales. Cancellations: the same rule with a negative sign ('cancelled / terminated / short-closed' order or contract).
Timing: availability = the later of the announcement and dissemination time (IST); first eligible origin = the first frozen weekly origin whose 15:30 IST
cutoff is at or after it. The policy changes the forecast at that origin only (variant: at every origin within the next 20 regular sessions).

Stop rule: the candidate may move a forecast by at most CAP pp, fixed before any outcome: 2.0 pp (about twice the published 20-session drift of the
headline tags, v8 POS_LEXICON +0.93% and ACQ_AGREEMENT +0.83%; the dossier's own draft bound for guidance was 2 pp); 5.0 pp reported as a generous
sensitivity. Upper bound on the MAE improvement = equal-date mean over the 407 exposed origins of (CAP x changed rows / eligible rows)."""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
OUT = RES / "order-feasibility-20261125"
IST = ZoneInfo("Asia/Kolkata")
CAPS = (2.0, 5.0)
CAT = ("bagging/receiving of orders/contracts", "awarding of orders/contracts")
LEX = re.compile(r"bagging|awarded|new order|order win", re.I)
ORDERISH = re.compile(r"\b(order|orders|contract|contracts|work order|purchase order|letter of award|loa|epc)\b", re.I)
NONBINDING = re.compile(r"letter of intent|\bloi\b|\bl-?1\b|lowest bidder|emerged as|\bmou\b|memorandum of understanding|bid submitted|submitted (?:a |its )?bid|declared successful bidder", re.I)
BINDING = re.compile(r"\b(wins?|won|bag(?:s|ged)?|receiv(?:ed|es)|secured|awarded|signed|placed|issued)\b", re.I)
CANCEL = re.compile(r"(cancel+(?:ed|ation)|terminat(?:ed|ion)|short[- ]?clos(?:ed|ure)|foreclos(?:ed|ure))\b.{0,80}\b(order|contract)|\b(order|contract)s?\b.{0,80}(cancel+ed|terminated|short[- ]?closed)", re.I)
CONSORT = re.compile(r"consortium|joint venture|\bjv\b", re.I)
OWNSHARE = re.compile(r"(company'?s|our|its) share", re.I)
SUBSID = re.compile(r"subsidiary", re.I)
NOTORDER = re.compile(r"buy-?back|dividend|bonds?\b|debentures?|ncd|rating|award(?:ed)? (?:the|as|for best|in recognition)|recogni[sz]ed|felicitat", re.I)
INR = re.compile(r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)\s*(crores?|cr\.?|lakhs?|lacs?|million|mn|billion|bn)?|([\d,]+(?:\.\d+)?)\s*(crores?|cr\b|lakhs?|lacs?)", re.I)
FOREIGN = re.compile(r"(?:us\s?\$|usd|\$|eur|€|£|gbp)\s*[\d,.]+|[\d,.]+\s*(?:usd|us dollars|euro)", re.I)
DURATION = re.compile(r"(?:over|within|period of|duration of|to be executed in)\s+(\d+)\s*(months?|years?)", re.I)


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def stamp(x):
    out = []
    for k in ("an_dt", "exchdisstime"):
        try:
            out.append(dt.datetime.strptime(str(x.get(k)), "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST))
        except (TypeError, ValueError):
            pass
    return max(out) if out else None


def inr_crore(t: str):
    """the first explicit INR amount in crore, or None."""
    for m in INR.finditer(t):
        num = m.group(1) or m.group(3)
        unit = (m.group(2) or m.group(4) or "").lower()
        try:
            v = float(num.replace(",", ""))
        except ValueError:
            continue
        if unit.startswith(("crore", "cr")):
            return v
        if unit.startswith(("lakh", "lac")):
            return v / 100.0
        if unit in ("million", "mn"):
            return v / 10.0
        if unit in ("billion", "bn"):
            return v * 100.0
        if v >= 1e5:                                                     # a bare rupee figure (Rs. 2,13,00,00,000)
            return v / 1e7
    return None


def ttm_sales(recs, symbol, at):
    """trailing four as-filed quarterly sales (crore) published before `at`; consolidated if four such quarters exist, else standalone; None if fewer."""
    best = None
    for basis in ("CONSOLIDATED", "STANDALONE"):
        q = {}
        for r in recs.get(symbol, ()):
            if r["basis"] != basis or r["pub"] >= at or r["sales"] is None:
                continue
            if 80 <= r["days"] <= 100:
                if r["end"] not in q or r["pub"] > q[r["end"]][0]:
                    q[r["end"]] = (r["pub"], r["sales"])                # the latest version published before `at`
        ends = sorted(q)[-4:]
        if len(ends) == 4 and (ends[-1] - ends[0]).days <= 300:
            best = (sum(q[e][1] for e in ends) / 1e7, basis, [e.isoformat() for e in ends])
            break
    return best


def main() -> int:
    import liquid250_benchmark_20261125 as L
    OUT.mkdir(parents=True, exist_ok=True)
    c = L.ctx()
    bp, info = c["bp"], c["info"]
    panel = list(bp.dates)
    issued = L.load_issued()
    exposed = L.exposed()
    grid = sorted(issued, key=panel.index)
    # as-filed quarterly sales with publication time
    raw = json.loads(gzip.decompress((RES / "earnings" / "records.json.gz").read_bytes()))
    recs = defaultdict(list)
    for r in raw:
        try:
            ps, pe = (dt.datetime.strptime(r[k], "%d-%b-%Y").date() for k in ("period_start", "period_end"))
            pub = dt.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        except (KeyError, ValueError, TypeError):
            continue
        recs[r["symbol"]].append({"basis": r["basis"], "end": pe, "days": (pe - ps).days, "pub": pub, "sales": (r.get("items") or {}).get("sales")})
    # tagged records
    tagged = []
    for f in sorted((RES / "nse-announcements").glob("*.json.gz")):
        try:
            items = json.loads(gzip.decompress(f.read_bytes()))
        except Exception:       # noqa: BLE001
            continue
        sym = f.name[:-8]
        for x in items:
            desc = str(x.get("desc") or "").lower()
            t = str(x.get("attchmntText") or "")
            tag_cat = desc in CAT
            tag_lex = bool(LEX.search(t) or LEX.search(desc))
            canc = bool(CANCEL.search(t))
            if not (tag_cat or tag_lex or canc):
                continue
            tagged.append({"symbol": sym, "an_dt": x.get("an_dt"), "exchdisstime": x.get("exchdisstime"), "avail": stamp(x), "desc": x.get("desc"), "text": t, "seq_id": x.get("seq_id"),
                           "attachment": x.get("attchmntFile"), "has_xbrl": x.get("hasXbrl"), "tag_cat": tag_cat, "tag_lex": tag_lex, "cancellation_text": canc})
    log("tagged records", len(tagged), Counter((r["tag_cat"], r["tag_lex"], r["cancellation_text"]) for r in tagged))
    # the quantitative rule
    reasons = Counter()
    for r in tagged:
        t = r["text"]
        why = None
        generic = re.fullmatch(r".*has informed the exchange (?:about|regarding) (?:bagging/receiving|awarding) of orders/contracts\.?\s*", t.strip(), re.I) is not None
        if r["avail"] is None:
            why = "NO_TIMESTAMP"
        elif generic or (not ORDERISH.search(t) and not r["cancellation_text"]):
            why = "NO_ORDER_CONTENT_IN_HELD_TEXT (amount only in the attachment, not held)" if generic or r["tag_cat"] else "NOT_AN_ORDER (lexicon match only)"
        elif NOTORDER.search(t) and not r["tag_cat"]:
            why = "NOT_AN_ORDER (lexicon match only)"
        elif NONBINDING.search(t):
            why = "NOT_BINDING (LoI / L1 / MoU / bid)"
        elif not (BINDING.search(t) or r["cancellation_text"]):
            why = "NOT_BINDING (no award verb)"
        else:
            amt = inr_crore(t)
            if amt is None:
                why = "AMOUNT_UNKNOWN_FOREIGN_CURRENCY" if FOREIGN.search(t) else "AMOUNT_UNDISCLOSED"
            elif CONSORT.search(t) and not OWNSHARE.search(t):
                why = "CONSORTIUM_SHARE_UNKNOWN"
            else:
                rev = ttm_sales(recs, r["symbol"], r["avail"])
                if rev is None:
                    why = "REVENUE_DENOMINATOR_UNKNOWN_AT_CUTOFF"
                else:
                    sign = -1.0 if r["cancellation_text"] else 1.0
                    r.update({"amount_cr": amt, "revenue_ttm_cr": rev[0], "revenue_basis": rev[1], "revenue_quarters": rev[2], "z": sign * amt / rev[0],
                              "subsidiary": bool(SUBSID.search(t)), "duration": (DURATION.search(t).group(0) if DURATION.search(t) else None), "sign": sign})
        r["decline"] = why
        reasons[why or "SCORABLE"] += 1
    # economic events: same issuer, same amount (+-1%), within 30 days = one event
    sc = sorted([r for r in tagged if r["decline"] is None], key=lambda r: (r["symbol"], r["avail"]))
    events = []
    for r in sc:
        prev = next((e for e in reversed(events) if e["symbol"] == r["symbol"] and (r["avail"] - e["first_avail"]).days <= 30 and abs(e["amount_cr"] - r["amount_cr"]) <= 0.01 * e["amount_cr"]), None)
        if prev is not None:
            prev["records"].append(r["seq_id"])
            continue
        events.append({"symbol": r["symbol"], "first_avail": r["avail"], "amount_cr": r["amount_cr"], "z": r["z"], "sign": r["sign"], "records": [r["seq_id"]], "text": r["text"][:200]})
    log("scorable records", len(sc), "economic events", len(events))
    # first eligible frozen weekly origin, and the issued rows it changes
    cut = {o: dt.datetime.fromisoformat(o + "T15:30:00").replace(tzinfo=IST) for o in grid}
    sym_rows = defaultdict(dict)                                       # origin -> symbol -> identity issued
    for o in grid:
        for a in issued[o]:
            for s_ in info[int(a)]["symbols"]:
                sym_rows[o][s_] = int(a)
    ixp = {d: i for i, d in enumerate(panel)}
    changed = defaultdict(set)                                         # origin -> identities changed (first-origin policy)
    changed_v = defaultdict(set)                                       # variant: every origin within 20 sessions after availability
    dep = Counter()
    for e in events:
        o1 = next((o for o in grid if cut[o] >= e["first_avail"]), None)
        e["first_origin"] = o1
        if o1 is None:
            continue
        if e["symbol"] in sym_rows[o1]:
            changed[o1].add(sym_rows[o1][e["symbol"]])
            e["issued_at_first_origin"] = True
        else:
            e["issued_at_first_origin"] = False
        lim = panel[min(len(panel) - 1, ixp[o1] + 20)]
        n = 0
        for o in grid:
            if o1 <= o <= lim and e["symbol"] in sym_rows[o]:
                changed_v[o].add(sym_rows[o][e["symbol"]])
                n += 1
        dep[n] += 1
    exp_set = set(exposed)
    ev_exp = [e for e in events if e.get("first_origin") in exp_set]
    tagged_exp = [r for r in tagged if r["avail"] is not None and next((o for o in grid if cut[o] >= r["avail"]), None) in exp_set]
    rows_total = sum(len(issued[o]) for o in exposed)
    res = {"rule": "ORDER_Q0 (module docstring)", "caps_pp": CAPS, "tagged_records_all_years": len(tagged), "decline_reasons_all_years": dict(reasons),
           "exposed_window": {"tagged_records": len(tagged_exp), "tagged_by_kind": dict(Counter(("CATEGORY" if r["tag_cat"] else ("LEXICON" if r["tag_lex"] else "CANCELLATION_TEXT")) for r in tagged_exp)),
                              "tagged_with_usable_numbers": sum(1 for r in tagged_exp if r["decline"] is None), "decline_reasons": dict(Counter(r["decline"] or "SCORABLE" for r in tagged_exp)),
                              "economic_events": len(ev_exp), "cancellation_events": sum(1 for e in ev_exp if e["sign"] < 0), "unique_issuers": len({e["symbol"] for e in ev_exp}),
                              "event_dates": len({e["first_avail"].date() for e in ev_exp}), "events_issued_at_first_origin": sum(1 for e in ev_exp if e.get("issued_at_first_origin")),
                              "records_per_event": dict(Counter(len(e["records"]) for e in ev_exp)), "stock_origins_per_event_variant": dict(dep)},
           "benchmark": {"origins": len(exposed), "eligible_stock_dates": rows_total}}
    for name, ch in (("first_origin_policy", changed), ("persist_20_sessions_variant", changed_v)):
        k = [len(ch.get(o, ())) for o in exposed]
        n = [len(issued[o]) for o in exposed]
        share = np.array(k) / np.array(n)
        res[name] = {"changed_stock_origins": int(sum(k)), "fraction_of_benchmark_rows": float(sum(k) / rows_total), "origins_with_any_change": int(sum(1 for x in k if x)),
                     "equal_date_mean_share_changed": float(share.mean()), "max_date_share": float(share.max()),
                     "upper_bound_mae_gain_pp": {str(cap): float(cap * share.mean()) for cap in CAPS}}
    # ceiling if every held-tagged order record had a usable amount (the attachments, not held, supplied it): drop only records the held text
    # already shows are not orders or not binding; one event per issuer per day
    cl = [r for r in tagged if r["avail"] is not None and not (r["decline"] or "").startswith(("NOT_AN_ORDER", "NOT_BINDING"))]
    seen, ch_c, ch_cv = set(), defaultdict(set), defaultdict(set)
    for r in sorted(cl, key=lambda r: r["avail"]):
        key = (r["symbol"], r["avail"].date())
        if key in seen:
            continue
        seen.add(key)
        o1 = next((o for o in grid if cut[o] >= r["avail"]), None)
        if o1 is None:
            continue
        if r["symbol"] in sym_rows[o1]:
            ch_c[o1].add(sym_rows[o1][r["symbol"]])
        lim = panel[min(len(panel) - 1, ixp[o1] + 20)]
        for o in grid:
            if o1 <= o <= lim and r["symbol"] in sym_rows[o]:
                ch_cv[o].add(sym_rows[o][r["symbol"]])
    for name, ch in (("ceiling_all_amounts_known_first_origin", ch_c), ("ceiling_all_amounts_known_persist_variant", ch_cv)):
        k = [len(ch.get(o, ())) for o in exposed]
        share = np.array(k) / np.array([len(issued[o]) for o in exposed])
        res[name] = {"changed_stock_origins": int(sum(k)), "equal_date_mean_share_changed": float(share.mean()), "upper_bound_mae_gain_pp": {str(cap): float(cap * share.mean()) for cap in CAPS},
                     "cap_needed_for_0_10pp": float(0.10 / share.mean()) if share.mean() else None}
    # representative traces
    def pick(pred):
        return next((r for r in tagged if pred(r)), None)
    traces = {
        "SCORED_AWARD": pick(lambda r: r["decline"] is None and r["sign"] > 0 and r["tag_cat"]),
        "SCORED_SUBSIDIARY_OR_AGGREGATE": pick(lambda r: r["decline"] is None and (r.get("subsidiary") or re.search(r"total|aggregat|orders", r["text"], re.I))),
        "TAG_CAUGHT_GENERIC_AMOUNT_UNDISCLOSED": pick(lambda r: r["tag_cat"] and r["decline"] and r["decline"].startswith("NO_ORDER_CONTENT")),
        "TAG_CAUGHT_NOT_BINDING": pick(lambda r: (r["tag_cat"] or r["tag_lex"]) and r["decline"] and r["decline"].startswith("NOT_BINDING")),
        "TAG_CAUGHT_NOT_AN_ORDER": pick(lambda r: r["tag_lex"] and r["decline"] == "NOT_AN_ORDER (lexicon match only)"),
        "CONSORTIUM": pick(lambda r: r["decline"] == "CONSORTIUM_SHARE_UNKNOWN"),
        "FOREIGN_CURRENCY": pick(lambda r: r["decline"] == "AMOUNT_UNKNOWN_FOREIGN_CURRENCY"),
        "REPEAT": next(({"event": e["symbol"], "records": e["records"]} for e in events if len(e["records"]) > 1), None),
        "CANCELLATION": pick(lambda r: r["cancellation_text"] and (r["tag_cat"] or ORDERISH.search(r["text"]))),
    }
    def clean(r):
        if r is None or "event" in r:
            return r
        o1 = next((o for o in grid if r["avail"] and cut[o] >= r["avail"]), None)
        return {k: (v.isoformat() if isinstance(v, dt.datetime) else v) for k, v in r.items() if k not in ("tag_lex",)} | {"first_eligible_origin": o1}
    res["traces"] = {k: clean(v) for k, v in traces.items()}
    res["events_all"] = [{"symbol": e["symbol"], "first_avail": e["first_avail"].isoformat(), "z": e["z"]} for e in events]
    res["events_exposed"] = [{**{k: v for k, v in e.items() if k != "first_avail"}, "first_avail": e["first_avail"].isoformat()} for e in ev_exp]
    (OUT / "feasibility.json").write_text(json.dumps(res, indent=1, default=str))
    log("exposed", res["exposed_window"]); log("first-origin", res["first_origin_policy"]); log("variant", res["persist_20_sessions_variant"])
    log("ceiling", res["ceiling_all_amounts_known_first_origin"], res["ceiling_all_amounts_known_persist_variant"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
