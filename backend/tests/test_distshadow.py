"""named-stock return-distribution journal (candidate DIST_RISK_v1): hashed reproducible weights, no look-ahead, entry-open grading, explicit abstention, outcomes that inherit the grade and keep missing prices explicit."""
from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace

import numpy as np
import pytest

from app.forecast import distshadow as DS
from app.forecast import longrun as LR
from app.forecast import riskshadow as RS
from app.forecast.hindcast import verify_ledger
from tests.test_riskshadow import cut, make_panel, origins_for

D = 720
N0 = 600                                                      # the "live" panel ends at session N0 - 1; sessions after it are the future
ORIGIN = N0 - 1


def early(p, origin):
    d = dt.date.fromisoformat(p.dates[origin])
    return dt.datetime(d.year, d.month, d.day, 14, 0, tzinfo=dt.timezone.utc)                  # origin evening: before the next open


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(LR, "MIN_COHORT", 40)
    full = make_panel(D=D, N=40, seed=3)
    past = cut(full, N0)
    return full, past, np.ones(past.close.shape, dtype=bool), origins_for(N0)


def _emit(past, el, origins, tmp_path, now=None):
    return DS.emit(past, el, origins, tmp_path, ORIGIN, "p" * 64, now=now or early(past, ORIGIN))


def test_emit_writes_one_hashed_ordered_record_per_model_and_refuses_duplicates(world, tmp_path):
    _, past, el, origins = world
    r1 = _emit(past, el, origins, tmp_path)
    assert r1["records_written"] == 4 and r1["grade"] == "PROSPECTIVE_SHADOW" and r1["forecasted"] == 40
    r2 = _emit(past, el, origins, tmp_path)
    assert r2["records_written"] == 0 and r2["skipped_duplicates"] == 4
    ok, _, n = verify_ledger(tmp_path / DS.LEDGER)
    assert ok and n == 4
    recs = [json.loads(l)["body"] for l in (tmp_path / DS.LEDGER).read_text().splitlines()]
    assert {r["model"] for r in recs} == set(DS.MODELS) and all(r["candidate_version"] == "DIST_RISK_v1" and r["target_version"] == "Y_EXEC_LOG_v1" and r["horizon"] == 20 for r in recs)
    assert all(len(r["weights_sha256"]) == 64 and "T03:45" in r["planned_entry_not_before_utc"] for r in recs)
    q = np.array(next(r for r in recs if r["model"] == "D_RISK")["quantiles"])
    assert q.shape == (40, 5) and (np.diff(q, axis=1) > 0).all()                         # a valid distribution: strictly increasing quantiles
    h = next(r for r in recs if r["model"] == "B_HIST")
    assert len(h["tickers"]) <= 40 and (np.diff(np.array(h["quantiles"]), axis=1) >= 0).all()


def test_the_saved_weights_reproduce_every_recorded_quantile_after_a_restart(world, tmp_path):
    _, past, el, origins = world
    _emit(past, el, origins, tmp_path)
    recs = [json.loads(l)["body"] for l in (tmp_path / DS.LEDGER).read_text().splitlines()]
    art = DS.load_artifact(tmp_path / "artifacts" / recs[0]["weights_file"], recs[0]["weights_sha256"])      # a fresh process: nothing but the file, its recorded hash and the pinned panel
    out = DS.quantiles_from(art["risk_params"], art["standardised_quantiles"], RS.Built(past), el, DS.exec_log_returns(past.close, past.open), ORIGIN)
    for r in recs:
        got = out[r["model"]][[past.tickers.index(t) for t in r["tickers"]]]
        assert np.allclose(got, np.array(r["quantiles"]), rtol=1e-5, atol=1e-8), r["model"]
    p = tmp_path / "artifacts" / recs[0]["weights_file"]
    p.write_text(p.read_text().replace("0.", "0.1", 1))
    with pytest.raises(ValueError):
        DS.load_artifact(p, recs[0]["weights_sha256"])


def test_nothing_after_the_origin_changes_a_forecast(world, tmp_path):
    full, past, el, origins = world
    poisoned = SimpleNamespace(**{k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in vars(full).items()})
    for k in ("close", "open", "high", "low"):
        getattr(poisoned, k)[:, N0:] *= 9.0
    poisoned.volume[:, N0:] = 1e11
    a, b = tmp_path / "a", tmp_path / "b"
    _emit(past, el, origins, a)
    DS.emit(cut(poisoned, N0), el, origins, b, ORIGIN, "p" * 64, now=early(past, ORIGIN))
    ra = [json.loads(l)["body"] for l in (a / DS.LEDGER).read_text().splitlines()]
    rb = [json.loads(l)["body"] for l in (b / DS.LEDGER).read_text().splitlines()]
    assert [r["quantiles"] for r in ra] == [r["quantiles"] for r in rb] and [r["weights_sha256"] for r in ra] == [r["weights_sha256"] for r in rb]


def test_history_baseline_uses_only_matured_windows():
    rng = np.random.default_rng(0)
    y = rng.standard_normal((5, 1200)) * 0.05
    rows = np.arange(5)
    q1, ok1 = DS.hist_quantiles(y, rows, 1000)
    y2 = y.copy()
    y2[:, 979:] = 50.0                                       # windows whose label has not ended at origin 1000 (j > origin - 22)
    q2, _ = DS.hist_quantiles(y2, rows, 1000)
    assert ok1.all() and np.allclose(q1, q2)


