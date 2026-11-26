"""the issuance deadline is enforced AT THE JOURNAL WRITE by every emitter: after it nothing is appended and the abstention is explicit; before it behaviour is unchanged; the refresh step never reports OK for it."""
from __future__ import annotations

import datetime as dt
import json
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from app.forecast import distshadow as DS
from app.forecast import earnings as EA
from app.forecast import earnshadow as ES
from app.forecast import longrun as LR
from app.forecast import panelfeat as PF
from app.forecast import riskshadow as RS
from app.forecast import shadow as SH
from tests.test_earnshadow import COLS, ORIGIN, _feat, history
from tests.test_longrun import _panel
from tests.test_riskshadow import cut as rcut
from tests.test_riskshadow import make_panel, origins_for
from tests.test_shadow import FROZEN, _cut, _early

PAST = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
FUTURE = dt.datetime(2100, 1, 1, tzinfo=dt.timezone.utc)


def test_issuance_closed_uses_the_real_clock():
    assert SH.issuance_closed(None) is False and SH.issuance_closed(FUTURE) is False and SH.issuance_closed(PAST) is True


@pytest.fixture
def price_world(monkeypatch):
    monkeypatch.setattr(LR, "DEV_START", "2019-06-01")
    monkeypatch.setattr(LR, "MIN_COHORT", 40)
    full = _panel(n=80, d=1100, seed=6, signal=6.0)
    past = _cut(full, 1000)
    return past, PF.compute(past)


def test_the_price_candidates_write_nothing_after_the_deadline(price_world, tmp_path):
    past, feat = price_world
    late = SH.emit(past, feat, FROZEN, "p" * 64, tmp_path / "late", 999, horizons=(20,), now=_early(past, 999), deadline=PAST)
    assert late["abstained"] == "ISSUANCE_DEADLINE_PASSED" and late["records_written"] == 0 and not (tmp_path / "late" / "predictions.ndjson").exists()
    ok = SH.emit(past, feat, FROZEN, "p" * 64, tmp_path / "ok", 999, horizons=(20,), now=_early(past, 999), deadline=FUTURE)
    assert ok["records_written"] == 6 and "abstained" not in ok


def test_the_risk_and_distribution_candidates_write_nothing_after_the_deadline(monkeypatch, tmp_path):
    monkeypatch.setattr(LR, "MIN_COHORT", 40)
    full = make_panel(D=720, N=40, seed=3)
    past = rcut(full, 600)
    el = np.ones(past.close.shape, dtype=bool)
    origin = 599
    early = dt.datetime.fromisoformat(past.dates[origin]).replace(hour=14, tzinfo=dt.timezone.utc)
    r = RS.emit(past, el, origins_for(600), tmp_path / "r", origin, "p" * 64, now=early, deadline=PAST)
    d = DS.emit(past, el, origins_for(600), tmp_path / "d", origin, "p" * 64, now=early, deadline=PAST)
    assert r["abstained"] == d["abstained"] == "ISSUANCE_DEADLINE_PASSED" and r["records_written"] == d["records_written"] == 0
    assert not (tmp_path / "d" / DS.LEDGER).exists() and not (tmp_path / "r" / "risk-predictions.ndjson").exists()
    assert DS.emit(past, el, origins_for(600), tmp_path / "d2", origin, "p" * 64, now=early, deadline=FUTURE)["records_written"] == 4
    assert RS.emit(past, el, origins_for(600), tmp_path / "r2", origin, "p" * 64, now=early, deadline=FUTURE)["records_written"] == 4


def test_the_earnings_candidate_writes_nothing_after_the_deadline(price_world, tmp_path):
    past, _ = price_world
    recs = []
    for k in range(60):
        recs += history(sym=f"S{k}", start=(2021, 3), n=14, growth=0.05 + 0.002 * k, profit=100 + k)
    f38, cov = _feat(past, recs)
    late = ES.emit(past, f38, cov, recs, FROZEN, "q" * 64, tmp_path / "late", ORIGIN, now=_early(past, ORIGIN), cols=COLS, fill_neutral=EA.FEATURES, deadline=PAST)
    assert late["abstained"] == "ISSUANCE_DEADLINE_PASSED" and late["records_written"] == 0 and not (tmp_path / "late" / "predictions.ndjson").exists()
    ok = ES.emit(past, f38, cov, recs, FROZEN, "q" * 64, tmp_path / "ok", ORIGIN, now=_early(past, ORIGIN), cols=COLS, fill_neutral=EA.FEATURES, deadline=FUTURE)
    assert ok["records_written"] == 5


