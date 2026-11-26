#!/usr/bin/env python3
"""ATTN_WIKI (25 Nov 2026): free investor-attention data from English Wikipedia pageviews (Wikimedia REST API, daily since 2015-07) for the
liquid-250 roster. Stages:
  map       roster symbol -> enwiki article: Wikidata NSE ticker (P414 = Q638740, qualifier P249) first; else Wikipedia search on the company name,
            accepted only if the article's Wikidata item has country India (P17 = Q668) or an NSE/BSE listing (P414) -- guards against
            parent/subsidiary collisions (e.g. Pfizer Inc vs Pfizer Ltd). No return or label is read.
  fetch     daily user pageviews 2015-07-01 .. today for every mapped article (one request per article, polite pacing, stop on 403/429)
  feasibility   outcome-blind coverage, PIT lag, independence from momentum/size at origins
Honest UA; Wikimedia API policy (identify, be polite)."""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
OUT = R / "attention-wiki-20261125"
UA = "TrendRadar-personal-research/1.0 (local single-user research; owner contact on request)"
SUFFIX = r"\b(limited|ltd|the|company|co|corporation|corp|inc|plc|pvt|private)\b"


def get(url, accept="application/json"):
    """honours HTTP 429 Retry-After (server instruction) up to three times, then lets the 429 propagate so the caller stops."""
    for attempt in range(4):
        try:
            with urlopen(Request(url, headers={"User-Agent": UA, "Accept": accept}), timeout=60) as r:
                return json.loads(r.read())
        except HTTPError as e:
            if e.code != 429 or attempt == 3:
                raise
            wait = int(e.headers.get("Retry-After") or 30)
            if wait > 120:
                raise SystemExit(f"stopping: server asked to wait {wait} s (Retry-After) for {url[:80]}")
            print(f"429: waiting {wait} s as instructed", flush=True)
            time.sleep(wait + 2)


def norm(s):
    return re.sub(r"\s+", " ", re.sub(SUFFIX, " ", re.sub(r"[^A-Za-z0-9& ]", " ", str(s)))).strip()


def names_by_symbol():
    import csv, io, zipfile
    from app.data.universe import load_universe
    out = {}
    for u in load_universe():
        out.setdefault(u.ticker[:-3] if u.ticker.endswith(".NS") else u.ticker, u.name)
    latest = sorted((R / "nse-bhavcopy").glob("2*.zip"))[-1]
    with zipfile.ZipFile(latest) as z:
        for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8")):
            if r.get("FinInstrmNm") and r.get("SctySrs", "").strip() in ("EQ", "BE"):
                out.setdefault(r["TckrSymb"].strip(), r["FinInstrmNm"])
    for f in sorted((R / "nse-slb").glob("SLBM_BC_*.DAT")):
        for line in f.read_text(encoding="latin-1").splitlines():
            p = [x.strip() for x in line.split(",")]
            if len(p) > 2 and p[0] and p[1]:
                out.setdefault(p[1], p[0])
    return out


