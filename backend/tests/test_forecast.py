"""Forecast foundation: target definitions, evaluation harness correctness (with negative controls), sufficiency gate, immutable prediction log, and the status on the REAL saved scan."""
from __future__ import annotations

import json
import random
import sqlite3
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from app.forecast import evaluation as E
from app.forecast import targets as T
from app.forecast.log import LogError, PredictionLog

REPO = Path(__file__).resolve().parents[2]


def synthetic_panel(n_names=150, n_days=400, seed=1, drift=None):
    rnd = random.Random(seed)
    dates = tuple(f"2025-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(n_days))
    opens, closes = {}, {}
    for k in range(n_names):
        px, o, c = 100.0, [], []
        for i in range(n_days):
            r = rnd.gauss(0.0, 0.01) + (drift(k, i) if drift else 0.0)
            o.append(px)
            px *= 1 + r
            c.append(px)
        opens[f"S{k}"], closes[f"S{k}"] = o, c
    return T.Panel(dates, opens, closes)


def test_the_forward_return_is_next_open_to_the_close_h_sessions_later():
    p = T.Panel(("a", "b", "c", "d"), {"X": [10.0, 11.0, 12.0, 13.0]}, {"X": [10.5, 11.5, 12.5, 14.0]})
    assert T.forward_return(p, "X", 0, 2) == pytest.approx(12.5 / 11.0 - 1), "decision at close 0, execute at open 1, exit at close 2"
    assert T.forward_return(p, "X", 2, 2) is None, "an incomplete window is never filled"
    q = T.Panel(("a", "b", "c"), {"X": [10.0, None, 12.0]}, {"X": [10.5, 11.5, 12.5]})
    assert T.forward_return(q, "X", 0, 1) is None, "a missing bar gives no outcome (no forward fill)"


def test_relative_outcomes_are_zero_mean_and_need_enough_names():
    p = synthetic_panel(n_names=120, n_days=60)
    out = T.relative_outcomes(p, 5, 5)
    assert len(out) == 120 and abs(sum(out.values())) < 1e-9
    assert T.relative_outcomes(synthetic_panel(n_names=20, n_days=60), 5, 5) == {}, "too few securities for a cross-sectional rank"


def test_spearman_known_values_and_ties():
    assert E.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert E.spearman([1, 2, 3, 4], [40, 30, 20, 10]) == pytest.approx(-1.0)
    assert E.spearman([1, 1, 1], [1, 2, 3]) is None, "a constant signal has no rank information"
    assert E.spearman([1, 2, 2, 3], [1, 2, 2, 3]) == pytest.approx(1.0)


def test_the_harness_finds_a_planted_signal_and_finds_nothing_in_noise():
    """Positive and negative controls: a signal that really predicts is detected; a random one is not."""
    planted = synthetic_panel(seed=2, drift=lambda k, i: 0.0004 * ((k % 10) - 4.5))      # names with a higher k%10 persistently outperform
    good = lambda p, t: {n: float(int(n[1:]) % 10) for n in p.closes}                     # noqa: E731
    good.__name__ = "planted"
    r = E.evaluate_signal(planted, good, "H20", 30)
    assert r["status"] == "EXPLORATORY_UNVERIFIED" and r["mean_rank_ic"] > 0.15 and r["ic_t_stat"] > 3
    noise = synthetic_panel(seed=3)
    rnd = random.Random(9)
    junk = lambda p, t: {n: rnd.random() for n in p.closes}                               # noqa: E731
    junk.__name__ = "junk"
    r2 = E.evaluate_signal(noise, junk, "H5", 30)
    assert abs(r2["mean_rank_ic"]) < 0.08 and abs(r2["ic_t_stat"]) < 3, "a random signal must not look skilful"
    assert any("survivors only" in c for c in r["caveats"])


def test_sufficiency_gate_refuses_a_short_history_and_states_why():
    s = E.sufficiency(263, 499, 20)
    assert not s["sufficient"] and s["required_sessions"] == 252 + 360 + 40 + 20 and "263 aligned sessions" in s["reasons"][0]
    assert E.sufficiency(1200, 499, 20)["sufficient"]
    assert "securities" in E.sufficiency(1200, 50, 5)["reasons"][0]


def rec(**kw):
    base = {"listing_id": "L1", "ticker": "AAA", "prediction_time_utc": datetime(2026, 11, 10, 12, tzinfo=timezone.utc).isoformat(), "market_cutoff_session": "2026-11-09", "horizon": "H20",
            "scan_run_id": "run1", "manifest_sha256": "a" * 64, "model_id": "m", "model_version": "1", "feature_hash": "b" * 64, "predicted_kind": "RELATIVE_RANK_PERCENTILE", "predicted_value": 0.7,
            "uncertainty_status": "NOT_ESTIMATED", "decision_price": 100.0, "decision_price_basis": "provider-adjusted close", "earliest_executable_session": "2026-11-11",
            "data_quality": "ok", "evidence_class": "SYNTHETIC_TEST"}
    return {**base, **kw}


def test_the_prediction_log_is_disabled_by_default_and_refuses_when_there_is_no_valid_forecast(tmp_path):
    log = PredictionLog(tmp_path / "p.sqlite")
    with pytest.raises(LogError, match="disabled"):
        log.append(rec())
    on = PredictionLog(tmp_path / "q.sqlite", enabled=True)
    with pytest.raises(LogError, match="without a valid forecast"):
        on.append(rec(), model_state="NO_VALID_FORECAST")
    for bad in (rec(uncertainty_status="CONFIDENCE_80"), rec(earliest_executable_session="2026-11-09"), rec(horizon="H7"), {k: v for k, v in rec().items() if k != "feature_hash"}):
        with pytest.raises(LogError):
            on.append(bad)


def test_predictions_and_outcomes_are_immutable_and_the_chain_detects_tampering(tmp_path):
    log = PredictionLog(tmp_path / "p.sqlite", enabled=True)
    a = log.append(rec())
    b = log.append(rec(ticker="BBB", listing_id="L2"))
    assert log.verify_chain()
    with pytest.raises(sqlite3.DatabaseError):
        log.db.execute("UPDATE predictions SET record_json='{}' WHERE id=?", (a,))
    with pytest.raises(sqlite3.DatabaseError):
        log.db.execute("DELETE FROM predictions WHERE id=?", (a,))
    with pytest.raises(LogError, match="not matured"):
        log.record_outcome(a, realised_return=0.01, realised_relative_return=0.0, last_session="2026-12-10", matured_through_session="2026-11-20")
    log.record_outcome(a, realised_return=0.02, realised_relative_return=0.01, last_session="2026-12-10", matured_through_session="2026-12-10")
    with pytest.raises(LogError, match="already recorded"):
        log.record_outcome(a, realised_return=0.5, realised_relative_return=0.5, last_session="2026-12-10", matured_through_session="2026-12-10")
    with pytest.raises(sqlite3.DatabaseError):
        log.db.execute("UPDATE outcomes SET outcome_json='{}'")
    # an attacker who drops the trigger and edits a record is still caught by the hash chain
    log.db.execute("DROP TRIGGER predictions_no_update")
    log.db.execute("UPDATE predictions SET record_json=replace(record_json, '0.7', '0.99') WHERE id=?", (b,))
    log.db.commit()
    assert not log.verify_chain()


def test_synthetic_test_records_never_count_as_genuine_forward_evidence(tmp_path):
    log = PredictionLog(tmp_path / "p.sqlite", enabled=True)
    pid = log.append(rec())
    log.record_outcome(pid, realised_return=0.0, realised_relative_return=0.0, last_session="2026-12-10", matured_through_session="2026-12-10")
    log.append(rec(evidence_class="REAL", ticker="CCC", listing_id="L3"))
    c = log.counts()
    assert c["records"] == 2 and c["genuine_forward_records"] == 1 and c["synthetic_test_records"] == 1 and c["genuine_matured_outcomes"] == 0


@pytest.mark.skipif(not (REPO / "frontend" / "public" / "data" / "stocks" / "HFCL_NS.json").is_file(), reason="the saved real scan is not present")
def test_on_the_real_saved_scan_no_forecast_is_valid_and_the_reasons_are_specific(tmp_path):
    sys.path.insert(0, str(REPO / "tools" / "personal"))
    import stocks_workspace as SWK
    from app.scans import rights as R
    from app.scans.generations import GenerationStore
    from app.scans.orchestrator import publish_scan
    from app.forecast import service as F
    from sqlalchemy import create_engine
    bundles, scan_date, completed, members, report = SWK.bundles_from_export(REPO / "frontend" / "public" / "data")
    path = tmp_path / "owner-grant.json"
    path.write_text(json.dumps(R.grant_body("t")))
    R.register_owner_grant(path)
    try:
        engine = create_engine(f"sqlite:///{tmp_path / 's.sqlite'}", connect_args={"timeout": 10})
        store = GenerationStore(engine, tmp_path / "private", rights_mode=R.PERSONAL)
        store.upgrade()
        publish_scan(store, csv_text=SWK.NIFTY_CSV.read_text(encoding="utf-8-sig"), bundles=bundles, scan_members=members, scan_date=scan_date, scan_completed_at=completed, source_label="test", min_scored_fraction=0.9)
        F._cache.clear()
        st = F.status(store)
    finally:
        R.revoke_owner_grant()
    assert [h["forecast_state"] for h in st["horizons"]] == ["NO_VALID_FORECAST"] * 3
    assert 200 < st["history"]["aligned_sessions"] < 320 and st["history"]["securities"] >= 490
    assert all("aligned sessions of history" in h["reasons"][0] for h in st["horizons"])
    assert st["baseline"]["as_of_evaluable"] is False and "not a forecast" in st["baseline"]["meaning"]
    assert st["exploratory"] and all(e["status"] in ("EXPLORATORY_UNVERIFIED", "NOT_EVALUABLE") for e in st["exploratory"])
    assert st["prediction_log"]["enabled"] is False and st["prediction_log"]["genuine_forward_records"] == 0


def _chart(days, closes, volume=1000, flat_days=()):
    candles = []
    for d, c in zip(days, closes):
        flat = d in flat_days
        candles.append({"time": d, "open": c, "high": c if flat else c * 1.01, "low": c if flat else c * 0.99, "close": c, "volume": 0 if flat else volume})
    return {"candles": candles}


def test_a_holiday_the_provider_filled_with_flat_zero_volume_bars_is_not_a_session():
    from app.forecast.targets import build_panel
    days = [f"2026-03-{d:02d}" for d in range(2, 12)]
    charts = {f"S{i}": _chart(days, [100 + i + k for k in range(10)], flat_days={"2026-03-06"}) for i in range(120)}
    panel = build_panel(charts)
    assert "2026-03-06" not in panel.dates and len(panel.dates) == 9, "the flat bar present for 100% of names must not count as a session"


def test_a_window_across_a_suspected_unadjusted_corporate_action_is_left_out():
    from app.forecast.targets import build_panel, forward_return
    days = [f"2026-03-{d:02d}" for d in range(2, 14) if d not in (7, 8)]
    ok = [100 + k for k in range(len(days))]
    demerger = [100, 101, 102, 40, 41, 42, 43, 44, 45, 46][: len(days)] + [47] * 5
    charts = {f"S{i}": _chart(days, ok) for i in range(119)} | {"BRK": _chart(days, demerger[: len(days)])}
    panel = build_panel(charts)
    assert forward_return(panel, "BRK", 1, 3) is None, "the -60% overnight move is not a return"
    assert forward_return(panel, "S0", 1, 3) is not None
    assert forward_return(panel, "BRK", 4, 3) is not None, "windows after the break are unaffected"


def test_an_evaluation_with_too_few_independent_dates_shows_no_figures():
    from app.forecast.evaluation import MIN_EVAL_DATES, evaluate_signal, mom
    from app.forecast.targets import build_panel
    days = [f"2026-{m:02d}-{d:02d}" for m in (1, 2, 3, 4) for d in range(1, 29)]
    charts = {f"S{i}": _chart(days, [100 + i + 0.1 * k * (1 + i % 5) for k in range(len(days))]) for i in range(120)}
    panel = build_panel(charts)
    res = evaluate_signal(panel, mom(5), "H20", 10)
    assert res["status"] == "NOT_EVALUABLE" and MIN_EVAL_DATES > res["dates"] and "mean_rank_ic" not in res
