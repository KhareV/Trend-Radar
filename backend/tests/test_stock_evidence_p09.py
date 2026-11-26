"""P09 acceptance: evidence, risk, transitions and 2-5 listing comparison over real pinned synthetic generations."""
from __future__ import annotations

from copy import deepcopy
import json
from math import sqrt

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.analytics.evidence_contracts import ComparisonEnvelope, StockEvidenceEnvelope
from app.analytics.stock_evidence import comparison, evidence
from app.main import app
from app.quant.methods import FACTOR_IDS, LEGACY_V1
from app.scans.generations import artifacts
from app.serving.service import ServingError
from tests.p09_fixture import AT, SESSIONS, closes_from, publish
from tests.test_serving_p05 import fixture_store  # noqa: F401  (pytest fixture)


def get(store, pin, listing="NSE:AAA", previous=None):
    result = evidence(store, listing, pin.scan_run_id, pin.manifest_digest,
                      previous.scan_run_id if previous else None, previous.manifest_digest if previous else None)
    StockEvidenceEnvelope.model_validate(result)          # the typed OpenAPI contract accepts the real response
    return result["data"]


def metrics(data):
    return {m["name"]: m for m in data["risk"]["metrics"]}


def trend_closes(number=0, at=AT):
    return np.array(closes_from("trend", at + 1, phase=number * 3))


def test_contract_identity_and_context_tabs_are_honest(fixture_store):
    data = get(fixture_store, publish(fixture_store, "contract"))
    assert data["identity"]["ticker"] == "AAA" and data["identity"]["identity_state"] == "FIXTURE_LINK"
    assert data["identity"]["sector_id"] == "TECH" and data["identity"]["raw_sector_label"] == "Synthetic raw sector"
    assert get(fixture_store, publish(fixture_store, "contract-2", listings=("NSE:AAA", "NSE:BBB")), "NSE:BBB")["identity"]["identity_state"] == "UNRESOLVED"
    assert {tab["tab_id"]: tab["state"] for tab in data["context_tabs"]} == {
        "financials": "NOT_CONNECTED", "events": "NOT_CONNECTED", "monitoring": "NOT_CONNECTED", "assistant": "NOT_CONNECTED"}
    assert "DESCRIPTIVE_NOT_PREDICTIVE" in data["warnings"]
    assert "not a forecast, price target, stop-loss, position size or recommendation" in data["setup"]["disclaimer"]
    # Everything except the explicit negation must be free of predictive or prescriptive language.
    text = json.dumps({**data, "setup": {**data["setup"], "disclaimer": ""}}).lower()
    assert not any(word in text for word in ("buy ", "sell ", "price target", "will rise", "guaranteed", "safe stock"))


def test_legacy_factor_contributions_recompute_exactly_from_the_frozen_method(fixture_store):
    data = get(fixture_store, publish(fixture_store, "legacy"))
    legacy = data["legacy_score"]
    assert legacy["status"] == "AVAILABLE" and legacy["reproduces_published"] is True
    weights = {key: LEGACY_V1.factor_weights[key] for key in FACTOR_IDS}
    by_id = {line["factor_id"]: line for line in data["factors"]}
    # Independent recomputation: weight x sub-score, 4-decimal contributions, composite rounded to 2 decimals.
    consumed = lambda key: by_id[key]["legacy"]["score"] if by_id[key]["legacy"]["score"] is not None else by_id[key]["legacy"]["stand_in_score"]
    total = sum(weights[key] * consumed(key) for key in FACTOR_IDS)
    assert legacy["recomputed_total"] == pytest.approx(round(min(max(total, 0), 100), 2), abs=1e-9)
    assert legacy["published_composite"] == legacy["recomputed_total"]
    assert sum(by_id[key]["legacy"]["contribution"] for key in FACTOR_IDS) == pytest.approx(legacy["contribution_sum"], abs=1e-9)
    assert legacy["contribution_sum"] + legacy["residual"] == pytest.approx(legacy["recomputed_total"], abs=1e-9)
    assert sum(weights.values()) == pytest.approx(1.0)


def test_missing_factor_never_appears_as_a_verified_positive(fixture_store):
    data = get(fixture_store, publish(fixture_store, "missing"))
    by_id = {line["factor_id"]: line for line in data["factors"]}
    assert by_id["vcp"]["legacy"]["state"] == "MISSING" and by_id["vcp"]["legacy"]["counted_as"] == "NEUTRAL_FALLBACK"
    assert by_id["vcp"]["legacy"]["score"] is None and by_id["vcp"]["legacy"]["stand_in_score"] == 50.0      # never presented as an observed score
    assert by_id["vcp"]["legacy"]["contribution"] == pytest.approx(LEGACY_V1.factor_weights["vcp"] * 50.0)
    assert data["legacy_score"]["neutral_fallback_weight"] == pytest.approx(LEGACY_V1.factor_weights["vcp"])
    assert by_id["rs_rank"]["legacy"]["counted_as"] == "OBSERVED"
    for factor in ("vcp", "adx"):                                    # candidate shadow method: absent, never a number
        line = by_id[factor]["candidate"]
        assert line["state"] == "MISSING_INPUT" and line["score"] is None and line["contribution"] is None and line["reason"]


def test_candidate_shadow_attribution_total_matches_independent_calculation(fixture_store):
    data = get(fixture_store, publish(fixture_store, "candidate"))
    candidate = data["candidate_score"]
    assert candidate["status"] == "SHADOW_DISABLED" and candidate["published"] is False
    weights = {key: LEGACY_V1.factor_weights[key] for key in FACTOR_IDS}
    valid = [key for key in FACTOR_IDS if key not in ("vcp", "adx")]
    eligible = sum(weights[key] for key in valid)
    assert candidate["eligible_weight"] == pytest.approx(eligible) and candidate["eligible"] is True
    expected = sum(weights[key] / eligible * (40.0 + FACTOR_IDS.index(key) * 5) for key in valid)
    assert candidate["total_score"] == pytest.approx(round(expected, 2), abs=1e-9)
    by_id = {line["factor_id"]: line["candidate"] for line in data["factors"]}
    assert sum(by_id[key]["contribution"] for key in valid) + candidate["rounding_residual"] == pytest.approx(candidate["total_score"], abs=1e-6)
    assert set(candidate["missing_factors"]) == {"vcp", "adx"}
    assert by_id["rs_rank"]["lookback_sessions"] == 253 and by_id["rs_rank"]["input_digest"] and by_id["rs_rank"]["cohort_digest"]
    assert data["legacy_score"]["method_id"] == "legacy_v1" and candidate["method_id"] == "candidate_coverage_v1"


@pytest.mark.parametrize("mutation,code", [
    (lambda v: v["candidate"]["NSE:AAA"][0].update(available_at="2999-01-01T00:00:00+00:00"), "future-known"),
    (lambda v: [row.update(scan_run_id="another-run") for row in v["candidate"]["NSE:AAA"]], "foreign run"),
    (lambda v: v["candidate"]["NSE:AAA"][0].update(score=140.0), "score out of range"),
])
def test_invalid_candidate_evidence_is_withheld_not_scored(fixture_store, mutation, code):
    data = get(fixture_store, publish(fixture_store, f"invalid-{code}", p09_transform=mutation))
    assert data["candidate_score"]["status"] == "INVALID_EVIDENCE" and data["candidate_score"]["total_score"] is None
    assert data["evidence_state"]["listing_candidate_factors"] == "INVALID"
    assert data["legacy_score"]["status"] == "AVAILABLE"            # the unaffected method still reports


def test_risk_metrics_match_independent_numpy_oracle(fixture_store):
    data = get(fixture_store, publish(fixture_store, "oracle"))
    m = metrics(data)
    closes = trend_closes()
    returns = np.diff(closes) / closes[:-1]
    assert m["volatility_63"]["value"] == pytest.approx(float(np.std(returns[-63:], ddof=1) * np.sqrt(252)), rel=1e-10)
    assert m["volatility_252"]["value"] == pytest.approx(float(np.std(returns[-252:], ddof=1) * np.sqrt(252)), rel=1e-10)
    window = closes[-252:]
    assert m["max_drawdown_252"]["value"] == pytest.approx(float(np.min(window / np.maximum.accumulate(window) - 1)), rel=1e-10)
    assert m["current_drawdown_252"]["value"] == pytest.approx(float(window[-1] / window.max() - 1), rel=1e-10)
    bench = np.array(closes_from("bench", AT + 1, base=1000.0))
    stock_r, bench_r = returns[-252:], (np.diff(bench) / bench[:-1])[-252:]
    assert m["beta_252"]["value"] == pytest.approx(float(np.cov(stock_r, bench_r, ddof=1)[0, 1] / np.var(bench_r, ddof=1)), rel=1e-9)
    assert m["correlation_252"]["value"] == pytest.approx(float(np.corrcoef(stock_r, bench_r)[0, 1]), rel=1e-9)
    assert m["beta_252"]["observations"] == 252 and m["beta_252"]["benchmark_id"] == "NIFTY_500"
    assert m["ma50_distance"]["value"] == pytest.approx(float(closes[-1] / closes[-50:].mean() - 1), rel=1e-10)
    assert m["ma200_distance"]["value"] == pytest.approx(float(closes[-1] / closes[-200:].mean() - 1), rel=1e-10)
    unavailable = {k: v["reason"] for k, v in m.items() if v["status"] != "AVAILABLE"}
    # The fixture's opening gaps are all positive, so there is no "largest down gap" to report.
    assert unavailable == {"estimated_turnover_20": "ADJUSTED_PRICE_BASIS_TURNOVER_UNSUPPORTED", "largest_down_gap_126": "NO_DOWN_GAP_IN_WINDOW"}


