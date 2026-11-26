#!/usr/bin/env python3
"""INCREMENTAL sync of the public NSE corporate-announcements feed into the append-only store (backend/app/forecast/announce_store.py). One market-wide request per <=3-day chunk from (watermark - 3 days) to today
(the feed returns every company for a date range), honest User-Agent, ordinary redirect following, no cookie replay or browser impersonation, >= 3 s between requests, stop on 401/403/429 or a non-JSON (block) page.
Called by tools/personal/refresh_all.py as part of `./trendradar refresh`; can be run alone. The text is kept for local deterministic tagging only and is never sent to any AI provider (R-FC-13)."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.forecast import announce_store as AS      # noqa: E402

RESEARCH = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
STORE = RESEARCH / "nse-announcements"
HIST = RESEARCH / "history-max"
URL = "https://www.nseindia.com/api/corporate-announcements?index=equities&from_date={a}&to_date={b}"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
PACE = 3.0


def fetch(a: dt.date, b: dt.date) -> list[dict]:
    req = urllib.request.Request(URL.format(a=a.strftime("%d-%m-%Y"), b=b.strftime("%d-%m-%Y")), headers={"User-Agent": UA, "Accept": "application/json"})
    for attempt, wait in enumerate((10, 30, None)):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                raw = r.read()
            try:
                data = json.loads(raw)
            except ValueError as e:
                raise AS.Blocked("non-JSON response (possible block page)") from e
            if not isinstance(data, list):
                raise AS.SchemaChanged("response is not a list")
            return data
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                raise AS.Blocked(f"HTTP {e.code}") from e
            err: Exception = e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            err = e
        if wait is None:
            raise RuntimeError(f"feed unreachable after retries: {type(err).__name__}")
        time.sleep(wait)
    raise RuntimeError("unreachable")


def run(today: dt.date | None = None, store_dir: Path = STORE) -> dict:
    store = AS.Store(store_dir)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    notes = {}
    if store.count() == 0 and any(store_dir.glob("*.json.gz")):
        notes["legacy_import"] = AS.import_legacy(store, store_dir)
    today = today or dt.date.today()
    last = {"t": 0.0}

    def pace() -> None:
        wait = PACE - (time.monotonic() - last["t"])
        if wait > 0 and last["t"]:
            time.sleep(wait)
        last["t"] = time.monotonic()

    stats = AS.sync(store, today, fetch, now, pace=pace, first_start=today - dt.timedelta(days=45))
    syms = {p.name[: -len(".NS.csv.gz")] for p in HIST.glob("*.NS.csv.gz")}
    cov = len(store.symbols_since(today - dt.timedelta(days=90)) & syms) / len(syms) if syms else None
    last_ev = store.last_event_date()
    return {**stats, **notes, "store_records": store.count(), "coverage_90d": cov, "last_event_date": last_ev.isoformat() if last_ev else None}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--today", type=dt.date.fromisoformat, default=None)
    a = ap.parse_args()
    try:
        print(json.dumps(run(a.today), indent=1))
    except (AS.Blocked, AS.SchemaChanged, RuntimeError) as e:
        print(f"STOPPED: {type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(3)
