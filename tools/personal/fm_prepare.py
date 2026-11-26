#!/usr/bin/env python3
"""Builds the model inputs for the pretrained-model study (main venv; local files only). Universe PIT250 at every 20th weekly origin from 2019-01-02 (labels must have matured). Per origin: the last 252 daily
simple returns (percent, adjusted) and the last 252 adjusted OHLCV rows per security. Everything uses data up to and including the origin only."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR      # noqa: E402
from long_run import BASE, load_all          # noqa: E402
from long_v3 import UStudy                   # noqa: E402

CTX = 252
STEP = 20


def main(out: Path) -> None:
    p, f = load_all(BASE / "history-max")
    probe = LR.Study(p, f, "x", 1)
    last = len(p.dates) - 1
    st = UStudy(p, f, "dev", last + 1, "PIT250", ())
    origins = [i for i in st.origins if p.dates[i] >= "2019-01-02"]
    origins = origins[::4]                                    # every 4th weekly origin ~ every 20 sessions
    arrays = {"origins": np.array(origins), "dates": np.array([p.dates[i] for i in origins]), "alldates": np.array(p.dates), "tickers": np.array(p.tickers)}
    for i in origins:
        idx = st.origin(i)[0]
        win = slice(i - CTX + 1, i + 1)
        c = p.close[idx][:, win]
        r = 100.0 * (c[:, 1:] / c[:, :-1] - 1.0)
        ok = np.isfinite(r).all(axis=1) & np.isfinite(p.open[idx][:, win]).all(axis=1)
        idx = idx[ok]
        arrays[f"idx_{i}"] = idx
        arrays[f"ret_{i}"] = (100.0 * (p.close[idx][:, i - CTX + 1: i + 1][:, 1:] / p.close[idx][:, i - CTX + 1: i + 1][:, :-1] - 1.0)).astype(np.float32)
        arrays[f"ohlcv_{i}"] = np.stack([p.open[idx][:, win], p.high[idx][:, win], p.low[idx][:, win], p.close[idx][:, win], p.volume[idx][:, win]], axis=2).astype(np.float32)
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, **arrays)
    print("origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]], "mean n", np.mean([len(arrays[f'idx_{i}']) for i in origins]))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
