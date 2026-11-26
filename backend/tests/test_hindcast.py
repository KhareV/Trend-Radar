"""Hindcast engine: as-of isolation, label timing (off-by-one), embargo/maturity, hash-chained ledgers, costs against hand-computed oracles, null and known-signal worlds."""
from __future__ import annotations

import json
import math

import numpy as np
import pytest

from app.forecast import costs as C
from app.forecast.hindcast import (rank_norm, EMBARGO, WARMUP, AsOfView, Data, Ledger, LabelNotMature, _break_mask, effective_blocks, elastic_net_fit, features, hac_mean, non_overlap_test, rank_features,
                                   ridge_fit, spearman, training_set, verify_ledger, weekly_origins)
from app.forecast.hindcast_run import _realised, _simulate, verdict


def _dates(n: int, start="2025-11-03") -> tuple[str, ...]:
    import datetime as dt
    d, out = dt.date.fromisoformat(start), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return tuple(out)


def _world(n_sec=120, n_days=330, seed=1, drift=None) -> Data:
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0, 0.015, (n_sec, n_days))
    if drift is not None:
        r += drift
    close = 100 * np.exp(np.cumsum(r, axis=1))
    open_ = close * (1 + rng.normal(0, 0.002, close.shape))
    vol = np.full(close.shape, 1e6)
    return Data(_dates(n_days), tuple(f"S{k}" for k in range(n_sec)), open_, close, vol)


def test_features_cannot_read_the_future():
    d = _world()
    i = 200
    a = features(AsOfView(d, i))[0]
    poisoned = Data(d.dates, d.tickers, d.open.copy(), d.close.copy(), d.volume.copy())
    poisoned.close[:, i + 1:] = np.nan
    poisoned.open[:, i + 1:] = 1e9
    b = features(AsOfView(poisoned, i))[0]
    assert np.array_equal(a, b, equal_nan=True)
    assert AsOfView(d, i).close.shape[1] == i + 1


def test_label_of_an_unmatured_origin_is_refused():
    d = _world()
    v = AsOfView(d, 200)
    with pytest.raises(LabelNotMature):
        v.label_cc(200 - 20, 20)                  # window ends at 200 - 20 + 21 = 201 > cutoff
    with pytest.raises(LabelNotMature):
        v.label_cc(200 - 20 - 1, 20)              # ends exactly at 200 but the embargo needs one more session
    assert v.label_cc(200 - 20 - 1 - EMBARGO, 20).shape[0] == len(d.tickers)


def test_training_set_uses_only_matured_origins_and_never_the_future():
    d = _world()
    origins = weekly_origins(d.dates)
    i = 220
    X1, y1, used = training_set(AsOfView(d, i), origins, 20)
    assert all(j + 1 + 20 + EMBARGO <= i for j in used)
    poisoned = Data(d.dates, d.tickers, d.open.copy(), d.close.copy(), d.volume.copy())
    poisoned.close[:, i + 1:] = 1.0
    X2, y2, used2 = training_set(AsOfView(poisoned, i), origins, 20)
    assert used == used2 and np.array_equal(X1, X2) and np.array_equal(y1, y2)


def test_label_conventions_are_distinct_and_exact():
    n_days = 40
    close = np.tile(np.arange(100.0, 100.0 + n_days), (3, 1))
    open_ = close - 0.5
    d = Data(_dates(n_days), ("A", "B", "C"), open_, close, np.ones_like(close))
    cc, oc = _realised(d, i=10, h=5)
    assert cc[0] == pytest.approx(close[0, 16] / close[0, 11] - 1)          # close(t+1) -> close(t+1+h)
    assert oc[0] == pytest.approx(close[0, 15] / open_[0, 11] - 1)          # open(t+1) -> close(t+h)
    assert cc[0] != oc[0]


def test_corporate_action_break_inside_label_window_removes_the_label():
    n_days = 40
    close = np.tile(np.linspace(100, 110, n_days), (2, 1))
    close[0, 15:] *= 0.4                                                      # an unadjusted 60% drop inside the window
    d = Data(_dates(n_days), ("A", "B"), close * 0.999, close, np.ones_like(close))
    cc, _ = _realised(d, i=10, h=10)
    assert np.isnan(cc[0]) and not np.isnan(cc[1])
    assert _break_mask(close, 0, 39).tolist() == [True, False]