def test_gap_and_liquidity_metrics_match_independent_counts(fixture_store):
    data = get(fixture_store, publish(fixture_store, "gaps"))
    m = metrics(data)
    bars = data["price_series"]["bars"]
    last = bars[-127:]
    gaps = [last[i]["open"] / last[i - 1]["close"] - 1 for i in range(1, 127)]
    assert m["gap_frequency_126"]["value"] == pytest.approx(sum(1 for g in gaps if abs(g) >= 0.02) / 126)
    assert m["largest_up_gap_126"]["value"] == pytest.approx(max(gaps)) and min(gaps) > 0
    assert m["largest_down_gap_126"]["value"] is None and m["largest_down_gap_126"]["reason"] == "NO_DOWN_GAP_IN_WINDOW"
    volumes = [bar["volume"] for bar in bars[-20:]]
    assert m["average_volume_20"]["value"] == pytest.approx(sum(volumes) / 20)
    assert m["zero_volume_sessions_20"]["value"] == 0
    # The default fixture basis is reconstructed (adjusted): traded value is withheld, not approximated.
    assert m["estimated_turnover_20"]["value"] is None and m["estimated_turnover_20"]["reason"] == "ADJUSTED_PRICE_BASIS_TURNOVER_UNSUPPORTED"


def test_zero_volume_sessions_and_raw_basis_turnover(fixture_store):
    def zero_last_three(_, bars):
        for bar in bars[-3:]:
            bar["volume"] = 0
        return bars
    pin = publish(fixture_store, "zero-volume", basis="RAW", chart_transform=zero_last_three)
    m = metrics(get(fixture_store, pin))
    assert m["zero_volume_sessions_20"]["value"] == 3
    closes = trend_closes()[-20:]
    volumes = [1000 + (i % 7) * 10 for i in range(AT - 19, AT + 1)]
    volumes[-3:] = [0, 0, 0]
    expected = 0.0
    for close, volume in zip(closes, volumes):
        expected += (close * volume) / 20
    assert m["estimated_turnover_20"]["value"] == expected                    # bit-identical accumulation to the P08 field
    assert m["average_volume_20"]["value"] == pytest.approx(sum(volumes) / 20)


def test_constant_series_is_zero_risk_with_undefined_correlation(fixture_store):
    m = metrics(get(fixture_store, publish(fixture_store, "constant", kinds={"NSE:AAA": "constant"})))
    assert m["volatility_252"]["value"] == 0.0 and m["max_drawdown_252"]["value"] == 0.0 and m["ma50_distance"]["value"] == 0.0
    assert m["beta_252"]["value"] == 0.0
    assert m["correlation_252"]["value"] is None and m["correlation_252"]["reason"] == "ZERO_VARIANCE"


def test_missing_benchmark_withholds_only_benchmark_metrics(fixture_store):
    data = get(fixture_store, publish(fixture_store, "no-benchmark", benchmark=None))
    m = metrics(data)
    assert data["risk"]["benchmark"]["state"] == "UNAVAILABLE" and data["risk"]["status"] == "PARTIAL"
    for name in ("beta_252", "correlation_252"):
        assert m[name]["value"] is None and m[name]["reason"] == "NO_PINNED_BENCHMARK_SERIES"
    assert m["volatility_252"]["status"] == "AVAILABLE"


def test_nonaligned_benchmark_sessions_are_never_bridged(fixture_store):
    missing = {SESSIONS[AT - 40].isoformat(), SESSIONS[AT - 100].isoformat(), SESSIONS[AT - 160].isoformat()}
    m = metrics(get(fixture_store, publish(fixture_store, "nonaligned", bench_missing=missing)))
    closes = trend_closes()
    bench = np.array(closes_from("bench", AT + 1, base=1000.0))
    window = range(AT - 251, AT + 1)
    stock_r, bench_r = [], []
    for i in window:
        if SESSIONS[i].isoformat() in missing or SESSIONS[i - 1].isoformat() in missing:
            continue                                                       # no benchmark return across a gap
        stock_r.append(closes[i] / closes[i - 1] - 1)
        bench_r.append(bench[i] / bench[i - 1] - 1)
    assert m["beta_252"]["observations"] == len(stock_r) == 252 - 6
    assert m["beta_252"]["value"] == pytest.approx(float(np.cov(stock_r, bench_r, ddof=1)[0, 1] / np.var(bench_r, ddof=1)), rel=1e-9)


def test_split_distorted_raw_series_is_withheld_and_undeclared_actions_are_not_assumed_absent(fixture_store):
    def halve(_, bars):
        cut = AT - 30
        for index, bar in enumerate(bars):
            if index >= cut:
                for field in ("open", "high", "low", "close"):
                    bar[field] /= 2
        return bars
    action = {"NSE:AAA": [{"action_type": "SPLIT", "ex_date": SESSIONS[AT - 30].isoformat(), "ratio": "2"}]}
    m = metrics(get(fixture_store, publish(fixture_store, "raw-split", basis="RAW", actions=action, chart_transform=halve)))
    for name in ("volatility_63", "volatility_252", "max_drawdown_252", "gap_frequency_126", "ma50_distance", "ma200_distance", "beta_252"):
        assert m[name]["value"] is None and m[name]["reason"] == "RAW_BASIS_CORPORATE_ACTION_IN_WINDOW", name
    assert m["average_volume_20"]["status"] == "AVAILABLE"                  # the split precedes the 20-session window
    assert m["estimated_turnover_20"]["status"] == "AVAILABLE"              # traded value is split-invariant on raw prices
    undeclared = metrics(get(fixture_store, publish(fixture_store, "raw-undeclared", basis="RAW", known_through=None)))
    assert undeclared["volatility_252"]["reason"] == "RAW_BASIS_ACTIONS_UNDECLARED"
    assert undeclared["estimated_turnover_20"]["reason"] == "RAW_BASIS_ACTIONS_UNDECLARED"


def test_unexplained_extreme_price_jump_is_not_reported_as_a_return(fixture_store):
    def spike(_, bars):
        for field in ("open", "high", "low", "close"):
            bars[AT - 10][field] *= 12
        return bars
    m = metrics(get(fixture_store, publish(fixture_store, "spike", chart_transform=spike)))
    assert m["volatility_63"]["reason"] == "IMPOSSIBLE_GAP_OR_ACTION_UNVERIFIED" and m["volatility_63"]["value"] is None
    assert m["volatility_252"]["reason"] == "IMPOSSIBLE_GAP_OR_ACTION_UNVERIFIED"


def test_missing_session_makes_windows_unavailable_instead_of_bridged(fixture_store):
    def drop(_, bars):
        del bars[AT - 20]
        return bars
    m = metrics(get(fixture_store, publish(fixture_store, "missing-bar", chart_transform=drop)))
    assert m["volatility_252"]["reason"] == "MISSING_SESSION_BAR" and m["max_drawdown_252"]["reason"] == "MISSING_SESSION_BAR"
    assert m["average_volume_20"]["status"] == "AVAILABLE"                  # the 20-session window ends after the gap


def test_generation_without_p09_artifact_shows_restricted_legacy_panels_without_guessing(fixture_store):
    data = get(fixture_store, publish(fixture_store, "legacy-only", p09=False, benchmark=None))
    assert data["evidence_state"]["artifact"] == "NOT_EXPORTED_FOR_GENERATION" and data["evidence_state"]["messages"]
    assert data["legacy_score"]["status"] == "UNAVAILABLE" and data["legacy_score"]["reason"] == "LEGACY_FACTORS_NOT_EXPORTED"
    assert data["legacy_score"]["published_composite"] is not None            # the P05 headline value is still shown
    assert all(line["legacy"]["state"] == "ABSENT" and line["legacy"]["score"] is None for line in data["factors"])
    assert data["price_basis"] is None and all(x["reason"] == "PRICE_BASIS_UNDECLARED" for k, x in metrics(data).items() if k not in ("beta_252", "correlation_252"))
    assert data["price_series"]["bars"]                                       # chart bars are still the pinned ones, labelled basis-undeclared


# ---- transitions -----------------------------------------------------------------------------
def two_generations(store, *, later_kwargs=None, earlier_kwargs=None):
    earlier = publish(store, "earlier", at=AT - 5, listings=("NSE:AAA", "NSE:BBB", "NSE:CCC"), **(earlier_kwargs or {}))
    later = publish(store, "later", at=AT, listings=("NSE:AAA", "NSE:BBB", "NSE:DDD"), **(later_kwargs or {}))
    return earlier, later


