"""P21 final scientific-integrity checks: independent pins and hand oracles for frozen legacy_v1, reconciliation invariants on the shared synthetic world,
rights/label propagation, and a product-wide scan for positive predictive claims. These do not replace the accepted per-phase suites; they re-check
the numbers a user can read, with literals written here rather than imported from the code under test."""
import socket
from fractions import Fraction
from pathlib import Path
import pytest
from app.quant import methods
from tests.p20_world import make_world

REPO = Path(__file__).resolve().parents[2]
# Written by hand from the frozen v1 scanner. If either list changes, a NEW method id and new golden fixtures are required (not an edit here).
WEIGHTS = {"rs_rank": Fraction(25, 100), "momentum_12_1": Fraction(15, 100), "trend_template": Fraction(20, 100), "vcp": Fraction(10, 100), "mansfield_stage2": Fraction(5, 100),
           "high_proximity": Fraction(5, 100), "frog_in_pan": Fraction(5, 100), "risk_adjusted_momentum": Fraction(8, 100), "volume_surge": Fraction(4, 100), "adx": Fraction(3, 100)}
RS_WINDOWS = {"3m": Fraction(40, 100), "6m": Fraction(20, 100), "9m": Fraction(20, 100), "12m": Fraction(20, 100)}
# ADR-RC-01 (10 Nov 2026): re-pinned after the scanner's member accounting and the ISIN field were added. The formulas are unchanged: signals/*.py and fetcher.py are byte-identical to the original
# commit and tests/test_legacy_v1_scoring_unchanged.py proves every score record equals the original scanner's. Previous pin: fa49fe30d90937d4743b65b360ebcee616e206bb7fcb5cb02586b1db857fa580.
LEGACY_CODE_SHA256 = "7da35550fbfab23fa2909879bc9258c2fb81d5d37ea2be9df7e2390abe2d0551"
LEGACY_CONFIG_SHA256 = "57b27a0d186b2467d98cb96fd259666f39a06a27c5452ee8c1161695915844b0"


def hand(scores):
    return float(sum(WEIGHTS[k] * Fraction(str(v)) for k, v in scores.items()))


# ---------------------------------------------------------------- frozen legacy_v1
def test_legacy_v1_weights_hashes_and_order_are_pinned_independently_of_the_module():
    m = methods.LEGACY_V1
    assert {k: Fraction(str(v)) for k, v in m.factor_weights.items()} == WEIGHTS and sum(WEIGHTS.values()) == 1
    assert {k: Fraction(str(v)) for k, v in m.rs_return_weights.items()} == RS_WINDOWS and sum(RS_WINDOWS.values()) == 1
    assert (m.code_hash, m.config_hash) == (LEGACY_CODE_SHA256, LEGACY_CONFIG_SHA256), "legacy_v1 changed: mint a new method id, do not edit this pin"
    ORDER = ("rs_rank", "momentum_12_1", "trend_template", "vcp", "mansfield_stage2", "high_proximity", "frog_in_pan", "risk_adjusted_momentum", "volume_surge", "adx")
    assert m.enabled is True and m.method_id == "legacy_v1" and tuple(m.factor_weights) == ORDER == tuple(WEIGHTS) == methods.FACTOR_IDS, "the frozen factor order is a literal here, not read from the module"
    methods.verify_legacy_source()
    cand = methods.CANDIDATE_COVERAGE_V1
    assert cand.enabled is False and cand.method_id != "legacy_v1", "the shadow method is never enabled/published"


@pytest.mark.parametrize("scores,expected", [
    ({k: 100.0 for k in WEIGHTS}, 100.0),
    ({k: 0.0 for k in WEIGHTS}, 0.0),
    ({k: 50.0 for k in WEIGHTS}, 50.0),
    ({"rs_rank": 80.0, "momentum_12_1": 60.0, "trend_template": 100.0, "vcp": 0.0, "mansfield_stage2": 44.0, "high_proximity": 55.0, "frog_in_pan": 66.0,
      "risk_adjusted_momentum": 77.0, "volume_surge": 88.0, "adx": 99.0}, 0.25*80 + 0.15*60 + 0.20*100 + 0.10*0 + 0.05*44 + 0.05*55 + 0.05*66 + 0.08*77 + 0.04*88 + 0.03*99),
])
def test_legacy_composite_equals_a_hand_calculated_weighted_sum(scores, expected):
    assert hand(scores) == pytest.approx(expected, abs=1e-9)
    got = methods.legacy_reproduce(scores).composite_score
    assert got == pytest.approx(expected, abs=0.005), "the frozen composite is rounded to two decimals at most"


