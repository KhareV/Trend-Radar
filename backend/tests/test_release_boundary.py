"""Release boundary of the public projection after the single confirmation decision (2026-11-25 boundary review). A disposable journal holds 27 Friday
issues (one NOTE-excluded, so the selector counts 26), a manual midweek issue after the first Friday, one midweek issue before it, one late midweek issue
between the last two Fridays; every record is scored; the GENUINE receipt is written by distconfirm.confirm. Only the 26 counted origins may disclose
outcomes; midweek and excluded rows stay withheld because the contract is silent on them (decision recorded in IMPLEMENTATION_RECEIPT_20261124.md).
Invented identities and prices only (the confirmation tests' builder)."""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pytest

from app.forecast import distconfirm as DC
from app.forecast import distshadow as DS
from app.forecast import publicview as PV
from app.forecast import service
from app.forecast import tradingcal as TC
from app.forecast.hindcast import Ledger
from tests.test_distconfirm import AFTER, DATES, FRIDAYS, Z, build, issue, world

T = "S5.NS"


@pytest.fixture(autouse=True)
def weekday_calendar(monkeypatch, tmp_path):
    monkeypatch.setattr(DC, "exchange_calendar", lambda: TC.WEEKDAY_ONLY)
    f = tmp_path / "cal.json"                                     # the stock view's own calendar: weekdays only for 2026-2027 (no holiday)
    f.write_text(json.dumps({"schema": "TR_NSE_CALENDAR_V1", "years_covered": [2026, 2027], "cm_holidays": []}))
    monkeypatch.setenv("TR_NSE_CALENDAR", str(f))
    for k in ("TR_FORECAST_CURRENT", "TR_CONTEXT_STUDIES", "TR_SYNC_STATUS", "TR_REPLAY_SUMMARY", "TR_REPLAY_EXAMPLE"):
        monkeypatch.delenv(k, raising=False)


def scenario(journal):
    p = world(N=40, seed=4)
    excluded = FRIDAYS[25]
    led = build(journal, p, weeks=27)                                                       # 27 Fridays + the builder's midweek (a Wednesday after FRIDAYS[0])
    names = list(p.tickers)
    s20 = 0.01 * np.sqrt(20)
    q = np.tile(s20 * Z, (len(names), 1))
    tick = {m: names for m in DS.MODELS}
    quant = {m: q for m in DS.MODELS}
    early_mid = DATES[DATES.index(FRIDAYS[0]) - 2]                                          # a Wednesday BEFORE the first counted Friday
    late_mid = DATES[DATES.index(FRIDAYS[25]) + 3]                                          # a Wednesday between the last two Fridays
    fit = {"fit_origin_session": FRIDAYS[0], "fit_age_sessions": 0, "refit_cadence_sessions": DS.REFIT_SESSIONS, "sessions_since_prior_fit": None}
    issue(led, journal, early_mid, quant, tick, fit, eligible=len(names))
    issue(led, journal, late_mid, quant, tick, fit, eligible=len(names))
    Ledger(journal / "predictions.ndjson").append({"kind": "NOTE", "about_origin_session": excluded, "about_candidate_version": DS.CANDIDATE, "text": "invented exclusion", "written_utc": f"{excluded}T13:00:00+00:00"})
    DS.score(p, journal)                                                                    # every record, counted or not, gets an outcome in the ledger
    DC.capture_vintages(p, journal)
    rec = DC.confirm(journal, now=AFTER)                                                    # the genuine, immutable receipt
    (journal / DC.DRIFT_FILE).write_text(json.dumps({"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": "AVAILABLE", "as_of_ist_date": AFTER.date().isoformat()}))
    builder_mid = DATES[DATES.index(FRIDAYS[0]) + 3]
    return {"receipt": rec, "excluded": excluded, "early_mid": early_mid, "late_mid": late_mid, "builder_mid": builder_mid, "counted": set(rec["counted_origins"])}


