"""Independent hand-vector checks against all ten frozen production factors.

Values here are derived from the supplied arithmetic fixtures, not from an
oracle calling another implementation of the same signal.
"""
from __future__ import annotations

import math
import statistics

import numpy as np
import pandas as pd
import pytest

from app.signals.relative_strength import compute_rs_raw
from app.signals.momentum import compute_momentum
from app.signals.trend_template import compute_trend_template
from app.signals.vcp import compute_vcp, _find_swings
from app.signals.mansfield import compute_mansfield
from app.signals.frog_in_pan import compute_fip
from app.signals.volume import compute_volume
from app.signals.adx_signal import compute_adx
from app.quant.oracles import mansfield_aligned, sharpe_like


def frame(closes, *, volumes=None, high=None, low=None):
    n = len(closes)
    return pd.DataFrame({
        "Close": closes,
        "Open": closes,
        "High": high if high is not None else closes,
        "Low": low if low is not None else closes,
        "Volume": volumes if volumes is not None else [1000.] * n,
    }, index=pd.date_range("2024-01-01", periods=n, freq="B"))


def test_weighted_rs_uses_four_distinct_windows_and_downtrend():
    prices = [100.] * 253
    prices[-253], prices[-190], prices[-127], prices[-64], prices[-1] = 80, 90, 110, 105, 120
    expected = .4 * (120 / 105 - 1) + .2 * (120 / 110 - 1) + .2 * (120 / 90 - 1) + .2 * (120 / 80 - 1)
    assert compute_rs_raw(frame(prices)) == pytest.approx(expected)
    falling = [100.] * 253
    falling[-1] = 80
    assert compute_rs_raw(frame(falling)) == pytest.approx(-.20)


def test_12_minus_1_and_high_proximity_exact():
    prices = [100.] * 254
    prices[-253] = 80
    prices[-22] = 120
    prices[-1] = 110
    got = compute_momentum(frame(prices))
    assert got.momentum_12_1 == pytest.approx(.5)
    # Trailing 252 excludes the old 80; low=100, high=120, last=110.
    assert got.high_proximity_score == pytest.approx(50)
    assert compute_momentum(frame([100.] * 21)).momentum_12_1 == 0  # legacy fallback only


def test_trend_criteria_exact_up_and_down():
    up = compute_trend_template(frame([100 + i for i in range(300)]), 95)
    down = compute_trend_template(frame([400 - i for i in range(300)]), 95)
    assert up.criteria == {
        "above_ma50": True, "above_ma150": True, "above_ma200": True,
        "ma150_above_ma200": True, "ma200_rising": True, "above_52wk_low": True,
        "near_52wk_high": True, "rs_rank_gate": True,
    }
    assert up.score == 100
    assert down.criteria == {
        "above_ma50": False, "above_ma150": False, "above_ma200": False,
        "ma150_above_ma200": False, "ma200_rising": False, "above_52wk_low": False,
        "near_52wk_high": False, "rs_rank_gate": True,
    }
    assert down.score == 12.5


def test_vcp_exact_swings_stages_volume_pivot_and_score():
    prices = np.linspace(100, 149, 80).tolist()
    volumes = [1200.] * 80
    for trough, volume in ((105, 1000), (120, 800), (135, 600)):
        arc = np.r_[np.linspace(150, trough, 11), np.linspace(trough, 149, 10)[1:]]
        prices.extend(arc.tolist())
        volumes.extend([volume] * len(arc))
    prices.extend(np.linspace(149, 150, 10).tolist())
    volumes.extend([500.] * 10)
    assert _find_swings(np.array(prices), "high") == [80, 100, 120]
    assert _find_swings(np.array(prices), "low") == [90, 110, 130]
    got = compute_vcp(frame(prices, volumes=volumes))
    assert got.detected
    assert got.contraction_pcts == [30., 20., 10.]
    assert got.volume_ratios == [.8, .75]
    assert got.contractions == 3
    assert got.pivot == 150
    assert got.score == 66.0  # 0.4*(1-.1)*100 + 0.6*(2/4)*100


