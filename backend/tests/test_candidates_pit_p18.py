"""P18 archive-level adversarial cases: strong baseline rejection without spending the locked window, and point-in-time backfill."""
from dataclasses import replace
from datetime import timedelta

import pytest

from app.research import archive_builders as B
from app.research.candidates import service as S
from app.research.candidates.contracts import CandidateError, CandidateSpec
from app.research.candidates.panel import Panel, load_data
from tests import p15_world as W, p18_world as PW


def test_a_candidate_the_strong_baseline_beats_is_rejected_and_the_locked_window_stays_untouched(tmp_path):
    w = PW.candidate_world(tmp_path, signal=3.0)                       # persistent latent quality: the rank-mean baseline already captures it
    eid = S.register(w.lab, w.archive, w.spec_dict())["study_id"]
    S.lock(w.lab, w.archive, eid)
    v = S.search(w.lab, w.archive, eid)
    assert v["state"] == "REJECTED_AT_SELECTION" and v["adoption_state"] == "REJECTED" and v["selection"]["selected"] is None
    assert v["selection"]["reasons"] and v["test_status"] == "LOCKED_UNTOUCHED" and v["model_id"] is None
    with pytest.raises(CandidateError) as raised:
        S.run_test(w.lab, w.archive, eid)
    assert raised.value.code == "NO_VALID_CANDIDATE" and not w.lab.records(eid, "TEST_STARTED")
    assert S.list_studies(w.lab)["studies"][0]["adoption_state"] == "REJECTED" and v["production"] == {"scoring_method": "legacy_v1", "changed": False}
    assert S.list_models(w.lab, w.archive, _no_ops(tmp_path))["models"] == []
    assert all(t["status"] == "COMPLETED" for t in v["trials"]) and len(v["trials"]) == 3                      # the failed attempts stay visible


def _no_ops(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    from app.research.candidates.monitor import OpsStore
    store = OpsStore(create_engine(f"sqlite:///{tmp_path / 'o.sqlite'}", poolclass=NullPool), lambda: W.after_close(1))
    store.upgrade()
    return store


def test_a_price_revision_archived_later_changes_outcomes_but_never_the_inputs_known_at_the_cutoff(tmp_path):
    w = PW.candidate_world(tmp_path, signal=1.0)
    spec = CandidateSpec.model_validate(w.spec_dict())
    before = Panel(load_data(w.archive, spec), spec)
    raw30, raw245, label29 = before.date(30).raw["lst_l05"], before.date(245).raw["lst_l05"], dict(before.labels(29))
    w.clock.now = w.archive_as_of - timedelta(hours=1)
    k = 290                                                              # a vendor revises L05's close on session 290 - published only after session 500
    c = round(w.closes[k][5] * 4.0, 9)                                # becomes the new 252-session high, so high_proximity visibly changes once known
    day = w.session_days[k]
    revised = replace(W.bar("lst_l05", k, c, revision="r2", available_at=W.close_utc(w.session_days[500]) + timedelta(minutes=60)), session_date=day, observed_at=W.close_utc(day))      # the p15 helper's own calendar differs from this world's
    w.commit("PRICE_BARS", B.bar_records([revised]), "bars-revision")
    w.clock.now = w.archive_as_of + timedelta(days=1)
    after = Panel(load_data(w.archive, spec), spec)
    assert after.date(30).raw["lst_l05"] == raw30                                                        # revision unknown at the decision cutoff: inputs unchanged
    assert after.date(245).raw["lst_l05"] != raw245                                                      # known by session 505: inputs may use it
    assert after.labels(29)["lst_l05"] != label29["lst_l05"]                                             # outcomes are realised data as the archive holds them
