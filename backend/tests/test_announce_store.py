from __future__ import annotations

import datetime as dt
import gzip
import json

import pytest

from app.forecast import announce_store as AS
from app.forecast import syncstatus as SS

NOW = "2026-11-19T12:00:00Z"


def rec(sym="AAA", sid="1", day="18-Nov-2026", desc="Updates", text="x"):
    return {"symbol": sym, "seq_id": sid, "an_dt": f"{day} 10:00:00", "exchdisstime": f"{day} 10:00:01", "desc": desc, "attchmntText": text}


def test_ingest_is_idempotent_and_versions_corrections(tmp_path):
    s = AS.Store(tmp_path)
    r = s.ingest([rec(), rec(sid="2")], NOW, "t")
    assert r == {"new": 2, "corrections": 0, "unchanged": 0, "invalid": 0}
    nchunks = len(list((tmp_path / "chunks").glob("*")))
    assert s.ingest([rec(), rec(sid="2")], NOW, "t") == {"new": 0, "corrections": 0, "unchanged": 2, "invalid": 0}
    assert len(list((tmp_path / "chunks").glob("*"))) == nchunks                      # nothing new was written
    r = s.ingest([rec(text="corrected")], "2026-11-20T00:00:00Z", "t2")
    assert r["corrections"] == 1 and r["new"] == 0
    cur = {x["seq_id"]: x for x, _ in s.iter_current()}
    assert cur["1"]["attchmntText"] == "corrected" and cur["2"]["attchmntText"] == "x"
    raw = [json.loads(line) for f in (tmp_path / "chunks").glob("*") for line in gzip.decompress(f.read_bytes()).decode().splitlines()]
    assert sorted((w["key"], w["version"]) for w in raw) == [("AAA|1", 1), ("AAA|1", 2), ("AAA|2", 1)]    # the original is kept
    assert s.count() == 2


def test_conflicting_versions_inside_one_batch_get_distinct_versions(tmp_path):
    s = AS.Store(tmp_path)
    r = s.ingest([rec(text="a"), rec(text="b")], NOW, "t")
    assert r["new"] == 1 and r["corrections"] == 1
    with s._db() as db:
        assert db.execute("SELECT version FROM ann").fetchone()[0] == 2


def test_schema_change_stores_nothing(tmp_path):
    s = AS.Store(tmp_path)
    with pytest.raises(AS.SchemaChanged):
        s.ingest([{"foo": 1}, {"bar": 2}], NOW, "t")
    assert s.count() == 0 and not (tmp_path / "chunks").exists()


def feed_from(rows):
    calls = []

    def fetch(a: dt.date, b: dt.date):
        calls.append((a, b))
        return [r for r in rows if a <= AS.event_date(r) <= b]
    fetch.calls = calls
    return fetch


def test_sync_resumes_after_interruption_without_losing_rows(tmp_path):
    days = [f"{d:02d}-Nov-2026" for d in range(1, 11)]
    rows = [rec(sid=str(i), day=d) for i, d in enumerate(days)]
    s = AS.Store(tmp_path)
    inner = feed_from(rows)
    n = {"c": 0}

    def flaky(a, b):
        n["c"] += 1
        if n["c"] == 3:
            raise AS.Blocked("HTTP 429")
        return inner(a, b)

    with pytest.raises(AS.Blocked):
        AS.sync(s, dt.date(2026, 11, 10), flaky, NOW, first_start=dt.date(2026, 11, 1))
    wm = s.watermark()
    assert wm == dt.date(2026, 11, 6)                       # only the two stored chunks (1-3, 4-6) advanced it
    stats = AS.sync(s, dt.date(2026, 11, 10), inner, NOW)
    assert inner.calls[-3][0] == dt.date(2026, 11, 3)      # resumed from watermark - 3 days (overlap)
    assert s.count() == 10 and stats["new"] == 4          # rows 7-10 are new; the overlap rows were unchanged
    again = AS.sync(s, dt.date(2026, 11, 10), inner, NOW)
    assert again["new"] == 0 and again["corrections"] == 0 and s.count() == 10


