"""P15 regressions for the independent quantitative/temporal and rights/integrity audits. Each test names the finding it closes."""
from __future__ import annotations

import gzip
import threading
import zlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError, IntegrityError

from app.data.corporate_actions import CorporateAction
from app.data.market_contract import QualityState
from app.research import archive_builders as B
from app.research import replay as engine
from app.research.archive import DatasetSpec
from app.research.archive_contracts import ArchiveError, decompress, iso_instant
from app.research.asof import ArchiveView, build_registry, pit_universe, trading_sessions
from app.research.replay import replay, universe_at
from tests.p15_world import (D, DAYS, N, RATES, SPLIT_EX, UTC, after_close, bar, close_utc, golden_rs, ist, lid, make_world, price, standard_world, t_main)
from tests.test_archive_p15 import licensed_registry, licensed_spec, licensed_bars, small_bars, spec

U = "U_FIXTURE"


def run(w, t=None, **kw):
    return replay(w.store, as_of_utc=t or t_main(), universe_id=U, **kw)


def by(result):
    return {r["listing_id"]: r for r in result["records"]}


def later(w, days=17):
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)


# ================================================================== quantitative / temporal audit
def test_Q01_one_licensed_dataset_never_turns_a_synthetic_replay_into_a_valid_one(tmp_path):
    registry = licensed_registry()
    w = standard_world(tmp_path, calendar_basis="SYNTHETIC_EXPLICIT_HOLIDAYS", holidays=(100,))
    later(w)
    w.licensed = registry
    w.commit("FINANCIAL_VINTAGES", [B.financial_record(issuer_id="iss_aaa", concept="Revenue", period_end="2024-12-31", value=1.0, unit="INR_CR", revision_no=1, published_at=after_close(300), available_at=after_close(300), source_id="test_licensed_stand_in")], "fin")
    res = replay(w.store, as_of_utc=t_main(), universe_id=U, registry=registry, include_financials=True)
    assert res["validity"] == "SYNTHETIC_FIXTURE_ONLY" and res["empirical_use"].startswith("BLOCKED") and "SYNTHETIC_UNIVERSE_NOT_A_REAL_HISTORICAL_CONSTITUENT_LIST" in res["survivorship"]["warnings"]
    synthetic = make_world(tmp_path / "s2")
    with pytest.raises(ArchiveError) as exc:                                            # and a synthetic calendar cannot call itself the real one
        synthetic.commit("SESSIONS", B.session_records([], calendar_basis="REAL_EXCHANGE_CALENDAR", available_at=datetime(2023, 12, 1, tzinfo=UTC)) or [{
            "record_key": "x", "exchange": "NSE", "session_date": "2024-01-01", "kind": "CLOSED", "open_at_utc": None, "close_at_utc": None, "calendar_version": "v", "calendar_basis": "REAL_EXCHANGE_CALENDAR",
            "available_at": "2023-12-01T00:00:00Z"}], "cal")
    assert exc.value.code == "REAL_RECORD_IN_SYNTHETIC_DATASET"


def test_Q02_a_delisting_or_alias_end_learned_after_the_cutoff_cannot_leak_backwards(tmp_path):
    w = standard_world(tmp_path)
    view = engine.load_view(w.store, archive_as_of=w.clock.now, universe_id=U, registry=engine.RightsRegistry(()))
    before, after = after_close(344), after_close(346)                                  # EARLY's end (session 350) is announced after session 345
    assert build_registry(view, before).listings[lid("EARLY")].valid_to is None
    assert build_registry(view, after).listings[lid("EARLY")].valid_to == DAYS[350]
    assert [a.valid_to for a in build_registry(view, before).aliases if a.listing_id == lid("EARLY")] == [None]
    assert lid("EARLY") in {m["listing_id"] for m in universe_at(w.store, as_of_utc=before, universe_id=U, archive_as_of=None)["universe"]["listings"]}
    ids_after = {m["listing_id"] for m in universe_at(w.store, as_of_utc=after_close(350), universe_id=U, archive_as_of=None)["universe"]["listings"]}
    assert lid("EARLY") not in ids_after


