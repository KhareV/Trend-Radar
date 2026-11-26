"""Exchange-verified PRICE-BASIS corrections for the research price store (audit of 22 Nov 2026).
The provider's Close is split-adjusted, but for some corporate actions the adjustment starts ONE SESSION EARLY: the bar of the break date is the exchange's own bar divided by the ratio while every earlier bar is on the old basis, which manufactures a one-session
fall of 50-80% (exchange bars checked: CDSL 2017-07-03 2:1, CGCL and MOTILALOFS 2024-01-01 4:1, GPIL 2024-01-01 5:1, TRENT 2026-01-01 3:2). The correction rescales every session BEFORE the break date of one security: open/high/low/close/raw close x 1/R and volume x R, so the
traded value (raw close x volume) is unchanged. Only breaks verified against the exchange's stored bars are listed in the sidecar `price-basis-corrections.json` next to the store (written by tools/personal/split_corrections.py); the stored provider files are never edited.
A correction is applied only while the stored series still shows the break (the open of the break date over the previous adjusted close is at most 1.25 / R); a series the provider has repaired is left alone.
Setting TR_PRICE_BASIS=off disables the sidecar (reproduces the uncorrected panel, for example the original replay-v18). Returns a COPY."""
from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

import numpy as np

SIDECAR = "price-basis-corrections.json"
SCHEMA = "TR_PRICE_BASIS_CORRECTIONS_V1"


def load_sidecar(store: Path) -> list[dict]:
    if os.getenv("TR_PRICE_BASIS", "").lower() == "off":
        return []
    fn = Path(store) / SIDECAR
    if not fn.is_file():
        return []
    try:
        d = json.loads(fn.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(d, dict) or d.get("schema") != SCHEMA:
        return []
    out = []
    for c in d.get("corrections") or []:
        if isinstance(c, dict) and isinstance(c.get("ticker"), str) and isinstance(c.get("date"), str) and isinstance(c.get("ratio"), (int, float)) and c["ratio"] > 1.0:
            out.append(c)
    return out


def version(store: Path) -> dict:
    """what a NEW journal record states about the price data it was built on: the sidecar's content hash and the securities it corrects, or 'UNCORRECTED' when none is applied (no sidecar, or TR_PRICE_BASIS=off)."""
    import hashlib
    cor = load_sidecar(store)
    if not cor:
        return {"price_basis": "UNCORRECTED_PROVIDER_SERIES", "price_basis_sidecar_sha256": None, "price_basis_corrections": 0}
    blob = json.dumps(sorted((c["ticker"], c["date"], float(c["ratio"])) for c in cor)).encode()
    return {"price_basis": "SIDECAR_V1", "price_basis_sidecar_sha256": hashlib.sha256(blob).hexdigest(), "price_basis_corrections": len(cor), "price_basis_securities": sorted({c["ticker"] for c in cor})}


def apply(panel, corrections: list[dict]):
    """a corrected copy of `panel` (a LongPanel); a correction whose ticker or date is not in the panel is skipped, never guessed."""
    if not corrections:
        return panel
    names = ("open", "high", "low", "close", "raw_close", "volume")
    arr = {k: getattr(panel, k).copy() for k in names}
    idx = {t: k for k, t in enumerate(panel.tickers)}
    dates = {d: i for i, d in enumerate(panel.dates)}
    for c in corrections:
        k, d = idx.get(c["ticker"]), dates.get(c["date"])
        if k is None or d is None or d == 0:
            continue
        R = float(c["ratio"])
        with np.errstate(all="ignore"):
            gap = arr["open"][k, d] / arr["close"][k, d - 1]                    # the stored data must STILL show the break: if the provider has since repaired its series the gap is gone and the correction would double-count
        if not (np.isfinite(gap) and gap <= 1.25 / R):
            continue
        for name in ("open", "high", "low", "close", "raw_close"):
            arr[name][k, :d] = arr[name][k, :d] / R
        arr["volume"][k, :d] = arr["volume"][k, :d] * R
    return dataclasses.replace(panel, **arr)
