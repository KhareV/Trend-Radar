"""P09 risk mathematics against independently hand-calculated vectors (no production helper is used for expectations)."""
from math import sqrt

import numpy as np
import pytest

from app.analytics import stock_risk as r


def by_name(metrics):
    return {m["name"]: m for m in metrics}


def test_volatility_alternating_one_percent_closed_form():
    # Returns +1%, -1%, +1%, -1%: mean 0, sum r^2 = 4e-4, sample variance = 4e-4 / 3.
    closes = [100.0]
    for rate in (0.01, -0.01, 0.01, -0.01):
        closes.append(closes[-1] * (1 + rate))
    m = r.realized_volatility(closes, 4, "volatility_4")
    assert m["status"] == "AVAILABLE" and m["observations"] == 4 and m["unit"] == "fraction (annualized)"
    assert m["value"] == pytest.approx(sqrt(4e-4 / 3 * 252), rel=1e-12)       # 0.18330302779823358


def test_volatility_matches_numpy_oracle_and_constant_series_is_zero_not_missing():
    closes = [100 + 3 * np.sin(i / 3) + i * 0.1 for i in range(65)]
    expected = float(np.std(np.diff(closes) / np.array(closes[:-1]), ddof=1) * np.sqrt(252))
    assert r.realized_volatility(closes, 64, "v")["value"] == pytest.approx(expected, rel=1e-12)
    flat = r.realized_volatility([50.0] * 11, 10, "v")
    assert flat["status"] == "AVAILABLE" and flat["value"] == 0.0


def test_volatility_requires_exactly_the_declared_window():
    m = r.realized_volatility([100.0, 101.0, 102.0], 4, "volatility_4")
    assert m["value"] is None and m["reason"] == "INSUFFICIENT_HISTORY"


def test_drawdown_peak_trough_recovery_and_current_drawdown():
    closes = [100, 120, 90, 110, 130, 117]
    dates = [f"2026-01-0{i + 1}" for i in range(6)]
    m = by_name(r.drawdown_profile(closes, dates, 6))
    assert m["max_drawdown"]["value"] == pytest.approx(90 / 120 - 1)           # -0.25
    assert m["max_drawdown"]["detail"] == {"peak_date": "2026-01-02", "trough_date": "2026-01-03", "recovery_date": "2026-01-05"}
    assert m["drawdown_recovery"]["value"] == 2.0                                # 90 -> 110 -> 130 (first close >= 120)
    assert m["current_drawdown"]["value"] == pytest.approx(117 / 130 - 1)       # -0.10


def test_unrecovered_drawdown_is_unavailable_with_reason_and_monotone_rise_has_none():
    m = by_name(r.drawdown_profile([100, 80, 85, 90], ["a", "b", "c", "d"], 4))
    assert m["max_drawdown"]["value"] == pytest.approx(-0.2)
    assert m["drawdown_recovery"]["value"] is None and m["drawdown_recovery"]["reason"] == "NOT_RECOVERED_IN_WINDOW"
    up = by_name(r.drawdown_profile([1, 2, 3, 4], ["a", "b", "c", "d"], 4))
    assert up["max_drawdown"]["value"] == 0.0 and up["drawdown_recovery"]["value"] == 0.0


def test_beta_and_correlation_hand_calculated():
    bench = [0.01, 0.02, 0.03, 0.04, 0.05]
    stock = [0.02, 0.01, 0.04, 0.03, 0.05]
    # means 0.03/0.03; Sxy = 8e-4, Sxx = 1e-3 (bench), Syy = 1e-3 -> beta = 0.8, corr = 0.8 (n - 1 cancels).
    m = by_name(r.beta_correlation(stock, bench, 5, "NIFTY_500", min_pairs=5))
    assert m["beta"]["value"] == pytest.approx(0.8, rel=1e-12) and m["correlation"]["value"] == pytest.approx(0.8, rel=1e-12)
    assert m["beta"]["observations"] == 5 and m["beta"]["benchmark_id"] == "NIFTY_500"


def test_nonaligned_sessions_use_only_dates_where_both_returns_exist():
    bench = [0.01, None, 0.03, 0.04, 0.05, None]
    stock = [0.02, 0.50, 0.04, 0.03, 0.05, -0.90]            # outliers sit on dates with no benchmark return
    m = by_name(r.beta_correlation(stock, bench, 6, "NIFTY_500", min_pairs=4, min_coverage=0.0, require_latest=False))
    # Paired subset: bench [.01,.03,.04,.05], stock [.02,.04,.03,.05]; means .0325/.035;
    # Sxy = 3.375e-4 - 1.25e-5 - 3.75e-5 + 2.625e-4 = 5.5e-4; Sxx = 5.0625e-4 + 6.25e-6 + 5.625e-5 + 3.0625e-4 = 8.75e-4.
    assert m["beta"]["observations"] == 4
    assert m["beta"]["value"] == pytest.approx(5.5e-4 / 8.75e-4, rel=1e-12)                       # 0.62857142857...
    # Using every row (the outliers on benchmark-less dates) would give a very different beta: they must not leak in.
    leaked = float(np.polyfit([0.01, 0.0, 0.03, 0.04, 0.05, 0.0], stock, 1)[0])   # treating missing benchmark returns as 0
    assert abs(m["beta"]["value"] - leaked) > 0.5