def test_only_the_26_counted_origins_disclose_after_a_valid_receipt(tmp_path, monkeypatch):
    sc = scenario(tmp_path)
    assert sc["receipt"]["status"] == "DECIDED" and len(sc["counted"]) == 26 and sc["excluded"] not in sc["counted"]
    assert {sc["early_mid"], sc["late_mid"], sc["builder_mid"]}.isdisjoint(sc["counted"]) and sc["early_mid"] < min(sc["counted"]) < sc["builder_mid"] < sc["late_mid"] < max(sc["counted"])
    rs = PV.receipt_scope(tmp_path, AFTER)
    assert rs is not None and rs["counted"] == frozenset(sc["counted"])
    rows = PV.history(tmp_path, T, AFTER, limit=100, receipt=rs)
    by = {r["origin_session"]: r for r in rows}
    assert len(rows) == 27 + 3
    visible = {o for o, r in by.items() if r["outcome_visibility"] == "VISIBLE"}
    assert visible == sc["counted"]                                                          # exactly the counted origins
    for o in (sc["early_mid"], sc["builder_mid"], sc["late_mid"], sc["excluded"]):
        assert by[o]["issue_class"] == PV.PROTECTED and by[o]["outcome"] is None              # withheld: the contract is silent on them
    assert all(by[o]["issue_class"] == PV.RELEASED and by[o]["outcome"]["state"] in ("SCORED", "UNRESOLVED") for o in sc["counted"])
    # through the public API (8 newest rows): the excluded Friday and the late midweek issue stay sealed beside released counted weeks
    monkeypatch.setenv("TR_SHADOW_JOURNAL", str(tmp_path))
    api = service.stock_forecast(T, now=AFTER)
    shown = {r["origin_session"]: r["outcome_visibility"] for r in api["history"]}
    assert api["projection"]["confirmation_receipt"] == "PRESENT" and len(shown) == 8
    assert shown[sc["excluded"]] == "SEALED" and shown[sc["late_mid"]] == "SEALED"
    assert all(v == "VISIBLE" for o, v in shown.items() if o in sc["counted"])
    # REGRESSION: the 24 Nov rule (origin <= last counted origin) released every one of the four withheld rows
    assert all(o <= max(sc["counted"]) for o in (sc["early_mid"], sc["builder_mid"], sc["late_mid"], sc["excluded"]))


@pytest.mark.parametrize("mutate", ["duplicate", "one_short", "foreign_date", "non_iso", "early", "future"])
def test_a_receipt_that_is_not_exactly_the_decided_sample_releases_nothing(tmp_path, monkeypatch, mutate):
    sc = scenario(tmp_path)
    raw = json.loads((tmp_path / DC.RECEIPT).read_text())
    days = list(raw["counted_origins"])
    if mutate == "duplicate":
        days[-1] = days[0]                                                                   # 26 entries, one date twice
    elif mutate == "one_short":
        days = days[:-1]
    elif mutate == "foreign_date":
        days[-1] = sc["late_mid"]                                                            # 26 distinct dates, but not the journal's selection
    elif mutate == "non_iso":
        days[0] = days[0].replace("-", "/")
    elif mutate == "early":
        raw["decided_utc"] = "2027-06-13T12:00:00+00:00"
    elif mutate == "future":
        raw["decided_utc"] = "2027-08-01T12:00:00+00:00"
    raw["counted_origins"] = days
    (tmp_path / DC.RECEIPT).unlink()
    (tmp_path / DC.RECEIPT).write_text(json.dumps(raw))
    assert PV.receipt_scope(tmp_path, AFTER) is None
    rows = PV.history(tmp_path, T, AFTER, limit=100, receipt=PV.receipt_scope(tmp_path, AFTER))
    assert all(r["outcome_visibility"] == "SEALED" for r in rows)
    monkeypatch.setenv("TR_SHADOW_JOURNAL", str(tmp_path))
    assert service.stock_forecast(T, now=AFTER)["projection"]["confirmation_receipt"] == "ABSENT"


def test_the_holiday_discrepancy_between_issuance_grade_and_displayed_entry_is_pinned(tmp_path, monkeypatch):
    """KNOWN DISCREPANCY (kept; live grades preserved): distshadow grades a record against entry_open_utc, a WEEKDAY rule that ignores exchange
    holidays, while the page plans entry on the exchange calendar. A Monday origin before a Tuesday holiday: the grade's entry is Tuesday 09:15 IST,
    the displayed entry Wednesday. A record written on the holiday is therefore graded SHADOW_ENTRY_KNOWN (never counted: conservative) while the page
    says its entry has not opened yet."""
    f = tmp_path / "hol.json"
    f.write_text(json.dumps({"schema": "TR_NSE_CALENDAR_V1", "years_covered": [2026], "cm_holidays": [{"date": "2026-11-24", "description": "holiday"}]}))
    monkeypatch.setenv("TR_NSE_CALENDAR", str(f))
    assert DS.entry_open_utc("2026-11-23") == dt.datetime(2026, 11, 24, 3, 45, tzinfo=dt.timezone.utc)
    written = dt.datetime(2026, 11, 24, 10, 0, tzinfo=dt.timezone.utc)                     # 15:30 IST on the holiday
    grade = "PROSPECTIVE_SHADOW" if written < DS.entry_open_utc("2026-11-23") else "SHADOW_ENTRY_KNOWN"
    assert grade == "SHADOW_ENTRY_KNOWN"                                                    # the issuer's own rule (distshadow.emit), unchanged
    h = PV.head("2026-11-23", written)
    assert h["entry_session"] == "2026-11-25" and h["lifecycle"] == "BEFORE_ENTRY" and h["holidays_in_window"] == ["2026-11-24"]
