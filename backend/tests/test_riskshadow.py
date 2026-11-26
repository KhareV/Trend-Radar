from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import numpy as np
import pytest

from app.forecast import riskfeat as RF
from app.forecast import riskshadow as RS


def make_panel(D=720, N=40, seed=1):
    rng = np.random.default_rng(seed)
    vol = 0.01 + 0.02 * rng.random((N, 1))                                    # persistent stock-specific volatility
    close = 100 * np.exp(np.cumsum(vol * rng.standard_normal((N, D)), axis=1))
    openp = close * np.exp(0.002 * rng.standard_normal((N, D)))
    dates = []
    d = dt.date(2023, 1, 2)
    while len(dates) < D:
        if d.weekday() < 5:
            dates.append(d.isoformat())
        d += dt.timedelta(days=1)
    return SimpleNamespace(dates=tuple(dates), tickers=tuple(f"S{i}.NS" for i in range(N)), close=close, open=openp, high=np.maximum(close, openp) * 1.01, low=np.minimum(close, openp) * 0.99,
                           volume=1e5 * (1 + rng.random((N, D))), raw_close=close, bench=1000 * np.exp(np.cumsum(0.008 * rng.standard_normal(D))))


def cut(p, n):
    return SimpleNamespace(dates=p.dates[:n], tickers=p.tickers, **{k: getattr(p, k)[..., :n] for k in ("close", "open", "high", "low", "volume", "raw_close", "bench")})


def origins_for(D):
    return list(range(260, D, 5))


EARLY = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)


def test_training_uses_only_matured_origins():
    origins = origins_for(700)
    tr = RS.train_origins(origins, 600)
    assert tr and all(s + 22 <= 600 for s in tr) and 600 - 22 + 1 not in tr
    assert max(tr) == max(s for s in origins if s <= 578)


def test_forecast_ignores_everything_after_the_origin():
    p = make_panel()
    n = 600
    a = cut(p, n)
    q = SimpleNamespace(**{k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in vars(p).items()})
    q.close[:, n:] *= 5.0
    q.open[:, n:] *= 5.0
    q.high[:, n:] *= 5.0
    q.low[:, n:] *= 5.0
    q.volume[:, n:] = 1e10
    q.bench[n:] = 3.0
    el = np.ones(p.close.shape, dtype=bool)
    f1 = RS.forecast(RS.Built(a), el[:, :n], n - 1, origins_for(n))
    f2 = RS.forecast(RS.Built(q), el, n - 1, origins_for(n))
    for m in RS.MODELS:
        assert np.allclose(f1[m], f2[m], equal_nan=True), m
    assert np.isfinite(f1["RIDGE_RISK"]).all() and (f1["RIDGE_RISK"] > 0).all()


def test_emit_is_idempotent_flags_prospective_and_refuses_an_early_origin(tmp_path):
    p = make_panel()
    n = 600
    a = cut(p, n)
    el = np.ones(a.close.shape, dtype=bool)
    r = RS.emit(a, el, origins_for(n), tmp_path, n - 1, "x" * 64, now=EARLY)
    assert r["records_written"] == len(RS.MODELS)
    assert RS.emit(a, el, origins_for(n), tmp_path, n - 1, "x" * 64, now=EARLY)["records_written"] == 0
    with pytest.raises(ValueError):
        RS.emit(a, el, origins_for(n), tmp_path, n - 5, "x" * 64, now=EARLY)
    assert RS.status(tmp_path)["predictions_prospective"] == len(RS.MODELS)
    late = RS.emit(cut(p, 601), np.ones((p.close.shape[0], 601), dtype=bool), origins_for(601), tmp_path, 600, "x" * 64, now=dt.datetime(2100, 1, 1, tzinfo=dt.timezone.utc))
    assert late["records_written"] == len(RS.MODELS)
    assert RS.status(tmp_path)["predictions"] == 2 * len(RS.MODELS) and RS.status(tmp_path)["predictions_prospective"] == len(RS.MODELS)       # the late one is not prospective


