#!/usr/bin/env python3
"""Paced, resumable download of the NSE daily CM bhavcopy archive (unadjusted OHLC, volume, traded value for EVERY listed security including later-delisted names) into the private research store, to rebuild a
survivorship-free point-in-time universe (docs/forecasting/final-plan, work item 5). Owner decision ADR-FC-01 (20 Nov 2026): accepted residual terms risk, local derived tables only, nothing redistributed.
Conduct: at most two workers on disjoint date ranges, each one request about every 1.2 s, honest User-Agent, no cookie replay or impersonation, stop on 401/403/429, nothing re-fetched once stored; a 404 on a weekday
older than 4 days is recorded as 'absent' (exchange holiday), a recent 404 is retried by a later run.
URL patterns (from research_notes/Indian equity forecasting evidence/survivorship_free_data.md, probed 20 Nov 2026): before 8 Jul 2024
  https://nsearchives.nseindia.com/content/historical/EQUITIES/YYYY/MON/cmDDMONYYYYbhav.csv.zip ; from 8 Jul 2024 (UDiFF)
  https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path.home() / "Library/Application Support/TrendRadar/private-data/research/nse-bhavcopy"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
DELAY = 1.2
UDIFF_FROM = dt.date(2024, 7, 8)
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


def url_for(d: dt.date) -> str:
    if d >= UDIFF_FROM:
        return f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
    return f"https://nsearchives.nseindia.com/content/historical/EQUITIES/{d.year}/{MON[d.month - 1]}/cm{d.day:02d}{MON[d.month - 1]}{d.year}bhav.csv.zip"


def main(start: str, end: str) -> None:
    BASE.mkdir(parents=True, exist_ok=True)
    man_path = BASE / f"manifest-{start}.ndjson"
    done = {}
    for fn in sorted(BASE.glob("manifest*.ndjson")):
        for line in fn.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                done[r["date"]] = r
    d, last = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    errors, n_new = 0, 0
    with man_path.open("a") as man:
        while d <= last:
            if d.weekday() < 5 and d.isoformat() not in done:
                req = urllib.request.Request(url_for(d), headers={"User-Agent": UA})
                rec = {"date": d.isoformat()}
                try:
                    with urllib.request.urlopen(req, timeout=40) as r:
                        raw = r.read()
                    if not raw.startswith(b"PK"):
                        print("stopping: not a zip (possible block page) at", d, flush=True)
                        return
                    (BASE / f"{d.isoformat()}.zip").write_bytes(raw)
                    rec.update(status="ok", bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(), url=url_for(d))
                    errors = 0
                except urllib.error.HTTPError as e:
                    if e.code == 404 and (dt.date.today() - d).days < 4:
                        d += dt.timedelta(days=1)
                        continue                                  # very recent: probably not published yet; a later run retries it
                    if e.code == 404:
                        rec.update(status="absent")
                        errors = 0
                    elif e.code in (401, 403, 429):
                        print("stopping: HTTP", e.code, "at", d, flush=True)
                        return
                    else:
                        errors += 1
                        rec = None
                except (urllib.error.URLError, TimeoutError, OSError):
                    errors += 1
                    rec = None
                if rec is not None:
                    man.write(json.dumps(rec) + "\n")
                    man.flush()
                    n_new += 1
                    if n_new % 100 == 0:
                        print(time.strftime("%H:%M:%S"), "fetched", n_new, "up to", d, flush=True)
                elif errors >= 5:
                    print("stopping after repeated errors at", d, flush=True)
                    return
                else:
                    time.sleep(10)
                    continue                                       # retry the same date
                time.sleep(DELAY)
            d += dt.timedelta(days=1)
    print("done", n_new, "new files", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
