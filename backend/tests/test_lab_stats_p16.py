"""P16 statistics: independent numerical oracles (hand-computed goldens, Fraction re-implementations and seeded properties)."""
from __future__ import annotations

import math
import random
import statistics
from fractions import Fraction
from hashlib import sha256

import pytest

from app.research.lab import stats as S
from tests import p16_oracles as O


def close(a, b, rel=1e-12, abs_=1e-14):
    return math.isclose(a, b, rel_tol=rel, abs_tol=abs_)


def gauss_series(seed, n, mu=0.0, sd=1.0):
    r = random.Random(seed)
    return [r.gauss(mu, sd) for _ in range(n)]


# ------------------------------------------------------------------ returns / curve metrics
def test_total_return_golden():
    m = S.total_return([100.0, 110.0, 99.0])
    assert m["state"] == "AVAILABLE" and close(m["value"], -0.01)
    assert close(S.total_return([50.0, 75.0])["value"], 0.5)
    assert S.total_return([100.0])["state"] == "INSUFFICIENT_SAMPLE" and S.total_return([100.0])["value"] is None
    assert S.total_return([0.0, 5.0])["state"] == "UNDEFINED"


def test_annualised_return_golden_and_edges():
    # 22 points = 21 returns; (1.1)^(252/21) - 1 = 1.1^12 - 1
    curve = [100.0] * 21 + [110.0]
    m = S.annualised_return(curve)
    assert m["state"] == "AVAILABLE" and close(m["value"], 1.1 ** 12 - 1)
    assert close(m["value"], 2.138428376721, rel=1e-11)
    # 20 returns: undefined (insufficient), never a number
    short = S.annualised_return([100.0] * 20 + [110.0])
    assert short["state"] == "INSUFFICIENT_SAMPLE" and short["value"] is None
    # non-positive terminal equity
    dead = S.annualised_return([100.0] * 21 + [0.0])
    assert dead["state"] == "UNDEFINED" and dead["value"] is None
    neg = S.annualised_return([100.0] * 21 + [-5.0])
    assert neg["value"] is None
    # 42 returns doubling: 2^(252/42) - 1 = 63
    m2 = S.annualised_return([100.0] * 42 + [200.0])
    assert close(m2["value"], 2 ** 6 - 1)
    # a loss
    m3 = S.annualised_return([100.0] * 21 + [90.0])
    assert close(m3["value"], 0.9 ** 12 - 1)


def test_volatility_sample_std_times_sqrt252():
    # returns 0.01, 0.03: sample variance = ((0.01)^2 + (0.01)^2)/(2-1) = 2e-4
    m = S.volatility([0.01, 0.03])
    assert close(m["value"], math.sqrt(2e-4 * 252))
    r = [0.01, -0.02, 0.015, 0.0, 0.03, -0.01]
    assert close(S.volatility(r)["value"], statistics.stdev(r) * math.sqrt(252))
    assert S.volatility([0.01])["state"] == "INSUFFICIENT_SAMPLE" and S.volatility([])["value"] is None
    # population (n) std would differ: guard against the wrong divisor
    assert not close(S.volatility([0.01, 0.03])["value"], statistics.pstdev([0.01, 0.03]) * math.sqrt(252))
    # flat curve has zero volatility, which is a legitimate number
    assert S.volatility([0.0, 0.0, 0.0])["value"] == 0.0


def test_sharpe_golden_rf_and_undefined_states():
    r = [0.01, 0.03]
    m = S.sharpe(r)
    assert close(m["value"], math.sqrt(504))          # 0.02 / sqrt(2e-4) * sqrt(252) = sqrt(2)*sqrt(252)
    rf = 1.05 ** (1 / 252) - 1
    m2 = S.sharpe(r, rf_annual=0.05)
    assert close(m2["value"], (0.02 - rf) / math.sqrt(2e-4) * math.sqrt(252))
    assert m2["value"] < m["value"]
    r3 = [0.01, -0.02, 0.015, 0.0, 0.03, -0.01]
    assert close(S.sharpe(r3)["value"], statistics.mean(r3) / statistics.stdev(r3) * math.sqrt(252))
    for flat in ([0.01] * 5, [0.0] * 30, [0.0, 0.0]):
        f = S.sharpe(flat)
        assert f["state"] == "UNDEFINED" and f["reason"] == "ZERO_VOLATILITY" and f["value"] is None
    for few in ([], [0.02]):
        f = S.sharpe(few)
        assert f["state"] == "INSUFFICIENT_SAMPLE" and f["value"] is None


