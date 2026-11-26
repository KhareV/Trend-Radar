"""Expected-session arithmetic for freshness (docs/forecasting/final-plan/MANDATE_RECONCILIATION_20261120.md, amendment AMD-05). Daily forecasting inputs are fresh only if they reach the session whose close should already
be published, not if they were fetched within some number of calendar days. A holiday looks like a missing bar and is reported STALE with its reason (the exchange calendar is not known in advance): that is the
conservative direction."""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
PUBLISH_AFTER = dt.time(16, 0)      # close at 15:30 plus time for the final bar and the closing auction to be published


def expected_session(now: dt.datetime | None = None, calendar=None) -> dt.date:
    """the latest session whose bars are final at `now`. With an exchange calendar (tradingcal.Calendar) holidays are respected (a holiday Friday makes Thursday the expected session); without one the plain weekday rule applies."""
    n = (now or dt.datetime.now(IST)).astimezone(IST)
    if calendar is not None:
        return calendar.last_final_session(n)
    d = n.date()
    if d.weekday() >= 5 or n.time() < PUBLISH_AFTER:
        d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def sessions_behind(last: dt.date, expected: dt.date, calendar=None) -> int:
    """sessions in (last, expected] (weekdays; regular sessions when a calendar is given); 0 when last >= expected."""
    if last >= expected:
        return 0
    n, d = 0, last
    while d < expected:
        d += dt.timedelta(days=1)
        if (calendar.regular(d) if calendar is not None else d.weekday() < 5):
            n += 1
    return n


def parse_date(s) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except (ValueError, TypeError):
        return None
