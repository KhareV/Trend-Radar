"""NSE capital-market trading calendar for session arithmetic (the weekly recording policy, freshness). Source: the exchange's own trading-holiday master (`api/holiday-master?type=trading`, segment CM), stored locally by
tools/personal/nse_calendar_sync.py with its retrieval time and hash. The master lists the CURRENT calendar year only and does not mark special weekend sessions; the price store shows those (for example Saturday
1 Feb 2025), so they are never regular sessions here: a REGULAR session is a Monday-Friday that is not a listed holiday, and the weekly origin is the last REGULAR session of an ISO week. A date outside the covered
years falls back to the plain weekday rule and is reported as not covered (a holiday can then only make the real next open LATER, which is the conservative direction for an issuance deadline)."""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
PUBLISH_AFTER = dt.time(16, 0)          # same as sessions.PUBLISH_AFTER: the session's bars are final
OPEN = dt.time(9, 15)


@dataclass(frozen=True)
class Calendar:
    holidays: frozenset
    years: frozenset

    def covers(self, d: dt.date) -> bool:
        return d.year in self.years

    def regular(self, d: dt.date) -> bool:
        return d.weekday() < 5 and d not in self.holidays

    def last_final_session(self, now: dt.datetime) -> dt.date:
        """the latest regular session whose bars are final (16:00 IST) at `now`."""
        n = now.astimezone(IST)
        d = n.date()
        if not (self.regular(d) and n.time() >= PUBLISH_AFTER):
            d -= dt.timedelta(days=1)
        while not self.regular(d):
            d -= dt.timedelta(days=1)
        return d

    def next_session_after(self, d: dt.date) -> dt.date:
        d += dt.timedelta(days=1)
        while not self.regular(d):
            d += dt.timedelta(days=1)
        return d

    def open_after(self, session: dt.date) -> dt.datetime:
        """the next regular session's open (09:15 IST) after `session`."""
        return dt.datetime.combine(self.next_session_after(session), OPEN, tzinfo=IST)

    def sessions_after(self, d: dt.date, n: int) -> list[dt.date]:
        """the next `n` regular sessions after `d` (session arithmetic shared by the stock page and the confirmation scorer)."""
        out = []
        while len(out) < n:
            d = self.next_session_after(d)
            out.append(d)
        return out

    def planned_window(self, origin: dt.date, horizon: int = 20) -> dict:
        """entry (first session after the origin) and exit (the `horizon`-th session after it) with their basis: EXCHANGE_CALENDAR when every year in the
        window is covered by the stored holiday master, otherwise WEEKDAY_RULE (an estimate: an unlisted holiday can only make the real dates later)."""
        s = self.sessions_after(origin, horizon)
        covered = all(self.covers(x) for x in (origin, *s))
        return {"entry": s[0], "exit": s[-1], "basis": "EXCHANGE_CALENDAR" if covered else "WEEKDAY_RULE",
                "holidays_in_window": sorted(h for h in self.holidays if origin < h <= s[-1] and h.weekday() < 5)}

    def week_origin(self, d: dt.date) -> dt.date | None:
        """the last regular session (Monday-Friday) of the ISO week containing `d`; None if the whole week is closed."""
        monday = d - dt.timedelta(days=d.weekday())
        for k in range(4, -1, -1):
            day = monday + dt.timedelta(days=k)
            if self.regular(day):
                return day
        return None


WEEKDAY_ONLY = Calendar(frozenset(), frozenset())


def from_rows(rows: list[dict]) -> Calendar:
    hol, years = set(), set()
    for r in rows:
        d = dt.date.fromisoformat(r["date"])
        hol.add(d)
        years.add(d.year)
    return Calendar(frozenset(hol), frozenset(years))


def load(path: Path) -> Calendar | None:
    """the stored calendar; None when the file is missing, damaged or of another schema (callers then use the weekday rule and say so)."""
    try:
        d = json.loads(Path(path).read_text())
        if d.get("schema") != "TR_NSE_CALENDAR_V1":
            return None
        cal = from_rows(d["cm_holidays"])
        return Calendar(cal.holidays, frozenset(d.get("years_covered") or cal.years))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def default_path() -> Path:
    import os
    if os.environ.get("TR_NSE_CALENDAR"):
        return Path(os.environ["TR_NSE_CALENDAR"])
    return Path.home() / "Library/Application Support/TrendRadar/private-data/research/nse-holidays.json"


def load_default() -> Calendar | None:
    return load(default_path())