def test_sharpe_flat_with_riskfree_still_undefined():
    # a constant return series has zero excess dispersion whatever the risk-free rate
    f = S.sharpe([0.001] * 10, rf_annual=0.06)
    assert f["state"] == "UNDEFINED" and f["reason"] == "ZERO_VOLATILITY"


def test_returns_from_equity_golden_and_guard():
    assert S.returns_from_equity([100.0, 110.0, 99.0]) == pytest.approx([0.1, -0.1])
    with pytest.raises(ValueError):
        S.returns_from_equity([100.0, 0.0, 5.0])


def test_max_drawdown_golden_multi_peak():
    v = [100, 120, 90, 110, 125, 100, 130, 117]
    m = S.max_drawdown([float(x) for x in v])
    assert m["state"] == "AVAILABLE"
    assert close(m["depth"], 90 / 120 - 1)            # -0.25 (120 -> 90); later drawdowns are -0.2 and -0.1
    assert (m["peak_position"], m["trough_position"]) == (1, 2)
    assert m["duration_sessions"] == 1
    assert m["recovery_position"] == 4                # first value >= 120 after the trough is 125 at index 4
    assert m["ongoing"] is False


def test_max_drawdown_longest_underwater_peak_to_recovery():
    # DEFINITIONS: the longest underwater spell runs "peak to recovery or to the end".
    # Peak 120 at 1, recovered at 4 -> 3 sessions peak-to-recovery (the same position arithmetic as duration = trough - peak).
    # Other spells: 125@4 -> recovered 130@6 = 2; 130@6 -> end@7 = 1.
    v = [100.0, 120.0, 90.0, 110.0, 125.0, 100.0, 130.0, 117.0]
    assert S.max_drawdown(v)["longest_underwater_sessions"] == 3


def test_max_drawdown_longest_underwater_ongoing_runs_to_end():
    # peak 100@0, never recovered, end at index 4 -> 4 sessions
    m = S.max_drawdown([100.0, 90.0, 95.0, 80.0, 99.0])
    assert m["longest_underwater_sessions"] == 4 and m["ongoing"] is True and m["recovery_position"] is None
    assert close(m["depth"], -0.2) and (m["peak_position"], m["trough_position"]) == (0, 3)


def test_max_drawdown_includes_starting_equity_and_ongoing():
    m = S.max_drawdown([100.0, 90.0, 80.0])
    assert close(m["depth"], -0.2) and m["ongoing"] is True and m["recovery_position"] is None
    assert (m["peak_position"], m["trough_position"], m["duration_sessions"]) == (0, 2, 2)


def test_max_drawdown_monotone_rising_has_zero_depth():
    m = S.max_drawdown([100.0, 101.0, 102.0, 110.0])
    assert m["depth"] == 0.0 and m["ongoing"] is False and m["recovery_position"] is None
    assert m["duration_sessions"] == 0 and m["longest_underwater_sessions"] == 0
    flat = S.max_drawdown([100.0, 100.0, 100.0])
    assert flat["depth"] == 0.0 and flat["ongoing"] is False


def test_max_drawdown_recovery_requires_regaining_the_peak():
    # 100 -> 50 -> 99.99 is not recovered; 100.0 exactly counts
    assert S.max_drawdown([100.0, 50.0, 99.99])["recovery_position"] is None
    assert S.max_drawdown([100.0, 50.0, 100.0])["recovery_position"] == 2
    assert S.max_drawdown([100.0])["state"] == "INSUFFICIENT_SAMPLE"


def test_max_drawdown_matches_brute_force_on_random_curves():
    for seed in range(40):
        r = random.Random(seed)
        v = [100.0]
        for _ in range(30):
            v.append(v[-1] * (1 + r.uniform(-0.05, 0.05)))
        worst = min(v[j] / max(v[: j + 1]) - 1 for j in range(len(v)))
        assert close(S.max_drawdown(v)["depth"], worst)


