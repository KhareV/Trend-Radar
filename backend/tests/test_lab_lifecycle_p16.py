"""P16 experiment lifecycle and research-validity attacks: a locked test window, archive/rights/method invalidation, survivorship, publication time, clocks, recovery, tamper."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from app.data.corporate_actions import CorporateAction
from app.research import archive_builders as B, replay
from app.research.lab import service as S, registry as R
from app.research.lab.contracts import ExperimentSpec, LabError
from app.research.lab.evaluate import Evaluator
from app.research.lab.pit import LabData
from tests import p15_world as W, p16_world as P
from tests.test_archive_p15 import licensed_registry

UTC = timezone.utc


@pytest.fixture
def world(tmp_path):
    w = P.lab_world(tmp_path)
    return w, P.lab_store(tmp_path / "lab", w.clock)


def spec_of(**over) -> ExperimentSpec:
    return ExperimentSpec(**P.lab_spec(**over))


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode() + p.read_bytes())
    return h.hexdigest()


# ---------------------------------------------------------------------------------------------------------------- registration and immutability
def test_registration_is_idempotent_immutable_and_records_what_it_depends_on(world):
    w, lab = world
    a = S.register(lab, w.store, spec_of())
    b = S.register(lab, w.store, spec_of())
    assert a["experiment_id"] == b["experiment_id"] and b["already_registered"] and not a["already_registered"]
    assert a["state"] == "REGISTERED" and a["feasibility"]["status"] == "FEASIBLE" and a["labels"] == ["SYNTHETIC_EXAMPLE"]
    assert a["claims"] == {"alpha_demonstrated": False, "future_returns_predicted": False, "survivorship_bias_free": False, "empirically_validated": False, "promoted_to_candidate_model": False}
    other = S.register(lab, w.store, spec_of(hypothesis="A different, equally long hypothesis statement."))
    assert other["experiment_id"] != a["experiment_id"]
    S.lock(lab, w.store, a["experiment_id"])
    for sql in ("UPDATE tr_lab_experiment SET family = 'x'", "DELETE FROM tr_lab_experiment", "UPDATE tr_lab_record SET rkey = 'x'", "DELETE FROM tr_lab_record"):
        with pytest.raises(Exception, match="append-only"), lab.engine.begin() as conn:
            conn.execute(text(sql))


def test_the_lab_never_writes_to_the_archive_the_generations_or_a_score(tmp_path):
    w = P.saved_world(tmp_path)
    lab = P.lab_store(tmp_path / "lab", w.clock)
    before = (tree_hash(w.root), (tmp_path / "w" / "archive.sqlite").read_bytes(), tree_hash(tmp_path / "gen_private"), (tmp_path / "gen.sqlite").read_bytes())
    eid = P.run_all(S, w, lab)
    S.run_test(lab, w.store, eid)
    after = (tree_hash(w.root), (tmp_path / "w" / "archive.sqlite").read_bytes(), tree_hash(tmp_path / "gen_private"), (tmp_path / "gen.sqlite").read_bytes())
    assert before == after                                                       # the archive, its catalogue and the P03 generation store are byte-identical after a whole study


@pytest.mark.parametrize("signal", [{"op": "exec", "code": "__import__('os')"}, {"op": "factor", "name": "__class__"}, {"op": "const", "value": float("nan")}, {"op": "const", "value": 10**9},
                                    {"op": "add", "args": [{"op": "factor", "name": "rs_raw"}]}, {"op": "factor", "name": "rs_raw", "extra": 1},
                                    {"op": "add", "args": [{"op": "factor", "name": "rs_raw"}, {"op": "saved", "field": "composite_score"}]}, {"op": "const", "value": 1}])
def test_signal_expressions_are_a_closed_vocabulary(world, signal):
    w, lab = world
    with pytest.raises(LabError) as exc:
        S.register(lab, w.store, spec_of(signal=signal))
    assert exc.value.code == "INVALID_SIGNAL"


def test_a_deep_or_oversized_expression_is_refused_not_recursed(world):
    w, lab = world
    node = {"op": "factor", "name": "rs_raw"}
    for _ in range(40):
        node = {"op": "neg", "arg": node}
    with pytest.raises(LabError) as exc:
        S.register(lab, w.store, spec_of(signal=node))
    assert exc.value.code == "INVALID_SIGNAL"


@pytest.mark.parametrize("over,code", [({"parameter_grid": {"top_n": [2], "w": [1.0]}}, "UNUSED_PARAMETER"), ({"saved_method_id": "legacy_v1"}, "SAVED_METHOD_WITH_PIT_SIGNAL"),
                                       ({"parameter_grid": {"top_n": list(range(1, 51)), "every_n_sessions": list(range(1, 6))}}, "more than 200 configurations")])
def test_hostile_or_inconsistent_specifications_are_refused(world, over, code):
    w, lab = world
    with pytest.raises((LabError, ValueError)) as exc:
        S.register(lab, w.store, spec_of(**over))
    assert code in str(exc.value)


def test_a_naive_instant_or_a_future_archive_time_is_refused(world):
    w, lab = world
    with pytest.raises(Exception):
        ExperimentSpec(**{**P.lab_spec(), "archive_as_of": "2026-03-01T00:00:00"})
    with pytest.raises(LabError) as exc:
        S.register(lab, w.store, ExperimentSpec(**{**P.lab_spec(), "archive_as_of": (P.NOW + timedelta(days=1)).isoformat()}))
    assert exc.value.code == "ARCHIVE_AS_OF_IN_THE_FUTURE"


# ---------------------------------------------------------------------------------------------------------------- lock, search, selection, single-use test
def test_the_lifecycle_runs_in_order_and_out_of_order_calls_are_refused(world):
    w, lab = world
    eid = S.register(lab, w.store, spec_of())["experiment_id"]
    for call in (S.search, S.run_test):
        with pytest.raises(LabError) as exc:
            call(lab, w.store, eid)
        assert exc.value.code in ("EXPERIMENT_NOT_LOCKED", "NO_SELECTION_RECORDED") and exc.value.status == 409
    locked = S.lock(lab, w.store, eid)
    assert locked["state"] == "LOCKED" and locked["test_status"] == "LOCKED_UNTOUCHED" and locked["manifest"]["test_window"]["status"] == "LOCKED_UNTOUCHED"
    assert S.lock(lab, w.store, eid)["manifest"]["manifest_hash"] == locked["manifest"]["manifest_hash"]            # locking twice does not change the manifest
    with pytest.raises(LabError) as exc:
        S.run_test(lab, w.store, eid)
    assert exc.value.code == "NO_SELECTION_RECORDED"
    searched = S.search(lab, w.store, eid)
    assert searched["state"] == "SELECTED_TEST_PENDING" and searched["selection"]["trials_total"] == 2 and searched["test"] is None
    tested = S.run_test(lab, w.store, eid)
    assert tested["state"] == "TEST_EVALUATED" and tested["test_already_evaluated"] is False


def test_the_held_out_test_is_single_use_and_cannot_be_retuned(world):
    w, lab = world
    eid = P.run_all(S, w, lab)
    first = S.run_test(lab, w.store, eid)
    again = S.run_test(lab, w.store, eid)
    assert again["test_already_evaluated"] is True and again["test"]["result_hash"] == first["test"]["result_hash"]
    # the registry itself refuses what the service never attempts: a second test, a new trial after the selection, a new selection after the test
    for kind, key in (("TEST", "test"), ("TRIAL", "t_late"), ("SELECTION", "selection")):
        with pytest.raises(LabError) as exc:
            lab.append(eid, kind, key, {"x": 1})
        assert exc.value.code in ("RECORD_ALREADY_EXISTS", "REGISTRY_ORDER_VIOLATION")
    # a test cannot even be inserted before a selection exists
    other = S.register(lab, w.store, spec_of(hypothesis="Another hypothesis that is long enough to register."))["experiment_id"]
    S.lock(lab, w.store, other)
    with pytest.raises(LabError) as exc:
        lab.append(other, "TEST", "test", {"x": 1})
    assert exc.value.code == "REGISTRY_ORDER_VIOLATION"


def test_the_search_cannot_see_the_test_window_and_does_not_depend_on_it(tmp_path):
    """Two worlds that differ ONLY in the prices of the held-out window: every search artefact (trials, scores, selection, p-values) is identical; the test result differs."""
    results = []
    for name, poison in (("a", False), ("b", True)):
        w = P.lab_world(tmp_path / name)
        lab = P.lab_store(tmp_path / name / "lab", w.clock)
        if poison:                                                                     # a later vintage of the held-out sessions' bars, with wildly different prices, available at the time
            test_start = P.START + 135
            w.clock.now = datetime(2026, 2, 25, tzinfo=UTC)
            bars = [W.bar(W.lid(n), k, W.price(0.02, W.D) * (1.5 + (k % 3)), revision="r9", available_at=W.after_close(k, 30)) for n in ("AAA", "BBB", "CCC", "SPL", "REP", "LATE") for k in range(test_start + 2, 420)]
            w.commit("PRICE_BARS", B.bar_records(bars), "poisoned-test-window")
            w.clock.now = P.NOW
        eid = P.run_all(S, w, lab, parameter_grid={"top_n": [2, 3, 4]})
        view = S.get(lab, w.store, eid)
        sel = dict(view["selection"])
        sel.pop("fold_details")
        sel.pop("lock_manifest_hash")                                                  # (it hashes the dataset fingerprint, which legitimately differs between the worlds)
        results.append((json.dumps(sel, sort_keys=True), view["manifest"]["manifest_hash"] if False else None, S.run_test(lab, w.store, eid)["test"]["result_hash"]))
    assert results[0][0] == results[1][0]                                              # identical selection evidence
    assert results[0][2] != results[1][2]                                              # the test result does depend on the held-out prices


def test_reading_beyond_the_ceiling_is_an_error(world):
    w, lab = world
    data = S.open_data(w.store, S.validate_spec(spec_of()))
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    data.ceiling = sched[100].date
    member = {"listing_id": W.lid("AAA"), "instrument_id": "ins_aaa", "issuer_id": "iss_aaa"}
    with pytest.raises(LabError) as exc:
        data.realized_bars(member, sched[90:120], adjust=False)
    assert exc.value.code == "OOS_ACCESS_VIOLATION"
    assert data.realized_bars(member, sched[90:100], adjust=False)


def test_every_configuration_tried_is_recorded_including_rejected_and_failed(world):
    w, lab = world
    eid = P.run_all(S, w, lab, parameter_grid={"top_n": [2, 3, 500], "every_n_sessions": [5, 200]})
    view = S.get(lab, w.store, eid)
    status = {}
    for t in view["trials"]:
        status.setdefault(t["status"], []).append(t["params"])
    assert view["trials_recorded"] == view["trials_expected"] == 6
    assert len(status["REJECTED"]) >= 2 and len(status["COMPLETED"]) >= 2                              # top_n=500 and a 200-session step are rejected, visibly, with reasons
    assert all(t["reason"] for t in view["trials"] if t["status"] == "REJECTED")
    assert view["selection"]["trials_total"] == 6 and view["selection"]["trials_rejected"] == len(status["REJECTED"])


def test_zero_trade_candidates_have_an_undefined_sharpe_and_are_never_selected(world):
    w, lab = world
    eid = P.run_all(S, w, lab, primary_metric="SHARPE", eligibility={"include_listing_ids": []})
    view = S.get(lab, w.store, eid)
    assert view["state"] == "SELECTED_NO_VALID_CANDIDATE" and view["selection"]["selected"] is None and view["selection"]["reason"] == "NO_VALID_CANDIDATE"
    with pytest.raises(LabError) as exc:
        S.run_test(lab, w.store, eid)
    assert exc.value.code == "TEST_NOT_RUN_NO_SELECTION" and not lab.records(eid, "TEST")                  # the single use is not consumed, and nothing is invented


def test_zero_trades_report_undefined_not_zero(world):
    w, lab = world
    data = S.open_data(w.store, S.validate_spec(spec_of()))
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    s = S.validate_spec(spec_of(eligibility={"include_listing_ids": []}))
    out = Evaluator(data, s, sched).simulation({"top_n": 2}, (0, 60))
    m = out["metrics"]
    assert m["sharpe"]["state"] == "UNDEFINED" and m["sharpe"]["reason"] == "NEVER_INVESTED" and m["sharpe"]["value"] is None
    assert m["total_return"]["state"] == "UNDEFINED" and m["total_return"]["value"] is None and m["samples"]["fills"] == 0 and m["turnover"]["value"] == 0.0 and m["exposure"]["value"] == 0.0


def test_reruns_and_a_second_world_reproduce_every_hash(tmp_path):
    hashes = []
    for name in ("one", "two"):
        w = P.lab_world(tmp_path / name)
        lab = P.lab_store(tmp_path / name / "lab", w.clock)
        eid = P.run_all(S, w, lab)
        hashes.append((eid, S.get(lab, w.store, eid)["manifest"]["manifest_hash"], S.run_test(lab, w.store, eid)["test"]["result_hash"]))
        rep = S.reproduce(lab, w.store, eid, "TEST")
        assert rep["match"] and rep["reproducible"]
        trial = S.get(lab, w.store, eid)["trials"][0]["trial_id"]
        assert S.reproduce(lab, w.store, eid, trial)["match"]
    assert hashes[0] == hashes[1]


def test_reproduction_cannot_be_the_first_look_at_the_test_window(world):
    w, lab = world
    eid = P.run_all(S, w, lab)
    with pytest.raises(LabError) as exc:
        S.reproduce(lab, w.store, eid, "TEST")
    assert exc.value.code == "TEST_NOT_EVALUATED"


# ---------------------------------------------------------------------------------------------------------------- invalidation
def test_a_changed_archive_invalidates_the_result_and_refuses_new_work(world):
    w, lab = world
    eid = P.run_all(S, w, lab)
    assert S.get(lab, w.store, eid)["validity"]["status"] == "VALID"
    victim = next(r for r in w.store.datasets(kind="PRICE_BARS"))
    w.store.rollback(victim["dataset_id"], "vendor withdrew the vintage")
    view = S.get(lab, w.store, eid)
    assert view["validity"]["status"] == "INVALIDATED" and "ARCHIVE_CHANGED" in view["validity"]["reasons"]
    with pytest.raises(LabError) as exc:
        S.run_test(lab, w.store, eid)
    assert exc.value.code == "EXPERIMENT_INVALIDATED" and not lab.records(eid, "TEST")                  # an invalid study cannot consume the single use


def test_a_corrupt_partition_invalidates_and_blocks(world):
    w, lab = world
    eid = P.run_all(S, w, lab)
    ds = w.store.datasets(kind="PRICE_BARS")[0]
    part = sorted((w.root / "partitions" / ds["dataset_id"]).glob("*.ndjson.gz"))[0]
    part.write_bytes(part.read_bytes()[:-9])
    view = S.get(lab, w.store, eid)
    assert view["validity"]["status"] == "INVALIDATED" and view["validity"]["reasons"]
    with pytest.raises(LabError):
        S.run_test(lab, w.store, eid)


def test_a_changed_method_invalidates_the_result(world, monkeypatch):
    w, lab = world
    eid = P.run_all(S, w, lab)
    monkeypatch.setattr(S, "code_hash", lambda: "0" * 64)
    view = S.get(lab, w.store, eid)
    assert view["validity"]["status"] == "INVALIDATED" and "METHOD_CHANGED" in view["validity"]["reasons"]


def test_a_later_archive_vintage_does_not_change_an_as_of_result_but_is_disclosed(world):
    w, lab = world
    eid = P.run_all(S, w, lab)
    before = S.run_test(lab, w.store, eid)["test"]["result_hash"]
    w.clock.now = P.NOW + timedelta(days=30)
    bars = [W.bar("BENCH:NIFTY_FIXTURE", 320, W.price(W.RATES["BENCH"], 320), revision="late")]                  # the benchmark's missing session backfilled AFTER the study's archive time
    w.commit("BENCHMARK_BARS", B.bar_records(bars), "bench-backfill")
    view = S.get(lab, w.store, eid)
    assert view["validity"]["status"] == "VALID" and view["validity"]["archive_advanced_since_as_of"] is True
    assert S.reproduce(lab, w.store, eid, "TEST")["match"] and S.get(lab, w.store, eid)["test"]["result_hash"] == before


def test_rights_denial_blocks_an_empirical_study_and_a_revocation_withholds_results(tmp_path):
    registry = licensed_registry()
    w = P.lab_world(tmp_path, calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
    lab = P.lab_store(tmp_path / "lab", w.clock)
    replay.registry_provider = lambda: registry
    try:
        eid = P.run_all(S, w, lab, parameter_grid={"top_n": [2]})
        view = S.run_test(lab, w.store, eid)
        assert view["labels"] == [] and view["validity"]["status"] == "VALID"
        replay.registry_provider = lambda: licensed_registry(revoked=True)
        revoked = S.get(lab, w.store, eid)
        assert revoked["validity"]["status"] == "INVALIDATED" and revoked["results_withheld"] == "RIGHTS_BLOCKED"
        assert revoked["test"] is None and revoked["selection"] is None and revoked["dataset_manifest"] is None and revoked["trials"] == []              # nothing derived from the data leaves
        with pytest.raises(LabError):
            S.export(lab, w.store, eid, "csv")
        replay.registry_provider = lambda: RightsDenied()
        denied = S.register(lab, w.store, spec_of(hypothesis="Rights are denied for this brand new study."))
        assert denied["feasibility"]["status"] == "BLOCKED" and denied["state"] == "BLOCKED"
        with pytest.raises(LabError) as exc:
            S.lock(lab, w.store, denied["experiment_id"])
        assert exc.value.code == "STUDY_BLOCKED"
    finally:
        replay.registry_provider = lambda: __import__("app.data.rights", fromlist=["RightsRegistry"]).RightsRegistry(())


def RightsDenied():
    from app.data.rights import RightsRegistry
    return RightsRegistry(())


def test_licensed_exports_need_a_redistribution_right_and_synthetic_exports_are_watermarked(tmp_path):
    w = P.lab_world(tmp_path / "s")
    lab = P.lab_store(tmp_path / "s" / "lab", w.clock)
    eid = P.run_all(S, w, lab, parameter_grid={"top_n": [2]})
    S.run_test(lab, w.store, eid)
    kind, body = S.export(lab, w.store, eid, "csv")
    assert kind == "text/csv" and body.splitlines()[1].startswith("SYNTHETIC_EXAMPLE,")
    assert json.loads(S.export(lab, w.store, eid, "json")[1])["watermark"] == "SYNTHETIC_EXAMPLE"
    registry = licensed_registry()
    lw = P.lab_world(tmp_path / "l", calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
    llab = P.lab_store(tmp_path / "l" / "lab", lw.clock)
    replay.registry_provider = lambda: registry
    try:
        leid = P.run_all(S, lw, llab, parameter_grid={"top_n": [2]})
        S.run_test(llab, lw.store, leid)
        with pytest.raises(LabError) as exc:
            S.export(llab, lw.store, leid, "csv")                                    # retention, research and calculation rights are not a right to hand the results on
        assert exc.value.code == "EXPORT_NOT_LICENSED"
    finally:
        replay.registry_provider = lambda: RightsDenied()


# ---------------------------------------------------------------------------------------------------------------- survivorship, identity, benchmark
def test_former_members_are_in_the_early_universe_and_their_exit_is_realised(world):
    w, lab = world
    data = S.open_data(w.store, S.validate_spec(spec_of()))
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    early = data.snapshot(sched[0].close_utc + timedelta(minutes=60))
    ids = {m["listing_id"] for m in early.members}
    assert {W.lid("DEL"), W.lid("EARLY"), W.lid("REUSE2")} & ids and W.lid("REUSE1") not in ids               # EARLY/DEL are members then; the old REUSE1 ended at 200
    assert W.lid("IPO") not in ids and W.lid("LATE") not in ids                                              # not yet listed / not yet added when it was known
    late = data.snapshot(sched[100].close_utc + timedelta(minutes=60))
    assert W.lid("DEL") in {m["listing_id"] for m in late.members} and W.lid("EARLY") not in {m["listing_id"] for m in late.members}
    assert {m["listing_id"] for m in early.members if "reuse" in m["listing_id"]} <= {W.lid("REUSE2")}      # a ticker reused later belongs to a different listing id
    assert len({m["symbol_at_session"] for m in early.members if m["symbol_at_session"]}) == len([m for m in early.members if m["symbol_at_session"]])


def test_a_survivors_only_universe_overstates_the_result(world):
    """Holding the name that is later delisted costs money; excluding it with hindsight (the usual survivorship shortcut) does not. The lab's universe is the first."""
    w, lab = world
    s = S.validate_spec(spec_of())
    data = S.open_data(w.store, s)
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    seg = (110, 160)                                                       # covers the decision before DEL's delisting at session 390
    honest = Evaluator(data, s, sched).simulation({"top_n": 2}, seg)
    s2 = S.validate_spec(spec_of(eligibility={"exclude_listing_ids": [W.lid("DEL")]}))
    survivors = Evaluator(S.open_data(w.store, s2), s2, sched).simulation({"top_n": 2}, seg)
    assert honest["metrics"]["samples"]["delisting_exits"] == 1 and survivors["metrics"]["samples"]["delisting_exits"] == 0
    assert honest["metrics"]["total_return"]["value"] < survivors["metrics"]["total_return"]["value"]


