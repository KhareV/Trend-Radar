"""the per-stock research view: every state explicit (AVAILABLE, EXPIRED, NOT_IN_RESEARCH_UNIVERSE, UNAVAILABLE), quantiles shown as percent returns that match the journal, immutable older forecasts with matured outcomes, no forbidden fields."""
from __future__ import annotations

import datetime as dt
import json
import math

import numpy as np
import pytest
from fastapi import HTTPException

from app.api import serving_routes
from app.forecast import distshadow as DS
from app.forecast import longrun as LR
from app.forecast import service
from tests.test_distshadow import ORIGIN, early
from tests.test_riskshadow import cut, make_panel, origins_for

N0 = ORIGIN + 1


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(LR, "MIN_COHORT", 40)
    full = make_panel(D=720, N=40, seed=3)
    past = cut(full, N0)
    el = np.ones(past.close.shape, dtype=bool)
    journal = tmp_path / "shadow"
    DS.emit(past, el, origins_for(N0), journal, ORIGIN, "p" * 64, now=early(past, ORIGIN))
    cur = {"schema": "TR_FORECAST_CURRENT_V1", "status": "RESEARCH_ONLY", "origin_session": past.dates[ORIGIN], "eligible_count": 40, "evidence_grade": "PROSPECTIVE_SHADOW",
           "rows": [{"ticker": t, "combo_pct": 10.0 + k, "ensemble_pct": 50.0, "v1_pct": 40.0, "risk_pct": 70.0, "earnings_context": None} for k, t in enumerate(past.tickers[:30])]}     # only 30 stocks have a ranking row
    f = tmp_path / "current.json"
    f.write_text(json.dumps(cur))
    (journal / "range-state.json").write_text(json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": "AVAILABLE", "as_of_ist_date": past.dates[ORIGIN]}))     # a verified, current drift state: the range may be shown
    monkeypatch.setenv("TR_SHADOW_JOURNAL", str(journal))
    monkeypatch.setenv("TR_FORECAST_CURRENT", str(f))
    monkeypatch.delenv("TR_CONTEXT_STUDIES", raising=False)
    return full, past, journal, f


def _now(past, extra_days=1):
    d = dt.date.fromisoformat(past.dates[ORIGIN]) + dt.timedelta(days=extra_days)
    return dt.datetime(d.year, d.month, d.day, 12, 0, tzinfo=dt.timezone.utc)


def test_a_covered_stock_shows_rank_distribution_dates_and_evidence(env):
    _, past, journal, _ = env
    out = service.stock_forecast("s3", now=_now(past))
    assert out["state"] == "AVAILABLE" and out["ticker"] == "S3.NS" and out["reasons"] == []
    rec = next(json.loads(l)["body"] for l in (journal / DS.LEDGER).read_text().splitlines() if json.loads(l)["body"]["model"] == "D_RISK")
    k = rec["tickers"].index("S3.NS")
    assert out["distribution"]["return_percent"] == [round((math.exp(x) - 1) * 100, 2) for x in rec["quantiles"][k]]
    d = out["distribution"]
    assert d["status"] == "EXPERIMENTAL" and d["interval90_percent"] == [d["return_percent"][0], d["return_percent"][4]] and d["return_percent"] == sorted(d["return_percent"])
    assert d["history_baseline_percent"] and d["evidence_grade"] == "PROSPECTIVE_SHADOW" and len(d["weights_sha256"]) == 64 and "percent return" in d["units"]
    a = out["as_of"]
    assert a["origin_session"] == past.dates[ORIGIN] and a["input_age_days"] == 1 and a["horizon_sessions"] == 20 and a["entry_not_before"] > a["origin_session"] and a["exit_about"] > a["entry_not_before"]
    assert a["forecast_created_utc"] and a["eligible_count"] == 40 and a["distribution_forecasted_count"] == 40
    assert out["ranking"]["status"] == "RESEARCH_ONLY" and out["ranking"]["combo_pct"] == 13.0 and "not an expected return" in out["ranking"]["meaning"]
    assert out["evidence"]["validated"] is False and out["evidence"]["prospective"]["distribution_journal"]["distinct_prospective_origins"] == 1
    assert len(out["history"]) == 1 and out["history"][0]["outcome"] is None and out["history"][0]["outcome_visibility"] == "SEALED"
    text = json.dumps(out).lower()
    assert "expected_return" not in text and "price_target" not in text and "buy" not in out and "probability_up" not in text


def test_a_stock_with_a_distribution_but_no_ranking_row_is_still_available_and_says_so(env):
    _, past, _, _ = env
    out = service.stock_forecast("S35.NS", now=_now(past))                         # outside the 30 ranking rows, inside the 40 journaled distributions
    assert out["state"] == "AVAILABLE" and out["ranking"] is None and out["distribution"] is not None


def test_a_missing_distribution_is_an_explicit_missing_input_not_a_default(env):
    _, past, journal, _ = env
    (journal / DS.LEDGER).unlink()
    out = service.stock_forecast("S3", now=_now(past))
    assert out["state"] == "AVAILABLE" and out["distribution"] is None and out["ranking"] is not None and any("no return distribution" in r for r in out["reasons"])


def test_an_expired_forecast_is_labelled_expired(env):
    _, past, journal, _ = env
    (journal / "range-state.json").write_text(json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": "AVAILABLE", "as_of_ist_date": _now(past, 40).date().isoformat()}))
    out = service.stock_forecast("S3", now=_now(past, 40))
    assert out["state"] == "EXPIRED" and any("exit date has passed" in r for r in out["reasons"]) and out["distribution"] is not None


def test_unknown_stock_and_missing_sources_are_explicit_states(env, monkeypatch):
    _, past, _, _ = env
    unknown = service.stock_forecast("ZZZ.NS", now=_now(past))
    assert unknown["state"] == "NOT_IN_RESEARCH_UNIVERSE" and unknown["ranking"] is None and unknown["distribution"] is None and unknown["history"] == []
    monkeypatch.delenv("TR_SHADOW_JOURNAL")
    monkeypatch.delenv("TR_FORECAST_CURRENT")
    assert service.stock_forecast("S3", now=_now(past))["state"] == "UNAVAILABLE"


@pytest.mark.parametrize("bad", ["", "../etc/passwd", "A B", "X" * 40, "a;b", "S3.BO"])
def test_invalid_tickers_are_refused(bad):
    with pytest.raises(ValueError):
        service.stock_forecast(bad)
    with pytest.raises(HTTPException):
        serving_routes.forecast_stock(bad)


def test_a_scored_live_record_stays_sealed_and_the_public_view_does_not_change(env):
    """REPAIRED (audit I01): before 2026-11-24 the page showed the realised return and hit of every scored live record of the registered study."""
    full, past, journal, _ = env
    before = service.stock_forecast("S3", now=_now(past))
    DS.score(cut(full, ORIGIN + DS.H + 1), journal)
    after = service.stock_forecast("S3", now=_now(past))
    assert before == after                                                       # scoring a live record changes nothing the public can see
    h1 = after["history"][0]
    assert h1["issue_class"] == "PROTECTED_PRE_RECEIPT" and h1["outcome_visibility"] == "SEALED" and h1["outcome"] is None
    assert "matured_origins_prospective" not in json.dumps(after) and after["evidence"]["prospective"]["distribution_journal"]["performance"].startswith("sealed")


def test_the_universe_lists_every_ranked_stock_and_the_route_matches_the_service(env):
    _, past, _, _ = env
    u = service.research_universe()
    assert u["eligible_count"] == 30 and {r["ticker"] for r in u["rows"]} == set(past.tickers[:30]) and set(u["rows"][0]) == {"ticker", "combo_pct", "risk_pct"}
    assert serving_routes.forecast_universe() == u
    monkeypatch_env = pytest.MonkeyPatch()
    try:
        monkeypatch_env.delenv("TR_FORECAST_CURRENT")
        assert serving_routes.forecast_universe() == {"schema": "TR_FORECAST_UNIVERSE_V1", "origin_session": None, "eligible_count": 0, "rows": []}      # no ranking yet: an empty list, never a 404
    finally:
        monkeypatch_env.undo()
    (env[2] / "range-state.json").write_text(json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": "AVAILABLE", "as_of_ist_date": service._now().astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30))).date().isoformat()}))
    live = serving_routes.forecast_stock("S3")                                      # the route uses the real clock: a 2023 synthetic origin is long expired, and says so
    assert live["state"] == "EXPIRED" and live["ticker"] == "S3.NS" and live["distribution"] is not None


def test_a_ranking_file_above_the_old_cap_is_still_read(env, monkeypatch, tmp_path):
    rows = [{"ticker": f"T{k}.NS", "combo_pct": 1.0, "ensemble_pct": 1.0, "v1_pct": 1.0, "risk_pct": 1.0, "earnings_context": None, "pad": "x" * 400} for k in range(900)]
    f = tmp_path / "big.json"
    f.write_text(json.dumps({"schema": "TR_FORECAST_CURRENT_V1", "origin_session": "2026-01-02", "eligible_count": 900, "rows": rows}))
    assert f.stat().st_size > 200_000
    monkeypatch.setenv("TR_FORECAST_CURRENT", str(f))
    assert service.research_universe()["eligible_count"] == 900


def test_the_latest_official_policy_event_is_context_with_its_provenance_and_no_extra_fields(env, monkeypatch, tmp_path):
    _, past, _, _ = env
    assert service.stock_forecast("S3", now=_now(past))["context_event"] is None                  # no event file: no card, nothing invented
    doc = {"schema": "TR_FED_RATE_EVENTS_V1", "source": "https://www.federalreserve.gov/monetarypolicy/openmarket.htm", "first_seen_utc": "2026-11-21T14:49:00+00:00", "last_checked_utc": "2026-11-21T14:49:00+00:00", "secret": "x",
           "events": [{"effective_date": "2023-07-27", "announcement_date": "2023-07-26", "announcement_quality": "SCHEDULED_MEETING_CONFIRMED", "change_bp": 25, "range_low": 5.25, "range_high": 5.5, "buy": True},
                      {"effective_date": "2026-09-17", "announcement_date": "2026-09-16", "announcement_quality": "SCHEDULED_MEETING_CONFIRMED", "change_bp": -25, "range_low": 3.5, "range_high": 3.75},
                      {"effective_date": "2027-01-01", "announcement_date": "2026-12-31", "announcement_quality": "UNVERIFIED_ANNOUNCEMENT_DATE", "change_bp": None, "range_low": None, "range_high": None}]}
    f = tmp_path / "fed.json"
    f.write_text(json.dumps(doc))
    monkeypatch.setenv("TR_FED_EVENTS", str(f))
    ev = service.stock_forecast("S3", now=_now(past))["context_event"]
    assert ev["effective_date"] == "2026-09-17" and ev["change_bp"] == -25.0 and ev["range_low"] == 3.5 and ev["announcement_quality"] == "SCHEDULED_MEETING_CONFIRMED"      # the newest EXACT event; the row without a figure is ignored
    assert ev["first_seen_locally_utc"].startswith("2026-11-21") and "not a surprise" in ev["label"] and "secret" not in json.dumps(ev) and "buy" not in json.dumps(ev)
    f.write_text('{"schema": "wrong"}')
    assert service.stock_forecast("S3", now=_now(past))["context_event"] is None


def test_a_stock_without_enough_history_for_the_baseline_says_so_instead_of_hiding_the_comparison(env):
    _, past, journal, _ = env
    recs = [json.loads(l) for l in (journal / DS.LEDGER).read_text().splitlines()]
    k = next(i for i, r in enumerate(recs) if r["body"]["model"] == "B_HIST")
    victim = recs[k]["body"]["tickers"].index("S7.NS")
    # rebuild the ledger without S7's own-history row (a recent listing): the range exists, the comparison cannot
    from app.forecast.hindcast import Ledger
    (journal / DS.LEDGER).unlink()
    led = Ledger(journal / DS.LEDGER)
    for r in recs:
        b = {k2: v for k2, v in r["body"].items() if k2 != "prev"}
        if b["model"] == "B_HIST":
            b["tickers"] = [t for i, t in enumerate(b["tickers"]) if i != victim]
            b["quantiles"] = [q for i, q in enumerate(b["quantiles"]) if i != victim]
        led.append(b)
    out = service.stock_forecast("S7", now=_now(past))
    assert out["state"] == "AVAILABLE" and out["distribution"]["history_baseline_percent"] is None and any("too little history" in x for x in out["reasons"])
    assert service.stock_forecast("S3", now=_now(past))["reasons"] == []


def test_the_latest_filed_quarter_is_context_with_its_age_and_missing_context_says_so(env, tmp_path, monkeypatch):
    _, past, _, f = env
    cur = json.loads(f.read_text())
    cur["rows"][3]["earnings_context"] = {"period_end": "30-Sep-2023", "published": "2023-10-30", "basis": "CONSOLIDATED", "rev_yoy": 0.12, "np_yoy": -0.3, "margin": 0.08, "loss": 1, "secret": "x"}
    f.write_text(json.dumps(cur))
    out = service.stock_forecast("S3", now=_now(past))["ranking"]
    origin = dt.date.fromisoformat(past.dates[ORIGIN])
    assert out["earnings_context"] == {"period_end": "30-Sep-2023", "published": "2023-10-30", "basis": "CONSOLIDATED", "rev_yoy": 0.12, "np_yoy": -0.3, "margin": 0.08, "loss": 1.0}
    assert out["earnings_context_age_days"] == (origin - dt.date(2023, 10, 30)).days
    none = service.stock_forecast("S4", now=_now(past))["ranking"]
    assert none["earnings_context"] is None and none["earnings_context_age_days"] is None


def test_the_panel_data_carries_the_five_moments_and_names_what_an_older_record_does_not_store(env):
    _, past, journal, _ = env
    t = service.stock_forecast("S3", now=_now(past))["as_of"]["timeline"]
    assert t["recorded_in_record"] is False and t["not_recorded"] == ["data_cutoff_utc", "candidate_frozen_utc"] and t["origin_close_ist"].endswith("15:30+05:30")
    assert t["issued_hours_before_entry"] > 0 and t["first_entry_open_ist"] > t["origin_close_ist"] and t["first_entry_open_basis"].startswith("weekday rule")
    recs = [json.loads(l) for l in (journal / DS.LEDGER).read_text().splitlines()]
    from app.forecast.hindcast import Ledger
    (journal / DS.LEDGER).unlink()
    led = Ledger(journal / DS.LEDGER)
    for r in recs:
        b = {k: v for k, v in r["body"].items() if k != "prev"}
        b["timeline"] = {"origin_close_ist": "2023-01-02T15:30+05:30", "first_entry_open_ist": "2099-01-03T09:15+05:30", "first_entry_open_basis": "exchange calendar", "data_cutoff_utc": {"prices_last_fetch_utc": "2023-01-02T11:00:00Z", "filings_last_fetch_utc": None},
                         "candidate_frozen_utc": "2022-12-01T00:00:00+00:00", "pipeline_amendments_utc": [{"id": "amendment-1", "registered_utc": "2022-12-30T00:00:00+00:00"}]}
        led.append(b)
    t2 = service.stock_forecast("S3", now=_now(past))["as_of"]["timeline"]
    assert t2["recorded_in_record"] is True and t2["not_recorded"] == [] and t2["data_cutoff_utc"]["prices_last_fetch_utc"] == "2023-01-02T11:00:00Z" and t2["pipeline_amendments_utc"][0]["id"] == "amendment-1"


def test_the_view_states_whether_the_forecast_can_be_replayed_from_retained_inputs(env):
    _, past, journal, _ = env
    a = service.stock_forecast("s3", now=_now(past))["as_of"]
    assert a["replay_status"]["status"] == "PREDATES_RETENTION" and "price-data-versions" in a["replay_status"]["detail"]          # a record without retention fields makes no claim of replayability


def test_the_stock_page_plans_entry_and_exit_on_the_exchange_calendar(tmp_path, monkeypatch):
    import json as _json
    from app.forecast import service as SV
    cal = tmp_path / "nse-holidays.json"
    cal.write_text(_json.dumps({"schema": "TR_NSE_CALENDAR_V1", "years_covered": [2026], "cm_holidays": [{"date": "2026-11-24", "description": "Guru Nanak Jayanti"}]}))
    monkeypatch.setenv("TR_NSE_CALENDAR", str(cal))
    import datetime as _dt
    from app.forecast import publicview as PV
    now = _dt.datetime(2026, 11, 21, 12, 0, tzinfo=_dt.timezone.utc)
    w = PV.head("2026-11-20", now)
    assert (w["entry_session"], w["exit_session"], w["calendar_basis"], w["lifecycle"]) == ("2026-11-23", "2026-12-21", "EXCHANGE_CALENDAR", "BEFORE_ENTRY")
    monkeypatch.setenv("TR_NSE_CALENDAR", str(tmp_path / "absent.json"))
    assert PV.head("2026-11-20", now)["calendar_basis"] == "WEEKDAY_RULE"
    assert SV.STOCK_SCHEMA == "TR_STOCK_FORECAST_V2"
