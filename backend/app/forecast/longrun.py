"""Long-history study (pre-registered in docs/forecasting/preregistration-long.json).

Stages enforce the lock in CODE: `Study.stage_end` is the first session index whose prices a stage may touch. A label whose window reaches stage_end raises `StageLeak`, so the validation stage cannot see
the locked period and the locked stage cannot see the exposed recent year. The locked stage refuses to run without the frozen-choices file written (and hashed) at the end of validation.
Models are fixed-form estimators; the only selection is among at most six settings per family, on validation RankIC at 20 sessions."""
from __future__ import annotations

import bisect
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.stats import rankdata

from . import costs as C
from . import panelfeat as PF
from .hindcast import (Ledger, conservative_p, effective_blocks, elastic_net_fit, hac_mean, logit_fit_predict, non_overlap_test, ridge_fit, spearman)
from .hindcast_run import _simulate, rebalance_schedule
from .longhist import LongPanel

DEV_START, VAL_START, LOCKED_START, EXPOSED_START = "2003-01-01", "2019-01-01", "2023-01-02", "2025-10-16"
REFIT, EMBARGO, MIN_COHORT, MAX_TRAIN_ROWS = 63, 1, 100, 150_000
HORIZONS = (5, 20, 60)
FEATURE_COLS = {f: j for j, f in enumerate(PF.FEATURES)}
BASELINES = {"MOM63": ("mom63", 1), "MOM12_1": ("mom12_1", 1), "REV5": ("rev5", 1), "LOWVOL63": ("vol63", -1), "PROX252": ("prox252", 1)}
GRIDS = {"RIDGE": [{"lam": v} for v in (0.1, 1.0, 10.0, 100.0, 1000.0, 10000.0)],
         "ELASTICNET": [{"alpha": v, "l1": 0.5} for v in (0.001, 0.003, 0.01, 0.03, 0.1, 0.3)],
         "GBT": [{"leaf": a, "lr": b, "iters": c} for a, b, c in ((8, 0.05, 100), (16, 0.05, 100), (8, 0.1, 60), (16, 0.1, 60), (31, 0.05, 80), (4, 0.1, 100))],
         "NN3": [{"h1": a, "h2": b, "l2": c, "epochs": d} for a, b, c, d in ((32, 16, 1e-4, 4), (32, 16, 1e-3, 4), (64, 32, 1e-4, 4), (64, 32, 1e-3, 4), (32, 16, 1e-4, 8), (64, 32, 1e-3, 8))]}


class StageLeak(RuntimeError):
    pass


def _canon(o) -> str:
    return json.dumps(o, sort_keys=True, separators=(",", ":"), allow_nan=False)


# --- models -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def _mlp_fit(X, y, h1, h2, l2, epochs, seed):
    rng = np.random.default_rng(seed)
    d = X.shape[1]
    W = [rng.normal(0, math.sqrt(2 / d), (d, h1)), rng.normal(0, math.sqrt(2 / h1), (h1, h2)), rng.normal(0, math.sqrt(1 / h2), (h2, 1))]
    b = [np.zeros(h1), np.zeros(h2), np.zeros(1)]
    ys = (y - y.mean()) / (y.std() or 1.0)
    m = [np.zeros_like(w) for w in W] + [np.zeros_like(x) for x in b]
    v = [np.zeros_like(w) for w in W] + [np.zeros_like(x) for x in b]
    t, n = 0, len(X)
    for _ in range(epochs):
        order = rng.permutation(n)
        for s in range(0, n, 4096):
            idx = order[s: s + 4096]
            xb, yb = X[idx], ys[idx]
            a1 = np.maximum(xb @ W[0] + b[0], 0)
            a2 = np.maximum(a1 @ W[1] + b[1], 0)
            out = (a2 @ W[2] + b[2]).ravel()
            g = (out - yb)[:, None] * (2.0 / len(idx))
            gW2, gb2 = a2.T @ g + l2 * W[2], g.sum(0)
            d2 = (g @ W[2].T) * (a2 > 0)
            gW1, gb1 = a1.T @ d2 + l2 * W[1], d2.sum(0)
            d1 = (d2 @ W[1].T) * (a1 > 0)
            gW0, gb0 = xb.T @ d1 + l2 * W[0], d1.sum(0)
            grads = [gW0, gW1, gW2, gb0, gb1, gb2]
            params = W + b
            t += 1
            for k, (p_, g_) in enumerate(zip(params, grads)):
                m[k] = 0.9 * m[k] + 0.1 * g_
                v[k] = 0.999 * v[k] + 0.001 * g_ ** 2
                p_ -= 3e-3 * (m[k] / (1 - 0.9 ** t)) / (np.sqrt(v[k] / (1 - 0.999 ** t)) + 1e-8)

    def predict(Z):
        a1 = np.maximum(Z @ W[0] + b[0], 0)
        a2 = np.maximum(a1 @ W[1] + b[1], 0)
        return (a2 @ W[2] + b[2]).ravel()
    predict.artifact = {"kind": "NN3", "arrays": {"W0": W[0].copy(), "W1": W[1].copy(), "W2": W[2].copy(), "b0": b[0].copy(), "b1": b[1].copy(), "b2": b[2].copy()}}      # trained parameters (modelio.py saves and hashes them)
    return predict


