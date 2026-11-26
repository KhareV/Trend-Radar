"""P18 point-in-time panel on the synthetic archive: inputs known at the cutoff, outcomes kept apart, independent closed-form oracles."""
import math

import pytest

from app.research.candidates import diagnostics
from app.research.candidates.contracts import CandidateError, CandidateSpec
from app.research.candidates.panel import Panel, load_data
from app.research.lab.contracts import LabError
from tests import p18_world as PW

FIRST = 260
LATE = ("L03", 400)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return PW.candidate_world(tmp_path_factory.mktemp("p18panel"), signal=1.0, late_sector_listing=LATE, missing_factor_sector="SEC1", saved_every=5, saved_from=262)


@pytest.fixture(scope="module")
def panel(world):
    spec = CandidateSpec.model_validate(world.spec_dict())
    return Panel(load_data(world.archive, spec), spec), spec


def g(i):
    return FIRST + i


def test_panel_calendar_starts_at_the_registered_rebalance_start(world, panel):
    p, _ = panel
    assert p.sessions[0].date == world.session_days[FIRST].isoformat() and p.date(0).state == "OK" and len(p.date(0).listings) == 48


def test_a_classification_learned_after_the_cutoff_is_ignored(world, panel):
    p, _ = panel
    lid = "lst_l03"
    assert p.date(LATE[1] - FIRST - 3).sectors[lid] is None                       # not yet known
    assert p.date(LATE[1] - FIRST + 3).sectors[lid] == "SEC3"                     # known only from its own known_at
    assert p.date(10).sectors["lst_l04"] == "SEC0"


def test_labels_match_an_independent_closed_form_and_start_after_the_cutoff(world, panel):
    p, spec = panel
    H = spec.target.horizon_sessions
    d = 20
    labels = p.labels(d)
    for i, n in enumerate(world.names):
        lid = "lst_" + n.lower()
        if world.sector_of[n] == "SEC1":                                                  # no bars before session 300: no entry bar, so no label - recorded, never imputed
            assert lid not in labels and p.label_gaps(d)[lid] == "NO_ENTRY_BAR"
            continue
        expect = world.closes[g(d) + 1 + H][i] / world.closes[g(d) + 1][i] - 1          # entry = NEXT session open (= close in this fixture), never the decision session
        assert labels[lid] == pytest.approx(expect, abs=1e-9)
    assert p.date(d).cutoff < world.session_days[g(d) + 1].isoformat() + "T99"


def test_forward_labels_are_unreachable_beyond_the_locked_ceiling(world, panel):
    p, _ = panel
    p.data.ceiling = world.session_days[g(30)].isoformat()
    try:
        with pytest.raises(CandidateError) as raised:
            p.labels(30)
        assert raised.value.code == "LABEL_BEYOND_CEILING"
        assert p.labels(10)
    finally:
        p.data.ceiling = None


def test_volatility_uses_only_closes_known_at_the_cutoff(world, panel):
    p, _ = panel
    d, lb = 40, 20
    cl = [world.closes[k][48] for k in range(g(d) - lb, g(d) + 1)]                       # ends at the decision session's own close
    rets = [cl[i] / cl[i - 1] - 1 for i in range(1, len(cl))]
    mu = sum(rets) / len(rets)
    expect = math.sqrt(sum((r - mu) ** 2 for r in rets) / (len(rets) - 1))
    assert p.vol(d, lb) == pytest.approx(expect, abs=1e-9)
    assert p.vol(0, 400) is None                                                          # incomplete history is None, never a partial estimate
    assert Panel.regime_label(None, 0.01) is None and Panel.regime_label(0.02, 0.01) == "HIGH" and Panel.regime_label(0.005, 0.01) == "LOW"


def test_a_factor_with_no_valid_history_is_none_not_neutral(world, panel):
    p, _ = panel
    di = p.date(2)                                                                         # global session 262: SEC1 listings have no bars until session 300
    sec1 = [lid for lid in di.listings if di.sectors[lid] == "SEC1"]
    assert sec1 and all(di.raw[lid]["momentum_12_1"] is None for lid in sec1)
    assert any(di.raw[lid]["momentum_12_1"] is not None for lid in di.listings)


def test_missingness_concentrated_in_a_sector_is_flagged_by_the_diagnostics(world, panel):
    p, spec = panel
    out = diagnostics.compute(p, spec, (0, 60), labels_allowed=False)
    assert out["missingness"]["factors"]["momentum_12_1"]["sector_associated"] is True and "momentum_12_1" in out["missingness"]["sector_associated_factors"]
    assert out["version"] == "P18_DIAGNOSTICS_V1" and out["labels_used"] is False and out["available_at_cutoff"]
    assert out["window_sensitivity"]["state"] == "NOT_REQUESTED" and out["weight_sensitivity"]["state"] == "NOT_REQUESTED"
    assert out == diagnostics.compute(p, spec, (0, 60), labels_allowed=False)             # deterministic


def test_saved_legacy_comparator_is_the_generation_published_before_the_cutoff(world, panel):
    p, spec = panel
    di = p.date(3)                                                                         # session 263 is within 10 sessions of the first generation (262)
    assert di.legacy and di.legacy_meta["scan_run_id"] and di.legacy_meta["basis"] == "SAVED_GENERATION_NON_PIT_BASIS"
    assert p.date(0).legacy == {} and p.date(0).legacy_meta["state"] != "AVAILABLE"       # nothing published at or before session 260's cutoff
    assert len(p.saved_generations()) >= 20 and p.saved_generations()[0]["session_date"] == world.session_days[262].isoformat()


def test_corporate_action_effect_is_reported_not_hidden(world, panel):
    p, _ = panel
    eff = p.corporate_action_effect(30)
    assert eff["state"] == "AVAILABLE" and eff["changed"] == 0


def test_the_decision_grid_purges_overlapping_labels(world, panel):
    p, spec = panel
    ds = p.decisions((0, 60))
    assert p.purge() == 6 and ds == [d for d in range(0, 61, 5) if d + 6 <= 60]
    with pytest.raises(LabError):
        p.decisions((0, 8))
