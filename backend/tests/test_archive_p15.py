"""P15 archive storage: determinism, atomic writes, corruption, rollback, rights and append-only history."""
from __future__ import annotations

import gzip
import json
import shutil
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError, IntegrityError

from app.data.rights import Operation, RightsRecord, RightsRegistry
from app.research import archive_builders as B
from app.research.archive import ArchiveStore, DatasetSpec
from app.research.archive_contracts import ArchiveError, canonical_line, decompress, sha
from tests.p15_world import D, Clock, bar, make_world, price, standard_world, t_main

UTC = timezone.utc


def small_bars(n=5):
    return B.bar_records([bar("lst_x", k, price(0.001, k)) for k in range(n)])


def spec(kind="PRICE_BARS", vintage="v1", **kw):
    return DatasetSpec(kind=kind, provider="SYNTHETIC", source_id="synthetic_fixture", vintage=vintage, **kw)


def test_the_same_content_is_the_same_dataset_with_the_same_hashes_wherever_it_is_written(tmp_path):
    a, b = make_world(tmp_path / "a"), make_world(tmp_path / "b")
    first = a.store.commit_dataset(spec(), small_bars())
    again = a.store.commit_dataset(spec(), list(reversed(small_bars())))           # record order does not matter
    other = b.store.commit_dataset(spec(), small_bars())
    assert not first.deduplicated and again.deduplicated and again.dataset_id == first.dataset_id
    assert (first.dataset_id, first.content_hash, first.manifest_hash) == (other.dataset_id, other.content_hash, other.manifest_hash)
    assert len(a.store.datasets()) == 1                                            # deduplicated: no second dataset, no second set of files
    part = next((a.root / "partitions" / first.dataset_id).glob("*.ndjson.gz"))
    assert sha(decompress(part.read_bytes())) in [p["sha256"] for p in json.loads((a.root / "partitions" / first.dataset_id / "manifest.json").read_text())["partitions"]]


def test_a_vintage_label_or_different_content_is_a_different_dataset(tmp_path):
    w = make_world(tmp_path)
    one = w.store.commit_dataset(spec(vintage="v1"), small_bars(5))
    two = w.store.commit_dataset(spec(vintage="v2"), small_bars(5))
    three = w.store.commit_dataset(spec(vintage="v1"), small_bars(6))
    assert len({one.dataset_id, two.dataset_id, three.dataset_id}) == 3


def test_canonical_bytes_are_reproducible_and_row_dedup_is_strict(tmp_path):
    w = make_world(tmp_path)
    rows = small_bars(3)
    info = w.store.commit_dataset(spec(), rows + rows)                              # identical duplicate rows collapse
    assert info.record_count == 3
    conflicting = dict(rows[0], open=999.0, high=999.0, low=999.0, close=999.0)
    with pytest.raises(ArchiveError) as exc:
        w.store.commit_dataset(spec(vintage="v9"), rows + [conflicting])
    assert exc.value.code == "CONFLICTING_DUPLICATE_RECORD"
    assert canonical_line({"b": 1, "a": 2}) == b'{"a":2,"b":1}\n'
    assert w.store.verify(info.dataset_id)["ok"]


def test_an_interrupted_write_leaves_no_dataset_and_recovery_is_clean(tmp_path):
    w = make_world(tmp_path)
    def crash(point):
        if point == "after-staging":
            raise RuntimeError("power cut")
    w.store.fault = crash
    with pytest.raises(RuntimeError):
        w.store.commit_dataset(spec(), small_bars())
    assert w.store.datasets() == [] and not list((w.root / "partitions").iterdir())
    report = w.store.recover()
    assert report["quarantined"] == [] and not list((w.root / "staging").iterdir())
    w.store.fault = None
    assert not w.store.commit_dataset(spec(), small_bars()).deduplicated                 # and a retry just works


def test_a_crash_after_the_rename_but_before_the_catalogue_row_is_quarantined_not_trusted(tmp_path):
    w = make_world(tmp_path)
    def crash(point):
        if point == "after-rename":
            raise RuntimeError("power cut")
    w.store.fault = crash
    with pytest.raises(RuntimeError):
        w.store.commit_dataset(spec(), small_bars())
    assert w.store.datasets() == [] and len(list((w.root / "partitions").iterdir())) == 1       # bytes exist, but nothing may read them
    report = w.store.recover()
    assert len(report["quarantined"]) == 1 and not list((w.root / "partitions").iterdir())
    assert w.store.recover() == {"staging_removed": [], "quarantined": [], "marked_corrupt": []}   # idempotent
    w.store.fault = None
    assert not w.store.commit_dataset(spec(), small_bars()).deduplicated