def test_transitions_separate_price_factor_and_membership_changes(fixture_store):
    earlier, later = two_generations(fixture_store, later_kwargs={"scores": {"NSE:AAA": 90.0, "NSE:BBB": 50.0, "NSE:DDD": 10.0}},
                                     earlier_kwargs={"scores": {"NSE:AAA": 30.0, "NSE:BBB": 80.0, "NSE:CCC": 60.0}})
    moves = get(fixture_store, later)["transitions"]
    assert moves["state"] == "AVAILABLE" and moves["baseline"]["scan_run_id"] == earlier.scan_run_id
    assert moves["cohort"]["added"] == 1 and moves["cohort"]["removed"] == 1 and moves["cohort"]["cohort_changed"] is True
    assert moves["cohort"]["listing_in_baseline"] is True and moves["comparable"] is False
    rank = moves["rank_change"]
    # AAA: before 30 vs {80, 60} => rank 3 of 3; now 90 vs {50, 10} => rank 1 of 3.
    assert (rank["rank_before"], rank["rank_now"], rank["improvement"]) == (3, 1, 2)
    assert rank["cohort_size_before"] == rank["cohort_size_now"] == 3
    assert moves["score_change"]["change"] == pytest.approx(60.0)
    movement = moves["price_movement"]
    closes_then, closes_now = trend_closes(at=AT - 5), trend_closes()
    assert movement["status"] == "AVAILABLE" and movement["change_fraction"] == pytest.approx(closes_now[-1] / closes_then[-1] - 1)
    assert any("cohort" in note.lower() for note in moves["notes"])


def test_rank_change_reports_cohort_size_when_membership_differs(fixture_store):
    earlier = publish(fixture_store, "e2", at=AT - 5, listings=("NSE:AAA", "NSE:BBB"), scores={"NSE:AAA": 70.0, "NSE:BBB": 60.0})
    later = publish(fixture_store, "l2", at=AT, listings=("NSE:AAA", "NSE:BBB", "NSE:CCC", "NSE:DDD"),
                    scores={"NSE:AAA": 70.0, "NSE:BBB": 60.0, "NSE:CCC": 80.0, "NSE:DDD": 90.0})
    rank = get(fixture_store, later)["transitions"]["rank_change"]
    assert (rank["rank_before"], rank["rank_now"]) == (1, 3) and rank["improvement"] == -2
    assert (rank["cohort_size_before"], rank["cohort_size_now"]) == (2, 4)
    assert rank["top_share_before"] == 0.5 and rank["top_share_now"] == 0.75           # same score, different standing
    assert earlier.scan_run_id != later.scan_run_id


def test_factor_and_rule_transitions_are_declared_rule_changes(fixture_store):
    def weaken(value):
        value["legacy"]["NSE:AAA"]["rs_rank"]["score"] = 5.0
    def crash(_, bars):
        for index in range(len(bars) - 8, len(bars)):
            for field in ("open", "high", "low", "close"):
                bars[index][field] *= 0.5
        return bars
    earlier, later = two_generations(fixture_store, later_kwargs={"p09_transform": weaken, "chart_transform": crash})
    moves = get(fixture_store, later)["transitions"]
    change = next(item for item in moves["factor_changes"] if item["factor_id"] == "rs_rank")
    assert change["after_score"] == 5.0 and change["change"] == pytest.approx(5.0 - change["before_score"])
    assert {t["criterion_id"] for t in moves["rule_transitions"]} >= {"above_ma50", "close_below_ma50"}
    transition = next(t for t in moves["rule_transitions"] if t["criterion_id"] == "close_below_ma50")
    assert (transition["before"], transition["after"]) == ("NOT_TRIGGERED", "TRIGGERED")


def test_price_basis_change_between_generations_is_not_stitched(fixture_store):
    earlier, later = two_generations(fixture_store, earlier_kwargs={"basis": "VENDOR_ADJUSTED"})
    movement = get(fixture_store, later)["transitions"]["price_movement"]
    assert movement["status"] == "UNAVAILABLE" and movement["reason"] == "PRICE_BASIS_OR_VINTAGE_MISMATCH" and movement["change_fraction"] is None


def test_no_prior_generation_and_invalid_baseline_pins(fixture_store):
    only = publish(fixture_store, "only")
    assert get(fixture_store, only)["transitions"] == {**get(fixture_store, only)["transitions"], "state": "UNAVAILABLE", "reason": "NO_PRIOR_GENERATION"}
    later = publish(fixture_store, "later-only", at=AT + 2)
    with pytest.raises(ServingError) as caught:                               # baseline must be strictly earlier
        evidence(fixture_store, "NSE:AAA", only.scan_run_id, only.manifest_digest, later.scan_run_id, later.manifest_digest)
    assert caught.value.code == "COMPARISON_REQUIRES_EARLIER_SESSION"
    with pytest.raises(ServingError) as caught:
        evidence(fixture_store, "NSE:AAA", only.scan_run_id, only.manifest_digest, only.scan_run_id, None)
    assert caught.value.code == "COMPARISON_PIN_REQUIRED"


def test_mixed_scan_ids_and_digests_are_rejected(fixture_store):
    first = publish(fixture_store, "mix-a")
    second = publish(fixture_store, "mix-b", at=AT + 1)
    with pytest.raises(ServingError) as caught:
        evidence(fixture_store, "NSE:AAA", first.scan_run_id, second.manifest_digest)
    assert caught.value.status == 503
    with pytest.raises(ServingError) as caught:
        comparison(fixture_store, ["NSE:AAA", "NSE:BBB"], first.scan_run_id, second.manifest_digest)
    assert caught.value.status == 503
    with pytest.raises(ServingError) as caught:
        evidence(fixture_store, "NSE:AAA", "", "")
    assert caught.value.code == "PIN_REQUIRED"


# ---- comparison ------------------------------------------------------------------------------
FIVE = ("NSE:AAA", "NSE:BBB", "NSE:CCC", "NSE:DDD", "NSE:EEE")


def compare(store, pin, ids, sessions=126):
    result = comparison(store, list(ids), pin.scan_run_id, pin.manifest_digest, sessions)
    ComparisonEnvelope.model_validate(result)
    return result["data"]


def test_two_listing_comparison_is_aligned_indexed_and_independent(fixture_store):
    pin = publish(fixture_store, "cmp2", listings=FIVE)
    data = compare(fixture_store, pin, FIVE[:2])
    period = data["aligned_period"]
    assert period["state"] == "AVAILABLE" and period["sessions"] == 126 and period["end"] == SESSIONS[AT].isoformat()
    assert period["start"] == SESSIONS[AT - 125].isoformat() and period["price_basis"] == "RECONSTRUCTED_AS_KNOWN"
    series = data["series"]
    assert series["index_base"] == 100.0 and series["dates"][0] == period["start"] and len(series["dates"]) == 126
    for number, listing in enumerate(FIVE[:2]):
        closes = trend_closes(number)[-126:]
        assert series["values"][listing][0] == 100.0
        assert series["values"][listing][-1] == pytest.approx(closes[-1] / closes[0] * 100, rel=1e-12)
    bench = np.array(closes_from("bench", AT + 1, base=1000.0))[-126:]
    assert series["benchmark_id"] == "NIFTY_500" and series["benchmark_values"][-1] == pytest.approx(bench[-1] / bench[0] * 100)
    rows = {row["metric_id"]: row for row in data["rows"]}
    assert rows["period_return"]["values"]["NSE:AAA"]["value"] == pytest.approx(trend_closes()[-1] / trend_closes()[-126] - 1)
    assert rows["last_price"]["comparable"] is False and rows["last_price"]["reason"] == "ABSOLUTE_PRICE_LEVELS_NOT_COMPARABLE"
    assert rows["average_volume_20"]["comparable"] is False
    assert data["sector_mix"] == "SINGLE_SECTOR" and data["missing"] == []
    assert any("ranked as better" in note for note in data["notes"])


def test_five_listing_comparison_and_value_parity_with_stock_evidence(fixture_store):
    pin = publish(fixture_store, "cmp5", listings=FIVE)
    data = compare(fixture_store, pin, FIVE)
    assert len(data["listings"]) == 5 and set(data["series"]["values"]) == set(FIVE)
    rows = {row["metric_id"]: row for row in data["rows"]}
    for listing in FIVE:
        single = metrics(get(fixture_store, pin, listing))
        for name in ("volatility_63", "volatility_252", "max_drawdown_252", "beta_252", "ma50_distance", "average_volume_20"):
            assert rows[name]["values"][listing]["value"] == single[name]["value"], (listing, name)       # no second computation path
    assert next(r for r in data["rows"] if r["metric_id"] == "composite_score")["values"]["NSE:EEE"]["value"] == \
        get(fixture_store, pin, "NSE:EEE")["legacy_score"]["published_composite"]


