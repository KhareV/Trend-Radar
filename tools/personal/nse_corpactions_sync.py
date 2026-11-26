#!/usr/bin/env python3
"""Targeted collection of the exchange's corporate-actions list (https://www.nseindia.in/api/corporates-corporateActions?index=equities&symbol=<S>) for the SYMBOLS OF DETECTED PRICE BREAKS only (audit of 22 Nov 2026; not a bulk collection):
one request per symbol, >= 3 s apart, honest User-Agent, no cookies, stop on HTTP 401/403/429, a redirect that does not resolve, or a non-JSON body; no workaround. Raw list stored gzip with sha256 under news/nse-corporate-actions/.
Usage: nse_corpactions_sync.py SYMBOL [SYMBOL ...]"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
from long_run import BASE                                # noqa: E402

UA = "TrendRadar-personal-research/1.0 (local, single-user)"
URL = "https://www.nseindia.in/api/corporates-corporateActions?index=equities&symbol={s}"
DIR = BASE / "news" / "nse-corporate-actions"
DELAY = 3.2


def main(symbols: list[str]) -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    for n, s in enumerate(symbols):
        fn = DIR / f"{s}.json.gz"
        if fn.exists():
            continue
        if n:
            time.sleep(DELAY)
        try:
            with urllib.request.urlopen(urllib.request.Request(URL.format(s=urllib.request.quote(s)), headers={"User-Agent": UA, "Accept": "application/json"}), timeout=60) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            print(f"STOP: {s} HTTP {e.code}")
            return 1
        except OSError as e:
            print(f"STOP: {s} {type(e).__name__}")
            return 1
        try:
            rows = json.loads(raw)
        except ValueError:
            print(f"STOP: {s} non-JSON body")
            return 1
        fn.write_bytes(gzip.compress(raw))
        with (DIR / "manifest.ndjson").open("a") as mf:
            mf.write(json.dumps({"symbol": s, "fetched_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "n": len(rows), "sha256": hashlib.sha256(raw).hexdigest()}) + "\n")
        print(s, len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