# ------------------------------------------------------------------ ranks / correlation
def test_average_ranks_ties_share_mean_rank():
    assert S.average_ranks([10, 20, 20, 30]) == [1.0, 2.5, 2.5, 4.0]
    assert S.average_ranks([3, 3, 3]) == [2.0, 2.0, 2.0]
    assert S.average_ranks([5, 1, 3]) == [3.0, 1.0, 2.0]
    assert S.average_ranks([1, 2, 2, 2, 9]) == [1.0, 3.0, 3.0, 3.0, 5.0]
    for seed in range(20):
        xs = [random.Random(seed).choice([1, 2, 3, 4]) for _ in range(1)] + [random.Random(seed * 7 + k).choice([1, 2, 3, 4, 5]) for k in range(11)]
        assert S.average_ranks(xs) == O.ranks_oracle(xs)
        assert math.isclose(sum(S.average_ranks(xs)), len(xs) * (len(xs) + 1) / 2)


def test_spearman_exact_and_tied_golden():
    assert close(S.spearman([1, 2, 3, 4, 5], [5, 4, 3, 2, 1])["value"], -1.0)
    assert close(S.spearman([1, 2, 3, 4, 5], [1, 8, 27, 64, 125])["value"], 1.0)   # monotone but non-linear: rank correlation is exactly 1
    # y ranks [1, 2.5, 2.5, 4, 5]: Sxy = 9.5, Sxx = 10, Syy = 9.5  =>  r = 9.5 / sqrt(95) = sqrt(95) / 10
    m = S.spearman([1, 2, 3, 4, 5], [1, 2, 2, 4, 5])
    assert m["state"] == "AVAILABLE" and close(m["value"], math.sqrt(95) / 10)
    # order of the observations must not matter
    perm = [3, 0, 4, 1, 2]
    assert close(S.spearman([[1, 2, 3, 4, 5][i] for i in perm], [[1, 2, 2, 4, 5][i] for i in perm])["value"], math.sqrt(95) / 10)


def test_spearman_is_invariant_to_monotone_transform_and_matches_pearson_of_ranks():
    r = random.Random(11)
    x = [r.gauss(0, 1) for _ in range(30)]
    y = [r.gauss(0, 1) + 0.5 * a for a in x]
    s1 = S.spearman(x, y)["value"]
    s2 = S.spearman([math.exp(a) for a in x], [b ** 3 for b in y])["value"]
    assert close(s1, s2, rel=1e-12)
    rx, ry = O.ranks_oracle(x), O.ranks_oracle(y)
    expect = statistics.correlation(rx, ry)
    assert close(s1, expect, rel=1e-10)


def test_spearman_undefined_and_insufficient():
    c = S.spearman([1, 2, 3, 4, 5], [2, 2, 2, 2, 2])
    assert c["state"] == "UNDEFINED" and c["reason"] == "CONSTANT_COLUMN" and c["value"] is None
    c2 = S.spearman([7, 7, 7, 7, 7, 7], [1, 2, 3, 4, 5, 6])
    assert c2["value"] is None and c2["state"] == "UNDEFINED"
    for n in (0, 1, 4):
        m = S.spearman(list(range(n)), list(range(n)))
        assert m["state"] == "INSUFFICIENT_SAMPLE" and m["value"] is None
    with pytest.raises(ValueError):
        S.spearman([1, 2, 3], [1, 2])


def test_pearson_golden():
    assert close(S.pearson([1, 2, 3], [2, 4, 6]), 1.0)
    assert close(S.pearson([1, 2, 3], [3, 2, 1]), -1.0)
    assert S.pearson([1, 1, 1], [1, 2, 3]) is None
    assert S.pearson([1, 2], [1, 2, 3]) is None and S.pearson([1], [1]) is None
    x, y = [1.0, 2.0, 4.0, 7.0], [2.0, 1.0, 5.0, 9.0]
    assert close(S.pearson(x, y), statistics.correlation(x, y))


# ------------------------------------------------------------------ HAC
SERIES = [1.0, 3.0, 2.0, 5.0, 4.0, 6.0]