@pytest.mark.parametrize("ids", [["NSE:AAA"], list(FIVE) + ["NSE:FFF"], ["NSE:AAA", "NSE:AAA"], ["NSE:AAA", ""]])
def test_comparison_requires_two_to_five_unique_listings(fixture_store, ids):
    pin = publish(fixture_store, "cmp-bad", listings=FIVE)
    with pytest.raises(ServingError) as caught:
        comparison(fixture_store, ids, pin.scan_run_id, pin.manifest_digest)
    assert caught.value.code == "INVALID_COMPARE_LISTINGS"
    with pytest.raises(ServingError) as caught:
        comparison(fixture_store, list(FIVE[:2]), pin.scan_run_id, pin.manifest_digest, 100)
    assert caught.value.code == "INVALID_COMPARE_WINDOW"


def test_unknown_listing_is_reported_missing_and_a_single_survivor_is_not_a_comparison(fixture_store):
    pin = publish(fixture_store, "cmp-missing", listings=FIVE[:3])
    data = compare(fixture_store, pin, ["NSE:AAA", "NSE:BBB", "NSE:ZZZ"])
    assert data["missing"] == [{"listing_id": "NSE:ZZZ", "reason": "NOT_IN_PINNED_GENERATION"}] and len(data["listings"]) == 2
    one = compare(fixture_store, pin, ["NSE:AAA", "NSE:ZZZ"])
    assert one["aligned_period"]["state"] == "UNAVAILABLE" and one["aligned_period"]["reason"] == "INSUFFICIENT_LISTINGS"
    assert one["series"]["dates"] == [] and one["series"]["values"] == {}


def test_common_sessions_exclude_a_missing_bar_without_synthesizing_it(fixture_store):
    gap_date = SESSIONS[AT - 10].isoformat()
    def drop(listing, bars):
        return [bar for bar in bars if not (listing == "NSE:BBB" and bar["session_date"] == gap_date)]
    pin = publish(fixture_store, "cmp-gap", listings=FIVE[:2], chart_transform=drop)
    data = compare(fixture_store, pin, FIVE[:2])
    assert data["aligned_period"]["sessions"] == 125 and gap_date not in data["series"]["dates"]
    rows = {row["metric_id"]: row for row in data["rows"]}
    assert rows["volatility_252"]["values"]["NSE:BBB"]["reason"] == "MISSING_SESSION_BAR"
    assert rows["volatility_252"]["values"]["NSE:AAA"]["status"] == "AVAILABLE"


def test_benchmark_line_is_withheld_when_not_aligned_and_mixed_sectors_are_labelled(fixture_store):
    gap_date = SESSIONS[AT - 10].isoformat()
    pin = publish(fixture_store, "cmp-bench", listings=FIVE[:2], bench_missing={gap_date}, sectors={"NSE:AAA": "TECH", "NSE:BBB": "BANK"})
    data = compare(fixture_store, pin, FIVE[:2])
    assert data["series"]["benchmark_values"] is None and any("BENCHMARK_NOT_ALIGNED" in note for note in data["notes"])
    assert data["sector_mix"] == "MIXED_SECTORS" and any("cohort-relative" in note for note in data["notes"])


def test_raw_basis_split_makes_comparison_unavailable(fixture_store):
    action = {"NSE:AAA": [{"action_type": "SPLIT", "ex_date": SESSIONS[AT - 30].isoformat(), "ratio": "2"}]}
    pin = publish(fixture_store, "cmp-split", listings=FIVE[:2], basis="RAW", actions=action)
    data = compare(fixture_store, pin, FIVE[:2])
    assert data["aligned_period"]["state"] == "UNAVAILABLE" and data["aligned_period"]["reason"] == "RAW_BASIS_CORPORATE_ACTION_IN_WINDOW"
    assert data["series"]["dates"] == []


# ---- HTTP boundary: default-deny, pinning, typed errors, late revocation ---------------------------
def test_api_default_deny_typed_errors_and_openapi(fixture_store, monkeypatch, tmp_path):
    client = ops_client(app, tmp_path, monkeypatch)
    pin = publish(fixture_store, "api", listings=FIVE[:2])
    query = f"scan_run_id={pin.scan_run_id}&manifest_sha256={pin.manifest_digest}"
    ok = client.get(f"/api/v2/stocks/NSE:AAA/evidence?{query}")
    assert ok.status_code == 200 and StockEvidenceEnvelope.model_validate(ok.json())
    assert client.get(f"/api/v2/compare?listing_ids=NSE:AAA,NSE:BBB&{query}").status_code == 200
    assert client.get(f"/api/v2/stocks/NSE:NOPE/evidence?{query}").json()["detail"] == {"schema_version": "P05_V1", "code": "LISTING_NOT_FOUND"}
    assert client.get("/api/v2/stocks/NSE:AAA/evidence").status_code == 422
    assert client.get(f"/api/v2/compare?listing_ids=NSE:AAA&{query}").json()["detail"]["code"] == "INVALID_COMPARE_LISTINGS"
    assert client.get(f"/api/v2/compare?listing_ids={'a,' * 600}&{query}").json()["detail"]["code"] == "INVALID_COMPARE_LISTINGS"
    paths = app.openapi()["paths"]
    for path in ("/api/v2/stocks/{listing_id}/evidence", "/api/v2/compare"):
        assert {"200", "403", "404", "422", "503"} <= paths[path]["get"]["responses"].keys()
    monkeypatch.delenv("TR_SERVING_FIXTURE_MODE")
    for url in (f"/api/v2/stocks/NSE:AAA/evidence?{query}", f"/api/v2/compare?listing_ids=NSE:AAA,NSE:BBB&{query}"):
        denied = client.get(url)
        assert denied.status_code == 403 and denied.json()["detail"]["code"] == "RIGHTS_BLOCKED"


def test_late_artifact_rights_revocation_is_403_on_both_endpoints(fixture_store, tmp_path, monkeypatch):
    client = ops_client(app, tmp_path, monkeypatch)
    pin = publish(fixture_store, "revoke", listings=FIVE[:2])
    query = f"scan_run_id={pin.scan_run_id}&manifest_sha256={pin.manifest_digest}"
    with fixture_store.engine.begin() as conn:
        conn.execute(update(artifacts).where(artifacts.c.scan_run_id == pin.scan_run_id, artifacts.c.path == "p09/evidence.json").values(rights_class="UNKNOWN"))
    for url in (f"/api/v2/stocks/NSE:AAA/evidence?{query}", f"/api/v2/compare?listing_ids=NSE:AAA,NSE:BBB&{query}"):
        response = client.get(url)
        assert response.status_code == 403 and response.json()["detail"]["code"] == "RIGHTS_BLOCKED"


@pytest.mark.parametrize("path,mutate,code", [
    ("p09/evidence.json", lambda v: v.update(rights_mode="PUBLIC"), "INVALID_P09_EVIDENCE"),
    ("p09/evidence.json", lambda v: v.update(chart_price_basis="GUESSED"), "INVALID_P09_EVIDENCE"),
    ("p09/evidence.json", lambda v: v["legacy"]["NSE:AAA"]["rs_rank"].update(score=250), "INVALID_P09_EVIDENCE"),
    ("p09/benchmark.json", lambda v: v["bars"].append({"session_date": "2999-01-01", "close": 1.0}), "FUTURE_BENCHMARK_EVIDENCE"),
    ("p09/benchmark.json", lambda v: v["bars"].append({"session_date": SESSIONS[0].isoformat(), "close": 1.0}), "INVALID_P09_BENCHMARK"),
    ("p09/benchmark.json", lambda v: v["bars"][0].update(close=0), "INVALID_P09_BENCHMARK"),
])
def test_malformed_or_future_artifacts_fail_closed_with_typed_codes(fixture_store, path, mutate, code):
    def tamper(value, target=path):
        mutate(value)
    if path == "p09/evidence.json":
        pin = publish(fixture_store, f"bad-{code}-{len(path)}", p09_transform=tamper)
    else:
        pin = publish(fixture_store, f"bad-{code}-b")
        # Re-stage is impossible after publication; build a second run whose benchmark artifact is tampered pre-validation.
        from tests.p09_fixture import OWNER
        run = fixture_store.create_run(idempotency_key="tampered-bench", owner_id=OWNER, universe_revision_id="tb",
                                       session_date=SESSIONS[AT], expected_listings=("NSE:AAA",), provider_vintages={})
        fixture_store.transition(run, OWNER, "INGESTING"); fixture_store.transition(run, OWNER, "CALCULATING")
        fixture_store.record_member(run, OWNER, "NSE:AAA", "VALID", "FIXTURE"); fixture_store.transition(run, OWNER, "STAGING")
        fixture_store.stage_payload(run, OWNER, "NSE:AAA", {"listing_id": "NSE:AAA", "ticker": "AAA", "rights_mode": "SYNTHETIC_ONLY",
                                                           "chart": [], "composite_score": 1.0})
        closes = closes_from("bench", AT + 1, base=1000.0)
        value = {"schema_version": "P09_BENCHMARK_SERIES_V1", "rights_mode": "SYNTHETIC_ONLY", "listing_or_index_id": "NIFTY_500",
                 "source": "SYNTHETIC_FIXTURE", "market": "NSE", "currency": "INR",
                 "bars": [{"session_date": SESSIONS[i].isoformat(), "close": closes[i]} for i in range(AT + 1)]}
        mutate(value)
        fixture_store.stage_artifact(run, OWNER, "p09/benchmark.json", json.dumps(value).encode())
        fixture_store.validate(run, OWNER)
        pin = fixture_store.publish(run, OWNER, expected_pointer_version=fixture_store.pin().pointer_version)
    with pytest.raises(ServingError) as caught:
        evidence(fixture_store, "NSE:AAA", pin.scan_run_id, pin.manifest_digest)
    assert caught.value.code == code and caught.value.status == 503


