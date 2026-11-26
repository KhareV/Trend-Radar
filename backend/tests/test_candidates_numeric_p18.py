"""P18 numerics against hand-calculated and independent (numpy) oracles."""
import math

import numpy as np
import pytest

from app.research.candidates import numeric as N


def test_robust_z_hand_calculation_and_clip():
    z, state = N.robust_z([1, 2, 3, 4, 100], 3.0)
    # median 3, |dev| = 2,1,0,1,97 -> MAD 1 -> sigma 1.4826
    assert state == "OK"
    assert z[0] == pytest.approx(-2 / 1.4826) and z[2] == 0.0 and z[3] == pytest.approx(1 / 1.4826)
    assert z[4] == 3.0                                           # 97 / 1.4826 = 65.4 is clipped


def test_zero_mad_uses_scaled_mean_absolute_deviation_and_says_so():
    z, state = N.robust_z([1, 1, 1, 1, 5], 3.0)
    assert state == "MEANABS_FALLBACK"
    assert z[:4] == [0.0] * 4 and z[4] == 3.0                    # 4 / (0.8 * 1.2533) = 3.99 -> clipped


def test_constant_or_tiny_cross_sections_are_none_never_zero():
    assert N.robust_z([2.0, 2.0, 2.0], 3.0) == ([None] * 3, "DEGENERATE_SCALE")
    assert N.robust_z([2.0], 3.0) == ([None], "COHORT_TOO_SMALL")
    z, _ = N.robust_z([1.0, None, 3.0, 5.0], 3.0)
    assert z[1] is None and None not in (z[0], z[2], z[3])


def test_tied_ranks_are_averaged_and_order_independent():
    assert N.rank_pct([10, 20, 20, 30]) == [0.125, 0.5, 0.5, 0.875]
    base = [5.0, 1.0, 5.0, 3.0, 9.0]
    perm = [3, 0, 4, 2, 1]
    a, b = N.rank_pct(base), N.rank_pct([base[i] for i in perm])
    assert [a[i] for i in perm] == b


def test_sector_relative_suppression_reasons():
    ids = ["a", "b", "c", "d", "e", "f", "g"]
    sectors = {"a": "S1", "b": "S1", "c": "S1", "d": "S2", "e": "S2", "f": None, "g": "S3"}
    vals = {"a": 1.0, "b": 2.0, "c": 4.0, "d": 7.0, "e": None, "f": 3.0, "g": 8.0}
    z, why, sizes = N.sector_relative(ids, sectors, vals, clip_c=3.0, min_cohort=3, sector_policy="SECTOR_RELATIVE")
    assert z["a"] is not None and z["b"] is not None and z["c"] is not None
    assert why == {"d": "COHORT_TOO_SMALL", "e": "FACTOR_MISSING", "f": "SECTOR_UNMAPPED", "g": "COHORT_TOO_SMALL"}      # S2 has one present value; S3 a single member
    assert sizes == {"S1": 3, "S2": 1, "S3": 1} and all(z[k] is None for k in "defg")
    pooled, why2, _ = N.sector_relative(ids, sectors, vals, clip_c=3.0, min_cohort=3, sector_policy="CROSS_SECTION_ONLY")
    assert sum(v is not None for v in pooled.values()) == 6 and why2 == {"e": "FACTOR_MISSING"}


def _oracle_ridge(X, y, alpha):
    X, y = np.asarray(X, float), np.asarray(y, float)
    mu, sd = X.mean(0), X.std(0, ddof=1)
    Z = (X - mu) / sd
    w = np.linalg.solve(Z.T @ Z / len(y) + alpha * np.eye(X.shape[1]), Z.T @ (y - y.mean()) / len(y))
    return mu, sd, w, y.mean()


def test_ridge_matches_independent_numpy_solution():
    rng = np.random.default_rng(3)
    X = rng.normal(size=(60, 3))
    y = 0.4 * X[:, 0] - 0.2 * X[:, 2] + 0.1 * rng.normal(size=60)
    model = N.ridge_fit(X.tolist(), y.tolist(), 0.5)
    mu, sd, w, b = _oracle_ridge(X, y, 0.5)
    assert model["coef"] == pytest.approx(w, abs=1e-12) and model["intercept"] == pytest.approx(b, abs=1e-12)
    test = rng.normal(size=(5, 3))
    expect = b + ((test - mu) / sd) @ w
    assert N.ridge_predict(model, test.tolist()) == pytest.approx(expect, abs=1e-12)


def test_ridge_is_fitted_from_training_rows_only_and_is_deterministic():
    rng = np.random.default_rng(5)
    X = rng.normal(size=(40, 2)).tolist()
    y = rng.normal(size=40).tolist()
    a, b = N.ridge_fit(X, y, 1.0), N.ridge_fit(list(X), list(y), 1.0)
    assert a == b                                                   # bit-identical refit
    assert a["feature_means"] == pytest.approx(np.mean(X, axis=0), abs=1e-15)


def test_constant_training_column_gets_zero_weight_and_is_reported():
    X = [[1.0, v] for v in (0.1, 0.5, -0.3, 0.9, -0.7, 0.2)]
    y = [0.2, 0.9, -0.4, 1.0, -0.8, 0.1]
    m = N.ridge_fit(X, y, 0.1)
    assert m["constant_columns"] == [0] and N.ridge_predict(m, [[99.0, 0.0]]) == N.ridge_predict(m, [[-5.0, 0.0]])


def test_invalid_training_sample_is_refused():
    with pytest.raises(ValueError):
        N.ridge_fit([[1.0], [float("nan")]], [0.0, 1.0], 1.0)
    with pytest.raises(ValueError):
        N.ridge_fit([[1.0]], [0.0], 1.0)


def test_psi_is_zero_for_identical_and_positive_for_shifted():
    xs = [i / 100 for i in range(100)]
    edges = N.quantile_edges(xs)
    assert N.psi(xs, xs, edges) == pytest.approx(0.0, abs=1e-12)
    assert N.psi(xs, [v + 2 for v in xs], edges) > 1.0
    assert N.psi([], xs, edges) is None
    assert math.isfinite(N.psi(xs, [5.0] * 50, edges))
