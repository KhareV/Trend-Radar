#!/usr/bin/env python3
"""Match detected unadjusted price breaks (split_events.py) with the exchange's dated corporate-action records (nse_corpactions_sync.py): a break is VERIFIED when a split / sub-division / bonus record has an ex-date within +-3 calendar days of the break
and its ratio (split: old face value / new face value; bonus a:b -> (a+b)/b) is within 6% of the price-implied ratio. Scheme / demerger / capital-reduction records are recorded as such and NOT corrected. Output: audit/split-verified-<panel>.json."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
from long_run import BASE                                # noqa: E402

DIR = BASE / "news" / "nse-corporate-actions"
RE_SPLIT = re.compile(r"from\s*rs\.?\s*([\d.]+)\s*/?-?\s*to\s*rs\.?\s*([\d.]+)", re.I)
RE_BONUS = re.compile(r"bonus[^0-9]*(\d+)\s*:\s*(\d+)", re.I)


def parse_ratio(subject: str) -> tuple[str, float | None]:
    s = subject.lower()
    if "bonus" in s:
        m = RE_BONUS.search(subject)
        return "BONUS", (int(m.group(1)) + int(m.group(2))) / int(m.group(2)) if m else None
    if "split" in s or "sub-division" in s or "sub division" in s:
        m = RE_SPLIT.search(subject)
        return "SPLIT", float(m.group(1)) / float(m.group(2)) if m and float(m.group(2)) else None
    if any(w in s for w in ("demerger", "arrangement", "amalgamation", "merger", "capital reduction", "reduction of capital", "spin")):
        return "SCHEME", None
    return "OTHER", None


def records(sym: str) -> list[dict]:
    fn = DIR / f"{sym}.json.gz"
    if not fn.exists():
        return []
    return json.loads(gzip.decompress(fn.read_bytes()))


def verify(events: list[dict]) -> list[dict]:
    out = []
    for e in events:
        sym = e["ticker"][:-3] if e["ticker"].endswith(".NS") else e["ticker"]
        d0 = dt.date.fromisoformat(e["date"])
        rs = records(sym)
        match = None
        for r in rs:
            try:
                ex = dt.datetime.strptime(r.get("exDate") or "", "%d-%b-%Y").date()
            except ValueError:
                continue
            if abs((ex - d0).days) <= 3:
                kind, ratio = parse_ratio(r.get("subject") or "")
                if kind in ("SPLIT", "BONUS", "SCHEME"):
                    match = {"kind": kind, "ex_date": ex.isoformat(), "record_date": r.get("recDate"), "subject": r.get("subject"), "ratio": ratio, "isin": r.get("isin")}
                    break
        status = "NO_EXCHANGE_RECORD_FOUND" + (" (list holds only the latest records)" if len(rs) >= 20 else "") if match is None else match["kind"]
        verified = bool(match and match["kind"] in ("SPLIT", "BONUS") and match["ratio"] and abs(match["ratio"] / e["implied_ratio"] - 1) < 0.06)
        out.append({**e, "exchange_record": match, "verification": status, "verified_split_or_bonus": verified, "correction_ratio": match["ratio"] if verified else None})
    return out


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "live"
    ev = json.loads((BASE / "replay-v18" / "audit" / f"split-events-{which}.json").read_text())["events"]
    v = verify(ev)
    (BASE / "replay-v18" / "audit" / f"split-verified-{which}.json").write_text(json.dumps(v, indent=1))
    import collections
    print(collections.Counter(x["verification"] for x in v), "verified", sum(x["verified_split_or_bonus"] for x in v))
    for x in v:
        r = x["exchange_record"] or {}
        print(f"  {x['ticker']:13s} {x['date']} implied {x['implied_ratio']:.2f} | {x['verification'][:34]:34s} {r.get('ex_date','')} {r.get('subject','')[:70]} ratio {r.get('ratio')} -> {'VERIFIED' if x['verified_split_or_bonus'] else ''}")
