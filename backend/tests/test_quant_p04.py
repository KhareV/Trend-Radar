"""P04 hand oracles and candidate integrity regression tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
import json
from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from fastapi.testclient import TestClient

from app.quant import CANDIDATE_COVERAGE_V1, FACTOR_IDS, LEGACY_V1, FactorEvidence, FactorState
from app.quant import attribute_scores, evaluate_eligibility, relative_strength_raw, sharpe_like
from app.quant.methods import candidate_source_hash, current_config_hash, current_source_hash, legacy_reproduce
from app.quant.oracles import adx_score, high_proximity_score, mansfield_aligned, momentum_12_1, volume_score, vcp_stage_oracle

AS_OF = datetime(2026, 1, 31, tzinfo=timezone.utc)
LOOKBACKS = (253, 253, 222, 126, 253, 252, 253, 126, 21, 24)


def evidence(valid=10, score=70.0, *, listing="listing-1", run="run-1", cohort="a" * 64):
    return tuple(FactorEvidence(
        scan_run_id=run, listing_id=listing, method_id=CANDIDATE_COVERAGE_V1.method_id,
        factor_id=factor, state=FactorState.VALID if i < valid else FactorState.MISSING_INPUT,
        score=score if i < valid else None, raw_value=0.0 if i < valid else None,
        normalized_value=score if i < valid else None,
        lookback_sessions=LOOKBACKS[i] if i < valid else None,
        input_digest="a" * 64 if i < valid else None,
        available_at=AS_OF - timedelta(days=1) if i < valid else None,
        price_basis=CANDIDATE_COVERAGE_V1.price_basis if i < valid else None,
        source_vintage="fixture-v1" if i < valid else None,
        cohort_digest=cohort,
        reason=None if i < valid else "synthetic input absent",
    ) for i, factor in enumerate(FACTOR_IDS))


def test_legacy_frozen_source_and_literal_composite():
    assert current_source_hash() == LEGACY_V1.code_hash
    assert current_config_hash() == LEGACY_V1.config_hash
    assert sum(LEGACY_V1.factor_weights.values()) == pytest.approx(1)
    with pytest.raises(TypeError):
        LEGACY_V1.factor_weights["adx"] = 0.5
    values = {factor: 70.0 for factor in FACTOR_IDS}
    values["adx"] = 0.0
    assert legacy_reproduce(values).composite_score == 67.9
    expected = (Path(__file__).parent / "fixtures/legacy_v1_composite.json").read_bytes().strip()
    actual = json.dumps(legacy_reproduce(values).__dict__, sort_keys=True,
                        separators=(",", ":")).encode()
    assert actual == expected
    assert LEGACY_V1.price_basis == "VENDOR_ADJUSTED/UNKNOWN_VINTAGE"


def test_candidate_attribution_not_legacy():
    assert not CANDIDATE_COVERAGE_V1.enabled
    ev = evidence(9)
    got = attribute_scores(ev, as_known_at=AS_OF)
    assert got.method_id == CANDIDATE_COVERAGE_V1.method_id
    assert got.eligible_weight == pytest.approx(.97)
    assert got.total_score == 70.0
    assert got.missing_factors == ("adx",)
    assert sum(got.contributions.values()) + got.rounding_residual == pytest.approx(got.total_score)
    assert attribute_scores(tuple(reversed(ev)), as_known_at=AS_OF).evidence_digest == got.evidence_digest
    assert not evaluate_eligibility(evidence(1), as_known_at=AS_OF).eligible
    with pytest.raises(ValueError, match="disabled candidate"):
        evaluate_eligibility(ev, LEGACY_V1, as_known_at=AS_OF)


def test_missing_zero_future_duplicate_and_nan():
    assert attribute_scores(evidence(score=0), as_known_at=AS_OF).total_score == 0
    with pytest.raises(ValueError, match="non-VALID"):
        FactorEvidence(scan_run_id="r", listing_id="l", method_id="m", factor_id="f",
                       state=FactorState.MISSING_INPUT, score=50, reason="missing")
    with pytest.raises(ValueError, match="finite"):
        FactorEvidence(scan_run_id="r", listing_id="l", method_id="m", factor_id="f",
                       state=FactorState.VALID, score=math.nan)
    with pytest.raises(ValueError, match="duplicate"):
        evaluate_eligibility(evidence() + (evidence()[0],), as_known_at=AS_OF)
    with pytest.raises(ValueError, match="future"):
        evaluate_eligibility(evidence(), as_known_at=AS_OF - timedelta(days=3))


def test_hand_calculated_oracles():
    flat = [100.0] * 253
    up = flat.copy(); up[-1] = 120
    down = flat.copy(); down[-1] = 80
    assert relative_strength_raw(up) == pytest.approx(.20)
    assert relative_strength_raw(down) == pytest.approx(-.20)
    assert momentum_12_1([100.0] * 252 + [120.0]) == 0
    with pytest.raises(ValueError, match="253"):
        momentum_12_1([100.0] * 21)
    with pytest.raises(ValueError, match="insufficient"):
        relative_strength_raw([100.0] * 252)
    assert sharpe_like([.01, .03]) == pytest.approx((5.04 - .065) / (math.sqrt(.0002) * math.sqrt(252)))
    with pytest.raises(ValueError, match="undefined"):
        sharpe_like([.01, .01])
    assert high_proximity_score([100, 120, 110]) == pytest.approx(50)
    with pytest.raises(ValueError, match="flat"):
        high_proximity_score([100, 100])
    assert adx_score(20) == pytest.approx(20)
    assert adx_score(40) == pytest.approx(80)
    assert volume_score(30, [10] * 20) == pytest.approx(100)
    with pytest.raises(ValueError, match="volume"):
        volume_score(30, [])
    assert vcp_stage_oracle([.30, .20, .10], [100, 80, 60]) == pytest.approx(66)
    with pytest.raises(ValueError, match="tightening"):
        vcp_stage_oracle([.30, .31, .10], [100, 80, 60])


def test_benchmark_alignment_and_split_basis():
    from datetime import date
    days = [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(253)]
    stock = list(zip(days, [100.0] * 252 + [120.0]))
    benchmark = list(zip(days, [100.0] * 253))
    assert mansfield_aligned(stock, benchmark) == pytest.approx(.20)
    with pytest.raises(ValueError, match="align"):
        mansfield_aligned(stock, benchmark[:-1] + [("stale", 100)])
    with pytest.raises(ValueError, match="chronological"):
        mansfield_aligned(list(reversed(stock)), list(reversed(benchmark)))
    with pytest.raises(ValueError, match="chronological"):
        mansfield_aligned([(days[0], 100.)] * 253, [(days[0], 100.)] * 253)
    assert relative_strength_raw([100.0] * 252 + [50.0]) == pytest.approx(-.5)
    assert relative_strength_raw([50.0] * 253) == pytest.approx(0)
    with pytest.raises(ValueError, match="invalid RS"):
        relative_strength_raw([100.] * 253, weights=(math.nan, .2, .2, .2))
    with pytest.raises(ValueError, match="annualization"):
        sharpe_like([.01, .03], annualization_factor=math.inf)


def test_trend_fip_and_legacy_nan_cohort_conventions():
    import pandas as pd
    from app.signals.trend_template import compute_trend_template
    from app.signals.relative_strength import rank_universe
    from app.quant.oracles import fip_score
    dates = pd.date_range("2024-01-01", periods=300, freq="B")
    rise = pd.DataFrame({"Close": [100 + i for i in range(300)]}, index=dates)
    fall = pd.DataFrame({"Close": [400 - i for i in range(300)]}, index=dates)
    assert compute_trend_template(rise, 95).score == 100
    assert compute_trend_template(fall, 95).score < 100
    assert fip_score([100 + i for i in range(253)]) == 100
    # Historical neutral fallback is kept for byte compatibility only.
    assert rank_universe({"a": math.nan, "b": math.nan}) == {"a": 50.0, "b": 50.0}
    assert rank_universe({"a": 1.0, "b": 1.0}) == {"a": 50.0, "b": 50.0}


def test_candidate_cannot_store_unknown_rights_or_mixed_cohort():
    from dataclasses import replace
    with pytest.raises(ValueError, match="fixture rights"):
        replace(evidence()[0], rights_mode="UNKNOWN")
    with pytest.raises(ValueError, match="cohort"):
        evaluate_eligibility((evidence()[0], replace(evidence()[1], cohort_digest="b" * 64)),
                             as_known_at=AS_OF)


def test_shadow_ties_missing_and_outlier():
    from app.quant.shadow import shadow_compare
    from app.quant.eligibility import EligibilityPolicy
    values = {"a": 50.0, "b": 50.0, "c": 99.0}
    a = attribute_scores(evidence(listing="a"), as_known_at=AS_OF)
    b = attribute_scores(evidence(listing="b"), as_known_at=AS_OF)
    partial = attribute_scores(evidence(1, listing="c"), as_known_at=AS_OF)
    rows = shadow_compare(values, {"a": a, "b": b, "c": partial})
    assert [(r.listing_id, r.legacy_rank, r.candidate_rank) for r in rows] == [
        ("a", 1.5, 1.5), ("b", 1.5, 1.5), ("c", 3.0, None)]
    assert rows[-1].candidate_coverage == pytest.approx(.25)
    assert all(r.candidate_score is None for r in shadow_compare(
        {"a": None, "b": None}, {"a": attribute_scores(evidence(0, listing="a"), as_known_at=AS_OF),
                                "b": attribute_scores(evidence(0, listing="b"), as_known_at=AS_OF)}))
    assert EligibilityPolicy().winsorization == "none"
    with pytest.raises(ValueError, match="listing"):
        shadow_compare({"wrong": 50.}, {"wrong": a})
    with pytest.raises(ValueError, match="one run"):
        shadow_compare({"a": 50., "b": 50.}, {
            "a": a, "b": attribute_scores(evidence(listing="b", run="run-2"), as_known_at=AS_OF)})
    with pytest.raises(ValueError, match="cohort"):
        shadow_compare({"a": 50., "b": 50.}, {
            "a": a, "b": attribute_scores(evidence(listing="b", cohort="b" * 64), as_known_at=AS_OF)})
    with pytest.raises(ValueError, match="policy"):
        shadow_compare({"a": 50., "b": 50.}, {
            "a": a, "b": attribute_scores(evidence(listing="b"),
                                         policy=EligibilityPolicy(minimum_valid_weight=.8),
                                         as_known_at=AS_OF)})
    with pytest.raises(ValueError, match="supports only"):
        EligibilityPolicy(tie_policy="dense", winsorization="clip_p1_p99", require_cohort=False)


def test_parallel_ledger_disposable_upgrade_append_rollback(tmp_path):
    from app.quant.store import QuantEvidenceStore
    engine = create_engine(f"sqlite:///{tmp_path / 'quant.sqlite'}")
    store = QuantEvidenceStore(engine)
    store.upgrade()
    store.upgrade()
    item = evidence()[0]
    store.append(item)
    assert store.read("run-1", "listing-1")[0]["input_digest"] == "a" * 64
    assert store.read("different-run", "listing-1") == ()
    with pytest.raises(IntegrityError):
        store.append(item)
    store.downgrade()
    with pytest.raises(RuntimeError, match="inactive"):
        store.read("run-1", "listing-1")
    store.upgrade()
    assert len(store.read("run-1", "listing-1")) == 1


def test_read_only_methodology_api_and_openapi(tmp_path, monkeypatch):
    from app.main import app
    client = ops_client(app, tmp_path, monkeypatch)
    response = client.get("/api/v2/quant/methodologies")
    assert response.status_code == 200
    body = response.json()
    assert body["candidate_output_mode"] == "DISABLED"
    assert [m["method_id"] for m in body["methods"]] == ["legacy_v1", "candidate_coverage_v1"]
    assert not body["methods"][1]["enabled"]
    assert client.post("/api/v2/quant/methodologies").status_code == 405
    assert sorted(app.openapi()["paths"]["/api/v2/quant/methodologies"]) == ["get"]


def test_policy_and_method_changes_cannot_share_reproducibility_digest():
    from dataclasses import replace
    from app.quant.eligibility import EligibilityPolicy
    partial = evidence(3)  # weights .25 + .15 + .20 = .60
    normal = attribute_scores(partial, as_known_at=AS_OF)
    stricter = attribute_scores(partial, policy=EligibilityPolicy(minimum_valid_weight=.70),
                                as_known_at=AS_OF)
    assert normal.total_score == 70
    assert stricter.total_score is None
    assert normal.policy_id != stricter.policy_id
    assert normal.policy_hash != stricter.policy_hash
    assert normal.evidence_digest != stricter.evidence_digest
    assert CANDIDATE_COVERAGE_V1.code_hash == candidate_source_hash()
    assert normal.quality_reasons  # missing factor coverage is explicit
    with pytest.raises(ValueError, match="exact disabled candidate"):
        evaluate_eligibility(partial, replace(CANDIDATE_COVERAGE_V1, description="forged"),
                             as_known_at=AS_OF)


def test_pit_selection_prefix_digest_basis_and_vintage():
    from dataclasses import replace
    from datetime import date
    from app.data.market_contract import PriceBar, PriceBasis
    from app.quant.oracles import select_as_known_closes

    def bar(day, close, available):
        observed = datetime(2026, 1, day, 10, tzinfo=timezone.utc)
        return PriceBar(
            listing_id="listing-1", exchange="NSE", session_date=date(2026, 1, day),
            open=close, high=close, low=close, close=close, volume=100,
            currency="INR", basis=PriceBasis.RECONSTRUCTED_AS_KNOWN,
            adjustment_vintage="fixture-v1", provider="SYNTHETIC", source_id="fixture",
            rights_id="SYNTHETIC_ONLY", observed_at=observed,
            source_published_at=observed, retrieved_at=observed,
            first_seen_at=observed, available_at=available,
            ingestion_run="fixture-run", revision_id=f"r{day}",
        )

    first = bar(1, 100, datetime(2026, 1, 1, 11, tzinfo=timezone.utc))
    second = bar(2, 120, datetime(2026, 1, 2, 11, tzinfo=timezone.utc))
    future = bar(3, 150, datetime(2026, 1, 3, 11, tzinfo=timezone.utc))
    cutoff = datetime(2026, 1, 2, 17, tzinfo=timezone.utc)
    prefix = select_as_known_closes((first, second), as_known_at=cutoff, listing_id="listing-1")
    assert prefix[0] == (100, 120)
    assert select_as_known_closes((future, second, first), as_known_at=cutoff,
                                  listing_id="listing-1") == prefix
    assert select_as_known_closes((first, second, future), as_known_at=AS_OF,
                                  listing_id="listing-1")[1] != prefix[1]
    with pytest.raises(ValueError, match="mixed adjustment"):
        select_as_known_closes((first, replace(second, adjustment_vintage="fixture-v2")),
                               as_known_at=cutoff, listing_id="listing-1")
    with pytest.raises(ValueError, match="invalid basis"):
        select_as_known_closes((replace(first, basis=PriceBasis.RAW), second),
                               as_known_at=cutoff, listing_id="listing-1")
    with pytest.raises(ValueError, match="duplicate"):
        select_as_known_closes((first, first), as_known_at=cutoff, listing_id="listing-1")


def test_extreme_finite_oracle_arithmetic_fails_closed():
    from app.quant.oracles import high_proximity_score
    from app.quant.types import p03_storage_state
    assert high_proximity_score([1e307, 3e307, 2e307]) == pytest.approx(50)
    assert volume_score(1e308, [1e308] * 20) == 25
    for fn in (
        lambda: relative_strength_raw([1e-308] * 252 + [1e308]),
        lambda: momentum_12_1([1e-308] + [1e308] * 252),
        lambda: sharpe_like([1e308, 1e308]),
        lambda: sharpe_like([1e200, -1e200]),
        lambda: sharpe_like([1e154, -1e154]),
        lambda: sharpe_like([1e-200, -1e-200]),
        lambda: mansfield_aligned(
            [((datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)).date().isoformat(),
              1e-308 if i < 252 else 1e308) for i in range(253)],
            [((datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)).date().isoformat(),
              1e308) for i in range(253)]),
    ):
        with pytest.raises(ValueError):
            fn()
    with pytest.raises(ValueError, match="ADX"):
        adx_score(30, strong=math.inf)
    assert {p03_storage_state(state) for state in FactorState} == {
        "VALID", "MISSING", "INSUFFICIENT", "STALE", "ERROR"}


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