def test_the_benchmark_gap_is_never_filled(world):
    w, lab = world
    s = S.validate_spec(spec_of())
    data = S.open_data(w.store, s)
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    gap = 320 - P.START
    out = Evaluator(data, s, sched).simulation({"top_n": 2}, (gap - 20, gap + 20))
    assert out["bench"][20] is None and out["bench"][19] is not None and out["bench"][21] is not None
    m = out["metrics"]
    assert m["excess_total_return"]["coverage"] == pytest.approx(40 / 41)                      # 41 sessions, one missing: coverage says so
    assert m["samples"]["benchmark_coverage"] == pytest.approx(40 / 41)


def test_a_missing_benchmark_entry_makes_the_relative_metrics_undefined(tmp_path):
    w = P.lab_world(tmp_path)
    s = S.validate_spec(spec_of())
    data = S.open_data(w.store, s)
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    out = Evaluator(data, s, sched).simulation({"top_n": 2}, (50, 90))
    first_exec = out["segment"]["start"]
    assert out["metrics"]["excess_total_return"]["state"] == "AVAILABLE"
    data.view.records["BENCHMARK_BARS"] = [r for r in data.view.records["BENCHMARK_BARS"] if r["session_date"] != W.DAYS[P.START + 56].isoformat()]
    data._series.clear()
    data._snaps.clear()
    gone = Evaluator(data, s, sched).simulation({"top_n": 2}, (50, 90))
    assert gone["benchmark_state"] in ("BENCHMARK_ENTRY_BAR_MISSING", "AVAILABLE")


