"""The stock page's Trend Template checklist: "200-day MA rising" is read back from the recorded score and pass flag, exactly as the frozen scanner
evaluated it, and is never guessed. Regression for the 20 Nov 2026 scan, where it was shown as unavailable for every stock (a passing stock such as
ATHERENERG.NS listed it as unavailable; a failing stock such as PERSISTENT.NS showed no failing criterion)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.serving.tt_criteria import RISING, complete
from app.signals.trend_template import _CRITERION_WEIGHTS, compute_trend_template

LABELS = {"above_ma50": "Price > 50-day MA", "above_ma150": "Price > 150-day MA", "above_ma200": "Price > 200-day MA", "ma150_above_ma200": "150-day MA > 200-day MA",
          "ma200_rising": RISING, "above_52wk_low": "Price ≥ 30% above 52-wk low", "near_52wk_high": "Price within 25% of 52-wk high", "rs_rank_gate": "RS Rank ≥ 70"}


def shown(evaluated: dict) -> dict:
    """the checklist as the stock record carries it: seven criteria rebuilt from stored values, "200-day MA rising" unknown."""
    return {LABELS[k]: (None if k == "ma200_rising" else v) for k, v in evaluated.items()}


def test_every_criterion_has_the_weight_the_read_back_assumes():
    assert set(_CRITERION_WEIGHTS) == set(LABELS) and set(_CRITERION_WEIGHTS.values()) == {12.5}


def test_a_passing_record_shows_rising_as_met_and_a_hidden_failure_becomes_visible():
    full = {lab: True for lab in LABELS.values() if lab != RISING}
    assert complete({**full, RISING: None}, 100.0, 1)[RISING] is True                       # ATHERENERG.NS, 20 Nov 2026: pass, score 100
    assert complete({**full, RISING: None}, 87.5, 0)[RISING] is False                      # PERSISTENT.NS pattern: every shown item met, yet not passing
    six = {**full, "RS Rank ≥ 70": False}
    assert complete({**six, RISING: None}, 87.5, 0)[RISING] is True
    assert complete({**six, RISING: None}, 75.0, 0)[RISING] is False


@pytest.mark.parametrize("criteria, score, passed", [
    ({**{lab: True for lab in LABELS.values() if lab != RISING}, "Price > 50-day MA": None, RISING: None}, 100.0, 1),   # another criterion unknown
    ({**{lab: True for lab in LABELS.values() if lab != RISING}, RISING: None}, 93.0, 0),                              # the score does not add up
    ({**{lab: True for lab in LABELS.values() if lab != RISING}, "RS Rank \u2265 70": False, RISING: None}, 80.0, 0),    # does not add up, and the pass flag cannot catch it
    ({**{lab: True for lab in LABELS.values() if lab != RISING}, RISING: None}, 100.0, 0),                             # contradicts the pass flag
    ({**{lab: True for lab in LABELS.values() if lab != RISING}, RISING: None}, None, None),                           # no recorded score
    ({lab: None for lab in LABELS.values()}, 0.0, 0),                                                                  # nothing known (HEG.NS: too little history)
])
def test_anything_that_does_not_add_up_stays_unavailable(criteria, score, passed):
    assert complete(criteria, score, passed)[RISING] is None


def test_a_known_value_is_never_overwritten_and_the_input_is_not_mutated():
    c = {lab: True for lab in LABELS.values()} | {RISING: False}
    before = dict(c)
    assert complete(c, 100.0, 1) == before and c == before
    assert complete({}, 100.0, 1) == {}


def _prices(kind: str, n: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    drift = {"up": 0.003, "down": -0.003, "flat": 0.0, "turn": None}[kind]
    r = rng.normal(0, 0.012, n) + (drift if drift is not None else np.r_[np.full(n - 60, 0.003), np.full(60, -0.012)])
    c = 100 * np.exp(np.cumsum(r))
    idx = pd.bdate_range("2024-01-01", periods=n)
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6}, index=idx)


@pytest.mark.parametrize("kind", ["up", "down", "flat", "turn"])
@pytest.mark.parametrize("n", [215, 222, 271])
@pytest.mark.parametrize("rs", [40.0, 85.0])
def test_the_read_back_equals_the_frozen_scanners_own_evaluation(kind, n, rs):
    for seed in range(6):
        tt = compute_trend_template(_prices(kind, n, seed), rs)
        got = complete(shown(tt.criteria), tt.score, tt.passes)
        assert got[RISING] == tt.criteria["ma200_rising"], (kind, n, rs, seed)                 # below 222 closes the scanner counts it as not rising; so does the read-back
        assert bool(tt.passes) == all(got.values())
