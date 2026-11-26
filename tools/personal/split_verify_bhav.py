#!/usr/bin/env python3
"""Verify detected price breaks against the EXCHANGE'S OWN dated bar (stored bhavcopy: OPEN/CLOSE/PREVCLOSE per symbol and day). For a break on data date d with implied ratio R:
  EARLY_ADJUSTED_BAR : the exchange close on d divided by the stored (raw) close on d is within 3% of a ratio R' (the stored bar of d is the exchange bar divided by R': the provider applied the corporate action one session early) -> the true ex-date is the next session;
  UNADJUSTED_HISTORY : the exchange close on d equals the stored close (ratio ~ 1) and the exchange PREVCLOSE on d divided by the stored raw close of d-1 is within 3% of 1/R' (the exchange adjusted its reference price on the ex-date, the provider's earlier history is on the old basis);
  SCHEME             : the exchange PREVCLOSE is adjusted but a scheme/demerger record exists (no correction: the holder receives other shares);
  CONSISTENT_WITH_EXCHANGE : the exchange shows the same fall (genuine);  NO_EXCHANGE_BAR : symbol/day missing.
R' = the nearest customary ratio when within 3%, else the measured ratio. A break is CORRECTABLE only in the first two classes. Output: audit/split-bhav-<panel>.json."""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
from long_run import BASE                                # noqa: E402

BHAV = BASE / "nse-bhavcopy"
CUSTOM = (1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 10.0, 20.0)
SERIES = ("EQ", "BE", "BZ", "SM", "ST", "XT", "T0", "IT", "GC")
_cache: dict[str, dict] = {}
_alias: dict[str, list[tuple[str, str]]] | None = None


def aliases(sym: str) -> list[tuple[str, str]]:
    """(old symbol, effective date YYYY-MM-DD) pairs for a symbol that was renamed: the exchange file of an earlier date lists the OLD symbol."""
    global _alias
    if _alias is None:
        import csv
        import datetime as dt
        _alias = {}
        fn = BASE / "nse-master" / "symbolchange.csv"
        if fn.exists():
            for row in csv.reader(fn.open(encoding="utf-8", errors="replace")):
                if len(row) >= 4 and row[1].strip() and row[2].strip():
                    try:
                        d = dt.datetime.strptime(row[3].strip(), "%d-%b-%Y").date().isoformat()
                    except ValueError:
                        continue
                    _alias.setdefault(row[2].strip(), []).append((row[1].strip(), d))
    return _alias.get(sym, [])


def bar(date: str, sym: str) -> dict | None:
    if date not in _cache:
        rows = {}
        fn = BHAV / f"{date}.zip"
        if fn.exists():
            try:
                z = zipfile.ZipFile(fn)
                lines = z.read(z.namelist()[0]).decode("utf-8", "replace").splitlines()
                hdr = lines[0].split(",")
                if hdr[0] == "TradDt":                                  # the exchange's newer (UDiFF) layout, in use from mid-2024
                    ix = {h: n for n, h in enumerate(hdr)}
                    for line in lines[1:]:
                        c = line.split(",")
                        if len(c) > ix["PrvsClsgPric"] and c[ix["SctySrs"]] in SERIES:
                            sy = c[ix["TckrSymb"]]
                            if sy not in rows or c[ix["SctySrs"]] == "EQ":
                                rows[sy] = {"open": float(c[ix["OpnPric"]]), "close": float(c[ix["ClsPric"]]), "prev": float(c[ix["PrvsClsgPric"]]), "series": c[ix["SctySrs"]]}
                else:
                    for line in lines[1:]:
                        c = line.split(",")
                        if len(c) > 7 and c[1] in SERIES:
                            if c[0] not in rows or c[1] == "EQ":
                                rows[c[0]] = {"open": float(c[2]), "close": float(c[5]), "prev": float(c[7]), "series": c[1]}
            except (OSError, ValueError, zipfile.BadZipFile):
                rows = {}
        _cache[date] = rows
        if len(_cache) > 400:
            _cache.pop(next(iter(_cache)))
    r = _cache[date].get(sym)
    if r is None:
        for old, eff in aliases(sym):
            if date < eff and old in _cache[date]:
                return _cache[date][old]
    return r


