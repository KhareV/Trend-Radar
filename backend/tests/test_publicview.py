"""Public projection of the return-range journal (audit 2026-11-24 I01, I08, I09): sealing before the confirmation receipt, verified range states,
per-head clocks. Invented identities (AAA.NS, BBB.NS) and invented prices only; every journal is a pytest tmp directory."""
from __future__ import annotations

import datetime as dt
import json
import math

import pytest
from fastapi.testclient import TestClient

from app.forecast import distconfirm as DC
from app.forecast import distshadow as DS
from app.forecast import publicview as PV
from app.forecast import service
from app.forecast.hindcast import Ledger

ORIGIN = "2026-11-20"
Q = {"D_RISK": [-0.12, -0.04, 0.01, 0.05, 0.10], "D_EWMA": [-0.13, -0.05, 0.0, 0.05, 0.11], "B_POOL": [-0.15, -0.05, 0.0, 0.05, 0.12], "B_HIST": [-0.14, -0.05, 0.0, 0.06, 0.13]}
NOW = dt.datetime(2026, 11, 21, 6, 0, tzinfo=dt.timezone.utc)
LIVE_WRITTEN = "2026-11-21T15:30:04+00:00"


@pytest.fixture(autouse=True)
def calendar(tmp_path, monkeypatch):
    """an invented exchange calendar covering 2026-2027 with one holiday inside the 20 Nov window (Tue 24 Nov)"""
    f = tmp_path / "cal.json"
    f.write_text(json.dumps({"schema": "TR_NSE_CALENDAR_V1", "years_covered": [2026, 2027], "cm_holidays": [{"date": "2026-11-24", "description": "invented holiday"}, {"date": "2026-12-25", "description": "invented holiday"}]}))
    monkeypatch.setenv("TR_NSE_CALENDAR", str(f))
    monkeypatch.delenv("TR_FORECAST_CURRENT", raising=False)
    monkeypatch.delenv("TR_CONTEXT_STUDIES", raising=False)
    monkeypatch.delenv("TR_SYNC_STATUS", raising=False)


def write_issue(journal, origin=ORIGIN, grade="PROSPECTIVE_SHADOW", written=LIVE_WRITTEN, tickers=("AAA.NS", "BBB.NS"), candidate=DS.CANDIDATE):
    led = Ledger(journal / DS.LEDGER)
    for m in DS.MODELS:
        led.append({"kind": "DIST_PREDICTION", "evidence_grade": grade, "candidate_version": candidate, "model": m, "horizon": DS.H, "origin_session": origin, "information_cutoff_session": origin,
                    "written_utc": written, "tickers": list(tickers), "quantiles": [Q[m] for _ in tickers], "target_version": DS.TARGET_VERSION, "weights_sha256": "w" * 64, "data_sha256": "d" * 64,
                    "forecasted_count": len(tickers), "eligible_count": len(tickers)})


def write_outcome(journal, ylog, reasons, origin=ORIGIN, tickers=("AAA.NS", "BBB.NS"), grade="PROSPECTIVE_SHADOW"):
    led = Ledger(journal / DS.OUTCOMES)
    for m in DS.MODELS:
        led.append({"kind": "DIST_OUTCOME", "prediction_chain_key": f"{DS.CANDIDATE}|{origin}|{m}|{DS.H}", "candidate_version": DS.CANDIDATE, "model": m, "horizon": DS.H, "origin_session": origin,
                    "evidence_grade": grade, "n": sum(y is not None for y in ylog), "n_unresolved": sum(y is None for y in ylog), "realised_log_return": list(ylog), "unresolved_reason": list(reasons),
                    "tickers": list(tickers), "cov90": 0.5, "scored_utc": "2026-12-22T13:00:00+00:00"})


