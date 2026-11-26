"""Inference and research interfaces, verified without starting research (audit 2026-11-24 I03, I04, I10, I13), plus the extra fixtures the mandate
names: training-only transforms under future poisoning, H5/H20/H60 maturity boundaries, zero vs missing feed days, restore claims. Invented data;
hand-computed oracles. A characterisation of frozen behaviour is never a claim of scientific validity."""
from __future__ import annotations

import gzip
import math
import sys
from pathlib import Path

import numpy as np
import pytest

from app.forecast import delivery as DV
from app.forecast import distmetrics as DM
from app.forecast import evalinterface as EV
from app.forecast import inference as INF
from app.forecast import inputstore as IS
from app.forecast import nnprotocol as NP
from app.forecast import riskshadow as RS


# ---- I03 -----------------------------------------------------------------------------------------------------------------------------------------
def test_at_n26_null_blocks_of_26_and_52_only_rotate_the_centred_sample():
    x = np.sin(np.arange(26) * 0.7) + 0.1 * np.arange(26)                 # nonconstant, trending
    c = x - x.mean()
    rng = np.random.default_rng(0)
    for L in (26, 52):
        assert EV.null_is_rotation(26, L)
        for _ in range(50):
            z = INF.circular_null(x, L, rng)
            assert abs(z.mean()) < 1e-12 and np.allclose(np.sort(z), np.sort(c))           # the same values, rotated: the mean cannot move
            k = int(np.argmin(np.abs(c - z[0]) + np.abs(np.roll(c, -1) - z[1])))
            assert np.allclose(z, np.roll(c, -k))
    assert not EV.null_is_rotation(26, 13)
    means13 = {round(float(INF.circular_null(x, 13, rng).mean()), 9) for _ in range(50)}
    assert len(means13) > 1                                               # L = 13 resamples genuinely vary


# ---- I04 -----------------------------------------------------------------------------------------------------------------------------------------
def rows_for(B, C):
    return [{"origin": f"2027-01-{k + 1:02d}", "clean": {"n": 10, "models": {"B_HIST": {"loss": b, "hit50": 5, "hit90": 9}, "D_RISK": {"loss": c, "hit50": 5, "hit90": 9},
                                                                              "D_EWMA": {"loss": c, "hit50": 5, "hit90": 9}, "B_POOL": {"loss": b, "hit50": 5, "hit90": 9}}}} for k, (b, c) in enumerate(zip(B, C))]


def test_the_published_ratio_is_the_ratio_of_means_and_the_frozen_test_shifts_by_the_mean_baseline(monkeypatch):
    B = [2.0, 4.0, 6.0, 8.0, 2.0, 4.0, 6.0, 8.0, 3.0, 5.0]
    C = [1.0, 3.0, 6.0, 7.0, 2.5, 3.0, 5.0, 8.5, 2.0, 5.0]
    pl = EV.PairedLosses(tuple(f"d{k}" for k in range(10)), tuple(B), tuple(C))
    d = np.array(B) - np.array(C)                                          # by hand: [1, 1, 0, 1, -0.5, 1, 1, -0.5, 1, 0], mean 0.5; mean B = 4.8
    assert math.isclose(pl.ratio_of_means(), 0.5 / 4.8)
    assert math.isclose(DM.aggregate(rows_for(B, C), "clean")["r"], 0.5 / 4.8)                         # the frozen aggregate publishes the same number
    assert not math.isclose(np.mean(d / np.array(B)), 0.5 / 4.8)                                         # and it is not the mean of ratios
    seen = []
    monkeypatch.setattr(DM, "_p", lambda x: seen.append(np.array(x)) or 0.5)
    monkeypatch.setattr(DM.INF, "empirical_size", lambda *a, **k: {13: 0.05, 26: 0.05, 52: 0.05, "worst": 0.05})
    DM.inference(list(d), float(np.mean(B)))
    assert any(np.allclose(x, pl.shifted_constant(DM.NONINFERIORITY_MARGIN)) for x in seen)            # characterisation: the test series is d_t + m * mean(B) ...
    assert not any(np.allclose(x, pl.shifted_per_date(DM.NONINFERIORITY_MARGIN)) for x in seen)       # ... never d_t + m * B_t
    m = 0.5
    a, b = pl.shifted_constant(m), pl.shifted_per_date(m)
    assert math.isclose(a.mean(), b.mean())                                                              # equal means ...
    var_hand = d.var() + m * m * np.var(B) + 2 * m * np.cov(d, B, bias=True)[0, 1]
    assert math.isclose(b.var(), var_hand) and not math.isclose(a.var(), b.var())                        # ... different variances
    with pytest.raises(ValueError):
        EV.PairedLosses(("a", "a"), (1.0, 2.0), (1.0, 2.0))


