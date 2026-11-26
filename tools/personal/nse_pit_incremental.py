#!/usr/bin/env python3
"""Incremental update of the exchange insider-trading disclosures (news/nse-pit), complementing the one-shot backfill nse_pit_sync.py (which skips
symbols that already have a file). For each held symbol: request [last fetch - 7 days, today] from the same public endpoint, merge records not already
held (unique key: exchange disclosure id did, pid, broadcast date), rewrite the symbol file, append a manifest line with mode=incremental.
Same conduct as the backfill: >= 3.2 s apart, honest User-Agent, no cookies, stop on HTTP 401/403/429 or a non-JSON body."""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import sys
import time
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
import nse_pit_sync as P  # noqa: E402


def main() -> int:
    man = {}
    for line in (P.DIR / "manifest.ndjson").read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            man[r["symbol"]] = max(man.get(r["symbol"], ""), r["fetched_utc"])
    today = dt.date.today()
    added, n_req, changed = 0, 0, 0
    for s in sorted(man):
        fn = P.DIR / f"{s}.json.gz"
        if not fn.exists():
            continue
        a = dt.date.fromisoformat(man[s][:10]) - dt.timedelta(days=7)
        if n_req:
            time.sleep(P.DELAY)
        n_req += 1
        for attempt in range(4):
            try:
                raw, rows = P.fetch(s, a, today)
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
                time.sleep(25)
        held = json.loads(gzip.decompress(fn.read_bytes()))
        keys = {(r.get("did"), r.get("pid"), r.get("date")) for r in held}
        new = [r for r in rows if (r.get("did"), r.get("pid"), r.get("date")) not in keys]
        if new:
            held.extend(new)
            blob = json.dumps(held).encode()
            fn.write_bytes(gzip.compress(blob))
            added += len(new)
            changed += 1
        else:
            blob = json.dumps(held).encode()
        with (P.DIR / "manifest.ndjson").open("a") as mf:
            mf.write(json.dumps({"symbol": s, "fetched_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "n": len(held), "requests": 1,
                                 "sha256": hashlib.sha256(blob).hexdigest(), "mode": "incremental", "window": [a.isoformat(), today.isoformat()], "new": len(new),
                                 "raw_sha256": hashlib.sha256(raw).hexdigest()}) + "\n")
        if n_req % 50 == 0:
            print(f"{time.strftime('%H:%M:%S')} {n_req} requests, {added} new records so far", flush=True)
    print(json.dumps({"requests": n_req, "symbols_with_new_records": changed, "new_records": added}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
