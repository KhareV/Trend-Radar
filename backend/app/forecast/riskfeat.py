"""Risk targets and features for the volatility/downside study (docs/forecasting/preregistration-long-v9.json). Every FEATURE at session t is a trailing function of sessions <= t; a TARGET at origin t is the realised variance
of the 20 daily returns from close(t+1) to close(t+21) (sessions t+2..t+21), the same entry convention as the 20-session return label, and is never used as a feature. `tests/test_riskfeat.py` poisons later sessions and
brute-forces the target alignment."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

FLOOR = 1e-8
CAP = 0.35                     # daily moves beyond this are treated as unadjusted corporate-action artefacts
H = 20
FEATURES = ("lv5", "lv21", "lv63", "lv126", "lv252", "lds21", "lds63", "lpk21", "lgap21", "lmkt21", "lvr21", "ltv")
HAR_FEATURES = ("l1", "lv5", "lv21")


def ln(x):
    with np.errstate(all="ignore"):
        return np.log(np.maximum(x, FLOOR))


def daily_log_returns(close: np.ndarray) -> np.ndarray:
    out = np.full(close.shape, np.nan)
    with np.errstate(all="ignore"):
        out[:, 1:] = np.log(close[:, 1:] / close[:, :-1])
    out[~np.isfinite(out)] = np.nan
    return out


def _roll(a: np.ndarray, k: int, how: str = "mean", minp: int | None = None) -> np.ndarray:
    df = pd.DataFrame(a.T)
    r = df.rolling(k, min_periods=minp or math.ceil(0.75 * k))
    return (r.mean() if how == "mean" else r.median()).to_numpy().T


def features(p, ret_raw: np.ndarray) -> dict[str, np.ndarray]:
    r = np.clip(ret_raw, -CAP, CAP)
    sq = r ** 2
    neg = np.minimum(r, 0.0) ** 2
    with np.errstate(all="ignore"):
        pk = np.log(p.high / p.low) ** 2 / (4.0 * math.log(2.0))
        gap = np.full(p.close.shape, np.nan)
        gap[:, 1:] = np.log(p.open[:, 1:] / p.close[:, :-1]) ** 2
        vr = np.log(p.volume / _roll(p.volume, 21, minp=15))
        rb = np.full(p.bench.shape, np.nan)
        rb[1:] = np.log(p.bench[1:] / p.bench[:-1])
        mkt = _roll(np.clip(rb, -CAP, CAP)[None, :] ** 2, 21)[0]
        tv = np.log(_roll(np.where(p.raw_close * p.volume > 0, p.raw_close * p.volume, np.nan), 63, "median", 50))
    out = {f"lv{k}": ln(_roll(sq, k)) for k in (5, 21, 63, 126, 252)}
    out["lds21"], out["lds63"] = ln(_roll(neg, 21)), ln(_roll(neg, 63))
    out["lpk21"], out["lgap21"] = ln(_roll(np.where(np.isfinite(pk), pk, np.nan), 21)), ln(_roll(np.where(np.isfinite(gap), gap, np.nan), 21))
    out["lmkt21"] = np.broadcast_to(ln(mkt)[None, :], p.close.shape).copy()
    out["lvr21"] = np.where(np.isfinite(vr), vr, np.nan)
    out["ltv"] = np.where(np.isfinite(tv), tv, np.nan)
    out["l1"] = ln(sq)
    for v in out.values():
        v[~np.isfinite(v)] = np.nan
    return out


def targets(ret_raw: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """VAR20[t], DOWN20[t] (floored) and clean[t] (no |r| > CAP in sessions t-20..t+21) as N x D arrays; NaN / False where the window is incomplete."""
    N, D = ret_raw.shape
    r = np.where(np.isfinite(ret_raw), ret_raw, np.nan)
    var20, down20 = np.full((N, D), np.nan), np.full((N, D), np.nan)
    sq_roll = _roll(r ** 2, H, minp=H)                           # window ending at s covers s-19..s
    dn_roll = _roll(np.minimum(r, 0.0) ** 2, H, minp=H)
    var20[:, : D - H - 1] = sq_roll[:, H + 1:]                   # target at t = window ending at t+21 = sessions t+2..t+21
    down20[:, : D - H - 1] = dn_roll[:, H + 1:]
    bad = (np.abs(np.nan_to_num(ret_raw, nan=0.0)) > CAP).astype(float)
    cb = pd.DataFrame(bad.T).rolling(2 * H + 2, min_periods=1).sum().to_numpy().T   # window ending at t+21 covers t-20..t+21
    clean = np.zeros((N, D), dtype=bool)
    clean[:, : D - H - 1] = cb[:, H + 1:] == 0
    var20 = np.where(np.isfinite(var20), np.maximum(var20, FLOOR), np.nan)
    down20 = np.where(np.isfinite(down20), np.maximum(down20, FLOOR), np.nan)
    return var20, down20, clean


def qlike(h: np.ndarray, f: np.ndarray) -> np.ndarray:
    """h realised variance, f forecast variance (both floored); lower is better."""
    with np.errstate(all="ignore"):
        q = np.maximum(h, FLOOR) / np.maximum(f, FLOOR)
        return q - np.log(q) - 1.0


def ewma(ret_raw: np.ndarray, lam: float = 0.94, min_obs: int = 60) -> np.ndarray:
    """RiskMetrics variance estimate at t from returns up to t (NaN before `min_obs` observations)."""
    r = np.clip(ret_raw, -CAP, CAP)
    out = np.full(r.shape, np.nan)
    state = np.full(r.shape[0], np.nan)
    count = np.zeros(r.shape[0])
    for t in range(r.shape[1]):
        x = r[:, t] ** 2
        ok = np.isfinite(x)
        new = np.where(np.isnan(state), x, lam * state + (1 - lam) * x)
        state = np.where(ok, new, state)
        count = count + ok
        out[:, t] = np.where(count >= min_obs, state, np.nan)
    return out


def naive(ret_raw: np.ndarray) -> np.ndarray:
    return _roll(np.clip(ret_raw, -CAP, CAP) ** 2, 20, minp=15)
