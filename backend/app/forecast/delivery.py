"""NSE security-wise delivery position (MTO) features for the long-history study (docs/forecasting/preregistration-long-v6.json). Files come from the public NSE archive via
tools/personal/nse_delivery_backfill.py into the private research store. Every feature at session t is a trailing function of sessions <= t (the file of day t is published after the close of day t and describes day t);
`tests/test_delivery.py` poisons later days and requires identical features up to t. A symbol without a row on a date is NaN (renamed symbols are not mapped)."""
from __future__ import annotations

import gzip
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .longhist import LongPanel

NEW_FEATURES = ("dp21", "dp_surge", "deliv_value63", "dp_signed21")


def parse_mto(text: str) -> dict[str, tuple[float, float]]:
    """symbol -> (traded quantity, deliverable quantity) for EQ-series rows (record type 20). Malformed rows and non-finite or negative numbers are skipped."""
    out: dict[str, tuple[float, float]] = {}
    for line in text.splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) < 7 or parts[0] != "20" or parts[3] != "EQ":
            continue
        try:
            tq, dq = float(parts[4]), float(parts[5])
        except ValueError:
            continue
        if math.isfinite(tq) and math.isfinite(dq) and tq > 0 and 0 <= dq <= tq * 1.0001:
            out[parts[2]] = (tq, dq)
    return out


def load_arrays(store: Path, dates: tuple[str, ...], tickers: tuple[str, ...]) -> tuple[np.ndarray, np.ndarray]:
    """traded and delivered quantity as N x D float arrays aligned to the panel (NaN where no row)."""
    idx = {t[:-3] if t.endswith(".NS") else t: k for k, t in enumerate(tickers)}
    traded = np.full((len(tickers), len(dates)), np.nan)
    deliv = np.full((len(tickers), len(dates)), np.nan)
    for j, d in enumerate(dates):
        fn = store / f"{d}.dat.gz"
        if not fn.exists():
            continue
        try:
            rows = parse_mto(gzip.decompress(fn.read_bytes()).decode("latin-1"))
        except (OSError, EOFError):
            continue
        for sym, (tq, dq) in rows.items():
            k = idx.get(sym)
            if k is not None:
                traded[k, j], deliv[k, j] = tq, dq
    return traded, deliv


def compute(p: LongPanel, traded: np.ndarray, deliv: np.ndarray) -> dict[str, np.ndarray]:
    with np.errstate(all="ignore"):
        dp = pd.DataFrame((100.0 * deliv / traded).T)
        ret = pd.DataFrame(p.close.T).pct_change(fill_method=None)
        dval = pd.DataFrame((deliv * p.raw_close).T)
        out = {
            "dp21": dp.rolling(21, min_periods=15).mean(),
            "dp_surge": dp.rolling(5, min_periods=4).mean() - dp.rolling(63, min_periods=50).mean(),
            "deliv_value63": np.log(dval.rolling(63, min_periods=50).median().where(lambda x: x > 0)),
            "dp_signed21": (dp * np.sign(ret)).rolling(21, min_periods=15).mean(),
        }
    return {k: v.to_numpy().T for k, v in out.items()}