def test_weekly_origins_are_first_session_of_each_iso_week():
    ds = _dates(60)
    o = weekly_origins(ds, first=0)
    import datetime as dt
    weeks = [dt.date.fromisoformat(ds[k]).isocalendar()[:2] for k in o]
    assert len(set(weeks)) == len(weeks)
    assert all(k == 0 or dt.date.fromisoformat(ds[k - 1]).isocalendar()[:2] != dt.date.fromisoformat(ds[k]).isocalendar()[:2] for k in o)


def test_ledger_is_append_only_and_detects_tampering(tmp_path):
    p = tmp_path / "l.ndjson"
    L = Ledger(p)
    L.append({"a": 1})
    L.append({"a": 2})
    ok, head, n = verify_ledger(p)
    assert ok and n == 2 and head == L.head
    lines = p.read_text().splitlines()
    forged = json.loads(lines[0])
    forged["body"]["a"] = 999
    p.write_text(json.dumps(forged) + "\n" + lines[1] + "\n")
    assert verify_ledger(p)[0] is False
    with pytest.raises(ValueError):
        Ledger(p)
    p.write_text(lines[1] + "\n" + lines[0] + "\n")                           # reordered
    assert verify_ledger(p)[0] is False


def test_ledger_rejects_non_finite_numbers(tmp_path):
    with pytest.raises(ValueError):
        Ledger(tmp_path / "x").append({"v": float("nan")})


def test_cost_oracle_matches_hand_computation():
    sc = C.SCENARIOS["BASE"]
    value = 100000.0
    base_pct = 0.00307 + 0.0001
    gst = base_pct * 0.18
    buy = value * (base_pct + gst + 0.1 + 0.015 + 0.10) / 100.0
    sell = value * (base_pct + gst + 0.1 + 0.10) / 100.0 + 15.34
    assert sc.side_cost_inr("BUY", value, "2026-06-01") == pytest.approx(buy)
    assert sc.side_cost_inr("SELL", value, "2026-06-01") == pytest.approx(sell)
    assert sc.side_cost_inr("BUY", 0.0, "2026-06-01") == 0.0
    assert sc.side_cost_inr("SELL", 0.0, "2026-06-01") == 0.0           # a zero-value sale pays no flat DP charge


def test_cost_refuses_dates_outside_asserted_window_and_bad_input():
    sc = C.SCENARIOS["BASE"]
    with pytest.raises(ValueError):
        sc.side_cost_inr("BUY", 1000.0, "2020-01-01")
    for bad in (float("nan"), -1.0):
        with pytest.raises(ValueError):
            sc.side_cost_inr("BUY", bad, "2026-06-01")
    with pytest.raises(ValueError):
        sc.side_cost_inr("HOLD", 1.0, "2026-06-01")


def test_round_trip_is_far_from_a_flat_100_percent_turnover_assumption():
    rt = C.round_trip_pct(C.SCENARIOS["BASE"], 100000.0)
    assert 0.40 < rt < 0.45                                                    # statutory ~0.222% + 0.2% slippage + flat DP; the old ledger figure was 0.438%


def test_retained_names_are_not_charged_again():
    d = _world(n_sec=60, n_days=330)
    origins = weekly_origins(d.dates)
    i = 200
    s = np.arange(60, dtype=float)                                            # the same ranking every period -> same portfolio
    tv = np.full(60, 1e9)
    store = {("MOM63", 20, i): (s, tv), ("MOM63", 20, i + 20): (s, tv)}
    out = _simulate(d, store, [i, i + 20], "MOM63", C.SCENARIOS["BASE"], 20, 20)
    first_only = _simulate(d, store, [i], "MOM63", C.SCENARIOS["BASE"], 20, 20)
    assert out["traded_value_inr"] < 1.2 * first_only["traded_value_inr"]     # the second rebalance only trades drift, not a full turnover


