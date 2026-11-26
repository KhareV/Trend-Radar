"""P16 regressions for the independent quant/methodology audit (F1-F12): never-invested books, test-window exposure, overlap size, Reality Check focus, same-day split+dividend,
unknown action availability, future merger vs earlier factor periods, survivorship flags, delisting status, saved staleness, wipeout, failed test on record."""
from __future__ import annotations

import dataclasses
import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.data.corporate_actions import CorporateAction
from app.data.identity import MarketStatus
from app.research import archive_builders as B
from app.research.lab import service as S, stats
from app.research.lab.contracts import ExperimentSpec, LabError
from app.research.lab.execution import ActionRow, simulate
from app.research.lab.evaluate import Evaluator
from tests import p15_world as W, p16_oracles as O, p16_world as P
from tests.test_lab_lifecycle_p16 import spec_of

UTC = timezone.utc


@pytest.fixture
def world(tmp_path):
    w = P.lab_world(tmp_path)
    return w, P.lab_store(tmp_path / "lab", w.clock)


def ev_of(w, **over):
    s = S.validate_spec(spec_of(**over))
    data = S.open_data(w.store, s)
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    return Evaluator(data, s, sched), data, sched


# ---- F1 --------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("metric", ["TOTAL_RETURN", "EXCESS_TOTAL_RETURN", "SHARPE"])
def test_a_book_that_never_held_a_position_is_not_a_result_and_is_never_selected(world, metric):
    w, lab = world
    eid = P.run_all(S, w, lab, primary_metric=metric, eligibility={"include_listing_ids": []})
    v = S.get(lab, w.store, eid)
    assert v["state"] == "SELECTED_NO_VALID_CANDIDATE" and v["selection"]["selected"] is None
    ev, data, sched = ev_of(w, primary_metric=metric, eligibility={"include_listing_ids": []})
    m = ev.simulation({"top_n": 2}, (0, 60))["metrics"]
    assert m["coverage_gate"]["state"] == "FAILED" and m["coverage_gate"]["reason"] == "NEVER_INVESTED"
    for k in ("total_return", "excess_total_return", "sharpe", "annualised_return"):
        assert m[k]["state"] == "UNDEFINED" and m[k]["value"] is None
    assert m["max_drawdown"]["state"] == "UNDEFINED"


def test_a_falling_benchmark_does_not_make_cash_win(tmp_path):
    w = P.lab_world(tmp_path)
    w.clock.now = datetime(2026, 2, 10, tzinfo=UTC)
    w.commit("BENCHMARK_BARS", B.bar_records([W.bar("BENCH:NIFTY_FIXTURE", k, round(100 * 0.998 ** k, 9), revision="fall", available_at=W.after_close(k, 31)) for k in range(420)]), "bench-fall")
    w.clock.now = P.NOW
    lab = P.lab_store(tmp_path / "lab", w.clock)
    eid = P.run_all(S, w, lab, primary_metric="EXCESS_TOTAL_RETURN", eligibility={"include_listing_ids": []})
    assert S.get(lab, w.store, eid)["selection"]["selected"] is None


def test_a_thin_book_does_not_count_as_covered(world):
    w, _ = world
    ev, _, _ = ev_of(w, eligibility={"include_listing_ids": [W.lid("AAA")]})
    m = ev.simulation({"top_n": 4}, (0, 60))["metrics"]
    assert m["coverage_gate"]["thin_decisions"] == m["coverage_gate"]["decisions"] and m["total_return"]["state"] == "UNDEFINED" and m["coverage_gate"]["reason"] == "INSUFFICIENT_DECISION_COVERAGE"
    full, _, _ = ev_of(w)
    ok = full.simulation({"top_n": 2}, (0, 60))["metrics"]
    assert ok["coverage_gate"]["state"] == "PASSED" and ok["total_return"]["state"] == "AVAILABLE"


def test_factor_research_with_too_few_cross_sections_has_no_mean_ic(world):
    w, _ = world
    ev, _, _ = ev_of(w, mode="FACTOR_RESEARCH", primary_metric="MEAN_IC", target="FORWARD_SPLIT_ADJUSTED_PRICE_RETURN", eligibility={"include_listing_ids": [W.lid("AAA"), W.lid("BBB")]})
    m = ev.factor_research({"top_n": 2}, (0, 90))["metrics"]
    assert m["mean_ic"]["state"] == "UNDEFINED" and m["coverage_gate"]["state"] == "FAILED"