def test_hac_hand_computed_goldens():
    # mean 3.5, d = [-2.5, -.5, -1.5, 1.5, .5, 2.5]; g0 = 35/12, g1 = 7/24, g2 = 1
    m0 = S.hac_mean(SERIES, 0)
    assert m0["state"] == "AVAILABLE" and close(m0["mean"], 3.5)
    assert close(m0["se"] ** 2, 17.5 / 36)
    assert close(m0["t"], 3.5 / math.sqrt(17.5 / 36))
    m1 = S.hac_mean(SERIES, 1)
    assert close(m1["se"] ** 2, 19.25 / 36)           # (g0 + 2 * 1/2 * g1) / 6
    m2 = S.hac_mean(SERIES, 2)
    assert close(m2["se"] ** 2, 143 / 216)            # (35/12 + 2*(2/3*7/24 + 1/3*1)) / 6 = (143/36)/6
    assert close(m2["t"], 3.5 / math.sqrt(143 / 216))
    assert (m2["lags"], m2["n"]) == (2, 6)


@pytest.mark.parametrize("lags", [0, 1, 2, 3, 4])
def test_hac_matches_fraction_oracle(lags):
    r = random.Random(100 + lags)
    xs = [round(r.gauss(0.1, 1), 4) for _ in range(40)]
    m, var = O.hac_oracle(xs, lags)
    got = S.hac_mean(xs, lags)
    assert close(got["mean"], float(m)) and close(got["se"] ** 2, float(var), rel=1e-9)


def test_hac_L0_equals_classical_se_with_n_divisor():
    xs = gauss_series(5, 50)
    m = statistics.fmean(xs)
    var_mean = sum((x - m) ** 2 for x in xs) / 50 / 50       # population variance / n
    assert close(S.hac_mean(xs, 0)["se"] ** 2, var_mean, rel=1e-10)


def test_hac_positive_autocorrelation_inflates_se():
    # AR(1)-like series; Newey-West with lags must give a larger se than naive
    r = random.Random(3)
    x, xs = 0.0, []
    for _ in range(300):
        x = 0.8 * x + r.gauss(0, 1)
        xs.append(x)
    assert S.hac_mean(xs, 8)["se"] > 1.5 * S.hac_mean(xs, 0)["se"]


def test_hac_insufficient_and_undefined():
    assert S.hac_mean([1.0, 2.0], 0)["state"] == "INSUFFICIENT_SAMPLE"
    assert S.hac_mean([1.0, 2.0, 3.0], 3)["state"] == "INSUFFICIENT_SAMPLE"
    assert S.hac_mean([1.0, 2.0, 3.0], 5)["se"] is None
    c = S.hac_mean([2.0] * 8, 2)
    assert c["state"] == "UNDEFINED" and c["se"] is None and c["t"] is None


# ------------------------------------------------------------------ multiple testing
def test_holm_textbook_values():
    p = {"a": 0.01, "b": 0.04, "c": 0.03, "d": 0.005}
    # sorted .005,.01,.03,.04 -> 4*.005=.02, 3*.01=.03, 2*.03=.06, 1*.04=.04 -> running max .06
    h = S.holm(p)
    assert h == pytest.approx({"d": 0.02, "a": 0.03, "c": 0.06, "b": 0.06})
    h5 = S.holm({"1": 0.01, "2": 0.02, "3": 0.03, "4": 0.04, "5": 0.05})
    assert h5 == pytest.approx({"1": 0.05, "2": 0.08, "3": 0.09, "4": 0.09, "5": 0.09})


def test_benjamini_hochberg_textbook_values():
    p = {"a": 0.01, "b": 0.04, "c": 0.03, "d": 0.005}
    b = S.benjamini_hochberg(p)
    # i=4: .04*4/4 = .04; i=3: .03*4/3 = .04; i=2: .01*4/2 = .02; i=1: .005*4 = .02 ; running min from the top
    assert b == pytest.approx({"b": 0.04, "c": 0.04, "a": 0.02, "d": 0.02})
    b5 = S.benjamini_hochberg({"1": 0.01, "2": 0.02, "3": 0.03, "4": 0.04, "5": 0.05})
    assert b5 == pytest.approx({k: 0.05 for k in "12345"})
    # Benjamini-Hochberg (1995) example: 15 p-values
    ps = [0.0001, 0.0004, 0.0019, 0.0095, 0.0201, 0.0278, 0.0298, 0.0344, 0.0459, 0.3240, 0.4262, 0.5719, 0.6528, 0.7590, 1.000]
    adj = S.benjamini_hochberg({f"h{i:02d}": p for i, p in enumerate(ps)})
    exp = O.bh_oracle({f"h{i:02d}": p for i, p in enumerate(ps)})
    assert adj == pytest.approx(exp)
    assert adj["h00"] == pytest.approx(0.0015) and adj["h01"] == pytest.approx(0.003)    # 15*.0001 ; 15*.0004/2