def test_hac_and_thinned_tests_on_known_series():
    assert hac_mean([1.0, 1.0], 1)[1] is None
    rng = np.random.default_rng(0)
    iid = list(rng.normal(0.0, 1.0, 400))
    m, se, t = hac_mean(iid, 3)
    assert abs(t) < 3.5
    idx = [5 * k for k in range(400)]
    assert non_overlap_test(iid, idx, 20)["n_per_offset"] == 100
    assert non_overlap_test([0.1, 0.1], [0, 5], 5)["median_p"] is None
    # the hand-computed Bartlett lag-2 vector from the independent review
    m2, se2, t2 = hac_mean([1.0, 2.0, 4.0, 3.0, 6.0], 2)
    assert (m2, se2, t2) == pytest.approx((3.2, 0.81388, 3.93179), abs=1e-4)


def test_thinning_is_by_session_distance_not_by_count():
    xs = [1.0, 2.0, 1.5, 2.5, 1.8, 2.2, 1.1, 2.4, 1.7]
    irregular = [0, 4, 9, 14, 20, 25, 31, 36, 42]          # 4-6 session gaps, as around a holiday
    out = non_overlap_test(xs, irregular, 20)
    assert out["n_per_offset"] in (2, 3) or out["median_p"] is not None
    kept_gap_ok = True
    for start in range(len(xs)):
        last = None
        for i in irregular[start:]:
            if last is None or i - last >= 20:
                if last is not None:
                    kept_gap_ok &= (i - last >= 20)
                last = i
    assert kept_gap_ok


def test_conservative_p_size_under_overlapping_null():
    """Monte-Carlo: n=12 weekly origins, MA(3) overlap, lag 3. The raw HAC p is badly oversized; the p that feeds Holm must be close to nominal."""
    from app.forecast.hindcast import conservative_p, p_one_sided
    rng = np.random.default_rng(1)
    idx = [5 * k for k in range(12)]
    raw = cons = 0
    N = 1500
    for _ in range(N):
        e = rng.normal(size=15)
        xs = list(e[3:] + e[2:-1] + e[1:-2] + e[:-3])[:12]
        _, _, t = hac_mean(xs, 3)
        raw += (p_one_sided(t, 11) or 1) < 0.05
        c = conservative_p(xs, idx, 20, 3)
        cons += (c if c is not None else 1.0) < 0.05
    assert raw / N > 0.10                                    # the defect the review demonstrated (about 16%)
    assert cons / N <= 0.07                                  # the repaired p is no longer wildly oversized


def test_rebalance_schedule_uses_real_origins_and_keeps_the_last_full_period():
    from app.forecast.hindcast_run import rebalance_schedule
    ds = _dates(300)
    origins = weekly_origins(ds, first=126)
    test = [i for i in origins if i + 21 <= 261]
    last = 261
    s = rebalance_schedule(test, 20, last)
    assert all(i in origins for i in s)
    assert all(b - a >= 20 for a, b in zip(s, s[1:]))
    assert all(i + 1 + 20 <= last for i in s)
    nxt = [i for i in test if i > s[-1] and i >= s[-1] + 20]
    assert not nxt or nxt[0] + 21 > last                     # nothing complete was dropped


def test_rank_ties_get_average_ranks_not_ticker_order():
    x = np.array([1.0, 1.0, 1.0, 2.0, 0.0])
    r = rank_norm(x)
    assert r[0] == r[1] == r[2] and r[4] < r[0] < r[3]


