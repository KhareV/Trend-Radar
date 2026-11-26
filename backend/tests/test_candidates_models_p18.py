"""P18 models: training-only fitting, leakage detection, explicit missingness, sealed artifacts and deterministic rehydration."""
import copy
import json
import random

import pytest

from app.research.candidates import models as M, numeric as N
from app.research.candidates.contracts import CandidateError

FEATURES = ["f1", "f2"]


def world(seed=1, dates=range(0, 30), n=14, signal=0.8, missing=0.0, vol=None):
    rng = random.Random(seed)
    rows, labels = [], {}
    for d in dates:
        raw = {f"L{i:02d}": {"f1": rng.gauss(0, 1), "f2": rng.gauss(0, 1)} for i in range(n)}
        for lid in raw:
            if rng.random() < missing:
                raw[lid]["f2"] = None
        sectors = {lid: "S1" if int(lid[1:]) % 2 else "S2" for lid in raw}
        built, _, _ = M.build_date_features(list(raw), sectors, raw, FEATURES, clip_c=3.0, min_cohort=3, sector_policy="SECTOR_RELATIVE", date_index=d, vol=None if vol is None else vol(d))
        rows += built
        labels[d] = {lid: signal * (raw[lid]["f1"] or 0) + rng.gauss(0, 1) for lid in raw}
    return rows, labels


def fit(rows, labels, method="RIDGE_RANK", **kw):
    params = kw.pop("params", {"alpha": 0.5})
    return M.fit(method, params, rows, labels, features=FEATURES, clip_c=3.0, sector_policy="SECTOR_RELATIVE", min_cohort=3, missing_policy=kw.pop("missing_policy", "DROP_ROW"), **kw)


def test_fit_uses_only_the_rows_it_is_given_and_never_refits_on_predict():
    rows, labels = world()
    train = [r for r in rows if r.date_index < 20]
    art = fit(train, {d: v for d, v in labels.items() if d < 20})
    later = [r for r in rows if r.date_index >= 20]
    before = json.dumps(art, sort_keys=True)
    M.predict(art, [r for r in later if r.date_index == 25])
    assert json.dumps(art, sort_keys=True) == before
    assert fit(train, {d: v for d, v in labels.items() if d < 20}) == art           # deterministic refit, identical hash


def test_a_deliberately_leaked_scaling_is_detected_by_the_refit_oracle():
    """The leak test: scaling constants estimated on train+test differ from the training-only constants; the independent refit oracle flags it."""
    rows, labels = world(seed=4)
    train = [r for r in rows if r.date_index < 20]
    tl = {d: v for d, v in labels.items() if d < 20}
    honest = fit(train, tl)
    ys = M._targets(train, tl)
    X = [M._vector(r, FEATURES, None, False) for r, y in zip(train, ys) if y is not None and M._vector(r, FEATURES, None, False) is not None]
    leaked = N.ridge_fit(X + [[v * 3 + 5 for v in x] for x in X], [0.0] * (len(X) * 2), 0.5)      # "global" statistics contaminated by later data

    def refit_oracle(artifact):
        again = fit(train, tl)
        return artifact["regimes"]["models"]["ALL"]["feature_means"] == again["regimes"]["models"]["ALL"]["feature_means"]
    assert refit_oracle(honest)
    contaminated = copy.deepcopy(honest)
    contaminated["regimes"]["models"]["ALL"]["feature_means"] = leaked["feature_means"][:2]
    assert not refit_oracle(contaminated)


def test_features_of_a_date_use_only_that_dates_cross_section():
    rng = random.Random(2)
    raw = {f"L{i}": {"f1": rng.gauss(0, 1), "f2": rng.gauss(0, 1)} for i in range(10)}
    sectors = {k: "S" for k in raw}
    a = M.build_date_features(list(raw), sectors, raw, FEATURES, clip_c=3.0, min_cohort=3, sector_policy="SECTOR_RELATIVE", date_index=1)[0]
    other = {k: {"f1": 1e6 * v["f1"], "f2": -1e6 * v["f2"]} for k, v in raw.items()}                 # a wildly different "future" date must not move date 1
    M.build_date_features(list(other), sectors, other, FEATURES, clip_c=3.0, min_cohort=3, sector_policy="SECTOR_RELATIVE", date_index=2)
    b = M.build_date_features(list(raw), sectors, raw, FEATURES, clip_c=3.0, min_cohort=3, sector_policy="SECTOR_RELATIVE", date_index=1)[0]
    assert [r.z for r in a] == [r.z for r in b]