def test_a_corrupted_partition_is_detected_refused_and_marked(tmp_path):
    w = make_world(tmp_path)
    info = w.store.commit_dataset(spec(), small_bars())
    part = next((w.root / "partitions" / info.dataset_id).glob("*.ndjson.gz"))
    body = decompress(part.read_bytes()).replace(b'"close":100.0', b'"close":101.0', 1)
    part.write_bytes(gzip.compress(body))                                             # a plausible, well-formed but altered partition
    report = w.store.verify(info.dataset_id)
    assert not report["ok"] and report["problems"]
    with pytest.raises(ArchiveError) as exc:
        w.store.load_records(info.dataset_id)
    assert exc.value.code == "ARCHIVE_CORRUPT"
    assert w.store.recover()["marked_corrupt"] == [info.dataset_id]
    assert w.store.current_status(info.dataset_id) == "CORRUPT" and w.store.datasets()[0]["status"] == "CORRUPT"
    part.write_bytes(b"not gzip at all")
    with pytest.raises(ArchiveError):
        w.store.load_records(info.dataset_id)
    shutil.rmtree(w.root / "partitions" / info.dataset_id)
    assert not w.store.verify(info.dataset_id)["ok"]


def test_read_rejects_corrupt_manifest_even_when_partition_bytes_are_intact(tmp_path):
    w = make_world(tmp_path)
    info = w.store.commit_dataset(spec(), small_bars())
    manifest = w.root / "partitions" / info.dataset_id / "manifest.json"
    manifest.write_text("{}")
    assert "MANIFEST_FILE_MISMATCH" in w.store.verify(info.dataset_id)["problems"]
    with pytest.raises(ArchiveError) as exc:
        w.store.load_records(info.dataset_id)
    assert exc.value.code == "ARCHIVE_CORRUPT"


def test_logical_rollback_keeps_history_and_bytes_and_respects_archive_time(tmp_path):
    w = make_world(tmp_path)
    info = w.store.commit_dataset(spec(), small_bars())
    before = w.clock.now
    w.clock.now = before + timedelta(days=1)
    w.store.rollback(info.dataset_id, "bad vintage")
    assert w.store.current_status(info.dataset_id) == "ROLLED_BACK"
    assert w.store.datasets()[0]["status"] == "ROLLED_BACK"
    assert w.store.datasets(archive_as_of=before)[0]["status"] == "COMMITTED"          # as the archive stood before the rollback
    assert (w.root / "partitions" / info.dataset_id).is_dir() and w.store.verify(info.dataset_id)["ok"]
    w.store.rollback(info.dataset_id, "again")                                         # idempotent
    with w.store.read() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tr_archive_status WHERE dataset_id = :d"), {"d": info.dataset_id}).scalar() == 2


def test_history_is_append_only_and_tampering_is_detected(tmp_path):
    w = make_world(tmp_path)
    info = w.store.commit_dataset(spec(), small_bars())
    for statement in ("UPDATE tr_archive_dataset SET kind = 'X'", "DELETE FROM tr_archive_partition", "UPDATE tr_archive_status SET status = 'COMMITTED'", "DELETE FROM tr_archive_audit",
                      f"INSERT OR REPLACE INTO tr_archive_dataset (dataset_id, kind, schema_version, provider, source_id, vintage, rights_mode, rights_json, coverage_json, created_at, record_count, quality_json, content_hash, manifest_hash, manifest_json) VALUES ('{info.dataset_id}','K','s','p','s','v','m','{{}}','{{}}','c',1,'{{}}','h','h','{{}}')",
                      "INSERT OR REPLACE INTO tr_archive_state (seq, version, active, at) VALUES (1, 'P15', 0, 'x')"):
        with pytest.raises((DatabaseError, IntegrityError)):
            with w.store.engine.begin() as conn:
                conn.exec_driver_sql(statement)
    with w.store.engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER tr_p15_tr_archive_dataset_update")
    with pytest.raises(ArchiveError) as exc:
        w.store.datasets()
    assert exc.value.code == "ARCHIVE_STORE_TAMPERED"
    w.store.upgrade()                                                                  # an explicit upgrade restores the guards
    assert w.store.datasets()[0]["dataset_id"] == info.dataset_id


def test_downgrade_is_logical_and_upgrade_returns_everything(tmp_path):
    w = make_world(tmp_path)
    info = w.store.commit_dataset(spec(), small_bars())
    w.store.downgrade()
    assert w.store.state() == "INACTIVE"
    with pytest.raises(ArchiveError) as exc:
        w.store.datasets()
    assert exc.value.code == "ARCHIVE_NOT_ACTIVE" and exc.value.status == 503
    with pytest.raises(ArchiveError):
        w.store.commit_dataset(spec(vintage="x"), small_bars())
    assert (w.root / "partitions" / info.dataset_id).is_dir()                         # nothing removed
    w.store.upgrade()
    assert w.store.state() == "ACTIVE" and w.store.verify(info.dataset_id)["ok"]


