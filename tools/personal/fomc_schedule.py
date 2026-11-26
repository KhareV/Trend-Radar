#!/usr/bin/env python3
"""Fetches the Federal Reserve's FOMC meeting pages (one paced request per page, honest User-Agent) and extracts the SCHEDULED meeting dates 2007-2027 into private-data/research/news/fomc-schedule.json with provenance.
Historical pages (fomchistorical<year>.htm) list each scheduled meeting as '<Month> <d>[-<d>] Meeting'; emergency conference calls are NOT labelled 'Meeting' and are deliberately excluded (using them would put hindsight into crash
periods). The calendars page covers 2021-2027 including FUTURE scheduled meetings. A meeting's statement is released after the last day's session (about 14:00 US Eastern); the effect on Indian sessions is computed in
backend/app/forecast/newsfeat.py. This file proves nothing about forecasting value; it is a source adapter for a registered pilot."""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.forecast import newsfeat as NF      # noqa: E402

OUT = Path.home() / "Library/Application Support/TrendRadar/private-data/research/news"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
HIST = "https://www.federalreserve.gov/monetarypolicy/fomchistorical{y}.htm"
CAL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    meetings, prov = [], []
    for y in range(2007, 2021):
        url = HIST.format(y=y)
        try:
            html = fetch(url)
        except Exception as e:                                # noqa: BLE001
            prov.append({"url": url, "error": f"{type(e).__name__}: {e}"})
            continue
        found = NF.parse_historical_page(html, y)
        meetings += found
        prov.append({"url": url, "retrieved": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "meetings": len(found)})
        time.sleep(3)
    html = fetch(CAL)
    found = NF.parse_calendar_page(html)
    meetings += found
    prov.append({"url": CAL, "retrieved": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "meetings": len(found)})
    seen, uniq = set(), []
    for m in sorted(meetings, key=lambda m: m["end"]):
        if m["end"] not in seen:
            seen.add(m["end"])
            uniq.append(m)
    (OUT / "fomc-schedule.json").write_text(json.dumps({"schema": "TR_FOMC_SCHEDULE_V1", "scheduled": True, "meetings": uniq, "provenance": prov}, indent=1))
    by_year = {}
    for m in uniq:
        by_year.setdefault(m["end"][:4], 0)
        by_year[m["end"][:4]] += 1
    print(len(uniq), "scheduled meetings", by_year)


if __name__ == "__main__":
    main()
