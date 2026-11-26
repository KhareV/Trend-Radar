#!/usr/bin/env python3
"""INCREMENTAL refresh of the as-filed earnings inputs inside `./trendradar refresh` (docs/forecasting/final-plan/EARNINGS_PILOT.md). The market-wide results query by date is not usable (HTTP 200 with an empty list), so
the trigger is the announcements store that the previous step has just brought up to date: every security with a results-type announcement since the watermark (minus a 3-day overlap) has its quarterly filing list
re-fetched (one request each, >= 3 s apart, honest User-Agent, stop on 401/403/429 or a non-JSON page); the previous list is kept under nse-results/_versions; new filings' documents are then fetched by
nse_results_docs_sync.collect (>= 1.5 s apart) and the parsed records and coverage report are rebuilt (earn_build.build). The watermark moves only after a complete pass. Local derived tables only (ADR-FC-01)."""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import announce as AN                # noqa: E402
from app.forecast import announce_store as AS          # noqa: E402
import earn_build                                       # noqa: E402
import nse_results_docs_sync as DS                      # noqa: E402

RES = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
LISTING = RES / "nse-results"
STATE = RES / "earnings" / "incremental-state.json"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
URL = "https://www.nseindia.com/api/corporates-financial-results?index=equities&period=Quarterly&symbol={s}"
PACE = 3.0
OVERLAP_DAYS = 3


def flagged_symbols(store_dir: Path, since: dt.date) -> set[str]:
    out: set[str] = set()
    for rec, _ in AS.Store(store_dir).iter_current():
        ts, _q = AN.known_time_quality(rec)
        if ts is None or ts.date() < since:
            continue
        if "RESULTS" in AN.tag(rec.get("desc"), rec.get("attchmntText")):
            out.add(rec.get("symbol"))
    out.discard(None)
    return out


def fetch_listing(symbol: str) -> list[dict]:
    req = urllib.request.Request(URL.format(s=urllib.parse.quote(symbol)), headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429):
            raise AS.Blocked(f"HTTP {e.code}") from e
        raise
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise AS.Blocked("non-JSON response (possible block page)") from e
    if not isinstance(data, list):
        raise AS.SchemaChanged("response is not a list")
    return data


def run(today: dt.date | None = None, store_dir: Path = RES / "nse-announcements") -> dict:
    today = today or dt.date.today()
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    if "watermark" in state:
        wm = dt.date.fromisoformat(state["watermark"])
    else:                                                       # first run: the filing lists were collected up to the latest manifest entry
        man = LISTING / "manifest.ndjson"
        times = [json.loads(l)["fetched_utc"][:10] for l in man.read_text().splitlines() if l.strip()] if man.exists() else []
        wm = dt.date.fromisoformat(max(times)) if times else today - dt.timedelta(days=45)
    syms = sorted(flagged_symbols(store_dir, wm - dt.timedelta(days=OVERLAP_DAYS)))
    known = {r["seqNumber"] for f in LISTING.glob("*.json.gz") for r in json.loads(gzip.decompress(f.read_bytes()))}
    new_filings, last = 0, 0.0
    (LISTING / "_versions").mkdir(exist_ok=True)
    for s in syms:
        wait = PACE - (time.monotonic() - last)
        if last and wait > 0:
            time.sleep(wait)
        last = time.monotonic()
        data = fetch_listing(s)
        fresh = [r for r in data if r.get("seqNumber") not in known]
        new_filings += len(fresh)
        if fresh:
            fn = LISTING / f"{s}.json.gz"
            if fn.exists():
                (LISTING / "_versions" / f"{s}.{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json.gz").write_bytes(fn.read_bytes())
            raw = json.dumps(data).encode()
            fn.write_bytes(gzip.compress(raw))
            known |= {r["seqNumber"] for r in fresh}
            with (LISTING / "manifest.ndjson").open("a") as mf:
                mf.write(json.dumps({"symbol": s, "fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "n": len(data), "sha256": hashlib.sha256(raw).hexdigest(), "incremental": True}) + "\n")
    import nse_integrated_sync as NI                              # the integrated-filing lists (March 2025 quarter onward): only securities still missing the latest open quarter are polled
    ir = NI.refresh(today)
    rv = NI.revisit(today) if not ir["stopped"] else {"stopped": None, "new_rows": 0, "polled": 0}      # the bounded revision pass: complete issuers can still receive a later revision
    stopped = ir["stopped"] or rv["stopped"]
    docs = DS.collect("all", 0, quiet=True) if not stopped else {"fetched": 0, "stopped": f"integrated lists: {stopped}"}
    cov = earn_build.build()
    STATE.parent.mkdir(parents=True, exist_ok=True)
    if docs["stopped"] is None:                                 # the watermark moves only after a complete pass
        STATE.write_text(json.dumps({"watermark": today.isoformat(), "updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
    return {"symbols_checked": len(syms), "new_filings": new_filings, "docs_fetched": docs["fetched"], "stopped": docs["stopped"], "records_parsed": sum(v.get("parsed", 0) for v in cov["by_year_format"].values()),
            "watermark": today.isoformat() if docs["stopped"] is None else wm.isoformat(), "parser": cov["parser"], "revisit_polled": rv.get("polled", 0), "revision_rows_found": rv.get("new_rows", 0)}


if __name__ == "__main__":
    try:
        print(json.dumps(run(), indent=1))
    except (AS.Blocked, AS.SchemaChanged, urllib.error.URLError, RuntimeError) as e:
        print(f"STOPPED: {type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(3)
