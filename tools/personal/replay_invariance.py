#!/usr/bin/env python3
"""Post-cutoff deletion / poisoning invariance on the REAL live store (repeatable local command). For an origin `i` (default: 30 sessions before the last) the website's inference functions (frozen v1 composite and the
named-stock return range DIST_RISK_v1) are evaluated twice: (a) on the data cut at the origin, (b) on the full data with every price, volume and corporate-action value AFTER the origin overwritten by absurd values. The
forecasts must be identical; any difference means information after the origin entered the forecast. Writes nothing to any journal (a temporary directory is used). Exit code 0 only if both checks pass.
Usage: backend/.venv312/bin/python tools/personal/replay_invariance.py [--origin-back 30]"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import distshadow as DS                # noqa: E402
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from app.forecast import riskshadow as RS                # noqa: E402
from app.forecast.v1_asof import composite_at            # noqa: E402
from shadow_run import BASE, load_store                  # noqa: E402


def _by_session(v, p) -> bool:
    return isinstance(v, np.ndarray) and v.ndim in (1, 2) and v.shape[-1] == len(p.dates) and v.dtype.kind == "f"


def cut(p, n: int):
    d = {k: (v[..., :n].copy() if _by_session(v, p) else v) for k, v in vars(p).items()}
    d["dates"] = tuple(p.dates[:n])
    return SimpleNamespace(**d)


def poison(p, n: int):
    d = {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in vars(p).items()}
    for k, v in d.items():
        if _by_session(v, p):
            v[..., n:] = v[..., n:] * 9.0 + 7.0                                  # price, volume, benchmark: every session after the origin
    return SimpleNamespace(**d)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--origin-back", type=int, default=30)
    ap.add_argument("--store", type=Path, default=BASE / "history-max")
    a = ap.parse_args()
    p = load_store(a.store)
    i = len(p.dates) - 1 - a.origin_back
    past, bad = cut(p, i + 1), poison(p, i + 1)
    print("origin", p.dates[i], "| sessions after it overwritten:", len(p.dates) - 1 - i)
    ok = True
    v1a, v1b = composite_at(past, i), composite_at(bad, i)
    same = bool(np.array_equal(np.nan_to_num(v1a, nan=-9e9), np.nan_to_num(v1b, nan=-9e9)))
    print("frozen v1 composite identical:", same, "| scored stocks", int(np.isfinite(v1a).sum()))
    ok &= same
    fa, fb = PF.compute(past), PF.compute(bad)
    elig = fa["eligible"]
    origins_a = [j for j in LR.Study(past, fa, "shadow", len(past.dates)).origins if past.dates[j] >= "2012-01-01"]
    with tempfile.TemporaryDirectory() as td:
        dt0 = dt.date.fromisoformat(p.dates[i])
        res = DS.emit(past, elig, origins_a, Path(td), i, "0" * 64, now=dt.datetime(dt0.year, dt0.month, dt0.day, 14, 0, tzinfo=dt.timezone.utc))
        recs = [json.loads(l)["body"] for l in (Path(td) / DS.LEDGER).read_text().splitlines()] if (Path(td) / DS.LEDGER).exists() else []
    if not recs:
        print("range candidate abstained:", res.get("abstained"), res.get("reason"))
        return 1
    b = RS.Built(bad)
    ylog = DS.exec_log_returns(bad.close, bad.open)
    params = RS.fit_risk(b, fb["eligible"], i, origins_a)
    zq = DS.standardised_quantiles(b, ylog, fb["eligible"], params, origins_a, i)
    out = DS.quantiles_from(params, zq, b, fb["eligible"], ylog, i)
    for r in recs:
        idx = [p.tickers.index(t) for t in r["tickers"]]
        got = np.array([[float(f"{x:.6g}") for x in out[r["model"]][k]] for k in idx])
        same_q = bool(np.array_equal(got, np.array(r["quantiles"])))
        print(f"range model {r['model']:7s}: {len(idx)} stocks, quantiles identical after the cut-versus-poisoned-future comparison: {same_q}")
        ok &= same_q
    print("INVARIANT" if ok else "LOOK-AHEAD DETECTED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