def test_a_record_written_after_the_entry_open_is_not_prospective_and_its_outcome_inherits_that(world, tmp_path):
    full, past, el, origins = world
    d = dt.date.fromisoformat(past.dates[ORIGIN]) + dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    late = dt.datetime(d.year, d.month, d.day, 4, 30, tzinfo=dt.timezone.utc)                  # after the next session's open
    _emit(past, el, origins, tmp_path, now=late)
    assert DS.score(full, tmp_path)["outcomes_written"] == 4
    outs = [json.loads(l)["body"] for l in (tmp_path / DS.OUTCOMES).read_text().splitlines()]
    assert all(o["evidence_grade"] == "SHADOW_ENTRY_KNOWN" and o["candidate_version"] == "DIST_RISK_v1" for o in outs)
    st = DS.status(tmp_path)
    assert st["predictions"] == 4 and st["predictions_prospective"] == 0 and st["distinct_prospective_origins"] == 0 and st["matured_origins_prospective"] == 0


def test_outcomes_wait_for_maturity_are_idempotent_and_keep_missing_prices_explicit(world, tmp_path):
    full, past, el, origins = world
    _emit(past, el, origins, tmp_path)
    s0 = DS.score(past, tmp_path)
    assert s0["outcomes_written"] == 0 and s0["pending"] == 4                                   # the window has not ended on the past panel
    bad = SimpleNamespace(**{k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in vars(full).items()})
    bad.close[3, ORIGIN + DS.H] = np.nan                                                         # one stock has no exit close (suspended)
    bad.open[5, ORIGIN + 1] = np.nan                                                             # one stock had no entry open (failed fill)
    s1 = DS.score(cut(bad, ORIGIN + DS.H + 1), tmp_path)
    assert s1["outcomes_written"] == 4 and DS.score(cut(bad, ORIGIN + DS.H + 1), tmp_path)["outcomes_written"] == 0
    o = next(json.loads(l)["body"] for l in (tmp_path / DS.OUTCOMES).read_text().splitlines() if json.loads(l)["body"]["model"] == "D_RISK")
    k3, k5 = o["tickers"].index(past.tickers[3]), o["tickers"].index(past.tickers[5])
    assert o["realised_log_return"][k3] is None and o["unresolved_reason"][k3] == "NO_EXIT_CLOSE"
    assert o["realised_log_return"][k5] is None and o["unresolved_reason"][k5] == "NO_ENTRY_OPEN"
    assert o["n"] == 38 and o["n_unresolved"] == 2 and 0.0 <= o["cov90"] <= 1.0 and o["mean_pinball"] > 0
    st = DS.status(tmp_path)
    assert st["predictions_prospective"] == 4 and st["matured_origins_prospective"] == 1
    assert st["performance"].startswith("SEALED") and not any(k.startswith("matured_cov") or "pinball" in k for k in st)    # one decision, no interim look (preregistration-confirm-dist-v1.json)


def test_the_candidate_abstains_when_training_or_coverage_is_unavailable(world, tmp_path):
    _, past, el, origins = world
    few = DS.emit(past, el, origins[:20], tmp_path / "t", ORIGIN, "p" * 64, now=early(past, ORIGIN))
    assert few["abstained"] == "TRAINING_UNAVAILABLE" and few["records_written"] == 0
    thin = el.copy()
    thin[:, ORIGIN] = False
    thin[:3, ORIGIN] = True
    res = DS.emit(past, thin, origins, tmp_path / "c", ORIGIN, "p" * 64, now=early(past, ORIGIN))
    assert res["records_written"] == 0 and res.get("abstained") == "INSUFFICIENT_COVERAGE" and res["forecasted"] == 3
    assert not (tmp_path / "c" / DS.LEDGER).exists() or not (tmp_path / "c" / DS.LEDGER).read_text().strip()
    with pytest.raises(ValueError):
        DS.emit(cut(make_panel(D=D, N=40, seed=3), 650), np.ones((40, 650), dtype=bool), origins, tmp_path / "o", ORIGIN, "p" * 64)         # origin is not the last session


def test_stock_history_returns_the_immutable_forecast_and_its_matured_outcome(world, tmp_path):
    full, past, el, origins = world
    _emit(past, el, origins, tmp_path)
    t = past.tickers[7]
    h0 = DS.stock_history(tmp_path, t)
    assert len(h0) == 1 and h0[0]["outcome"] is None and set(h0[0]["quantiles"]) == set(DS.MODELS) and len(h0[0]["quantiles"]["D_RISK"]) == 5
    DS.score(cut(full, ORIGIN + DS.H + 1), tmp_path)
    h1 = DS.stock_history(tmp_path, t)
    assert h1[0]["quantiles"] == h0[0]["quantiles"] and h1[0]["outcome"]["realised_log_return"] is not None and h1[0]["outcome"]["unresolved_reason"] is None
    assert DS.stock_history(tmp_path, "NOT_A_STOCK.NS") == []