def snap(r: float) -> float:
    b = min(CUSTOM, key=lambda x: abs(np.log(r / x)))
    return b if abs(np.log(r / b)) < np.log(1.03) else r


def verify_event(e: dict, p, scheme: bool = False) -> dict:
    k = p.tickers.index(e["ticker"])
    d = e["index"]
    sym = e["ticker"][:-3] if e["ticker"].endswith(".NS") else e["ticker"]
    b0, b1 = bar(p.dates[d - 1], sym), bar(p.dates[d], sym)
    if b1 is None or b0 is None:
        return {**e, "bhav_class": "NO_EXCHANGE_BAR", "correctable": False}
    raw_d, raw_p = float(p.raw_close[k, d]), float(p.raw_close[k, d - 1])
    r_early = b1["close"] / raw_d if raw_d > 0 else np.nan
    prev_ratio = raw_p / b1["prev"] if b1["prev"] > 0 else np.nan
    out = {**e, "exchange": {"close_d": b1["close"], "prev_close_d": b1["prev"], "close_dm1": b0["close"], "stored_raw_close_d": raw_d, "stored_raw_close_dm1": raw_p, "ratio_exchange_over_stored_close_d": float(r_early), "ratio_stored_prev_over_exchange_prev": float(prev_ratio)}}
    if r_early > 1.35 and abs(np.log(r_early / snap(r_early))) < 0.03 and abs(b0["close"] / raw_p - 1) < 0.03:
        out.update({"bhav_class": "EARLY_ADJUSTED_BAR", "verified_ratio": snap(r_early), "correctable": True})
    elif abs(r_early - 1) < 0.03 and prev_ratio > 1.35 and abs(np.log(prev_ratio / snap(prev_ratio))) < 0.03 and abs(b0["close"] / raw_p - 1) < 0.03:
        out.update({"bhav_class": "UNADJUSTED_HISTORY", "verified_ratio": snap(prev_ratio), "correctable": True})
    elif abs(r_early - 1) < 0.03 and abs(b1["prev"] / b0["close"] - 1) < 0.03:
        out.update({"bhav_class": "CONSISTENT_WITH_EXCHANGE", "correctable": False})
    elif abs(r_early - 1) < 0.03 and prev_ratio > 1.2:
        out.update({"bhav_class": "SCHEME_OR_OTHER_ADJUSTED_REFERENCE", "correctable": False, "reference_ratio": float(prev_ratio)})
    else:
        out.update({"bhav_class": "UNRESOLVED", "correctable": False})
    return out


if __name__ == "__main__":
    import os
    os.environ["TR_PRICE_BASIS"] = "off"                     # detection and verification run on the UNCORRECTED stored panel
    import collections
    which = sys.argv[1] if len(sys.argv) > 1 else "live"
    if which == "live":
        from shadow_run import load_store
        p = load_store(BASE / "history-max")
    else:
        from pit_rescore import load_panel
        p = load_panel()
    ev = json.loads((BASE / "replay-v18" / "audit" / f"split-events-{which}.json").read_text())["events"]
    res = [verify_event(e, p) for e in ev]
    (BASE / "replay-v18" / "audit" / f"split-bhav-{which}.json").write_text(json.dumps(res, indent=1, default=float))
    print(which, len(res), collections.Counter(r["bhav_class"] for r in res), "correctable", sum(r["correctable"] for r in res))
    for r in res[:30] if which == "live" else []:
        x = r.get("exchange", {})
        print(f"  {r['ticker']:13s} {r['date']} {r['bhav_class']:36s} ratio {r.get('verified_ratio','-')} | exch/stored close {x.get('ratio_exchange_over_stored_close_d',float('nan')):.3f} stored-prev/exch-prev {x.get('ratio_stored_prev_over_exchange_prev',float('nan')):.3f}")
