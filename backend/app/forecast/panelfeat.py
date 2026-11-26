"""Causal feature tensor for the long-history study. Every feature at session t is a trailing-window function of data at sessions <= t (pandas rolling / shift with positive lags only), so the whole
tensor can be computed once without any per-origin copying. `tests/test_panelfeat.py` proves causality by poisoning every value after t and requiring identical features for all origins <= t."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .longhist import LongPanel

FEATURES = ("mom21", "mom63", "mom126", "mom12_1", "rev5", "vol21", "vol63", "vol252", "prox252", "dist_low252", "ma50_gap", "ma50_200_gap", "range21", "volume_trend", "log_traded_value", "beta63", "idio_vol63", "max_ret21")
CONTEXT = ("bench_mom63", "bench_vol21", "breadth_mom63")
LOOKBACK = 253
MIN_TRADED_VALUE_INR = 1.0e7
BREAK = 0.35


def _df(a: np.ndarray) -> pd.DataFrame:
    return pd.DataFrame(a.T)          # rows = sessions, columns = securities


def compute(p: LongPanel) -> dict:
    C, H, L, V, RC = (_df(x) for x in (p.close, p.high, p.low, p.volume, p.raw_close))
    r = C.pct_change(fill_method=None)
    lr = np.log(C).diff()
    bench = pd.Series(p.bench)
    br = bench.pct_change(fill_method=None)
    f: dict[str, pd.DataFrame] = {}
    f["mom21"] = C / C.shift(21) - 1
    f["mom63"] = C / C.shift(63) - 1
    f["mom126"] = C / C.shift(126) - 1
    f["mom12_1"] = C.shift(21) / C.shift(252) - 1
    f["rev5"] = -(C / C.shift(5) - 1)
    f["vol21"] = lr.rolling(21, min_periods=18).std()
    f["vol63"] = lr.rolling(63, min_periods=55).std()
    f["vol252"] = lr.rolling(252, min_periods=230).std()
    f["prox252"] = C / C.rolling(252, min_periods=230).max()
    f["dist_low252"] = C / C.rolling(252, min_periods=230).min() - 1
    sma50, sma200 = C.rolling(50, min_periods=45).mean(), C.rolling(200, min_periods=180).mean()
    f["ma50_gap"] = C / sma50 - 1
    f["ma50_200_gap"] = sma50 / sma200 - 1
    f["range21"] = ((H - L) / C).rolling(21, min_periods=18).mean()
    v21, v252 = V.rolling(21, min_periods=15).mean(), V.rolling(252, min_periods=200).mean()
    f["volume_trend"] = np.log(v21 / v252)
    tv = (RC * V).rolling(63, min_periods=50).median()
    f["log_traded_value"] = np.log(tv.where(tv > 0))
    mb = br.rolling(63, min_periods=55)
    cov = r.rolling(63, min_periods=55).cov(br)
    var_m = mb.var()
    beta = cov.div(var_m, axis=0)
    f["beta63"] = beta
    tot = r.rolling(63, min_periods=55).var()
    f["idio_vol63"] = np.sqrt((tot - beta.pow(2).mul(var_m, axis=0)).clip(lower=0))
    f["max_ret21"] = r.rolling(21, min_periods=18).max()
    # feature-window break (a suspected unadjusted corporate action) and eligibility, both as-of
    big = (r.abs() > BREAK).astype(float).rolling(LOOKBACK, min_periods=1).max().fillna(0) > 0
    bars = C.notna().astype(float).rolling(LOOKBACK, min_periods=1).sum()
    elig = C.notna() & (bars >= LOOKBACK - 3) & (tv >= MIN_TRADED_VALUE_INR) & ~big
    ctx = {"bench_mom63": (bench / bench.shift(63) - 1), "bench_vol21": np.log(bench).diff().rolling(21, min_periods=18).std(),
           "breadth_mom63": (f["mom63"] > 0).where(f["mom63"].notna()).mean(axis=1)}
    arr = {k: v.to_numpy().T for k, v in f.items()}          # N x D
    return {"X": arr, "eligible": elig.to_numpy().T & np.isfinite(np.stack([arr[k] for k in FEATURES], axis=0)).all(axis=0),
            "context": {k: np.asarray(v, dtype=float) for k, v in ctx.items()}, "tv": tv.to_numpy().T}


def weekly_origins(dates: tuple[str, ...], first: int) -> list[int]:
    import datetime as dt
    seen, out = set(), []
    for k, d in enumerate(dates):
        y, w, _ = dt.date.fromisoformat(d).isocalendar()
        if (y, w) not in seen:
            seen.add((y, w))
            if k >= first:
                out.append(k)
    return out


def rank_norm_cols(M: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """M: N x F raw features at one origin; mask: N eligible. Cross-sectional average-rank in (-0.5,0.5) per feature among eligible rows; NaN elsewhere."""
    from scipy.stats import rankdata
    out = np.full(M.shape, np.nan)
    idx = np.where(mask)[0]
    if idx.size < 2:
        return out
    for j in range(M.shape[1]):
        v = M[idx, j]
        ok = np.isfinite(v)                    # rank only the finite entries (scipy.stats.rankdata would turn the WHOLE column into NaN if one entry were NaN); the rest stay NaN
        if ok.sum() >= 2:
            out[idx[ok], j] = (rankdata(v[ok], method="average") - 0.5) / ok.sum() - 0.5
    return out
