#!/usr/bin/env python3
"""Exchange-verified price-basis corrections for the 499-name store (audit of 22 Nov 2026). A correction rescales every session BEFORE the break date d of one security: open/high/low/close/raw close x (1/R) and volume x R (so traded value is unchanged).
Only breaks verified against the exchange's own stored bars (split_verify_bhav.py) are corrected: EARLY_ADJUSTED_BAR and UNADJUSTED_HISTORY with a customary ratio; plus REBASED_TO_EXCHANGE (the stored closes of the five sessions before d differ from the exchange's closes by one constant factor within 2%
while the stored bar on d equals the exchange's). Everything else stays uncorrected and visible. Output: audit/corrections.json; apply(panel) returns a corrected COPY (the stored files are never touched)."""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
from long_run import BASE                                # noqa: E402
import split_verify_bhav as SV                           # noqa: E402

CUSTOM = SV.CUSTOM


def rebase_factor(e: dict, p) -> float | None:
    k = p.tickers.index(e["ticker"])
    d = e["index"]
    sym = e["ticker"][:-3] if e["ticker"].endswith(".NS") else e["ticker"]
    ratios = []
    for j in range(1, 6):
        b = SV.bar(p.dates[d - j], sym)
        raw = p.raw_close[k, d - j]
        if b is None or not np.isfinite(raw) or b["close"] <= 0:
            return None
        ratios.append(float(raw) / b["close"])
    r = np.array(ratios)
    b1 = SV.bar(p.dates[d], sym)
    if b1 is None or abs(float(p.raw_close[k, d]) / b1["close"] - 1) > 0.03:
        return None
    return float(r.mean()) if (r.max() / r.min() - 1) < 0.02 and r.mean() > 1.35 else None


def build(p) -> list[dict]:
    ev = json.loads((BASE / "replay-v18" / "audit" / "split-bhav-live.json").read_text())
    out = []
    for e in ev:
        if e["bhav_class"] in ("EARLY_ADJUSTED_BAR", "UNADJUSTED_HISTORY") and e.get("verified_ratio") in CUSTOM:
            out.append({"ticker": e["ticker"], "date": e["date"], "index": e["index"], "ratio": float(e["verified_ratio"]), "basis": f"exchange bar check: {e['bhav_class']}", "exchange": e["exchange"]})
        elif e["bhav_class"] == "CONSISTENT_WITH_EXCHANGE" and e["exchange"]["ratio_stored_prev_over_exchange_prev"] > 1.35:
            f = rebase_factor(e, p)
            if f:
                out.append({"ticker": e["ticker"], "date": e["date"], "index": e["index"], "ratio": f, "basis": "REBASED_TO_EXCHANGE: stored closes of the five prior sessions are a constant multiple of the exchange's", "exchange": e["exchange"]})
    return out


def apply(p, corrections: list[dict]):
    arr = {k: getattr(p, k).copy() for k in ("open", "high", "low", "close", "raw_close", "volume")}
    for c in corrections:
        k = p.tickers.index(c["ticker"])
        d = c["index"]
        R = c["ratio"]
        for name in ("open", "high", "low", "close", "raw_close"):
            arr[name][k, :d] = arr[name][k, :d] / R
        arr["volume"][k, :d] = arr["volume"][k, :d] * R
    return dataclasses.replace(p, **arr)


def write_sidecar(c: list[dict]) -> Path:
    """the versioned sidecar read by app.forecast.pricebasis (default on; TR_PRICE_BASIS=off disables)."""
    import datetime as dt
    out = {"schema": "TR_PRICE_BASIS_CORRECTIONS_V1", "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "method": "exchange-verified: the stored bar of the break date equals the exchange bar divided by the ratio (or the exchange reference price was adjusted); see docs/forecasting/final-plan/ACCURACY_AUDIT.md",
           "corrections": [{"ticker": x["ticker"], "date": x["date"], "ratio": x["ratio"], "evidence": x["basis"], "exchange": x["exchange"]} for x in c]}
    fn = BASE / "history-max" / "price-basis-corrections.json"
    fn.write_text(json.dumps(out, indent=1, default=float))
    return fn


if __name__ == "__main__":
    import os
    os.environ["TR_PRICE_BASIS"] = "off"                     # detection and verification always run on the UNCORRECTED stored panel
    from shadow_run import load_store
    p = load_store(BASE / "history-max")
    c = build(p)
    (BASE / "replay-v18" / "audit" / "corrections.json").write_text(json.dumps(c, indent=1, default=float))
    for x in c:
        print(f"{x['ticker']:13s} {x['date']} ratio {x['ratio']:.4f}  {x['basis']}")
    print(len(c), "corrections; sidecar", write_sidecar(c) if "--write-sidecar" in sys.argv else "(not written; pass --write-sidecar)")
