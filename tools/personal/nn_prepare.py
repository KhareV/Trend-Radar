#!/usr/bin/env python3
"""Builds the neural-study inputs (main venv; local files only; docs/forecasting/preregistration-long-v4.json). For every weekly origin of the long study: the last 16 sessions of 8 daily channels, each channel
cross-sectionally rank-normalised per date among securities with a valid bar (a trailing/same-day function of data up to that date, so causal), the eligibility and PIT250 masks, three benchmark-context scalars and the
raw 20-session label (NaN where it would reach beyond the data). The label is stored raw; whether a label may be used is decided by the trainer's maturity rule, never here."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import rankdata

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR      # noqa: E402
from long_run import BASE, load_all          # noqa: E402
from long_v3 import UStudy                   # noqa: E402

T = 16
H = 20
CHANNELS = ("ret1", "gap_open", "intraday", "range", "log_volume_ratio_21", "ma5_gap", "ma20_gap", "log_traded_value_rank")


def daily_channels(p) -> np.ndarray:
    """C x N x D raw (not yet ranked) channel values; every entry at session t uses sessions <= t only."""
    C, O, Hh, L, V, RC = (pd.DataFrame(x.T) for x in (p.close, p.open, p.high, p.low, p.volume, p.raw_close))
    prev = C.shift(1)
    ch = [C / prev - 1.0, O / prev - 1.0, C / O - 1.0, (Hh - L) / C, np.log(V / V.rolling(21, min_periods=15).mean()).replace([np.inf, -np.inf], np.nan),
          C / C.rolling(5, min_periods=5).mean() - 1.0, C / C.rolling(20, min_periods=20).mean() - 1.0, np.log((RC * V).where(RC * V > 0))]
    return np.stack([c.to_numpy().T for c in ch], axis=0)


def rank_dates(raw: np.ndarray) -> np.ndarray:
    """per channel, per date: average rank among finite entries mapped to (-0.5, 0.5); missing -> 0.0 (the neutral value)."""
    out = np.zeros(raw.shape, dtype=np.float32)
    for c in range(raw.shape[0]):
        for d in range(raw.shape[2]):
            x = raw[c, :, d]
            ok = np.isfinite(x)
            n = int(ok.sum())
            if n >= 20:
                out[c, ok, d] = ((rankdata(x[ok], method="average") - 0.5) / n - 0.5).astype(np.float32)
    return out


def main(out: Path) -> None:
    p, f = load_all(BASE / "history-max")
    D, N = len(p.dates), len(p.tickers)
    st = UStudy(p, f, "dev", D, "ALL", ())
    st250 = UStudy(p, f, "dev", D, "PIT250", ())
    origins = [i for i in st.origins if i >= T + 1]
    seqD = rank_dates(daily_channels(p))                      # C x N x D
    seq = np.zeros((len(origins), N, T, len(CHANNELS)), dtype=np.float16)
    elig = np.zeros((len(origins), N), dtype=bool)
    pit = np.zeros((len(origins), N), dtype=bool)
    ctx = np.zeros((len(origins), 3), dtype=np.float32)
    y = np.full((len(origins), N), np.nan, dtype=np.float32)
    for k, i in enumerate(origins):
        seq[k] = np.transpose(seqD[:, :, i - T + 1: i + 1], (1, 2, 0)).astype(np.float16)
        elig[k] = st.universe_mask(i)
        pit[k] = st250.universe_mask(i)
        c = np.array([f["context"]["bench_mom63"][i], f["context"]["bench_vol21"][i], f["context"]["breadth_mom63"][i]])
        ctx[k] = [np.nan_to_num(c[0]) * 5.0, np.nan_to_num(c[1]) * 50.0, (np.nan_to_num(c[2], nan=0.5) - 0.5) * 4.0]
        if i + 1 + H < D:
            with np.errstate(invalid="ignore", divide="ignore"):
                y[k] = p.close[:, i + 1 + H] / p.close[:, i + 1] - 1.0
        seq[k][~elig[k]] = 0
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, origins=np.array(origins), dates=np.array([p.dates[i] for i in origins]), seq=seq, elig=elig, pit=pit, ctx=ctx, y=y, tickers=np.array(p.tickers), channels=np.array(CHANNELS))
    print("origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]], "mean eligible", float(elig.sum(1).mean()), "labelled", int(np.isfinite(y).any(1).sum()))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
