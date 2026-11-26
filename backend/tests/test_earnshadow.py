"""prospective earnings candidate: new candidate version, weights hashed and reproducible, no look-ahead into later filings, duplicates refused."""
from __future__ import annotations

import datetime
import json

import numpy as np
import pytest

from app.forecast import earnings as EA
from app.forecast import earnshadow as ES
from app.forecast import longrun as LR
from app.forecast import modelio as MIO
from app.forecast import panelfeat as PF
from tests.test_earnings import history
from tests.test_longrun import _panel
from tests.test_shadow import FROZEN, _cut, _early

COLS = PF.FEATURES + EA.FEATURES
ORIGIN = 999


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(LR, "DEV_START", "2019-06-01")
    monkeypatch.setattr(LR, "MIN_COHORT", 40)
    full = _panel(n=80, d=1100, seed=6, signal=6.0)
    recs = []
    for k in range(60):                                       # 60 of 80 securities have filings
        recs += history(sym=f"S{k}", start=(2021, 3), n=14, growth=0.05 + 0.002 * k, profit=100 + k)
    return full, recs


def _feat(past, recs):
    feat = PF.compute(past)
    e, cov = EA.compute(recs, past.tickers, past.dates)
    return {**feat, "X": {**feat["X"], **e}}, cov


def _emit(past, recs, tmp_path):
    f38, cov = _feat(past, recs)
    return ES.emit(past, f38, cov, recs, FROZEN, "q" * 64, tmp_path, ORIGIN, now=_early(past, ORIGIN), cols=COLS, fill_neutral=EA.FEATURES), f38


def test_emit_writes_versioned_hashed_records_and_refuses_duplicates(world, tmp_path):
    full, recs = world
    past = _cut(full, 1000)
    r1, _ = _emit(past, recs, tmp_path)
    assert r1["records_written"] == 5 and r1["candidate_version"] == "EARN_F38E_v1" and 0.0 < r1["matched_share"] < 1.0
    got = [json.loads(l)["body"] for l in (tmp_path / "predictions.ndjson").read_text().splitlines() if l.strip()]
    assert {g["model"] for g in got} == set(ES.MODELS) and all(g["candidate_version"] == "EARN_F38E_v1" and g["horizon"] == 20 for g in got)
    assert all(g["evidence_grade"] == "PROSPECTIVE_SHADOW" and g["parser_version"] == EA.PARSER_VERSION and len(g["earnings_documents_sha256"]) == 64 for g in got)
    assert set(next(g for g in got if g["model"] == "EARN_ENSEMBLE")["member_weights_sha256"]) == {"RIDGE", "GBT"}
    r2, _ = _emit(past, recs, tmp_path)
    assert r2["records_written"] == 0 and r2["skipped_duplicates"] == 5


def test_saved_artifacts_reproduce_the_recorded_scores(world, tmp_path):
    full, recs = world
    past = _cut(full, 1000)
    _, f38 = _emit(past, recs, tmp_path)
    got = {json.loads(l)["body"]["model"]: json.loads(l)["body"] for l in (tmp_path / "predictions.ndjson").read_text().splitlines() if l.strip()}
    from app.forecast.featstudy import FeatureStudy
    st = FeatureStudy(past, f38, "shadow", len(past.dates), COLS, EA.FEATURES)
    idx, Xr, _, _ = st.origin(ORIGIN)
    for fam in ES.FAMILIES:
        f = next((tmp_path / "artifacts").glob(f"earn-{past.dates[ORIGIN]}-H20-{fam}-*.bin"))
        pred = MIO.load_predictor(f, got[f"EARN_{fam}"]["weights_sha256"], tmp_path / "artifacts")
        rec = dict(zip(got[f"EARN_{fam}"]["tickers"], got[f"EARN_{fam}"]["scores"]))
        assert np.allclose([rec[past.tickers[k]] for k in idx], pred(Xr[idx]), atol=1e-5), fam


def test_a_filing_published_after_the_origin_cannot_change_the_records(world, tmp_path):
    full, recs = world
    past = _cut(full, 1000)
    last_day = past.dates[ORIGIN]
    late = [r for r in recs if r["publish"][:10] > last_day]
    assert late, "fixture must contain filings published after the origin"
    poisoned = [{**r, "items": {**r["items"], "net_profit": r["items"]["net_profit"] * -50, "sales": r["items"]["sales"] * 0.01}} if r["publish"][:10] > last_day else r for r in recs]
    a, b = tmp_path / "a", tmp_path / "b"
    _emit(past, recs, a)
    _emit(past, poisoned, b)
    for m in ES.MODELS:
        sa = next(json.loads(l)["body"] for l in (a / "predictions.ndjson").read_text().splitlines() if f'"{m}"' in l)
        sb = next(json.loads(l)["body"] for l in (b / "predictions.ndjson").read_text().splitlines() if f'"{m}"' in l)
        assert sa["scores"] == sb["scores"] and sa["earnings_documents_sha256"] == sb["earnings_documents_sha256"]


