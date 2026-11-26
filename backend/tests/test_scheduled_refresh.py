"""weekly recurring refresh: calendar-aware window (holiday Fridays, Monday holidays), missed entries stay missed and are accounted once per origin (also across a multi-week wake and a retry), no midweek origin, no duplicate,
the issuance deadline handed to the refresh, the run path (app stop/restart, log, lock), the launchd job definition, and isolation of the real log."""
from __future__ import annotations

import datetime as dt
import json
import sys
import types
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.forecast import tradingcal as TC

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
import scheduled_refresh as SR

IST = ZoneInfo("Asia/Kolkata")
CAL = TC.from_rows([{"date": d} for d in ("2026-11-24", "2026-12-25", "2027-01-01")] + [{"date": "2026-12-14"}])           # Tue 24 Nov, Fri 25 Dec (Christmas), Fri 1 Jan, Mon 14 Dec


def at(y, m, d, hh, mm=0):
    return dt.datetime(y, m, d, hh, mm, tzinfo=IST)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    """no test of this module can read or write the real research log, lock or journal of this Mac."""
    monkeypatch.setattr(SR, "RESEARCH", tmp_path)
    monkeypatch.setattr(SR, "LOG", tmp_path / "log.ndjson")
    monkeypatch.setattr(SR, "LOCK", tmp_path / ".lock")
    monkeypatch.setattr(SR, "load_calendar", lambda refresh=False: CAL)


@pytest.mark.parametrize("when,decision", [
    (at(2026, 11, 27, 18, 30), "RUN"),          # the scheduled Friday slot
    (at(2026, 11, 27, 15, 59), "SKIP"),         # Friday, the session is not final yet: Thursday is the latest final session and is not the last of its week
    (at(2026, 11, 27, 16, 0), "RUN"),
    (at(2026, 11, 28, 10, 0), "RUN"),           # asleep on Friday evening, awake on Saturday
    (at(2026, 11, 29, 23, 0), "RUN"),           # Sunday night
    (at(2026, 11, 30, 6, 29), "RUN"),           # Monday morning, the last minute a 120-minute run can still finish 45 minutes before the open
    (at(2026, 11, 30, 6, 30), "MISSED"),
    (at(2026, 11, 30, 8, 20), "MISSED"),
    (at(2026, 11, 30, 9, 20), "MISSED"),        # after the entry open: a missed entry stays missed
    (at(2026, 11, 30, 16, 30), "SKIP"),         # Monday evening: Monday is not the last session of its week
    (at(2026, 12, 1, 19, 0), "SKIP"),
    (at(2026, 12, 24, 18, 30), "SKIP"),         # Thursday evening before the Christmas Friday: the week's last session is Thursday... see next test
])
def test_the_window_decision(when, decision):
    got = SR.decide(when, set(), CAL)["decision"]
    if when == at(2026, 12, 24, 18, 30):
        assert got == "RUN"                      # Friday 25 Dec is a holiday: Thursday IS the weekly origin and its window is open
    else:
        assert got == decision


def test_a_holiday_friday_moves_the_origin_to_thursday_and_the_job_that_fires_on_the_holiday_still_records_it():
    d = SR.decide(at(2026, 12, 25, 18, 30), set(), CAL)                                    # the scheduled slot falls on Christmas: no Friday bar exists
    assert d["decision"] == "RUN" and d["expected_session"] == "2026-12-24" and d["week_origin"] == "2026-12-24" and d["entry_open_ist"].startswith("2026-12-28T09:15")
    assert SR.decide(at(2026, 12, 25, 18, 30), set(), TC.WEEKDAY_ONLY)["expected_session"] == "2026-12-25"        # the weekday rule would have asked for a Friday that never traded


def test_a_monday_holiday_moves_the_deadline_to_tuesday_so_the_window_is_longer():
    d = SR.decide(at(2026, 12, 11, 18, 30), set(), CAL)                                    # Friday 11 Dec; Monday 14 Dec is a holiday
    assert d["decision"] == "RUN" and d["entry_open_ist"].startswith("2026-12-15T09:15") and d["latest_start_ist"].startswith("2026-12-15T06:30")
    assert SR.decide(at(2026, 12, 14, 12, 0), set(), CAL)["decision"] == "RUN"             # Monday noon (a holiday): still before Tuesday's latest start
    assert SR.decide(at(2026, 12, 15, 7, 0), set(), CAL)["decision"] == "MISSED"


