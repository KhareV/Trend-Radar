"""exchange calendar: holidays shift the expected session, the weekly origin is the last REGULAR session of an ISO week, the next open follows the calendar, and an uncovered year falls back to weekdays."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.forecast import sessions as SE
from app.forecast import syncstatus as SS
from app.forecast import tradingcal as TC

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
import nse_calendar_sync as CS

IST = ZoneInfo("Asia/Kolkata")
HOL = ["2026-11-24", "2026-12-25", "2026-11-08", "2026-04-03"]
CAL = TC.from_rows([{"date": d} for d in HOL])


def at(y, m, d, hh=0, mm=0):
    return dt.datetime(y, m, d, hh, mm, tzinfo=IST)


def D(s):
    return dt.date.fromisoformat(s)


def test_a_holiday_friday_makes_thursday_the_last_final_session_and_the_weekly_origin():
    assert CAL.last_final_session(at(2026, 12, 25, 18, 30)) == D("2026-12-24")        # Christmas Friday evening
    assert SE.expected_session(at(2026, 12, 25, 18, 30)) == D("2026-12-25")           # the plain weekday rule would expect a Friday bar that never exists
    assert SE.expected_session(at(2026, 12, 25, 18, 30), CAL) == D("2026-12-24")
    assert CAL.week_origin(D("2026-12-21")) == D("2026-12-24") and CAL.week_origin(D("2026-11-27")) == D("2026-11-27")
    assert CAL.week_origin(D("2026-04-01")) == D("2026-04-02")                          # Good Friday week: Thursday


def test_the_next_open_skips_holidays_and_weekends():
    assert CAL.open_after(D("2026-11-23")) == at(2026, 11, 25, 9, 15)                  # Tuesday 24 Nov is a holiday
    assert CAL.open_after(D("2026-11-27")) == at(2026, 11, 30, 9, 15)
    assert CAL.open_after(D("2026-12-24")) == at(2026, 12, 28, 9, 15)                  # Friday holiday, then the weekend


def test_before_the_session_is_final_the_previous_session_is_expected():
    assert CAL.last_final_session(at(2026, 11, 27, 15, 59)) == D("2026-11-26") and CAL.last_final_session(at(2026, 11, 27, 16, 0)) == D("2026-11-27")
    assert CAL.last_final_session(at(2026, 11, 25, 10, 0)) == D("2026-11-23")          # Tuesday was a holiday: Monday is the latest final session
    assert CAL.last_final_session(at(2026, 11, 8, 20, 0)) == D("2026-11-06")           # a Muhurat-day Sunday is not a regular session


def test_sessions_behind_counts_regular_sessions_only():
    assert SE.sessions_behind(D("2026-11-23"), D("2026-11-26"), CAL) == 2               # 25th and 26th (the 24th is closed)
    assert SE.sessions_behind(D("2026-11-23"), D("2026-11-26")) == 3


def test_freshness_does_not_call_a_holiday_week_stale():
    st = {"updated_utc": "x", "steps": {"prices": {"status": "OK", "coverage_through": "2026-12-24"}}}
    now = at(2026, 12, 25, 19, 0).astimezone(dt.timezone.utc)
    assert SS.apply_freshness(st, now)["steps"]["prices"]["status"] == "STALE"                       # weekday rule: expects a Friday 25 Dec bar
    assert SS.apply_freshness(st, now, CAL)["steps"]["prices"]["status"] == "OK"


def test_an_uncovered_year_is_reported_and_falls_back_to_weekdays():
    assert CAL.covers(D("2026-12-25")) and not CAL.covers(D("2027-03-26"))
    assert CAL.regular(D("2027-03-26"))                                                  # Good Friday 2027 is unknown: treated as a weekday (conservative for a deadline)
    assert TC.WEEKDAY_ONLY.last_final_session(at(2026, 12, 25, 18, 30)) == D("2026-12-25")


def test_load_rejects_a_missing_or_foreign_file(tmp_path):
    assert TC.load(tmp_path / "nope.json") is None
    f = tmp_path / "x.json"
    f.write_text(json.dumps({"schema": "other"}))
    assert TC.load(f) is None
    f.write_text("not json")
    assert TC.load(f) is None


def master(rows):
    return json.dumps({"CM": [{"tradingDate": d, "weekDay": "x", "description": t, "morning_session": None, "evening_session": None} for d, t in rows], "FO": []}).encode()


def test_the_sync_stores_raw_provenance_is_idempotent_and_never_writes_an_empty_calendar(tmp_path):
    p = tmp_path / "nse-holidays.json"
    now = dt.datetime(2026, 11, 22, 4, 0, tzinfo=dt.timezone.utc)
    raw = master([("25-Dec-2026", "Christmas"), ("24-Nov-2026", "Guru Nanak")])
    r = CS.run(raw, now, p)
    assert r == {"status": "OK", "holidays": 2, "years": [2026]}
    doc = json.loads(p.read_text())
    assert [h["date"] for h in doc["cm_holidays"]] == ["2026-11-24", "2026-12-25"] and (tmp_path / doc["raw_file"]).exists() and doc["fetched_utc"].startswith("2026-11-22")
    cal = TC.load(p)
    assert cal.regular(D("2026-12-24")) and not cal.regular(D("2026-12-25"))
    assert CS.run(raw, now + dt.timedelta(days=7), p)["status"] == "UNCHANGED" and json.loads(p.read_text())["fetched_utc"].startswith("2026-11-22")
    before = p.read_text()
    assert CS.run(master([]), now, p)["status"] == "FAILED" and CS.run(b"junk", now, p)["status"] == "FAILED" and p.read_text() == before


def test_when_the_master_switches_year_the_earlier_year_is_kept_not_erased(tmp_path):
    """the master lists only the current year: syncing a 2027-only response must keep the stored 2026 holidays (a window from 20 Nov 2026 still needs
    24 Nov), and a later response for 2027 replaces 2027 whole."""
    path = tmp_path / "nse-holidays.json"
    m2026 = json.dumps({"CM": [{"tradingDate": "24-Nov-2026", "description": "Guru Nanak Jayanti"}, {"tradingDate": "25-Dec-2026", "description": "Christmas"}]}).encode()
    m2027a = json.dumps({"CM": [{"tradingDate": "26-Jan-2027", "description": "Republic Day"}]}).encode()
    m2027b = json.dumps({"CM": [{"tradingDate": "26-Jan-2027", "description": "Republic Day"}, {"tradingDate": "26-Mar-2027", "description": "Good Friday"}]}).encode()
    assert CS.run(raw=m2026, path=path)["years"] == [2026]
    out = CS.run(raw=m2027a, path=path)
    assert out["years"] == [2026, 2027] and out["years_kept"] == [2026] and out["years_from_this_response"] == [2027]
    cal = TC.load(path)
    assert cal.covers(D("2026-11-24")) and cal.covers(D("2027-01-26")) and not cal.regular(D("2026-11-24")) and not cal.regular(D("2027-01-26"))
    assert cal.planned_window(D("2026-11-20"))["exit"] == D("2026-12-21") and cal.planned_window(D("2026-12-18"))["basis"] == "EXCHANGE_CALENDAR"    # a window across the year end is covered
    CS.run(raw=m2027b, path=path)
    doc = json.loads(path.read_text())
    assert doc["years_covered"] == [2026, 2027] and [r["date"] for r in doc["cm_holidays"]] == ["2026-11-24", "2026-12-25", "2027-01-26", "2027-03-26"]
    assert TC.load(path).week_origin(D("2027-03-22")) == D("2027-03-25")                            # Good Friday 2027 week: Thursday is the weekly origin
    assert CS.run(raw=m2027b, path=path)["status"] == "UNCHANGED"


def test_the_planned_window_counts_exchange_sessions_and_states_its_basis():
    cal = TC.Calendar(frozenset({dt.date(2026, 11, 24)}), frozenset({2026}))                     # Guru Nanak Jayanti, Tuesday 24 Nov 2026
    w = cal.planned_window(dt.date(2026, 11, 20), 20)
    assert w["entry"] == dt.date(2026, 11, 23) and w["exit"] == dt.date(2026, 12, 21) and w["basis"] == "EXCHANGE_CALENDAR" and w["holidays_in_window"] == [dt.date(2026, 11, 24)]
    est = TC.WEEKDAY_ONLY.planned_window(dt.date(2026, 11, 20), 20)
    assert est["exit"] == dt.date(2026, 12, 18) and est["basis"] == "WEEKDAY_RULE"                 # the old weekday estimate, now labelled as one
    late = cal.planned_window(dt.date(2026, 12, 18), 20)
    assert late["basis"] == "WEEKDAY_RULE"                                                          # the window runs into 2027, which this calendar does not cover