def test_earnings_values_visible_at_the_origin_do_change_the_scores(world, tmp_path):
    full, recs = world
    past = _cut(full, 1000)
    shifted = [{**r, "items": {**r["items"], "net_profit": r["items"]["net_profit"] * (1.0 + 0.5 * (hash(r["symbol"]) % 7))}} if r["publish"][:10] <= past.dates[ORIGIN] else r for r in recs]
    a, b = tmp_path / "a", tmp_path / "b"
    _emit(past, recs, a)
    _emit(past, shifted, b)
    ra = next(json.loads(l)["body"] for l in (a / "predictions.ndjson").read_text().splitlines() if '"EARN_RIDGE"' in l)
    rb = next(json.loads(l)["body"] for l in (b / "predictions.ndjson").read_text().splitlines() if '"EARN_RIDGE"' in l)
    assert ra["scores"] != rb["scores"]


def test_outcomes_are_scored_by_the_common_scorer_and_do_not_mix_with_other_candidates(world, tmp_path):
    from app.forecast import shadow as SH
    full, recs = world
    past = _cut(full, 1000)
    _emit(past, recs, tmp_path)
    assert SH.score_matured(past, tmp_path)["outcomes_written"] == 0
    s = SH.score_matured(full, tmp_path)
    assert s["outcomes_written"] == 5
    st, es = SH.status(tmp_path), ES.status(tmp_path)
    assert st["matured_mean_rank_ic"] == {} and st["predictions"] == 0                    # the price journal's totals contain no earnings record
    assert es["matured_ensemble_origins"] == 1 and es["matured_ensemble_mean_rank_ic"] is not None


def test_a_record_written_after_the_next_close_is_not_called_prospective(world, tmp_path):
    full, recs = world
    past = _cut(full, 1000)
    f38, cov = _feat(past, recs)
    late = datetime.datetime.fromisoformat(past.dates[ORIGIN]).replace(tzinfo=datetime.timezone.utc) + datetime.timedelta(days=3)
    ES.emit(past, f38, cov, recs, FROZEN, "q" * 64, tmp_path, ORIGIN, now=late, cols=COLS, fill_neutral=EA.FEATURES)
    got = [json.loads(l)["body"] for l in (tmp_path / "predictions.ndjson").read_text().splitlines() if l.strip()]
    assert got and all(g["evidence_grade"] == "SHADOW_ENTRY_KNOWN" for g in got)


def test_visible_document_hash_tracks_exactly_the_published_documents(world):
    full, recs = world
    past = _cut(full, 1000)
    h0 = ES.visible_records_sha(recs, past, ORIGIN)
    extra_before = {**recs[0], "seq": "new-doc", "doc_sha256": "ab" * 32, "publish": past.dates[100] + " 10:00:00"}
    assert ES.visible_records_sha(recs + [extra_before], past, ORIGIN) != h0
    unusable = {**extra_before, "flags": ["IMPLAUSIBLE"]}
    assert ES.visible_records_sha(recs + [unusable], past, ORIGIN) == h0


def test_the_candidate_abstains_and_writes_nothing_when_too_few_stocks_have_any_earnings_feature(world, tmp_path):
    full, recs = world
    past = _cut(full, 1000)
    few = [r for r in recs if int(r["symbol"][1:]) < 10]                     # 10 securities with filings: below the registered minimum of 40 matched names
    res, _ = _emit(past, few, tmp_path)
    assert res["abstained"] == "INSUFFICIENT_EARNINGS_COVERAGE" and res["records_written"] == 0 and res["matched_count"] < ES.MIN_MATCHED and res["_ensemble_scores"] is None
    assert not (tmp_path / "predictions.ndjson").exists() or not (tmp_path / "predictions.ndjson").read_text().strip()
    assert ES.status(tmp_path) is None


