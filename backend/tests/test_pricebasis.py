"""exchange-verified price-basis corrections: the sidecar is read defensively, a correction rescales ONLY the sessions before the break (prices x 1/R, volume x R, so traded value is unchanged), unknown tickers/dates are skipped, TR_PRICE_BASIS=off disables it,
and the loader applies it. The provider's early-adjusted bar (the exchange bar divided by the ratio on the break date) is made consistent with the exchange."""
from __future__ import annotations

import json

import numpy as np
import pytest

from app.forecast import pricebasis as PB
from app.forecast.longhist import LongPanel

D = 10


def panel():
    close = np.full((2, D), 100.0)
    close[0, 5:] = 25.0                                        # a 4:1 split whose bar is already divided on session 5 (the provider's early adjustment), older sessions still on the old basis
    vol = np.full((2, D), 1000.0)
    vol[0, 5:] = 4000.0
    return LongPanel(tuple(f"2024-01-{k + 1:02d}" for k in range(D)), ("AAA.NS", "BBB.NS"), close.copy(), close.copy(), close.copy(), close.copy(), close.copy(), vol, np.full(D, 100.0), np.full(D, 100.0), np.zeros(2, dtype=int))


def test_only_sessions_before_the_break_are_rescaled_and_traded_value_is_unchanged():
    p = panel()
    q = PB.apply(p, [{"ticker": "AAA.NS", "date": "2024-01-06", "ratio": 4.0}])
    assert np.allclose(q.close[0], 25.0) and np.allclose(q.open[0], 25.0) and np.allclose(q.raw_close[0], 25.0)          # the fall at the break is gone
    assert np.allclose(q.volume[0], 4000.0)                                                                              # volume is on the new share basis throughout
    assert np.allclose(q.raw_close[0] * q.volume[0], p.raw_close[0] * p.volume[0])                                       # traded value unchanged on every session
    assert np.array_equal(q.close[1], p.close[1]) and not np.shares_memory(q.close, p.close)                            # other securities untouched; a COPY
    r0 = p.close[0, 5] / p.close[0, 4]
    r1 = q.close[0, 5] / q.close[0, 4]
    assert r0 == pytest.approx(0.25) and r1 == pytest.approx(1.0)                                                       # one-session return: -75% before, 0% after


def test_unknown_ticker_date_or_bad_entries_are_skipped_not_guessed(tmp_path, monkeypatch):
    p = panel()
    q = PB.apply(p, [{"ticker": "ZZZ.NS", "date": "2024-01-06", "ratio": 4.0}, {"ticker": "AAA.NS", "date": "2030-01-01", "ratio": 4.0}])
    assert np.array_equal(q.close, p.close)
    monkeypatch.delenv("TR_PRICE_BASIS", raising=False)
    (tmp_path / PB.SIDECAR).write_text(json.dumps({"schema": PB.SCHEMA, "corrections": [{"ticker": "AAA.NS", "date": "2024-01-06", "ratio": 4.0}, {"ticker": "BAD", "date": "x", "ratio": 0.5}, "junk", {"ticker": 1, "date": "d", "ratio": 2}]}))
    assert PB.load_sidecar(tmp_path) == [{"ticker": "AAA.NS", "date": "2024-01-06", "ratio": 4.0}]


def test_wrong_schema_unreadable_file_and_the_off_switch(tmp_path, monkeypatch):
    monkeypatch.delenv("TR_PRICE_BASIS", raising=False)
    assert PB.load_sidecar(tmp_path) == []                                                       # no sidecar: nothing applied
    f = tmp_path / PB.SIDECAR
    f.write_text("{not json")
    assert PB.load_sidecar(tmp_path) == []
    f.write_text(json.dumps({"schema": "OTHER", "corrections": [{"ticker": "AAA.NS", "date": "2024-01-06", "ratio": 4.0}]}))
    assert PB.load_sidecar(tmp_path) == []
    f.write_text(json.dumps({"schema": PB.SCHEMA, "corrections": [{"ticker": "AAA.NS", "date": "2024-01-06", "ratio": 4.0}]}))
    assert len(PB.load_sidecar(tmp_path)) == 1
    monkeypatch.setenv("TR_PRICE_BASIS", "off")
    assert PB.load_sidecar(tmp_path) == []                                                       # reproduces the uncorrected panel