def test_shadow_run_reads_the_deadline_from_the_environment(monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
    import shadow_run as SRN
    monkeypatch.delenv("TR_ISSUE_DEADLINE_UTC", raising=False)
    assert SRN.issue_deadline() is None
    monkeypatch.setenv("TR_ISSUE_DEADLINE_UTC", "2026-11-30T03:00:00+00:00")
    assert SRN.issue_deadline() == dt.datetime(2026, 11, 30, 3, 0, tzinfo=dt.timezone.utc)
    monkeypatch.setenv("TR_ISSUE_DEADLINE_UTC", "garbage")
    assert SRN.issue_deadline() is None


def test_the_journal_step_is_never_ok_when_the_deadline_passed_during_the_run(monkeypatch, tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
    import refresh_all as RA
    (tmp_path / "long-2026").mkdir()
    monkeypatch.setattr(RA, "RESEARCH", tmp_path)
    out = json.dumps({"origin": "2026-11-27", "records_written": 8, "deadline_passed": True, "abstained": "ISSUANCE_DEADLINE_PASSED"}, indent=1)
    monkeypatch.setattr(RA.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="origin x\n" + out, stderr=""))
    r = RA.step_journal()
    assert r.status == "STALE" and "deadline passed" in r.error and r.last_event_time == "2026-11-27"


# ---- the timeline of a record and informational notes -----------------------------------------------------------------------------------------------------------------------------------------------------
from app.forecast import timeline as TL
from app.forecast import tradingcal as TC


def test_the_timeline_separates_origin_data_cutoff_freeze_issuance_and_first_entry():
    cal = TC.from_rows([{"date": "2026-12-25"}])
    t = TL.build("2026-12-24", cal, {"prices_last_fetch_utc": "2026-12-24T14:00:00Z"}, "2026-11-20T06:57:54+00:00", [{"id": "amendment", "registered_utc": "2026-11-21T21:09:31+00:00"}])
    assert t["origin_close_ist"] == "2026-12-24T15:30+05:30" and t["first_entry_open_ist"] == "2026-12-28T09:15+05:30" and t["first_entry_open_basis"] == "exchange calendar"
    assert TL.build("2027-03-25", cal)["first_entry_open_basis"].startswith("weekday rule")
    v = TL.issuance_view(t, "2026-12-24", "2026-12-26T21:33:06+00:00", cal)
    assert v["issued_ist"] == "2026-12-27T03:03+05:30" and v["issued_hours_before_entry"] == 30.2 and v["recorded_in_record"] is True and v["not_recorded"] == []
    old = TL.issuance_view(None, "2026-11-20", "2026-11-21T21:33:06+00:00", TC.from_rows([{"date": "2026-11-24"}]))
    assert old["first_entry_open_ist"] == "2026-11-23T09:15+05:30" and old["issued_hours_before_entry"] == 30.2 and old["not_recorded"] == ["data_cutoff_utc", "candidate_frozen_utc"]


def test_latest_fetch_and_registered_utc_read_the_manifests(tmp_path):
    (tmp_path / "m.ndjson").write_text('{"fetched_utc": "2026-11-21T14:52:55+00:00"}\n\n{"fetched_utc": "2026-11-20T01:00:00+00:00"}\nnot json\n')
    assert TL.latest_fetch(tmp_path / "m.ndjson") is None                                  # a damaged line makes the whole manifest unreadable: no guessed cutoff
    (tmp_path / "m.ndjson").write_text('{"fetched_utc": "2026-11-21T14:52:55+00:00"}\n\n{"fetched_utc": "2026-11-20T01:00:00+00:00"}\n')
    assert TL.latest_fetch(tmp_path / "m.ndjson") == "2026-11-21T14:52:55+00:00" and TL.latest_fetch(tmp_path / "missing") is None
    (tmp_path / "p.json").write_text(json.dumps({"registered_utc": "2026-11-20T06:57:54+00:00"}))
    assert TL.registered_utc(tmp_path / "p.json") == "2026-11-20T06:57:54+00:00" and TL.registered_utc(tmp_path / "none.json") is None


def test_an_informational_note_excludes_nothing_while_an_ordinary_note_still_does(price_world, tmp_path):
    from app.forecast.hindcast import Ledger
    past, feat = price_world
    SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, 999, horizons=(20,), now=_early(past, 999))
    led = Ledger(tmp_path / "predictions.ndjson")
    led.append({"kind": "NOTE", "about_origin_session": past.dates[999], "exclude": False, "text": "pipeline parser changed after the candidate's registration (amendment registered before issuance)"})
    assert SH.status(tmp_path)["predictions_prospective"] == 6
    led.append({"kind": "NOTE", "about_origin_session": past.dates[999], "text": "records excluded"})
    assert SH.status(tmp_path)["predictions_prospective"] == 0