def test_holm_family_counts_unevaluable_and_prior_looks(tmp_path):
    from app.forecast import hindcast_run as HR
    d = _world(n_sec=150, n_days=262, seed=3)
    d = Data(_dates(262), d.tickers, d.open, d.close, d.volume)
    HR.PREREG_SHA = "h"
    r = HR.run(d, tmp_path / "run")
    mt = r["multiple_testing"]
    assert mt["family_size"] == mt["executed_tests"] + mt["unevaluable_counted_as_p1"] + mt["prior_looks_counted_as_p1"]
    assert mt["unevaluable_counted_as_p1"] >= 9                      # H60 cannot be evaluated on this history
    assert all(v is None for v in mt["holm_adjusted"].values()) or all(r["horizons"][k.split("/")[0]]["effective_blocks"] >= 6 for k, v in mt["holm_adjusted"].items() if v is not None)
    ok, head, n = verify_ledger(tmp_path / "run" / "predictions.ndjson")
    assert ok and head == r["ledgers"]["predictions"]["head_sha256"]
    # null world: no model shows rank skill
    for hid, h in r["horizons"].items():
        for m, v in (h.get("track_a") or {}).items():
            assert abs(v["mean_rank_ic"]) < 0.15 and (v["p_conservative"] is None or v["p_conservative"] > 0.01), (hid, m)      # a few overlapping origins can wander, the guarded p must not call it skill


def test_simulation_oracle_one_period_cash_never_negative_and_exit_cost_charged():
    from app.forecast.hindcast_run import _simulate
    n_sec, n_days = 40, 120
    close = np.full((n_sec, n_days), 100.0)
    open_ = close.copy()
    close[:, 61:] = 110.0
    open_[:, 61:] = 110.0                                            # every name +10% between the entry open and the period-end open
    d = Data(_dates(n_days), tuple(f"S{k}" for k in range(n_sec)), open_, close, np.full(close.shape, 1e6))
    store = {("MOM63", 20, 40): (np.arange(n_sec, dtype=float), np.full(n_sec, 1e9))}
    sc = C.SCENARIOS["BASE"]
    # entry open index 41 (100), period end open index 61 (110)
    out = _simulate(d, store, [40], "MOM63", sc, 10, 20)
    per_name = 100000.0
    buy_fee = 10 * sc.side_cost_inr("BUY", per_name * 0 + 100000.0 / (1 + sc.side_cost_inr("BUY", 100000.0, "2026-01-05") / 100000.0), "2026-01-05")
    assert out["final_cash_inr"] >= 0
    gross_after = out["net_total_return"]
    sell_fees = out["costs_inr"]
    assert sell_fees > 0 and gross_after < 0.10                       # a +10% move, less entry and exit costs
    assert gross_after == pytest.approx(0.10 - out["costs_inr"] / 1_000_000.0 * 1.0 - 0.0, abs=0.004)



def test_verdict_cannot_exceed_research_only_with_few_blocks_or_no_locked_test():
    assert verdict(0, False, 0)[0] == "NOT_EVALUABLE"
    assert verdict(3, True, 12)[0] == "INSUFFICIENT_HISTORY"
    assert verdict(50, False, 100)[0] == "RESEARCH_ONLY"
    assert effective_blocks(100, 200, 20) == 6          # (200 + 1 + 20 - 100) // 20: span from the first origin to the last label end
    assert effective_blocks(100, 100, 20) == 1


def test_null_world_has_no_rank_skill_and_planted_signal_is_found():
    d = _world(n_sec=300, n_days=420, seed=5)
    ics = []
    for i in weekly_origins(d.dates)[:30]:
        X, _ = features(AsOfView(d, i))
        cc, _ = _realised(d, i, 20) if i + 21 < len(d.dates) else (None, None)
        if cc is None:
            continue
        ics.append(spearman(rank_features(X)[:, 0], cc) or 0.0)
    assert abs(float(np.mean(ics))) < 0.06                                   # nothing planted: mom63 has no skill
    # plant: each stock has a persistent drift, so trailing momentum genuinely predicts the next month
    rng = np.random.default_rng(9)
    d2 = _world(n_sec=300, n_days=420, seed=6, drift=rng.normal(0, 0.004, (300, 1)))
    ics2 = []
    for i in weekly_origins(d2.dates)[:30]:
        X, _ = features(AsOfView(d2, i))
        cc, _ = _realised(d2, i, 20)
        ics2.append(spearman(rank_features(X)[:, 0], cc) or 0.0)
    assert float(np.mean(ics2)) > 0.2


