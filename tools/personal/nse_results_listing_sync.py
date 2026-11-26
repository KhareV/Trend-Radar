#!/usr/bin/env python3
"""Paced, resumable download of the NSE quarterly-results FILING LIST per security (`corporates-financial-results`, period=Quarterly): for every filing the exchange broadcast time (`broadCastDate`), dissemination time
(`exchdisstime`), filing time, period dates, consolidated/standalone flag, audited flag, cumulative flag, format (Old/New) and the link to the XBRL/HTML detail. This is the authentic time stamp for results events back to
2005 (the announcement feed has no dissemination time before 2020). It carries NO financial values. One request per security, >= 3 s apart, honest User-Agent, stop on 401/403/429 or a non-JSON page; owner decision
ADR-FC-01 (residual terms risk accepted for local derived tables). Output: private-data/research/nse-results/<SYMBOL>.json.gz + manifest.ndjson."""
from __future__ import annotations

import gzip
import hashlib
import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

RES = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
BASE = RES / "nse-results"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
URL = "https://www.nseindia.com/api/corporates-financial-results?index=equities&period=Quarterly&symbol={s}"
DELAY = 3.0


def main() -> None:
    BASE.mkdir(parents=True, exist_ok=True)
    symbols = sorted(f.name[: -len(".NS.csv.gz")] for f in (RES / "history-max").glob("*.NS.csv.gz"))
    man = BASE / "manifest.ndjson"
    done = {json.loads(l)["symbol"] for l in man.read_text().splitlines() if l.strip()} if man.exists() else set()
    errors, n = 0, 0
    with man.open("a") as mf:
        i = 0
        while i < len(symbols):
            s = symbols[i]
            if s in done:
                i += 1
                continue
            try:
                with urllib.request.urlopen(urllib.request.Request(URL.format(s=urllib.parse.quote(s)), headers={"User-Agent": UA, "Accept": "application/json"}), timeout=60) as r:
                    raw = r.read()
                data = json.loads(raw)
                if not isinstance(data, list):
                    raise ValueError("not a list")
                (BASE / f"{s}.json.gz").write_bytes(gzip.compress(raw))
                mf.write(json.dumps({"symbol": s, "fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "n": len(data), "sha256": hashlib.sha256(raw).hexdigest()}) + "\n")
                mf.flush()
                errors = 0
                n += 1
                i += 1
                if n % 25 == 0:
                    print(time.strftime("%H:%M:%S"), "fetched", n, "up to", s, flush=True)
            except urllib.error.HTTPError as e:
                if e.code in (401, 403, 429):
                    print("stopping: HTTP", e.code, "at", s, flush=True)
                    return
                errors += 1
            except ValueError:
                print("stopping: non-JSON response (possible block page) at", s, flush=True)
                return
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):          # includes IncompleteRead: retried, never fatal
                errors += 1
            if errors >= 5:
                print("stopping after repeated errors at", s, flush=True)
                return
            if errors:
                time.sleep(10)
                continue
            time.sleep(DELAY)
    print("done", n, "new", flush=True)


if __name__ == "__main__":
    main()