# ---- independent-review regressions (stale charts, contradictions, guards, baseline ordering) ----------------
def drop_last_three(listing, bars):
    return bars[:-3] if listing == "NSE:AAA" else bars


def test_stale_chart_is_flagged_and_never_used_as_current(fixture_store):
    pin = publish(fixture_store, "stale-chart", chart_transform=drop_last_three, listings=FIVE[:2])
    data = get(fixture_store, pin)
    series = data["price_series"]
    assert series["state"] == "STALE" and series["reason"] == "CHART_ENDS_BEFORE_AS_OF_SESSION"
    assert series["last_bar_date"] == SESSIONS[AT - 3].isoformat() and series["as_of_session_date"] == SESSIONS[AT].isoformat()
    assert "CHART_ENDS_BEFORE_AS_OF_SESSION" in data["warnings"]
    assert all(m["status"] == "UNAVAILABLE" and m["reason"] == "CHART_ENDS_BEFORE_AS_OF_SESSION" for m in data["risk"]["metrics"])
    assert data["setup"]["criteria"][2]["status"] == "UNKNOWN"
    comparison_data = compare(fixture_store, pin, FIVE[:2])
    assert comparison_data["aligned_period"]["state"] == "UNAVAILABLE"
    assert comparison_data["aligned_period"]["reason"] == "CHART_ENDS_BEFORE_AS_OF_SESSION"
    assert any("STALE_CHART_BEFORE_ASOF" in note for note in comparison_data["notes"]) and comparison_data["series"]["dates"] == []


def test_headline_price_that_disagrees_with_the_chart_close_is_flagged(fixture_store):
    data = get(fixture_store, publish(fixture_store, "price-mismatch", last_prices={"NSE:AAA": 9999.0}))
    assert data["price_series"]["last_price_matches_chart_close"] is False and "LAST_PRICE_DISAGREES_WITH_CHART_CLOSE" in data["warnings"]
    assert get(fixture_store, publish(fixture_store, "price-match"))["price_series"]["last_price_matches_chart_close"] is True


def test_published_composite_that_does_not_reproduce_is_a_mismatch_everywhere(fixture_store):
    pin = publish(fixture_store, "mismatch", listings=FIVE[:2], scores={"NSE:AAA": 99.0})
    data = get(fixture_store, pin)
    legacy = data["legacy_score"]
    assert legacy["status"] == "MISMATCH" and legacy["reason"] == "PUBLISHED_COMPOSITE_NOT_REPRODUCED" and legacy["reproduces_published"] is False
    assert legacy["published_composite"] == 99.0 and legacy["recomputed_total"] != 99.0
    assert "PUBLISHED_COMPOSITE_NOT_REPRODUCED" in data["warnings"]
    rows = {row["metric_id"]: row for row in compare(fixture_store, pin, FIVE[:2])["rows"]}
    assert rows["composite_score"]["values"]["NSE:AAA"] == {"value": None, "status": "UNAVAILABLE", "reason": "PUBLISHED_COMPOSITE_NOT_REPRODUCED"}
    assert rows["composite_score"]["values"]["NSE:BBB"]["status"] == "AVAILABLE"


@pytest.mark.parametrize("mutate,check", [
    (lambda v: v["legacy"]["NSE:AAA"]["trend_template"].update(score=22.0), "trend_template"),      # flag True needs all 8 criteria = 100
    (lambda v: v["legacy"]["NSE:AAA"]["rs_rank"].update(score=3.0), "rs_rank"),                       # (60 - 1) / 98 x 100 expected
    (lambda v: v["legacy"]["NSE:AAA"]["vcp"].update(score=40.0, state="VALID"), "vcp"),              # detected False needs score 0
])
def test_headline_flags_that_contradict_their_factor_rows_are_not_evidence(fixture_store, mutate, check):
    data = get(fixture_store, publish(fixture_store, f"headline-{check}", p09_transform=mutate))
    assert data["legacy_score"]["headline_contradictions"] == [check] and data["legacy_score"]["status"] == "MISMATCH"
    criteria = {c["criterion_id"]: c for c in data["setup"]["criteria"]}
    if check in criteria:
        assert criteria[check]["status"] == "UNKNOWN" and "HEADLINE_FACTOR_CONTRADICTION" in criteria[check]["evidence"]


def test_consistent_fixture_has_no_headline_contradictions(fixture_store):
    for listing in ("NSE:AAA", "NSE:BBB"):
        data = get(fixture_store, publish(fixture_store, f"consistent-{listing}", listings=("NSE:AAA", "NSE:BBB")), listing)
        assert data["legacy_score"]["headline_contradictions"] == [] and data["legacy_score"]["status"] == "AVAILABLE"


def test_period_return_and_series_withhold_an_impossible_jump(fixture_store):
    def spike(listing, bars):
        if listing == "NSE:AAA":
            for field in ("open", "high", "low", "close"):
                bars[AT - 40][field] *= 12
        return bars
    data = compare(fixture_store, publish(fixture_store, "cmp-spike", listings=FIVE[:2], chart_transform=spike), FIVE[:2])
    rows = {row["metric_id"]: row for row in data["rows"]}
    assert rows["period_return"]["values"]["NSE:AAA"]["reason"] == "IMPOSSIBLE_GAP_OR_ACTION_UNVERIFIED"
    assert rows["period_return"]["values"]["NSE:BBB"]["status"] == "AVAILABLE"
    assert "NSE:AAA" not in data["series"]["values"] and "NSE:BBB" in data["series"]["values"]
    assert any("SERIES_WITHHELD_IMPOSSIBLE_GAP" in note for note in data["notes"])


def test_stale_or_sparse_benchmark_cannot_report_a_current_beta(fixture_store):
    ended = {SESSIONS[i].isoformat() for i in range(AT - 150, AT + 1)}
    m = metrics(get(fixture_store, publish(fixture_store, "bench-ends", bench_missing=ended)))
    assert m["beta_252"]["value"] is None and m["beta_252"]["reason"] == "LATEST_SESSION_NOT_ALIGNED"
    sparse = {SESSIONS[i].isoformat() for i in range(AT - 250, AT - 100)}
    m = metrics(get(fixture_store, publish(fixture_store, "bench-sparse", bench_missing=sparse)))
    assert m["beta_252"]["value"] is None and m["beta_252"]["reason"] == "INSUFFICIENT_ALIGNED_SAMPLES"
    assert m["beta_252"]["detail"]["coverage"] < 0.9 and m["correlation_252"]["value"] is None
    ok = metrics(get(fixture_store, publish(fixture_store, "bench-ok")))
    assert ok["beta_252"]["detail"]["coverage"] == 1.0 and ok["beta_252"]["detail"]["last_pair_date"] == SESSIONS[AT].isoformat()


def test_declared_action_between_generations_blocks_price_movement_on_adjusted_bases(fixture_store):
    action = {"NSE:AAA": [{"action_type": "SPLIT", "ex_date": SESSIONS[AT - 2].isoformat(), "ratio": "2"}]}
    earlier, later = two_generations(fixture_store, later_kwargs={"actions": action})
    movement = get(fixture_store, later)["transitions"]["price_movement"]
    assert movement["status"] == "UNAVAILABLE" and movement["reason"] == "CORPORATE_ACTION_BETWEEN_GENERATIONS"
    assert movement["change_fraction"] is None


def test_declared_action_inside_the_volume_window_is_not_assumed_adjusted(fixture_store):
    action = {"NSE:AAA": [{"action_type": "BONUS", "ex_date": SESSIONS[AT - 5].isoformat(), "ratio": "1"}]}
    m = metrics(get(fixture_store, publish(fixture_store, "adjusted-volume", actions=action)))
    for name in ("average_volume_20", "zero_volume_sessions_20", "estimated_turnover_20"):
        assert m[name]["value"] is None and m[name]["reason"] in {"CORPORATE_ACTION_IN_VOLUME_WINDOW"}, name
    assert m["volatility_252"]["status"] == "AVAILABLE"                   # the vendor/reconstructed price series is declared adjusted


def test_baseline_cannot_be_a_generation_published_after_the_pinned_one(fixture_store):
    later = publish(fixture_store, "published-first", at=AT)
    backfill = publish(fixture_store, "published-second", at=AT - 5)
    moves = get(fixture_store, later)["transitions"]
    assert moves["state"] == "UNAVAILABLE" and moves["reason"] == "NO_PRIOR_GENERATION"
    explicit = get(fixture_store, later, previous=backfill)["transitions"]            # an explicit, visible choice is still allowed
    assert explicit["state"] == "AVAILABLE" and explicit["baseline"]["scan_run_id"] == backfill.scan_run_id


