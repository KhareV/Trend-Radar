#!/usr/bin/env python3
"""Coverage of the as-filed results store by QUARTER and by ISSUER CLASS, measured against the securities of the configured universe BEFORE any current earnings output is enabled
(docs/forecasting/final-plan/EARNINGS_PILOT.md section 13). For every quarter end from the March 2025 quarter (the first integrated filing) to the latest whose filing window has opened, and for a bank / non-bank split:
issuers expected (in the store at the quarter end), listed by the exchange (any integrated-filing row), document fetched, parsed and usable (no critical flag), figures present (top line, net profit), the as-of publication
quality, year-on-year computable on the same basis (the year-ago quarter is in the store), and the reasons for every gap (no list row, row without a link, document absent/empty, unparsable). A successful fetch does not
certify usable figures: only 'usable with a top line and a net profit' counts. Output: private-data/research/earnings/integrated-coverage.json and a printed table. Local files only."""
from __future__ import annotations

import collections
import datetime as dt
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import earnings as EA                                   # noqa: E402
from app.forecast import integrated_filing as IF                          # noqa: E402
from nse_integrated_sync import DIR, RES, symbols_in_store                # noqa: E402

FIRST_QUARTER = dt.date(2025, 3, 31)
WINDOW_OPENS_DAYS = 10                  # the earliest filings arrive about ten days after a quarter end
DEADLINE_DAYS = {3: 60, 6: 45, 9: 45, 12: 45}            # SEBI: 45 days after the quarter (60 for the year-end quarter)


def quarter_ends(upto: dt.date) -> list[dt.date]:
    out, y = [], 2025
    while True:
        for m, d in ((3, 31), (6, 30), (9, 30), (12, 31)):
            q = dt.date(y, m, d)
            if q >= FIRST_QUARTER and q + dt.timedelta(days=WINDOW_OPENS_DAYS) <= upto:
                out.append(q)
        y += 1
        if dt.date(y, 1, 1) > upto:
            return out


def measure(today: dt.date, records: list[dict], lists: dict[str, list[dict]], manifest: dict[str, dict], universe: dict[str, str], banks: set[str], first_bar: dict[str, str]) -> dict:
    """pure: everything is passed in (tests use fixtures)."""
    rec_by = {}
    for r in records:
        rec_by.setdefault((r["symbol"], EA.month_index(r["period_end"])), []).append(r)
    out: dict = {"as_of": today.isoformat(), "universe": len(universe), "quarters": {}}
    for q in quarter_ends(today):
        qi = EA.month_index(q.strftime("%d-%b-%Y"))
        deadline = q + dt.timedelta(days=DEADLINE_DAYS[q.month])
        per = collections.Counter()
        gaps: dict[str, list[str]] = collections.defaultdict(list)
        for s in sorted(universe):
            klass = "bank" if s in banks else "non_bank"
            if first_bar.get(s, "9999") > q.isoformat():
                continue                                                   # not yet in the store at this quarter end
            per["expected"] += 1
            per[f"expected_{klass}"] += 1
            rows = [r for r in lists.get(s, []) if (IF._qe(r.get("qe_Date")) == q)]
            if not rows:
                gaps["no_list_row"].append(s)
                continue
            per["listed"] += 1
            adapted = [IF.to_listing_row(r) for r in rows]
            if not any(adapted):
                gaps["row_unreadable_or_no_link"].append(s)
                continue
            seqs = {a["seqNumber"] for a in adapted if a}
            st = [manifest.get(x, {}).get("status") for x in seqs]
            if not any(x == "ok" for x in st):
                gaps["document_" + ("absent_or_empty" if any(st) else "not_fetched")].append(s)
                continue
            per["fetched"] += 1
            rs = [r for r in rec_by.get((s, qi), []) if r["seq"] in seqs]
            if not rs:
                gaps["not_parsed"].append(s)
                continue
            good = [r for r in rs if EA.usable(r) and r["items"]["net_profit"] is not None and r["sales_key"] is not None]
            if not good:
                gaps["unusable_or_missing_figures"].append(s)
                continue
            per["usable"] += 1
            per[f"usable_{klass}"] += 1
            best = max(good, key=lambda r: (r["basis"] == "CONSOLIDATED", r["publish"] or ""))
            per[f"basis_{best['basis'].lower()}"] += 1
            per[f"stamp_{best['publish_quality']}"] += 1
            if any(len(rows) > 1 and (r.get("type_Sub") or "") != "Original" for r in rows):
                per["has_revision"] += 1
            ya = [r for r in rec_by.get((s, qi - 12), []) if r["basis"] == best["basis"] and r["sales_key"] == best["sales_key"] and EA.usable(r)]
            per["yoy_computable"] += int(bool(ya) or bool((best.get("comp") or {}).get("yago")))
            if best["publish"] and dt.datetime.strptime(best["publish"], "%Y-%m-%d %H:%M:%S").date() > deadline:
                per["filed_after_deadline"] += 1
        e = per["expected"] or 1
        out["quarters"][q.isoformat()] = {**{k: v for k, v in sorted(per.items())}, "usable_share_of_expected": round(per["usable"] / e, 4), "listed_share_of_expected": round(per["listed"] / e, 4), "deadline": deadline.isoformat(),
                                          "deadline_passed": deadline < today, "gap_counts": {k: len(v) for k, v in gaps.items()}, "gap_examples": {k: v[:6] for k, v in gaps.items()}}
    return out


