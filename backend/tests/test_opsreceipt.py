"""Operational receipt and session-bound issue prerequisites (audit 2026-11-24 I11, I12, I14). Invented journals, logs and calendars in tmp dirs only."""
from __future__ import annotations

import datetime as dt
import json
import os

import pytest

from app.forecast import distshadow as DS
from app.forecast import opsreceipt as OR
from app.forecast import refresh_plan as RP
from app.forecast import syncstatus as SS
from app.forecast import tradingcal as TC
from app.forecast.hindcast import Ledger

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
CAL = TC.from_rows([{"date": "2026-12-25"}, {"date": "2026-11-24"}])              # an invented calendar: one Friday holiday (25 Dec) in the period


def issue(journal, origin, models=DS.MODELS, grade="PROSPECTIVE_SHADOW", n=100, d_risk=100, hist=49):
    led = Ledger(journal / DS.LEDGER)
    tickers = [f"T{k:03d}.NS" for k in range(n)]
    for m in models:
        good = {"D_RISK": d_risk, "B_HIST": hist}.get(m, n)
        q = [[-0.1, -0.03, 0.0, 0.03, 0.1] if k < good else [None] * 5 for k in range(n)]
        led.append({"kind": "DIST_PREDICTION", "evidence_grade": grade, "candidate_version": DS.CANDIDATE, "model": m, "horizon": DS.H, "origin_session": origin, "written_utc": f"{origin}T13:30:00+00:00",
                    "tickers": tickers, "quantiles": q, "eligible_count": n, "forecasted_count": d_risk})


def log(path, *lines):
    with open(path, "a") as f:
        for x in lines:
            f.write(json.dumps(x) + "\n")


def at(y, m, d, hh=12, mm=0):
    return dt.datetime(y, m, d, hh, mm, tzinfo=IST)


def test_issue_time_support_distinguishes_record_creation_each_leg_and_the_four_leg_intersection(tmp_path):
    """I11: 100 risk forecasts and 49 own-history forecasts among 100 eligible: a complete quartet of records, but only 49 common names."""
    issue(tmp_path, "2026-11-20")
    r = OR.build(tmp_path, None, None, at(2026, 11, 24), cal=CAL, with_counts=False)
    w = r["weeks"][0]
    assert w["state"] == "ISSUED" and w["models_written"] == sorted(DS.MODELS)
    s = w["support"]
    assert s["per_leg"] == {"D_RISK": 100, "D_EWMA": 100, "B_POOL": 100, "B_HIST": 49} and s["four_leg_common"] == 49 and s["eligible"] == 100
    assert s["meets_issuance_floor_d_risk_50pct"] is True and s["meets_registered_four_leg_floor_95pct"] is False


def test_weeks_are_scheduled_opportunities_with_attempts_issues_abstentions_and_misses(tmp_path):
    """I14: due -> attempted -> issued on time, from non-outcome metadata; a week with no issue is visible as missed, a midweek issue is listed apart."""
    issue(tmp_path, "2026-11-20")
    issue(tmp_path, "2026-12-02")                                                   # a manual Wednesday issue: kept, never a scheduled week
    issue(tmp_path, "2026-12-11", models=DS.MODELS[:2])                             # a partial write
    lg = tmp_path / "log.ndjson"
    log(lg, {"kind": "RUN_DECISION", "expected_session": "2026-11-27", "decision": "RUN", "outcome": "NOT_RECORDED"},            # ran, nothing written: abstained
        {"kind": "RUN_DECISION", "expected_session": "2026-12-04", "decision": "MISSED"}, {"kind": "ORIGIN_MISSED", "origin": "2026-12-04"},   # slept through the window
        {"kind": "RUN_DECISION", "expected_session": "2026-12-24", "decision": "RUN", "outcome": "RECORDED"},
        {"kind": "RUN_DECISION", "expected_session": "2026-12-24", "decision": "SKIP"})                                                # a same-window retry
    issue(tmp_path, "2026-12-24")                                                   # the holiday Friday (25 Dec) makes Thursday the weekly origin
    before = sorted(p.name for p in tmp_path.iterdir()), (tmp_path / DS.LEDGER).read_bytes()
    r = OR.build(tmp_path, lg, None, at(2027, 1, 4, 10), cal=CAL, with_counts=False)
    st = {w["origin"]: w["state"] for w in r["weeks"]}
    assert st == {"2026-11-20": "ISSUED", "2026-11-27": "ABSTAINED", "2026-12-04": "MISSED", "2026-12-11": "ISSUED_PARTIAL", "2026-12-18": "MISSED", "2026-12-24": "ISSUED", "2027-01-01": "MISSED", "2027-01-08": "PENDING"}
    w24 = next(w for w in r["weeks"] if w["origin"] == "2026-12-24")
    assert w24["weekday"] == "Thursday" and w24["attempts"] == 2 and w24["runs_started"] == 1
    assert r["midweek_issues_not_counted"] == ["2026-12-02"] and r["tally"]["MISSED"] == 3
    assert (sorted(p.name for p in tmp_path.iterdir()), (tmp_path / DS.LEDGER).read_bytes()) == before        # read-only: nothing is backfilled or written
    text = json.dumps({k: v for k, v in r.items() if k != "sealed"})
    for forbidden in ("realised", "cov90", "pinball", "hit90", "coverage\"", "loss"):
        assert forbidden not in text