def test_full_legacy_scanner_fixture_byte_stable(monkeypatch):
    import json
    from datetime import date
    from pathlib import Path
    from types import SimpleNamespace
    from app import scanner
    from app import exporter

    class FixedDate:
        @staticmethod
        def today():
            return date(2026, 1, 30)

    prices = {
        "UP": frame([100 + i * .2 for i in range(300)]),
        "DOWN": frame([200 - i * .2 for i in range(300)]),
        "^NSEI": frame([100.] * 300),
    }
    monkeypatch.setattr(scanner, "date", FixedDate)
    monkeypatch.setattr(scanner, "load_universe", lambda: [
        SimpleNamespace(ticker=t, name=t, sector="Synthetic", industry="Fixture")
        for t in ("UP", "DOWN")
    ])
    monkeypatch.setattr(scanner, "ensure_prices", lambda *args, **kwargs: None)
    monkeypatch.setattr(scanner, "ensure_fundamentals", lambda *args, **kwargs: None)
    monkeypatch.setattr(scanner, "get_price_df", lambda ticker: prices[ticker])
    monkeypatch.setattr(scanner, "get_fundamentals", lambda ticker: {})
    monkeypatch.setattr(scanner, "log_scan_end", lambda *args: None)
    monkeypatch.setattr(exporter, "export_static_snapshot", lambda *args: None)
    records = []
    monkeypatch.setattr(scanner, "upsert_scan_result", lambda row, engine: records.append(row))
    monkeypatch.setattr(scanner, "record_scan_members", lambda *args, **kwargs: None)       # member accounting is persisted separately; the pinned score bytes below do not depend on it
    projection = (
        "ticker", "scan_date", "rs_rank", "rs_score", "momentum_12_1",
        "momentum_12_1_score", "trend_template_score", "vcp_score",
        "mansfield_score", "high_proximity_score", "frog_in_pan_score",
        "risk_adj_score", "volume_score", "adx_score", "composite_score",
    )

    def one_run():
        records.clear()
        result = scanner._run_full_scan_impl(None, 1)
        assert {k: result[k] for k in ("scanned", "errors", "scan_date")} == {"scanned": 2, "errors": 0, "scan_date": "2026-01-30"}
        assert result["accounting"]["scored"] == 2, "both fixture securities are accounted for as scored"
        assert len(records) == 2
        return json.dumps([{key: str(row[key]) if key == "scan_date" else row[key]
                            for key in projection} for row in records],
                          sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

    first = one_run()
    expected = (Path(__file__).parent / "fixtures/legacy_v1_scanner.json").read_bytes().strip()
    assert first == expected
    assert one_run() == first


def test_mansfield_legacy_stage_score_and_recorded_interval_delta():
    stock = frame([100.] * 252 + [120.])
    benchmark = frame([100.] * 253)
    got = compute_mansfield(stock, benchmark)
    assert (got.stage, got.stage2, got.mansfield_rs, got.score) == (2, True, .2, 85.)
    # Legacy uses index -252 (251 intervals); strict candidate uses -253.
    changed = frame([100.] + [200.] * 251 + [300.])
    legacy = compute_mansfield(changed, benchmark)
    candidate = mansfield_aligned(
        [(str(d.date()), float(v)) for d, v in changed.Close.items()],
        [(str(d.date()), float(v)) for d, v in benchmark.Close.items()],
    )
    assert legacy.mansfield_rs == .5
    assert candidate == 2.


def test_fip_exact_continuous_and_flat_paths():
    continuous = compute_fip(frame([100 + i for i in range(253)]))
    flat = compute_fip(frame([100.] * 253))
    assert (continuous.id_metric, continuous.fip_score) == (-1., 100.)
    assert (flat.id_metric, flat.fip_score) == (0., 50.)


def test_sharpe_uses_actual_125_returns_and_annual_arithmetic_rate():
    returns = [.01, .03] * 62 + [.01]
    prices = [100.]
    for r in returns:
        prices.append(prices[-1] * (1 + r))
    got = compute_momentum(frame(prices))
    expected = (statistics.mean(returns) * 252 - .065) / (statistics.stdev(returns) * math.sqrt(252))
    assert got.risk_adj_momentum == pytest.approx(round(expected, 4))
    assert sharpe_like(returns) == pytest.approx(expected)
    with pytest.raises(ValueError):
        sharpe_like(returns, risk_free_rate_annual=math.nan)
    assert compute_momentum(frame([100.] * 126)).risk_adj_momentum == 0  # legacy zero-vol fallback


def test_volume_down_day_pocket_pivot_and_surge():
    closes = [100.] * 21
    closes[-5] = 99  # prior down day inside 10-session reference
    closes[-1] = 101  # today up
    got = compute_volume(frame(closes, volumes=[10.] * 20 + [30.]))
    assert (got.volume_surge, got.pocket_pivot, got.vol_ratio, got.score) == (True, True, 3., 100.)
    no_down = compute_volume(frame([100.] * 20 + [101.], volumes=[10.] * 20 + [20.]))
    assert (no_down.pocket_pivot, no_down.vol_ratio, no_down.score) == (False, 2., 50.)
    assert compute_volume(frame([100.] * 21, volumes=[0.] * 21)).score == 0


def test_adx_exact_directional_extremes_from_ohlc():
    up = [100. + i for i in range(80)]
    strong = compute_adx(frame(up, high=[x + 1 for x in up], low=[x - 1 for x in up]))
    assert (strong.adx, strong.score) == (100., 100.)
    flat = compute_adx(frame([100.] * 80, high=[101.] * 80, low=[99.] * 80))
    assert (flat.adx, flat.score) == (0., 0.)
