"""the fixed-prediction bound used in the accuracy audit: hand-worked example with a NONZERO current contribution, the exact range of the change, and a brute-force check over random rows."""
from __future__ import annotations

import numpy as np
import pytest

from app.forecast import auditbounds as AB


def test_hand_worked_example_with_a_nonzero_current_contribution():
    m, b, a = 3.0, 0.0, 2.0                                    # model +3.0 pp, baseline 0.0 pp, actual +2.0 pp
    c = float(AB.contribution(m, b, a))
    assert c == 1.0                                            # |0 - 2| - |3 - 2| = 2 - 1
    d = abs(m - b)
    assert d == 3.0
    # the actual could in truth have been anything: the contribution can fall to -d or rise to +d
    assert float(AB.contribution(m, b, -5.0)) == -3.0          # |0 + 5| - |3 + 5| = 5 - 8
    assert float(AB.contribution(m, b, 10.0)) == 3.0           # |0 - 10| - |3 - 10| = 10 - 7
    r = AB.bounds([m], [b], [a], [1.0])
    assert r["max_decrease"] == 4.0 and r["max_increase"] == 2.0          # change in [-(d + c), +(d - c)] = [-4, +2]: NOT +-d = +-3
    assert (r["min_gain_after_correction"], r["max_gain_after_correction"]) == (-3.0, 3.0)
    assert r["max_abs_change"] == 4.0 > d                       # the loose statement 'the change is at most d' is false when c is nonzero


def test_a_row_already_at_an_end_can_swing_by_twice_d_and_the_range_is_exact_by_brute_force():
    rng = np.random.default_rng(7)
    m, b, a = rng.normal(0, 3, 400), rng.normal(0, 3, 400), rng.normal(0, 9, 400)
    w = np.full(400, 1 / 400)
    mask = rng.random(400) < 0.3
    r = AB.bounds(m, b, a, w, mask)
    grid = np.linspace(-400, 400, 160001)
    lo = hi = 0.0
    for i in np.where(mask)[0]:
        cc = np.abs(b[i] - grid) - np.abs(m[i] - grid)
        lo += w[i] * (cc.min() - AB.contribution(m[i], b[i], a[i]))
        hi += w[i] * (cc.max() - AB.contribution(m[i], b[i], a[i]))
    assert r["max_increase"] == pytest.approx(hi, abs=1e-4) and r["max_decrease"] == pytest.approx(-lo, abs=1e-4)
    full = AB.bounds(m, b, a, w)
    assert full["max_gain_after_correction"] == pytest.approx(float((w * np.abs(m - b)).sum())) and full["min_gain_after_correction"] == pytest.approx(-float((w * np.abs(m - b)).sum()))
    c0 = AB.contribution(2.0, 0.0, 100.0)                       # model at the favourable end already
    assert float(c0) == pytest.approx(2.0) and AB.bounds([2.0], [0.0], [100.0], [1.0])["max_decrease"] == pytest.approx(4.0)       # swings by 2d