def test_constant_and_degenerate_series():
    flat_bench = by_name(r.beta_correlation([0.01, 0.02, 0.03, 0.04], [0.0] * 4, 4, "^NSEI", min_pairs=4))
    assert flat_bench["beta"]["reason"] == "ZERO_BENCHMARK_VARIANCE" and flat_bench["correlation"]["reason"] == "ZERO_VARIANCE"
    flat_stock = by_name(r.beta_correlation([0.0] * 4, [0.01, 0.02, 0.03, 0.04], 4, "^NSEI", min_pairs=4))
    assert flat_stock["beta"]["value"] == 0.0                                    # a constant series has zero beta
    assert flat_stock["correlation"]["value"] is None and flat_stock["correlation"]["reason"] == "ZERO_VARIANCE"


def test_missing_benchmark_and_insufficient_samples_are_unavailable_not_zero():
    none = by_name(r.beta_correlation([0.01] * 5, [0.01] * 5, 5, None))
    assert none["beta"]["reason"] == "NO_PINNED_BENCHMARK_SERIES" and none["beta"]["value"] is None
    few = by_name(r.beta_correlation([0.01, 0.02], [0.02, 0.01], 2, "NIFTY_500"))
    assert few["beta"]["reason"] == "INSUFFICIENT_ALIGNED_SAMPLES" and few["beta"]["observations"] == 2


def test_gap_range_is_signed_and_absent_directions_are_not_invented():
    positive = by_name(r.gap_profile([101, 102, 103], [100, 100, 100], 3))
    assert positive["largest_up_gap"]["value"] == pytest.approx(0.03)
    assert positive["largest_down_gap"]["value"] is None and positive["largest_down_gap"]["reason"] == "NO_DOWN_GAP_IN_WINDOW"
    negative = by_name(r.gap_profile([98, 97, 99], [100, 100, 100], 3))
    assert negative["largest_down_gap"]["value"] == pytest.approx(-0.03)
    assert negative["largest_up_gap"]["value"] is None and negative["largest_up_gap"]["reason"] == "NO_UP_GAP_IN_WINDOW"


def test_exact_two_percent_gap_counts_despite_binary_rounding():
    assert 9.8 / 10 - 1 > -0.02 + 1e-17 and abs(9.8 / 10.0 - 1) < 0.02           # the raw comparison would miss it
    assert by_name(r.gap_profile([9.8], [10.0], 1))["gap_frequency"]["value"] == 1.0


def test_beta_requires_the_newest_session_and_enough_of_the_window_to_be_paired():
    full = [0.01 * (i % 5 + 1) for i in range(100)]
    stale = full[:-1] + [None]
    m = by_name(r.beta_correlation(full, stale, 100, "NIFTY_500", min_pairs=10))
    assert m["beta"]["reason"] == "LATEST_SESSION_NOT_ALIGNED" and m["beta"]["value"] is None
    sparse = [x if i >= 60 else None for i, x in enumerate(full)]
    m = by_name(r.beta_correlation(full, sparse, 100, "NIFTY_500", min_pairs=10))
    assert m["beta"]["reason"] == "INSUFFICIENT_ALIGNED_SAMPLES" and m["beta"]["detail"]["coverage"] == 0.4
    ok = by_name(r.beta_correlation(full, [x if i % 20 else None for i, x in enumerate(full)], 100, "NIFTY_500", min_pairs=10))
    assert ok["beta"]["status"] == "AVAILABLE" and ok["beta"]["detail"]["coverage"] == 0.95


def test_gap_frequency_and_range():
    m = by_name(r.gap_profile([103, 100, 97, 101], [100, 100, 100, 100], 4))
    assert m["gap_frequency"]["value"] == 0.5                                    # +3 % and -3 % reach the 2 % threshold
    assert m["largest_up_gap"]["value"] == pytest.approx(0.03) and m["largest_down_gap"]["value"] == pytest.approx(-0.03)


def test_liquidity_zero_volume_and_basis_gate():
    raw = by_name(r.liquidity_profile([10.0, 20.0], [100.0, 0.0], True, window=2))
    assert raw["average_volume"]["value"] == 50.0 and raw["zero_volume_sessions"]["value"] == 1.0
    assert raw["estimated_turnover"]["value"] == 500.0                           # (10*100 + 20*0) / 2
    adjusted = by_name(r.liquidity_profile([10.0, 20.0], [100.0, 0.0], False, window=2))
    assert adjusted["estimated_turnover"]["value"] is None
    assert adjusted["estimated_turnover"]["reason"] == "ADJUSTED_PRICE_BASIS_TURNOVER_UNSUPPORTED"
    assert adjusted["average_volume"]["value"] == 50.0                           # share volume does not depend on price basis


def test_moving_average_distance_and_unexplained_gap_guard():
    assert r.average_distance([10, 10, 10, 13], 4, "ma4")["value"] == pytest.approx(13 / 10.75 - 1)
    assert r.average_distance([10, 11], 4, "ma4")["reason"] == "INSUFFICIENT_HISTORY"
    assert r.unexplained_gap([100, 100, 520]) and r.unexplained_gap([100, 19]) and not r.unexplained_gap([100, 20, 99])


def test_nonfinite_results_are_never_reported_as_values():
    m = r.metric("x", float("nan"), "u", "w", 1, "m")
    assert m["value"] is None and m["status"] == "UNAVAILABLE" and m["reason"] == "NONFINITE_RESULT"
