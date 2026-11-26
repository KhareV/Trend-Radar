#!/usr/bin/env python3
"""Paced collection of NSE quarterly shareholding patterns (ADR-FC-01 option c conduct: honest client, about one request every 1.2 s, no cookies,
stop on 401/403/429 or a non-JSON/non-XML body, nothing re-fetched once stored).

  per symbol: api/corporate-share-holdings-master?index=equities&symbol=S  -> news/nse-shp/master/S.json (every quarterly filing: period, broadcast
              time, revision flags, XBRL link)
  per filing: the XBRL file -> news/nse-shp/parsed/<recordId>.json (category shareholding as a share of total shares, ContextI; raw sha256 kept)
Symbols: every identity issued in the frozen liquid-250 benchmark on origins from 2021-06 (last and earlier symbols). Usage: nse_shp_sync.py"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
DIR = RES / "news" / "nse-shp"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
DELAY = 1.2
TAG = re.compile(r'<in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="([A-Za-z]+)_ContextI"[^>]*>([^<]+)<')          # 2025+ taxonomy: fractions
TAG_OLD = re.compile(r'<in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="([A-Za-z0-9]+)I"[^>]*>([^<]+)<')          # earlier taxonomy: percentages


def canon(text: str) -> tuple[dict, str]:
    """category -> percent of total shares, keys lower-cased (both taxonomies), and the taxonomy used."""
    new = {k.lower(): float(v) * 100.0 for k, v in TAG.findall(text) if re.fullmatch(r"-?[\d.]+", v.strip())}
    if new:
        return new, "2025_FRACTION"
    old = {k.lower(): float(v) for k, v in TAG_OLD.findall(text) if re.fullmatch(r"-?[\d.]+", v.strip())}
    return old, ("PRE2025_PERCENT" if old else "NONE")


def get(url: str, accept: str) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                raise SystemExit(f"stopping: HTTP {e.code} at {url}")
            return None
        except Exception:       # noqa: BLE001
            if attempt == 3:
                raise SystemExit(f"stopping: repeated network errors at {url}")
            time.sleep(15 * (attempt + 1))
    return None


def symbols() -> list[str]:
    import pandas as pd
    import liquid250_benchmark_20261125 as L
    c = L.ctx()
    meta = pd.read_csv(RES / "agg-all-signals-a1" / "rows.csv.gz")
    a = set(meta[meta["origin"] >= "2021-06-01"]["a"].astype(int))
    out = set()
    for x in a:
        out |= set(c["info"][x]["symbols"])
    return sorted(out)


def main() -> int:
    (DIR / "master").mkdir(parents=True, exist_ok=True)
    (DIR / "parsed").mkdir(parents=True, exist_ok=True)
    man = (DIR / ("manifest-rev.ndjson" if "--reverse" in sys.argv else "manifest.ndjson")).open("a")
    syms = symbols()
    if "--reverse" in sys.argv:
        syms = syms[::-1]                                              # a second worker from the other end; both skip whatever already exists
    print("symbols", len(syms), flush=True)
    n = 0
    for s in syms:
        mf = DIR / "master" / f"{s}.json"
        if not mf.exists():
            raw = get(f"https://www.nseindia.com/api/corporate-share-holdings-master?index=equities&symbol={urllib.request.quote(s)}", "application/json")
            time.sleep(DELAY)
            if raw is None or not raw.strip().startswith(b"["):
                man.write(json.dumps({"kind": "master", "symbol": s, "status": "absent"}) + "\n")
                man.flush()
                continue
            mf.write_bytes(raw)
            man.write(json.dumps({"kind": "master", "symbol": s, "status": "ok", "sha256": hashlib.sha256(raw).hexdigest(), "filings": len(json.loads(raw))}) + "\n")
            man.flush()
        for f in json.loads(mf.read_bytes()):
            rid, url = f.get("recordId"), f.get("xbrl")
            if not rid or not url or url == "-":
                continue
            pf = DIR / "parsed" / f"{rid}.json"
            if pf.exists():
                continue
            raw = get(url, "application/xml")
            time.sleep(DELAY)
            if raw is None or b"<" not in raw[:200]:
                pf.write_text(json.dumps({"recordId": rid, "symbol": s, "status": "absent"}))
                continue
            vals, tax = canon(raw.decode("utf-8", "ignore"))
            (DIR / "raw").mkdir(exist_ok=True)
            (DIR / "raw" / f"{rid}.xml.gz").write_bytes(__import__("gzip").compress(raw))
            pf.write_text(json.dumps({"recordId": rid, "symbol": s, "period": f.get("date"), "broadcast": f.get("broadcastDate"), "revised": f.get("revisedData"),
                                      "raw_sha256": hashlib.sha256(raw).hexdigest(), "taxonomy": tax, "pct_canon": vals}))
            n += 1
            if n % 200 == 0:
                print(time.strftime("%H:%M:%S"), "filings parsed", n, "at", s, flush=True)
    print("done", n, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