def test_the_decision_is_made_in_ist_whatever_the_clock_zone_of_the_caller():
    utc = at(2026, 11, 27, 18, 30).astimezone(dt.timezone.utc)
    d = SR.decide(utc, set(), CAL)
    assert d["decision"] == "RUN" and d["expected_session"] == "2026-11-27" and d["now_ist"].endswith("+05:30") and d["deadline_ist"].startswith("2026-11-30T08:30") and d["latest_start_ist"].startswith("2026-11-30T06:30")
    pst = dt.datetime(2026, 11, 27, 5, 0, tzinfo=dt.timezone(dt.timedelta(hours=-8)))      # a Mac that has moved to the US west coast fires at 05:00 local on Friday = 18:30 IST: the same decision
    assert SR.decide(pst, set(), CAL)["decision"] == "RUN"


def test_a_year_the_calendar_does_not_cover_is_reported_and_falls_back_to_weekdays():
    only2026 = TC.from_rows([{"date": "2026-12-25"}])
    d = SR.decide(at(2027, 3, 26, 18, 30), set(), only2026)                              # Good Friday 2027 is not in a 2026 calendar
    assert d["calendar_covers_next_open"] is False and d["decision"] == "RUN"


def test_an_origin_already_in_the_journal_is_not_recorded_twice_even_when_asked_late():
    assert SR.decide(at(2026, 11, 28, 10, 0), {"2026-11-27"}, CAL)["decision"] == "SKIP"
    assert SR.decide(at(2026, 11, 30, 9, 20), {"2026-11-27"}, CAL)["decision"] == "SKIP"          # recorded in time: a late wake does not call it missed
    assert SR.decide(at(2026, 11, 28, 10, 0), {"2026-11-20"}, CAL)["decision"] == "RUN"


def test_week_origins_follow_the_calendar():
    got = [o.isoformat() for o in SR.week_origins(dt.date(2026, 11, 20), dt.date(2027, 1, 8), CAL)]
    assert got == ["2026-11-20", "2026-11-27", "2026-12-04", "2026-12-11", "2026-12-18", "2026-12-24", "2027-01-01" if False else "2026-12-31", "2027-01-08"]


def test_recorded_origins_counts_only_prospective_distribution_records(tmp_path):
    j = tmp_path / "distribution-forecasts.ndjson"
    rows = [{"body": {"kind": "DIST_PREDICTION", "evidence_grade": "PROSPECTIVE_SHADOW", "origin_session": "2026-11-20"}}, {"body": {"kind": "DIST_PREDICTION", "evidence_grade": "SHADOW_ENTRY_KNOWN", "origin_session": "2026-11-27"}},
            {"body": {"kind": "NOTE"}}]
    j.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
    assert SR.recorded_origins(tmp_path) == {"2026-11-20"}
    assert SR.recorded_origins(tmp_path / "missing") == set()


def test_every_closed_unrecorded_origin_is_accounted_once_across_a_multi_week_wake_and_a_retry(tmp_path):
    now = at(2026, 12, 21, 12, 0)                                                         # the Mac was off for weeks: 27 Nov, 4, 11 and 18 Dec were never recorded; 20 Nov was
    first = SR.account_missed(now, CAL, {"2026-11-20"})
    assert [m["origin"] for m in first] == ["2026-11-27", "2026-12-04", "2026-12-11", "2026-12-18"] and all(m["kind"] == "ORIGIN_MISSED" and "never backdated" in m["reason"] for m in first)
    assert SR.account_missed(now, CAL, {"2026-11-20"}) == []                               # a retry adds nothing
    later = SR.account_missed(at(2026, 12, 28, 12, 0), CAL, {"2026-11-20"})
    assert [m["origin"] for m in later] == ["2026-12-24"]                                  # only the newly closed origin (Christmas week: Thursday)
    lines = [json.loads(l) for l in (tmp_path / "log.ndjson").read_text().splitlines()]
    assert [l["origin"] for l in lines] == ["2026-11-27", "2026-12-04", "2026-12-11", "2026-12-18", "2026-12-24"]


def test_an_origin_whose_window_is_still_open_is_not_accounted_as_missed():
    assert SR.account_missed(at(2026, 11, 28, 10, 0), CAL, {"2026-11-20"}) == []           # 27 Nov: the run can still start until Monday 06:30
    assert [m["origin"] for m in SR.account_missed(at(2026, 11, 30, 6, 30), CAL, {"2026-11-20"})] == ["2026-11-27"]


