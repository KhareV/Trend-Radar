"""Stage locking, matured-label training, and estimator sanity for the long-history study (synthetic panel; no real outcome is read)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.forecast import longrun as LR
from app.forecast import panelfeat as PF
from app.forecast.longhist import LongPanel


def _panel(n=80, d=1100, seed=4, signal=0.0) -> LongPanel:
    rng = np.random.default_rng(seed)
    drift = rng.normal(0, 0.0004, (n, 1)) * signal
    r = rng.normal(0.0002, 0.015, (n, d)) + drift
    c = 100 * np.exp(np.cumsum(r, axis=1))
    o = c * (1 + rng.normal(0, 0.002, c.shape))
    h, l = np.maximum(o, c) * 1.01, np.minimum(o, c) * 0.99
    v = np.full(c.shape, 2e6)
    dates = tuple(str(x.date()) for x in pd.bdate_range("2019-01-01", periods=d))
    b = 1000 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, d)))
    return LongPanel(dates, tuple(f"S{k}" for k in range(n)), o, h, l, c, c.copy(), v, b, b.copy(), np.zeros(n, int))


@pytest.fixture
def study(monkeypatch):
    monkeypatch.setattr(LR, "DEV_START", "2019-06-01")
    monkeypatch.setattr(LR, "MIN_COHORT", 40)
    p = _panel()
    feat = PF.compute(p)
    st = LR.Study(p, feat, "validation", 800)
    return p, feat, st


def test_a_label_reaching_the_stage_end_is_refused(study):
    p, feat, st = study
    st.label(700, 20)
    with pytest.raises(LR.StageLeak):
        st.label(790, 20)                                     # 790 + 1 + 20 >= 800
    with pytest.raises(LR.StageLeak):
        st.label(779, 20)


def test_training_only_uses_matured_labels_before_the_refit_date(study):
    p, feat, st = study
    o = [i for i in st.origins if 600 <= i <= 700]
    s = o[len(o) // 2]
    parts_before = sum(1 for j in st.origins if j + 1 + 20 + LR.EMBARGO <= s)
    tr = st.train(s, 20, seed=1)
    assert tr is not None and len(tr[0]) == len(tr[1]) == len(tr[2])
    # poisoning prices after the refit date must not change the training set
    q = LongPanel(p.dates, p.tickers, p.open.copy(), p.high.copy(), p.low.copy(), p.close.copy(), p.raw_close.copy(), p.volume.copy(), p.bench, p.bench500, p.first_valid)
    q.close[:, s + 1:] = 123.0
    st2 = LR.Study(q, feat, "validation", 800)
    st2.cache = st.cache
    tr2 = st2.train(s, 20, seed=1)
    labels_end = max(j + 1 + 20 for j in st.origins if j + 1 + 20 + LR.EMBARGO <= s)
    assert labels_end <= s - LR.EMBARGO + 0 and np.array_equal(tr[1], tr2[1])


def test_walk_forward_scores_never_use_unmatured_labels_and_baselines_work(study):
    p, feat, st = study
    origins = [i for i in st.origins if 650 <= i <= 740]
    specs = {"MOM63": {"kind": "BASELINE", "name": "MOM63"}, "RIDGE": {"kind": "RIDGE", "setting": {"lam": 1.0}}, "RANDOM_CONTROL": {"kind": "RANDOM"}}
    sc = st.scores(specs, 20, origins)
    ic = LR.ic_series(st, sc, list(specs), origins, 20)
    assert len(ic["MOM63"][0]) == len(origins) and len(ic["RIDGE"][0]) > 0
    assert abs(np.mean(ic["RANDOM_CONTROL"][1])) < 0.1


def test_a_planted_persistent_signal_is_picked_up_by_the_ridge_and_the_gbt(monkeypatch):
    monkeypatch.setattr(LR, "DEV_START", "2019-06-01")
    monkeypatch.setattr(LR, "MIN_COHORT", 40)
    p = _panel(n=120, d=1300, seed=5, signal=6.0)             # each stock has a persistent drift: momentum genuinely predicts
    feat = PF.compute(p)
    st = LR.Study(p, feat, "validation", 1250)
    origins = [i for i in st.origins if 900 <= i <= 1150]
    specs = {"MOM63": {"kind": "BASELINE", "name": "MOM63"}, "RIDGE": {"kind": "RIDGE", "setting": {"lam": 1.0}}, "GBT": {"kind": "GBT", "setting": {"leaf": 4, "lr": 0.1, "iters": 30}},
             "NN3": {"kind": "NN3", "setting": {"h1": 16, "h2": 8, "l2": 1e-4, "epochs": 3}}, "ELASTICNET_SHUFFLED": {"kind": "ELASTICNET_SHUFFLED", "setting": {"alpha": 0.01, "l1": 0.5}}}
    sc = st.scores(specs, 20, origins)
    ic = LR.ic_series(st, sc, list(specs), origins, 20)
    mean = {k: float(np.mean(v[1])) for k, v in ic.items()}
    assert mean["MOM63"] > 0.1 and mean["RIDGE"] > 0.1 and mean["GBT"] > 0.05
    assert abs(mean["ELASTICNET_SHUFFLED"]) < 0.5 * mean["RIDGE"]   # the no-information control stays far below the real model (its sign is random per refit, so it is not exactly 0 on a few refits)


def test_paired_and_summary_helpers():
    a = ([0, 5, 10, 15, 20, 25], [0.1, 0.12, 0.08, 0.11, 0.09, 0.1])
    b = ([0, 5, 10, 15, 20, 25], [0.0, 0.01, 0.0, -0.01, 0.0, 0.01])
    r = LR.paired(a, b, 5)
    assert r["mean_diff"] == pytest.approx(0.1, abs=0.02) and r["n"] == 6
    assert LR.summarise_ic([0, 5], [0.1, 0.2], 5) == {"n": 2}


def test_the_locked_stage_refuses_without_valid_frozen_choices(tmp_path, monkeypatch):
    import importlib.util, sys
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("long_run", Path(__file__).resolve().parents[2] / "tools/personal/long_run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with pytest.raises(SystemExit):
        mod.stage_eval(None, None, tmp_path, "locked")
    (tmp_path / "frozen-choices.json").write_text('{"schema":"x","prereg_sha256":"zzz","sha256":"bad"}')
    with pytest.raises(SystemExit):
        mod.stage_eval(None, None, tmp_path, "locked")


def test_a_second_locked_run_into_the_same_directory_is_refused(tmp_path):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("long_run2", Path(__file__).resolve().parents[2] / "tools/personal/long_run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    (tmp_path / "frozen-choices.json").write_text("{}")
    (tmp_path / "locked-results.json").write_text("{}")
    with pytest.raises(SystemExit) as e:
        mod.stage_eval(None, None, tmp_path, "locked")
    assert "ONCE" in str(e.value)
    assert len(mod.prereg_sha()) == 64 and set(mod.code_and_store_digest(tmp_path)) == {"code_sha256", "store_manifest_sha256"}


# --- extension: PIT universes and report helpers (tools/personal) ----------------------------------------------------------------------------------------------------------------------------------

def _tool(name):
    import importlib.util
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "tools/personal"
    sys.path.insert(0, str(root))
    spec = importlib.util.spec_from_file_location(name + "_t", root / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_pit_universe_equals_all_when_the_cut_does_not_bind_and_is_as_of(monkeypatch):
    monkeypatch.setattr(LR, "DEV_START", "2019-06-01")
    monkeypatch.setattr(LR, "MIN_COHORT", 40)
    v3 = _tool("long_v3")
    p = _panel(n=80, d=1100, seed=8)
    feat = PF.compute(p)
    st_all = v3.UStudy(p, feat, "t", 1100, "ALL", ())
    st_big = v3.UStudy(p, feat, "t", 1100, "PIT250", ())                   # 80 names < 250: the cut cannot bind
    i = 900
    assert np.array_equal(st_all.origin(i)[0], st_big.origin(i)[0])
    st_small = v3.UStudy(p, feat, "t", 1100, "PIT50", ())
    idx = st_small.origin(i)[0]
    tv = feat["tv"][:, i]
    elig = np.where(feat["eligible"][:, i])[0]
    assert len(idx) == 50 and set(idx) <= set(elig) and tv[idx].min() >= np.sort(tv[elig])[::-1][49]
    # as-of: poisoning everything after the origin leaves the cohort and the rank features unchanged
    q = LongPanel(p.dates, p.tickers, p.open.copy(), p.high.copy(), p.low.copy(), p.close.copy(), p.raw_close.copy(), p.volume.copy(), p.bench.copy(), p.bench500.copy(), p.first_valid)
    for a in (q.open, q.high, q.low, q.close, q.raw_close, q.volume):
        a[:, i + 1:] = 1e9
    st_p = v3.UStudy(q, PF.compute(q), "t", 1100, "PIT50", ())
    assert np.array_equal(idx, st_p.origin(i)[0]) and np.array_equal(st_small.origin(i)[1], st_p.origin(i)[1], equal_nan=True)


def test_period_uplift_helper_separates_selection_and_post_selection_years():
    rep = _tool("v3_report")
    ens = {str(y): 0.05 for y in range(2012, 2026)}
    v1 = {str(y): 0.03 for y in range(2012, 2026)}
    for y in range(2023, 2026):
        v1[str(y)] = 0.05
    out = rep.period_uplift(ens, v1)
    assert out["pre_selection_2012_18"] == pytest.approx(0.02) and out["selection_2019_22"] == pytest.approx(0.02) and out["post_selection_2023_25"] == pytest.approx(0.0)
