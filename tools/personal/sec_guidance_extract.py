#!/usr/bin/env python3
"""Extract original next-quarter revenue guidance and the first reported actual from the cached SEC exhibits of the fixed sample
(Accenture, Cognizant: results releases filed 2019-2021; fetched by sec_guidance_preflight.py fetch). Periods come ONLY from the documents'
explicit labels; metric types (USD range vs constant-currency growth range) are kept apart and only like is compared with like. No price or
return is read. Reads the private store only."""
from __future__ import annotations

import datetime as dt
import gzip
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome  # noqa: E402

R = trhome.research() / "sec-guidance"
Q = {"first": 1, "second": 2, "third": 3, "fourth": 4}
ACN_END = {1: (11, 30), 2: (2, 28), 3: (5, 31), 4: (8, 31)}          # Accenture fiscal quarters end Nov / Feb / May / Aug (FY ends Aug 31)


def text(sha: str) -> str:
    raw = gzip.decompress((R / "raw" / f"{sha}.gz").read_bytes()).decode("utf8", "replace")
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw)))


def acn_period(q: int, fy: int) -> str:
    m, d = ACN_END[q]
    y = fy - 1 if q == 1 else fy
    if q == 2 and (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)):
        d = 29
    return dt.date(y, m, d).isoformat()


def acn(t: str) -> dict:
    out = {"metric": "USD_bn"}
    g = re.search(r"expects revenues for the (first|second|third|fourth) quarter of fiscal (\d{4})[^$]{0,80}?to be in the range of \$([\d.]+) billion to \$([\d.]+) billion", t, re.I)
    if g:
        out["guidance_target"] = acn_period(Q[g.group(1).lower()], int(g.group(2)))
        out["guidance"] = (float(g.group(3)), float(g.group(4)))
        out["guidance_evidence"] = g.group(0)[:200]
    h = re.search(r"Reports[^.]{0,40}?(First|Second|Third|Fourth)[- ]Quarter", t, re.I)
    inc = re.search(r"REVENUES: Revenues (?:\(\d\) )?\$ ([\d,]{7,})", t)
    hdr = re.search(r"Three Months Ended (?:Six Months Ended |Nine Months Ended |Year Ended )?([A-Z][a-z]+ \d{1,2}, \d{4})", t)
    if hdr and inc:
        per = dt.datetime.strptime(hdr.group(1), "%B %d, %Y").date()
        q_hdr = {11: 1, 2: 2, 5: 3, 8: 4}.get(per.month)
        out["actual_period"] = per.isoformat()                          # explicit label: the income statement's own column header
        out["actual"] = int(inc.group(1).replace(",", "")) / 1e6        # thousands of USD -> billions, unrounded
        out["actual_label_check"] = "HEADLINE_QUARTER_MATCH" if h and q_hdr == Q[h.group(1).lower()] else "HEADLINE_UNCONFIRMED"
    return out


def q_end(q: int, y: int) -> str:
    return dt.date(y, {1: 3, 2: 6, 3: 9, 4: 12}[q], {1: 31, 2: 30, 3: 30, 4: 31}[q]).isoformat()


def ctsh(t: str) -> dict:
    out = {}
    tab = re.search(r"Three Months Ended ([A-Z][a-z]+ \d{1,2}),?(?: (?:Six|Nine|Twelve) Months Ended [A-Z][a-z]+ \d{1,2},?)? (\d{4})(?: \(a\))? \d{4}(?: \(a\))?(?: \d{4}(?: \(a\))? \d{4}(?: \(a\))?)? Revenues \$ ([\d,]+)", t)
    if tab:
        per = dt.datetime.strptime(f"{tab.group(1)}, {tab.group(2)}", "%B %d, %Y").date()
        out["actual_period"] = per.isoformat()                          # explicit label: income statement column header
        out["actual"] = int(tab.group(3).replace(",", "")) / 1000.0     # millions -> billions, unrounded
        cc = re.search(r"revenue of \$[\d.]+ billion[^(]{0,40}\(\s*(-?[\d.]+)% in constant currency", t, re.I) or \
            re.search(r"Revenue of \$[\d.]+ billion (?:grew|declined) -?[\d.]+% year-over-year \((-?[\d.]+)% in constant currency", t, re.I)
        out["actual_cc_growth"] = float(cc.group(1)) if cc else None
        q_own = {3: 1, 6: 2, 9: 3, 12: 4}[per.month]
    else:
        per, q_own = None, None

    def target(qword, year):
        q = Q[qword.lower()]
        if year:
            return q_end(q, int(year))
        if per is None:
            return None
        y = per.year + (1 if q <= q_own else 0)                         # the next such quarter after the release's own reported quarter
        return q_end(q, y)
    gu = re.search(r"(First|Second|Third|Fourth) quarter(?: (\d{4}))? revenue (?:is )?expected to be (?:in the range of )?\$([\d.]+)\s*(?:-|to)\s*\$?([\d.]+) billion", t, re.I)
    gc = re.search(r"(First|Second|Third|Fourth) quarter (\d{4}) year-over-year revenue growth (?:is expected to be )?(?:in the range of |of )([\d.]+)\s*(?:-|to)\s*([\d.]+) ?% in constant currency", t, re.I)
    if gu and not re.search(r"Update on First Quarter Financial Results", t):
        out.update(guidance_target=target(gu.group(1), gu.group(2)), guidance=(float(gu.group(3)), float(gu.group(4))), metric="USD_bn", guidance_evidence=gu.group(0)[:200])
    elif gc:
        out.update(guidance_target=target(gc.group(1), gc.group(2)), guidance=(float(gc.group(3)), float(gc.group(4))), metric="CC_growth_pct", guidance_evidence=gc.group(0)[:200])
        tr = re.search(r"translating to growth of [-\d.]+\s*-\s*[-\d.]+% \(\$([\d.]+)\s*-\s*\$([\d.]+) billion\)", t)
        if tr:                                                          # same guidance translated at current FX (footnote): a second, distinct meaning
            out["guidance_usd_translated"] = (float(tr.group(1)), float(tr.group(2)))
    out["withdrawn"] = bool(re.search(r"Withdrawal of Full-Year Guidance|withdraw\w* (?:its |our )?(?:full[- ]year )?guidance", t, re.I))
    out["interim_update"] = bool(re.search(r"Update on First Quarter Financial Results", t))
    return out