def test_the_loader_applies_the_sidecar_unless_switched_off(tmp_path, monkeypatch):
    import gzip

    import pandas as pd
    from app.forecast.longhist import load_store
    monkeypatch.delenv("TR_PRICE_BASIS", raising=False)
    idx = pd.bdate_range("2024-01-01", periods=30)
    def write(sym, close, vol):
        df = pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close, "Adj Close": close, "Volume": vol, "Dividends": 0.0, "Stock Splits": 0.0}, index=idx)
        df.index.name = "date"
        with gzip.open(tmp_path / f"{sym}.csv.gz", "wt") as fh:
            df.to_csv(fh)
    close = np.full(30, 400.0)
    close[15:] = 100.0
    vol = np.full(30, 1000.0)
    vol[15:] = 4000.0
    write("^NSEI", np.full(30, 20000.0), np.zeros(30))
    write("AAA.NS", close, vol)
    (tmp_path / "manifest.ndjson").write_text("\n".join(json.dumps({"symbol": s, "rows": 30}) for s in ("^NSEI", "AAA.NS")) + "\n")
    base = load_store(tmp_path)
    assert base.close[0, 14] == pytest.approx(400.0) and base.close[0, 15] == pytest.approx(100.0)
    (tmp_path / PB.SIDECAR).write_text(json.dumps({"schema": PB.SCHEMA, "corrections": [{"ticker": "AAA.NS", "date": base.dates[15], "ratio": 4.0}]}))
    fixed = load_store(tmp_path)
    assert fixed.close[0, 14] == pytest.approx(100.0) and fixed.volume[0, 14] == pytest.approx(4000.0)
    monkeypatch.setenv("TR_PRICE_BASIS", "off")
    assert load_store(tmp_path).close[0, 14] == pytest.approx(400.0)


def test_a_series_the_provider_has_since_repaired_is_not_corrected_twice():
    p = panel()
    repaired = PB.apply(p, [{"ticker": "AAA.NS", "date": "2024-01-06", "ratio": 4.0}])       # first correction: the stored break is gone afterwards
    again = PB.apply(repaired, [{"ticker": "AAA.NS", "date": "2024-01-06", "ratio": 4.0}])
    assert np.array_equal(again.close, repaired.close) and np.array_equal(again.volume, repaired.volume)
    flat = panel()
    flat.close[0, :] = 25.0                                                                  # a refreshed download that is already consistent
    flat.open[0, :] = 25.0
    assert np.array_equal(PB.apply(flat, [{"ticker": "AAA.NS", "date": "2024-01-06", "ratio": 4.0}]).close, flat.close)


def test_new_records_state_their_price_data_version(tmp_path, monkeypatch):
    monkeypatch.delenv("TR_PRICE_BASIS", raising=False)
    assert PB.version(tmp_path)["price_basis"] == "UNCORRECTED_PROVIDER_SERIES"
    (tmp_path / PB.SIDECAR).write_text(json.dumps({"schema": PB.SCHEMA, "corrections": [{"ticker": "AAA.NS", "date": "2024-01-06", "ratio": 4.0}]}))
    v = PB.version(tmp_path)
    assert v["price_basis"] == "SIDECAR_V1" and v["price_basis_corrections"] == 1 and v["price_basis_securities"] == ["AAA.NS"] and len(v["price_basis_sidecar_sha256"]) == 64
    monkeypatch.setenv("TR_PRICE_BASIS", "off")
    assert PB.version(tmp_path)["price_basis"] == "UNCORRECTED_PROVIDER_SERIES"
