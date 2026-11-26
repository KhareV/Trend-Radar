#!/usr/bin/env python3
"""Serial, paced, resumable download of the NSE 'Security-wise Delivery Position' (MTO) daily files from the public NSE archive into the private research store (owner-directed, personal local research).
At most three workers on disjoint date ranges, each one request about every 1.2 s, an honest User-Agent, stop on repeated errors or any 403/429, nothing re-fetched once stored. A 404 on a weekday is recorded as 'absent' (exchange holiday or unpublished).
The residual terms-of-use risk of automated collection from nseindia.com is the owner's (docs/RISK_REGISTER.md R-FC-11)."""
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

BASE = Path.home() / "Library/Application Support/TrendRadar/private-data/research/nse-mto"
URL = "https://nsearchives.nseindia.com/archives/equities/mto/MTO_{d}.DAT"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
DELAY = 1.2


def main(start: str, end: str) -> None:
    BASE.mkdir(parents=True, exist_ok=True)
    man_path = BASE / f"manifest-{start}.ndjson"          # one manifest per worker range (a few workers may run on disjoint date ranges); all manifests are read for resume
    done = {}
    for fn in sorted(BASE.glob("manifest*.ndjson")):
        for line in fn.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                done[r["date"]] = r
    d, last = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    errors = 0
    n_new = 0
    with man_path.open("a") as man:
        while d <= last:
            if d.weekday() < 5 and d.isoformat() not in done:
                req = urllib.request.Request(URL.format(d=d.strftime("%d%m%Y")), headers={"User-Agent": UA})
                rec = {"date": d.isoformat()}
                try:
                    with urllib.request.urlopen(req, timeout=40) as r:
                        raw = r.read()
                    (BASE / f"{d.isoformat()}.dat.gz").write_bytes(gzip.compress(raw))
                    rec.update(status="ok", bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(), retrieved_utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))      # receipt clock (releasetiming.py); never inferred from the file name
                    errors = 0
                except urllib.error.HTTPError as e:
                    if e.code == 404 and (dt.date.today() - d).days < 4:
                        errors = 0                          # very recent: probably not published yet, so it is NOT recorded as absent and a later run retries it
                        rec = None
                        d += dt.timedelta(days=1)
                        continue
                    if e.code == 404:
                        rec.update(status="absent")
                        errors = 0
                    elif e.code in (403, 429):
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
                    continue                       # retry the same date
                time.sleep(DELAY)
            d += dt.timedelta(days=1)
    print("done", n_new, "new files", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