# ---- F2 --------------------------------------------------------------------------------------------------------------------------------------
def test_exposure_of_the_test_window_is_recorded_at_test_time_in_the_result_hash(world):
    w, lab = world
    a = P.run_all(S, w, lab, parameter_grid={"top_n": [2]})
    b = P.run_all(S, w, lab, title="A sibling locked before either is tested", research_family="another_family", parameter_grid={"top_n": [3]})
    assert S.get(lab, w.store, b)["manifest"]["prior_test_exposure"] == []                  # nothing was tested yet at lock time
    ta = S.run_test(lab, w.store, a)["test"]
    assert ta["prior_test_exposure"] == []
    tb = S.run_test(lab, w.store, b)
    assert [x["experiment_id"] for x in tb["test"]["prior_test_exposure"]] == [a] and tb["test"]["prior_test_exposure"][0]["same_family"] is False
    assert S.reproduce(lab, w.store, b, "TEST")["match"]
    cmp = S.compare(lab, w.store, [a, b])
    assert cmp["experiments"][1]["prior_test_exposure"] and not cmp["experiments"][0]["prior_test_exposure"]       # the exposure is shown beside the headline


# ---- F3 --------------------------------------------------------------------------------------------------------------------------------------
def test_overlapping_labels_are_tested_on_non_overlapping_subsamples_with_controlled_size():
    rng = random.Random(8)
    reps, q, n = 150, 3, 120
    rej = 0
    for r in range(reps):
        e = [rng.gauss(0, 1) for _ in range(n + q)]
        x = [sum(e[i:i + q + 1]) / (q + 1) for i in range(n)]                          # MA(q): exactly what a horizon (q+1) x step label overlap produces
        p = stats.mean_pvalue_thinned(x, q + 1, resamples=99, seed=r)["p_value"]
        rej += p is not None and p <= 0.05
    assert rej / reps <= 0.07
    assert stats.mean_pvalue_thinned([0.1] * 5, 4, resamples=99, seed=1)["state"] == "INSUFFICIENT_SAMPLE"        # too few independent observations: no number


# ---- F4 --------------------------------------------------------------------------------------------------------------------------------------
def test_reality_check_reports_the_selected_candidate_not_the_best_mean_one():
    rng = random.Random(3)
    series = {f"c{i}": [rng.gauss(0.0, 1) for _ in range(120)] for i in range(8)}
    best = max(series, key=lambda k: sum(series[k]))
    other = min(series, key=lambda k: sum(series[k]))
    a = stats.reality_check(series, block=3, resamples=300, seed=1)
    b = stats.reality_check(series, block=3, resamples=300, seed=1, focus=other)
    assert a["evaluated_candidate"] == best == a["best_mean_candidate"] and b["evaluated_candidate"] == other and b["p_value"] >= a["p_value"]
    assert b["p_value"] > 0.5


def test_the_selection_record_says_which_candidate_the_reality_check_is_about(world):
    w, lab = world
    eid = P.run_all(S, w, lab, parameter_grid={"top_n": [2, 3, 4]})
    rc = S.get(lab, w.store, eid)["selection"]["multiple_testing"]["reality_check"]
    sel = S.get(lab, w.store, eid)["selection"]["selected"]["trial_id"]
    assert rc["evaluated_candidate"] == sel and isinstance(rc["selected_is_best_mean_candidate"], bool)


# ---- F5 --------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("split_id,div_id", [("a-split", "b-div"), ("b-split", "a-div")])
def test_a_same_day_split_and_dividend_pay_on_the_pre_action_shares_whatever_the_revision_ids(split_id, div_id):
    series = {"X": [(100, 100)] * 6}
    acts = {"X": [ActionRow("SPLIT", "2026-01-09", "2026-01-09", Decimal(2), split_id), ActionRow("DIVIDEND", "2026-01-09", "2026-01-09", Decimal(5), div_id)]}
    env = O.world(6, series, actions=acts)
    out = simulate(env, [O.decision(env, 0, [("X", 1)])], O.cost(), O.rule(initial_capital=10000.0), "t")
    assert out["portfolio"].dividends_net == Decimal(500)                                # 100 shares x 5 = 500 (not 200 x 5)
    assert out["portfolio"].held()["X"] == Decimal(200)