def test_adjustments_cap_at_one_monotone_and_order_independent():
    r = random.Random(8)
    for trial in range(40):
        m = r.randint(1, 12)
        p = {f"k{i}": r.choice([r.random(), r.random() ** 3, 1.0, 0.5]) for i in range(m)}
        items = list(p.items())
        shuffled = dict(r.sample(items, len(items)))
        for fn, oracle in ((S.holm, O.holm_oracle), (S.benjamini_hochberg, O.bh_oracle)):
            a, b = fn(p), fn(shuffled)
            assert a == b
            exp = oracle(p)
            assert a == pytest.approx(exp, abs=1e-12)
            assert all(0.0 <= v <= 1.0 for v in a.values())
            assert all(a[k] >= p[k] - 1e-15 for k in p)                       # adjusted >= raw
            order = sorted(p, key=lambda k: p[k])
            assert all(a[order[i]] <= a[order[i + 1]] + 1e-15 for i in range(m - 1))   # monotone in raw p
        h, bh = S.holm(p), S.benjamini_hochberg(p)
        assert all(bh[k] <= h[k] + 1e-12 for k in p)                          # BH is never more conservative than Holm


def test_adjustments_capped_at_one_golden_and_single_value():
    assert S.holm({"a": 0.5, "b": 0.9}) == pytest.approx({"a": 1.0, "b": 1.0})
    assert S.holm({"a": 0.3}) == {"a": 0.3} and S.benjamini_hochberg({"a": 0.3}) == {"a": 0.3}
    assert S.holm({}) == {} and S.benjamini_hochberg({}) == {}
    assert S.holm({"a": 0.6, "b": 0.7, "c": 0.8})["a"] == 1.0


# ------------------------------------------------------------------ bucket spread
def test_bucket_spread_golden():
    sig = list(range(1, 16))
    out = [float(s * s) for s in sig]
    sh = random.Random(1).sample(range(15), 15)
    m = S.bucket_spread([sig[i] for i in sh], [out[i] for i in sh])
    # 5 buckets of 3: top (169+196+225)/3 - bottom (1+4+9)/3 = 576/3 = 192
    assert m["state"] == "AVAILABLE" and close(m["value"], 192.0) and (m["buckets"], m["bucket_size"]) == (5, 3)
    m6 = S.bucket_spread([1, 2, 3, 4, 5, 6], [10.0, 20.0, 30.0, 40.0, 50.0, 60.0])
    assert close(m6["value"], 55.0 - 15.0) and (m6["buckets"], m6["bucket_size"]) == (3, 2)
    s14 = list(range(1, 15))
    m14 = S.bucket_spread(s14, [float(x) for x in s14])
    assert (m14["buckets"], m14["bucket_size"]) == (3, 4) and close(m14["value"], 12.5 - 2.5)   # n = 14 < 15 => 3 buckets
    # a decreasing relation gives a negative spread
    assert close(S.bucket_spread(s14, [-float(x) for x in s14])["value"], -10.0)


def test_bucket_spread_insufficient():
    for n in (0, 3, 5):
        m = S.bucket_spread(list(range(n)), [1.0] * n)
        assert m["state"] == "INSUFFICIENT_SAMPLE" and m["value"] is None


# ------------------------------------------------------------------ block bootstrap
def test_block_indices_structure_and_range():
    for n, block in ((20, 4), (23, 5), (10, 1), (10, 10), (7, 3)):
        rng = random.Random(n * 31 + block)
        for _ in range(50):
            idx = S.block_indices(n, block, rng)
            assert len(idx) == n and all(0 <= i < n for i in idx)
            for k in range(0, n, block):
                run = idx[k:k + block]
                assert run == list(range(run[0], run[0] + len(run)))          # consecutive positions inside a block
                assert 0 <= run[0] <= n - block                               # block start never runs off the end
    assert S.block_indices(8, 8, random.Random(1)) == list(range(8))