def test_the_open_window_and_the_published_counts_never_decide(tmp_path, monkeypatch):
    issue(tmp_path, "2026-11-20")
    from app.forecast import distconfirm as DC
    calls = []
    monkeypatch.setattr(DC, "confirm", lambda *a, **k: calls.append(1))
    monkeypatch.setattr(DC, "read_outcomes", lambda *a, **k: (_ for _ in ()).throw(AssertionError("a scoring payload was opened")))
    r = OR.build(tmp_path, None, None, at(2026, 11, 27, 18, 40), cal=CAL)
    assert {w["origin"]: w["state"] for w in r["weeks"]} == {"2026-11-20": "ISSUED", "2026-11-27": "OPEN"}
    assert calls == [] and r["confirmation_counts"]["status"] == "WAITING" and not (tmp_path / DC.RECEIPT).exists()


# ---- I12: an old OK flag cannot satisfy a new issue ----------------------------------------------------------------------------------------------
def clock():
    import itertools
    c = itertools.count()
    return lambda: f"2026-11-27T13:00:{next(c) % 60:02d}Z"


def ok(cov):
    return lambda: RP.StepResult("OK", coverage_through=cov)


def test_a_stale_recorded_history_ok_cannot_satisfy_a_new_issue(tmp_path):
    path = tmp_path / "s.json"
    SS.write_step(path, "history", "2026-11-20T13:00:00Z", status="OK", coverage_through="2026-11-20", expected_session="2026-11-20")       # last week's OK
    SS.write_step(path, "prices", "2026-11-27T12:00:00Z", status="OK", coverage_through="2026-11-27", expected_session="2026-11-27")
    called = []
    out = RP.run_plan(path, {"journal": lambda: called.append(1) or RP.StepResult("OK")}, clock(), expected_session="2026-11-27", invocation="inv-2")
    assert called == [] and out["steps"]["journal"] == "SKIPPED" and "recorded for session 2026-11-20" in out["invocation"]["issue_prevented_by"]["journal"]
    assert out["invocation"]["left_as_recorded"] == ["prices", "history", "mto", "announcements", "earnings"]
    out2 = RP.run_plan(path, {"journal": lambda: RP.StepResult("OK")}, clock())                                                       # no expected session at all
    assert out2["steps"]["journal"] == "SKIPPED" and "no expected session" in out2["invocation"]["issue_prevented_by"]["journal"]


def test_missing_friday_data_is_not_a_holiday_history_short_of_the_expected_session_prevents_the_issue(tmp_path):
    called = []
    r = {"prices": ok("2026-11-27"), "history": ok("2026-11-26"), "journal": lambda: called.append(1) or RP.StepResult("OK")}     # the provider has no Friday bar yet
    out = RP.run_plan(tmp_path / "s.json", r, clock(), expected_session="2026-11-27", invocation="inv-3")
    assert called == [] and "history covers 2026-11-26, the expected completed session is 2026-11-27" in out["invocation"]["issue_prevented_by"]["journal"]
    holiday = {"prices": ok("2026-12-24"), "history": ok("2026-12-24"), "journal": lambda: called.append(1) or RP.StepResult("OK")}     # holiday Friday: Thursday is expected
    assert RP.run_plan(tmp_path / "h.json", holiday, clock(), expected_session="2026-12-24")["steps"]["journal"] == "OK" and called == [1]


def test_every_step_records_its_invocation_and_session_and_an_optional_outage_degrades_only_its_dependents(tmp_path):
    r = {"prices": ok("2026-11-27"), "history": ok("2026-11-27"), "mto": ok("2026-11-26"), "announcements": lambda: RP.StepResult("FAILED", error="outage"),
         "earnings": ok("2026-11-27"), "journal": lambda: RP.StepResult("OK")}
    out = RP.run_plan(tmp_path / "s.json", r, clock(), expected_session="2026-11-27", invocation="inv-4")
    assert out["steps"]["journal"] == "OK" and out["steps"]["earnings"] == "SKIPPED" and out["invocation"]["degraded_optional"] == ["announcements", "earnings"] and out["invocation"]["issue_prevented_by"] == {}
    d = SS.read(tmp_path / "s.json")["steps"]
    assert all(d[s]["invocation"] == "inv-4" and d[s]["expected_session"] == "2026-11-27" for s in ("prices", "history", "journal"))


def test_the_refresh_command_passes_its_expected_session_and_invocation():
    src = (DS.Path(__file__).resolve().parents[2] / "tools/personal/refresh_all.py").read_text()
    assert "expected_session=expected_session().isoformat()" in src and "invocation=" in src


def test_the_operations_route_is_read_only_and_never_cached(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    issue(tmp_path, "2026-11-20")
    monkeypatch.setenv("TR_SHADOW_JOURNAL", str(tmp_path))
    monkeypatch.setenv("TR_SCHEDULER_LOG", str(tmp_path / "absent.ndjson"))
    monkeypatch.delenv("TR_SYNC_STATUS", raising=False)
    before = sorted(os.listdir(tmp_path))
    res = TestClient(app).get("/api/v2/serving/forecast/operations")
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store" and res.json()["schema"] == OR.SCHEMA and sorted(os.listdir(tmp_path)) == before