# ---- F6 --------------------------------------------------------------------------------------------------------------------------------------
def test_an_action_of_unknown_availability_is_refused_not_dropped(tmp_path):
    w = P.lab_world(tmp_path / "x")
    w.clock.now = datetime(2026, 2, 5, tzinfo=UTC)
    when = W.ist(W.DAYS[W.SPLIT_EX - 1], 18, 30)
    w.commit("CORPORATE_ACTIONS", B.action_records([CorporateAction("ins_ccc", "SPLIT", when, W.DAYS[400], W.DAYS[400], when, None, "3", "act-unknown", "synthetic_fixture")]), "actions-unknown")
    w.clock.now = P.NOW
    ev, data, sched = ev_of(w)
    with pytest.raises(LabError) as exc:
        data.actions("ins_ccc", sched[100:160])
    assert exc.value.code == "ACTION_AVAILABILITY_UNKNOWN"


# ---- F7 --------------------------------------------------------------------------------------------------------------------------------------
def test_a_merger_after_the_exit_date_cannot_remove_a_name_from_earlier_factor_periods(tmp_path):
    counts = []
    for name, merger in (("plain", False), ("merger", True)):
        w = P.lab_world(tmp_path / name)
        if merger:
            w.clock.now = datetime(2026, 2, 6, tzinfo=UTC)
            when = W.ist(W.DAYS[P.START + 5], 18, 30)
            w.commit("CORPORATE_ACTIONS", B.action_records([CorporateAction("ins_ccc", "MERGER", when, W.DAYS[P.START + 80], W.DAYS[P.START + 80], when, when, "1", "act-merger", "synthetic_fixture")]), "actions-merger")
            w.clock.now = P.NOW
        ev, data, sched = ev_of(w, mode="FACTOR_RESEARCH", primary_metric="MEAN_IC", target="FORWARD_SPLIT_ADJUSTED_PRICE_RETURN", archive_as_of=P.AS_OF) if False else ev_of(w, mode="FACTOR_RESEARCH", primary_metric="MEAN_IC", target="FORWARD_SPLIT_ADJUSTED_PRICE_RETURN")
        out = ev.factor_research({"top_n": 2}, (0, 90), detail=True)
        counts.append([(p["decision_session"], p["n_outcomes"]) for p in out["periods"] if p["exit_session"] < sched[P.END - P.START].date and p["exit_session"] < sched[78].date])
    assert counts[0] and counts[0] == counts[1]


# ---- F8 --------------------------------------------------------------------------------------------------------------------------------------
def test_undeclared_inactive_coverage_is_a_visible_survivorship_flag(tmp_path, monkeypatch):
    original = W.World.commit
    def commit(self, kind, records, vintage, **extra):
        if kind == "UNIVERSE_MEMBERSHIP":
            extra["coverage"] = None
        return original(self, kind, records, vintage, **extra)
    monkeypatch.setattr(W.World, "commit", commit)
    w = P.lab_world(tmp_path)
    lab = P.lab_store(tmp_path / "lab", w.clock)
    eid = P.run_all(S, w, lab, parameter_grid={"top_n": [2]})
    v = S.run_test(lab, w.store, eid)
    assert "SURVIVORSHIP_COVERAGE_NOT_DECLARED" in v["labels"] and "SYNTHETIC_EXAMPLE" in v["labels"]
    dv = v["test"]["strategy"]["data_validity"]
    assert dv["inactive_listings_coverage_declared"] is False and dv["survivorship_bias_free"] is False


def test_declared_coverage_carries_into_the_result(world):
    w, lab = world
    eid = P.run_all(S, w, lab, parameter_grid={"top_n": [2]})
    v = S.run_test(lab, w.store, eid)
    assert v["test"]["strategy"]["data_validity"]["inactive_listings_coverage_declared"] is True and "SURVIVORSHIP_COVERAGE_NOT_DECLARED" not in v["labels"]


