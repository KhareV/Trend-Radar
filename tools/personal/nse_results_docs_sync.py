#!/usr/bin/env python3
"""Paced, resumable, append-only collection of the AS-FILED financial-result documents behind the quarterly filing list (`nse-results/<SYMBOL>.json.gz`, written by nse_results_listing_sync.py): the XBRL file of every
new-format filing and the HTML detail page of every old-format filing. Raw bytes are stored immutably with their sha256 and retrieval time (`nse-results-docs/<seqNumber>.<ext>.gz` + `manifest.ndjson`); nothing is
interpreted here (see backend/app/forecast/earnings.py).

Pilot scope (documented in docs/forecasting/final-plan/EARNINGS_PILOT.md): for each (symbol, period-end) the CONSOLIDATED filings if any exists, otherwise the standalone ones, ALL versions (a resubmission is kept as a
separate document); phase 1 = new-format XBRL (about 11,000 files, 2018 onward), phase 2 = old-format HTML from 2012 onward (about 8,500 files). `--phase 1|2|all`. Owner decision ADR-FC-01 (residual terms risk accepted
for local derived tables): paced >= 1.5 s, honest User-Agent, no cookies, stop on HTTP 401/403/429 or a non-document response, no workaround. A 404 is recorded as `absent` and never retried; a listing row without a link is
recorded `no_link`."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import http.client
import json
import time
import urllib.error
import urllib.request
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.forecast import integrated_filing as IF          # noqa: E402

RES = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
LISTING = RES / "nse-results"
DOCS = RES / "nse-results-docs"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
DELAY = 1.5


INTEGRATED = RES / "nse-integrated"


def load_listing() -> list[dict]:
    """the older quarterly-results listing (to the December 2024 quarter) plus the integrated-filing lists (March 2025 quarter onward) adapted to the same row shape (ids prefixed `I`)."""
    rows: list[dict] = []
    for f in sorted(LISTING.glob("*.json.gz")):
        rows += json.loads(gzip.decompress(f.read_bytes()))
    for f in sorted(INTEGRATED.glob("*.json.gz")):
        try:
            data = json.loads(gzip.decompress(f.read_bytes()))["data"]
        except (OSError, ValueError, KeyError, EOFError):
            continue
        rows += [m for m in (IF.to_listing_row(r) for r in data) if m]
    return rows


def stamp(r: dict) -> str:
    """sortable 'YYYY-MM-DD HH:MM:SS' from broadCastDate / exchdisstime / filingDate ('' when none)."""
    import datetime as dt
    for key in ("broadCastDate", "exchdisstime", "filingDate"):
        v = r.get(key)
        if not v:
            continue
        for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M"):
            try:
                return dt.datetime.strptime(v, fmt).strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass
    return ""


def pilot_rows(rows: list[dict]) -> list[dict]:
    by: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        by[(r["symbol"], r["toDate"])].append(r)
    out: list[dict] = []
    for v in by.values():
        cons = [r for r in v if r["consolidated"] == "Consolidated"]
        out += cons or v
    return out


def url_of(r: dict) -> str | None:
    u = r["xbrl"] if r["format"] == "New" else (r.get("resultDetailedDataLink") or r.get("xbrl"))
    return u if u and not u.endswith("/-") and u != "-" else None


def collect(phase: str = "all", limit: int = 0, quiet: bool = False, only_symbols: set[str] | None = None) -> dict:
    """fetch every pilot document not yet in the manifest. Returns {"fetched", "stopped" (reason or None), "queue"}."""
    a = argparse.Namespace(phase=phase, limit=limit)
    DOCS.mkdir(parents=True, exist_ok=True)
    man = DOCS / "manifest.ndjson"
    done = {json.loads(l)["seq"] for l in man.read_text().splitlines() if l.strip()} if man.exists() else set()
    rows = pilot_rows(load_listing())
    seen: set[str] = set()
    queue = []
    for r in sorted(rows, key=lambda r: (stamp(r), r["seqNumber"])):
        s = stamp(r)
        phase = 1 if r["format"] == "New" else 2
        if phase == 2 and s < "2012-01-01":
            continue
        if a.phase != "all" and str(phase) != a.phase:
            continue
        if r["seqNumber"] in done or r["seqNumber"] in seen or (only_symbols and r["symbol"] not in only_symbols):
            continue
        seen.add(r["seqNumber"])
        queue.append((phase, s, r))
    queue.sort(key=lambda x: (x[0], x[1]))
    if not quiet:
        print(time.strftime("%H:%M:%S"), "queue", len(queue), "already done", len(done), flush=True)
    n = errors = 0
    stopped = None
    with man.open("a") as mf:
        i = 0
        while i < len(queue):
            _, s, r = queue[i]
            u = url_of(r)
            rec = {"seq": r["seqNumber"], "symbol": r["symbol"], "format": r["format"], "consolidated": r["consolidated"], "to_date": r["toDate"], "stamp": s, "url": u}
            if u is None:
                rec.update(status="no_link")
            else:
                try:
                    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=60) as resp:
                        raw = resp.read()
                        ctype = resp.headers.get("Content-Type", "")
                    head = raw[:300].lower()
                    if not raw.strip():                                    # HTTP 200 with no content: the filing page is empty (not a refusal): recorded, nothing stored, no figures
                        rec.update(status="empty", http=200, bytes=len(raw), fetched_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                    elif not (b"<?xml" in head or b"<html" in head or b"<!doctype" in head or b"<xbrli" in head):
                        print("stopping: response is not a document (possible block page) at", r["symbol"], r["seqNumber"], flush=True)
                        return {"fetched": n, "stopped": "NOT_A_DOCUMENT", "queue": len(queue)}
                    else:
                        ext = "xml" if r["format"] == "New" else "html"
                        (DOCS / f"{r['seqNumber']}.{ext}.gz").write_bytes(gzip.compress(raw))
                        rec.update(status="ok", bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(), content_type=ctype, fetched_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                except urllib.error.HTTPError as e:
                    if e.code in (401, 403, 429):
                        print("stopping: HTTP", e.code, "at", r["symbol"], r["seqNumber"], flush=True)
                        return {"fetched": n, "stopped": f"HTTP_{e.code}", "queue": len(queue)}
                    if e.code == 404:
                        rec.update(status="absent", http=404, fetched_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                    else:
                        errors += 1
                        print(time.strftime("%H:%M:%S"), "HTTP", e.code, "at", r["symbol"], r["seqNumber"], flush=True)
                        if errors >= 5:
                            print("stopping after repeated errors", flush=True)
                            return {"fetched": n, "stopped": "REPEATED_ERRORS", "queue": len(queue)}
                        time.sleep(10)
                        continue
                except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:
                    errors += 1
                    print(time.strftime("%H:%M:%S"), "transient", type(e).__name__, str(e)[:80], "at", r["symbol"], r["seqNumber"], flush=True)
                    if errors >= 5:
                        print("stopping after repeated errors", flush=True)
                        return {"fetched": n, "stopped": "REPEATED_ERRORS", "queue": len(queue)}
                    time.sleep(10)
                    continue
            errors = 0
            mf.write(json.dumps(rec) + "\n")
            mf.flush()
            n += 1
            i += 1
            if n % 100 == 0 and not quiet:
                print(time.strftime("%H:%M:%S"), "fetched", n, "of", len(queue), "last", r["symbol"], s, flush=True)
            if a.limit and n >= a.limit:
                break
            if u is not None:
                time.sleep(DELAY)
    if not quiet:
        print("done", n, flush=True)
    return {"fetched": n, "stopped": stopped, "queue": len(queue)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="all", choices=("1", "2", "all"))
    ap.add_argument("--limit", type=int, default=0, help="stop after this many NEW fetches (0 = no limit)")
    ap.add_argument("--symbols", help="comma-separated securities only")
    a = ap.parse_args()
    collect(a.phase, a.limit, only_symbols=set(a.symbols.split(",")) if a.symbols else None)


if __name__ == "__main__":
    main()