def gate(cov: dict, today: dt.date) -> dict:
    """the registered rule for CURRENT earnings output (context cards and candidate records): the latest quarter whose filing deadline has passed has a usable share of expected issuers >= 0.85, and each of the four latest
    such quarters >= 0.80. The gate is data about the store, not a claim about forecasting value."""
    done = [(q, v) for q, v in sorted(cov["quarters"].items()) if v["deadline_passed"]]
    last4 = done[-4:]
    if len(last4) < 4:
        return {"open": False, "reason": "fewer than four completed quarters to measure"}
    ok_latest = last4[-1][1]["usable_share_of_expected"] >= 0.85
    ok_all = all(v["usable_share_of_expected"] >= 0.80 for _, v in last4)
    return {"open": bool(ok_latest and ok_all), "latest_completed_quarter": last4[-1][0], "usable_shares": {q: v["usable_share_of_expected"] for q, v in last4}, "rule": "latest >= 0.85 and each of the last four >= 0.80"}


def run(today: dt.date | None = None, out_file: Path | None = None) -> dict:
    """measure, apply the gate and write the coverage file; any failure writes a CLOSED gate with the reason (the gate can never stay open on a stale file)."""
    today = today or dt.date.today()
    out_file = out_file or RES / "earnings/integrated-coverage.json"
    try:
        cov = _measure_from_store(today)
        cov["gate"] = gate(cov, today)
    except Exception as e:                                                  # noqa: BLE001
        cov = {"as_of": today.isoformat(), "quarters": {}, "gate": {"open": False, "reason": f"coverage measurement failed: {type(e).__name__}: {e}"[:200]}}
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(cov, indent=1))
    return cov


def _measure_from_store(today: dt.date) -> dict:
    recs = json.loads(gzip.decompress((RES / "earnings/records.json.gz").read_bytes()))
    lists = {}
    for f in DIR.glob("*.json.gz"):
        try:
            lists[f.name[:-8]] = json.loads(gzip.decompress(f.read_bytes()))["data"]
        except (OSError, ValueError, KeyError, EOFError):
            pass
    man = {}
    for l in (RES / "nse-results-docs/manifest.ndjson").read_text().splitlines():
        if l.strip():
            m = json.loads(l)
            man[m["seq"]] = m
    syms = symbols_in_store()
    from app.data.universe import load_universe
    sector = {u.ticker[:-3] if u.ticker.endswith(".NS") else u.ticker: u.sector for u in load_universe()}
    banks = {r["symbol"] for r in recs if r.get("bank") in ("B", "A")}           # as identified by the parser (the older listing's flag or, from parser e2, the document's own template)
    first = {}
    for s in syms:
        try:
            first[s] = gzip.decompress((RES / "history-max" / f"{s}.NS.csv.gz").read_bytes()).split(b"\n", 2)[1][:10].decode()
        except (OSError, IndexError):
            first[s] = "0000"
    return measure(today, recs, lists, man, {s: sector.get(s, "Unknown") for s in syms}, banks, first)


def main() -> int:
    cov = run()
    print(f"{'quarter':12s} {'expected':>8s} {'listed':>7s} {'fetched':>8s} {'usable':>7s} {'usable%':>8s} {'yoy':>5s} {'bank usable/exp':>16s}  gaps")
    for q, v in cov["quarters"].items():
        print(f"{q:12s} {v['expected']:8d} {v.get('listed', 0):7d} {v.get('fetched', 0):8d} {v.get('usable', 0):7d} {100 * v['usable_share_of_expected']:7.1f}% {v.get('yoy_computable', 0):5d} {v.get('usable_bank', 0):>7d}/{v.get('expected_bank', 0):<8d} {v['gap_counts']}")
    print(json.dumps(cov["gate"]))
    return 0 if cov["gate"].get("open") is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