def test_one_factor_moves_the_composite_by_exactly_its_weight():
    """A 60-point move: a weight wrong by 0.1% of itself would shift the result by 0.06, ten times the 0.0101 allowed for two roundings."""
    base = {k: 20.0 for k in WEIGHTS}
    b = methods.legacy_reproduce(base).composite_score
    for factor, w in WEIGHTS.items():
        bumped = {**base, factor: 80.0}
        assert methods.legacy_reproduce(bumped).composite_score - b == pytest.approx(float(w) * 60, abs=0.0101), factor


@pytest.mark.parametrize("fallbacks", [("vcp",), ("vcp", "adx"), ("vcp", "adx", "high_proximity", "volume_surge"), tuple(WEIGHTS)])
def test_neutral_fallback_is_a_documented_historical_behaviour_not_a_valid_observation(fallbacks):
    """Missing factors (any state other than VALID) are consumed as a stand-in by the frozen composite — 50 for some factors and 0 for others in the real signal modules; this test uses 50 throughout to pin the arithmetic, not the defaults; the
    evidence layer must label every one, which test_stock_evidence_p09 pins. Several at once reduce the composite by exactly 50 x their summed weight."""
    scores = {k: (50.0 if k in fallbacks else 100.0) for k in WEIGHTS}
    expected = 100 - 50 * float(sum(WEIGHTS[k] for k in fallbacks))
    assert methods.legacy_reproduce(scores).composite_score == pytest.approx(expected, abs=0.005)
    assert hand(scores) == pytest.approx(expected, abs=1e-9)


