#!/usr/bin/env python3
"""Fetch NSE historical bulk and block deals month by month (public endpoint api/historicalOR/bulk-block-short-deals); honest UA, 2 s pacing,
stop on 401/403/429; raw JSON per month with sha256 manifest under private-data/research/nse-deals/."""
import datetime as dt, hashlib, json, sys, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
sys.path.insert(0, str(Path(__file__).resolve().parent)); import trhome
OUT = trhome.research() / "nse-deals"; UA = "TrendRadar-personal-research/1.0 (local, single-user)"
man_p = OUT / "manifest.json"; man = json.loads(man_p.read_text()) if man_p.exists() else {}
d = dt.date(2018, 11, 1)
while d <= dt.date(2026, 11, 1):
    nxt = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    for kind in ("bulk_deals", "block_deals"):
        key = f"{kind}-{d:%Y-%m}"
        if man.get(key, {}).get("state") == "ok":
            continue
        url = f"https://www.nseindia.com/api/historicalOR/bulk-block-short-deals?optionType={kind}&from={d:%d-%m-%Y}&to={(nxt - dt.timedelta(days=1)):%d-%m-%Y}"
        try:
            with urlopen(Request(url, headers={"User-Agent": UA, "Accept": "application/json"}), timeout=60) as r:
                raw = r.read()
            json.loads(raw)
            (OUT / f"{key}.json").write_bytes(raw)
            man[key] = {"state": "ok", "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
        except HTTPError as e:
            man[key] = {"state": str(e.code)}
            if e.code in (401, 403, 429):
                man_p.write_text(json.dumps(man, indent=1)); raise SystemExit(f"stopping {e.code}")
        except Exception as e:  # noqa: BLE001
            man[key] = {"state": type(e).__name__}
        man_p.write_text(json.dumps(man, indent=1)); time.sleep(2)
    d = nxt
from collections import Counter; print(Counter(v["state"] for v in man.values()))