def state(journal, value="AVAILABLE", asof="2026-11-21"):
    (journal / DC.DRIFT_FILE).write_text(json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": value, "months_waiting": ["2026-11"], "as_of_ist_date": asof}))


def view(journal, monkeypatch, ticker="AAA", now=NOW):
    monkeypatch.setenv("TR_SHADOW_JOURNAL", str(journal))
    return service.stock_forecast(ticker, now=now)


# ---- I01: sealing -----------------------------------------------------------------------------------------------------------------------------------
def test_two_protected_histories_with_different_outcomes_project_identically(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    for j in (a, b):
        j.mkdir()
        write_issue(j)
        state(j)
    write_outcome(a, [0.30, -0.02], [None, None])                      # AAA far outside, BBB inside
    write_outcome(b, [None, 0.50], ["NO_EXIT_CLOSE", None])            # AAA unresolved, BBB outside: different value, resolution, support and hits
    late = dt.datetime(2026, 12, 23, 6, 0, tzinfo=dt.timezone.utc)    # after the exit: a scored window
    for j in (a, b):
        state(j, asof="2026-12-22")
    va, vb = view(a, monkeypatch, now=late), view(b, monkeypatch, now=late)
    assert json.dumps(va, sort_keys=True) == json.dumps(vb, sort_keys=True)
    h = va["history"][0]
    assert h["issue_class"] == PV.PROTECTED and h["outcome"] is None and h["outcome_visibility"] == "SEALED" and h["lifecycle"] == "EXPIRED"
    assert h["interval90_percent"] == [round((math.exp(Q["D_RISK"][0]) - 1) * 100, 2), round((math.exp(Q["D_RISK"][4]) - 1) * 100, 2)]       # issue-time fields survive
    assert h["written_utc"] == LIVE_WRITTEN and h["entry_session"] == "2026-11-23" and h["exit_session"] == "2026-12-21"
    text = json.dumps(va)
    for forbidden in ("realised", "inside_interval90", "unresolved", "NO_EXIT_CLOSE", "cov90", "matured_origins"):
        assert forbidden not in text
    # the HTTP route and its headers are byte-identical too, and never cacheable
    from app.main import app
    monkeypatch.setattr(service, "_now", lambda: late)
    out = []
    for j in (a, b):
        monkeypatch.setenv("TR_SHADOW_JOURNAL", str(j))
        r = TestClient(app).get("/api/v2/serving/forecast/stock/AAA")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        out.append(r.content)
    assert out[0] == out[1]


def test_a_protected_issue_never_opens_the_outcome_ledger(tmp_path, monkeypatch):
    write_issue(tmp_path)
    write_outcome(tmp_path, [0.3, 0.0], [None, None])
    state(tmp_path)
    monkeypatch.setattr(DS, "stock_outcomes", lambda *a, **k: (_ for _ in ()).throw(AssertionError("outcome ledger opened")))
    assert view(tmp_path, monkeypatch)["history"][0]["outcome_visibility"] == "SEALED"


@pytest.mark.parametrize("grade,written,cls", [("WEIRD", LIVE_WRITTEN, PV.UNCLASSIFIABLE), (None, LIVE_WRITTEN, PV.UNCLASSIFIABLE), ("PROSPECTIVE_SHADOW", "not-a-time", PV.UNCLASSIFIABLE),
                                               (DC.REHEARSAL, LIVE_WRITTEN, PV.UNCLASSIFIABLE),            # a "rehearsal" written after the registration is not historical
                                               ("SHADOW_ENTRY_KNOWN", LIVE_WRITTEN, PV.PROTECTED)])
def test_unknown_or_unclassifiable_issues_are_sealed(tmp_path, monkeypatch, grade, written, cls):
    write_issue(tmp_path, grade=grade, written=written)
    write_outcome(tmp_path, [0.3, 0.0], [None, None])
    state(tmp_path)
    h = view(tmp_path, monkeypatch)["history"][0]
    assert h["issue_class"] == cls and h["outcome"] is None and h["outcome_visibility"] == "SEALED"


def test_an_authorised_historical_rehearsal_stays_labelled_and_useful(tmp_path, monkeypatch):
    write_issue(tmp_path, origin="2025-01-10", grade=DC.REHEARSAL, written="2026-11-22T10:00:00+00:00")       # written AFTER the registration: not historical
    write_outcome(tmp_path, [0.3, 0.0], [None, None], origin="2025-01-10", grade=DC.REHEARSAL)
    assert view(tmp_path, monkeypatch)["history"][0]["issue_class"] == PV.UNCLASSIFIABLE
    j = tmp_path / "pre"
    j.mkdir()
    write_issue(j, origin="2025-01-10", grade=DC.REHEARSAL, written="2026-11-21T10:00:00+00:00")             # before 2026-11-21T14:45:06Z
    write_outcome(j, [0.30, None], [None, "NO_ENTRY_OPEN"], origin="2025-01-10", grade=DC.REHEARSAL)
    h = view(j, monkeypatch)["history"][0]
    assert h["issue_class"] == PV.HISTORICAL and h["outcome_visibility"] == "VISIBLE"
    assert h["outcome"] == {"state": "SCORED", "realised_percent": round((math.exp(0.30) - 1) * 100, 2), "inside_interval90": False, "unresolved_reason": None}
    hb = view(j, monkeypatch, ticker="BBB")["history"][0]
    assert hb["outcome"]["state"] == "UNRESOLVED" and hb["outcome"]["unresolved_reason"] == "NO_ENTRY_OPEN"


def receipt(journal, *, status="DECIDED", sha=None, grade="PROSPECTIVE_SHADOW", origins=(ORIGIN,), name=DC.RECEIPT):
    (journal / name).write_text(json.dumps({"status": status, "contract_sha256": sha or DC.CONTRACT_SHA256, "grade": grade, "counted_origins": list(origins), "decided_utc": "2027-06-14T10:00:00+00:00"}))


@pytest.mark.parametrize("kw", [dict(name=DC.REHEARSAL_RECEIPT), dict(sha="0" * 64), dict(status="WAITING"), dict(grade=DC.REHEARSAL), dict(origins=())])
def test_a_receipt_for_another_scope_unlocks_nothing(tmp_path, monkeypatch, kw):
    write_issue(tmp_path)
    write_outcome(tmp_path, [0.3, 0.0], [None, None])
    state(tmp_path)
    receipt(tmp_path, **kw)
    v = view(tmp_path, monkeypatch)
    assert v["history"][0]["outcome"] is None and v["history"][0]["outcome_visibility"] == "SEALED"
    assert v["projection"]["confirmation_receipt"] == "ABSENT"


def test_hits_are_decided_at_full_precision_before_formatting():
    q = Q["D_RISK"]
    y = q[4] + 1e-7                                                         # rounds to the same 2-decimal percentage as the upper bound
    assert round((math.exp(y) - 1) * 100, 2) == round((math.exp(q[4]) - 1) * 100, 2)
    assert PV.hit90(y, q) is False and PV.hit90(q[4], q) is True and PV.hit90(q[0], q) is True


# ---- I08: verified range state -------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("content,expected", [(None, "UNKNOWN"), (b"{not json", "UNKNOWN"), (b"[]", "UNKNOWN"),
                                              (json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": "OTHER", "state": "AVAILABLE"}).encode(), "UNKNOWN"),
                                              (json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": "MAYBE"}).encode(), "UNKNOWN"),
                                              (json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": "WITHDRAWN", "withdrawn_after_month": "2027-02"}).encode(), "WITHDRAWN"),
                                              (json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": "AVAILABLE"}).encode(), "UNKNOWN"),          # undated
                                              (json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": "AVAILABLE", "as_of_ist_date": "2026-11-05"}).encode(), "UNKNOWN"),   # stale
                                              (json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": "AVAILABLE", "as_of_ist_date": "2026-12-05"}).encode(), "UNKNOWN"),   # future-dated
                                              (json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": "AVAILABLE", "as_of_ist_date": "2026-11-20"}).encode(), "AVAILABLE")])
def test_only_a_verified_available_state_shows_the_range(tmp_path, monkeypatch, content, expected):
    write_issue(tmp_path)
    if content is not None:
        (tmp_path / DC.DRIFT_FILE).write_bytes(content)
    v = view(tmp_path, monkeypatch)
    assert v["projection"]["range_state"]["state"] == expected
    assert (v["distribution"] is not None) == (expected == "AVAILABLE")
    if expected != "AVAILABLE":
        assert v["projection"]["range_state"]["reason"] in v["reasons"]
    assert set(v["projection"]["range_state"]) == {"state", "reason"} and "2027-02" not in json.dumps(v)          # only the state is published
    h = v["history"][0]
    if expected != "AVAILABLE":                                                 # REVIEW FINDING 1: the history must not re-publish a withheld range
        assert h["interval90_percent"] is None and h["interval50_percent"] is None and h["range_withheld"] is True
        assert str(round((math.exp(Q["D_RISK"][4]) - 1) * 100, 2)) not in json.dumps(v)
    else:
        assert h["interval90_percent"] is not None


def test_a_corrupt_state_file_is_never_overwritten_so_withdrawal_cannot_be_lost(tmp_path):
    (tmp_path / DC.DRIFT_FILE).write_bytes(b"{corrupt")
    with pytest.raises(ValueError):
        DC.write_drift_state(tmp_path)
    assert (tmp_path / DC.DRIFT_FILE).read_bytes() == b"{corrupt" and PV.range_state(tmp_path)["state"] == "UNKNOWN"


# ---- I09: per-head clocks ------------------------------------------------------------------------------------------------------------------------
def test_mixed_rank_and_range_origins_each_keep_their_own_clock(tmp_path, monkeypatch):
    write_issue(tmp_path, origin="2026-11-13", written="2026-11-13T13:00:00+00:00", grade="SHADOW_ENTRY_KNOWN")
    state(tmp_path)
    cur = tmp_path / "cur.json"
    cur.write_text(json.dumps({"schema": "TR_FORECAST_CURRENT_V1", "origin_session": ORIGIN, "eligible_count": 2, "rows": [{"ticker": "AAA.NS", "combo_pct": 60.0}]}))
    monkeypatch.setenv("TR_FORECAST_CURRENT", str(cur))
    v = view(tmp_path, monkeypatch)
    assert v["heads"]["ranking"]["origin_session"] == ORIGIN and v["heads"]["distribution"]["origin_session"] == "2026-11-13"
    assert v["heads"]["ranking"]["lifecycle"] == "BEFORE_ENTRY" and v["heads"]["distribution"]["lifecycle"] == "IN_WINDOW"
    assert v["ranking"]["lifecycle"] == "BEFORE_ENTRY" and v["distribution"]["origin_session"] == "2026-11-13"
    assert any("ranking is from origin 2026-11-20 and the return range from origin 2026-11-13" in r for r in v["reasons"])
    assert v["state"] == "AVAILABLE"


def test_a_holiday_delays_expiry_beyond_the_old_28_day_rule(tmp_path, monkeypatch):
    """REPAIRED (audit I09): the old rule expired every forecast 28 calendar days after its origin."""
    write_issue(tmp_path)
    state(tmp_path)
    day29 = dt.datetime(2026, 12, 19, 6, 0, tzinfo=dt.timezone.utc)        # 29 days after 20 Nov; the 20th session (one holiday in between) closes 21 Dec
    v = view(tmp_path, monkeypatch, now=day29)
    assert v["as_of"]["input_age_days"] == 29 and v["heads"]["distribution"]["exit_session"] == "2026-12-21"
    assert v["state"] == "AVAILABLE" and v["heads"]["distribution"]["lifecycle"] == "IN_WINDOW" and v["as_of"]["session_calendar"]["holidays_in_window"] == ["2026-11-24"]
    after = view(tmp_path, monkeypatch, now=dt.datetime(2026, 12, 21, 10, 30, tzinfo=dt.timezone.utc))      # 16:00 IST on the exit day: after the close
    assert after["state"] == "EXPIRED" and after["heads"]["distribution"]["lifecycle"] == "EXPIRED"


def test_feed_staleness_is_reported_apart_from_the_forecast_heads(tmp_path, monkeypatch):
    write_issue(tmp_path)
    state(tmp_path)
    v = view(tmp_path, monkeypatch)
    assert v["feed_freshness"] is None and "lifecycle" in v["heads"]["distribution"]           # no sync-status file configured: no claim either way


def test_a_rehearsal_record_in_a_live_journal_or_a_broken_chain_is_never_historical(tmp_path, monkeypatch):
    write_issue(tmp_path)                                                                        # a live record ...
    write_issue(tmp_path, origin="2025-01-10", grade=DC.REHEARSAL, written="2026-11-10T10:00:00+00:00")      # ... and a self-declared rehearsal beside it
    write_outcome(tmp_path, [0.3, 0.0], [None, None], origin="2025-01-10", grade=DC.REHEARSAL)
    state(tmp_path)
    h = {x["origin_session"]: x for x in view(tmp_path, monkeypatch)["history"]}
    assert h["2025-01-10"]["issue_class"] == PV.UNCLASSIFIABLE and h["2025-01-10"]["outcome"] is None
    j = tmp_path / "broken"
    j.mkdir()
    write_issue(j, origin="2025-01-10", grade=DC.REHEARSAL, written="2026-11-10T10:00:00+00:00")
    lines = (j / DS.LEDGER).read_text().splitlines()
    (j / DS.LEDGER).write_text("\n".join([lines[1], lines[0], *lines[2:]]) + "\n")                 # reordered: the chain no longer verifies
    state(j)
    assert view(j, monkeypatch)["history"][0]["issue_class"] == PV.UNCLASSIFIABLE


def test_an_unreadable_outcome_ledger_degrades_only_the_visible_outcome_cells(tmp_path, monkeypatch):
    write_issue(tmp_path, origin="2025-01-10", grade=DC.REHEARSAL, written="2026-11-10T10:00:00+00:00")
    state(tmp_path)
    (tmp_path / DS.OUTCOMES).write_text("{half a line")
    monkeypatch.setattr(DS, "stock_outcomes", lambda *a, **k: (_ for _ in ()).throw(ValueError("truncated")))
    v = view(tmp_path, monkeypatch)
    assert v["state"] == "EXPIRED" and v["distribution"] is not None and v["history"][0]["outcome"]["state"] == "UNKNOWN" and v["history"][0]["interval90_percent"] is not None
    (tmp_path / "outcomes.ndjson").write_text("{broken price journal")                         # the price journal's own ledger broken: the range view is unaffected
    assert view(tmp_path, monkeypatch)["distribution"] is not None


def test_a_replay_example_from_the_live_window_is_never_served(tmp_path, monkeypatch):
    for origin, shown in (("2026-01-05", True), ("2026-11-20", False), ("2027-01-08", False)):
        s, e = tmp_path / "s.json", tmp_path / f"e{origin}.json"
        s.write_text(json.dumps({"schema": "TR_REPLAY_SUMMARY_V1"}))
        e.write_text(json.dumps({"schema": "TR_REPLAY_EXAMPLE_V1", "ticker": "AAA.NS", "origin_session": origin}))
        monkeypatch.setenv("TR_REPLAY_SUMMARY", str(s))
        monkeypatch.setenv("TR_REPLAY_EXAMPLE", str(e))
        r = service._replay_view("AAA.NS")
        assert (r["example"] is not None) == shown and (r["example_origin"] == origin) == shown
