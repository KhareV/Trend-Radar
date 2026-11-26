#!/usr/bin/env python3
"""Detect UNADJUSTED corporate-action price breaks in a stored panel and classify the evidence (audit of 22 Nov 2026). A candidate is a session whose OPEN gaps down from the previous raw close by at least 28% while the ADJUSTED series carries
the same break (no split/bonus adjustment applied, none recorded in the provider's split column within +-3 sessions). The implied ratio is previous close / open. Evidence classes:
  A_ANNOUNCED_SPLIT  : the exchange's announcement store has a split / sub-division / bonus announcement for the symbol within [-45, +5] days of the break;
  B_SPLIT_PRICE_ONLY : no such announcement, the implied ratio is within 6% of a customary split/bonus ratio (1.5, 2, 2.5, 3, 4, 5, 10, 20) AND the new level persists (median of the next 20 closes within 0.55x-1.8x of the first close);
  C_DEMERGER_OR_SCHEME : announcements mention demerger / scheme of arrangement / amalgamation / merger / capital reduction near the date (a price drop with shareholder compensation in other shares: NOT corrected, the shareholder return needs the new shares' value);
  D_OTHER : everything else (genuine crash, suspension, unresolved).
Output: replay-v18/audit/split-events-<panel>.json. Local files only."""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from long_run import BASE                                # noqa: E402

RATIOS = (1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 10.0, 20.0)       # 1.25 removed: a 5-for-4 ratio is indistinguishable from an ordinary 20% lower-circuit session (first pass at an 18% threshold returned 217 'B' hits, almost all such sessions)
GAP = 0.28                                                   # a single-session open gap below -28% is beyond any ordinary price band
SPLIT_WORDS = ("split", "sub-division", "subdivision", "sub division", "bonus")
SCHEME_WORDS = ("demerger", "de-merger", "scheme of arrangement", "amalgamation", "merger", "capital reduction", "reduction of capital")


def nearest_ratio(r: float) -> tuple[float, float]:
    best = min(RATIOS, key=lambda x: abs(np.log(r / x)))
    return best, float(abs(np.log(r / best)))


def announcements(sym: str):
    fn = BASE / "nse-announcements" / f"{sym}.json.gz"
    if not fn.exists():
        return None
    return json.loads(gzip.decompress(fn.read_bytes()))


def detect(p, spl: np.ndarray | None = None, with_announcements: bool = True) -> list[dict]:
    D = len(p.dates)
    out = []
    import datetime as dt
    for k, t in enumerate(p.tickers):
        oc = p.open[k]
        rc, c = p.raw_close[k], p.close[k]
        with np.errstate(all="ignore"):
            gap = oc[1:] / rc[:-1]                                     # adjusted open over previous RAW close: only equals the true gap when no adjustment is applied between the sessions
            adj_gap = oc[1:] / c[:-1]
            raw_ret = rc[1:] / rc[:-1]
            adj_ret = c[1:] / c[:-1]
        ann = None
        for d in np.where(np.isfinite(adj_gap) & (adj_gap < 1 - GAP) & np.isfinite(raw_ret))[0] + 1:
            if abs(np.log(adj_ret[d - 1] / raw_ret[d - 1])) > 0.03:     # the adjusted series differs from the raw: an adjustment WAS applied
                continue
            if spl is not None and spl[k, max(0, d - 3): d + 4].any():
                continue
            R, err = nearest_ratio(1.0 / adj_gap[d - 1])
            after = c[d + 1: d + 21]
            persist = bool(len(after) >= 5 and np.isfinite(after).any() and 0.55 <= np.nanmedian(after) / c[d] <= 1.8) if np.isfinite(c[d]) else False
            sym = t[:-3] if t.endswith(".NS") else t
            if ann is None and with_announcements:
                ann = announcements(sym) or []
            date = dt.date.fromisoformat(p.dates[d])
            lo, hi = (date - dt.timedelta(days=45)).isoformat(), (date + dt.timedelta(days=5)).isoformat()
            near = [a for a in (ann or []) if lo <= (a.get("sort_date") or "")[:10] <= hi]
            txt = [((a.get("attchmntText") or "") + " " + (a.get("desc") or "")).lower() for a in near]
            split_hit = next((x for x in zip(near, txt) if any(w in x[1] for w in SPLIT_WORDS)), None)
            scheme_hit = next((x for x in zip(near, txt) if any(w in x[1] for w in SCHEME_WORDS)), None)
            if split_hit:
                cls, ev = "A_ANNOUNCED_SPLIT", {"date": split_hit[0]["sort_date"][:10], "text": (split_hit[0].get("attchmntText") or "")[:200]}
            elif err < np.log(1.06) and persist:
                cls, ev = "B_SPLIT_PRICE_ONLY", None
            elif scheme_hit:
                cls, ev = "C_DEMERGER_OR_SCHEME", {"date": scheme_hit[0]["sort_date"][:10], "text": (scheme_hit[0].get("attchmntText") or "")[:200]}
            else:
                cls, ev = "D_OTHER", None
            out.append({"ticker": t, "index": int(d), "date": p.dates[d], "open_over_prev_raw_close": float(adj_gap[d - 1]), "implied_ratio": float(1.0 / adj_gap[d - 1]), "nearest_customary_ratio": R, "ratio_error_pct": float(100 * (np.exp(err) - 1)), "persistent_level": persist, "class": cls, "evidence": ev})
    return out


if __name__ == "__main__":
    import os
    os.environ["TR_PRICE_BASIS"] = "off"                     # detection and verification run on the UNCORRECTED stored panel
    import collections
    from shadow_run import load_store
    from pit_rescore import load_panel
    which = sys.argv[1] if len(sys.argv) > 1 else "live"
    p = load_store(BASE / "history-max") if which == "live" else load_panel()
    spl = None
    if which == "live":
        from accuracy_audit import load_actions
        _, spl = load_actions(p)
    ev = detect(p, spl, with_announcements=(which == "live"))
    (BASE / "replay-v18" / "audit").mkdir(parents=True, exist_ok=True)
    (BASE / "replay-v18" / "audit" / f"split-events-{which}.json").write_text(json.dumps({"panel": which, "stocks": len(p.tickers), "sessions": len(p.dates), "events": ev}, indent=1))
    print(which, "events", len(ev), collections.Counter(e["class"] for e in ev))
    for e in ev[:40]:
        print(f"  {e['class'][:2]} {e['ticker']:14s} {e['date']} gap {e['open_over_prev_raw_close']:.3f} ratio {e['implied_ratio']:.2f}~{e['nearest_customary_ratio']} ({e['ratio_error_pct']:.1f}%) persist {e['persistent_level']}", (e['evidence'] or {}).get('date', ''), ((e['evidence'] or {}).get('text', '') or '')[:70])
