"""content-addressed input snapshots: an exact round trip, deduplication across origins (an unchanged history costs nothing, a re-adjusted security costs only its own chunks), tamper and missing-blob detection, month-chunked filing versions, and the offline guard that forbids reading the provider working copy."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from app.forecast import inputstore as IS
from app.forecast.longhist import LongPanel
from app.forecast.shadow import data_hash

N = 5


def make_panel(D=700, seed=1):
    rng = np.random.default_rng(seed)
    import pandas as pd
    dates = tuple(d.strftime("%Y-%m-%d") for d in pd.bdate_range("2024-01-01", periods=D))
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, (N, D)), axis=1))
    close[1, :30] = np.nan
    arr = {k: close * f for k, f in (("open", 1.001), ("high", 1.01), ("low", 0.99), ("close", 1.0), ("raw_close", 1.05))}
    vol = rng.integers(1000, 9000, (N, D)).astype(float)
    return LongPanel(dates, tuple(f"S{k}.NS" for k in range(N)), arr["open"], arr["high"], arr["low"], arr["close"], arr["raw_close"], vol, np.linspace(100, 120, D), np.linspace(200, 260, D), np.zeros(N, dtype=int))


def cut(p, n):
    import dataclasses
    return dataclasses.replace(p, dates=p.dates[:n], open=p.open[:, :n], high=p.high[:, :n], low=p.low[:, :n], close=p.close[:, :n], raw_close=p.raw_close[:, :n], volume=p.volume[:, :n], bench=p.bench[:n], bench500=p.bench500[:n])


def test_round_trip_is_exact_including_nan_and_the_input_hash(tmp_path):
    p = make_panel()
    st = IS.Store(tmp_path)
    o = len(p.dates) - 1
    chunks = IS.snapshot_panel(st, p, o)
    q = IS.rebuild_panel(st, chunks)
    for k in ("open", "high", "low", "close", "raw_close", "volume", "bench", "bench500"):
        assert np.array_equal(getattr(p, k), getattr(q, k), equal_nan=True), k
    assert q.dates == p.dates and q.tickers == p.tickers and data_hash(q, o) == data_hash(p, o)


def test_a_later_origin_with_unchanged_history_shares_every_old_blob_and_a_readjusted_security_costs_only_its_own_chunks(tmp_path):
    p = make_panel()
    st = IS.Store(tmp_path)
    IS.snapshot_panel(st, cut(p, 600), 599)
    first = IS.disk_cost(st)
    st.reset()
    IS.snapshot_panel(st, cut(p, 605), 604)                                          # five sessions later, nothing re-adjusted
    c = IS.disk_cost(st)
    years = len({d[:4] for d in p.dates[:605]})
    assert c["new_blobs"] <= N + 2 * 2 and c["reused_blobs"] > first["new_blobs"] - 10          # only the open year of each security (and the benchmarks) is new
    st.reset()
    q = cut(p, 605)
    q.close[2, :400] *= 0.9                                                           # a dividend re-adjusts the older history of ONE security
    IS.snapshot_panel(st, q, 604)
    c2 = IS.disk_cost(st)
    assert c2["new_blobs"] <= years + 1 and c2["new_blobs"] >= 1                      # that security's chunks, nothing else


def test_a_corrupted_or_missing_blob_is_detected(tmp_path):
    p = make_panel(D=300)
    st = IS.Store(tmp_path)
    ch = IS.snapshot_panel(st, p, 299)
    man = IS.put_manifest(st, {"origin_session": p.dates[299], "origin_index": 299, "blobs": {"panel": ch}, "hashes": {}})
    assert IS.verify_manifest(st, man)["origin_index"] == 299
    victim = st.path(ch["blobs"][next(iter(ch["blobs"]))][0])
    raw = victim.read_bytes()
    victim.write_bytes(raw[:-6] + bytes([raw[-6] ^ 0xFF]) + raw[-5:])
    with pytest.raises(Exception):
        IS.verify_manifest(st, man)
    victim.unlink()
    with pytest.raises(IS.InputStoreError):
        IS.verify_manifest(st, man)


def test_filing_versions_are_chunked_by_publication_month_and_a_revision_touches_one_month(tmp_path):
    st = IS.Store(tmp_path)
    recs = [{"seq": f"I{k}", "symbol": "AAA", "publish": f"2026-{m:02d}-1{k} 10:00:00", "items": {"sales": 1.0 * k}} for m in (1, 2, 3) for k in (1, 2)]
    spec = IS.snapshot_records(st, recs, "2026-03-31")
    assert set(spec) == {"2026-01", "2026-02", "2026-03"} and IS.rebuild_records(st, spec) == sorted(recs, key=lambda r: (r["publish"], r["seq"]))
    st.reset()
    spec2 = IS.snapshot_records(st, recs + [{"seq": "REV", "symbol": "AAA", "publish": "2026-03-20 09:00:00", "items": {"sales": 9.0}}], "2026-03-31")
    assert st.new_blobs == 1 and spec2["2026-01"] == spec["2026-01"] and spec2["2026-03"] != spec["2026-03"]
    assert set(IS.snapshot_records(IS.Store(tmp_path / "x"), recs, "2026-02-28")) == {"2026-01", "2026-02"}          # nothing published after the origin is retained


def test_code_snapshot_changes_hash_when_a_file_changes(tmp_path):
    (tmp_path / "pkg").mkdir()
    f = tmp_path / "pkg" / "a.py"
    f.write_text("x = 1\n")
    st = IS.Store(tmp_path / "s")
    h1 = IS.code_snapshot(st, tmp_path, ("pkg/*.py",))
    f.write_text("x = 2\n")
    h2 = IS.code_snapshot(st, tmp_path, ("pkg/*.py",))
    assert h1["code_sha256"] != h2["code_sha256"] and st.get(h1["files"]["pkg/a.py"]) == b"x = 1\n"                   # the OLD source still resolves


def test_the_offline_guard_forbids_reads_under_the_forbidden_root_only(tmp_path):
    secret, ok = tmp_path / "provider" / "x.csv", tmp_path / "journal" / "y.json"
    secret.parent.mkdir()
    ok.parent.mkdir()
    secret.write_text("a")
    ok.write_text("b")
    code = (f"import sys; sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r}); from app.forecast import inputstore as IS; IS.offline_guard([{str(secret.parent)!r}], allowed=[{str(ok.parent)!r}])\n"
            f"print(open({str(ok)!r}).read())\ntry:\n    open({str(secret)!r}).read(); print('READ')\nexcept PermissionError:\n    print('REFUSED')")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.stdout.split() == ["b", "REFUSED"], r.stderr


def test_a_valid_blob_whose_content_does_not_match_its_hash_is_refused(tmp_path):
    import gzip
    st = IS.Store(tmp_path)
    sha = st.put(b"the retained bytes")
    st.path(sha).write_bytes(gzip.compress(b"substituted bytes", mtime=0))                  # a well-formed gzip file: only the sha256 check can catch it
    with pytest.raises(IS.InputStoreError, match="does not match its hash"):
        st.get(sha)