# ---- I10 -----------------------------------------------------------------------------------------------------------------------------------------
def test_range_comparisons_must_be_chronological_and_matched_and_say_what_the_legacy_comparison_confounds():
    ok = EV.RangeEvalSpec("NEW_RANGE", "RIDGE_RISK@abc", "POOLED_STANDARDISED", fit_cutoff_session=100, calibration="CROSS_FITTED", pool_weights="DATE_EQUAL",
                          pool_members=(("A", 50), ("B", 79)))
    sup = {("A", 120), ("B", 120)}
    assert EV.check_alignment(ok, sup, set(sup)) == []                     # 79 + 1 + 20 = 100: matured exactly at the cutoff
    late = EV.RangeEvalSpec("NEW_RANGE", "RIDGE_RISK@abc", "POOLED_STANDARDISED", 100, "SAME_FIT_RESIDUALS", "ROW", pool_members=(("A", 50), ("B", 80)))
    probs = EV.check_alignment(late, sup, {("A", 120)})
    assert any("mature after the fit cutoff" in p for p in probs) and any("supports differ" in p for p in probs) and any("weighted by ROW" in p for p in probs)
    w = EV.pool_weights({10: 300, 20: 100}, "ROW")
    assert w == {10: 0.75, 20: 0.25} and EV.pool_weights({10: 300, 20: 100}, "DATE_EQUAL") == {10: 0.5, 20: 0.5}
    assert len(EV.LEGACY_COMPARISON_CONFOUNDS) == 4 and any("scale model" in c for c in EV.LEGACY_COMPARISON_CONFOUNDS) and any("pooling" in c for c in EV.LEGACY_COMPARISON_CONFOUNDS)


# ---- I13 -----------------------------------------------------------------------------------------------------------------------------------------
def test_date_balanced_mae_by_hand_and_reconciled_denominators():
    dates = ["d1", "d1", "d1", "d2"]
    y = [1.0, -2.0, 3.0, 10.0]                                             # simple returns, percentage points
    yhat = [0.0, 0.0, 0.0, 0.0]
    assert EV.date_balanced_mae(dates, y, yhat) == 6.0                     # by hand: d1 (1 + 2 + 3) / 3 = 2; d2 10; mean of dates 6
    assert EV.row_pooled_mae(y, yhat) == 4.0                               # rows pooled: 16 / 4
    c = EV.support_counts(eligible=[1, 1, 1, 1, 1, 0], observed=[1, 1, 1, 0, 1, 1], candidate=[1, 1, 0, 1, 1, 1], comparator=[1, 0, 1, 1, 1, 1])
    assert c == {"all_eligible": 5, "observable": 4, "unobservable": 1, "candidate_covered": 4, "comparator_covered": 4, "paired": 2, "observable_not_paired": 2}
    spec = EV.PointEvalSpec()
    assert any("larger rosters weigh more" in m for m in spec.mismatches()) and any("squared loss, evaluated on absolute" in m for m in spec.mismatches())


