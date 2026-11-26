#!/usr/bin/env python3
"""Serial, paced, resumable download of the public NSE corporate-announcements feed (one request per security, full available history) into the private research store (owner-directed, personal local research).
One request about every 3 s, an honest User-Agent, ordinary redirect following, no cookie replay or browser impersonation, stop on any 401/403/429 or repeated errors, nothing re-fetched once stored. The text is kept for
LOCAL rule-based tagging only; it is never sent to any AI provider (news stays default-deny for AI, docs/requirements-matrix.json). The residual terms-of-use risk of automated collection from nseindia.com is the owner's (docs/RISK_REGISTER.md R-FC-11)."""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path.home() / "Library/Application Support/TrendRadar/private-data/research/nse-announcements"
HIST = Path.home() / "Library/Application Support/TrendRadar/private-data/research/history-max"
URL = "https://www.nseindia.com/api/corporate-announcements?index=equities&from_date=01-01-2007&to_date=31-12-2026&symbol={s}"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
DELAY = 3.0


def main() -> None:
    BASE.mkdir(parents=True, exist_ok=True)
    symbols = sorted(f.name[:-len(".NS.csv.gz")] for f in HIST.glob("*.NS.csv.gz"))
    man_path = BASE / "manifest.ndjson"
    done = {}
    if man_path.exists():
        for line in man_path.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                done[r["symbol"]] = r
    errors, n_new = 0, 0
    with man_path.open("a") as man:
        i = 0
        while i < len(symbols):
            s = symbols[i]
            if s in done:
                i += 1
                continue
            req = urllib.request.Request(URL.format(s=urllib.request.quote(s)), headers={"User-Agent": UA, "Accept": "application/json"})
            rec = {"symbol": s, "fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    raw = r.read()
                data = json.loads(raw)
                if not isinstance(data, list):
                    raise ValueError("not a list")
                (BASE / f"{s}.json.gz").write_bytes(gzip.compress(raw))
                rec.update(status="ok", n=len(data), bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
                errors = 0
            except urllib.error.HTTPError as e:
                if e.code in (401, 403, 429):
                    print("stopping: HTTP", e.code, "at", s, flush=True)
                    return
                errors += 1
                rec = None
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                errors += 1
                rec = None
            if rec is not None:
                man.write(json.dumps(rec) + "\n")
                man.flush()
                done[s] = rec
                n_new += 1
                i += 1
                if n_new % 25 == 0:
                    print(time.strftime("%H:%M:%S"), "fetched", n_new, "up to", s, flush=True)
            elif errors >= 5:
                print("stopping after repeated errors at", s, flush=True)
                return
            else:
                time.sleep(15)
                continue
            time.sleep(DELAY)
    print("done", n_new, "new securities", flush=True)


if __name__ == "__main__":
    main()
