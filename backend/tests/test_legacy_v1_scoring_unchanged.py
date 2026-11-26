"""The scanner was edited (member accounting, D10) and the universe record gained an ISIN. The frozen legacy_v1 SCORES must be exactly what the original code produces.

This is a differential test: it loads the ORIGINAL scanner from the original Git commit (3978dbb) and the current one, feeds both identical deterministic price data, and requires every record the
scoring function writes to be identical. A securities the original could not score must still write nothing. signals/* and data/fetcher.py must be byte-identical to the original commit."""
from __future__ import annotations

import hashlib
import importlib.util
import subprocess
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import app.scanner as current
from app.data.universe import StockInfo

REPO = Path(__file__).resolve().parents[2]
ORIGINAL = "3978dbb79118e08760a55ebfcd6629fb3af69bbb"


def git_show(path: str) -> bytes | None:
    r = subprocess.run(["git", "show", f"{ORIGINAL}:{path}"], cwd=REPO, capture_output=True)
    return r.stdout if r.returncode == 0 else None


pytestmark = pytest.mark.skipif(git_show("backend/app/scanner.py") is None, reason="the original commit is not available in this checkout")


def frame(seed: int, n: int = 420, bad_tail: bool = False) -> pd.DataFrame:
    rnd = np.random.default_rng(seed)
    close = 100 * np.cumprod(1 + rnd.normal(0.0005, 0.015, n))
    idx = pd.bdate_range(end="2026-11-09", periods=n)
    df = pd.DataFrame({"Open": close * (1 + rnd.normal(0, 0.003, n)), "High": close * 1.01, "Low": close * 0.99, "Close": close, "Volume": rnd.integers(10_000, 2_000_000, n).astype(float)}, index=idx)
    if bad_tail:
        df.loc[:, "Close"] = np.nan
    return df


def load_original(tmp_path):
    path = tmp_path / "scanner_original.py"
    path.write_bytes(git_show("backend/app/scanner.py"))
    spec = importlib.util.spec_from_file_location("scanner_original", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(module, monkeypatch, tickers, frames, bench):
    records = []
    monkeypatch.setattr(module, "upsert_scan_result", lambda record, engine: records.append(record))
    monkeypatch.setattr(module, "get_fundamentals", lambda t: {"pe_ratio": 12.5, "market_cap": 1e10, "beta": 1.1, "roe": 0.15})
    from app.signals.relative_strength import compute_rs_raw, rank_universe
    raw = {t: compute_rs_raw(frames[t]) for t in tickers}
    ranks = rank_universe(raw)
    out = {}
    for t in tickers:
        info = StockInfo(t, f"{t} Ltd", "Sector", "Industry")
        out[t] = module._scan_single(ticker=t, df=frames[t], bench_df=bench, rs_rank=ranks.get(t, 50.0), mom_result=None, mom_12_1_score=55.0, info=info, scan_dt=date(2026, 11, 9), engine=None)
    return records, out


def test_every_score_record_is_identical_to_the_original_scanner(tmp_path, monkeypatch):
    original = load_original(tmp_path)
    tickers = [f"T{i}.NS" for i in range(12)]
    frames = {t: frame(i) for i, t in enumerate(tickers)}
    bench = frame(99)
    old_records, _ = run(original, monkeypatch, tickers, frames, bench)
    new_records, outcomes = run(current, monkeypatch, tickers, frames, bench)
    assert len(old_records) == len(new_records) == 12
    for a, b in zip(old_records, new_records):
        assert a.keys() == b.keys() and a == b, f"a score record differs for {a.get('ticker')}"
    assert all(o[0] == "SCORED" for o in outcomes.values())


def test_a_security_the_original_could_not_score_still_writes_nothing_but_is_now_named(tmp_path, monkeypatch):
    original = load_original(tmp_path)
    tickers = ["BAD.NS", "SHORT.NS"]
    frames = {"BAD.NS": frame(1, bad_tail=True), "SHORT.NS": frame(2, n=10)}
    old_records, old_out = run(original, monkeypatch, tickers, frames, frame(3))
    new_records, new_out = run(current, monkeypatch, tickers, frames, frame(3))
    assert old_records == [] and new_records == [], "no score is written for an unscorable security, before or after"
    assert old_out == {"BAD.NS": None, "SHORT.NS": None}, "the original returned nothing and the caller still counted it as scanned"
    assert new_out["BAD.NS"][0] == "INVALID_PRICE_DATA" and new_out["SHORT.NS"][0] == "INSUFFICIENT_HISTORY"


def test_the_signals_and_the_fetcher_are_byte_identical_to_the_original_commit():
    base = REPO / "backend" / "app"
    names = sorted(p.name for p in (base / "signals").glob("*.py"))
    assert names, "signals present"
    for name in names:
        original = git_show(f"backend/app/signals/{name}")
        assert original is not None and hashlib.sha256((base / "signals" / name).read_bytes()).hexdigest() == hashlib.sha256(original).hexdigest(), f"signals/{name} changed"
    assert (base / "data" / "fetcher.py").read_bytes() == git_show("backend/app/data/fetcher.py"), "data/fetcher.py changed"