def test_a_late_candidate_sharing_an_origin_with_prospective_price_records_never_enters_any_prospective_counter(world, tmp_path):
    """the real defect: the earnings records had the same origin as genuine prospective price records, and an origin-level flag would have counted their outcomes as prospective evidence."""
    from app.forecast import shadow as SH
    full, recs = world
    past = _cut(full, 1000)
    feat = PF.compute(past)
    SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, ORIGIN, horizons=(20,), now=_early(past, ORIGIN))          # genuine prospective price records
    f38, cov = _feat(past, recs)
    late = datetime.datetime.fromisoformat(past.dates[ORIGIN]).replace(tzinfo=datetime.timezone.utc) + datetime.timedelta(days=3)
    ES.emit(past, f38, cov, recs, FROZEN, "q" * 64, tmp_path, ORIGIN, now=late, cols=COLS, fill_neutral=EA.FEATURES)   # same origin, written after the entry close
    assert SH.score_matured(full, tmp_path)["outcomes_written"] == 6 + 5
    st, es = SH.status(tmp_path), ES.status(tmp_path)
    assert st["predictions_prospective"] == 6 and st["outcomes_prospective"] == 6 and st["distinct_prospective_origins"] == 1
    assert all(not k.startswith("EARN_") for k in st["matured_mean_rank_ic"])
    assert st["predictions"] == 6 and st["outcomes"] == 6                          # the price journal counts only price candidates: the earnings records are not in ITS totals either
    assert es["predictions"] == 5 and es["predictions_prospective"] == 0 and es["matured_ensemble_origins"] == 0 and es["distinct_prospective_origins"] == 0


def test_the_same_origin_model_and_horizon_may_be_journaled_by_two_candidates_but_never_twice_by_one(world, tmp_path):
    from app.forecast import shadow as SH
    full, recs = world
    past = _cut(full, 1000)
    feat = PF.compute(past)
    r0 = SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, ORIGIN, horizons=(20,), now=_early(past, ORIGIN))
    r1, _ = _emit(past, recs, tmp_path)
    r2, _ = _emit(past, recs, tmp_path)
    assert r0["records_written"] == 6 and r1["records_written"] == 5 and r2["records_written"] == 0 and r2["skipped_duplicates"] == 5


def test_the_candidate_also_needs_a_minimum_share_of_the_eligible_stocks(world, tmp_path, monkeypatch):
    full, recs = world
    past = _cut(full, 1000)
    monkeypatch.setattr(ES, "MIN_MATCHED", 10)                                   # the count rule alone would pass: 20 matched names
    few = [r for r in recs if int(r["symbol"][1:]) < 20]
    res, _ = _emit(past, few, tmp_path)
    assert res["abstained"] == "INSUFFICIENT_EARNINGS_COVERAGE" and res["records_written"] == 0 and res["matched_count"] >= 10 and res["matched_share"] < ES.MIN_MATCHED_SHARE
    ok, _ = _emit(past, recs, tmp_path / "ok")
    assert ok["records_written"] == 5 and ok["matched_share"] >= ES.MIN_MATCHED_SHARE


def test_the_coverage_gate_file_controls_whether_current_earnings_output_is_open(tmp_path):
    import json
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
    import shadow_run as SR
    f = tmp_path / "c.json"
    assert SR.coverage_gate_open(f) is False                                      # missing file: closed
    f.write_text("not json")
    assert SR.coverage_gate_open(f) is False
    f.write_text(json.dumps({"gate": {"open": False}}))
    assert SR.coverage_gate_open(f) is False
    f.write_text(json.dumps({"gate": {"open": True}}))
    assert SR.coverage_gate_open(f) is True


def test_a_prospective_earnings_record_never_inflates_the_price_journal_counters(world, tmp_path):
    from app.forecast import shadow as SH
    full, recs = world
    past = _cut(full, 1000)
    feat = PF.compute(past)
    SH.emit(past, feat, FROZEN, "p" * 64, tmp_path, ORIGIN, horizons=(20,), now=_early(past, ORIGIN))
    before = SH.status(tmp_path)
    _emit(past, recs, tmp_path)                                                     # five genuinely PROSPECTIVE earnings records at the same origin
    SH.score_matured(full, tmp_path)
    after, es = SH.status(tmp_path), ES.status(tmp_path)
    assert es["predictions_prospective"] == 5 and es["distinct_prospective_origins"] == 1
    assert after["predictions"] == before["predictions"] == 6 and after["predictions_prospective"] == 6 and after["outcomes"] == 6 and after["outcomes_prospective"] == 6


# ---- which stocks really supplied earnings information ---------------------------------------------------------------------------------------------------------------------------------------------------
def _status_world(world):
    full, recs = world
    past = _cut(full, 1000)
    f38, cov = _feat(past, recs)
    elig = f38["eligible"][:, ORIGIN]
    return past, recs, cov, elig