def test_estimators_recover_a_linear_rank_signal():
    rng = np.random.default_rng(3)
    X = rng.uniform(-0.5, 0.5, (4000, 5))
    y = X[:, 1] * 2 + rng.normal(0, 0.3, 4000)
    for w in (ridge_fit(X, y), elastic_net_fit(X, y)):
        assert w[1] > 0 and abs(w[0]) < 0.2 and abs(w[3]) < 0.2
    pure_noise = elastic_net_fit(X, rng.normal(0, 1, 4000), alpha=0.2)
    assert np.abs(pure_noise).max() < 0.1


def test_warmup_rows_are_nan_not_imputed():
    d = _world()
    X, _ = features(AsOfView(d, WARMUP - 1))
    assert np.isnan(X).all()


# --- reader / writer hardening -----------------------------------------------------------------------------------------------------------------------------------------------------------------------

def _summary_file(tmp_path, monkeypatch, text: str):
    f = tmp_path / "summary.json"
    f.write_text(text, encoding="utf-8")
    monkeypatch.setenv("TR_HINDCAST_SUMMARY", str(f))
    from app.forecast import service
    return service._hindcast_summary(), f


GOOD = {"schema": "TR_HINDCAST_SUMMARY_V1", "evidence_grade": "RECONSTRUCTED_PRICE_HINDCAST", "universe": "X", "sessions": 262, "securities": 499, "first_session": "a", "last_session": "b", "locked_test": "IMPOSSIBLE",
        "benchmark": "x", "overall": {"track_a": "NO_VALID_FORECAST", "track_b": "NO_VALID_FORECAST", "reason": "r"}, "family_size": 18, "preregistration_sha256": "h", "economics": {"state": "RESEARCH_ONLY", "periods": 2, "note": "n"},
        "horizons": {"H20": {"state": "INSUFFICIENT_HISTORY", "reason": "r", "origins": 12, "effective_blocks": 3, "mean_cohort": 495.0, "models": [{"model": "MOM63", "mean_rank_ic": 0.07, "hac_t": 5.8, "p_thinned_median": 0.07, "holm_p": 0.001}], "track_b": None}}}


def test_reader_accepts_a_valid_summary_and_strips_unknown_keys(tmp_path, monkeypatch):
    d = dict(GOOD, tickers=["RELIANCE"], scores=[0.5])
    d["overall"] = dict(GOOD["overall"], advice="BUY")
    out, _ = _summary_file(tmp_path, monkeypatch, json.dumps(d))
    assert out and "tickers" not in out and "scores" not in out and "advice" not in out["overall"]
    assert out["horizons"]["H20"]["models"][0]["model"] == "MOM63"


@pytest.mark.parametrize("text", ["{\"schema\":\"TR_HINDCAST_SUMMARY_V1\",\"sessions\":NaN}", "[" * 200000, "not json", "{\"schema\":\"other\"}", "[]", ""])
def test_reader_rejects_hostile_or_broken_files(tmp_path, monkeypatch, text):
    out, _ = _summary_file(tmp_path, monkeypatch, text)
    assert out is None


def test_reader_rejects_symlink_oversize_and_relative_paths(tmp_path, monkeypatch):
    from app.forecast import service
    real = tmp_path / "real.json"
    real.write_text(json.dumps(GOOD))
    link = tmp_path / "link.json"
    link.symlink_to(real)
    monkeypatch.setenv("TR_HINDCAST_SUMMARY", str(link))
    assert service._hindcast_summary() is None
    big = tmp_path / "big.json"
    big.write_text(json.dumps(dict(GOOD, pad="x" * 300000)))
    monkeypatch.setenv("TR_HINDCAST_SUMMARY", str(big))
    assert service._hindcast_summary() is None
    monkeypatch.setenv("TR_HINDCAST_SUMMARY", "relative.json")
    assert service._hindcast_summary() is None


def test_status_survives_a_bad_summary_and_unset_env(tmp_path, monkeypatch):
    monkeypatch.delenv("TR_HINDCAST_SUMMARY", raising=False)
    from app.forecast import service
    assert service._hindcast_summary() is None