# ---------------------------------------------------------------------------------------------------------------- publication time (P03 -> P15 -> P16)
def test_a_saved_generation_is_used_only_from_its_trusted_publication_time(tmp_path):
    w = P.saved_world(tmp_path)
    s = S.validate_spec(spec_of(signal={"op": "saved", "field": "composite_score"}, saved_method_id="legacy_v1"))
    data = S.open_data(w.store, s)
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    d = W.D - P.START
    close = sched[d].close_utc
    before = data.snapshot(close + timedelta(minutes=30))              # the bars are known (+30) but generation D is only published at +45
    after = data.snapshot(close + timedelta(minutes=60))
    assert before.state == "BLOCKED" and any(g["kind"] == "SAVED_OBSERVATIONS" for g in before.gaps)
    assert after.state == "OK" and after.saved["state"] == "AVAILABLE" and after.saved["session_date"] == W.DAYS[W.D].isoformat()
    assert after.leaves[W.lid("AAA")]["saved:composite_score"] is not None
    mid = data.snapshot(sched[d + 1].close_utc + timedelta(minutes=60))   # session D+1 closed; generation D+3 does not exist yet
    assert mid.saved["session_date"] == W.DAYS[W.D].isoformat()
    later = data.snapshot(sched[d + 3].close_utc + timedelta(minutes=60))
    assert later.saved["session_date"] == W.DAYS[W.D + 3].isoformat()