def test_foreign_tables_are_refused(tmp_path):
    w = make_world(tmp_path / "x")
    with w.store.engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE stocks (a INTEGER)")
    with pytest.raises(ArchiveError):
        w.store.upgrade()


def licensed_registry(*, permit=True, revoked=False, operations=(Operation.RETAIN, Operation.HISTORICAL_RESEARCH, Operation.INTERNAL_CALCULATION, Operation.DISPLAY)):
    return RightsRegistry(tuple(RightsRecord(f"rt_{op.value}", "TESTVENDOR", "fixture_hist", "IN", op, "historical_archive", "TEST-AGREEMENT", "v1", permit, datetime(2020, 1, 1, tzinfo=UTC),
                                             revoked_at=datetime(2026, 1, 10, tzinfo=UTC) if revoked else None) for op in operations))


def licensed_spec(**kw):
    return DatasetSpec(kind="PRICE_BARS", provider="TESTVENDOR", source_id="test_licensed_stand_in", vintage="v1", rights_mode="LICENSED", rights_dataset="fixture_hist", **kw)


def licensed_bars(n=3):
    return B.bar_records([bar("lst_x", k, price(0.001, k), provider="TESTVENDOR", rights_id="TEST_RIGHTS", source_id="test_licensed_stand_in") for k in range(n)])


def test_unknown_or_partial_rights_block_archiving_real_provider_data(tmp_path):
    w = make_world(tmp_path)
    for registry in (None, RightsRegistry(()), licensed_registry(permit=False), licensed_registry(operations=(Operation.RETAIN,)), licensed_registry(revoked=True)):
        with pytest.raises(ArchiveError) as exc:
            w.store.commit_dataset(licensed_spec(), licensed_bars(), registry=registry)
        assert exc.value.code == "RIGHTS_BLOCKED" and exc.value.status == 403
    info = w.store.commit_dataset(licensed_spec(), licensed_bars(), registry=licensed_registry())
    manifest = json.loads((w.root / "partitions" / info.dataset_id / "manifest.json").read_text())
    assert manifest["rights"]["empirical_use"] == "PERMITTED_BY_RIGHTS_NOT_VALIDATED" and manifest["rights"]["rights_ids"]


def test_a_real_provider_cannot_be_labelled_synthetic_and_real_rows_cannot_hide_in_a_synthetic_dataset(tmp_path):
    w = make_world(tmp_path)
    with pytest.raises(ArchiveError) as exc:
        w.store.commit_dataset(DatasetSpec(kind="PRICE_BARS", provider="TESTVENDOR", source_id="synthetic_fixture", vintage="v1"), licensed_bars())
    assert exc.value.code == "REAL_PROVIDER_CANNOT_BE_LABELLED_SYNTHETIC"
    with pytest.raises(ArchiveError) as exc:
        w.store.commit_dataset(spec(), licensed_bars())
    assert exc.value.code == "REAL_RECORD_IN_SYNTHETIC_DATASET"


def test_records_must_be_valid_dated_and_not_from_the_archives_future(tmp_path):
    w = make_world(tmp_path)
    good = small_bars(2)
    cases = [dict(good[0], available_at=None), dict(good[0], available_at="2026-01-01T10:00:00"), dict(good[0], session_date="2024-13-01"), dict(good[0], basis="MAGIC"),
             {k: v for k, v in good[0].items() if k != "close"}, dict(good[0], close=float("nan")), dict(good[0], **{"Weird Field": 1})]
    for index, bad in enumerate(cases):
        with pytest.raises(ArchiveError):
            w.store.commit_dataset(spec(vintage=f"bad{index}"), [bad])
    future = dict(good[0], available_at="2026-02-01T00:00:00Z", first_seen_at="2026-02-01T00:00:00Z", record_key="future")
    with pytest.raises(ArchiveError) as exc:
        w.store.commit_dataset(spec(vintage="f"), [future])
    assert exc.value.code == "RECORD_KNOWN_AFTER_ARCHIVE_TIME"
    with pytest.raises(ArchiveError):
        w.store.commit_dataset(spec(vintage="e"), [])


def test_quality_distribution_and_partitioning_are_recorded(tmp_path):
    w = standard_world(tmp_path)
    bars = [d for d in w.store.datasets(kind="PRICE_BARS")][0]
    manifest = json.loads(bars["manifest_json"])
    assert manifest["quality_distribution"] == {"VALID": bars["record_count"]} and manifest["rights"]["empirical_use"] == "BLOCKED_SYNTHETIC_FIXTURE"
    keys = [p["partition_key"] for p in manifest["partitions"]]
    assert "lst_aaa|2024" in keys and "lst_aaa|2025" in keys and keys == sorted(keys)           # listing and calendar year
    assert sum(p["row_count"] for p in manifest["partitions"]) == bars["record_count"]
    assert manifest["created_at"].endswith("Z") and manifest["schema_version"] == "P15_ARCHIVE_V1"
