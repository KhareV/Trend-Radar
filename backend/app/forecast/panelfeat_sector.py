"""Sector-relative and market-residual features for the long-history study (docs/forecasting/preregistration-long-v5.json). Every value at session t is a trailing-window function of data at sessions <= t, or a same-date
cross-sectional statistic (sector median among as-of eligible securities), so the tensor is causal; `tests/test_panelfeat_sector.py` poisons every value after t and requires identical features up to t.
Sector labels are the CURRENT static labels of the universe file: the classification is not point-in-time (disclosed in the pre-registration)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .longhist import LongPanel

NEW_FEATURES = ("sec_mom63", "rel_mom63", "rel_mom126", "rel_mom12_1", "resid_mom63", "downside_vol63", "skew63", "sec_breadth")
MIN_SECTOR = 3


def _sector_stat(values: np.ndarray, elig: np.ndarray, groups: list[np.ndarray], fn) -> np.ndarray:
    """N x D array: for each security the statistic `fn` of the same-date values of eligible members of its sector (NaN when fewer than MIN_SECTOR members)."""
    out = np.full(values.shape, np.nan)
    for g in groups:
        v = np.where(elig[g] & np.isfinite(values[g]), values[g], np.nan)
        cnt = np.isfinite(v).sum(axis=0)
        with np.errstate(all="ignore"):
            s = fn(v)
        s = np.where(cnt >= MIN_SECTOR, s, np.nan)
        out[g] = s[None, :]
    return out


def compute(p: LongPanel, feat: dict, sectors: list[str]) -> dict[str, np.ndarray]:
    """returns N x D arrays for NEW_FEATURES. `feat` is panelfeat.compute(p); `sectors[i]` is the sector label of p.tickers[i]."""
    import warnings
    X, elig = feat["X"], feat["eligible"]
    labels = np.array(sectors)
    groups = [np.where(labels == s)[0] for s in sorted(set(sectors)) if s and s != "Unknown"]
    C = pd.DataFrame(p.close.T)
    r = C.pct_change(fill_method=None)
    bench = pd.Series(p.bench)
    bmom63 = (bench / bench.shift(63) - 1).to_numpy()
    out: dict[str, np.ndarray] = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = lambda v: np.nanmedian(v, axis=0)                                   # noqa: E731
        sec63 = _sector_stat(X["mom63"], elig, groups, med)
        out["sec_mom63"] = sec63
        out["rel_mom63"] = X["mom63"] - sec63
        out["rel_mom126"] = X["mom126"] - _sector_stat(X["mom126"], elig, groups, med)
        out["rel_mom12_1"] = X["mom12_1"] - _sector_stat(X["mom12_1"], elig, groups, med)
        out["resid_mom63"] = X["mom63"] - X["beta63"] * bmom63[None, :]
        neg = r.where(r < 0)
        ds = neg.rolling(63, min_periods=5).std()
        out["downside_vol63"] = ds.fillna(0.0).where(C.notna()).to_numpy().T
        out["skew63"] = r.rolling(63, min_periods=55).skew().to_numpy().T
        up = np.where(np.isfinite(X["mom63"]), (X["mom63"] > 0).astype(float), np.nan)
        out["sec_breadth"] = _sector_stat(up, elig, groups, lambda v: np.nanmean(v, axis=0))
    return out