def test_Q03_the_latest_calendar_version_decides_the_session(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    decision = DAYS[D]
    closed = B.session_records([__import__("app.data.market_calendar", fromlist=["MarketSession"]).MarketSession("NSE", decision, None, None, "CLOSED", "fixture-cal-v2")],
                               calendar_basis="SYNTHETIC_WEEKDAY_ONLY", available_at=after_close(D, 5))
    w.commit("SESSIONS", closed, "calendar-correction")
    assert run(w, after_close(D, 3))["decision_session"] == decision.isoformat()                          # the correction was not yet available
    prior = next(DAYS[k] for k in range(D - 1, 0, -1))
    assert run(w, after_close(D, 60))["decision_session"] == prior.isoformat()                            # known now: that day did not trade
    reopened = B.session_records([__import__("app.data.market_calendar", fromlist=["MarketSession"]).MarketSession("NSE", decision, close_utc(decision) - timedelta(hours=6), close_utc(decision), "REGULAR", "fixture-cal-v3")],
                                 calendar_basis="SYNTHETIC_WEEKDAY_ONLY", available_at=after_close(D, 90))
    w.commit("SESSIONS", reopened, "calendar-reopened")
    assert run(w, after_close(D, 120))["decision_session"] == decision.isoformat()                        # a later version re-opens it


def _split(revision, *, declared, effective, ex=None, correction_of=None, terms="2", at=None):
    when = at or ist(DAYS[SPLIT_EX - 1], 18, 30)
    return CorporateAction("ins_spl", "SPLIT", declared if declared != "ANNOUNCED" else when, ex or effective, effective, when, when, terms, revision, "synthetic_fixture", correction_of)


def test_Q05_a_known_correction_replaces_the_action_it_corrects(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    w.commit("CORPORATE_ACTIONS", B.action_records([_split("a1", declared="ANNOUNCED", effective=DAYS[SPLIT_EX], terms="4"),
                                                   _split("a2", declared="ANNOUNCED", effective=DAYS[SPLIT_EX], terms="2", correction_of="a1", at=ist(DAYS[SPLIT_EX - 1], 20, 0))]), "actions")
    t = after_close(SPLIT_EX + 3)
    corrected = by(run(w, t))[lid("SPL")]
    assert corrected["inputs"]["actions_applied"] == ["a2"] and corrected["factors"]["rs_raw"]["value"] == pytest.approx(golden_rs(RATES["SPL"]), rel=1e-9)     # 2-for-1, not 4 and not 8
    uncorrected = by(run(w, ist(DAYS[SPLIT_EX + 3], 12, 0) if False else after_close(SPLIT_EX + 3), archive_as_of=None))[lid("SPL")]
    assert uncorrected["inputs"]["actions_applied"] == ["a2"]
    different_day = standard_world(tmp_path / "d2")
    later(different_day)
    different_day.commit("CORPORATE_ACTIONS", B.action_records([_split("b1", declared="ANNOUNCED", effective=DAYS[SPLIT_EX + 2], ex=DAYS[SPLIT_EX + 2]),
                                                                 _split("b2", declared="ANNOUNCED", effective=DAYS[SPLIT_EX], correction_of="b1", at=ist(DAYS[SPLIT_EX - 1], 20, 0))]), "actions")
    assert by(run(different_day, after_close(SPLIT_EX + 3)))[lid("SPL")]["inputs"]["actions_applied"] == ["b2"]


@pytest.mark.parametrize("action", [lambda: _split("u1", declared=None, effective=DAYS[SPLIT_EX]), lambda: _split("u2", declared="ANNOUNCED", effective=DAYS[SPLIT_EX + 2], ex=DAYS[SPLIT_EX])])
def test_Q06_a_split_we_cannot_date_safely_is_refused_not_silently_ignored(tmp_path, action):
    w = standard_world(tmp_path)
    later(w)
    w.commit("CORPORATE_ACTIONS", B.action_records([action()]), "actions")
    rec = by(run(w, after_close(SPLIT_EX + 1)))[lid("SPL")]
    assert rec["factors"]["rs_raw"]["state"] == "MISSING_INPUT" and rec["factors"]["rs_raw"]["reason"].startswith("UNSUPPORTED_ACTION_TERMS")
    assert rec["factors"]["rs_raw"]["value"] is None and rec["ranks"]["rs_raw"] is None


def test_Q07_overlapping_assertions_exclude_the_listing_however_many_there_are():
    base = {"universe_id": "U", "revision_id": "r", "issuer_id": "i", "instrument_id": "n", "valid_from": "2024-01-01", "valid_to": None, "known_at": "2024-01-01T00:00:00Z", "identity_state": "VERIFIED", "supersedes": None}
    for count in (2, 3, 4):
        rows = [{**base, "record_key": f"k{i}", "listing_id": "l1"} for i in range(count)] + [{**base, "record_key": "solo", "listing_id": "l2"}]
        out = pit_universe(ArchiveView(records={"UNIVERSE_MEMBERSHIP": rows}), "U", datetime(2024, 2, 1, tzinfo=UTC), datetime(2024, 1, 15).date(), None)
        assert [m["listing_id"] for m in out["listings"]] == ["l2"] and {"listing_id": "l1", "reason": "DUPLICATE_STANDING_ASSERTION"} in out["excluded"]


def test_Q08_M7_a_universe_over_the_limit_is_refused_not_silently_capped(tmp_path, monkeypatch):
    w = standard_world(tmp_path)
    monkeypatch.setattr(engine, "MAX_LISTINGS", 3)
    for call in (lambda: run(w), lambda: universe_at(w.store, as_of_utc=t_main(), universe_id=U, archive_as_of=None)):
        with pytest.raises(ArchiveError) as exc:
            call()
        assert exc.value.code == "TOO_MANY_LISTINGS" and exc.value.status == 422


def test_Q09_a_membership_that_disagrees_with_the_security_master_is_excluded(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    rec = next(r for r in w.store.load_records(w.store.datasets(kind="UNIVERSE_MEMBERSHIP")[0]["dataset_id"]) if r["listing_id"] == lid("AAA"))
    w.commit("UNIVERSE_MEMBERSHIP", [{**rec, "record_key": rec["record_key"] + "|bad", "instrument_id": "ins_bbb", "supersedes": rec["record_key"], "known_at": iso_instant(after_close(D - 10))}], "bad-link", universe_id=U)
    out = universe_at(w.store, as_of_utc=t_main(), universe_id=U, archive_as_of=None)["universe"]
    assert lid("AAA") not in {m["listing_id"] for m in out["listings"]} and {"listing_id": lid("AAA"), "reason": "IDENTITY_MISMATCH"} in out["excluded"]


def test_Q10_the_outcome_horizon_counts_only_sessions_that_had_closed_by_archive_time(tmp_path):
    w = standard_world(tmp_path)
    view = engine.load_view(w.store, archive_as_of=w.clock.now, universe_id=U, registry=engine.RightsRegistry(()))
    reg = build_registry(view, w.clock.now)
    members = [{"listing_id": lid("AAA"), "instrument_id": "ins_aaa"}]
    session = DAYS[D]
    assert engine._outcome(view, reg, members, session, 2, after_close(D + 3, 5))["end_session"] == DAYS[D + 2].isoformat()
    assert engine._outcome(view, reg, members, session, 2, after_close(D + 1, 5))["state"] == "HORIZON_NOT_REACHED_IN_ARCHIVE"        # the calendar was published ahead; those sessions had not closed at archive time
    later(w)
    w.commit("CORPORATE_ACTIONS", B.action_records([CorporateAction("ins_aaa", "MERGER", ist(DAYS[D + 1], 18, 0), DAYS[D + 1], DAYS[D + 1], ist(DAYS[D + 1], 18, 0), ist(DAYS[D + 1], 18, 0), "opaque", "m1", "synthetic_fixture")]), "merger")
    items = {i["listing_id"]: i for i in run(w, outcome_horizon=3)["outcome"]["items"]}
    assert items[lid("AAA")]["state"] == "ADJUSTMENT_REFUSED"                          # not mislabelled as a missing decision close


def test_Q11_a_fact_cannot_be_available_before_it_was_published_and_cannot_show_before_publication(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    with pytest.raises(ArchiveError):
        w.commit("FINANCIAL_VINTAGES", [B.financial_record(issuer_id="iss_aaa", concept="R", period_end="2024-12-31", value=1.0, unit="INR_CR", revision_no=1, published_at=after_close(D + 4), available_at=after_close(D - 4), source_id="synthetic_fixture")], "bad")


def test_Q12_the_result_hash_ignores_later_data_but_covers_the_whole_request(tmp_path):
    w = standard_world(tmp_path)
    before = run(w)
    later(w)
    w.commit("PRICE_BARS", B.bar_records([bar(lid("REP"), D + 5, 999.0, revision="r9")]), "future-bar")             # arrives after the cutoff; changes nothing at the cutoff
    after = run(w)
    assert before["provenance"]["result_hash"] == after["provenance"]["result_hash"] and by(before) == by(after)
    assert "audit_after_cutoff" in after and "audit_excluded_after_cutoff" not in after["records"][0]
    assert run(w, outcome_horizon=5)["provenance"]["result_hash"] != run(w, outcome_horizon=20)["provenance"]["result_hash"]
    assert run(w, outcome_horizon=5)["provenance"]["manifest_hash"] != run(w, outcome_horizon=20)["provenance"]["manifest_hash"]
    assert run(w)["provenance"]["manifest_hash"] != run(w, include_financials=True)["provenance"]["manifest_hash"]


def test_Q14_negative_benchmark_closes_amount_to_a_missing_benchmark_and_undeclared_coverage_is_never_valid(tmp_path):
    registry = licensed_registry()
    w = standard_world(tmp_path, calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
    later(w)
    w.commit("BENCHMARK_BARS", B.bar_records([bar("BENCH:NIFTY_FIXTURE", D, -5.0, revision="neg", provider="TESTVENDOR", rights_id="TEST_RIGHTS", available_at=after_close(D, 40))]), "neg")
    res = replay(w.store, as_of_utc=t_main(), universe_id=U, registry=registry)
    assert by(res)[lid("AAA")]["factors"]["excess_return_63"]["state"] == "MISSING_INPUT"
    assert by(res)[lid("AAA")]["factors"]["rs_raw"]["state"] == "VALID" and res["validity"] == "PARTIAL"
    undeclared = standard_world(tmp_path / "u", calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
    # the coverage claim is a property of the dataset: commit a second universe dataset WITHOUT the declaration
    later(undeclared)
    members = undeclared.member_records()
    first = members[0]
    undeclared.commit("UNIVERSE_MEMBERSHIP", [{**first, "record_key": first["record_key"] + "|u2", "supersedes": first["record_key"], "known_at": iso_instant(after_close(10))}], "no-claim", universe_id=U)       # an identical correction, filed without the declaration
    res2 = replay(undeclared.store, as_of_utc=t_main(), universe_id=U, registry=registry)
    assert res2["validity"] == "PARTIAL" and {"kind": "UNIVERSE_MEMBERSHIP", "reason": "INACTIVE_COVERAGE_NOT_DECLARED"} in res2["gaps"]
    with pytest.raises(ArchiveError):
        run(w, t_main() + timedelta(days=3000), archive_as_of=t_main())
    with pytest.raises(ArchiveError) as exc:
        universe_at(w.store, as_of_utc=t_main() + timedelta(days=3000), universe_id=U, archive_as_of=t_main())
    assert exc.value.code == "AS_OF_AFTER_ARCHIVE_TIME"
    with pytest.raises(ArchiveError):
        w.commit("CORPORATE_ACTIONS", [{**B.action_records([_split("n1", declared="ANNOUNCED", effective=DAYS[SPLIT_EX])])[0], "terms": "NaN"}], "nan")


# ================================================================== rights / integrity / API audit
def test_H1_an_unusable_corporate_action_dataset_blocks_the_replay_instead_of_shipping_wrong_factors(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    info = w.commit("CORPORATE_ACTIONS", B.action_records([_split("a1", declared="ANNOUNCED", effective=DAYS[SPLIT_EX])]), "actions")
    assert run(w, after_close(SPLIT_EX + 3))["validity"] == "SYNTHETIC_FIXTURE_ONLY"
    part = next((w.root / "partitions" / info.dataset_id).glob("*.ndjson.gz"))
    part.write_bytes(gzip.compress(decompress(part.read_bytes()).replace(b'"terms":"2"', b'"terms":"3"')))
    res = run(w, after_close(SPLIT_EX + 3))
    assert res["validity"] == "ARCHIVE_CORRUPT" and res["records"] == [] and {"kind": "CORPORATE_ACTIONS", "reason": "ARCHIVE_CORRUPT"} in res["gaps"]


def test_M1_the_synthetic_label_is_checked_on_every_kind(tmp_path):
    w = make_world(tmp_path)
    real_rows = {
        "SECURITY_MASTER": [{"record_key": "ISSUER|x", "record_type": "ISSUER", "issuer_id": "i", "legal_name": "Real Corp", "identity_state": "VERIFIED", "source_refs": ["bloomberg_terminal_REAL"], "known_at": "2023-12-01T00:00:00Z"}],
        "FINANCIAL_VINTAGES": [B.financial_record(issuer_id="i", concept="R", period_end="2023-12-31", value=1.0, unit="INR", revision_no=1, published_at=after_close(1), available_at=after_close(1), source_id="bloomberg_terminal_REAL")],
        "SAVED_OBSERVATIONS": [{"record_key": "g", "record_type": "GENERATION", "scan_run_id": "r", "manifest_sha256": "a" * 64, "method_id": "legacy_v1", "session_date": "2024-01-02", "published_at": "2024-01-03T00:00:00Z", "item_count": 0, "rights_mode": "LICENSED_REAL"}],
    }
    for kind, rows in real_rows.items():
        with pytest.raises(ArchiveError) as exc:
            w.commit(kind, rows, "v")
        assert exc.value.code == "REAL_RECORD_IN_SYNTHETIC_DATASET", kind
    with pytest.raises(ArchiveError):
        w.store.commit_dataset(DatasetSpec(kind="PRICE_BARS", provider="SYNTHETIC", source_id="yfinance_live_scrape", vintage="v"), small_bars())


def test_M2_every_read_time_right_is_required_and_a_retention_end_is_immediate(tmp_path):
    from app.data.rights import Operation, RightsRecord, RightsRegistry
    registry = licensed_registry()
    w = standard_world(tmp_path, calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
    assert replay(w.store, as_of_utc=t_main(), universe_id=U, registry=registry)["validity"] == "VALID_PIT_REPLAY"
    for missing in (Operation.DISPLAY, Operation.RETAIN, Operation.INTERNAL_CALCULATION):
        partial = licensed_registry(operations=tuple(o for o in (Operation.RETAIN, Operation.HISTORICAL_RESEARCH, Operation.INTERNAL_CALCULATION, Operation.DISPLAY) if o != missing))
        out = replay(w.store, as_of_utc=t_main(), universe_id=U, registry=partial)
        assert out["validity"] == "RIGHTS_BLOCKED" and out["records"] == [], missing
    expired = RightsRegistry(tuple(RightsRecord(f"rt_{o.value}", "TESTVENDOR", "fixture_hist", "IN", o, "historical_archive", "A", "v1", True, datetime(2020, 1, 1, tzinfo=UTC), retention_until=datetime(2026, 1, 10, tzinfo=UTC))
                                   for o in (Operation.RETAIN, Operation.HISTORICAL_RESEARCH, Operation.INTERNAL_CALCULATION, Operation.DISPLAY)))
    assert replay(w.store, as_of_utc=t_main(), universe_id=U, registry=expired)["validity"] == "RIGHTS_BLOCKED"


def test_M3_a_licensed_dataset_cannot_carry_another_providers_records(tmp_path):
    w = make_world(tmp_path)
    foreign = B.bar_records([bar("lst_x", 1, 10.0, provider="OTHER_UNLICENSED_VENDOR", rights_id="NO_SUCH_RIGHT", source_id="test_licensed_stand_in")])
    with pytest.raises(ArchiveError) as exc:
        w.store.commit_dataset(licensed_spec(), foreign, registry=licensed_registry())
    assert exc.value.code == "RECORD_RIGHTS_MISMATCH"
    marker = B.bar_records([bar("lst_x", 1, 10.0, provider="TESTVENDOR", rights_id="SYNTHETIC_ONLY", source_id="test_licensed_stand_in")])
    with pytest.raises(ArchiveError):
        w.store.commit_dataset(licensed_spec(), marker, registry=licensed_registry())


def test_M4_a_damaged_deflate_stream_is_corruption_everywhere(tmp_path):
    w = make_world(tmp_path)
    info = w.store.commit_dataset(spec(), small_bars())
    part = next((w.root / "partitions" / info.dataset_id).glob("*.ndjson.gz"))
    good = part.read_bytes()
    part.write_bytes(good[:20] + bytes(b ^ 0xFF for b in good[20:40]) + good[40:])
    for call in (lambda: w.store.load_records(info.dataset_id), lambda: decompress(part.read_bytes())):
        with pytest.raises(ArchiveError) as exc:
            call()
        assert exc.value.code == "ARCHIVE_CORRUPT"
    assert not w.store.verify(info.dataset_id)["ok"]
    assert w.store.recover()["marked_corrupt"] == [info.dataset_id]
    with pytest.raises(ArchiveError):
        decompress(zlib.compress(b"x"))                                                       # not gzip at all


def test_M5_recovery_cannot_interleave_with_a_commit(tmp_path):
    w = make_world(tmp_path)
    outcome: dict = {}
    def interfere(point):
        if point == "after-rename":
            def other():
                outcome["recovered"] = w.store.recover()
            worker = threading.Thread(target=other)
            worker.start()
            worker.join(timeout=0.5)
            outcome["blocked_until_commit_finished"] = worker.is_alive()                     # it is waiting on the lock, not moving the new directory
            outcome["worker"] = worker
    w.store.fault = interfere
    info = w.store.commit_dataset(spec(), small_bars())
    outcome["worker"].join(timeout=10)
    assert outcome["blocked_until_commit_finished"] is True
    assert outcome["recovered"]["quarantined"] == [] and w.store.verify(info.dataset_id)["ok"] and w.store.current_status(info.dataset_id) == "COMMITTED"


def test_M6_identical_content_never_resurrects_a_rolled_back_or_corrupt_dataset(tmp_path):
    w = make_world(tmp_path)
    info = w.store.commit_dataset(spec(), small_bars())
    part = next((w.root / "partitions" / info.dataset_id).glob("*.ndjson.gz"))
    part.write_bytes(gzip.compress(b"tampered\n"))
    with pytest.raises(ArchiveError) as exc:
        w.store.commit_dataset(spec(), small_bars())
    assert exc.value.code == "EXISTING_DATASET_CORRUPT" and exc.value.status == 409
    other = make_world(tmp_path / "o")
    first = other.store.commit_dataset(spec(), small_bars())
    other.store.rollback(first.dataset_id, "bad")
    with pytest.raises(ArchiveError) as exc:
        other.store.commit_dataset(spec(), small_bars())
    assert exc.value.code == "EXISTING_DATASET_ROLLED_BACK"
    assert not other.store.commit_dataset(spec(vintage="v2"), small_bars()).deduplicated                    # a new vintage label is how it is archived again
    a = make_world(tmp_path / "c1").store.commit_dataset(spec(coverage={"includes_inactive_listings": True}), small_bars())
    b = make_world(tmp_path / "c2").store.commit_dataset(spec(coverage={"includes_inactive_listings": False}), small_bars())
    assert a.dataset_id != b.dataset_id                                                                      # a coverage claim is part of the identity


def test_M8_oversized_records_and_partitions_are_refused_at_write(tmp_path, monkeypatch):
    import app.research.archive as archive_module
    w = make_world(tmp_path)
    huge = dict(small_bars(1)[0], adjustment_vintage="x" * 1_100_000)
    with pytest.raises(ArchiveError) as exc:
        w.store.commit_dataset(spec(vintage="big"), [huge])
    assert exc.value.code == "RECORD_TOO_LARGE"
    monkeypatch.setattr(archive_module, "MAX_PARTITION_BYTES", 500)
    with pytest.raises(ArchiveError) as exc:
        w.store.commit_dataset(spec(vintage="part"), small_bars(5))
    assert exc.value.code == "PARTITION_TOO_LARGE"


def test_M9_the_public_directory_denylist_ignores_case(tmp_path, monkeypatch):
    from app.research.archive import configured_archive
    for index, name in enumerate(("Public", "PUBLIC", "static", "Static")):
        path = tmp_path / f"w{index}" / name
        path.mkdir(parents=True)
        monkeypatch.setenv("TR_REPLAY_FIXTURE_MODE", "1")
        monkeypatch.setenv("TR_ARCHIVE_DB_PATH", str(path / "a.sqlite"))
        monkeypatch.setenv("TR_ARCHIVE_ROOT", str(path / "root"))
        with pytest.raises(ArchiveError) as exc:
            configured_archive()
        assert exc.value.code == "ARCHIVE_UNCONFIGURED", name


def test_L1_year_overflow_instants_are_a_typed_error(tmp_path):
    w = standard_world(tmp_path)
    from datetime import timedelta as td, timezone as tz
    huge = datetime(9999, 12, 31, 23, 59, 59, tzinfo=tz(td(hours=-5)))
    with pytest.raises(ArchiveError) as exc:
        run(w, huge)
    assert exc.value.code in ("INVALID_INSTANT", "AS_OF_AFTER_ARCHIVE_TIME")


def test_L2_blocked_datasets_reveal_no_coverage_counts_or_hashes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    import app.research.archive as archive_module
    registry = licensed_registry()
    w = standard_world(tmp_path, calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
    monkeypatch.setenv("TR_REPLAY_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_ARCHIVE_DB_PATH", str(tmp_path / "archive.sqlite"))
    monkeypatch.setenv("TR_ARCHIVE_ROOT", str(w.root))
    original = archive_module.ArchiveStore.__init__
    monkeypatch.setattr(archive_module.ArchiveStore, "__init__", lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: w.clock.now), fault))
    client = ops_client(app, tmp_path, monkeypatch)
    monkeypatch.setattr(engine, "registry_provider", lambda: registry)
    allowed = client.get("/api/v2/replay/capabilities").json()
    assert allowed["coverage"]["sessions"]["count"] == N and all("content_hash" in d for d in allowed["datasets"])
    monkeypatch.setattr(engine, "registry_provider", lambda: engine.RightsRegistry(()))
    blocked = client.get("/api/v2/replay/capabilities").json()
    assert blocked["coverage"] == {"sessions": None, "universes": []} and all(set(d) == {"dataset_id", "kind", "rights_mode", "status"} and d["status"] == "RIGHTS_BLOCKED" for d in blocked["datasets"])
    assert all(set(d) == {"dataset_id", "kind", "rights_mode", "status"} for d in client.get("/api/v2/replay/datasets").json()["datasets"])
    assert client.get(f"/api/v2/replay/datasets/{allowed['datasets'][0]['dataset_id']}/verify").status_code == 403


def test_L3_a_forged_status_event_cannot_resurrect_a_dataset(tmp_path):
    w = make_world(tmp_path)
    info = w.store.commit_dataset(spec(), small_bars())
    w.store.rollback(info.dataset_id, "bad")
    for status in ("COMMITTED",):
        with pytest.raises((DatabaseError, IntegrityError)):
            with w.store.engine.begin() as conn:
                conn.execute(text("INSERT INTO tr_archive_status (dataset_id, status, at, reason) VALUES (:d, :s, '2099', 'forged')"), {"d": info.dataset_id, "s": status})
    with pytest.raises((DatabaseError, IntegrityError)):
        with w.store.engine.begin() as conn:
            conn.execute(text("INSERT INTO tr_archive_status (dataset_id, status, at, reason) VALUES ('ds_unknown', 'ROLLED_BACK', '2099', 'orphan')"))
    assert w.store.current_status(info.dataset_id) == "ROLLED_BACK"


def test_L4_extra_files_in_a_dataset_directory_fail_verification(tmp_path):
    w = make_world(tmp_path)
    info = w.store.commit_dataset(spec(), small_bars())
    (w.root / "partitions" / info.dataset_id / "smuggled.txt").write_text("x")
    report = w.store.verify(info.dataset_id)
    assert not report["ok"] and "UNEXPECTED_FILES_IN_DATASET_DIRECTORY" in report["problems"]


def test_L6_a_saved_screen_with_recomputed_factors_is_refused(tmp_path):
    w = standard_world(tmp_path)
    with pytest.raises(ArchiveError) as exc:
        run(w, screen={"version": "P08_AST_V1", "root": {"kind": "predicate", "field": "composite_score", "op": "gte", "value": 1}})
    assert exc.value.code == "SCREEN_REQUIRES_A_SAVED_METHOD"


# ================================================================== delta audits (security re-verification and the adversarial pass)
def test_MA_a_licensed_dataset_cannot_carry_any_synthetic_marker(tmp_path):
    w = make_world(tmp_path)
    for rec in (dict(licensed_bars(1)[0], source_id="synthetic_fixture"), dict(licensed_bars(1)[0], rights_mode="SYNTHETIC_ONLY")):
        with pytest.raises(ArchiveError) as exc:
            w.store.commit_dataset(licensed_spec(), [rec], registry=licensed_registry())
        assert exc.value.code == "SYNTHETIC_RECORD_IN_LICENSED_DATASET"
    master = [{"record_key": "ISSUER|x", "record_type": "ISSUER", "issuer_id": "i", "legal_name": "X", "identity_state": "VERIFIED", "source_refs": ["synthetic_fixture"], "known_at": "2023-12-01T00:00:00Z"}]
    with pytest.raises(ArchiveError):
        w.store.commit_dataset(DatasetSpec(kind="SECURITY_MASTER", provider="TESTVENDOR", source_id="test_licensed_stand_in", vintage="m", rights_mode="LICENSED", rights_dataset="fixture_hist"), master, registry=licensed_registry())


def test_MB_a_rolled_back_input_dataset_blocks_the_replay_instead_of_silently_dropping_a_split(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    info = w.commit("CORPORATE_ACTIONS", B.action_records([_split("a1", declared="ANNOUNCED", effective=DAYS[SPLIT_EX])]), "actions")
    assert run(w, after_close(SPLIT_EX + 3))["validity"] == "SYNTHETIC_FIXTURE_ONLY"
    w.store.rollback(info.dataset_id, "bad vintage")
    res = run(w, after_close(SPLIT_EX + 3))
    assert res["validity"] == "UNREPRODUCIBLE" and {"kind": "CORPORATE_ACTIONS", "reason": "WITHDRAWN_DATASET"} in res["gaps"] and res["records"] == []
    sup = standard_world(tmp_path / "sup")
    later(sup)
    extra = sup.commit("PRICE_BARS", B.bar_records([bar(lid("AAA"), 5, 77.0, revision="r5")]), "supplement")
    sup.store.rollback(extra.dataset_id, "x")
    assert {"kind": "PRICE_BARS", "reason": "WITHDRAWN_DATASET"} in run(sup)["gaps"]


def test_MC_a_revocation_during_the_request_is_decided_with_a_fresh_registry_and_leaks_nothing(tmp_path, monkeypatch):
    registry = licensed_registry()
    w = standard_world(tmp_path, calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
    calls = {"n": 0}
    def provider():
        calls["n"] += 1
        return registry if calls["n"] == 1 else licensed_registry(revoked=True)                  # the right stands at load time and is revoked before release
    monkeypatch.setattr(engine, "registry_provider", provider)
    out = replay(w.store, as_of_utc=t_main(), universe_id=U)
    assert out["validity"] == "RIGHTS_BLOCKED" and out["records"] == [] and out["universe"] is None
    assert "clocks" not in out and "calendar" not in out and "decision_session" not in out
    assert out["provenance"]["datasets"] == [] and all(set(w_) == {"kind", "reason"} for w_ in out["coverage"]["withheld"]) and out["coverage"]["datasets"] == {}
    calls["n"] = 0
    uni = universe_at(w.store, as_of_utc=t_main(), universe_id=U, archive_as_of=None)
    assert uni["validity"] == "RIGHTS_BLOCKED" and uni["universe"] is None


def test_LE_LF_LG_a_future_archive_time_a_string_coverage_claim_and_unserialisable_coverage(tmp_path):
    w = standard_world(tmp_path)
    with pytest.raises(ArchiveError) as exc:
        replay(w.store, as_of_utc=t_main(), universe_id=U, archive_as_of=w.clock.now + timedelta(days=400))
    assert exc.value.code == "ARCHIVE_AS_OF_IN_THE_FUTURE"
    sloppy = make_world(tmp_path / "x")
    sloppy.build_master()
    sloppy.commit_calendar()
    sloppy.commit("SECURITY_MASTER", sloppy.master_records(), "m")
    sloppy.commit("UNIVERSE_MEMBERSHIP", sloppy.member_records(), "u", universe_id=U, coverage={"includes_inactive_listings": "no"})
    sloppy.commit("PRICE_BARS", B.bar_records(sloppy.series_bars("AAA")), "b")
    res = replay(sloppy.store, as_of_utc=t_main(), universe_id=U)
    assert "INACTIVE_AND_DELISTED_COVERAGE_NOT_DECLARED" in res["survivorship"]["warnings"]               # the string "no" is not a declaration
    with pytest.raises(ArchiveError) as exc:
        sloppy.commit("UNIVERSE_MEMBERSHIP", sloppy.member_records()[:1], "bad-cov", universe_id=U, coverage={"x": object()})
    assert exc.value.code == "INVALID_COVERAGE" and not list((sloppy.root / "partitions").glob("*.tmp"))


def test_LH_upgrade_refuses_to_bless_an_inconsistent_history_and_files_are_private(tmp_path):
    import stat
    w = make_world(tmp_path)
    info = w.store.commit_dataset(spec(), small_bars())
    assert stat.S_IMODE((w.root).stat().st_mode) == 0o700 and stat.S_IMODE((w.root / ".lock").stat().st_mode) == 0o600
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in (w.root / "partitions" / info.dataset_id).iterdir())
    with w.store.engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER tr_p15_status_first_commit")
        conn.execute(text("INSERT INTO tr_archive_status (dataset_id, status, at, reason) VALUES (:d, 'COMMITTED', 'x', 'dup')"), {"d": info.dataset_id})
    with pytest.raises(ArchiveError) as exc:
        w.store.upgrade()
    assert exc.value.code == "ARCHIVE_HISTORY_INCONSISTENT"


def test_OP01_a_benchmark_backfilled_after_the_cutoff_cannot_change_an_input(tmp_path):
    w = standard_world(tmp_path)
    before = run(w)
    later(w)
    w.commit("BENCHMARK_BARS", B.bar_records([bar("BENCH:AAA_LATER", k, price(0.0003, k), available_at=after_close(D + 20)) for k in range(D - 5, D + 1)]), "later-benchmark")
    after = run(w)
    assert after["benchmark"]["benchmark_id"] == "BENCH:NIFTY_FIXTURE" and by(before) == by(after) and before["provenance"]["result_hash"] == after["provenance"]["result_hash"]
    assert before["provenance"]["manifest_hash"] != after["provenance"]["manifest_hash"]                      # the dataset set differs, the result does not


def test_OP02_a_saved_generation_must_match_its_own_header(tmp_path):
    from tests.p15_world import publish_generation
    w = standard_world(tmp_path / "w")
    store, pins = publish_generation(tmp_path, w, [(D, after_close(D, 45))])
    later(w)
    records = B.generation_records(store, pins[0], method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE")
    w.commit("SAVED_OBSERVATIONS", records, "gen")
    assert run(w, method_id="legacy_v1")["saved"]["state"] == "AVAILABLE"
    extra = [dict(r) for r in records[1:2]]
    forged = [{**extra[0], "record_key": extra[0]["record_key"] + "|forged", "listing_id": "lst_forged", "payload": {**extra[0]["payload"], "listing_id": "lst_forged"}}]
    with pytest.raises(ArchiveError) as exc:
        w.commit("SAVED_OBSERVATIONS", forged, "forgery")                                                    # observations of an existing run without their own header
    assert exc.value.code == "GENERATION_INCOMPLETE"
    empty = [{**records[0], "record_key": "GEN|empty", "scan_run_id": "empty-run", "item_count": 0}]
    with pytest.raises(ArchiveError):
        w.commit("SAVED_OBSERVATIONS", empty, "empty")
    tampered = [records[0]] + [dict(r, payload={**r["payload"], "composite_score": 999}) for r in records[1:]]
    with pytest.raises(ArchiveError):
        make_world(tmp_path / "t").commit("SAVED_OBSERVATIONS", tampered, "tampered")


def test_OP04_an_action_effective_after_the_last_bar_used_changes_no_input(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    w.commit("CORPORATE_ACTIONS", B.action_records([_split("e1", declared="ANNOUNCED", effective=DAYS[SPLIT_EX])]), "actions")
    evening, morning = ist(DAYS[SPLIT_EX - 1], 19, 30), ist(DAYS[SPLIT_EX], 9, 0)
    a, b = by(run(w, evening))[lid("SPL")], by(run(w, morning))[lid("SPL")]
    assert a["factors"] == b["factors"] and a["inputs"] == b["inputs"]                                       # same decision session, same information, same inputs byte for byte
    assert a["inputs"]["actions_applied"] == [] and a["inputs"]["actions_known_not_yet_effective"] == ["e1"]


def test_OP08_the_builder_refuses_to_backdate_an_end_date(tmp_path):
    w = make_world(tmp_path)
    w.build_master()
    from app.data.identity import Listing, MarketStatus
    reg = w.reg
    reg.listings[lid("DEL")] = Listing(lid("DEL"), "ins_del", "NSE", "EQ", MarketStatus.DELISTED, DAYS[0], DAYS[390], (), None)       # an end date with no stated knowledge instant
    with pytest.raises(ValueError):
        B.master_records(reg, default_known_at=datetime(2023, 12, 1, tzinfo=UTC))


# ================================================================== quantitative delta (N1-N12)
from app.data.market_calendar import MarketSession  # noqa: E402


def _licensed(tmp_path, **kw):
    registry = licensed_registry()
    return registry, standard_world(tmp_path, calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry, **kw)


def test_N1_a_universe_not_yet_known_stays_unreproducible_even_for_licensed_data(tmp_path):
    registry = licensed_registry()
    w = make_world(tmp_path, licensed=registry)
    w.build_master()
    w.commit_calendar("REAL_EXCHANGE_CALENDAR")
    w.commit("SECURITY_MASTER", w.master_records(), "m")
    w.commit("UNIVERSE_MEMBERSHIP", [{**r, "known_at": iso_instant(after_close(50))} for r in w.member_records()], "u-late", universe_id=U, coverage={"includes_inactive_listings": True})   # known only from session 50
    w.commit("PRICE_BARS", B.bar_records(w.series_bars("AAA")), "b")
    res = replay(w.store, as_of_utc=after_close(3), universe_id=U, registry=registry)
    assert res["validity"] == "UNREPRODUCIBLE" and res["records"] == [] and {"kind": "UNIVERSE_MEMBERSHIP", "reason": "UNIVERSE_NOT_KNOWN_AT_AS_OF"} in res["gaps"]


def test_N2_a_missing_or_late_calendar_tail_is_seen(tmp_path):
    w = standard_world(tmp_path)
    assert run(w)["validity"] == "SYNTHETIC_FIXTURE_ONLY"
    short = make_world(tmp_path / "short")
    short.build_master()
    from tests.p15_world import sessions as all_sessions
    recs = B.session_records([s for s in all_sessions() if s.session_date <= DAYS[D - 4]], calendar_basis="SYNTHETIC_WEEKDAY_ONLY", available_at=datetime(2023, 12, 1, tzinfo=UTC))
    short.commit("SESSIONS", recs, "cal-short")
    short.commit("SECURITY_MASTER", short.master_records(), "m")
    short.commit("UNIVERSE_MEMBERSHIP", short.member_records(), "u", universe_id=U)
    short.commit("PRICE_BARS", B.bar_records(short.series_bars("AAA")), "b")
    res = run(short)
    assert res["validity"] == "UNREPRODUCIBLE" and res["gaps"] == [{"kind": "SESSIONS", "reason": "CALENDAR_HAS_UNRECORDED_WEEKDAYS"}] and res["records"] == []       # not silently run on an older session
    late = standard_world(tmp_path / "late")
    later(late)
    late.commit("SESSIONS", B.session_records([MarketSession("NSE", DAYS[D], close_utc(DAYS[D]) - timedelta(hours=6), close_utc(DAYS[D]), "REGULAR", "fixture-cal-v9")], calendar_basis="SYNTHETIC_WEEKDAY_ONLY",
                                              available_at=after_close(D, 600)), "cal-late")
    assert run(late, after_close(D, 60))["validity"] == "SYNTHETIC_FIXTURE_ONLY"                                         # an older version of that day is there and decides


def test_N3_excluded_or_empty_universes_are_never_a_clean_replay(tmp_path):
    registry, w = _licensed(tmp_path)
    later(w)
    rec = next(r for r in w.store.load_records(w.store.datasets(kind="UNIVERSE_MEMBERSHIP")[0]["dataset_id"]) if r["listing_id"] == lid("AAA"))
    w.commit("UNIVERSE_MEMBERSHIP", [{**rec, "record_key": rec["record_key"] + "|bad", "instrument_id": "ins_bbb", "supersedes": rec["record_key"], "known_at": iso_instant(after_close(D - 10))}], "bad-link", universe_id=U, coverage={"includes_inactive_listings": True})
    res = replay(w.store, as_of_utc=t_main(), universe_id=U, registry=registry)
    assert res["validity"] == "PARTIAL" and any(g["reason"].startswith("MEMBERS_EXCLUDED:IDENTITY_MISMATCH") for g in res["gaps"])
    empty = replay(standard_world(tmp_path / "e").store, as_of_utc=after_close(2), universe_id=U)
    assert empty["validity"] == "PARTIAL" and {"kind": "FACTORS", "reason": "NO_RANKABLE_LISTINGS"} in empty["gaps"]          # nothing could be computed that early


def test_N4_an_outcome_window_with_an_unrecorded_weekday_is_not_counted_across(tmp_path):
    w = standard_world(tmp_path)
    view = engine.load_view(w.store, archive_as_of=w.clock.now, universe_id=U, registry=engine.RightsRegistry(()))
    del_k = D + 3
    view.records["SESSIONS"] = [r for r in view.records["SESSIONS"] if r["session_date"] != DAYS[del_k].isoformat()]
    out = engine._outcome(view, build_registry(view, w.clock.now), [{"listing_id": lid("AAA"), "instrument_id": "ins_aaa"}], DAYS[D], 5, w.clock.now)
    assert out["state"] == "CALENDAR_HAS_UNRECORDED_WEEKDAYS" and out["items"] == []


def test_N5_a_listing_older_than_the_archive_has_unknown_not_short_history(tmp_path):
    w = make_world(tmp_path)
    w.build_master()
    from tests.p15_world import sessions as all_sessions
    w.commit("SESSIONS", B.session_records([s for s in all_sessions() if s.session_date >= DAYS[200]], calendar_basis="SYNTHETIC_WEEKDAY_ONLY", available_at=datetime(2023, 12, 1, tzinfo=UTC)), "cal-late-start")
    w.commit("SECURITY_MASTER", w.master_records(), "m")
    w.commit("UNIVERSE_MEMBERSHIP", w.member_records(), "u", universe_id=U)
    w.commit("PRICE_BARS", B.bar_records(w.series_bars("AAA") + w.series_bars("BBB")), "b")
    res = run(w)
    f = by(res)[lid("AAA")]["factors"]["rs_raw"]
    assert f["state"] == "MISSING_INPUT" and f["reason"] == "ARCHIVED_CALENDAR_STARTS_AFTER_LISTING" and res["validity"] == "PARTIAL"


def test_N6_a_synthetic_saved_generation_cannot_be_relabelled_as_licensed(tmp_path):
    from tests.p15_world import publish_generation
    registry, w = _licensed(tmp_path / "lic")
    store, pins = publish_generation(tmp_path, w, [(D, after_close(D, 45))])
    later(w)
    records = B.generation_records(store, pins[0], method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE")
    from app.research.archive_contracts import digest_json
    for r in records:
        if r["record_type"] == "OBSERVATION":
            r["payload"] = {**r["payload"], "rights_mode": "LICENSED"}
    records[0] = {**records[0], "rights_mode": "LICENSED", "items_digest": digest_json(sorted((r["payload"] for r in records[1:]), key=lambda x: x["listing_id"]))}
    with pytest.raises(ArchiveError) as exc:
        w.commit("SAVED_OBSERVATIONS", records, "gen")
    assert exc.value.code == "GENERATION_PROVENANCE_MISMATCH"


def test_N7_N8_malformed_bars_and_extreme_terms_fail_at_write_and_foreign_quotes_are_quarantined(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    good = B.bar_records([bar(lid("AAA"), 5, 10.0, revision="x")])[0]
    for bad in (dict(good, first_seen_at="2030-01-01T00:00:00Z"), dict(good, quality_reasons=["oops"]), dict(good, close="12")):
        with pytest.raises(ArchiveError):
            w.commit("PRICE_BARS", [dict(bad, record_key=bad["record_key"] + "|b")], "bad-bar")
    with pytest.raises(ArchiveError):
        w.commit("CORPORATE_ACTIONS", [{**B.action_records([_split("t1", declared="ANNOUNCED", effective=DAYS[SPLIT_EX])])[0], "terms": "1e-30"}], "tiny")
    usd = B.bar_records([bar(lid("AAA"), D, 5000.0, revision="r9", available_at=after_close(D, 50))])
    usd = [dict(usd[0], currency="USD", exchange="BSE")]
    w.commit("PRICE_BARS", usd, "foreign-quote")
    rec = by(run(w))[lid("AAA")]
    assert rec["factors"]["rs_raw"]["state"] == "STALE" and rec["inputs"]["bar_reasons"][DAYS[D].isoformat()] == "CURRENCY_OR_EXCHANGE_MISMATCH"


def test_N10_session_records_must_be_coherent(tmp_path):
    w = make_world(tmp_path)
    base = B.session_records([MarketSession("NSE", DAYS[5], close_utc(DAYS[5]) - timedelta(hours=6), close_utc(DAYS[5]), "REGULAR", "v")], calendar_basis="SYNTHETIC_WEEKDAY_ONLY", available_at=datetime(2023, 12, 1, tzinfo=UTC))[0]
    for bad in (dict(base, close_at_utc=None), dict(base, close_at_utc=iso_instant(close_utc(DAYS[35]))), dict(base, open_at_utc=base["close_at_utc"]), dict(base, kind="CLOSED")):
        with pytest.raises(ArchiveError):
            w.commit("SESSIONS", [bad], "bad-cal" + str(id(bad)))


def test_N11_equal_availability_revisions_are_ambiguous_not_ordered_by_name(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    same = after_close(D, 30)
    w.commit("PRICE_BARS", B.bar_records([bar(lid("AAA"), D, 101.0, revision="r2", available_at=same), bar(lid("AAA"), D, 202.0, revision="r10", available_at=same)]), "tie")
    rec = by(run(w))[lid("AAA")]
    assert rec["inputs"]["bar_reasons"][DAYS[D].isoformat()] == "AMBIGUOUS_REVISIONS" and rec["factors"]["rs_raw"]["state"] == "STALE"


def test_N12_validity_never_hides_a_synthetic_origin_and_source_refs_are_typed(tmp_path):
    w = make_world(tmp_path)
    with pytest.raises(ArchiveError):
        w.commit("SECURITY_MASTER", [{"record_key": "ISSUER|x", "record_type": "ISSUER", "issuer_id": "i", "legal_name": "X", "identity_state": "VERIFIED", "source_refs": 5, "known_at": "2023-12-01T00:00:00Z"}], "m")
    with pytest.raises(ArchiveError):
        w.commit("FINANCIAL_VINTAGES", [B.financial_record(issuer_id="i", concept="R", period_end="2030-12-31", value=1.0, unit="INR", revision_no=1, published_at=after_close(1), available_at=after_close(1), source_id="synthetic_fixture")], "future-period")
    partial = run(standard_world(tmp_path / "p"), after_close(300) if False else t_main())
    assert partial["empirical_use"].startswith("BLOCKED")


# ================================================================== final security delta (N-1 .. N-6)
def test_N1s_the_early_exit_also_takes_the_final_rights_decision(tmp_path, monkeypatch):
    registry = licensed_registry()
    w = standard_world(tmp_path, calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
    calls = {"n": 0}
    def provider():
        calls["n"] += 1
        return registry if calls["n"] == 1 else licensed_registry(revoked=True)
    monkeypatch.setattr(engine, "registry_provider", provider)
    out = replay(w.store, as_of_utc=after_close(3), universe_id=U)                                       # an unreproducible moment: it exits early
    assert out["validity"] == "RIGHTS_BLOCKED" and "calendar" not in out and out["provenance"]["datasets"] == [] and out["coverage"]["datasets"] == {}


def test_N2s_any_withdrawn_dataset_of_a_used_kind_is_a_gap(tmp_path):
    from tests.p15_world import publish_generation
    w = standard_world(tmp_path / "w")
    store, pins = publish_generation(tmp_path, w, [(D, after_close(D, 45)), (D + 3, after_close(D + 3, 45))])
    later(w)
    infos = [w.commit("SAVED_OBSERVATIONS", B.generation_records(store, p, method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE"), f"g{i}") for i, p in enumerate(pins)]
    assert run(w, after_close(D + 4), method_id="legacy_v1")["saved"]["scan_run_id"] == pins[1].scan_run_id
    w.store.rollback(infos[1].dataset_id, "bad generation")
    res = run(w, after_close(D + 4), method_id="legacy_v1")
    assert res["validity"] == "UNREPRODUCIBLE" and {"kind": "SAVED_OBSERVATIONS", "reason": "WITHDRAWN_DATASET"} in res["gaps"]       # the older generation is not silently served instead


def test_N3s_equal_availability_ties_are_ambiguous_for_sessions_identity_and_financials(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    when = datetime(2023, 12, 1, tzinfo=UTC)
    day = MarketSession("NSE", DAYS[D], close_utc(DAYS[D]) - timedelta(hours=6), close_utc(DAYS[D]), "REGULAR", "fixture-cal-v9")
    closed = MarketSession("NSE", DAYS[D], None, None, "CLOSED", "fixture-cal-v10")
    w.commit("SESSIONS", B.session_records([day, closed], calendar_basis="SYNTHETIC_WEEKDAY_ONLY", available_at=after_close(D - 3)), "cal-tie")
    res = run(w)
    assert res["validity"] == "UNREPRODUCIBLE" and res["gaps"] == [{"kind": "SESSIONS", "reason": "CALENDAR_HAS_UNRECORDED_WEEKDAYS"}]       # a tie leaves the day unrecorded
    fin = standard_world(tmp_path / "f")
    later(fin)
    fin.commit("FINANCIAL_VINTAGES", [B.financial_record(issuer_id="iss_aaa", concept="Revenue", period_end="2024-12-31", value=v, unit="INR_CR", revision_no=1, published_at=after_close(300), available_at=after_close(300), source_id="synthetic_fixture") | {"record_key": f"k{v}"} for v in (1.0, 2.0)], "fin-tie")
    assert [i for i in run(fin, include_financials=True)["financials"]["issuers"] if i["issuer_id"] == "iss_aaa"] == []


def test_N4s_N5s_joins_types_and_hostile_values_fail_at_write_with_a_typed_error(tmp_path):
    w = make_world(tmp_path)
    good = small_bars(1)[0]
    bad_bars = [dict(good, listing_id=["a"]), dict(good, close=10 ** 400), dict(good, high=1.0, low=2.0, open=1.5, close=1.5), dict(good, volume=-5.0), dict(good, close=1e16, open=1e16, high=1e16, low=1e16),
                dict(good, available_at="9999-12-31T23:59:59-01:00")]
    for index, bad in enumerate(bad_bars):
        with pytest.raises(ArchiveError):
            w.store.commit_dataset(spec(vintage=f"hostile{index}"), [bad])
    for kind, rec in (("FINANCIAL_VINTAGES", {**B.financial_record(issuer_id="i", concept="R", period_end="2023-12-31", value=1.0, unit="INR", revision_no=1, published_at=after_close(1), available_at=after_close(1), source_id="synthetic_fixture"), "revision_no": "3"}),
                      ("SECURITY_MASTER", {"record_key": "x", "record_type": ["ISSUER"], "known_at": "2023-12-01T00:00:00Z"})):
        with pytest.raises(ArchiveError):
            w.commit(kind, [rec], "typed")
    with pytest.raises(ArchiveError):
        w.store.commit_dataset(DatasetSpec(kind="PRICE_BARS", provider="SYNTHETIC", source_id="synthetic_fixture", vintage="bad\ud800"), small_bars(1))
    assert not list((w.root / "partitions").iterdir())                                                    # nothing was written for any of them


def test_N6s_synthetic_markers_are_caught_in_any_case_and_the_screen_must_be_plain_json(tmp_path):
    w = make_world(tmp_path)
    for marker in ("Synthetic_Fixture", "SYNTHETIC_ONLY", "ｓｙｎｔｈｅｔｉｃ_x"):
        with pytest.raises(ArchiveError) as exc:
            w.store.commit_dataset(licensed_spec(), [dict(licensed_bars(1)[0], source_id=marker)], registry=licensed_registry())
        assert exc.value.code in ("SYNTHETIC_RECORD_IN_LICENSED_DATASET", "INVALID_RECORD"), marker                 # non-ASCII look-alikes are refused outright
    import stat
    assert stat.S_IMODE((tmp_path / "archive.sqlite").stat().st_mode) == 0o600
    with pytest.raises(ArchiveError) as exc:
        run(standard_world(tmp_path / "s"), method_id="legacy_v1", screen={"x": float("nan")})
    assert exc.value.code == "INVALID_SCREEN" and exc.value.status == 422


# ================================================================== final quant delta (F1 .. F6)
@pytest.mark.parametrize("action_type", ["SPLIT", "RIGHTS", "MERGER", "BONUS"])
def test_F1_every_action_type_effective_after_the_last_bar_leaves_the_inputs_unchanged_across_the_day(tmp_path, action_type):
    w = standard_world(tmp_path)
    later(w)
    when = ist(DAYS[D - 3], 18, 30)
    w.commit("CORPORATE_ACTIONS", B.action_records([CorporateAction("ins_aaa", action_type, when, DAYS[D + 1], DAYS[D + 1], when, when, "2" if action_type in ("SPLIT", "BONUS") else "opaque", "x1", "synthetic_fixture")]), "act")
    evening, morning = ist(DAYS[D], 19, 30), ist(DAYS[D + 1], 9, 0)
    a, b = by(run(w, evening))[lid("AAA")], by(run(w, morning))[lid("AAA")]
    assert a["factors"] == b["factors"] and a["inputs"] == b["inputs"], action_type


def test_F4_an_old_tie_does_not_hide_a_later_clean_revision_and_a_live_tie_is_reported(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    rec = lambda n, v, k: B.financial_record(issuer_id="iss_aaa", concept="Revenue", period_end="2024-03-31", value=v, unit="INR_CR", revision_no=n, published_at=after_close(k), available_at=after_close(k), source_id="synthetic_fixture") | {"record_key": f"r{n}-{v}"}
    w.commit("FINANCIAL_VINTAGES", [rec(3, 1.0, 250), rec(3, 2.0, 250), rec(4, 5.0, 300)], "fin")
    facts = lambda t: run(w, t, include_financials=True)["financials"]
    clean = [f for i in facts(t_main())["issuers"] if i["issuer_id"] == "iss_aaa" for f in i["facts"]]
    assert [(f["revision_no"], f["value"]) for f in clean] == [(4, 5.0)]
    tied = facts(after_close(260))
    assert tied["state"] == "AMBIGUOUS_FACTS" and tied["ambiguous"][0]["facts"][0]["reason"] == "AMBIGUOUS_FACT"


def test_F5_a_newer_clean_security_master_revision_supersedes_an_older_tie(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    listing = next(r for r in w.store.load_records(w.store.datasets(kind="SECURITY_MASTER")[0]["dataset_id"]) if r["record_type"] == "LISTING" and r["listing_id"] == lid("AAA"))
    old = iso_instant(after_close(40))
    new = iso_instant(after_close(60))
    w.commit("SECURITY_MASTER", [{**listing, "known_at": old, "record_key": "L|a|1", "series": "EQ"}, {**listing, "known_at": old, "record_key": "L|a|2", "series": "BE"}, {**listing, "known_at": new, "record_key": "L|a|3"}], "tie-then-clean")
    assert run(w)["validity"] == "SYNTHETIC_FIXTURE_ONLY"                                                  # the newest word decides
    assert run(w, after_close(50))["gaps"] == [{"kind": "SECURITY_MASTER", "reason": "IDENTITY_CONFLICT"}]    # between the tie and the clean revision the conflict is real


def test_F2_missing_factor_inputs_are_a_named_gap(tmp_path):
    solo = make_world(tmp_path)
    solo.build_master()
    solo.commit_calendar()
    solo.commit("SECURITY_MASTER", solo.master_records(), "m")
    solo.commit("UNIVERSE_MEMBERSHIP", solo.member_records(), "u", universe_id=U)
    solo.commit("PRICE_BARS", B.bar_records(solo.series_bars("AAA") + solo.series_bars("BBB")), "b")                     # no benchmark dataset
    res = run(solo)
    assert res["validity"] == "PARTIAL" and any(g["kind"] == "FACTORS" and g["reason"].startswith("FACTOR_INPUTS_MISSING:") for g in res["gaps"])


def test_F3_the_default_benchmark_is_the_best_covering_series_known_at_the_cutoff(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    w.commit("BENCHMARK_BARS", B.bar_records([bar("A_OLD", 200, 50.0, revision="o1")]), "stale-benchmark")             # sorts first alphabetically, covers one session
    res = run(w)
    assert res["benchmark"]["benchmark_id"] == "BENCH:NIFTY_FIXTURE" and by(res)[lid("AAA")]["factors"]["excess_return_63"]["state"] == "VALID"


def test_F6_type_confused_master_and_action_fields_fail_at_write(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    listing = next(r for r in w.store.load_records(w.store.datasets(kind="SECURITY_MASTER")[0]["dataset_id"]) if r["record_type"] == "LISTING")
    for bad in ({**listing, "series": 5, "record_key": "x1"}, {**listing, "market_status": None, "record_key": "x2"}):
        with pytest.raises(ArchiveError):
            w.commit("SECURITY_MASTER", [bad], "bad-master")
    action = B.action_records([_split("z1", declared="ANNOUNCED", effective=DAYS[SPLIT_EX])])[0]
    with pytest.raises(ArchiveError):
        w.commit("CORPORATE_ACTIONS", [{**action, "revision_id": ""}], "bad-action")


# ================================================================== narrow final security check
def test_S1_a_rollback_with_a_live_successor_is_a_correction_not_a_loss(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    bad = w.commit("PRICE_BARS", B.bar_records([bar(lid("AAA"), 5, 77.0, revision="bad1")]), "supplement-v1")
    w.store.rollback(bad.dataset_id, "wrong")
    assert {"kind": "PRICE_BARS", "reason": "WITHDRAWN_DATASET"} in run(w)["gaps"]                       # no successor: still a gap
    spec_ok = DatasetSpec(kind="PRICE_BARS", provider="SYNTHETIC", source_id="synthetic_fixture", vintage="supplement-v2", supersedes=bad.dataset_id)
    w.store.commit_dataset(spec_ok, B.bar_records([bar(lid("AAA"), 5, price(RATES["AAA"], 5), revision="fixed1")]))
    assert run(w)["validity"] == "SYNTHETIC_FIXTURE_ONLY"                                              # corrected: the replay is whole again
    with pytest.raises(ArchiveError) as exc:
        w.store.commit_dataset(DatasetSpec(kind="SESSIONS", provider="SYNTHETIC", source_id="synthetic_fixture", vintage="x", supersedes=bad.dataset_id), [])
    assert exc.value.code in ("SUPERSEDES_UNKNOWN", "EMPTY_DATASET", "INVALID_DATASET")


def test_S2_S3_S4_link_fields_calendar_availability_ties_on_unit_and_look_alike_markers(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    rows = w.store.load_records(w.store.datasets(kind="UNIVERSE_MEMBERSHIP")[0]["dataset_id"])
    with pytest.raises(ArchiveError):
        w.commit("UNIVERSE_MEMBERSHIP", [{**rows[0], "record_key": "s1", "supersedes": ["x"]}], "bad-link", universe_id=U)
    with pytest.raises(ArchiveError):
        w.commit("CORPORATE_ACTIONS", [{**B.action_records([_split("c1", declared="ANNOUNCED", effective=DAYS[SPLIT_EX])])[0], "correction_of": ["x"]}], "bad-corr")
    cal = B.session_records([MarketSession("NSE", DAYS[5], close_utc(DAYS[5]) - timedelta(hours=6), close_utc(DAYS[5]), "REGULAR", "v")], calendar_basis="SYNTHETIC_WEEKDAY_ONLY", available_at=datetime(2023, 12, 1, tzinfo=UTC))[0]
    with pytest.raises(ArchiveError):
        w.commit("SESSIONS", [{**cal, "available_at": None}], "no-avail")
    mk = lambda unit, k: B.financial_record(issuer_id="iss_aaa", concept="Revenue", period_end="2024-12-31", value=1.0, unit=unit, revision_no=1, published_at=after_close(300), available_at=after_close(300), source_id="synthetic_fixture") | {"record_key": k}
    w.commit("FINANCIAL_VINTAGES", [mk("INR_CR", "u1"), mk("USD_M", "u2")], "unit-tie")
    assert run(w, include_financials=True)["financials"]["state"] == "AMBIGUOUS_FACTS"                  # the same number in two units is not one fact
    lic = make_world(tmp_path / "lic")
    for marker in (" synthetic_x", "synth​etic_x", "ѕynthetic_x", "xsynthetic"):
        with pytest.raises(ArchiveError):
            lic.store.commit_dataset(licensed_spec(), [dict(licensed_bars(1)[0], source_id=marker)], registry=licensed_registry())


def test_F3b_the_default_benchmark_counts_bars_that_would_actually_be_used(tmp_path):
    w = standard_world(tmp_path)
    later(w)
    quarantined = [bar("A_BAD", k, price(0.0003, k), quality=QualityState.QUARANTINED) for k in range(D - 70, D + 1)]        # nominal full coverage, none usable
    w.commit("BENCHMARK_BARS", B.bar_records(quarantined), "bad-series")
    res = run(w)
    assert res["benchmark"]["benchmark_id"] == "BENCH:NIFTY_FIXTURE" and by(res)[lid("AAA")]["factors"]["excess_return_63"]["state"] == "VALID"
    twin = standard_world(tmp_path / "twin")
    later(twin)
    twin.commit("BENCHMARK_BARS", B.bar_records([bar("A_TWIN", k, price(0.0008, twin.ordinal(k))) for k in range(N) if k != 320]), "twin")
    assert run(twin)["benchmark"]["default_tie_broken_by_name"] is True and run(twin, benchmark_id="BENCH:NIFTY_FIXTURE")["benchmark"]["benchmark_id"] == "BENCH:NIFTY_FIXTURE"


def test_F2b_undeclared_inactive_coverage_is_reported_alongside_other_gaps(tmp_path):
    registry = licensed_registry()
    w = make_world(tmp_path, licensed=registry)
    w.build_master()
    w.commit_calendar("REAL_EXCHANGE_CALENDAR")
    w.commit("SECURITY_MASTER", w.master_records(), "m")
    w.commit("UNIVERSE_MEMBERSHIP", w.member_records(), "u", universe_id=U)                                       # no coverage declaration
    w.commit("PRICE_BARS", B.bar_records(w.series_bars("AAA") + w.series_bars("BBB")), "b")                    # and no benchmark: factor gaps too
    res = replay(w.store, as_of_utc=t_main(), universe_id=U, registry=registry)
    reasons = {g["reason"] for g in res["gaps"]}
    assert "INACTIVE_COVERAGE_NOT_DECLARED" in reasons and any(r.startswith("FACTOR_INPUTS_MISSING") for r in reasons) and res["validity"] == "PARTIAL"


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