def test_block_indices_every_start_is_reachable_and_roughly_uniform():
    n, block = 12, 3
    rng = random.Random(5)
    starts = []
    for _ in range(3000):
        starts.append(S.block_indices(n, block, rng)[0])
    counts = [starts.count(s) for s in range(n - block + 1)]
    assert all(c > 0 for c in counts)
    expected = 3000 / (n - block + 1)
    assert all(abs(c - expected) < 5 * math.sqrt(expected) for c in counts)


def test_rng_for_deterministic_and_seed_sensitive():
    a, b = S.rng_for(7, "ci", "x"), S.rng_for(7, "ci", "x")
    assert [a.random() for _ in range(5)] == [b.random() for _ in range(5)]
    assert S.rng_for(7, "ci", "x").random() != S.rng_for(8, "ci", "x").random()
    assert S.rng_for(7, "ci", "x").random() != S.rng_for(7, "p", "x").random()
    assert S.rng_for(7, "ci", "x").random() != S.rng_for(7, "ci", "y").random()


def _oracle_ci(series, stat, block, resamples, seed, level, label=""):
    rng = random.Random(int(sha256("|".join([str(seed), "ci", label]).encode()).hexdigest()[:15], 16))
    n = len(series)
    span = n - block + 1
    draws = []
    for _ in range(resamples):
        idx = []
        while len(idx) < n:
            st = min(int(rng.random() * span), span - 1)
            idx.extend(range(st, st + block))
        draws.append(stat([series[i] for i in idx[:n]]))
    draws.sort()
    alpha = 1 - Fraction(str(level))
    lo_rank = max(1, math.ceil(alpha / 2 * resamples))              # nearest-rank (1-based)
    hi_rank = min(resamples, math.ceil((1 - alpha / 2) * resamples))
    return draws[lo_rank - 1], draws[hi_rank - 1]


def test_bootstrap_ci_matches_independent_reimplementation():
    series = gauss_series(21, 60, 0.2, 1.0)
    got = S.bootstrap_ci(series, statistics.fmean, block=3, resamples=500, seed=99, level=0.95, label="L")
    lo, hi = _oracle_ci(series, statistics.fmean, 3, 500, 99, 0.95, "L")
    assert got["state"] == "AVAILABLE"
    assert close(got["low"], lo, rel=1e-9) and close(got["high"], hi, rel=1e-9)
    assert got["method"] == "MOVING_BLOCK_BOOTSTRAP_PERCENTILE" and got["block_length"] == 3 and got["resamples"] == 500
    assert close(got["point"], statistics.fmean(series), rel=1e-12)


def test_percentile_ci_nearest_rank_boundaries():
    draws = [float(i) for i in range(1, 501)]
    # B = 500, 95%: ranks ceil(12.5) = 13 and ceil(487.5) = 488
    assert S.percentile_ci(draws, 0.95) == (13.0, 488.0)
    # B = 200, 95%: rank ceil(0.025 * 200) = 5 exactly and ceil(0.975 * 200) = 195 exactly (nearest-rank)
    d200 = [float(i) for i in range(1, 201)]
    assert S.percentile_ci(d200, 0.95) == (5.0, 195.0)
    d1000 = [float(i) for i in range(1, 1001)]
    assert S.percentile_ci(d1000, 0.90) == (50.0, 950.0)


def test_bootstrap_ci_deterministic_and_seed_sensitive():
    series = gauss_series(2, 80)
    a = S.bootstrap_ci(series, statistics.fmean, block=2, resamples=300, seed=1)
    b = S.bootstrap_ci(series, statistics.fmean, block=2, resamples=300, seed=1)
    c = S.bootstrap_ci(series, statistics.fmean, block=2, resamples=300, seed=2)
    assert a == b
    assert (a["low"], a["high"]) != (c["low"], c["high"])
    d = S.bootstrap_ci(series, statistics.fmean, block=2, resamples=300, seed=1, label="other")
    assert (a["low"], a["high"]) != (d["low"], d["high"])