def test_score_waits_for_maturity_and_matches_a_brute_force_qlike(tmp_path):
    p = make_panel()
    n = 600
    a = cut(p, n)
    el = np.ones(a.close.shape, dtype=bool)
    RS.emit(a, el, origins_for(n), tmp_path, n - 1, "x" * 64, now=EARLY)
    assert RS.score(cut(p, n + 10), tmp_path) == {"outcomes_written": 0, "pending": len(RS.MODELS), "head": "0" * 64}          # window not complete
    full = cut(p, n + 25)
    res = RS.score(full, tmp_path)
    assert res["outcomes_written"] == len(RS.MODELS)
    assert RS.score(full, tmp_path)["outcomes_written"] == 0                                                                  # idempotent
    # brute force for one model
    ret = RF.daily_log_returns(full.close)
    t = n - 1
    h = np.mean(ret[:, t + 2: t + 22] ** 2, axis=1)
    preds = [b for b in RS._read(tmp_path / "risk-predictions.ndjson") if b["model"] == "NAIVE"][0]
    f = np.array(preds["variance_forecast"])
    idx = [full.tickers.index(x) for x in preds["tickers"]]
    expect = float(np.mean(RF.qlike(np.maximum(h[idx], RF.FLOOR), f)))
    out = [b for b in RS._read(tmp_path / "risk-outcomes.ndjson") if b["model"] == "NAIVE"][0]
    assert abs(out["qlike"] - expect) < 1e-9
    st = RS.status(tmp_path)
    assert st["matured_origins_prospective"] == 1 and st["ridge_vs_naive"]["n"] == 1


def test_risk_percentile_orders_by_forecast():
    fc = {"RIDGE_RISK": np.array([4.0, 1.0, np.nan, 9.0])}
    pct = RS.risk_percentile(fc)
    assert np.isnan(pct[2]) and pct[3] > pct[0] > pct[1]


def test_unmatured_labels_cannot_affect_the_fit_end_to_end():
    p = make_panel()
    n = 600
    a = cut(p, n)
    el = np.ones(a.close.shape, dtype=bool)
    origins = origins_for(n)
    f1 = RS.forecast(RS.Built(a), el, n - 1, origins)
    b2 = RS.Built(a)
    b2.var20[:, n - 22:] = 1e6                       # every target whose 20-session window is not complete before the decision session
    b2.clean[:, n - 22:] = True
    f2 = RS.forecast(b2, el, n - 1, origins)
    for m in RS.MODELS:
        assert np.allclose(f1[m], f2[m], equal_nan=True), m
    b3 = RS.Built(a)
    b3.var20[:, n - 40: n - 23] = 1e6                # matured labels DO change the fit (the check is not vacuous)
    assert not np.allclose(RS.forecast(b3, el, n - 1, origins)["RIDGE_RISK"], f1["RIDGE_RISK"])


def test_saved_weights_reproduce_the_journaled_forecasts_and_are_content_addressed(tmp_path):
    p = make_panel()
    n = 600
    a = cut(p, n)
    el = np.ones(a.close.shape, dtype=bool)
    RS.emit(a, el, origins_for(n), tmp_path, n - 1, "x" * 64, now=EARLY)
    preds = {b["model"]: b for b in RS._read(tmp_path / "risk-predictions.ndjson")}
    wf = tmp_path / "artifacts" / preds["RIDGE_RISK"]["weights_file"]
    params = RS.load_weights(wf)
    assert RS.params_sha(params) == preds["RIDGE_RISK"]["weights_sha256"] and wf.name.endswith(preds["RIDGE_RISK"]["weights_sha256"][:12] + ".json")
    again = RS.predict_risk(params, RS.Built(a), el, n - 1)                       # no refit: saved parameters only
    for k, name in enumerate(preds["RIDGE_RISK"]["tickers"]):
        i = a.tickers.index(name)
        assert abs(again["RIDGE_RISK"][i] - preds["RIDGE_RISK"]["variance_forecast"][k]) <= 1e-5 * preds["RIDGE_RISK"]["variance_forecast"][k]
    before = wf.read_bytes()
    RS.emit(a, el, origins_for(n), tmp_path, n - 1, "x" * 64, now=EARLY)           # idempotent: the same file, not a new one
    assert wf.read_bytes() == before and len(list((tmp_path / "artifacts").glob("*.json"))) == 1
