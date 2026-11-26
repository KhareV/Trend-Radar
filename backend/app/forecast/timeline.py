"""The five different moments of a forecast, kept apart (they are routinely confused): the ORIGIN (close of the origin session, 15:30 IST), the DATA CUTOFF (when the price store and the filing documents were last fetched),
the CANDIDATE FREEZE (when the candidate was registered, and any later registered change of its pipeline), the ACTUAL ISSUANCE (written_utc of the record) and the FIRST EXECUTABLE ENTRY (open of the next regular session,
09:15 IST, from the exchange calendar; the plain weekday rule is used, and said so, when no calendar covers the date). A record stores the first four facts it can know at issuance; the issuance time is its own
`written_utc`. Pure helpers: nothing here reads the clock."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from . import tradingcal as TC

IST = ZoneInfo("Asia/Kolkata")
CLOSE = dt.time(15, 30)


def build(origin_date: str, cal: TC.Calendar | None, data_cutoff: dict | None = None, candidate_frozen_utc: str | None = None, pipeline_amendments: list[dict] | None = None) -> dict:
    d = dt.date.fromisoformat(origin_date)
    c = cal or TC.WEEKDAY_ONLY
    opened = c.open_after(d)
    return {"origin_close_ist": dt.datetime.combine(d, CLOSE, tzinfo=IST).isoformat(timespec="minutes"), "first_entry_open_ist": opened.isoformat(timespec="minutes"),
            "first_entry_open_basis": "exchange calendar" if c.covers(opened.date()) else "weekday rule (no calendar covers this date: a holiday could only make it later)",
            "data_cutoff_utc": data_cutoff or {}, "candidate_frozen_utc": candidate_frozen_utc, "pipeline_amendments_utc": pipeline_amendments or []}


def issuance_view(timeline: dict | None, origin_date: str, written_utc: str, cal: TC.Calendar | None) -> dict:
    """what to show for one record: the recorded timeline when it has one, otherwise the derivable moments with the missing ones named."""
    base = dict(timeline) if timeline else build(origin_date, cal)
    w = dt.datetime.fromisoformat(written_utc)
    opened = dt.datetime.fromisoformat(base["first_entry_open_ist"])
    base["issued_ist"] = w.astimezone(IST).isoformat(timespec="minutes")
    base["issued_hours_before_entry"] = round((opened - w).total_seconds() / 3600, 1)
    base["recorded_in_record"] = bool(timeline)
    base["not_recorded"] = [] if timeline else ["data_cutoff_utc", "candidate_frozen_utc"]
    return base


def latest_fetch(manifest: Path, key: str = "fetched_utc") -> str | None:
    """the latest retrieval time found in a newline-delimited manifest (None when missing or unreadable)."""
    best = None
    try:
        for line in Path(manifest).read_text().splitlines():
            if not line.strip():
                continue
            v = json.loads(line).get(key)
            if v and (best is None or v > best):
                best = v
    except (OSError, ValueError):
        return None
    return best


def registered_utc(path: Path) -> str | None:
    try:
        return json.loads(Path(path).read_text()).get("registered_utc")
    except (OSError, ValueError):
        return None
