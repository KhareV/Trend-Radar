"""Independent end-to-end attacks on P03 publication evidence at the P15 boundary."""
from __future__ import annotations

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import threading

import pytest
from sqlalchemy import text

from app.research import archive_builders as B
from app.research.archive_contracts import ArchiveError, digest_json, iso_instant
from app.research.replay import replay
from app.scans.generations import publications
from tests.p15_world import D, DAYS, after_close, ist, publish_generation, standard_world


def _setup(tmp_path):
    w = standard_world(tmp_path / "world")
    store, pins = publish_generation(tmp_path, w, [(D, after_close(D, 45))])
    w.clock.now = datetime(2026, 2, 1, tzinfo=timezone.utc)
    records = B.generation_records(store, pins[0], method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE")
    return w, store, pins[0], records


def _saved(w, instant):
    return replay(w.store, as_of_utc=instant, universe_id="U_FIXTURE", method_id="legacy_v1")


def test_original_receipt_controls_before_equal_after_and_late_archive_import(tmp_path):
    w, store, pin, records = _setup(tmp_path)
    w.commit("SAVED_OBSERVATIONS", records, "trusted-generation")
    publication = after_close(D, 45)
    assert _saved(w, after_close(D, 44))["validity"] == "UNREPRODUCIBLE"
    assert _saved(w, publication)["saved"]["state"] == "AVAILABLE"
    assert _saved(w, after_close(D, 46))["saved"]["state"] == "AVAILABLE"
    assert store.publication_receipt(pin.scan_run_id)["published_at"] == publication.isoformat()
    assert w.clock.now > publication  # importing later did not invent a new availability time


def test_backdated_wrapper_and_self_consistent_digest_cannot_make_future_generation_available(tmp_path):
    w, _, _, records = _setup(tmp_path)
    original = records[0]
    attacks = (
        {"session_date": "2024-04-01", "published_at": "2024-04-01T10:45:00Z"},
        {"manifest_sha256": "f" * 64},
        {"method_id": "pit_core_v1"},
        {"universe_revision_id": "forged"},
        {"publication": {**original["publication"], "published_at": "2024-04-01T10:45:00+00:00"}},
    )
    for index, alteration in enumerate(attacks):
        forged = [{**original, **alteration}, *records[1:]]
        forged[0]["items_digest"] = digest_json(sorted((r["payload"] for r in forged[1:]), key=lambda x: x["listing_id"]))
        with pytest.raises(ArchiveError):
            w.commit("SAVED_OBSERVATIONS", forged, f"forged-{index}")
    assert _saved(w, after_close(D, 45))["validity"] == "UNREPRODUCIBLE"


def test_missing_authoritative_p03_store_cannot_mint_trusted_archive(tmp_path):
    w, store, _, records = _setup(tmp_path)
    w.store.publication_store = None
    with pytest.raises(ArchiveError, match="UNVERIFIED_PROVENANCE"):
        w.commit("SAVED_OBSERVATIONS", records, "no-source")
    w.store.publication_store = store
    assert w.commit("SAVED_OBSERVATIONS", records, "with-source").dataset_id


def test_swapped_observations_fail_even_when_wrapper_digest_is_recomputed(tmp_path):
    w = standard_world(tmp_path / "world")
    store, pins = publish_generation(tmp_path, w, [(D, after_close(D, 45)), (D + 3, after_close(D + 3, 45))])
    w.clock.now = datetime(2026, 2, 1, tzinfo=timezone.utc)
    first = B.generation_records(store, pins[0], method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE")
    second = B.generation_records(store, pins[1], method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE")
    forged = [dict(first[0]), *[{**row, "payload": second[i]["payload"]} for i, row in enumerate(first[1:], 1)]]
    forged[0]["items_digest"] = digest_json(sorted((r["payload"] for r in forged[1:]), key=lambda x: x["listing_id"]))
    with pytest.raises(ArchiveError):
        w.commit("SAVED_OBSERVATIONS", forged, "swapped")


@pytest.mark.parametrize("field", ["session_date", "published_at", "manifest_sha256", "method_id", "universe_revision_id", "scan_run_id", "price_basis"])
def test_modified_header_cannot_backdate_or_reidentify_a_generation(tmp_path, field):
    w, source, pin, rows = _setup(tmp_path)
    forged = deepcopy(rows)
    values = {"session_date": DAYS[100].isoformat(), "published_at": iso_instant(after_close(100, 45)),
              "manifest_sha256": "f" * 64, "method_id": "invented", "universe_revision_id": "earlier-membership",
              "scan_run_id": "other-run", "price_basis": "RAW"}
    forged[0][field] = values[field]
    with pytest.raises(ArchiveError):
        w.commit("SAVED_OBSERVATIONS", forged, "forged")
    assert not w.store.datasets(kind="SAVED_OBSERVATIONS")
    assert _saved(w, after_close(100, 60))["validity"] == "UNREPRODUCIBLE"


def test_forged_self_consistent_receipt_and_wrapper_are_insufficient(tmp_path):
    w, source, pin, rows = _setup(tmp_path)
    forged = deepcopy(rows)
    earlier = iso_instant(after_close(100, 45))
    forged[0]["session_date"] = DAYS[100].isoformat()
    forged[0]["published_at"] = earlier
    forged[0]["source_manifest"]["session_date"] = DAYS[100].isoformat()
    forged[0]["manifest_sha256"] = digest_json(forged[0]["source_manifest"])
    receipt = forged[0]["publication"]
    receipt["published_at"], receipt["manifest_digest"] = earlier, forged[0]["manifest_sha256"]
    receipt["receipt_sha256"] = digest_json({k: receipt[k] for k in ("scan_run_id", "pointer_version", "manifest_digest", "published_at")})
    forged[0]["items_digest"] = digest_json(sorted((r["payload"] for r in forged[1:]), key=lambda r: r["listing_id"]))
    with pytest.raises(ArchiveError):
        w.commit("SAVED_OBSERVATIONS", forged, "self-consistent-forgery")
    w.commit("SAVED_OBSERVATIONS", rows, "authentic")
    assert _saved(w, after_close(100, 60))["validity"] == "UNREPRODUCIBLE"
    assert _saved(w, after_close(D, 45))["saved"]["state"] == "AVAILABLE"


@pytest.mark.parametrize("damage", ["manifest_file", "manifest_database", "publication_timestamp", "missing_publication", "raw_payload"])
def test_corrupt_or_missing_original_evidence_cannot_be_imported(tmp_path, damage):
    w, source, pin, rows = _setup(tmp_path)
    run = pin.scan_run_id
    if damage == "manifest_file":
        (source.private_root / run / "manifest.json").write_text("{}")
    else:
        with source.engine.begin() as conn:
            if damage == "manifest_database":
                conn.execute(text("UPDATE tr_scan_manifest SET payload_json = '{}' WHERE scan_run_id = :r"), {"r": run})
            elif damage == "publication_timestamp":
                conn.execute(text("UPDATE tr_scan_run SET finished_at = :p WHERE scan_run_id = :r"), {"r": run, "p": iso_instant(after_close(100, 45))})
            elif damage == "raw_payload":
                conn.execute(text("UPDATE tr_scan_payload SET payload_json = '{}' WHERE scan_run_id = :r"), {"r": run})
            else:
                # An old published run may exist without an original receipt. Do not backfill one.
                triggers = conn.execute(text("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=:table"), {"table": publications.name}).scalars().all()
                for trigger in triggers:
                    conn.exec_driver_sql(f'DROP TRIGGER "{trigger}"')
                conn.execute(publications.delete().where(publications.c.scan_run_id == run))
    with pytest.raises(ArchiveError) as exc:
        w.commit("SAVED_OBSERVATIONS", rows, "bad-original")
    assert exc.value.code == "UNVERIFIED_PROVENANCE"
    assert not w.store.datasets(kind="SAVED_OBSERVATIONS")


def test_legacy_archive_without_trusted_ingestion_marker_is_unreproducible(tmp_path, monkeypatch):
    w, source, pin, rows = _setup(tmp_path)
    commit = w.store._commit_locked
    def old_writer(*args):
        args = list(args)
        manifest = dict(args[2])
        manifest.pop("publication_provenance")
        args[2], args[3] = manifest, digest_json(manifest)
        return commit(*args)
    monkeypatch.setattr(w.store, "_commit_locked", old_writer)
    info = w.commit("SAVED_OBSERVATIONS", rows, "legacy-without-ingestion-proof")
    assert w.store.verify(info.dataset_id)["ok"]
    result = _saved(w, after_close(D, 60))
    assert result["validity"] == "UNREPRODUCIBLE" and result["saved"] is None
    assert {"kind": "SAVED_OBSERVATIONS", "reason": "UNVERIFIED_PROVENANCE"} in result["gaps"]
    # A trusted second copy must not silently hide the unverified original dataset.
    monkeypatch.setattr(w.store, "_commit_locked", commit)
    w.commit("SAVED_OBSERVATIONS", rows, "trusted-copy")
    assert _saved(w, after_close(D, 60))["validity"] == "UNREPRODUCIBLE"


def test_exact_publication_equality_and_repeated_late_imports(tmp_path):
    w, source, pin, rows = _setup(tmp_path)
    publication = after_close(D, 45)
    assert w.clock.now > publication
    w.commit("SAVED_OBSERVATIONS", rows, "later-import")
    assert _saved(w, publication - timedelta(microseconds=1))["saved"]["state"] == "NO_SAVED_GENERATION_AT_AS_OF"
    first = _saved(w, publication)["saved"]
    assert first["state"] == "AVAILABLE" and first["scan_run_id"] == pin.scan_run_id
    w.commit("SAVED_OBSERVATIONS", deepcopy(rows), "second-import")
    assert _saved(w, publication)["saved"] == first


def test_publication_uses_the_exact_utc_instant_across_india_midnight(tmp_path):
    w = standard_world(tmp_path / "world")
    publication = ist(DAYS[D + 1], 0, 15)
    source, pins = publish_generation(tmp_path, w, [(D, publication)])
    assert publication.date() == DAYS[D]
    rows = B.generation_records(source, pins[0], method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE")
    w.commit("SAVED_OBSERVATIONS", rows, "local-midnight")
    assert _saved(w, publication - timedelta(microseconds=1))["saved"]["state"] == "NO_SAVED_GENERATION_AT_AS_OF"
    assert _saved(w, publication)["saved"]["state"] == "AVAILABLE"


def test_archive_partition_corruption_still_blocks_saved_generation(tmp_path):
    w, source, pin, rows = _setup(tmp_path)
    info = w.commit("SAVED_OBSERVATIONS", rows, "good")
    partition = next((w.root / "partitions" / info.dataset_id).glob("*.ndjson.gz"))
    partition.write_bytes(b"corrupted")
    result = _saved(w, after_close(D, 60))
    assert result["validity"] == "ARCHIVE_CORRUPT" and result["saved"] is None


def test_archive_import_during_new_pointer_publication_preserves_original_availability(tmp_path):
    w, source, pin, rows = _setup(tmp_path)
    new_publication = after_close(D + 1, 45)
    source.clock = lambda: new_publication
    raw_items = source.publication_evidence(pin)["items"]
    run = source.create_run(idempotency_key="concurrent-next", owner_id="fixture-owner", universe_revision_id="rev_main",
                            session_date=DAYS[D + 1], expected_listings=tuple(i["listing_id"] for i in raw_items), provider_vintages={})
    source.transition(run, "fixture-owner", "INGESTING")
    source.transition(run, "fixture-owner", "CALCULATING")
    for item in raw_items:
        source.record_member(run, "fixture-owner", item["listing_id"], "VALID", "FIXTURE")
    source.transition(run, "fixture-owner", "STAGING")
    for item in raw_items:
        source.stage_payload(run, "fixture-owner", item["listing_id"], item)
    source.stage_artifact(run, "fixture-owner", "snapshot.json", b"{}")
    source.validate(run, "fixture-owner")
    publishing, release = threading.Event(), threading.Event()
    def publication_clock():
        publishing.set()
        if not release.wait(10):
            raise RuntimeError("test publication barrier timed out")
        return new_publication
    source.clock = publication_clock
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(source.publish, run, "fixture-owner", expected_pointer_version=pin.pointer_version)
        assert publishing.wait(10)
        try:
            # A source pointer transaction is in progress, while the immutable old
            # receipt remains readable. Archive insertion must not resolve latest.
            w.commit("SAVED_OBSERVATIONS", rows, "concurrent-old-import")
        finally:
            release.set()
        new_pin = future.result(timeout=10)
    assert source.pin() == new_pin
    assert _saved(w, after_close(D, 45) - timedelta(microseconds=1))["validity"] == "UNREPRODUCIBLE"
    assert _saved(w, after_close(D, 45))["saved"]["scan_run_id"] == pin.scan_run_id
    new_rows = B.generation_records(source, new_pin, method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE")
    w.commit("SAVED_OBSERVATIONS", new_rows, "new-import")
    assert _saved(w, new_publication - timedelta(microseconds=1))["saved"]["scan_run_id"] == pin.scan_run_id
    assert _saved(w, new_publication)["saved"]["scan_run_id"] == new_pin.scan_run_id
