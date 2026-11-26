#!/usr/bin/env python3
"""Free analyst-expectation snapshots for the liquid-250 (Yahoo Finance analysis data via yfinance; owner authorisation 25 Nov 2026: "use data which
is available for free all across internet official or unofficial"). Yahoo shows the CURRENT consensus with its own 7/30/60/90-day-ago values, so
history cannot be backfilled: each snapshot is a point-in-time record stamped with its fetch time.

  snapshot <origin> [symbols-from]   fetch eps_trend, eps_revisions, earnings_estimate, recommendations, price targets for the roster; raw JSON per
                                     symbol under analyst-snapshots/<origin>/, manifest with sha256 and fetch times; pacing 1 s; stop on 401/403/429
  census <origin>                    outcome-blind coverage and novelty (no return is read)"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
OUT = R / "analyst-snapshots"


def roster_symbols(origin: str) -> list[str]:
    tags = json.loads((R / "liquid250-benchmark-20261125" / "issuance.json").read_text())["issued"]
    o = max(k for k in tags if k <= origin)
    return [t.rsplit("#", 1)[0] for t in tags[o]]


def _df(x):
    if x is None:
        return None
    if isinstance(x, dict):
        return x
    try:
        return json.loads(x.reset_index().to_json(orient="records", date_format="iso"))
    except Exception:  # noqa: BLE001
        return str(x)


def snapshot(origin: str, symbols_from: str | None = None):
    import yfinance as yf
    syms = json.loads(Path(symbols_from).read_text()) if symbols_from else roster_symbols(origin)
    d = OUT / origin
    d.mkdir(parents=True, exist_ok=True)
    man_p = d / "manifest.json"
    man = json.loads(man_p.read_text()) if man_p.exists() else {}
    for s in syms:
        if s in man and man[s].get("state") == "ok":
            continue
        rec = {"symbol": s, "yahoo": s + ".NS", "fetched_utc": None}
        try:
            tk = yf.Ticker(s + ".NS")
            for k in ("eps_trend", "eps_revisions", "earnings_estimate", "recommendations", "analyst_price_targets"):
                rec[k] = _df(getattr(tk, k))
            rec["fetched_utc"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            body = json.dumps(rec, sort_keys=True, default=str).encode()
            (d / f"{s}.json").write_bytes(body)
            man[s] = {"state": "ok", "sha256": hashlib.sha256(body).hexdigest(), "fetched_utc": rec["fetched_utc"]}
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            man[s] = {"state": type(e).__name__, "detail": msg[:160]}
            if any(c in msg for c in ("401", "403", "429", "Too Many Requests")):
                man_p.write_text(json.dumps(man, indent=1))
                raise SystemExit(f"stopping: {msg[:120]}")
        man_p.write_text(json.dumps(man, indent=1))
        time.sleep(1.0)
    from collections import Counter
    print(Counter(v["state"] for v in man.values()))


def _get(recs, period, field):
    if not isinstance(recs, list):
        return None
    for r in recs:
        if r.get("period") == period:
            v = r.get(field)
            return float(v) if v is not None and not (isinstance(v, float) and math.isnan(v)) else None
    return None


def features(origin: str) -> pd.DataFrame:
    rows = []
    for f in sorted((OUT / origin).glob("*.json")):
        if f.name in ("manifest.json", "census.json"):
            continue
        r = json.loads(f.read_text())
        if "symbol" not in r:
            continue
        cur, d30, d90 = _get(r.get("eps_trend"), "0y", "current"), _get(r.get("eps_trend"), "0y", "30daysAgo"), _get(r.get("eps_trend"), "0y", "90daysAgo")
        n = _get(r.get("earnings_estimate"), "0y", "numberOfAnalysts")
        up, dn = _get(r.get("eps_revisions"), "0y", "upLast30days"), _get(r.get("eps_revisions"), "0y", "downLast30days")
        rc = r.get("recommendations") if isinstance(r.get("recommendations"), list) else []
        def net(p):
            x = next((q for q in rc if q.get("period") == p), None)
            if not x:
                return None
            tot = sum(x.get(k, 0) or 0 for k in ("strongBuy", "buy", "hold", "sell", "strongSell"))
            return ((x.get("strongBuy", 0) + x.get("buy", 0)) - (x.get("sell", 0) + x.get("strongSell", 0))) / tot if tot else None
        n0, n1 = net("0m"), net("-1m")
        rows.append({"symbol": r["symbol"], "n_analysts_0y": n, "eps0y": cur,
                     "rev30_0y": (cur - d30) / abs(d30) if cur is not None and d30 not in (None, 0) else None,
                     "rev90_0y": (cur - d90) / abs(d90) if cur is not None and d90 not in (None, 0) else None,
                     "net_rev30_0y": (up - dn) / n if None not in (up, dn) and n else None,
                     "rec_change_1m": (n0 - n1) if None not in (n0, n1) else None, "rec_net_0m": n0})
    return pd.DataFrame(rows)


def census(origin: str):
    df = features(origin)
    syms = roster_symbols(origin)
    cov = {"roster": len(syms), "snapshots": len(df),
           "with_any_estimate": int(df.n_analysts_0y.notna().sum()), "with_>=3_analysts": int((df.n_analysts_0y >= 3).sum()),
           "with_rev30": int(df.rev30_0y.notna().sum()), "with_net_rev30": int(df.net_rev30_0y.notna().sum()), "with_rec_change": int(df.rec_change_1m.notna().sum()),
           "nonzero_rev30_share": float((df.rev30_0y.fillna(0).abs() > 1e-9).mean()), "nonzero_rec_change_share": float((df.rec_change_1m.fillna(0).abs() > 1e-9).mean()),
           "rev30_quantiles": {str(q): float(df.rev30_0y.quantile(q)) for q in (0.1, 0.25, 0.5, 0.75, 0.9)},
           "analysts_median": float(df.n_analysts_0y.median())}
    # novelty vs the A1 momentum/size features of the same names at the latest frozen origin (features only; no return)
    A1 = R / "agg-all-signals-a1"
    meta = pd.read_csv(A1 / "rows.csv.gz")
    F = np.load(A1 / "features.npz", allow_pickle=True)
    names = list(F["names"])
    tags = json.loads((R / "liquid250-benchmark-20261125" / "issuance.json").read_text())["issued"]
    o = max(k for k in tags if k <= origin)
    sym_of = dict(zip([int(x) for x in np.load(R / "liquid250-benchmark-20261125" / "issuance.npz")[f"iss__{o}"]], [t.rsplit("#", 1)[0] for t in tags[o]]))
    m = meta[meta.origin == o].copy()
    m["symbol"] = m.a.map(sym_of)
    for f in ("mom12_1", "mom63", "mom21", "vol63"):
        if f in names:
            m[f] = F["X"][m.index.to_numpy(), names.index(f)]
    j = df.merge(m[["symbol"] + [f for f in ("mom12_1", "mom63", "mom21", "vol63") if f in m.columns]], on="symbol", how="inner")
    nov = {}
    for a in ("rev30_0y", "net_rev30_0y", "rec_change_1m"):
        nov[a] = {f: float(j[a].rank().corr(j[f].rank())) for f in ("mom12_1", "mom63", "mom21", "vol63") if f in j.columns}
    res = {"origin": origin, "features_origin_for_novelty": o, "coverage": cov, "spearman_vs_features": nov, "rows_joined": len(j)}
    (OUT / origin / "census.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    {"snapshot": snapshot, "census": census}[sys.argv[1]](*sys.argv[2:])