def fit_predictor(kind: str, setting: dict, X: np.ndarray, y: np.ndarray, seed: int):
    """Returns f(Xrows)->scores, fitted on matured training rows only."""
    if kind == "RIDGE":
        w = ridge_fit(X, y, setting["lam"])
        f = lambda Z: Z @ w                                       # noqa: E731
        f.artifact = {"kind": "LINEAR", "arrays": {"w": np.asarray(w, dtype=float).copy()}}
        return f
    if kind in ("ELASTICNET", "ELASTICNET_SHUFFLED"):
        yy = y
        if kind == "ELASTICNET_SHUFFLED":
            yy = y.copy()
            np.random.default_rng(seed + 11).shuffle(yy)
        w = elastic_net_fit(X, yy, setting["alpha"], setting["l1"])
        f = lambda Z: Z @ w                                       # noqa: E731
        f.artifact = {"kind": "LINEAR", "arrays": {"w": np.asarray(w, dtype=float).copy()}}
        return f
    if kind == "GBT":
        from sklearn.ensemble import HistGradientBoostingRegressor
        mdl = HistGradientBoostingRegressor(max_leaf_nodes=setting["leaf"], learning_rate=setting["lr"], max_iter=setting["iters"], min_samples_leaf=2000, l2_regularization=1.0, random_state=seed)
        mdl.fit(X, y)

        def predict(Z):
            return mdl.predict(Z)
        predict.artifact = {"kind": "GBT", "model": mdl}
        return predict
    if kind == "NN3":
        return _mlp_fit(X, y, setting["h1"], setting["h2"], setting["l2"], setting["epochs"], seed)
    raise KeyError(kind)


# --- study ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

