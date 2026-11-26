"""The frozen legacy_v1 composite recomputed AS-OF a past session, from the long research store.

It calls the UNCHANGED v1 signal functions (app/signals/*) exactly as app/scanner.py does, on the trailing WINDOW sessions ending at the origin (262 sessions is what the real scans stored: PRICE_HISTORY_DAYS=380
calendar days -> about 262 rows), with the same cross-sectional steps (RS percentile rank over the universe, 12-1 momentum percentile). Nothing about v1 is modified; this is a reproduction of its output at past dates,
verified against the saved real scan by `parity` (see docs/forecasting). Differences from the saved scan can come only from data revisions (the history was re-fetched later) and from the survivor universe."""
from __future__ import annotations

import multiprocessing as mp

import numpy as np
import pandas as pd

from app.signals.adx_signal import compute_adx
from app.signals.composite import compute_composite
from app.signals.frog_in_pan import compute_fip
from app.signals.mansfield import compute_mansfield
from app.signals.momentum import compute_momentum
from app.signals.relative_strength import compute_rs_raw, rank_universe, rs_score_to_0_100
from app.signals.technicals import compute_technicals
from app.signals.trend_template import compute_trend_template
from app.signals.vcp import compute_vcp
from app.signals.volume import compute_volume

from .longhist import LongPanel

WINDOW = 262
MIN_ROWS = 60
_P: LongPanel | None = None


def _frame(p: LongPanel, a: int, i: int) -> pd.DataFrame | None:
    s = max(0, i - WINDOW + 1)
    c = p.close[a, s: i + 1]
    ok = np.isfinite(c)
    if ok.sum() < MIN_ROWS:
        return None
    idx = pd.DatetimeIndex(p.dates[s: i + 1])
    df = pd.DataFrame({"Open": p.open[a, s: i + 1], "High": p.high[a, s: i + 1], "Low": p.low[a, s: i + 1], "Close": c, "Volume": p.volume[a, s: i + 1]}, index=idx)
    return df[ok]


def composite_at(p: LongPanel, i: int) -> np.ndarray:
    """v1 composite_score per ticker at origin index i (NaN where v1 could not score it)."""
    n = len(p.tickers)
    frames = [(_frame(p, a, i) if np.isfinite(p.close[a, i]) else None) for a in range(n)]
    s = max(0, i - WINDOW + 1)
    bench = pd.DataFrame({"Close": p.bench[s: i + 1]}, index=pd.DatetimeIndex(p.dates[s: i + 1])).dropna()
    rs_raw, mom_res, mom_raw = {}, {}, {}
    for a, df in enumerate(frames):
        t = p.tickers[a]
        if df is None:
            continue
        try:
            rs_raw[t] = compute_rs_raw(df)
            m = compute_momentum(df)
            mom_res[t], mom_raw[t] = m, m.momentum_12_1
        except Exception:      # noqa: BLE001  (v1 treats a failure as unscorable)
            rs_raw[t] = float("nan")
    ranks = rank_universe(rs_raw)
    valid = {t: v for t, v in mom_raw.items() if not np.isnan(v)}
    mom_score = {}
    if valid:
        from scipy.stats import rankdata
        ts = list(valid)
        rr = rankdata(np.array([valid[t] for t in ts]), method="average") / len(ts) * 100
        mom_score = dict(zip(ts, rr))
    out = np.full(n, np.nan)
    for a, df in enumerate(frames):
        t = p.tickers[a]
        if df is None or t not in mom_res:
            continue
        try:
            rs_rank = ranks.get(t, 50.0)
            tt = compute_trend_template(df, rs_rank)
            vcp = compute_vcp(df)
            mans = compute_mansfield(df, bench)
            mom = mom_res[t]
            fip = compute_fip(df)
            vol = compute_volume(df)
            adx = compute_adx(df)
            compute_technicals(df, adx.adx)
            comp = compute_composite(rs_score=rs_score_to_0_100(rs_rank), momentum_12_1_score=mom_score.get(t, 50.0), trend_template_score=tt.score, vcp_score=vcp.score, mansfield_score=mans.score,
                                     high_proximity_score=mom.high_proximity_score, fip_score=fip.fip_score, risk_adj_score=mom.risk_adj_score, volume_score=vol.score, adx_score=adx.score)
            out[a] = comp.composite_score
        except Exception:      # noqa: BLE001
            continue
    return out


def _work(i: int):
    return i, composite_at(_P, i)


def composite_many(p: LongPanel, origins: list[int], workers: int = 8) -> dict[int, np.ndarray]:
    """Parallel over origins (fork: the panel is shared copy-on-write, no pickling of the arrays)."""
    global _P
    _P = p
    ctx = mp.get_context("fork")
    with ctx.Pool(workers) as pool:
        return dict(pool.imap_unordered(_work, origins, chunksize=1))
