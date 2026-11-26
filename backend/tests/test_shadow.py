"""Prospective shadow journal: duplicates refused, outcomes only after maturity, predictions never edited, truncation-proof anchors."""
from __future__ import annotations

import datetime
import json

import numpy as np
import pytest

from app.forecast import longrun as LR
from app.forecast import panelfeat as PF
from app.forecast import shadow as SH
from app.forecast.hindcast import verify_ledger
from app.forecast.longhist import LongPanel
from tests.test_longrun import _panel

FROZEN = {"sha256": "f" * 64, "chosen": {"RIDGE": {"setting": {"lam": 1.0}}, "ELASTICNET": {"setting": {"alpha": 0.01, "l1": 0.5}}, "GBT": {"setting": {"leaf": 4, "lr": 0.1, "iters": 20}},
                                           "NN3": {"setting": {"h1": 8, "h2": 4, "l2": 1e-4, "epochs": 2}}}, "ensemble_members": ["RIDGE", "GBT"]}


def _early(p, origin):
    """A write time just after the origin close and before the next session's close."""
    d = datetime.date.fromisoformat(p.dates[origin])
    return datetime.datetime(d.year, d.month, d.day, 14, 0, tzinfo=datetime.timezone.utc)


def _cut(p: LongPanel, d: int) -> LongPanel:
    return LongPanel(p.dates[:d], p.tickers, p.open[:, :d], p.high[:, :d], p.low[:, :d], p.close[:, :d], p.raw_close[:, :d], p.volume[:, :d], p.bench[:d], p.bench500[:d], p.first_valid)


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(LR, "DEV_START", "2019-06-01")
    monkeypatch.setattr(LR, "MIN_COHORT", 40)
    full = _panel(n=80, d=1100, seed=6, signal=6.0)
    return full


def test_emit_refuses_duplicates_scores_only_matured_and_never_edits(world, tmp_path):
    full = world
    d0 = 1000
    past = _cut(full, d0)
    feat = PF.compute(past)
    origin = d0 - 1
    r1 = SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, origin, horizons=(5, 20), now=_early(past, origin))
    assert r1["records_written"] == 12 and r1["skipped_duplicates"] == 0
    r2 = SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, origin, horizons=(5, 20), now=_early(past, origin))
    assert r2["records_written"] == 0 and r2["skipped_duplicates"] == 12
    # nothing has matured yet on the past panel
    s0 = SH.score_matured(past, tmp_path)
    assert s0["outcomes_written"] == 0 and s0["pending"] == 12
    # the future arrives: H5 and H20 matured in the full panel (origin + 21 < 1100)
    s1 = SH.score_matured(full, tmp_path)
    assert s1["outcomes_written"] == 12 and s1["pending"] == 0
    assert SH.score_matured(full, tmp_path)["outcomes_written"] == 0           # idempotent
    ok, _, n = verify_ledger(tmp_path / "predictions.ndjson")
    assert ok and n == 12
    ok2, _, n2 = verify_ledger(tmp_path / "outcomes.ndjson")
    assert ok2 and n2 == 12
    st = SH.status(tmp_path)
    assert st["predictions"] == 12 and st["outcomes"] == 12 and st["matured_mean_rank_ic"]["RIDGE/H20"]["n"] == 1


def test_a_prediction_record_carries_the_audit_hashes_and_only_past_information(world, tmp_path):
    full = world
    past = _cut(full, 1000)
    feat = PF.compute(past)
    SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, 999, horizons=(20,), now=_early(past, 999))
    rec = json.loads((tmp_path / "predictions.ndjson").read_text().splitlines()[0])["body"]
    assert rec["evidence_grade"] == "PROSPECTIVE_SHADOW" and rec["frozen_sha256"] == FROZEN["sha256"] and rec["prereg_sha256"] == "p" * 64
    assert rec["data_sha256"] == SH.data_hash(past, 999) and rec["information_cutoff_session"] == past.dates[999]
    # re-adjusted history changes the data hash, so it is detectable
    q = _cut(full, 1000)
    q.close[0, 500] *= 1.01
    assert SH.data_hash(q, 999) != rec["data_sha256"]


def test_a_tampered_journal_is_detected(world, tmp_path):
    past = _cut(world, 1000)
    SH.emit(past, PF.compute(past), FROZEN, "p" * 64, tmp_path, 999, horizons=(20,))
    f = tmp_path / "predictions.ndjson"
    lines = f.read_text().splitlines()
    rec = json.loads(lines[0])
    rec["body"]["scores"][0] = 99.0
    f.write_text("\n".join([json.dumps(rec)] + lines[1:]) + "\n")
    assert verify_ledger(f)[0] is False


def test_origin_must_be_the_last_session_and_late_writes_are_not_called_prospective(world, tmp_path):
    full = world
    past = _cut(full, 1000)
    feat = PF.compute(past)
    with pytest.raises(ValueError):
        SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, 990, horizons=(20,), now=_early(past, 990))   # an earlier origin: its outcome is already known
    late = datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc)
    SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, 999, horizons=(20,), now=late)
    rec = json.loads((tmp_path / "predictions.ndjson").read_text().splitlines()[0])["body"]
    assert rec["evidence_grade"] == "SHADOW_ENTRY_KNOWN"


def test_a_partial_last_bar_is_refused_and_not_scored(world, tmp_path):
    past = _cut(world, 1000)
    q = LongPanel(past.dates, past.tickers, past.open.copy(), past.high.copy(), past.low.copy(), past.close.copy(), past.raw_close, past.volume, past.bench, past.bench500, past.first_valid)
    q.close[:, 999] = np.nan
    with pytest.raises(ValueError):
        SH.emit(q, PF.compute(past), FROZEN, "p" * 64, tmp_path, 999, horizons=(20,), now=_early(past, 999))


