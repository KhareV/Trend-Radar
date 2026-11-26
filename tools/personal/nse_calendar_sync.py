#!/usr/bin/env python3
"""Fetches the NSE trading-holiday master (ONE request, honest User-Agent), keeps the raw response (gzip, sha256, retrieval time) and writes the capital-market holidays to private-data/research/nse-holidays.json for
backend/app/forecast/tradingcal.py. Idempotent (unchanged response only refreshes `last_checked_utc`); a failed or empty fetch leaves the previous file untouched and is reported; never a calendar without holidays.
The master covers the current calendar year; the covered years are recorded so that a date outside them is reported as not covered. Local files only."""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.forecast import tradingcal as TC          # noqa: E402

URL = "https://www.nseindia.com/api/holiday-master?type=trading"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"


def parse(raw: bytes) -> list[dict]:
    d = json.loads(raw)
    rows = []
    for r in d["CM"]:
        rows.append({"date": dt.datetime.strptime(r["tradingDate"], "%d-%b-%Y").date().isoformat(), "description": str(r.get("description") or "")[:120]})
    return sorted(rows, key=lambda r: r["date"])


def run(raw: bytes | None = None, now: dt.datetime | None = None, path: Path | None = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    path = path or TC.default_path()
    if raw is None:
        try:
            with urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": UA, "Accept": "application/json"}), timeout=60) as r:
                raw = r.read()
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            return {"status": "FAILED", "error": f"{type(e).__name__}: {e}"}
    try:
        rows = parse(raw)
    except (ValueError, KeyError, TypeError) as e:
        return {"status": "FAILED", "error": f"unreadable response: {type(e).__name__}"}
    if not rows:
        return {"status": "FAILED", "error": "no capital-market holidays in the response: not written (a calendar without holidays would hide every closure)"}
    sha = hashlib.sha256(raw).hexdigest()
    prev = None
    try:
        prev = json.loads(path.read_text())
    except (OSError, ValueError):
        pass
    if prev and prev.get("raw_sha256") == sha:
        prev["last_checked_utc"] = now.isoformat(timespec="seconds")
        path.write_text(json.dumps(prev, indent=1))
        return {"status": "UNCHANGED", "holidays": len(prev["cm_holidays"])}
    path.parent.mkdir(parents=True, exist_ok=True)
    rawf = path.parent / f"nse-holidays-{sha[:12]}.json.gz"
    if not rawf.exists():
        rawf.write_bytes(gzip.compress(raw))
    years = sorted({int(r["date"][:4]) for r in rows})
    # The master lists only the CURRENT year: when it switches (for example to 2027), the years it no longer lists are KEPT from the previous file, so a
    # window that spans the year end, and every earlier counted week, still has its official holidays. A year the response does list is replaced whole.
    kept_years, kept = [], []
    if prev and prev.get("schema") == "TR_NSE_CALENDAR_V1":
        kept_years = sorted(y for y in (prev.get("years_covered") or []) if y not in years)
        kept = [r for r in prev.get("cm_holidays") or [] if int(r["date"][:4]) in kept_years]
    doc = {"schema": "TR_NSE_CALENDAR_V1", "source": URL, "segment": "CM", "raw_file": rawf.name, "raw_sha256": sha, "fetched_utc": now.isoformat(timespec="seconds"), "last_checked_utc": now.isoformat(timespec="seconds"),
           "years_covered": sorted(set(years) | set(kept_years)), "cm_holidays": sorted(kept + rows, key=lambda r: r["date"]),
           "years_from_this_response": years, "years_kept_from_earlier_responses": kept_years, "earlier_raw_files": sorted(set((prev or {}).get("earlier_raw_files", []) + ([prev["raw_file"]] if kept_years and prev.get("raw_file") else []))),
           "note": "special weekend sessions are not listed by the master; the weekly origin is the last REGULAR (Monday-Friday) session of an ISO week"}
    path.write_text(json.dumps(doc, indent=1))
    out = {"status": "OK", "holidays": len(doc["cm_holidays"]), "years": doc["years_covered"]}
    return {**out, "years_from_this_response": years, "years_kept": kept_years} if kept_years else out


if __name__ == "__main__":
    out = run()
    print(json.dumps(out))
    raise SystemExit(0 if out["status"] != "FAILED" else 1)
