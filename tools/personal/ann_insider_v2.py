#!/usr/bin/env python3
"""Insider features rebuilt from the exchange ANNOUNCEMENT store for STACK_FWD_v2 (26 Nov 2026). The structured insider feed (corporates-pit) returns
nothing after ~1 May 2026; the announcement store keeps every regulatory filing notice with its exchange dissemination time.

Event classes (from the announcement subject `desc` and text `attchmntText`; no PDF is read):
  PIT_DISCLOSURE        insider-trading disclosure (SEBI PIT Reg 7(2) / old Reg 13), excluding trading-window and code-of-conduct notices
  SAST29_PROMOTER       takeover-code Reg 29 disclosure filed by a promoter / promoter group
  PLEDGE_CREATE         takeover-code Reg 31(1) encumbrance disclosure
  PLEDGE_RELEASE_INVOKE takeover-code Reg 31(2) encumbrance release / invocation disclosure
  (Reg 31(4) annual declarations are routine and excluded)
Event time = exchange dissemination time (exchdisstime, else an_dt), IST. Matched to an issuer by ISIN (any of the issuer's ISINs), else symbol.

Features at an origin (cutoff 15:30 IST; windows as A1's insider family): ins_ann_pit63, ins_ann_promoter_sast126, ins_ann_pledge_create63,
ins_ann_pledge_relinv126 = event counts in (cutoff of the session 63 or 126 sessions earlier, origin cutoff]; store issuers only (else missing), as v1.

  events        extract and classify -> research/ann-insider-v2/events.csv.gz
  concordance   outcome-blind comparison with the v1 structured features on A1 rows (2019 .. 2026-04) and activity by month"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import re
import sys
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
OUT = R / "ann-insider-v2"
IST = ZoneInfo("Asia/Kolkata")
NAMES = ("ins_ann_pit63", "ins_ann_promoter_sast126", "ins_ann_pledge_create63", "ins_ann_pledge_relinv126")
SPEC = {"ins_ann_pit63": ("PIT_DISCLOSURE", 63), "ins_ann_promoter_sast126": ("SAST29_PROMOTER", 126),
        "ins_ann_pledge_create63": ("PLEDGE_CREATE", 63), "ins_ann_pledge_relinv126": ("PLEDGE_RELEASE_INVOKE", 126)}
_PIT = re.compile(r"insider trading|prohibition of insider|\(pit\)|reg\.?\s*13|regulation 7\s*\(?2", re.I)
_NOT_TRADE = re.compile(r"trading window|code of (fair )?(conduct|disclosure)|closure of trading", re.I)
_SAST = re.compile(r"takeover|sast|substantial acquisition", re.I)


def classify(desc: str, text: str) -> list[str]:
    """pure: event classes of one announcement (may be several, e.g. 'Regulation 31(1) and 31(2)')."""
    d, t = str(desc or ""), str(text or "")
    both = d + " | " + t
    out = []
    if _NOT_TRADE.search(both):
        return out
    if _PIT.search(d) or (re.search(r"regulation 7\s*\(\s*2\s*\)", t, re.I) and re.search(r"insider", both, re.I)):
        out.append("PIT_DISCLOSURE")
    if _SAST.search(both):
        if re.search(r"regulation\s*29", t, re.I) and re.search(r"promoter", t, re.I):
            out.append("SAST29_PROMOTER")
        if re.search(r"31\s*\(\s*1\s*\)", t):
            out.append("PLEDGE_CREATE")
        if re.search(r"31\s*\(\s*2\s*\)", t):
            out.append("PLEDGE_RELEASE_INVOKE")
    return out


def event_time(rec: dict) -> dt.datetime | None:
    for k in ("exchdisstime", "an_dt"):
        try:
            return dt.datetime.strptime(str(rec.get(k)).strip(), "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
        except (TypeError, ValueError):
            continue
    return None


def events():
    OUT.mkdir(parents=True, exist_ok=True)
    rows, seen = [], set()
    for f in sorted((R / "nse-announcements" / "chunks").glob("*.ndjson.gz")):
        for line in gzip.decompress(f.read_bytes()).splitlines():
            r = json.loads(line)
            rec = r.get("rec") or {}
            cls = classify(rec.get("desc"), rec.get("attchmntText"))
            if not cls:
                continue
            key = r.get("key") or (rec.get("symbol"), rec.get("seq_id"))
            if key in seen:
                continue
            seen.add(key)
            t = event_time(rec)
            if t is None:
                continue
            for c in cls:
                rows.append((str(rec.get("symbol") or "").strip(), str(rec.get("sm_isin") or "").strip(), t.isoformat(), c, key))
    df = pd.DataFrame(rows, columns=["symbol", "isin", "t", "cls", "key"]).sort_values("t")
    df.to_csv(OUT / "events.csv.gz", index=False)
    print(json.dumps({"events": len(df), "by_class": df.cls.value_counts().to_dict(),
                      "by_year": df.assign(y=df.t.str[:4]).groupby("y").size().loc["2018":].to_dict()}, indent=1))


def load_events():
    df = pd.read_csv(OUT / "events.csv.gz")
    ev = defaultdict(list)                              # (key, cls) -> sorted event times (epoch seconds)
    for s, i_, t, c in zip(df.symbol, df.isin, df.t, df.cls):
        ts = dt.datetime.fromisoformat(t).timestamp()
        if isinstance(i_, str) and i_:
            ev[("I", i_, c)].append(ts)
        if isinstance(s, str) and s:
            ev[("S", s, c)].append(ts)
    for k in ev:
        ev[k].sort()
    return ev


def counts(ev, isins, symbols, cls, lo, hi) -> int:
    """pure: number of events of class `cls` with lo < t <= hi for an issuer (ISIN match preferred; symbol only when no ISIN is known)."""
    keys = [("I", x, cls) for x in isins] if isins else [("S", s, cls) for s in symbols]
    n, seen = 0, set()
    for k in keys:
        ts = ev.get(k, ())
        a, b = bisect_right(ts, lo), bisect_right(ts, hi)
        for t in ts[a:b]:
            if t not in seen:
                seen.add(t)
                n += 1
    return n


def features_for_rows(meta: pd.DataFrame, dates: list[str], info: list[dict], store_syms: set, ev) -> np.ndarray:
    """N x 4 (NAMES order) for rows (origin, i, a, k): counts in (cutoff of session i-63/126, cutoff of i]; NaN for non-store issuers (as v1)."""
    cut = lambda d: dt.datetime.fromisoformat(d + "T15:30:00").replace(tzinfo=IST).timestamp()     # noqa: E731
    out = np.full((len(meta), len(NAMES)), np.nan)
    for r, (i, a) in enumerate(zip(meta["i"].to_numpy(), meta["a"].to_numpy())):
        x = info[int(a)]
        syms = list(x["symbols"])
        if syms[-1] not in store_syms:
            continue
        co = cut(dates[i])
        for j, nm in enumerate(NAMES):
            cls, w = SPEC[nm]
            out[r, j] = counts(ev, list(x.get("isins") or []), syms, cls, cut(dates[max(0, i - w)]), co)
    return out


def concordance():
    import liquid250_benchmark_20261125 as L
    c = L.ctx()
    A1 = R / "agg-all-signals-a1"
    meta = pd.read_csv(A1 / "rows.csv.gz")
    F = np.load(A1 / "features.npz", allow_pickle=True)
    names = list(F["names"])
    store_syms = {t[:-3] for t in c["p"].tickers}
    ev = load_events()
    X2 = features_for_rows(meta, list(c["bp"].dates), c["info"], store_syms, ev)
    np.save(OUT / "a1_rows_v2_insider.npy", X2)
    v1 = {n: F["X"][:, names.index(n)] for n in ("ins_promo_netsell126", "ins_pledge_create63", "ins_pledge_invoke126", "ins_net_trades63")}
    month = meta.origin.str[:7]
    act2 = pd.Series((np.nan_to_num(X2) != 0).any(axis=1)).groupby(month).mean()
    act1 = pd.Series(np.column_stack([np.nan_to_num(v) != 0 for v in v1.values()]).any(axis=1)).groupby(month).mean()
    ok = (meta.origin >= "2019-01-01") & (meta.origin <= "2026-04-30")
    pairs = {"ins_ann_pit63~|ins_net_trades63|": (X2[:, 0], np.abs(v1["ins_net_trades63"])),
             "ins_ann_promoter_sast126~|ins_promo_netsell126|": (X2[:, 1], np.abs(v1["ins_promo_netsell126"])),
             "ins_ann_pledge_create63~ins_pledge_create63": (X2[:, 2], v1["ins_pledge_create63"]),
             "ins_ann_pledge_relinv126~ins_pledge_invoke126": (X2[:, 3], v1["ins_pledge_invoke126"])}
    conc = {}
    for k, (a, b) in pairs.items():
        m = ok.to_numpy() & np.isfinite(a) & np.isfinite(b)
        conc[k] = {"rows": int(m.sum()), "spearman": float(pd.Series(a[m]).rank().corr(pd.Series(b[m]).rank())),
                   "share_v2_active_when_v1_active": float(((a[m] > 0) & (b[m] != 0)).sum() / max(1, (b[m] != 0).sum())),
                   "share_v1_active_when_v2_active": float(((a[m] > 0) & (b[m] != 0)).sum() / max(1, (a[m] > 0).sum()))}
    res = {"concordance_2019_2026_04": conc, "activity_by_month_v2": act2.loc["2025-10":].round(3).to_dict(),
           "activity_by_month_v1": act1.loc["2025-10":].round(3).to_dict(), "v2_defined_share": float(np.isfinite(X2[:, 0]).mean())}
    (OUT / "concordance.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    {"events": events, "concordance": concordance}[sys.argv[1]]()