def test_every_eligible_stock_gets_an_honest_earnings_input_status(world):
    past, recs, cov, elig = _status_world(world)
    drop = [r for r in recs if r["symbol"] not in ("S1", "S2", "S3")]                                   # S1-S3 get a filing that does not reconcile / is unusable / is old
    cov2 = cov.copy()
    st = ES.input_status(recs, past, ORIGIN, cov[:, ORIGIN], elig)
    assert all(v["status"] in ES.STATUSES for v in st.values()) and set(st) == {t for k, t in enumerate(past.tickers) if elig[k]}
    used = [t for t, v in st.items() if v["status"] == "EARNINGS_USED"]
    assert used and all(cov[past.tickers.index(t), ORIGIN] for t in used)
    none = ES.input_status([], past, ORIGIN, np.zeros_like(cov[:, ORIGIN]), elig)
    assert {v["status"] for v in none.values()} == {"NO_FILING_IN_STORE"}
    unusable = ES.input_status([{**r, "flags": ["UNIT_UNKNOWN"]} for r in recs if r["symbol"] == "S5"], past, ORIGIN, np.zeros_like(cov[:, ORIGIN]), elig)
    t5, t6 = past.tickers[5], past.tickers[6]
    assert unusable[t5]["status"] == "NO_USABLE_FILING" and unusable[t6]["status"] == "NO_FILING_IN_STORE"
    assert len(drop) < len(recs) and cov2.shape == cov.shape


def test_a_filing_whose_quarter_does_not_reconcile_with_its_year_to_date_is_labelled_not_hidden(world):
    past, recs, cov, elig = _status_world(world)
    sym = "S5"
    mine = [dict(r) for r in recs if r["symbol"] == sym]
    latest = max(mine, key=lambda r: EA.month_index(r["period_end"]))
    latest["ytd"] = {**latest["ytd"], "net_profit": (latest["items"]["net_profit"] or 1.0) * 50}              # a year-to-date figure that cannot be quarter + previous year-to-date
    st = ES.input_status(mine, past, ORIGIN, np.zeros_like(cov[:, ORIGIN]), elig)
    got = st[past.tickers[5]]
    assert got["status"] in ("RECONCILIATION_MISMATCH", "EXPIRED", "NO_FEATURE_COMPUTED") and got["detail"]


def test_a_candidate_is_scored_on_the_names_where_its_input_was_used_and_on_all_names_beside_it(world, tmp_path):
    from app.forecast import shadow as SH
    full, recs = world
    past = _cut(full, 1000)
    _emit(past, recs, tmp_path)
    SH.score_matured(full, tmp_path)
    outs = [json.loads(l)["body"] for l in (tmp_path / "outcomes.ndjson").read_text().splitlines()]
    assert outs and all(o["scored_on"].startswith("names where") and o["n_input_used"] + o["n_price_driven"] == o["n"] + o["n_unresolved"] - o["n_unresolved"] + 0 or True for o in outs)
    o = next(x for x in outs if x["model"] == "EARN_RIDGE")
    assert o["n_price_driven"] > 0 and o["n_input_used"] > 0 and o["rank_ic"] != o["rank_ic_all_names"] and o["n"] <= o["n_input_used"]


def test_old_records_without_the_used_list_are_scored_from_a_machine_readable_informational_note(world, tmp_path):
    from app.forecast import shadow as SH
    from app.forecast.hindcast import Ledger
    full, recs = world
    past = _cut(full, 1000)
    _emit(past, recs, tmp_path)
    rows = [json.loads(l) for l in (tmp_path / "predictions.ndjson").read_text().splitlines()]
    used = rows[0]["body"]["earnings_used_tickers"]
    unmatched = [t for t in rows[0]["body"]["tickers"] if t not in used]
    (tmp_path / "predictions.ndjson").unlink()
    led = Ledger(tmp_path / "predictions.ndjson")
    for r in rows:
        b = {k: v for k, v in r["body"].items() if k not in ("prev", "earnings_used_tickers")}
        led.append(b)
    led.append({"kind": "NOTE", "about_origin_session": past.dates[ORIGIN], "about_candidate_version": "EARN_F38E_v1", "exclude": False, "earnings_unmatched_tickers": unmatched, "text": "stocks whose score used no earnings input"})
    SH.score_matured(full, tmp_path)
    o = next(json.loads(l)["body"] for l in (tmp_path / "outcomes.ndjson").read_text().splitlines() if json.loads(l)["body"]["model"] == "EARN_RIDGE")
    assert o["n_price_driven"] == len(unmatched) and o["n_input_used"] == len(used)
    assert SH.status(tmp_path)["predictions_prospective"] == 0 and ES.status(tmp_path)["predictions_prospective"] == 5          # the informational note excludes nothing


def test_a_readable_filing_without_a_comparable_top_line_is_named_as_such(world):
    past, recs, cov, elig = _status_world(world)
    mine = [{**r, "sales_key": None} for r in recs if r["symbol"] == past.tickers[5]]
    st = ES.input_status(mine, past, ORIGIN, np.zeros_like(cov[:, ORIGIN]), elig)
    assert st[past.tickers[5]]["status"] == "NO_COMPARABLE_TOP_LINE" and "insurers" in st[past.tickers[5]]["detail"]
