#!/usr/bin/env python3
"""Paced collection of the exchange's India VIX end-of-day history (`https://www.nseindia.in/api/historicalOR/vixhistory?from=DD-MM-YYYY&to=DD-MM-YYYY`), one request per calendar year, >= 3.2 s apart, honest User-Agent, no cookies, stop on any HTTP refusal or non-JSON body, no workarounds.
India VIX is the exchange's own market-implied volatility of the Nifty 50 for the next 30 calendar days, computed from option prices and published with the close: a DATED MARKET EXPECTATION, not an announcement. Output: private-data/research/vix/india-vix.json.gz (raw rows per year + sha256 + retrieval time)."""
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
URL = "https://www.nseindia.in/api/historicalOR/vixhistory?from={a}&to={b}"
OUT = BASE / "vix" / "india-vix.json.gz"
DELAY = 3.2


CAP = 70                      # the endpoint returns at most 70 rows per request: any window that returns 70 is split in two and refetched, so no window is silently truncated


def get(a: dt.date, b: dt.date, first: bool):
    url = URL.format(a=a.strftime("%d-%m-%Y"), b=b.strftime("%d-%m-%Y"))
    if not first:
        time.sleep(DELAY)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"}), timeout=90) as r:
                raw = r.read()
            break
        except urllib.error.HTTPError as e:
            raise SystemExit(f"STOP: {a} HTTP {e.code}")
        except OSError as e:
            if attempt == 3:
                raise SystemExit(f"STOP: {a} {type(e).__name__} after 3 retries")
            time.sleep(25)
    try:
        d = json.loads(raw)
    except ValueError:
        raise SystemExit(f"STOP: {a} non-JSON body")
    return url, raw, (d.get("data", d) if isinstance(d, dict) else d)


def window(a: dt.date, b: dt.date, out: list, first: list) -> None:
    url, raw, rows = get(a, b, first[0])
    first[0] = False
    if len(rows) >= CAP and (b - a).days > 1:
        mid = a + (b - a) / 2
        window(a, mid, out, first)
        window(mid + dt.timedelta(days=1), b, out, first)
        return
    out.append({"url": url, "sha256": hashlib.sha256(raw).hexdigest(), "rows": rows})
    print(a, b, len(rows), flush=True)


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    today = dt.date.today()
    parts: list[dict] = []
    first = [True]
    for y in range(2010, today.year + 1):
        for q in range(4):
            a = dt.date(y, 3 * q + 1, 1)
            if a > today:
                break
            b = (dt.date(y + (q == 3), (3 * q + 4 - 1) % 12 + 1, 1) - dt.timedelta(days=1)) if True else None
            window(a, min(b, today), parts, first)
    rows = sorted({r["EOD_TIMESTAMP"]: r for p in parts for r in p["rows"]}.values(), key=lambda r: dt.datetime.strptime(r["EOD_TIMESTAMP"], "%d-%b-%Y"))
    doc = {"schema": "TR_INDIA_VIX_V1", "retrieved_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "user_agent": UA, "cap_rows_per_request": CAP, "requests": parts}
    tmp = OUT.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as fh:
        json.dump(doc, fh)
    tmp.replace(OUT)
    print("saved", OUT, len(rows), "distinct sessions", rows[0]["EOD_TIMESTAMP"], rows[-1]["EOD_TIMESTAMP"], "requests", len(parts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
