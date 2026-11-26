"""Scheduled-event features from public calendars (news amendment of 20 Nov 2026, docs/forecasting/final-plan/NEWS_SOURCE_AUDIT_20261120.md). The pilot uses ONE global, structured, origin-known source: the Federal Reserve's
SCHEDULED FOMC meetings. The meeting calendar is published in advance, so proximity to a scheduled statement is information available at the Indian after-close origin; unscheduled meetings are excluded (using them would put
hindsight into crash periods). A global common variable has no cross-sectional variation: it can inform ABSOLUTE return and RISK candidates; for ranking it needs exposure interactions (not built: NOT_RUN).

Clock: the statement is released about 14:00 US Eastern on the last day of the meeting. The first Indian session that can react is the first session whose 09:15 IST open is after the release moment. A feature at origin t
(after the close of session t) counts only scheduled statements whose reacting session lies in the future of the origin or has just passed; nothing about the statement's content is used."""
from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

import numpy as np

IST = ZoneInfo("Asia/Kolkata")
ET = ZoneInfo("America/New_York")
FEATURES = ("fomc_in_window20", "fomc_days_to_next", "fomc_days_since_last")
CAP = 40
_MONTHS = {m: i + 1 for i, m in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"))}


def parse_historical_page(html: str, year: int) -> list[dict]:
    """scheduled meetings of one historical year: '<Month> <d>[-<d>] Meeting' with full or abbreviated (Jan/Feb) months. Entries marked unscheduled or cancelled, and conference calls, are not matched (a hindsight
    emergency date would otherwise leak into crash periods)."""
    out = []
    for m in re.finditer(r"([A-Z][a-z]{2,8})(?:/([A-Z][a-z]{2,8}))?\s+(\d{1,2})(?:-(\d{1,2}))?\*?\s*Meeting", html):
        try:
            end_month = _month(m.group(2) or m.group(1))
            end_day = int(m.group(4)) if m.group(4) else int(m.group(3))
            end = dt.date(year, end_month, end_day)
        except (KeyError, ValueError):
            continue
        out.append({"end": end.isoformat(), "label": m.group(0).strip(), "source": "historical"})
    return out


_ABBR = {k[:3]: v for k, v in _MONTHS.items()}


def _month(name: str) -> int:
    return _MONTHS.get(name) or _ABBR[name[:3]]


def parse_calendar_page(html: str) -> list[dict]:
    """scheduled meetings of the calendars page (about 2021-2027, including FUTURE ones): one row per meeting under its '<year> FOMC Meetings' heading, month cell '<strong>Month</strong>' or 'Jan/Feb', date cell
    '27-28' or '31-1' with an optional '*'. A row whose date cell has extra words ('22 (notation vote)', the Statement on Longer-Run Goals) is NOT a meeting and is excluded."""
    out = []
    for ym in re.finditer(r"(\d{4}) FOMC Meetings(.*?)(?=\d{4} FOMC Meetings|$)", html, re.S):
        y = int(ym.group(1))
        for m in re.finditer(r"fomc-meeting__month[^>]*><strong>([A-Za-z]+)(?:/([A-Za-z]+))?</strong></div>\s*<div class=\"[^\"]*fomc-meeting__date[^\"]*\">(\d{1,2})(?:-(\d{1,2}))?\*?\s*</div>", ym.group(2)):
            try:
                end_month = _month(m.group(2) or m.group(1))
                end_day = int(m.group(4)) if m.group(4) else int(m.group(3))
                out.append({"end": dt.date(y, end_month, end_day).isoformat(), "label": f"{y} {m.group(1)} {m.group(3)}", "source": "calendar_text"})
            except (KeyError, ValueError):
                continue
    return out


def reacting_session(end_date: str, dates: tuple[str, ...]) -> int | None:
    """index of the first Indian session whose 09:15 IST open is after the statement (14:00 US Eastern on the meeting's last day); None if beyond the calendar."""
    d = dt.date.fromisoformat(end_date)
    release = dt.datetime(d.year, d.month, d.day, 14, 0, tzinfo=ET).astimezone(IST)
    import bisect
    i = bisect.bisect_left(dates, release.date().isoformat())
    while i < len(dates):
        open_ = dt.datetime.fromisoformat(dates[i]).replace(hour=9, minute=15, tzinfo=IST)
        if open_ > release:
            return i
        i += 1
    return None


def features(meetings: list[dict], dates: tuple[str, ...], horizon: int = 20) -> dict[str, np.ndarray]:
    """per session t (origin after the close): whether a scheduled statement reacts within sessions t+1..t+horizon, sessions to the next reacting session (capped) and since the last one at or before t (capped). Only
    entries marked scheduled are used."""
    react = sorted(s for s in (reacting_session(m["end"], dates) for m in meetings if m.get("scheduled", True)) if s is not None)
    D = len(dates)
    inw, nxt, prv = np.zeros(D), np.full(D, float(CAP)), np.full(D, float(CAP))
    r = np.array(react, dtype=int)
    for t in range(D):
        if r.size:
            ahead = r[r > t]
            if ahead.size:
                nxt[t] = min(CAP, ahead[0] - t)
                inw[t] = 1.0 if ahead[0] - t <= horizon else 0.0
            behind = r[r <= t]
            if behind.size:
                prv[t] = min(CAP, t - behind[-1])
    return {"fomc_in_window20": inw, "fomc_days_to_next": nxt, "fomc_days_since_last": prv}