def test_v1_and_the_preregistered_combination_are_journaled_when_v1_scores_are_given(world, tmp_path):
    full = world
    past = _cut(full, 1000)
    feat = PF.compute(past)
    origin = 999
    rng = np.random.default_rng(2)
    v1 = rng.standard_normal(len(past.tickers))
    v1[:5] = np.nan
    r = SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, origin, horizons=(20,), now=_early(past, origin), v1_scores=v1)
    rows = {b["model"]: b for b in SH._read(tmp_path / "predictions.ndjson")}
    assert {"V1", "COMBO_ENS_V1", "ENSEMBLE"} <= set(rows) and r["records_written"] == 8
    combo, ens, v1r = rows["COMBO_ENS_V1"], rows["ENSEMBLE"], rows["V1"]
    names = set(combo["tickers"])
    assert not names & {past.tickers[k] for k in range(5)}                      # names v1 cannot score are not in the combination
    e = dict(zip(ens["tickers"], ens["scores"]))
    v = dict(zip(v1r["tickers"], v1r["scores"]))
    both = sorted(names)
    from scipy.stats import rankdata
    ref = rankdata([e[t] for t in both]) + rankdata([v[t] for t in both])
    got = np.array([dict(zip(combo["tickers"], combo["scores"]))[t] for t in both])
    assert np.corrcoef(ref, got)[0, 1] > 0.999                                  # equal-weight rank average


def test_records_carry_weight_hashes_and_the_saved_artifact_reproduces_the_scores(world, tmp_path):
    from app.forecast import modelio as MIO
    past = _cut(world, 1000)
    feat = PF.compute(past)
    origin = 999
    SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, origin, horizons=(20,), now=_early(past, origin))
    recs = [json.loads(l)["body"] for l in (tmp_path / "predictions.ndjson").read_text().splitlines() if l.strip()]
    by = {r["model"]: r for r in recs if r.get("kind") == "PREDICTION"}
    assert all("weights_sha256" in by[m] for m in ("RIDGE", "ELASTICNET", "GBT", "NN3"))
    assert set(by["ENSEMBLE"]["member_weights_sha256"]) == {"RIDGE", "GBT"} and "weights_sha256" not in by["V1"] if "V1" in by else True
    st = LR.Study(past, feat, "shadow", len(past.dates))
    idx, Xr, _, _ = st.origin(origin)
    for m in ("RIDGE", "ELASTICNET", "GBT", "NN3"):
        f = next((tmp_path / "artifacts").glob(f"rank-{past.dates[origin]}-H20-{m}-*.bin"))
        pred = MIO.load_predictor(f, by[m]["weights_sha256"], tmp_path / "artifacts")
        got = dict(zip(by[m]["tickers"], by[m]["scores"]))
        want = pred(Xr[idx])
        assert np.allclose([got[past.tickers[k]] for k in idx], want, atol=1e-5), m


def test_chain_key_keeps_the_legacy_form_and_a_candidate_version_never_collides():
    base = {"origin_session": "2026-11-19", "model": "RIDGE", "horizon": 20}
    assert SH.chain_key(base) == "2026-11-19|RIDGE|20"
    assert SH.chain_key({**base, "candidate_version": "EARN_F38E_v1"}) == "EARN_F38E_v1|2026-11-19|RIDGE|20"
    assert SH.chain_key({**base, "candidate_version": "A"}) != SH.chain_key({**base, "candidate_version": "B"}) != SH.chain_key(base)


def test_an_outcome_inherits_the_grade_of_its_prediction_so_late_records_never_become_prospective_evidence(world, tmp_path):
    full = world
    past = _cut(full, 1000)
    feat = PF.compute(past)
    origin = 999
    late = datetime.datetime.fromisoformat(past.dates[origin]).replace(tzinfo=datetime.timezone.utc) + datetime.timedelta(days=3)
    SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, origin, horizons=(5,), now=late)
    assert SH.score_matured(full, tmp_path)["outcomes_written"] == 6
    outs = [json.loads(l)["body"] for l in (tmp_path / "outcomes.ndjson").read_text().splitlines() if l.strip()]
    assert outs and all(o["evidence_grade"] == "SHADOW_ENTRY_KNOWN" and o["target_version"] == "Y_CC_v1" for o in outs)
    st = SH.status(tmp_path)
    assert st["outcomes"] == 6 and st["outcomes_prospective"] == 0 and st["matured_mean_rank_ic"] == {} and st["distinct_prospective_origins"] == 0


def test_a_ledger_note_can_be_scoped_to_one_candidate_or_cover_every_candidate_at_the_origin(world, tmp_path):
    from app.forecast.hindcast import Ledger
    full = world
    past = _cut(full, 1000)
    feat = PF.compute(past)
    origin = 999
    SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, origin, horizons=(5,), now=_early(past, origin))
    SH.score_matured(full, tmp_path)
    assert SH.status(tmp_path)["predictions_prospective"] == 6 and SH.status(tmp_path)["outcomes_prospective"] == 6
    ledger = Ledger(tmp_path / "predictions.ndjson")
    ledger.append({"kind": "NOTE", "about_origin_session": past.dates[origin], "about_candidate_version": "SOME_OTHER_CANDIDATE", "text": "scoped to another candidate"})
    assert SH.status(tmp_path)["predictions_prospective"] == 6                      # a note about another candidate does not touch these records
    ledger.append({"kind": "NOTE", "about_origin_session": past.dates[origin], "text": "every candidate at this origin"})
    st = SH.status(tmp_path)
    assert st["predictions_prospective"] == 0 and st["outcomes_prospective"] == 0 and st["distinct_prospective_origins"] == 0
    assert st["predictions"] == 6 and st["outcomes"] == 6                           # nothing is deleted, only classified