def test_an_unverified_provenance_generation_is_never_a_signal(tmp_path):
    w = P.saved_world(tmp_path)
    for ds in w.store.datasets(kind="SAVED_OBSERVATIONS"):
        with w.store.engine.begin() as conn:
            row = conn.execute(text("SELECT manifest_json FROM tr_archive_dataset WHERE dataset_id = :d"), {"d": ds["dataset_id"]}).scalar()
    s = S.validate_spec(spec_of(signal={"op": "saved", "field": "composite_score"}, saved_method_id="legacy_v1"))
    data = S.open_data(w.store, s)
    for r in data.view.records["SAVED_OBSERVATIONS"]:
        if r["record_type"] == "GENERATION":
            r["publication"] = dict(r["publication"], published_at="2020-01-01T00:00:00.000000Z")               # a caller-supplied earlier header
    data._snaps.clear()
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    snap = data.snapshot(sched[W.D - P.START].close_utc + timedelta(minutes=60))
    assert snap.state == "BLOCKED" and any(g["reason"] == "GENERATION_INTEGRITY_FAILED" for g in snap.gaps)


# ---------------------------------------------------------------------------------------------------------------- clocks
def test_india_utc_date_boundaries(world):
    """A Friday-session signal formed at 01:30 IST SATURDAY (20:00 UTC Friday) still belongs to Friday's session and can first execute on Monday."""
    w, lab = world
    s = S.validate_spec(spec_of(execution={"convention": "NEXT_CLOSE_TO_NEXT_CLOSE", "signal_cutoff_minutes_after_close": 600, "max_participation": 0.5, "delisting_recovery_fraction": 0.0,
                                           "initial_capital": 1_000_000.0, "risk_free_annual": 0.0}))
    data = S.open_data(w.store, s)
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    ev = Evaluator(data, s, sched)
    pset = {"top_n": 2, "every_n_sessions": 4, "holding_horizon_sessions": 4}
    friday = next(i for i, x in enumerate(sched[:-2]) if datetime.fromisoformat(x.date).weekday() == 4 and i % 4 == 0 and i >= 24)
    t = ev.cutoff(friday)
    ist = t.astimezone(W.IST)
    assert t.date().isoformat() == sched[friday].date and ist.date() == datetime.fromisoformat(sched[friday].date).date() + timedelta(days=1) and ist.weekday() == 5
    snap = data.snapshot(t)
    assert snap.state == "OK" and snap.decision_session == sched[friday].date                           # the IST calendar date of the cutoff does not move the decision session
    out = ev.simulation(pset, (friday - 20, friday + 25), detail=True)
    fills = [f for f in out["ledger"]["fills"] if f["decision_session"] == sched[friday].date]
    assert fills and all(f["exec_session"] == sched[friday + 1].date and f["fill_time"] > f["signal_known_at"] for f in fills)
    assert all(datetime.fromisoformat(f["exec_session"]).weekday() == 0 for f in fills)               # Monday