def test_unusable_baseline_degrades_transitions_but_not_the_current_evidence(fixture_store):
    earlier, later = two_generations(fixture_store)
    with fixture_store.engine.begin() as conn:
        conn.execute(update(artifacts).where(artifacts.c.scan_run_id == earlier.scan_run_id, artifacts.c.path == "p09/evidence.json").values(rights_class="UNKNOWN"))
    moves = get(fixture_store, later)["transitions"]
    assert moves["state"] == "UNAVAILABLE" and moves["reason"] == "BASELINE_RIGHTS_BLOCKED" and moves["baseline"] is None
    from app.scans.generations import GenerationPin
    forged = GenerationPin(0, earlier.scan_run_id, "0" * 64)
    assert get(fixture_store, later, previous=forged)["transitions"]["reason"] == "BASELINE_UNAVAILABLE"


def test_unknown_to_known_is_not_reported_as_a_rule_transition(fixture_store):
    def contradict(value):
        value["legacy"]["NSE:AAA"]["trend_template"]["score"] = 22.0          # earlier generation: flag contradicts its row -> UNKNOWN
    earlier, later = two_generations(fixture_store, earlier_kwargs={"p09_transform": contradict})
    ids = {t["criterion_id"] for t in get(fixture_store, later)["transitions"]["rule_transitions"]}
    assert "trend_template" not in ids and "trend_template_fails" not in ids


def test_equal_to_average_is_not_a_triggered_invalidation(fixture_store):
    data = get(fixture_store, publish(fixture_store, "flat", kinds={"NSE:AAA": "constant"}))
    invalid = {c["condition_id"]: c["status"] for c in data["setup"]["invalidations"]}
    assert invalid["close_below_ma50"] == "NOT_TRIGGERED" and invalid["close_below_ma200"] == "NOT_TRIGGERED"
    assert {c["criterion_id"]: c["status"] for c in data["setup"]["criteria"]}["above_ma50"] == "NOT_MET"


def test_comparison_with_a_missing_listing_does_not_claim_a_single_sector(fixture_store):
    pin = publish(fixture_store, "cmp-sector-missing", listings=FIVE[:3])
    data = compare(fixture_store, pin, ["NSE:AAA", "NSE:BBB", "NSE:NOPE"])
    assert data["sector_mix"] == "UNVERIFIED" and any("SECTOR_MIX_UNVERIFIED" in note for note in data["notes"])


def test_ineligible_shadow_score_publishes_no_contributions(fixture_store):
    missing = tuple(f for f in FACTOR_IDS if f not in ("rs_rank", "momentum_12_1"))          # 0.25 + 0.15 = 0.40 < 0.60
    data = get(fixture_store, publish(fixture_store, "ineligible", candidate_missing=missing))
    candidate = data["candidate_score"]
    assert candidate["eligible"] is False and candidate["total_score"] is None and candidate["eligible_weight"] == pytest.approx(0.40)
    assert all(line["candidate"]["contribution"] is None and line["candidate"]["effective_weight"] is None for line in data["factors"])


@pytest.mark.parametrize("mutate", [
    lambda v: v["legacy"].update({"NSE:ZZZ": v["legacy"]["NSE:AAA"]}),
    lambda v: v["candidate"].update({"NSE:ZZZ": []}),
    lambda v: v["identity"].update({"NSE:ZZZ": {}}),
    lambda v: v["corporate_actions"].update({"NSE:ZZZ": []}),
    lambda v: v.update(corporate_actions_known_through="2999-01-01"),
])
def test_evidence_for_unknown_listings_or_future_knowledge_fails_closed(fixture_store, mutate):
    pin = publish(fixture_store, f"keys-{id(mutate)}", p09_transform=mutate)
    with pytest.raises(ServingError) as caught:
        evidence(fixture_store, "NSE:AAA", pin.scan_run_id, pin.manifest_digest)
    assert caught.value.code == "INVALID_P09_EVIDENCE" and caught.value.status == 503


def test_benchmark_with_an_impossible_jump_is_rejected(fixture_store):
    def jump(value):
        value["bars"][100]["close"] *= 10
    pin = publish(fixture_store, "bench-jump", bench_transform=jump)
    with pytest.raises(ServingError) as caught:
        evidence(fixture_store, "NSE:AAA", pin.scan_run_id, pin.manifest_digest)
    assert caught.value.code == "BENCHMARK_IMPOSSIBLE_GAP"


# ---- security-review regressions ----------------------------------------------------------------------
@pytest.mark.parametrize("mutate", [
    lambda v: v["candidate"]["NSE:AAA"][2].update(score=True),                         # bool is not a number
    lambda v: v["candidate"]["NSE:AAA"][2].update(raw_value=10 ** 400),                # would overflow math.isfinite
    lambda v: v["candidate"]["NSE:AAA"][2].update(score=10 ** 400),
    lambda v: v["candidate"]["NSE:AAA"][0].update(price_basis=5),                      # wrong type on a non-numeric field
    lambda v: v["candidate"]["NSE:AAA"][0].update(unexpected_field=1),                 # widening the schema
    lambda v: v["candidate"]["NSE:AAA"][0].update(factor_id="x" * 500),
    lambda v: v["candidate"]["NSE:AAA"].extend([dict(v["candidate"]["NSE:AAA"][0]) for _ in range(11)]),
])
def test_malformed_shadow_rows_are_typed_errors_never_untyped_500s(fixture_store, mutate, tmp_path, monkeypatch):
    pin = publish(fixture_store, f"bad-shadow-{id(mutate)}", listings=FIVE[:2], p09_transform=mutate)
    response = ops_client(app, tmp_path, monkeypatch, raise_server_exceptions=False).get(
        f"/api/v2/stocks/NSE:AAA/evidence?scan_run_id={pin.scan_run_id}&manifest_sha256={pin.manifest_digest}")
    assert response.status_code == 503, response.text
    assert response.json()["detail"] == {"schema_version": "P05_V1", "code": "INVALID_P09_EVIDENCE"}


def test_semantically_invalid_shadow_row_still_degrades_only_the_shadow_panel(fixture_store):
    data = get(fixture_store, publish(fixture_store, "semantic-shadow", p09_transform=lambda v: v["candidate"]["NSE:AAA"][2].update(score=140.0)))
    assert data["candidate_score"]["status"] == "INVALID_EVIDENCE" and data["legacy_score"]["status"] == "AVAILABLE"
    assert data["risk"]["status"] in {"AVAILABLE", "PARTIAL"}


@pytest.mark.parametrize("url", [
    "/api/v2/stocks/NSE:AAA/evidence",                                  # missing required parameters
    "/api/v2/stocks/NSE:AAA/evidence?scan_run_id=x&manifest_sha256=y&compare_run_id=z",
    "/api/v2/compare",
    "/api/v2/compare?listing_ids=a,b&scan_run_id=x&manifest_sha256=y&sessions=abc",
    "/api/v2/compare?listing_ids=a,,b&scan_run_id=x&manifest_sha256=y",
    "/api/v2/compare?listing_ids=" + "a," * 600 + "&scan_run_id=x&manifest_sha256=y",
])
def test_default_deny_precedes_all_input_validation(fixture_store, monkeypatch, url, tmp_path):
    monkeypatch.delenv("TR_SERVING_FIXTURE_MODE")
    response = ops_client(app, tmp_path, monkeypatch).get(url)
    assert response.status_code == 403 and response.json()["detail"] == {"schema_version": "P05_V1", "code": "RIGHTS_BLOCKED"}


def flip_rights(store, run_id, path=None):
    with store.engine.begin() as conn:
        condition = [artifacts.c.scan_run_id == run_id] + ([artifacts.c.path == path] if path else [])
        conn.execute(update(artifacts).where(*condition).values(rights_class="UNKNOWN"))


def test_baseline_revoked_while_the_response_is_assembled_never_ships_its_transitions(fixture_store, monkeypatch):
    import app.analytics.stock_evidence as module
    earlier, later = two_generations(fixture_store)
    original = module._transitions
    def revoke_after(*args, **kwargs):
        result = original(*args, **kwargs)
        flip_rights(fixture_store, earlier.scan_run_id)                       # revocation lands after the baseline was read
        return result
    monkeypatch.setattr(module, "_transitions", revoke_after)
    moves = get(fixture_store, later)["transitions"]
    assert moves["state"] == "UNAVAILABLE" and moves["reason"] == "BASELINE_RIGHTS_BLOCKED" and moves["baseline"] is None
    assert moves["rank_change"] == {} and moves["price_movement"] == {}