@pytest.fixture
def world(monkeypatch, tmp_path):
    calls: list = []
    state = {"running": True, "frontend_mode": "prod"}
    (tmp_path / "shadow").mkdir()
    first = json.dumps({"body": {"kind": "DIST_PREDICTION", "evidence_grade": "PROSPECTIVE_SHADOW", "origin_session": "2026-11-20"}}) + "\n"
    (tmp_path / "shadow" / "distribution-forecasts.ndjson").write_text(first)             # the first genuine origin is already recorded

    def fake_run(argv, **kw):
        calls.append((list(argv[1:]), kw.get("env", {}).get("TR_ISSUE_DEADLINE_UTC")))
        out = json.dumps(state) if argv[1:2] == ["status"] else ""
        if argv[1:2] == ["refresh"]:
            with open(tmp_path / "shadow" / "distribution-forecasts.ndjson", "a") as fh:
                fh.write(json.dumps({"body": {"kind": "DIST_PREDICTION", "evidence_grade": "PROSPECTIVE_SHADOW", "origin_session": "2026-11-27"}}) + "\n")
            (tmp_path / "sync-status.json").write_text(json.dumps({"steps": {"journal": {"status": "OK", "last_event_time": "2026-11-27"}, "prices": {"status": "OK"}}}))
        return types.SimpleNamespace(returncode=0, stdout=out, stderr="")
    monkeypatch.setattr(SR.subprocess, "run", fake_run)
    return calls, state, tmp_path


def lines(tmp):
    return [json.loads(l) for l in (tmp / "log.ndjson").read_text().splitlines()]


def test_a_missed_run_fetches_nothing_records_nothing_and_accounts_the_origin(world):
    calls, _, tmp = world
    out = SR.run(at(2026, 11, 30, 9, 20), cal=CAL)
    assert out["decision"] == "MISSED" and calls == []
    assert out["origins_accounted_missed"] == ["2026-11-27"] and [l["kind"] for l in lines(tmp)] == ["RUN_DECISION", "ORIGIN_MISSED"]
    SR.run(at(2026, 11, 30, 9, 25), cal=CAL)                                               # a retry
    assert [l["kind"] for l in lines(tmp)].count("ORIGIN_MISSED") == 1


def test_a_run_stops_the_app_hands_the_deadline_to_the_refresh_logs_the_outcome_and_restarts_the_app(world, monkeypatch):
    calls, _, tmp = world
    monkeypatch.setattr(SR.dt, "datetime", type("D", (dt.datetime,), {"now": classmethod(lambda cls, tz=None: at(2026, 11, 27, 19, 50) if tz else at(2026, 11, 27, 19, 50).replace(tzinfo=None))}))
    out = SR.run(at(2026, 11, 27, 18, 30), cal=CAL)
    cmds = [c[0] for c in calls]
    assert cmds == [["status", "--json"], ["stop"], ["refresh", "--yes-contact-yahoo"], ["start", "--detach", "--frontend", "prod"]]
    assert next(c[1] for c in calls if c[0][0] == "refresh") == "2026-11-30T03:00:00+00:00"            # Monday 08:30 IST = 03:00 UTC: open 09:15 minus the 45-minute margin
    assert out["decision"] == "RUN" and out["outcome"] == "RECORDED" and out["dist_origin_recorded"] and out["finished_inside_window"] and out["app_restarted"] and out["steps"]["journal"] == "OK"


def test_the_app_is_not_started_if_it_was_not_running_and_a_late_finish_is_not_recorded_and_is_accounted_missed(world, monkeypatch):
    calls, state, tmp = world
    state["running"] = False
    monkeypatch.setattr(SR.dt, "datetime", type("D", (dt.datetime,), {"now": classmethod(lambda cls, tz=None: at(2026, 11, 30, 9, 30) if tz else at(2026, 11, 30, 9, 30).replace(tzinfo=None))}))
    out = SR.run(at(2026, 11, 29, 20, 0), cal=CAL)                                          # the refresh ran past Monday's open
    assert [c[0] for c in calls] == [["status", "--json"], ["refresh", "--yes-contact-yahoo"]] and "app_restarted" not in out
    assert out["finished_inside_window"] is False and out["outcome"] == "NOT_RECORDED"
    jf = tmp / "shadow" / "distribution-forecasts.ndjson"                                    # the journal refused the late write: only the first origin is in it
    jf.write_text(jf.read_text().splitlines()[0] + "\n")
    SR.run(at(2026, 11, 30, 9, 40), cal=CAL)
    assert [l["origin"] for l in lines(tmp) if l["kind"] == "ORIGIN_MISSED"] == ["2026-11-27"]


