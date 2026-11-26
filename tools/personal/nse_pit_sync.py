#!/usr/bin/env python3
"""Paced, resumable collection of the exchange's structured insider-trading disclosure list (`https://www.nseindia.in/api/corporates-pit?index=equities&symbol=<S>&from_date=..&to_date=..`) for the securities of the research store, 2019-01-01 to
today. One request per security (split into calendar-year windows when a response looks capped), >= 3.2 s apart, honest User-Agent, no cookies, stop on HTTP 401/403/429 or a non-JSON body, no workaround. Raw JSON stored gzip with a manifest (sha256, retrieval time).
Each record carries the exchange BROADCAST time to the minute (`date`), the transaction dates, acquirer category, mode, quantity, value and holdings before/after. Output: news/nse-pit/<SYMBOL>.json.gz + manifest.ndjson. Local files only (derived tables stay local)."""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
from long_run import BASE                                # noqa: E402

UA = "TrendRadar-personal-research/1.0 (local, single-user)"
URL = "https://www.nseindia.in/api/corporates-pit?index=equities&symbol={s}&from_date={a}&to_date={b}"
DIR = BASE / "news" / "nse-pit"
DELAY = 3.2
START = dt.date(2019, 1, 1)
CAP_SUSPECT = 1500


def fetch(s: str, a: dt.date, b: dt.date):
    url = URL.format(s=urllib.parse.quote(s), a=a.strftime("%d-%m-%Y"), b=b.strftime("%d-%m-%Y"))
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"}), timeout=90) as r:
        raw = r.read()
    d = json.loads(raw)
    return raw, (d.get("data", d) if isinstance(d, dict) else d)


def main() -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    syms = sorted(f[:-10] for f in os.listdir(BASE / "history-max") if f.endswith(".NS.csv.gz"))
    today = dt.date.today()
    n_req = 0
    for s in syms:
        fn = DIR / f"{s}.json.gz"
        if fn.exists():
            continue
        windows = [(START, today)]
        records, raws = [], []
        w = 0
        while w < len(windows):
            a, b = windows[w]
            if n_req:
                time.sleep(DELAY)
            n_req += 1
            for attempt in range(4):                                                   # transient NETWORK errors only: up to 3 retries, 25 s apart; an HTTP refusal or a non-JSON body stops at once (no workaround)
                try:
                    raw, rows = fetch(s, a, b)
                    break
                except urllib.error.HTTPError as e:
                    print(f"STOP: {s} HTTP {e.code}", flush=True)
                    return 1
                except ValueError as e:
                    print(f"STOP: {s} non-JSON body ({type(e).__name__})", flush=True)
                    return 1
                except OSError as e:
                    if attempt == 3:
                        print(f"STOP: {s} {type(e).__name__} after 3 retries", flush=True)
                        return 1
                    print(f"{time.strftime('%H:%M:%S')} network error on {s} ({type(e).__name__}); retry {attempt + 1}", flush=True)
                    time.sleep(25)
            if len(rows) >= CAP_SUSPECT and (b - a).days > 400:                         # a possibly capped response: re-request by calendar year
                windows[w:w + 1] = [(dt.date(y, 1, 1) if y > a.year else a, dt.date(y, 12, 31) if y < b.year else b) for y in range(a.year, b.year + 1)]
                continue
            records.extend(rows)
            raws.append(hashlib.sha256(raw).hexdigest())
            w += 1
        seen, uniq = set(), []
        for r in records:                                                              # windows can overlap at the edges: the exchange's disclosure id is unique
            key = (r.get("did"), r.get("pid"), r.get("date"))
            if key not in seen:
                seen.add(key)
                uniq.append(r)
        blob = json.dumps(uniq).encode()
        fn.write_bytes(gzip.compress(blob))
        with (DIR / "manifest.ndjson").open("a") as mf:
            mf.write(json.dumps({"symbol": s, "fetched_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "n": len(uniq), "requests": len(raws), "sha256": hashlib.sha256(blob).hexdigest()}) + "\n")
        if n_req % 25 == 0:
            print(f"{time.strftime('%H:%M:%S')} {n_req} requests, last {s} {len(uniq)} records", flush=True)
    print("DONE", n_req, "requests", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