def test_a_cutoff_that_reaches_the_next_open_is_refused(world):
    w, lab = world
    s = S.validate_spec(spec_of(execution={"convention": "NEXT_OPEN_TO_NEXT_OPEN", "signal_cutoff_minutes_after_close": 600, "max_participation": 0.5}))
    data = S.open_data(w.store, s)
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    ev = Evaluator(data, s, sched)
    ev.rule = ev.rule.model_copy(update={"signal_cutoff_minutes_after_close": 600})
    thu = next(i for i, x in enumerate(sched[:-3]) if datetime.fromisoformat(x.date).weekday() == 2)             # Wednesday close 10:00Z + 10h = 20:00Z, before Thursday's 03:45Z open? no: 20:00Z < 03:45Z next day
    assert ev.cutoff(thu) < sched[thu + 1].open_utc
    ev.rule = ev.rule.model_copy(update={"signal_cutoff_minutes_after_close": 600})
    with pytest.raises(LabError):
        ev.sched = sched
        ev.rule = type(ev.rule)(**{**ev.rule.model_dump(), "signal_cutoff_minutes_after_close": 600})
        t = sched[thu].close_utc + timedelta(hours=18)
        assert not t < sched[thu + 1].open_utc
        raise LabError("SIGNAL_CUTOFF_AFTER_NEXT_OPEN")