def test_artifact_roundtrip_is_bit_identical_and_tampering_is_refused():
    rows, labels = world()
    art = fit(rows, labels)
    again = json.loads(json.dumps(art))
    M.verify(again)
    day = [r for r in rows if r.date_index == 7]
    assert M.predict(again, day) == M.predict(art, day)
    for mutate in (lambda a: a["regimes"]["models"]["ALL"]["coef"].__setitem__(0, 9.9), lambda a: a.__setitem__("params", {"alpha": 99.0}), lambda a: a.__setitem__("extra", 1),
                   lambda a: a.__setitem__("artifact_hash", "0" * 64), lambda a: a["fit"].__setitem__("n_train_rows", 1)):
        bad = copy.deepcopy(art)
        mutate(bad)
        with pytest.raises(CandidateError) as raised:
            M.predict(bad, day)
        assert raised.value.code == "ARTIFACT_INTEGRITY_FAILED"


def test_drop_row_keeps_missing_rows_unscored_not_neutral():
    rows, labels = world(missing=0.3)
    art = fit(rows, labels)
    scored = M.predict(art, [r for r in rows if r.date_index == 3])
    missing = [r.listing_id for r in rows if r.date_index == 3 and (r.z["f1"] is None or r.z["f2"] is None)]
    assert missing and all(scored[i] is None for i in missing)
    assert any(v is not None for v in scored.values())


def test_train_median_with_indicator_uses_the_training_median_only():
    rows, labels = world(missing=0.25, seed=9)
    train = [r for r in rows if r.date_index < 20]
    art = fit(train, {d: v for d, v in labels.items() if d < 20}, missing_policy="TRAIN_MEDIAN_PLUS_INDICATOR")
    med = N.median([r.z["f2"] for r in train if r.z["f2"] is not None])
    assert art["fit"]["medians"]["f2"] == pytest.approx(med, abs=0)
    test_day = [r for r in rows if r.date_index == 25]
    miss = next(r for r in test_day if r.z["f2"] is None)
    s = M.predict(art, [miss])[miss.listing_id]
    filled = M.FeatureRow(miss.date_index, miss.listing_id, {**miss.z, "f2": med}, miss.rk)
    assert s is not None
    assert M.predict(art, [filled])[miss.listing_id] != s            # the indicator column carries the fact that it was missing


def test_regime_threshold_is_the_training_median_and_frozen():
    vols = {d: 0.01 + 0.001 * d for d in range(30)}
    rows, labels = world(vol=lambda d: vols[d])
    train = [r for r in rows if r.date_index < 20]
    art = fit(train, {d: v for d, v in labels.items() if d < 20}, method="REGIME_RIDGE", params={"alpha": 0.5, "vol_lookback": 20})
    assert art["regimes"]["threshold"] == pytest.approx(N.median([vols[d] for d in range(20)]))
    late = [r for r in rows if r.date_index == 29]
    assert M.predict(art, late) == M.predict(copy.deepcopy(art), late)


def test_regime_candidate_without_both_regimes_fails_explicitly():
    rows, labels = world(vol=lambda d: 0.02)
    with pytest.raises(CandidateError) as raised:
        fit(rows, labels, method="REGIME_RIDGE", params={"alpha": 0.5, "vol_lookback": 20})
    assert raised.value.code in ("TRAINING_SAMPLE_INSUFFICIENT", "REGIME_TRAIN_INSUFFICIENT")


def test_insufficient_training_sample_is_refused():
    rows, labels = world(dates=range(0, 1), n=4)
    with pytest.raises(CandidateError) as raised:
        fit(rows, labels)
    assert raised.value.code == "TRAINING_SAMPLE_INSUFFICIENT"


def test_baseline_and_candidate_scores_are_different_definitions():
    rows, _ = world(dates=range(0, 2))
    r = next(x for x in rows if x.z["f1"] is not None and x.z["f2"] is not None)
    assert M.equal_weight_score(r, FEATURES) == pytest.approx((r.z["f1"] + r.z["f2"]) / 2)
    assert M.baseline_rank_score(r, FEATURES) == pytest.approx((r.rk["f1"] + r.rk["f2"]) / 2)
    assert M.equal_weight_score(r, FEATURES) != M.baseline_rank_score(r, FEATURES)