# ---- training-only transforms under future poisoning; maturity boundaries --------------------------------------------------------------------------
class FakeStudy:
    def __init__(self, N=30, D=400, F=4, seed=1):
        rng = np.random.default_rng(seed)
        self.X = rng.normal(size=(D, N, F))

    def origin(self, j):
        return np.arange(self.X.shape[1]), self.X[j], None, None


def test_the_replay_trainer_is_invariant_to_poisoned_labels_that_were_not_yet_matured():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
    import replay_earnings as RE
    st = FakeStudy()
    rng = np.random.default_rng(2)
    y = rng.normal(0, 0.05, size=(30, 400))
    origins = list(range(0, 300, 5))
    s = 260
    base = RE.Trainer(st, y, origins).fit(s)
    y2 = y.copy()
    for j in origins:
        if j + RE.H + 2 > s:
            y2[:, j] = 50.0                                                # extreme FUTURE labels (and the validation rows' future)
    poisoned = RE.Trainer(st, y2, origins).fit(s)
    assert base["alpha"] == poisoned["alpha"] and np.array_equal(base["model"]["coef"] if isinstance(base["model"], dict) else np.asarray(base["model"][0]), poisoned["model"]["coef"] if isinstance(poisoned["model"], dict) else np.asarray(poisoned["model"][0]))
    assert base["last_train_origin"] == max(j for j in origins if j + RE.H + 2 <= s)


@pytest.mark.parametrize("h", [5, 20, 60])
def test_a_label_exactly_at_the_maturity_boundary_enters_and_one_session_later_does_not(h):
    origins = np.array([100, 101])
    s = 100 + 1 + h + NP.EMBARGO                                           # origin 100's label plus embargo ends exactly here
    assert NP.matured(origins, s, h=h).tolist() == [0]
    assert NP.matured(origins, s + 1, h=h).tolist() == [0, 1]
    if h == 20:
        assert RS.train_origins([100, 101], 100 + 1 + 20 + 1) == [100] and RS.train_origins([100, 101], 100 + 1 + 20 + 2) == [100, 101]


# ---- feed days: missing, zero, duplicate -------------------------------------------------------------------------------------------------------
def test_a_missing_feed_day_stays_unknown_and_an_observed_zero_stays_zero(tmp_path):
    rows = "20,1,AAA,EQ,1000,0,0.00\n20,2,BBB,EQ,500,250,50.00\n"
    (tmp_path / "2026-11-20.dat.gz").write_bytes(gzip.compress(rows.encode("latin-1")))
    traded, deliv = DV.load_arrays(tmp_path, ("2026-11-20", "2026-11-23"), ("AAA.NS", "BBB.NS"))
    assert deliv[0, 0] == 0.0 and traded[0, 0] == 1000.0                  # a genuine zero delivery is a zero
    assert np.isnan(traded[:, 1]).all() and np.isnan(deliv[:, 1]).all()  # the whole missing day is unknown, never zero


# ---- restore claims ------------------------------------------------------------------------------------------------------------------------------
def test_a_restore_claims_byte_identity_only_without_any_drift():
    ok = {"a": True, "b": True}
    assert IS.restore_claim(ok, True, True, "basis1", "basis1")["claim"] == "BYTE_IDENTICAL_REPRODUCTION"
    r = IS.restore_claim(ok, True, False, "basis1", "basis1")
    assert r["claim"] == "REPRODUCED_WITH_DRIFT" and r["drift"] == ["RUNTIME_CHANGED"]
    assert IS.restore_claim(ok, True, True, "basis1", "basis2")["drift"] == ["PROVIDER_BASIS_CHANGED"]
    assert IS.restore_claim(ok, True, True, "basis1", None)["claim"] == "REPRODUCED_WITH_DRIFT"          # an unchecked basis is never assumed equal
    assert IS.restore_claim({"a": True, "b": False}, True, True, "x", "x") == {"claim": "NOT_REPRODUCED", "drift": [], "failed_checks": ["b"]}