def test_bootstrap_ci_contains_point_and_narrows_with_n():
    widths = {}
    for n in (30, 120, 480):
        series = gauss_series(77, n, 0.1, 1.0)
        ci = S.bootstrap_ci(series, statistics.fmean, block=2, resamples=400, seed=5)
        assert ci["low"] <= ci["point"] <= ci["high"]
        widths[n] = ci["high"] - ci["low"]
    assert widths[30] > widths[120] > widths[480]
    # roughly 1/sqrt(n) scaling (loose)
    assert 0.15 < widths[480] / widths[30] < 0.6


def test_bootstrap_ci_short_or_undefined_samples_are_not_numbers():
    short = S.bootstrap_ci(gauss_series(1, 9), statistics.fmean, block=1, resamples=200, seed=1)
    assert short["state"] == "INSUFFICIENT_SAMPLE" and short["low"] is None and short["high"] is None
    blk = S.bootstrap_ci(gauss_series(1, 30), statistics.fmean, block=16, resamples=200, seed=1)       # n < 2 * block
    assert blk["state"] == "INSUFFICIENT_SAMPLE" and blk["low"] is None and blk["reason"] == "SAMPLE_TOO_SHORT_FOR_BLOCK_LENGTH"
    empty = S.bootstrap_ci([], statistics.fmean, block=1, resamples=200, seed=1)
    assert empty["state"] == "INSUFFICIENT_SAMPLE" and empty["low"] is None
    undefined = S.bootstrap_ci(gauss_series(1, 40), lambda xs: None, block=2, resamples=200, seed=1)
    assert undefined["state"] == "UNDEFINED" and undefined["low"] is None and undefined["high"] is None
    calls = {"n": 0}

    def flaky(xs):
        calls["n"] += 1
        return 0.5 if calls["n"] == 1 or calls["n"] % 2 == 0 else None      # point defined, half of the resamples undefined
    f = S.bootstrap_ci(gauss_series(1, 40), flaky, block=2, resamples=200, seed=1)
    assert f["state"] == "UNDEFINED" and f["low"] is None and f["reason"] == "STATISTIC_UNDEFINED_IN_MANY_RESAMPLES"


def test_bootstrap_ci_monte_carlo_coverage_sanity():
    covered, worlds = 0, 120
    for w in range(worlds):
        series = gauss_series(1000 + w, 50, 0.3, 1.0)
        ci = S.bootstrap_ci(series, statistics.fmean, block=1, resamples=200, seed=w, level=0.95)
        covered += ci["low"] <= 0.3 <= ci["high"]
    rate = covered / worlds
    assert 0.86 <= rate <= 0.995, rate


def test_mean_pvalue_properties():
    pos = [1.0 + x for x in gauss_series(3, 60)]
    p = S.mean_pvalue_gt_zero(pos, block=2, resamples=500, seed=1)
    assert 1 / 501 <= p < 0.01
    neg = [-1.0 + x for x in gauss_series(4, 60)]
    assert S.mean_pvalue_gt_zero(neg, block=2, resamples=500, seed=1) > 0.99
    assert S.mean_pvalue_gt_zero([-1.0] * 40, block=2, resamples=300, seed=1) == pytest.approx(1.0)
    # an all-positive deterministic series: centred resamples never reach 2*mean => p = 1/(B+1)
    assert S.mean_pvalue_gt_zero([1.0] * 40, block=2, resamples=300, seed=1) == pytest.approx(1 / 301)   # centred resamples are 0 < mean = 1: no hits
    a = S.mean_pvalue_gt_zero(pos, block=2, resamples=300, seed=7, label="x")
    assert a == S.mean_pvalue_gt_zero(pos, block=2, resamples=300, seed=7, label="x")


def test_mean_pvalue_short_sample_is_none():
    assert S.mean_pvalue_gt_zero(gauss_series(1, 9), block=1, resamples=100, seed=1) is None
    assert S.mean_pvalue_gt_zero(gauss_series(1, 15), block=8, resamples=100, seed=1) is None


def test_mean_pvalue_is_not_anticonservative_on_noise():
    ps = [S.mean_pvalue_gt_zero(gauss_series(500 + w, 60), block=2, resamples=300, seed=w) for w in range(60)]
    assert all(1 / 301 <= p <= 1.0 for p in ps)
    small = sum(p < 0.05 for p in ps) / len(ps)
    assert small <= 0.15, small                                      # nominal 5%
    assert 0.3 < statistics.fmean(ps) < 0.7


