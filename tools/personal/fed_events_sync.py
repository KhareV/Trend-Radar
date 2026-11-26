#!/usr/bin/env python3
"""Fetches the Federal Reserve's official table of federal-funds target-rate changes (ONE request, honest User-Agent), keeps the raw page (gzip, sha256, retrieval time, first seen), extracts the events with backend/app/forecast/policyevents.py
(signed change in basis points, new range, announcement date confirmed against the stored scheduled-meeting calendar) and writes private-data/research/news/fed-rate-events.json. Idempotent: an unchanged page only refreshes
`last_checked_utc`; a changed page is kept as a new version (the earlier raw file is never overwritten). Local files only. A failed fetch leaves the previous file untouched and is reported (never a zero-event table)."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.forecast import policyevents as PE      # noqa: E402

OUT = Path.home() / "Library/Application Support/TrendRadar/private-data/research/news"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"


def run(html: str | None = None, now: dt.datetime | None = None, out: Path = OUT) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    out.mkdir(parents=True, exist_ok=True)
    target = out / "fed-rate-events.json"
    if html is None:
        try:
            with urllib.request.urlopen(urllib.request.Request(PE.SOURCE_URL, headers={"User-Agent": UA}), timeout=60) as r:
                html = r.read().decode("utf-8", "replace")
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            return {"status": "FAILED", "error": f"{type(e).__name__}: {e}"}
    rows = PE.parse_openmarket(html)
    if not any(r["change_bp"] is not None for r in rows):
        return {"status": "FAILED", "error": "the page contained no exact rate change: not written (a damaged or changed page never becomes an empty table)"}
    sha = PE.table_sha256(html)
    prev = json.loads(target.read_text()) if target.exists() else None
    if prev and prev.get("raw_sha256") == sha:
        prev["last_checked_utc"] = now.isoformat(timespec="seconds")
        target.write_text(json.dumps(prev, indent=1))
        return {"status": "UNCHANGED", "events": len(prev["events"])}
    raw = out / f"fed-openmarket-{sha[:12]}.html.gz"
    if not raw.exists():
        raw.write_bytes(gzip.compress(html.encode("utf-8")))
    sched_file = out / "fomc-schedule.json"
    sched = {m["end"] for m in json.loads(sched_file.read_text())["meetings"]} if sched_file.exists() else set()
    events = PE.with_announcement(rows, sched)
    doc = {"schema": "TR_FED_RATE_EVENTS_V1", "source": PE.SOURCE_URL, "raw_file": raw.name, "raw_sha256": sha, "first_seen_utc": (prev or {}).get("first_seen_utc", now.isoformat(timespec="seconds")) if prev and prev.get("raw_sha256") == sha else now.isoformat(timespec="seconds"),
           "last_checked_utc": now.isoformat(timespec="seconds"), "previous_version": (prev or {}).get("raw_file"), "schedule_available": bool(sched),
           "release_time": "about 14:00 US Eastern on the announcement date (scheduled meetings); the table lists EFFECTIVE dates", "events": events}
    target.write_text(json.dumps(doc, indent=1))
    return {"status": "OK", "events": sum(1 for e in events if e["change_bp"] is not None), "latest": PE.latest_event(events)["effective_date"]}


def main() -> None:
    print(json.dumps(run()))


if __name__ == "__main__":
    main()
