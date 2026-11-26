#!/usr/bin/env python3
"""Per-listing history coverage of the saved real scan export -> docs/forecasting/data-coverage.{csv,json}. Local files only, no network."""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.scans.sessions import phantom_dates      # noqa: E402

EXPORT = Path.home() / "Library/Application Support/TrendRadar/private-data/fresh-scan/export/stocks"
COLS = ["listing_id", "issuer_id", "isin_verified", "symbol", "historical_symbol_aliases", "sector_at_date_if_known", "source", "raw_first_session", "raw_last_session", "valid_first_session", "valid_last_session",
        "valid_sessions", "expected_sessions", "missing_session_count", "duplicate_count", "invalid_OHLCV_count", "valid_volume_days", "action_coverage", "adjustment_basis", "source_vintage", "ingested_at",
        "generation_id", "rights_state", "source_response_state", "potential_first_max_session", "potential_max_valid_sessions", "bottleneck_category", "notes", "universe_evidence_grade", "membership_source_vintage"]


def ok(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def main() -> None:
    files = sorted(EXPORT.glob("*.json"))
    if not files:
        raise SystemExit("no export files found")
    docs = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in files}
    charts = {t: ((d.get("chart") or {}) if isinstance(d, dict) else {}) for t, d in docs.items()}
    phantom = phantom_dates(c["candles"] for c in charts.values() if c.get("candles"))
    cal = sorted({r["time"] for c in charts.values() for r in (c.get("candles") or []) if r.get("time") not in phantom})
    # the shared calendar: sessions present for >= 90% of listings (same rule the forecast panel uses)
    counts = Counter(r["time"] for c in charts.values() for r in (c.get("candles") or []) if r.get("time") not in phantom)
    need = 0.9 * sum(1 for c in charts.values() if c.get("candles"))
    cal = sorted(d for d, n in counts.items() if n >= need)
    rows = []
    for t, c in charts.items():
        cand = c.get("candles") or []
        times = [r.get("time") for r in cand]
        dups = len(times) - len(set(times))
        valid = [r for r in cand if r.get("time") not in phantom and all(ok(r.get(k)) for k in ("open", "high", "low", "close")) and r["high"] >= r["low"]]
        invalid = len([r for r in cand if r.get("time") not in phantom]) - len(valid)
        vs = sorted(r["time"] for r in valid)
        volume_days = sum(1 for r in valid if isinstance(r.get("volume"), (int, float)) and r["volume"] > 0)
        have = set(vs)
        missing = sum(1 for d in cal if d not in have)
        first = vs[0] if vs else ""
        if not cand:
            cat, note = "SOURCE_HISTORY_ABSENT", "no bars in the saved export"
        elif first > cal[0] and (cal.index(first) if first in cal else 99) > 5:
            cat, note = "LISTING_TOO_NEW", f"first valid bar {first} is after the first shared session {cal[0]}; the app cap would also apply"
        elif invalid or missing > 5:
            cat, note = "DATA_CLEANER", f"{invalid} invalid and {missing} missing sessions"
        else:
            cat, note = "APP_LOOKBACK_CAP", "full history for the window; the window itself is capped by PRICE_HISTORY_DAYS=380 (backend/app/config.py:26) -> start = now - 390 calendar days (data/fetcher.py:152)"
        rows.append({"listing_id": "", "issuer_id": "", "isin_verified": "UNKNOWN", "symbol": t, "historical_symbol_aliases": "UNKNOWN", "sector_at_date_if_known": "UNKNOWN (current tags are not point in time)",
                     "source": "provider (Yahoo) history as saved in the 10 Nov 2026 scan export", "raw_first_session": min((x for x in times if x), default=""), "raw_last_session": max((x for x in times if x), default=""),
                     "valid_first_session": first, "valid_last_session": vs[-1] if vs else "", "valid_sessions": len(vs), "expected_sessions": len(cal), "missing_session_count": missing, "duplicate_count": dups,
                     "invalid_OHLCV_count": invalid, "valid_volume_days": volume_days, "action_coverage": "NOT_STORED (adjusted series only; no action table)", "adjustment_basis": "provider auto_adjust=True OHLC",
                     "source_vintage": "scan 2026-11-10", "ingested_at": "2026-11-10", "generation_id": "9f3336d7fb2d4b18b3305c2a82311df2", "rights_state": "OWNER_PERSONAL_LOCAL (saved-data grant); new automated Yahoo collection: SOURCE_TERMS_RESTRICT_AUTOMATION",
                     "source_response_state": "SAVED", "potential_first_max_session": "UNKNOWN (no probe: new automated Yahoo requests not made)", "potential_max_valid_sessions": "UNKNOWN", "bottleneck_category": cat, "notes": note,
                     "universe_evidence_grade": "CURRENT_SURVIVOR_CONDITIONED", "membership_source_vintage": "current configured list (504); no historical membership"})
    out = ROOT / "docs/forecasting"
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "data-coverage.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    cats = Counter(r["bottleneck_category"] for r in rows)
    sess = Counter(r["valid_sessions"] for r in rows)
    summary = {"schema": "TR_DATA_COVERAGE_V1", "listings_in_export": len(rows), "shared_calendar_sessions": len(cal), "first_session": cal[0], "last_session": cal[-1], "phantom_holiday_sessions_removed": len(phantom),
               "bottleneck_categories": dict(cats), "valid_sessions_histogram_top": sess.most_common(6), "min_valid_sessions": min(r["valid_sessions"] for r in rows), "max_valid_sessions": max(r["valid_sessions"] for r in rows),
               "root_cause": "PRICE_HISTORY_DAYS = 380 in backend/app/config.py:26; backend/app/data/fetcher.py:152 requests start = now - (380+10) calendar days with auto_adjust=True and no period='max'. ~390 calendar days is ~262 sessions. This is an application lookback cap, not a Yahoo limit.",
               "listing_universe": "current survivors only; historical membership, delistings and aliases are not available (universe_evidence_grade = CURRENT_SURVIVOR_CONDITIONED)", "rows": rows}
    (out / "data-coverage.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print({k: summary[k] for k in ("listings_in_export", "shared_calendar_sessions", "first_session", "last_session", "phantom_holiday_sessions_removed", "bottleneck_categories", "valid_sessions_histogram_top")})


if __name__ == "__main__":
    main()