def test_current_generation_revoked_while_assembling_fails_closed_on_both_endpoints(fixture_store, monkeypatch):
    import app.analytics.stock_evidence as module
    pin = publish(fixture_store, "late-current", listings=FIVE[:2])
    original = module.risk_metrics
    def revoke_midway(*args, **kwargs):
        result = original(*args, **kwargs)
        flip_rights(fixture_store, pin.scan_run_id, "fixture.json")
        return result
    monkeypatch.setattr(module, "risk_metrics", revoke_midway)
    with pytest.raises(ServingError) as caught:
        evidence(fixture_store, "NSE:AAA", pin.scan_run_id, pin.manifest_digest)
    assert (caught.value.status, caught.value.code) == (403, "RIGHTS_BLOCKED")
    flip_back = fixture_store.engine.begin()
    with flip_back as conn:
        conn.execute(update(artifacts).where(artifacts.c.scan_run_id == pin.scan_run_id).values(rights_class="SYNTHETIC_ONLY"))
    with pytest.raises(ServingError) as caught:
        comparison(fixture_store, ["NSE:AAA", "NSE:BBB"], pin.scan_run_id, pin.manifest_digest)
    assert caught.value.status == 403


def test_request_cost_is_one_generation_read_per_pin_not_one_per_check(fixture_store, monkeypatch):
    from app.scans.generations import GenerationStore
    calls = []
    original = GenerationStore.read_pinned
    monkeypatch.setattr(GenerationStore, "read_pinned", lambda self, pin: (calls.append(pin.scan_run_id), original(self, pin))[1])
    earlier, later = two_generations(fixture_store)
    calls.clear()
    get(fixture_store, later)
    assert sorted(calls) == sorted([later.scan_run_id, earlier.scan_run_id])                # current + baseline, once each
    calls.clear()
    compare(fixture_store, publish(fixture_store, "cost-cmp", listings=FIVE, at=AT + 3), FIVE)
    assert len(calls) == 1


def test_artifact_collections_are_bounded(fixture_store):
    def too_many(value):
        value["corporate_actions"]["NSE:AAA"] = [{"action_type": "SPLIT", "ex_date": SESSIONS[0].isoformat(), "ratio": "2"}] * 101
    pin = publish(fixture_store, "bounds", p09_transform=too_many)
    with pytest.raises(ServingError) as caught:
        evidence(fixture_store, "NSE:AAA", pin.scan_run_id, pin.manifest_digest)
    assert caught.value.code == "INVALID_P09_EVIDENCE"


# ---- second-pass regressions --------------------------------------------------------------------------
def _legacy_rows(rank_score):
    from tests.p09_fixture import legacy_scores
    rows = legacy_scores(0)
    rows["trend_template"]["score"] = 100.0
    rows["rs_rank"]["score"] = rank_score
    return rows


def _contradictions(rank, score):
    from app.analytics.evidence_contracts import Evidence
    from app.analytics.stock_evidence import _legacy
    evidence_value = Evidence.model_validate({"schema_version": "P09_EVIDENCE_V1", "rights_mode": "SYNTHETIC_ONLY", "chart_price_basis": "RAW",
                                              "adjustment_vintage": "v", "volume_unit": "SHARES", "legacy": {"L": _legacy_rows(score)}})
    item = {"listing_id": "L", "composite_score": None, "rs_rank": rank, "trend_template_pass": True, "vcp_detected": None}
    return _legacy(item, evidence_value)[0]["headline_contradictions"]


def test_rs_rank_rule_tolerates_the_frozen_two_decimal_rounding_of_both_values():
    import random
    assert _contradictions(round(68.62490630415415, 2), round((68.62490630415415 - 1) / 98 * 100, 2)) == []     # the reviewer's worst case (0.0100000000000005)
    rng = random.Random(20261101)
    for _ in range(12_000):
        true_rank = rng.uniform(1, 99)
        assert _contradictions(round(true_rank, 2), round((true_rank - 1) / 98 * 100, 2)) == [], true_rank
    assert _contradictions(50.0, round((50.0 - 1) / 98 * 100, 2) + 0.5) == ["rs_rank"]                              # a real disagreement is still caught
    assert _contradictions(50.0, round((50.0 - 1) / 98 * 100, 2) - 0.02) == ["rs_rank"]


def test_a_current_generation_integrity_fault_is_never_reported_as_a_baseline_problem(fixture_store):
    from sqlalchemy import text
    earlier, later = two_generations(fixture_store)
    with fixture_store.engine.begin() as conn:
        conn.execute(text("UPDATE tr_scan_run SET intent_digest=:d WHERE scan_run_id=:r"), {"d": "0" * 64, "r": later.scan_run_id})
    with pytest.raises(ServingError) as caught:
        evidence(fixture_store, "NSE:AAA", later.scan_run_id, later.manifest_digest)
    assert (caught.value.status, caught.value.code) == (503, "INVALID_EXPECTED_UNIVERSE")
    earlier2, later2 = two_generations_named(fixture_store, "second")
    with fixture_store.engine.begin() as conn:
        conn.execute(text("UPDATE tr_scan_run SET intent_digest=:d WHERE scan_run_id=:r"), {"d": "0" * 64, "r": earlier2.scan_run_id})
    assert get(fixture_store, later2)["transitions"]["reason"] == "BASELINE_UNAVAILABLE"                  # only the baseline's own fault degrades


def two_generations_named(store, suffix):
    earlier = publish(store, f"earlier-{suffix}", at=AT - 5, listings=("NSE:AAA", "NSE:BBB", "NSE:CCC"))
    return earlier, publish(store, f"later-{suffix}", at=AT, listings=("NSE:AAA", "NSE:BBB", "NSE:DDD"))


@pytest.mark.parametrize("sql", [
    "DELETE FROM tr_scan_artifact WHERE scan_run_id=:r AND path='p09/evidence.json'",
    "DELETE FROM tr_scan_artifact WHERE scan_run_id=:r",
    "UPDATE tr_scan_artifact SET sha256='0000' WHERE scan_run_id=:r AND path='p09/evidence.json'",
    "UPDATE tr_scan_artifact SET size=size+1 WHERE scan_run_id=:r AND path='p09/evidence.json'",
    "UPDATE tr_scan_payload SET sha256='0000' WHERE scan_run_id=:r AND listing_id='NSE:BBB'",
    "DELETE FROM tr_scan_payload WHERE scan_run_id=:r AND listing_id='NSE:BBB'",
    "UPDATE tr_scan_manifest SET payload_json='{}' WHERE scan_run_id=:r",
    "UPDATE tr_scan_manifest SET sha256='ab' WHERE scan_run_id=:r",
    "UPDATE tr_scan_run SET state='FAILED' WHERE scan_run_id=:r",
])
def test_release_gate_catches_index_tampering_between_load_and_release(fixture_store, monkeypatch, sql):
    import app.analytics.stock_evidence as module
    from sqlalchemy import text
    pin = publish(fixture_store, f"gate-{abs(hash(sql))}", listings=FIVE[:2])
    original = module.risk_metrics
    def tamper(*args, **kwargs):
        result = original(*args, **kwargs)
        with fixture_store.engine.begin() as conn:
            conn.execute(text(sql), {"r": pin.scan_run_id})
        return result
    monkeypatch.setattr(module, "risk_metrics", tamper)
    with pytest.raises(ServingError) as caught:
        evidence(fixture_store, "NSE:AAA", pin.scan_run_id, pin.manifest_digest)
    assert caught.value.status in (403, 503), sql


def test_mismatched_legacy_score_still_reports_its_factor_rows_as_present(fixture_store):
    data = get(fixture_store, publish(fixture_store, "present-mismatch", scores={"NSE:AAA": 99.0}))
    assert data["legacy_score"]["status"] == "MISMATCH" and data["evidence_state"]["listing_legacy_factors"] == "PRESENT"


def test_compare_names_the_real_cause_and_withholds_a_contradicted_rank(fixture_store):
    def contradict(value):
        value["legacy"]["NSE:AAA"]["rs_rank"]["score"] = 3.0              # published rank 60 expects about 60.2
    pin = publish(fixture_store, "cmp-headline", listings=FIVE[:2], scores={"NSE:AAA": "legacy"}, p09_transform=contradict)
    rows = {row["metric_id"]: row for row in compare(fixture_store, pin, FIVE[:2])["rows"]}
    assert rows["rs_rank"]["values"]["NSE:AAA"] == {"value": None, "status": "UNAVAILABLE", "reason": "PUBLISHED_COMPOSITE_NOT_REPRODUCED"}
    assert rows["rs_rank"]["values"]["NSE:BBB"]["status"] == "AVAILABLE"
    # Isolate a headline contradiction: the published composite DOES reproduce from the (altered) rows, but BBB's
    # trend-template flag (False) contradicts a trend-template score of 100.
    from app.quant.methods import legacy_reproduce
    from tests.p09_fixture import legacy_scores
    rows = legacy_scores(1); rows["trend_template"]["score"] = 100.0
    reproduced = legacy_reproduce({factor: rows[factor]["score"] for factor in FACTOR_IDS}).composite_score
    only_headline = publish(fixture_store, "cmp-headline-only", listings=FIVE[:2], scores={"NSE:BBB": reproduced},
                            p09_transform=lambda v: v["legacy"]["NSE:BBB"]["trend_template"].update(score=100.0))
    single = get(fixture_store, only_headline, "NSE:BBB")["legacy_score"]
    assert single["status"] == "MISMATCH" and single["reason"] == "HEADLINE_FACTOR_CONTRADICTION" and single["reproduces_published"] is True
    cell = {row["metric_id"]: row["values"]["NSE:BBB"] for row in compare(fixture_store, only_headline, FIVE[:2])["rows"]}["composite_score"]
    assert cell == {"value": None, "status": "UNAVAILABLE", "reason": "HEADLINE_FACTOR_CONTRADICTION"}