def stage_map():
    tags = json.loads((R / "liquid250-benchmark-20261125" / "issuance.json").read_text())["issued"]
    syms = sorted({t.rsplit("#", 1)[0] for o, v in tags.items() if o >= "2019-01-01" for t in v})
    wd = json.loads((OUT / "wikidata_nse.json").read_text())["results"]["bindings"]
    by_tick = {}
    for x in wd:
        if "ticker" in x and "article" in x:
            by_tick[x["ticker"]["value"].upper()] = (x["article"]["value"].rsplit("/", 1)[-1], x["item"]["value"].rsplit("/", 1)[-1], "WIKIDATA_TICKER")
    names = names_by_symbol()
    mapping = {}
    cpath = OUT / "search_candidates.json"                          # resumable: a 429 stops the run; the next run continues where it stopped
    cand = json.loads(cpath.read_text()) if cpath.exists() else {}
    for s in syms:
        if s in by_tick:
            mapping[s] = by_tick[s]
            continue
        nm = names.get(s)
        if not nm:
            mapping[s] = None
            continue
        if s in cand:
            continue
        q = norm(nm)
        try:
            r = get("https://en.wikipedia.org/w/api.php?" + urlencode({"action": "query", "generator": "search", "gsrsearch": q + " India company", "gsrlimit": 1,
                                                                         "prop": "pageprops", "redirects": 1, "format": "json", "maxlag": 5}))
            pages = list(r.get("query", {}).get("pages", {}).values())
            qid = pages[0].get("pageprops", {}).get("wikibase_item") if pages else None
            cand[s] = [pages[0]["title"].replace(" ", "_"), qid, q] if qid else None
        except HTTPError as e:
            cpath.write_text(json.dumps(cand))
            if e.code in (403, 429):
                raise SystemExit(f"stopping: HTTP {e.code} (Retry-After {e.headers.get('Retry-After')}); progress saved, {len(cand)} symbols searched")
        cpath.write_text(json.dumps(cand)) if len(cand) % 25 == 0 else None
        time.sleep(3.0)
    cpath.write_text(json.dumps(cand))
    cand = {k: tuple(v) for k, v in cand.items() if v}
    # validation: candidate items must be Indian (P17 = India) or listed on NSE/BSE (P414 in {Q638740, Q207549})
    ok = set()
    qids = sorted({v[1] for v in cand.values()})
    for k in range(0, len(qids), 50):                                 # Wikidata entity API (the query service asked for a 1,000 s back-off)
        r = get("https://www.wikidata.org/w/api.php?" + urlencode({"action": "wbgetentities", "ids": "|".join(qids[k:k + 50]), "props": "claims", "format": "json"}))
        for qid, ent in r.get("entities", {}).items():
            cl = ent.get("claims", {})
            vals = lambda p: {c["mainsnak"].get("datavalue", {}).get("value", {}).get("id") for c in cl.get(p, [])}   # noqa: E731
            if "Q668" in vals("P17") or {"Q638740", "Q207549"} & vals("P414"):
                ok.add(qid)
        time.sleep(2)
    for s, (title, qid, q) in cand.items():
        tok = q.split()[0].lower() if q else ""
        mapping[s] = (title, qid, "SEARCH_VALIDATED") if qid in ok and tok and tok in title.lower() else None
    for s in syms:
        mapping.setdefault(s, None)
    used = [v[0] for v in mapping.values() if v]
    dup = {t for t in used if used.count(t) > 1}
    for s, v in mapping.items():                                    # one article shared by several symbols (group parent pages): ambiguous, unused
        if v and v[0] in dup:
            mapping[s] = None
    (OUT / "mapping.json").write_text(json.dumps(mapping, indent=1))
    n = sum(1 for v in mapping.values() if v)
    print(json.dumps({"roster_symbols_2019_2026": len(syms), "mapped": n, "by_route": {r_: sum(1 for v in mapping.values() if v and v[2] == r_) for r_ in ("WIKIDATA_TICKER", "SEARCH_VALIDATED")},
                      "shared_article_dropped": len(dup)}))


def stage_fetch():
    mapping = json.loads((OUT / "mapping.json").read_text())
    pv = OUT / "pageviews"
    pv.mkdir(exist_ok=True)
    end = dt.date.today().strftime("%Y%m%d")
    for s, v in sorted(mapping.items()):
        if not v or (pv / f"{s}.json").exists():
            continue
        url = f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/{quote(v[0], safe='')}/daily/20150701/{end}"
        try:
            d = get(url)
            (pv / f"{s}.json").write_text(json.dumps({"article": v[0], "fetched_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                                                       "views": {i["timestamp"][:8]: i["views"] for i in d["items"]}}))
        except HTTPError as e:
            if e.code in (403, 429):
                raise SystemExit(f"stopping: HTTP {e.code}")
            (pv / f"{s}.json").write_text(json.dumps({"article": v[0], "error": e.code}))
        time.sleep(0.3)
    print(len(list(pv.glob("*.json"))), "files")


if __name__ == "__main__":
    {"map": stage_map, "fetch": stage_fetch}[sys.argv[1]]()
