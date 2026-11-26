from __future__ import annotations

import datetime as dt

import numpy as np

from app.forecast import newsfeat as NF


def sessions(start="2024-01-01", n=300):
    out, d = [], dt.date.fromisoformat(start)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return tuple(out)


def test_parse_historical_page_takes_scheduled_meetings_only():
    html = "<p>January 29-30 Meeting</p><p>March 18 Meeting</p><p>October 8 Conference Call</p><p>April/May 30-1 Meeting</p>"
    got = [m["end"] for m in NF.parse_historical_page(html, 2008)]
    assert got == ["2008-01-30", "2008-03-18", "2008-05-01"]                       # the cross-month meeting ends on May 1
    assert "2008-10-08" not in got                                                     # an emergency conference call is not a scheduled meeting


def test_parse_calendar_page_handles_abbreviated_months_and_skips_non_meeting_rows():
    row = lambda mon, date: f'<div class="row fomc-meeting"><div class="fomc-meeting__month col-xs-5"><strong>{mon}</strong></div> <div class="fomc-meeting__date col-xs-4">{date}</div></div>'   # noqa: E731
    html = "<h4>2023 FOMC Meetings</h4>" + row("Jan/Feb", "31-1") + row("March", "21-22*") + row("August", "22 (notation vote)") + "<h4>2024 FOMC Meetings</h4>" + row("January", "30-31")
    got = sorted(m["end"] for m in NF.parse_calendar_page(html))
    assert got == ["2023-02-01", "2023-03-22", "2024-01-31"]                         # cross-month and starred rows parsed; the notation vote is not a meeting


def test_statement_reaches_the_next_indian_session_including_dst():
    d = sessions()
    assert NF.reacting_session("2024-01-31", d) == d.index("2024-02-01")             # 14:00 EST = 00:30 IST next day -> the Feb 1 session
    assert NF.reacting_session("2024-07-31", d) == d.index("2024-08-01")             # 14:00 EDT = 23:30 IST the same night -> the next session
    assert NF.reacting_session("2024-02-01", d) == d.index("2024-02-02")             # a Thursday meeting reacts on Friday
    assert NF.reacting_session("2035-01-01", d) is None


def test_features_are_origin_known_and_exclude_unscheduled_meetings():
    d = sessions()
    meetings = [{"end": "2024-03-20", "scheduled": True}, {"end": "2024-05-01", "scheduled": True}, {"end": "2024-04-10", "scheduled": False}]       # an emergency meeting must not leak into any feature
    f = NF.features(meetings, d)
    r = d.index("2024-03-21")
    assert f["fomc_days_to_next"][r - 1] == 1 and f["fomc_in_window20"][r - 1] == 1 and f["fomc_days_since_last"][r - 1] == NF.CAP
    assert f["fomc_days_since_last"][r] == 0 and f["fomc_days_to_next"][r] == d.index("2024-05-02") - r
    base = NF.features([m for m in meetings if m["scheduled"]], d)
    for k in NF.FEATURES:
        assert np.array_equal(f[k], base[k]), k                                          # the unscheduled meeting changes nothing
    far = d.index("2024-05-02") - 25
    assert f["fomc_in_window20"][far] == 0 and f["fomc_days_to_next"][far] == NF.CAP * 0 + min(NF.CAP, d.index("2024-05-02") - far)