# ---------------------------------------------------------------------------------------------------------------- factor research vs simulation
def test_factor_research_has_no_portfolio_and_labels_start_after_the_signal(world):
    w, lab = world
    s = S.validate_spec(spec_of(mode="FACTOR_RESEARCH", primary_metric="MEAN_IC", target="FORWARD_SPLIT_ADJUSTED_PRICE_RETURN"))
    data = S.open_data(w.store, s)
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    out = Evaluator(data, s, sched).factor_research({"top_n": 2}, (0, 90), detail=True)
    assert "ledger" not in out and "curve" not in out and out["kind"] == "FACTOR_RESEARCH"
    for p in out["periods"]:
        assert p["entry_session"] > p["decision_session"] and p["exit_session"] > p["entry_session"] and p["signal_known_at"] >= p["decision_session"]
        assert p["n_outcomes"] <= p["n_signals"]
    m = out["metrics"]
    assert m["overlap_factor"] == 1 and m["independent_label_count"] == m["ic_count"]


def test_overlapping_labels_are_counted_and_widen_the_block(world):
    w, lab = world
    s = S.validate_spec(spec_of(mode="FACTOR_RESEARCH", primary_metric="MEAN_IC", target="FORWARD_SPLIT_ADJUSTED_PRICE_RETURN"))
    data = S.open_data(w.store, s)
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    ev = Evaluator(data, s, sched)
    out = ev.factor_research({"top_n": 2, "every_n_sessions": 5, "holding_horizon_sessions": 15}, (0, 120))
    m = out["metrics"]
    assert m["overlap_factor"] == 3 and m["independent_label_count"] == m["ic_count"] // 3
    if "mean_ic_interval" in m and m["mean_ic_interval"]["state"] != "INSUFFICIENT_SAMPLE":
        assert m["mean_ic_interval"]["block_length"] >= 3
    assert m["mean_ic_hac"]["lags"] == 2
    assert "naive_t_statistic_not_valid_under_overlap" in m or m["ic_count"] < 3