# ---- F9 --------------------------------------------------------------------------------------------------------------------------------------
def test_an_ended_listing_that_is_not_delisted_is_not_written_off(world):
    w, _ = world
    _, data, _ = ev_of(w)
    lst = data.reg_archive.listings[W.lid("DEL")]
    assert data.delist_date(W.lid("DEL")) == lst.valid_to.isoformat()
    data.reg_archive.listings[W.lid("DEL")] = dataclasses.replace(lst, market_status=MarketStatus.ACTIVE)
    with pytest.raises(LabError) as exc:
        data.delist_date(W.lid("DEL"))
    assert exc.value.code == "LISTING_ENDED_WITHOUT_DELISTING_STATUS"


# ---- F11 / F12 -------------------------------------------------------------------------------------------------------------------------------
def test_grid_keys_that_do_nothing_or_collapse_are_refused():
    with pytest.raises(ValueError, match="paper simulation holds"):
        ExperimentSpec(**P.lab_spec(parameter_grid={"top_n": [2], "holding_horizon_sessions": [5, 10]}))
    with pytest.raises(ValueError, match="whole numbers"):
        ExperimentSpec(**P.lab_spec(parameter_grid={"top_n": [2, 2.5]}))
    assert len(S.expand_grid({"top_n": [2, 2.0, 3]})) == 2


def test_a_wiped_out_book_is_a_minus_100_percent_result_not_an_exception():
    assert stats.returns_from_equity([100.0, 0.0, 0.0]) == [-1.0, 0.0]
    with pytest.raises(ValueError):
        stats.returns_from_equity([100.0, -1.0])
    series = {"X": [(100, 100), (100, 100), (100, 100), (100, 100), (100, 100)]}
    env = O.world(5, series, delist_on={"X": "2026-01-08"})
    out = simulate(env, [O.decision(env, 0, [("X", 1)])], O.cost(), O.rule(), "t")
    eq = [float(c["equity"]) for c in out["curve"]]
    assert eq[-1] == 0.0 and stats.total_return(eq)["value"] == -1.0 and stats.max_drawdown(eq)["depth"] == -1.0


def test_a_test_that_cannot_complete_is_recorded_as_failed_and_consumes_the_single_use(world, monkeypatch):
    w, lab = world
    eid = P.run_all(S, w, lab, parameter_grid={"top_n": [2]})
    monkeypatch.setattr(S, "detail_report", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    v = S.run_test(lab, w.store, eid)
    assert v["state"] == "TEST_EVALUATED" and v["test"]["status"] == "FAILED" and v["test"]["primary_value"] is None and v["test"]["result_hash"]
    again = S.run_test(lab, w.store, eid)
    assert again["test_already_evaluated"] is True and again["test"]["status"] == "FAILED"


def test_trials_that_cannot_host_enough_rebalances_in_the_test_window_are_rejected_at_lock(world):
    w, lab = world
    eid = S.register(lab, w.store, spec_of(parameter_grid={"top_n": [2], "every_n_sessions": [5, 30]}))["experiment_id"]
    v = S.lock(lab, w.store, eid)
    assert any(t["status"] == "REJECTED" and t["reason"] == "TOO_FEW_REBALANCES_IN_SEGMENT" for t in v["trials"]) and v["manifest"]["trial_count"] == 1


# ---- saved staleness -------------------------------------------------------------------------------------------------------------------------
def test_a_saved_generation_is_not_reused_indefinitely(tmp_path):
    w = P.saved_world(tmp_path)
    s = S.validate_spec(spec_of(signal={"op": "saved", "field": "composite_score"}, saved_method_id="legacy_v1"))
    data = S.open_data(w.store, s)
    sched = data.schedule(W.DAYS[P.START], W.DAYS[P.END])
    base = W.D + 3 - P.START
    assert data.snapshot(sched[base + 5].close_utc + timedelta(minutes=60)).state == "OK"
    stale = data.snapshot(sched[base + 15].close_utc + timedelta(minutes=60))
    assert stale.state == "BLOCKED" and any(g["reason"] == "SAVED_GENERATION_STALE" for g in stale.gaps)
