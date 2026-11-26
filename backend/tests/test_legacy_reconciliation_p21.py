"""P21 (quantitative review R1/R2): the published-composite reconciliation tolerates scanner rounding exactly, and never calls a missing composite 'available'."""
import pytest
from tests.p09_fixture import publish
from tests.test_serving_p05 import fixture_store  # noqa: F401
from tests.test_stock_evidence_p09 import get

TOL = 0.0151


def recomputed(store):
    return get(store, publish(store, "recon-base", listings=("NSE:AAA", "NSE:BBB")))["legacy_score"]["recomputed_total"]


def status(store, name, published):
    return get(store, publish(store, name, listings=("NSE:AAA", "NSE:BBB"), scores={"NSE:AAA": published}))["legacy_score"]


def test_a_composite_rounded_the_way_the_scanner_rounds_is_reconciled(fixture_store):
    base = recomputed(fixture_store)
    for i, delta in enumerate((0.0, 0.005, -0.005, 0.01, -0.01, 0.015, -0.015)):
        legacy = status(fixture_store, f"recon-in-{i}", round(base + delta, 4))
        assert legacy["status"] == "AVAILABLE" and legacy["reproduces_published"] is True, delta


@pytest.mark.parametrize("delta", [0.0155, -0.0155, 0.02, -0.02, 0.5, -3.0, 40.0])
def test_a_real_disagreement_is_still_a_mismatch(fixture_store, delta):
    base = recomputed(fixture_store)
    published = max(0.0, min(100.0, round(base + delta, 4)))
    if abs(published - base) <= TOL:
        pytest.skip("clamped inside tolerance")
    legacy = status(fixture_store, f"recon-out-{delta}", published)
    assert legacy["status"] == "MISMATCH" and legacy["reason"] == "PUBLISHED_COMPOSITE_NOT_REPRODUCED" and legacy["reproduces_published"] is False


def test_a_missing_published_composite_is_not_reported_as_available(fixture_store):
    legacy = status(fixture_store, "recon-none", None)
    assert legacy["published_composite"] is None and legacy["recomputed_total"] is not None
    assert legacy["status"] == "MISMATCH" and legacy["reason"] == "COMPOSITE_SCORE_MISSING"
    data = get(fixture_store, publish(fixture_store, "recon-none2", listings=("NSE:AAA", "NSE:BBB"), scores={"NSE:AAA": None}))
    assert "COMPOSITE_SCORE_MISSING" in data["warnings"]


def test_the_tolerance_is_the_derived_worst_case_not_a_free_parameter():
    from app.analytics.stock_evidence import COMPOSITE_ROUNDING_TOLERANCE
    assert COMPOSITE_ROUNDING_TOLERANCE == TOL and 0.015 < COMPOSITE_ROUNDING_TOLERANCE < 0.016, "3 x 0.005 plus a hair; widen only with a new derivation"