def test_sync_splits_a_response_that_hits_the_cap(tmp_path):
    rows = [rec(sid=str(i), day=f"{1 + i % 3:02d}-Nov-2026") for i in range(12)]
    s = AS.Store(tmp_path)
    inner = feed_from(rows)

    stats = AS.sync(s, dt.date(2026, 11, 3), inner, NOW, chunk_days=3, cap=5, first_start=dt.date(2026, 11, 1))
    assert stats["splits"] >= 1 and s.count() == 12 and stats["new"] == 12


def test_blocked_and_schema_errors_do_not_advance_the_watermark(tmp_path):
    s = AS.Store(tmp_path)
    s.set_watermark(dt.date(2026, 11, 1), NOW)
    with pytest.raises(AS.SchemaChanged):
        AS.sync(s, dt.date(2026, 11, 5), lambda a, b: [{"x": 1}] * 10, NOW)
    assert s.watermark() == dt.date(2026, 11, 1)


def test_import_legacy_is_idempotent(tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "AAA.json.gz").write_bytes(gzip.compress(json.dumps([rec(), rec(sid="2")]).encode()))
    (legacy / "manifest.ndjson").write_text(json.dumps({"symbol": "AAA", "fetched_utc": "2026-11-19T10:00:00Z"}) + "\n")
    s = AS.Store(tmp_path / "store")
    a = AS.import_legacy(s, legacy)
    b = AS.import_legacy(s, legacy)
    assert a["new"] == 2 and b["new"] == 0 and b["unchanged"] == 2
    assert {ret for _, ret in s.iter_current()} == {"2026-11-19T10:00:00Z"}


def test_sync_status_reads_unknown_on_damage_and_merges_steps(tmp_path):
    p = tmp_path / "sync-status.json"
    assert all(v["status"] == "UNKNOWN" for v in SS.read(p)["steps"].values())
    p.write_text("{not json")
    assert all(v["status"] == "UNKNOWN" for v in SS.read(p)["steps"].values())
    SS.write_step(p, "announcements", NOW, status="OK", rows_added=5, last_event_time="2026-11-19", error=None)
    SS.write_step(p, "mto", NOW, status="FAILED", error="x" * 500)
    d = SS.read(p)
    assert d["steps"]["announcements"]["status"] == "OK" and d["steps"]["announcements"]["rows_added"] == 5
    assert d["steps"]["mto"]["status"] == "FAILED" and len(d["steps"]["mto"]["error"]) == 200
    assert d["steps"]["prices"]["status"] == "UNKNOWN"
    p.write_text(json.dumps({"schema": SS.SCHEMA, "steps": {"prices": {"status": "BANANA", "secret": "x"}}}))
    assert SS.read(p)["steps"]["prices"]["status"] == "UNKNOWN" and "secret" not in SS.read(p)["steps"]["prices"]
    with pytest.raises(ValueError):
        SS.write_step(p, "nope", NOW)


def test_records_without_a_sequence_id_never_collide_on_time_alone(tmp_path):
    """regression: legacy records have no seq_id; a Dividend and a Press Release at the same second used to share a key and one hid the other."""
    s = AS.Store(tmp_path)
    a = {"symbol": "ABB", "an_dt": "19-Feb-2008 14:34:00", "exchdisstime": "-", "desc": "Dividend", "attchmntText": "dividend of Rs 2.20", "attchmntFile": "-"}
    b = dict(a, desc="Press Release", attchmntText="press release dated 19 Feb 2008")
    r = s.ingest([a, b], NOW, "t")
    assert r["new"] == 2 and r["corrections"] == 0
    assert {x["desc"] for x, _ in s.iter_current()} == {"Dividend", "Press Release"}
    assert s.ingest([a, b], NOW, "t")["unchanged"] == 2
    # the same record seen again with only its dissemination stamp filled in is a correction of THAT record
    c = dict(a, exchdisstime="19-Feb-2008 14:35:00")
    assert s.ingest([c], NOW, "t2")["corrections"] == 1 and s.count() == 2