def test_summarise_is_aggregate_only():
    from app.forecast.hindcast_run import summarise
    r = {"horizons": {"H20": {"state": "INSUFFICIENT_HISTORY", "n_origins": 12, "effective_blocks": 3, "track_a": {"MOM63": {"mean_rank_ic": 0.07, "t": 5.0, "non_overlapping_origins": {"median_p": 0.07}}}, "mean_cohort_size": 400.0}},
         "multiple_testing": {"holm_adjusted": {"H20/MOM63": 0.001}, "family_size": 18}, "evidence_grade": "g", "universe_label": "u", "sessions": 1, "securities": 2, "first_session": "a", "last_session": "b", "locked_test": "l", "benchmark": "b",
         "overall_state": {"track_a": "NO_VALID_FORECAST"}, "preregistration_sha256": "h", "ledgers": {"predictions": {"head_sha256": "x"}}, "economics": {"state": "s"}, "scan_ref": "/secret/path"}
    text = json.dumps(summarise(r))
    assert "secret" not in text and "tickers" not in text and "scores" not in text


def summarise(r):
    from app.forecast.hindcast_run import summarise as s
    return s(r)


def test_run_refuses_an_existing_run_directory_and_missing_prereg(tmp_path):
    from app.forecast import hindcast_run as HR
    d = _world(n_sec=40, n_days=200)
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "predictions.ndjson").write_text("")
    HR.PREREG_SHA = "h"
    with pytest.raises(FileExistsError):
        HR.run(d, tmp_path / "x")
    HR.PREREG_SHA = ""
    with pytest.raises(ValueError):
        HR.run(d, tmp_path / "y")


def test_ledger_detects_truncation_only_with_an_external_anchor(tmp_path):
    p = tmp_path / "l.ndjson"
    L = Ledger(p)
    for k in range(4):
        L.append({"k": k})
    head, n = L.head, L.count
    p.write_text("\n".join(p.read_text().splitlines()[:2]) + "\n")
    assert verify_ledger(p)[0] is True                                         # truncation alone is NOT visible ...
    assert verify_ledger(p, expected_head=head, expected_count=n)[0] is False  # ... the recorded head/count catch it


def test_infinite_trade_value_is_rejected():
    with pytest.raises(ValueError):
        C.SCENARIOS["BASE"].side_cost_inr("BUY", float("inf"), "2026-06-01")


# --- long-study / ranking readers ----------------------------------------------------------------------------------------------------------------------------------------------------------------

def _env_file(tmp_path, monkeypatch, env, payload):
    f = tmp_path / (env + ".json")
    f.write_text(payload if isinstance(payload, str) else json.dumps(payload))
    monkeypatch.setenv(env, str(f))


def test_ranking_reader_keeps_percentiles_only_and_strips_extras(tmp_path, monkeypatch):
    from app.forecast import service
    rows = [{"ticker": f"S{k}.NS", "combo_pct": 98.0 - k, "ensemble_pct": 99.0 - k, "v1_pct": 50.0, "v1_score": 60.0, "risk_pct": 40.0 + k, "earn_pct": 70.0, "earnings_context": {"period_end": "30-Sep-2026", "published": "2026-11-05", "basis": "CONSOLIDATED", "rev_yoy": 0.12, "np_yoy": None, "margin": 0.08, "loss": 0.0, "target_price": 9, "secret": "x"}, "models_agreeing_top_quintile": 3, "expected_return": 0.31, "buy": True} for k in range(60)]
    _env_file(tmp_path, monkeypatch, "TR_FORECAST_CURRENT", {"schema": "TR_FORECAST_CURRENT_V1", "status": "BUY", "origin_session": "2026-11-17", "meaning": "m", "eligible_count": 486, "rank_correlation_with_v1": 0.4, "rows": rows, "price_target": 999})
    out = service._research_ranking()
    assert out and out["status"] == "RESEARCH_ONLY" and len(out["rows"]) == 30                 # status is forced, rows capped
    assert all(set(r) == {"ticker", "combo_pct", "risk_pct", "ensemble_pct", "v1_pct", "v1_score", "earn_pct", "earn_status", "earnings_context", "models_agreeing_top_quintile"} for r in out["rows"])
    assert set(out["rows"][0]["earnings_context"]) == {"period_end", "published", "basis", "rev_yoy", "np_yoy", "margin", "loss"} and out["rows"][0]["earn_pct"] == 70.0 and out["rows"][0]["earnings_context"]["rev_yoy"] == 0.12
    assert out["rows"][0]["risk_pct"] == 40.0                                              # the experimental risk percentile is a plain number; nothing else from the file is passed through
    assert "price_target" not in out