def main():
    S = json.loads((R / "sample.json").read_text())
    res = {}
    for tk, fn in (("ACN", acn), ("CTSH", ctsh)):
        rel = []
        for f in S[tk]:
            ex = f["exhibits"][0] if f["exhibits"] else None
            if not ex or not ex.get("sha256"):
                rel.append({"filed": f["filingDate"], "status": "NO_EXHIBIT"})
                continue
            rel.append({"filed": f["filingDate"], "accepted_et": f["accepted_et"], "exhibit": ex["name"], **fn(text(ex["sha256"]))})
        # pairs: guidance target period == the first LATER release's actual period, same metric
        pairs = []
        # denominator enumerated from the FILING LIST, independent of extraction: every results filing of the fixed sample that is not an
        # interim update is a scheduled release; one whose period does not parse stays in the denominator as UNPARSED
        sched = [r for r in rel if not r.get("interim_update")]
        interim = [r for r in rel if r.get("interim_update")]
        for k, g in enumerate(sched[:-1]):
            tgt = g.get("guidance_target")
            later = [r for r in sched[k + 1:] if r.get("actual_period") == tgt] if tgt else []
            a = later[0] if later else sched[k + 1]
            if g.get("actual_period") is None or a.get("actual_period") is None:
                pairs.append({"guidance_filed": g["filed"], "target": tgt, "actual_filed": a["filed"], "status": "UNPARSED", "deviation": None,
                              "metric": g.get("metric"), "guidance": g.get("guidance"), "actual": None, "usd_translated_guidance": None, "usd_translated_deviation": None,
                              "interim_vintages_between": [r["filed"] for r in interim if g["filed"] < r["filed"] < a["filed"]]})
                continue
            if not tgt:
                st, dev = ("WITHHELD" if any(r.get("withdrawn") for r in rel if g["filed"] <= r["filed"] <= a["filed"]) else "NOT_STATED"), None
            elif not later:
                st, dev = "ACTUAL_NOT_FOUND_FOR_TARGET", None
            elif g["metric"] == "USD_bn" and a.get("actual") is not None:
                mid = sum(g["guidance"]) / 2
                st, dev = "COMPARABLE", 100 * (a["actual"] / mid - 1)
            elif g["metric"] == "CC_growth_pct" and a.get("actual_cc_growth") is not None:
                st, dev = "COMPARABLE_CC", a["actual_cc_growth"] - sum(g["guidance"]) / 2        # percentage-point deviation, different metric
            else:
                st, dev = "METRIC_MISMATCH_OR_MISSING", None
            sec = None
            if g.get("guidance_usd_translated") and later and a.get("actual") is not None:
                sec = round(100 * (a["actual"] / (sum(g["guidance_usd_translated"]) / 2) - 1), 2)
            pairs.append({"interim_vintages_between": [r["filed"] for r in interim if g["filed"] < r["filed"] < a["filed"]],
                          "usd_translated_guidance": g.get("guidance_usd_translated"), "usd_translated_deviation": sec, "guidance_filed": g["filed"], "target": tgt, "actual_filed": a["filed"], "metric": g.get("metric"), "guidance": g.get("guidance"),
                          "actual": a.get("actual") if g.get("metric") == "USD_bn" else a.get("actual_cc_growth"), "status": st,
                          "deviation": round(dev, 2) if dev is not None else None})
        res[tk] = {"releases": rel, "pairs": pairs,
                   "summary": {"releases": len(rel), "scheduled": len(sched), "interim": len(interim), "pairs": len(pairs), "by_status": {s: sum(p["status"] == s for p in pairs) for s in sorted({p["status"] for p in pairs})}}}
    (R / "sec_extract.json").write_text(json.dumps(res, indent=1, default=str))
    for tk, v in res.items():
        print(tk, v["summary"])
        for p in v["pairs"]:
            print("  ", p["guidance_filed"], "->", p["actual_filed"], p["target"], p["metric"], p["guidance"], p["actual"], p["status"], p["deviation"], "| usd-translated", p["usd_translated_guidance"], p["usd_translated_deviation"])


if __name__ == "__main__":
    main()