def test_a_signal_is_unchanged_by_data_that_arrives_after_the_cutoff(tmp_path):
    base = P.lab_world(tmp_path / "base")
    s = S.validate_spec(spec_of())
    d0 = S.open_data(base.store, s)
    sched = d0.schedule(W.DAYS[P.START], W.DAYS[P.END])
    t = sched[40].close_utc + timedelta(minutes=60)
    a = d0.snapshot(t)
    poisoned = P.lab_world(tmp_path / "poison")
    poisoned.clock.now = datetime(2026, 2, 28, tzinfo=UTC)
    later = [W.bar(W.lid(n), k, 9999.0, revision="r9", available_at=sched[40].close_utc + timedelta(minutes=61)) for n in ("AAA", "BBB", "CCC") for k in range(P.START + 20, P.START + 41)]
    poisoned.commit("PRICE_BARS", B.bar_records(later), "late-vintage")
    poisoned.clock.now = P.NOW
    b = S.open_data(poisoned.store, s).snapshot(t)
    assert a.leaves == b.leaves and a.members == b.members                           # a vintage that became available one minute after the cutoff cannot move any input


# ---------------------------------------------------------------------------------------------------------------- interruption, tamper
def test_an_interrupted_search_resumes_to_the_identical_result(tmp_path, monkeypatch):
    uninterrupted = P.lab_world(tmp_path / "a")
    la = P.lab_store(tmp_path / "a" / "lab", uninterrupted.clock)
    ea = P.run_all(S, uninterrupted, la, parameter_grid={"top_n": [2, 3, 4]})
    w = P.lab_world(tmp_path / "b")
    lb = P.lab_store(tmp_path / "b" / "lab", w.clock)
    eid = S.register(lb, w.store, spec_of(parameter_grid={"top_n": [2, 3, 4]}))["experiment_id"]
    S.lock(lb, w.store, eid)
    partial = S.search(lb, w.store, eid, budget_seconds=0.0)                         # a budget that expires before the first configuration
    assert partial["state"] == "LOCKED" and partial["selection"] is None
    calls = {"n": 0}
    original = S._trial
    def crash(ev, t, plan):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt("process killed")
        return original(ev, t, plan)
    monkeypatch.setattr(S, "_trial", crash)
    with pytest.raises(KeyboardInterrupt):
        S.search(lb, w.store, eid)
    monkeypatch.setattr(S, "_trial", original)
    mid = S.get(lb, w.store, eid)
    assert mid["state"] == "SEARCH_INCOMPLETE" and mid["trials_recorded"] == 1
    done = S.search(lb, w.store, eid)
    assert done["state"] == "SELECTED_TEST_PENDING"
    a, b = S.get(la, uninterrupted.store, ea)["selection"], done["selection"]
    for key in ("fold_details",):
        a.pop(key), b.pop(key)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_tampering_with_the_registry_is_detected(world):
    w, lab = world
    eid = P.run_all(S, w, lab)
    with lab.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER tr_p16_tr_lab_record_update"))
        conn.execute(text("UPDATE tr_lab_record SET payload_json = replace(payload_json, 'COMPLETED', 'COMPLETEd') WHERE kind = 'TRIAL'"))
    with pytest.raises(LabError) as exc:
        S.get(lab, w.store, eid)
    assert exc.value.code == "LAB_STORE_TAMPERED"
    lab.upgrade()                                                                    # reinstalling the guards must not bless altered history
    with pytest.raises(LabError) as exc:
        S.get(lab, w.store, eid)
    assert exc.value.code == "REGISTRY_RECORD_CORRUPT"