def test_dry_run_and_explicit_now_never_fetch_or_account(world):
    calls, _, tmp = world
    out = SR.run(at(2026, 11, 27, 18, 30), dry_run=True, cal=CAL)
    assert out["decision"] == "WOULD_RUN" and calls == []
    SR.run(at(2026, 12, 21, 12, 0), dry_run=True, cal=CAL)
    assert [l["kind"] for l in lines(tmp)] == ["RUN_DECISION", "RUN_DECISION"]


def test_a_second_concurrent_run_is_refused(world):
    import fcntl
    _, _, tmp = world
    with open(tmp / ".lock", "w") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX)
        out = SR.run(at(2026, 11, 27, 18, 30), cal=CAL)
    assert out["decision"] == "SKIP" and "already running" in out["reason"]


def test_a_local_zone_other_than_ist_is_logged_as_a_warning(world, monkeypatch):
    monkeypatch.setattr(SR, "local_zone_warning", lambda: "the Mac's local time zone is UTC-8:00:00 (not IST)")
    out = SR.run(at(2026, 11, 27, 18, 30), dry_run=True, cal=CAL)
    assert "not IST" in out["warning"] and out["decision"] == "WOULD_RUN"


def test_the_real_log_of_this_mac_is_never_the_one_these_tests_write(tmp_path):
    assert SR.LOG == tmp_path / "log.ndjson" and "TrendRadar" not in str(SR.LOG) and SR.LOCK.parent == tmp_path


def test_the_launchd_job_is_one_friday_slot_with_absolute_paths_and_no_autostart():
    import plistlib
    import schedule_install as SI
    d = plistlib.loads(plistlib.dumps(SI.plist_dict()))
    assert d["Label"] == "com.trendradar.weekly-refresh" and d["StartCalendarInterval"] == {"Weekday": 5, "Hour": 18, "Minute": 30} and d["RunAtLoad"] is False
    assert d["ProgramArguments"][:2] == ["/usr/bin/caffeinate", "-i"] and all(Path(a).is_absolute() for a in d["ProgramArguments"] if not a.startswith("-"))
    assert d["AbandonProcessGroup"] is True and d["EnvironmentVariables"]["DISABLE_SCHEDULER"] == "1" and "--yes-contact-yahoo" not in " ".join(d["ProgramArguments"])


@pytest.mark.parametrize("now,expected", [
    (at(2026, 11, 21, 23, 50), "2026-11-27T18:30+05:30"),
    (at(2026, 11, 27, 18, 29), "2026-11-27T18:30+05:30"),
    (at(2026, 11, 27, 18, 30), "2026-12-04T18:30+05:30"),
    (at(2026, 11, 26, 9, 0), "2026-11-27T18:30+05:30"),
])
def test_next_fire_is_the_next_friday_1830_ist(now, expected):
    import schedule_install as SI
    assert SI.next_fire(now).isoformat(timespec="minutes") == expected
    assert SI.next_fire(now.astimezone(dt.timezone.utc)).isoformat(timespec="minutes") == expected


def test_a_second_job_that_runs_the_refresh_blocks_installation(tmp_path, monkeypatch):
    import plistlib
    import schedule_install as SI
    monkeypatch.setattr(SI, "AGENTS", tmp_path)
    monkeypatch.setattr(SI, "PLIST", tmp_path / "com.trendradar.weekly-refresh.plist")
    (tmp_path / "unrelated.plist").write_bytes(plistlib.dumps({"Label": "x", "ProgramArguments": ["/bin/echo"]}))
    assert SI.other_jobs() == []
    (tmp_path / "copy.plist").write_bytes(plistlib.dumps({"Label": "y", "ProgramArguments": ["/usr/bin/python3", "/x/tools/personal/scheduled_refresh.py"]}))
    assert SI.other_jobs() == ["copy.plist"] and SI.install() == 1