@dataclass
class Study:
    p: LongPanel
    feat: dict
    stage: str
    stage_end: int

    def __post_init__(self):
        self.D = len(self.p.dates)
        self.idx = {d: i for i, d in enumerate(self.p.dates)}
        self.cache: dict[int, tuple] = {}
        self.ycache: dict[tuple, tuple] = {}
        el = self.feat["eligible"].sum(axis=0)
        first = next(i for i, d in enumerate(self.p.dates) if d >= DEV_START and el[i] >= MIN_COHORT)
        self.origins = PF.weekly_origins(self.p.dates, first)
        self.origins = [i for i in self.origins if el[i] >= MIN_COHORT]

    def date_idx(self, d: str) -> int:
        return bisect.bisect_left(self.p.dates, d)

    def origin(self, i: int):
        if i not in self.cache:
            M = np.stack([self.feat["X"][k][:, i] for k in PF.FEATURES], axis=1)
            mask = self.feat["eligible"][:, i]
            Xr = PF.rank_norm_cols(M, mask)
            ctx = np.array([self.feat["context"][k][i] for k in PF.CONTEXT])
            self.cache[i] = (np.where(mask)[0], Xr, ctx, self.feat["tv"][:, i])
        return self.cache[i]

    def label(self, i: int, h: int) -> np.ndarray:
        end = i + 1 + h
        if end >= self.stage_end:
            raise StageLeak(f"label of origin {i} (h={h}) reaches session {end}; stage '{self.stage}' may not touch sessions >= {self.stage_end}")
        with np.errstate(invalid="ignore", divide="ignore"):
            return self.p.close[:, end] / self.p.close[:, i + 1] - 1.0

    def pooled(self, j: int, h: int):
        k = (j, h)
        if k not in self.ycache:
            idx, Xr, ctx, _ = self.origin(j)
            y = self.label(j, h)[idx]
            ok = np.isfinite(y)
            X = Xr[idx][ok]
            yr = (rankdata(y[ok], method="average") - 0.5) / ok.sum() - 0.5
            self.ycache[k] = (X, yr, (y[ok] > 0).astype(float), np.tile(ctx, (ok.sum(), 1)))
        return self.ycache[k]

    def train(self, s: int, h: int, seed: int):
        parts = [self.pooled(j, h) for j in self.origins if j + 1 + h + EMBARGO <= s and j + 1 + h < self.stage_end]
        if len(parts) < 8:
            return None
        X, y, yb, cx = (np.concatenate([q[k] for q in parts]) for k in range(4))
        if len(X) > MAX_TRAIN_ROWS:
            sel = np.random.default_rng(seed).choice(len(X), MAX_TRAIN_ROWS, replace=False)
            X, y, yb, cx = X[sel], y[sel], yb[sel], cx[sel]
        return X, y, yb, cx

    def stage_origins(self, lo: str, hi_exclusive_idx: int, h: int) -> list[int]:
        a = self.date_idx(lo)
        return [i for i in self.origins if i >= a and i + 1 + h < min(hi_exclusive_idx, self.stage_end)]

    # --- walk-forward scores ------------------------------------------------------------------------------------------------------------------------------------------------------------
    def scores(self, models: dict[str, dict], h: int, origins: list[int], v1: dict[int, np.ndarray] | None = None, capture: dict | None = None) -> dict[tuple[str, int], np.ndarray]:
        """models: name -> {'kind': ..., 'setting': {...}} or baseline. Returns {(name, origin): score vector over all N (NaN where ineligible)}. Refit every REFIT sessions on matured labels only. `capture`, when given,
        receives the fitted predictor of every learner as of the LAST refit (each carries `.artifact`)."""
        out: dict[tuple[str, int], np.ndarray] = {}
        N = len(self.p.tickers)
        refit_at, trained = None, {}
        for i in origins:
            idx, Xr, ctx, _ = self.origin(i)
            if refit_at is None or i - refit_at >= REFIT:
                refit_at = i
                tr = self.train(i, h, seed=i + h)
                trained = {}
                if tr is not None:
                    for name, spec in models.items():
                        if spec["kind"] in ("RIDGE", "ELASTICNET", "ELASTICNET_SHUFFLED", "GBT", "NN3"):
                            trained[name] = fit_predictor(spec["kind"], spec["setting"], tr[0], tr[1], seed=i + h)
                if capture is not None:
                    capture.clear()
                    capture.update(trained)
            for name, spec in models.items():
                s = np.full(N, np.nan)
                if spec["kind"] == "BASELINE":
                    col, sign = BASELINES[spec["name"]]
                    s[idx] = sign * Xr[idx, FEATURE_COLS[col]]
                elif spec["kind"] == "RANDOM":
                    s[idx] = np.random.default_rng(7 + i).standard_normal(len(idx))
                elif spec["kind"] == "V1":
                    if v1 is None or i not in v1:
                        continue
                    s[idx] = v1[i][idx]
                elif name in trained:
                    s[idx] = trained[name](Xr[idx])
                else:
                    continue
                out[(name, i)] = s
        return out


def ic_series(study: Study, sc: dict, names, origins: list[int], h: int, universe_mask: dict[int, np.ndarray] | None = None) -> dict[str, tuple[list[int], list[float]]]:
    res = {n: ([], []) for n in names}
    for i in origins:
        y = study.label(i, h)
        for n in names:
            s = sc.get((n, i))
            if s is None:
                continue
            m = np.isfinite(s) & np.isfinite(y)
            if universe_mask is not None:
                m &= universe_mask[i]
            ic = spearman(np.where(m, s, np.nan), np.where(m, y, np.nan))
            if ic is not None:
                res[n][0].append(i)
                res[n][1].append(ic)
    return res


def summarise_ic(idxs: list[int], ics: list[float], h: int) -> dict:
    if len(ics) < 3:
        return {"n": len(ics)}
    lag = max(1, math.ceil(h / 5) - 1)
    mean, se, t = hac_mean(ics, lag)
    return {"n": len(ics), "mean_ic": mean, "hac_t": t, "p_conservative": conservative_p(ics, idxs, h, lag), "p_thinned": non_overlap_test(ics, idxs, h)["median_p"],
            "blocks": effective_blocks(idxs[0], idxs[-1], h), "share_positive": float(np.mean(np.array(ics) > 0))}


def paired(a: tuple[list[int], list[float]], b: tuple[list[int], list[float]], h: int) -> dict:
    da, db = dict(zip(*a)), dict(zip(*b))
    common = sorted(set(da) & set(db))
    if len(common) < 3:
        return {"n": len(common)}
    diff = [da[i] - db[i] for i in common]
    return summarise_ic(common, diff, h) | {"mean_diff": float(np.mean(diff))}


def sha_of(obj) -> str:
    return hashlib.sha256(_canon(obj).encode()).hexdigest()