def test_series_withholding_is_keyed_by_listing_not_by_ticker(fixture_store):
    def spike(listing, bars):
        if listing == "NSE:AAA":
            for field in ("open", "high", "low", "close"):
                bars[AT - 40][field] *= 12
        return bars
    pin = publish(fixture_store, "dup-ticker", listings=("NSE:AAA", "BSE:AAA"), chart_transform=spike)
    data = compare(fixture_store, pin, ["NSE:AAA", "BSE:AAA"])
    assert "NSE:AAA" not in data["series"]["values"] and "BSE:AAA" in data["series"]["values"]


# ---- P09 acceptance gate: methodology versions are never silently compared ---------------------------------
def test_baseline_with_a_different_method_version_is_labelled_and_not_compared(fixture_store, monkeypatch):
    import app.analytics.stock_evidence as module
    earlier, later = two_generations(fixture_store)
    real_load, real_expected = module.load, module.expected_ids
    def other_method_load(store, pin):
        manifest, items, published, calendar = real_load(store, pin)
        return ({**manifest, "method_version": "synthetic_method_v2"} if pin.scan_run_id == earlier.scan_run_id else manifest), items, published, calendar
    # The run table (and its intent digest) still says legacy_v1; only the manifest the reader sees differs.
    monkeypatch.setattr(module, "load", other_method_load)
    monkeypatch.setattr(module, "expected_ids", lambda store, manifest: real_expected(store, {**manifest, "method_version": "legacy_v1"}))
    moves = get(fixture_store, later, previous=earlier)["transitions"]
    assert moves["state"] == "AVAILABLE" and moves["method_changed"] is True and moves["comparable"] is False
    assert moves["reason"] == "METHOD_CHANGED" and moves["baseline"]["method_version"] == "synthetic_method_v2"
    assert moves["rank_change"] == {"status": "UNAVAILABLE", "reason": "METHOD_CHANGED"}
    assert moves["score_change"]["status"] == "UNAVAILABLE" and moves["score_change"]["reason"] == "METHOD_CHANGED" and moves["score_change"]["change"] is None
    assert moves["factor_changes"] == [] and moves["rule_transitions"] == []                      # nothing is compared across methods
    assert any("METHOD_CHANGED" in note for note in moves["notes"])


def test_default_baseline_selection_never_crosses_method_versions(fixture_store):
    from sqlalchemy import text
    earlier, later = two_generations(fixture_store)
    with fixture_store.engine.begin() as conn:
        conn.execute(text("UPDATE tr_scan_run SET method_version='synthetic_method_v2' WHERE scan_run_id=:r"), {"r": earlier.scan_run_id})
    moves = get(fixture_store, later)["transitions"]
    assert moves["state"] == "UNAVAILABLE" and moves["reason"] == "NO_PRIOR_GENERATION"


def test_comparison_endpoint_is_single_method_by_construction(fixture_store):
    pin = publish(fixture_store, "single-method", listings=FIVE[:2])
    data = ComparisonEnvelope.model_validate(comparison(fixture_store, list(FIVE[:2]), pin.scan_run_id, pin.manifest_digest))
    assert data.method_version == "legacy_v1"                                                   # one pin => one method for every cell


def test_empty_change_lists_only_mean_no_change_when_the_comparison_actually_ran(fixture_store, monkeypatch):
    import app.analytics.stock_evidence as module
    # 1. genuinely compared: both generations export factor rows and the same method
    earlier, later = two_generations(fixture_store)
    moves = get(fixture_store, later)["transitions"]
    assert moves["factor_comparison"] == {"status": "AVAILABLE", "reason": None}
    assert (moves["rule_comparison"]["status"], moves["rule_comparison"]["reason"]) == ("AVAILABLE", None)
    # 2. listing absent from the baseline
    moves = get(fixture_store, later, "NSE:DDD")["transitions"]
    assert moves["factor_comparison"] == {"status": "UNAVAILABLE", "reason": "LISTING_NOT_IN_BASELINE"}
    assert moves["rule_comparison"] == {"status": "UNAVAILABLE", "reason": "LISTING_NOT_IN_BASELINE"}
    assert moves["factor_changes"] == [] and moves["rule_transitions"] == []                      # empty because not compared
    # 3. baseline without P09 evidence: the factor comparison is unavailable, rule comparison still runs
    e2 = publish(fixture_store, "no-p09-baseline", at=AT - 6, listings=("NSE:AAA", "NSE:BBB", "NSE:CCC"), p09=False, benchmark=None)
    l2 = publish(fixture_store, "with-p09-current", at=AT + 1, listings=("NSE:AAA", "NSE:BBB", "NSE:DDD"))
    moves = get(fixture_store, l2, previous=e2)["transitions"]
    assert moves["factor_comparison"] == {"status": "UNAVAILABLE", "reason": "EVIDENCE_NOT_EXPORTED"}
    # 4. different method versions
    e3 = publish(fixture_store, "method-earlier", at=AT - 7, listings=("NSE:AAA", "NSE:BBB", "NSE:CCC"))
    l3 = publish(fixture_store, "method-later", at=AT + 2, listings=("NSE:AAA", "NSE:BBB", "NSE:DDD"))
    real_load, real_expected = module.load, module.expected_ids
    def other(store, pin):
        manifest, items, published, calendar = real_load(store, pin)
        return ({**manifest, "method_version": "synthetic_method_v2"} if pin.scan_run_id == e3.scan_run_id else manifest), items, published, calendar
    monkeypatch.setattr(module, "load", other)
    monkeypatch.setattr(module, "expected_ids", lambda store, manifest: real_expected(store, {**manifest, "method_version": "legacy_v1"}))
    moves = get(fixture_store, l3, previous=e3)["transitions"]
    assert moves["factor_comparison"] == {"status": "UNAVAILABLE", "reason": "METHOD_CHANGED"}
    assert moves["rule_comparison"] == {"status": "UNAVAILABLE", "reason": "METHOD_CHANGED"}


def test_a_skipped_factor_or_unknown_rule_is_never_reported_as_compared(fixture_store):
    # factor rows missing on one side => the comparison did not run
    def drop_adx(value):
        del value["legacy"]["NSE:AAA"]["adx"]
    earlier = publish(fixture_store, "inc-earlier", at=AT - 5, listings=("NSE:AAA", "NSE:BBB"), p09_transform=drop_adx)
    later = publish(fixture_store, "inc-later", at=AT, listings=("NSE:AAA", "NSE:BBB"))
    moves = get(fixture_store, later, previous=earlier)["transitions"]
    assert moves["factor_comparison"] == {"status": "UNAVAILABLE", "reason": "LEGACY_FACTORS_INCOMPLETE"}
    assert moves["factor_changes"] == []
    # rules unknown on both sides (charts end before the as-of session) => nothing about the MA rules was evaluated
    def stale(listing, bars):
        return bars[:-2]
    e2 = publish(fixture_store, "stale-earlier", at=AT - 20, listings=("NSE:AAA", "NSE:BBB"), chart_transform=stale)
    l2 = publish(fixture_store, "stale-later", at=AT + 3, listings=("NSE:AAA", "NSE:BBB"), chart_transform=stale)
    moves = get(fixture_store, l2, previous=e2)["transitions"]
    rule = moves["rule_comparison"]
    assert rule["status"] == "PARTIAL" and rule["reason"] == "RULE_EVIDENCE_UNKNOWN_FOR_SOME"
    assert {"above_ma50", "above_ma200", "close_below_ma50", "close_below_ma200"} <= set(rule["skipped_ids"])
    assert {"trend_template", "vcp", "trend_template_fails"} <= set(rule["compared_ids"])
    assert moves["rule_transitions"] == []
    # nothing known at all on either side => UNAVAILABLE, never AVAILABLE with an empty list
    e3 = publish(fixture_store, "nothing-earlier", at=AT - 30, listings=("NSE:AAA", "NSE:BBB"), chart_transform=stale, p09=False, benchmark=None)
    l3 = publish(fixture_store, "nothing-later", at=AT + 4, listings=("NSE:AAA", "NSE:BBB"), chart_transform=stale, p09=False, benchmark=None)
    monkey_contradiction = get(fixture_store, l3, previous=e3)["transitions"]["rule_comparison"]
    assert monkey_contradiction["status"] in {"PARTIAL", "UNAVAILABLE"} and monkey_contradiction["skipped_ids"]
    # a fully known comparison is AVAILABLE with every rule listed as compared
    e4, l4 = two_generations_named(fixture_store, "complete")
    full = get(fixture_store, l4)["transitions"]["rule_comparison"]
    assert full["status"] == "AVAILABLE" and full["skipped_ids"] == [] and len(full["compared_ids"]) == 7


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
