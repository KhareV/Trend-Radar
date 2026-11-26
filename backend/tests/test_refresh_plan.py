from __future__ import annotations

import itertools

import pytest

from app.forecast import refresh_plan as RP
from app.forecast import syncstatus as SS


def clock():
    c = itertools.count()
    return lambda: f"2026-11-19T12:00:{next(c) % 60:02d}Z"


def ok(**kw):
    return lambda: RP.StepResult("OK", **kw)


def failing(msg="boom"):
    def f():
        raise RuntimeError(msg)
    return f


def all_ok():
    return {s: ok() for s in RP.ORDER}


def test_everything_ok_is_fully_refreshed(tmp_path):
    out = RP.run_plan(tmp_path / "s.json", all_ok(), clock())
    assert out["fully_refreshed"] and out["research_ranking_fresh"] and out["default_ranking_fresh"] and out["stale_optional_inputs"] == []


def test_prices_failure_stops_everything_else(tmp_path):
    calls = []
    runners = {s: (lambda s=s: calls.append(s) or RP.StepResult("OK")) for s in RP.ORDER}
    runners["prices"] = lambda: RP.StepResult("FAILED", error="scan failed")
    out = RP.run_plan(tmp_path / "s.json", runners, clock())
    assert calls == [] and not out["default_ranking_fresh"] and not out["research_ranking_fresh"]
    assert {v for k, v in out["steps"].items() if k != "prices"} == {"SKIPPED"}


@pytest.mark.parametrize("optional", RP.OPTIONAL)
def test_optional_input_failure_does_not_block_anything(tmp_path, optional):
    r = all_ok()
    r[optional] = failing("feed down")
    out = RP.run_plan(tmp_path / "s.json", r, clock())
    assert out["steps"][optional] == "FAILED" and out["steps"]["journal"] == "OK"
    assert out["research_ranking_fresh"] and out["default_ranking_fresh"] and not out["fully_refreshed"]
    # the results step is triggered by the announcements: when those fail it is skipped (and reported as not OK), never run on an incomplete trigger list
    assert out["stale_optional_inputs"] == ([optional, "earnings"] if optional == "announcements" else [optional])
    assert "RuntimeError: feed down" in SS.read(tmp_path / "s.json")["steps"][optional]["error"]


def test_history_failure_skips_the_journal_but_not_the_optional_inputs(tmp_path):
    calls = []
    r = all_ok()
    r["history"] = failing("rate limited")
    for s in ("mto", "announcements", "journal"):
        r[s] = (lambda s=s: calls.append(s) or RP.StepResult("OK"))
    out = RP.run_plan(tmp_path / "s.json", r, clock())
    assert calls == ["mto", "announcements"] and out["steps"]["journal"] == "SKIPPED" and not out["research_ranking_fresh"] and out["default_ranking_fresh"]


def test_stale_history_is_not_ok(tmp_path):
    r = all_ok()
    r["history"] = lambda: RP.StepResult("STALE", error="last bar 2026-11-10")
    out = RP.run_plan(tmp_path / "s.json", r, clock())
    assert out["steps"]["journal"] == "SKIPPED" and not out["research_ranking_fresh"]


def test_interruption_leaves_an_honest_record(tmp_path):
    r = all_ok()

    def interrupted():
        raise KeyboardInterrupt
    r["announcements"] = interrupted
    with pytest.raises(KeyboardInterrupt):
        RP.run_plan(tmp_path / "s.json", r, clock())
    d = SS.read(tmp_path / "s.json")["steps"]
    assert d["history"]["status"] == "OK" and d["announcements"]["status"] == "FAILED" and d["announcements"]["error"] == "interrupted" and d["journal"]["status"] == "UNKNOWN"


def test_missing_runner_is_skipped_not_ok(tmp_path):
    r = all_ok()
    del r["mto"]
    out = RP.run_plan(tmp_path / "s.json", r, clock())
    assert out["steps"]["mto"] == "UNKNOWN" and "mto" in out["stale_optional_inputs"]            # not requested: left as recorded (here: never synchronised)
    SS.write_step(tmp_path / "s.json", "mto", "2026-11-18T00:00:00Z", status="OK", last_event_time="2026-11-18")
    assert RP.run_plan(tmp_path / "s.json", r, clock())["steps"]["mto"] == "OK"               # a later run without that step does not erase its record


def test_partial_run_without_a_scan_does_not_touch_or_claim_prices(tmp_path):
    path = tmp_path / "s.json"
    SS.write_step(path, "prices", "2026-11-10T00:00:00Z", status="STALE", error="scan of 2026-11-09")
    r = {s: ok() for s in ("mto", "announcements")}
    out = RP.run_plan(path, r, clock())
    d = SS.read(path)["steps"]
    assert d["prices"]["status"] == "STALE" and d["prices"]["error"] == "scan of 2026-11-09"       # untouched
    assert d["mto"]["status"] == "OK" and d["announcements"]["status"] == "OK"
    assert not out["default_ranking_fresh"] and not out["fully_refreshed"]                        # a partial run can never make the ranking look fresh


def test_earnings_runs_after_announcements_and_only_on_a_complete_trigger_list(tmp_path):
    calls = []
    r = all_ok()
    for s in ("announcements", "earnings"):
        r[s] = (lambda s=s: calls.append(s) or RP.StepResult("OK"))
    RP.run_plan(tmp_path / "a.json", r, clock())
    assert calls == ["announcements", "earnings"]
    calls.clear()
    r["announcements"] = lambda: calls.append("announcements") or RP.StepResult("STALE", error="HTTP 429")
    out = RP.run_plan(tmp_path / "b.json", r, clock())
    assert calls == ["announcements"] and out["steps"]["earnings"] == "SKIPPED" and out["steps"]["journal"] == "OK"
    assert "earnings" in out["stale_optional_inputs"]