# ------------------------------------------------------------------ reality check
def _candidates(seed, k, n, mus=None):
    r = random.Random(seed)
    mus = mus or [0.0] * k
    return {f"c{i:02d}": [r.gauss(mus[i], 1.0) for _ in range(n)] for i in range(k)}


def test_reality_check_statistic_and_best_are_hand_computable():
    cands = {"a": [0.1, 0.2, 0.3] * 10, "b": [-0.1, 0.0, 0.1] * 10, "z": [0.1, 0.2, 0.3] * 10}
    rc = S.reality_check(cands, block=2, resamples=200, seed=3)
    assert rc["state"] == "AVAILABLE"
    assert rc["best"] == "z"                                         # tie on the mean: the lexicographically largest name (max over (mean, name))
    assert close(rc["statistic"], math.sqrt(30) * 0.2)
    assert (rc["n"], rc["candidates"], rc["block_length"], rc["resamples"]) == (30, 3, 2, 200)


def test_reality_check_noise_not_tiny_and_signal_small():
    p_noise = []
    for w in range(24):
        rc = S.reality_check(_candidates(900 + w, 10, 100), block=2, resamples=300, seed=w)
        assert 1 / 301 <= rc["p_value"] <= 1.0
        p_noise.append(rc["p_value"])
    assert sum(p < 0.05 for p in p_noise) / len(p_noise) <= 0.2
    assert statistics.fmean(p_noise) > 0.3
    mus = [0.0] * 9 + [0.5]
    rc = S.reality_check(_candidates(31, 10, 100, mus), block=2, resamples=400, seed=2)
    assert rc["best"] == "c09" and rc["p_value"] < 0.05


def test_reality_check_all_negative_candidates_p_near_one():
    rc = S.reality_check(_candidates(5, 6, 80, [-0.5] * 6), block=2, resamples=300, seed=2)
    assert rc["p_value"] > 0.9


def test_reality_check_deterministic_and_seed_sensitive():
    c = _candidates(8, 5, 60)
    a = S.reality_check(c, block=2, resamples=300, seed=1)
    assert a == S.reality_check(dict(reversed(list(c.items()))), block=2, resamples=300, seed=1)      # input order is irrelevant
    ps = {S.reality_check(c, block=2, resamples=300, seed=s)["p_value"] for s in range(2, 8)}
    assert len(ps | {a["p_value"]}) > 1


def test_reality_check_guards_short_empty_or_misaligned():
    assert S.reality_check({}, block=2, resamples=100, seed=1)["state"] == "INSUFFICIENT_SAMPLE"
    short = S.reality_check(_candidates(1, 3, 9), block=1, resamples=100, seed=1)
    assert short["state"] == "INSUFFICIENT_SAMPLE" and short["p_value"] is None
    c = _candidates(1, 2, 40)
    c["c01"] = c["c01"][:39]
    assert S.reality_check(c, block=2, resamples=100, seed=1)["p_value"] is None
    blk = S.reality_check(_candidates(1, 2, 30), block=16, resamples=100, seed=1)
    assert blk["state"] == "INSUFFICIENT_SAMPLE" and blk["p_value"] is None


def test_reality_check_single_candidate_matches_independent_resampling():
    # with one candidate White's V*_b = sqrt(n) * (mean* - mean); replicate by hand with the documented generator
    series = gauss_series(61, 40, 0.15, 1.0)
    n, block, B, seed = 40, 2, 300, 4
    rng = random.Random(int(sha256(f"{seed}|rc".encode()).hexdigest()[:15], 16))
    span = n - block + 1
    m = statistics.fmean(series)
    v = math.sqrt(n) * m
    hits = 0
    for _ in range(B):
        total, taken = 0.0, 0
        while taken < n:
            st = min(int(rng.random() * span), span - 1)
            take = min(block, n - taken)
            total += sum(series[st:st + take])
            taken += take
        hits += math.sqrt(n) * (total / n - m) >= v
    expect = (1 + hits) / (B + 1)
    got = S.reality_check({"only": series}, block=block, resamples=B, seed=seed)
    assert got["p_value"] == pytest.approx(expect, abs=1e-12)


def test_definitions_are_declared():
    for key in ("total_return", "annualised_return", "volatility", "sharpe", "max_drawdown", "spearman_ic", "hac_se"):
        assert key in S.DEFINITIONS
