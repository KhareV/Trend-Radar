#!/usr/bin/env python3
"""Runs ONE pretrained forecaster, zero-shot, on the inputs built by fm_prepare.py (runs inside the isolated fm / fm-kronos environment; local files only, no network except the one-off weight download).
One fixed configuration per model (docs/forecasting/preregistration-long-v3.json). Output: score per security per origin = predicted 20-session cumulative return (percent for the return models,
fraction for Kronos); resumable per origin; fixed seeds."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

H = 20


def run_chronos2(dev):
    import torch
    from chronos import Chronos2Pipeline
    pipe = Chronos2Pipeline.from_pretrained("amazon/chronos-2", device_map=dev)
    q = list(getattr(pipe, "quantiles", []))
    mid = q.index(0.5) if 0.5 in q else None

    def score(R, dates, ohlcv):
        outs = pipe.predict([torch.tensor(r) for r in R], prediction_length=H, batch_size=128)
        res = []
        for o in outs:
            a = o.float().cpu().numpy()                       # (1, Q, H)
            m = a[0, mid if mid is not None else a.shape[1] // 2]
            res.append(float(m.sum()))
        return np.array(res)
    return score


def run_tirex2(dev):
    import torch
    from tirex2 import TimeseriesType, load_model
    model = load_model("NX-AI/TiRex-2", device=dev)
    lv = list(model._quantile_levels())
    mid = lv.index(0.5) if 0.5 in lv else len(lv) // 2

    def score(R, dates, ohlcv):
        ts = [TimeseriesType(target=torch.tensor(r[None, :]), past_covariates=None, future_covariates=None) for r in R]
        outs = model.forecast(ts, prediction_length=H, output_type="numpy", batch_size=256)
        return np.array([float(o[0, mid].sum()) for o in outs])
    return score


def run_timesfm(dev):
    import timesfm
    model = timesfm.TimesFM_2p5_200M_torch.from_pretrained("google/timesfm-2.5-200m-pytorch")
    model.compile(timesfm.ForecastConfig(max_context=256, max_horizon=32, normalize_inputs=True, use_continuous_quantile_head=True, force_flip_invariance=True, infer_is_positive=False, fix_quantile_crossing=True))

    def score(R, dates, ohlcv):
        point, _ = model.forecast(horizon=H, inputs=[np.asarray(r, dtype=np.float32) for r in R])
        return np.asarray(point)[:, :H].sum(axis=1).astype(float)
    return score


def run_kronos(dev, kron_src):
    import pandas as pd
    import torch
    sys.path.insert(0, kron_src)
    from model import Kronos, KronosPredictor, KronosTokenizer
    tok = KronosTokenizer.from_pretrained("NeoQuasar/Kronos-Tokenizer-base")
    mdl = Kronos.from_pretrained("NeoQuasar/Kronos-small")
    tok.eval()
    mdl.eval()                                                  # inference mode: dropout off (MPS attention rejects dropout)
    pred = KronosPredictor(mdl, tok, device=dev, max_context=512)

    def score(R, dates, ohlcv):
        x_ts = pd.to_datetime(pd.Series(dates))
        y_ts = pd.Series(pd.bdate_range(x_ts.iloc[-1] + pd.Timedelta(days=1), periods=H))
        out = np.full(len(ohlcv), np.nan)
        for s in range(0, len(ohlcv), 96):
            chunk = ohlcv[s: s + 96]
            dfs = [pd.DataFrame({"open": a[:, 0], "high": a[:, 1], "low": a[:, 2], "close": a[:, 3], "volume": a[:, 4], "amount": a[:, 3] * a[:, 4]}) for a in chunk]
            torch.manual_seed(1000 + s)
            res = pred.predict_batch(dfs, [x_ts] * len(dfs), [y_ts] * len(dfs), pred_len=H, T=1.0, top_p=0.9, sample_count=1, verbose=False)
            for k, d in enumerate(res):
                out[s + k] = float(d["close"].iloc[-1] / chunk[k][-1, 3] - 1.0)
        return out
    return score


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model", choices=("chronos2", "tirex2", "kronos", "timesfm"))
    ap.add_argument("inputs", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--max-origins", type=int, default=0)
    ap.add_argument("--max-series", type=int, default=0)
    ap.add_argument("--kronos-src", default="")
    a = ap.parse_args()
    z = np.load(a.inputs, allow_pickle=False)
    origins = [int(x) for x in z["origins"]]
    dates_all = z["dates"]
    if a.max_origins:
        origins = origins[-a.max_origins:]
    scorer = {"chronos2": lambda: run_chronos2(a.device), "tirex2": lambda: run_tirex2(a.device), "kronos": lambda: run_kronos(a.device, a.kronos_src), "timesfm": lambda: run_timesfm(a.device)}[a.model]()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    done = {}
    if a.out.exists():
        d = np.load(a.out)
        done = {k: d[k] for k in d.files}
    t0 = time.time()
    for n, i in enumerate(origins):
        key = f"s_{i}"
        if key in done:
            continue
        R, O = z[f"ret_{i}"], z[f"ohlcv_{i}"]
        if a.max_series:
            R, O = R[: a.max_series], O[: a.max_series]
        dts = [str(x) for x in list(z["alldates"][i - 251: i + 1])] if "alldates" in z.files else [str(x) for x in np.arange(O.shape[1])]
        t = time.time()
        done[key] = scorer(R, dts, O)
        np.savez(a.out, **done)
        print(f"{a.model} origin {i} ({n + 1}/{len(origins)}) series {len(R)} {time.time() - t:.1f}s", flush=True)
    print("done", round(time.time() - t0), "s")


if __name__ == "__main__":
    main()