# ---------------------------------------------------------------- shared synthetic world: reconciliation, rights and label propagation
@pytest.fixture(scope="module")
def world(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("AUTO_SCAN_ON_STARTUP", "false"); mp.setenv("DISABLE_SCHEDULER", "1")
    original = socket.create_connection
    def denied(*a, **k): raise AssertionError("EXTERNAL_NETWORK_FORBIDDEN")
    mp.setattr(socket, "create_connection", denied)
    w = make_world(tmp_path_factory.mktemp("p21-science"), mp)
    yield w
    mp.undo()


def pin(live): return {k: live[k] for k in ("scan_run_id", "manifest_sha256")}


def test_every_listing_reconciles_or_says_it_does_not_never_a_silent_available(world):
    live = world.client.get("/api/v2/serving/leaderboard").json()
    assert live["quality"] == {"expected_count": 3, "accounted_count": 3, "eligible_count": 3}, "complete membership accounting"
    for item in live["data"]["items"]:
        d = world.client.get(f"/api/v2/stocks/{item['listing_id']}/evidence", params=pin(live)).json()["data"]
        legacy, rows = d["legacy_score"], d["factors"]
        assert [r["factor_id"] for r in rows] == list(WEIGHTS), "ten factors, frozen order"
        counted = {r["factor_id"]: (r["legacy"]["score"] if r["legacy"]["state"] == "VALID" else r["legacy"]["stand_in_score"]) for r in rows}
        assert all(v is not None for v in counted.values())
        recomputed = hand(counted)
        assert legacy["recomputed_total"] == pytest.approx(recomputed, abs=0.005), "independent hand recomputation agrees with the server"
        fallback = sum(WEIGHTS[r["factor_id"]] for r in rows if r["legacy"]["state"] != "VALID")
        assert legacy["neutral_fallback_weight"] == pytest.approx(float(fallback), abs=1e-9)
        for r in rows:
            if r["legacy"]["state"] != "VALID":
                assert r["legacy"]["score"] is None and r["legacy"]["counted_as"] == "NEUTRAL_FALLBACK", "missing is never shown as an observed score"
        published = legacy["published_composite"]
        reproduces = abs(published - recomputed) <= 0.005
        assert (legacy["status"] == "AVAILABLE") == reproduces, f"{item['listing_id']}: status must follow the arithmetic, not the fixture"
        if not reproduces:
            assert legacy["status"] == "MISMATCH" and legacy["reason"] == "PUBLISHED_COMPOSITE_NOT_REPRODUCED" and legacy["reproduces_published"] is False


def test_the_shared_world_composites_do_not_reconcile_and_that_is_recorded_not_hidden(world):
    """Finding R-P21-02: the P19/P20 shared synthetic world publishes composites that its own factor rows do not reproduce (60 vs 62.6 etc.). The evidence
    layer reports MISMATCH, the UI shows it (J1), and nothing silently reconciles. This test pins the fact so a future 'fix' is a conscious decision."""
    live = world.client.get("/api/v2/serving/leaderboard").json()
    statuses = {i["listing_id"]: world.client.get(f"/api/v2/stocks/{i['listing_id']}/evidence", params=pin(live)).json()["data"]["legacy_score"]["status"] for i in live["data"]["items"]}
    assert statuses == {"NSE:AAA": "MISMATCH", "NSE:BBB": "MISMATCH", "NSE:CCC": "MISMATCH"}


def test_rights_mode_and_synthetic_labels_reach_every_user_facing_envelope(world):
    c = world.client
    live = c.get("/api/v2/serving/leaderboard").json()
    p = pin(live)
    envelopes = {"leaderboard": live, "evidence": c.get("/api/v2/stocks/NSE:AAA/evidence", params=p).json(), "compare": c.get("/api/v2/compare", params={**p, "listing_ids": "NSE:AAA,NSE:BBB"}).json(),
                 "screen": c.post("/api/v2/screening/evaluate", json={**p, "screen": {"version": "P08_AST_V1", "root": {"kind": "predicate", "field": "composite_score", "op": "gte", "value": 0}}}).json()}
    for name, e in envelopes.items():
        assert e.get("rights_mode") == "SYNTHETIC_ONLY", name
        assert e.get("scan_run_id") == live["scan_run_id"] and e.get("manifest_sha256") == live["manifest_sha256"], f"{name}: one generation per view"
        assert e.get("method_version") in ("legacy_v1", {"method_id": "legacy_v1"}) or "legacy_v1" in str(e.get("method_version")), name


def test_unknown_or_unpinned_requests_never_fall_back_to_another_generation(world):
    r = world.client.get("/api/v2/stocks/NSE:AAA/evidence", params={"scan_run_id": "0" * 32, "manifest_sha256": "0" * 64})
    assert r.status_code >= 400 and "data" not in r.json(), r.text                   # fail closed: an error, never another generation's numbers
    assert r.json()["detail"]["code"] in ("GENERATION_INTEGRITY_FAILED", "GENERATION_NOT_FOUND", "INVALID_QUERY")
    r = world.client.get("/api/v2/stocks/NSE:AAA/evidence")
    assert r.status_code in (400, 422)


# Claim-like wording is inventoried and ratcheted in test_claims_inventory_p21.py (this module no longer asserts that none exists).


def test_advice_adjacent_legacy_elements_are_inventoried_for_counsel():
    """The legacy v1 stock page shows an ATR-based stop price. It is preserved (frozen v1) and listed for the product-classification decision; if it is removed
    or renamed this test must be updated together with docs/REGULATORY_AND_PRIVACY_READINESS.md (R-P21-03)."""
    text = (REPO / "frontend/components/RiskPanel.tsx").read_text()
    assert "ATR-Based Stop" in text and "not a guarantee" in text
    doc = (REPO / "docs/REGULATORY_AND_PRIVACY_READINESS.md").read_text()
    assert "ATR-Based Stop" in doc and "R-P21-03" in doc, "the inventory item and the counsel checklist must mention the element while it exists"
