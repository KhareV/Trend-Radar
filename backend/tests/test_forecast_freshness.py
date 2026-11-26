from __future__ import annotations

import json

from app.forecast import service
from app.forecast import syncstatus as SS


def test_freshness_is_none_without_a_configured_path(monkeypatch):
    monkeypatch.delenv("TR_SYNC_STATUS", raising=False)
    assert service._freshness() is None
    monkeypatch.setenv("TR_SYNC_STATUS", "relative/path.json")
    assert service._freshness() is None


def test_missing_or_damaged_status_never_reads_as_fresh(monkeypatch, tmp_path):
    p = tmp_path / "sync-status.json"
    monkeypatch.setenv("TR_SYNC_STATUS", str(p))
    f = service._freshness()
    assert f["fully_refreshed"] is False and f["research_ranking_fresh"] is False and f["default_ranking_fresh"] is False
    assert {v["status"] for v in f["steps"].values()} == {"UNKNOWN"}
    p.write_text("{broken")
    assert service._freshness()["fully_refreshed"] is False


def _fixed_now(monkeypatch, iso):
    import datetime as dt
    monkeypatch.setattr(service, "_now", lambda: dt.datetime.fromisoformat(iso))


def test_freshness_is_session_aware_and_allow_lists_fields(monkeypatch, tmp_path):
    p = tmp_path / "sync-status.json"
    monkeypatch.setenv("TR_SYNC_STATUS", str(p))
    _fixed_now(monkeypatch, "2026-11-19T17:00:00+00:00")                       # Thursday 22:30 IST: expected session is Thursday 19 Nov
    now = "2026-11-19T16:40:00Z"
    for s in ("prices", "history", "journal"):
        SS.write_step(p, s, now, status="OK", finished_utc=now, last_event_time="2026-11-19", coverage_through="2026-11-19")
    SS.write_step(p, "announcements", now, status="FAILED", error="HTTP 429")
    d = json.loads(p.read_text())
    d["steps"]["prices"]["secret_token"] = "x"
    p.write_text(json.dumps(d))
    f = service._freshness()
    assert f["research_ranking_fresh"] and f["default_ranking_fresh"] and not f["fully_refreshed"]
    assert set(f["stale_optional_inputs"]) == {"mto", "announcements", "earnings"}
    assert "secret_token" not in json.dumps(f)
    assert set(f) == {"schema", "updated_utc", "steps", "default_ranking_fresh", "research_ranking_fresh", "stale_optional_inputs", "fully_refreshed"}


def test_one_session_behind_is_stale_for_prices_but_a_quiet_announcement_day_is_not(monkeypatch, tmp_path):
    p = tmp_path / "sync-status.json"
    monkeypatch.setenv("TR_SYNC_STATUS", str(p))
    now = "2026-11-19T16:40:00Z"
    for s in ("prices", "history", "journal"):
        SS.write_step(p, s, now, status="OK", finished_utc=now, last_event_time="2026-11-19", coverage_through="2026-11-19")
    SS.write_step(p, "announcements", now, status="OK", finished_utc=now, last_event_time="2026-11-12", coverage_through="2026-11-19")      # newest event is a week old, but the query covered today
    SS.write_step(p, "mto", now, status="OK", finished_utc=now, last_event_time="2026-11-18", coverage_through="2026-11-18")
    SS.write_step(p, "earnings", now, status="OK", finished_utc=now, last_event_time="2026-11-19", coverage_through="2026-11-18")           # results lists may lag one session like the delivery files
    _fixed_now(monkeypatch, "2026-11-19T17:00:00+00:00")                       # Thursday evening
    f = service._freshness()
    assert f["steps"]["announcements"]["status"] == "OK" and f["steps"]["mto"]["status"] == "OK"      # delivery files may lag one session
    assert f["fully_refreshed"]
    _fixed_now(monkeypatch, "2026-11-20T11:00:00+00:00")                       # Friday 16:30 IST: Friday's close is now expected
    f = service._freshness()
    assert f["steps"]["prices"]["status"] == "STALE" and "1 session(s) behind" in f["steps"]["prices"]["error"]
    assert f["steps"]["announcements"]["status"] == "STALE" and not f["default_ranking_fresh"] and not f["research_ranking_fresh"]
    _fixed_now(monkeypatch, "2026-11-20T08:00:00+00:00")                       # Friday 13:30 IST: Thursday's close is still the latest published
    assert service._freshness()["steps"]["prices"]["status"] == "OK"


def test_an_old_ok_is_reported_stale(monkeypatch, tmp_path):
    p = tmp_path / "sync-status.json"
    monkeypatch.setenv("TR_SYNC_STATUS", str(p))
    for s in ("prices", "history", "journal", "mto", "announcements", "earnings"):
        SS.write_step(p, s, "2020-01-01T00:00:00Z", status="OK", finished_utc="2020-01-01T00:00:00Z", last_event_time="2020-01-01")
    f = service._freshness()
    assert not f["fully_refreshed"] and not f["research_ranking_fresh"] and not f["default_ranking_fresh"]
    assert f["steps"]["prices"]["status"] == "STALE" and "session(s) behind" in f["steps"]["prices"]["error"]
    SS.write_step(p, "prices", "2020-01-01T00:00:00Z", status="OK", finished_utc="2020-01-01T00:00:00Z", last_event_time=None, coverage_through=None)
    assert service._freshness()["steps"]["prices"]["status"] == "STALE"          # no data date and an old completion: never OK


def test_earnings_step_tolerates_one_session_of_lag_and_no_more(monkeypatch, tmp_path):
    p = tmp_path / "sync-status.json"
    monkeypatch.setenv("TR_SYNC_STATUS", str(p))
    now = "2026-11-19T16:40:00Z"
    _fixed_now(monkeypatch, "2026-11-19T17:00:00+00:00")                       # expected session Thursday 19 Nov
    SS.write_step(p, "earnings", now, status="OK", finished_utc=now, coverage_through="2026-11-18")
    assert service._freshness()["steps"]["earnings"]["status"] == "OK"
    SS.write_step(p, "earnings", now, status="OK", finished_utc=now, coverage_through="2026-11-17")
    f = service._freshness()["steps"]["earnings"]
    assert f["status"] == "STALE" and "session(s) behind" in f["error"]