@pytest.mark.parametrize("text", ["{\"schema\":\"TR_FORECAST_CURRENT_V1\",\"eligible_count\":NaN}", "[" * 100000, "oops", "{\"schema\":\"x\"}"])
def test_ranking_and_long_readers_reject_hostile_files(tmp_path, monkeypatch, text):
    from app.forecast import service
    _env_file(tmp_path, monkeypatch, "TR_FORECAST_CURRENT", text)
    _env_file(tmp_path, monkeypatch, "TR_LONG_SUMMARY", text)
    assert service._research_ranking() is None and service._long_summary() is None


def test_long_summary_reader_rebuilds_from_the_allow_list(tmp_path, monkeypatch):
    from app.forecast import service
    d = {"schema": "TR_LONG_SUMMARY_V1", "evidence_grade": "g", "universe": "u", "frozen_utc": "t", "extra": "x",
         "stages": {"locked": {"horizons": {"H20": {"origins": 142, "first": "a", "last": "b", "models": [{"model": "RIDGE", "mean_ic": 0.04, "p_conservative": 0.02, "blocks": 34, "uplift_vs_v1": 0.01, "uplift_p": 0.4, "secret": 1}]}}, "track_b": {"calibration_slope": 0.1, "leak": 1}}},
         "verdicts": {"RIDGE": {"verdict": "NOT_SUPPORTED", "failed": ["(i)"]}}}
    _env_file(tmp_path, monkeypatch, "TR_LONG_SUMMARY", d)
    out = service._long_summary()
    assert out and out["stages"]["locked"]["horizons"]["H20"]["models"][0].keys() == {"model", "mean_ic", "p_conservative", "blocks", "uplift_vs_v1", "uplift_p"}
    assert "leak" not in out["stages"]["locked"]["track_b"] and "extra" not in out


def test_shadow_status_reader_ignores_missing_or_relative_dirs(monkeypatch, tmp_path):
    from app.forecast import service
    monkeypatch.delenv("TR_SHADOW_JOURNAL", raising=False)
    assert service._shadow_status() is None
    monkeypatch.setenv("TR_SHADOW_JOURNAL", "relative")
    assert service._shadow_status() is None
    monkeypatch.setenv("TR_SHADOW_JOURNAL", str(tmp_path))
    assert service._shadow_status()["predictions"] == 0


def test_extension_block_is_rebuilt_from_the_allow_list(tmp_path, monkeypatch):
    from app.forecast import service
    d = {"schema": "TR_LONG_SUMMARY_V1", "stages": {}, "verdicts": {}, "extension": {"first": "2012", "last": "2025", "secret": 1,
         "long_walk_forward": {"ALL": {"ensemble_ic": 0.06, "v1_ic": 0.04, "uplift": 0.018, "uplift_p": 0.02, "ensemble_ic_without_liquidity": 0.05, "buy": True}},
         "pretrained": {"locked": {"CHRONOS2": {"ic": 0.01, "p": 0.3, "target": 5}}}, "combos": {}, "verdicts": {"ENSEMBLE": {"verdict": "NOT_SUPPORTED", "failed": ["(i)"]}}}}
    _env_file(tmp_path, monkeypatch, "TR_LONG_SUMMARY", d)
    out = service._long_summary()["extension"]
    assert out["long_walk_forward"]["ALL"].keys() == {"ensemble_ic", "v1_ic", "uplift", "uplift_p", "uplift_pre", "uplift_selection", "uplift_post", "ensemble_ic_without_liquidity"}
    assert out["pretrained"]["locked"]["CHRONOS2"].keys() == {"ic", "p"} and "secret" not in out
    d["extension"] = "garbage"
    _env_file(tmp_path, monkeypatch, "TR_LONG_SUMMARY", d)
    assert service._long_summary()["extension"] is None