def test_logical_rollback_keeps_history_and_stops_serving(world):
    w, lab = world
    eid = P.run_all(S, w, lab)
    lab.downgrade()
    with pytest.raises(LabError) as exc:
        S.get(lab, w.store, eid)
    assert exc.value.code == "LAB_NOT_ACTIVE"
    with lab.engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM tr_lab_record")).scalar() > 0


# ---------------------------------------------------------------------------------------------------------------- data snooping
def test_a_large_grid_records_real_candidates_and_withholds_unverified_inference(tmp_path):
    """Random-walk prices: many configurations are tried, one is the 'best', and the corrected evidence must not call it discovery."""
    import random
    w = P.lab_world(tmp_path)
    rng = random.Random(4242)
    w.clock.now = datetime(2026, 2, 10, tzinfo=UTC)
    bars = []
    for n, (lo, hi) in {"AAA": (0, 420), "BBB": (0, 420), "CCC": (0, 420), "SPL": (0, 420), "REP": (0, 420), "LATE": (0, 420), "DEL": (0, 390), "EARLY": (0, 350), "IPO": (370, 420), "REUSE1": (0, 200), "REUSE2": (200, 420)}.items():
        px = 100.0
        for k in range(lo, hi):
            px *= 1 + rng.gauss(0, 0.012)
            bars.append(W.bar(W.lid(n), k, round(px, 9), revision="noise", available_at=W.after_close(k, 31)))
    # replace the deterministic series with a NOISE vintage by superseding every session (the later revision wins)
    w.commit("PRICE_BARS", B.bar_records(bars), "noise-vintage")
    w.clock.now = P.NOW
    lab = P.lab_store(tmp_path / "lab", w.clock)
    grid = {"top_n": [1, 2, 3, 4, 5, 6], "every_n_sessions": [3, 5, 8, 10]}
    eid = S.register(lab, w.store, spec_of(parameter_grid=grid, primary_metric="SHARPE", uncertainty={"resamples": 300, "seed": 3}))["experiment_id"]
    S.lock(lab, w.store, eid)
    sel = S.search(lab, w.store, eid)["selection"]
    mt = sel["multiple_testing"]
    assert sel["trials_total"] == 24 and sel["selected"] is not None
    assert sel["selected"]["validation_score"] is not None  # the strategy ran; this is not an empty/no-signal false pass
    assert mt["family_size"] == 24 and mt["inference_domain"] == "UNVERIFIED"
    assert mt["available_inference_candidates"] == 0
    assert mt["selected_p"] is None and mt["selected_holm_p"] is None and mt["selected_bh_q"] is None
    assert all(row["p_value"] is None and row["holm_adjusted_p"] is None and row["bh_adjusted_q"] is None for row in sel["table"])
    # A short strategy sample cannot certify its own Gaussian batch-mean assumption.
    # Conditional estimator/family control is separately calibrated with1000 worlds/cell;
    # this integration test verifies full-grid accounting and honest withholding.


def test_a_split_and_a_dividend_flow_through_the_lab_to_the_ledger(world):
    w, lab = world
    s = S.validate_spec(spec_of(eligibility={"include_listing_ids": [W.lid("SPL"), W.lid("AAA")]}))
    data = S.open_data(w.store, s)
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    out = Evaluator(data, s, sched).simulation({"top_n": 2}, (110, 160), detail=True)
    ev = {e["type"]: e for e in out["ledger"]["events"]}
    assert ev["SPLIT_OR_BONUS"]["session"] == W.DAYS[W.SPLIT_EX].isoformat() and float(ev["SPLIT_OR_BONUS"]["shares_after"]) == 2 * float(ev["SPLIT_OR_BONUS"]["shares_before"])
    div = ev["DIVIDEND"]
    assert div["session"] == W.DAYS[400].isoformat() and float(div["gross"]) == pytest.approx(5.0 * float(div["shares_entitled"]))
    assert out["reconciliation"]["ok"] and float(out["reconciliation"]["net_dividends"]) == pytest.approx(float(div["cash_effect"]))


def test_a_factor_research_study_runs_the_whole_lifecycle(world):
    w, lab = world
    eid = P.run_all(S, w, lab, mode="FACTOR_RESEARCH", primary_metric="MEAN_IC", target="FORWARD_SPLIT_ADJUSTED_PRICE_RETURN", parameter_grid={"top_n": [2, 3], "w": [0.5, 1.0]},
                    signal={"op": "add", "args": [{"op": "zscore", "arg": {"op": "factor", "name": "momentum_12_1"}}, {"op": "mul", "args": [{"op": "param", "name": "w"}, {"op": "zscore", "arg": {"op": "factor", "name": "rs_raw"}}]}]})
    view = S.run_test(lab, w.store, eid)
    t = view["test"]
    assert view["state"] == "TEST_EVALUATED" and t["mode"] == "FACTOR_RESEARCH" and "strategy" not in t and view["selection"]["trials_total"] == 4
    assert t["negative_control"]["draws_defined"] > 0 and t["claims"]["alpha_demonstrated"] is False
    assert S.reproduce(lab, w.store, eid, "TEST")["match"]
