#!/usr/bin/env python3
"""Parses every stored as-filed result document (nse-results-docs, collected by nse_results_docs_sync.py) with backend/app/forecast/earnings.py, writes the parsed records (private-data/research/earnings/records.json.gz)
and the NUMERICAL-DATA COVERAGE report (earnings/coverage.json): how many listed filings have a document, how many parse, how many carry each figure, extraction-quality flags, publication-stamp quality, reconciliation of
quarter against year-to-date, consolidated against standalone. The report precedes any signal: a feature may only be studied where this table shows real numbers. Local files only."""
from __future__ import annotations

import collections
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import earnings as E                      # noqa: E402
from nse_results_docs_sync import DOCS, load_listing, pilot_rows, stamp   # noqa: E402

OUT = DOCS.parent / "earnings"


def build() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = load_listing()
    pilot = pilot_rows(rows)
    listing = {r["seqNumber"]: r for r in rows}
    recs = E.load_records(DOCS, listing)
    man = [json.loads(l) for l in (DOCS / "manifest.ndjson").read_text().splitlines() if l.strip()]
    status = {m["seq"]: m["status"] for m in man}
    (OUT / "records.json.gz").write_bytes(gzip.compress(json.dumps(recs).encode()))
    by_seq = {r["seq"]: r for r in recs}
    cov: dict = {"parser": E.PARSER_VERSION, "listing_rows": len(rows), "pilot_rows": len(pilot), "manifest_rows": len(man), "manifest_status": dict(collections.Counter(status.values())), "by_year_format": {}, "flags": collections.Counter(), "basis": collections.Counter()}
    for r in pilot:
        y, fmt = (stamp(r) or "????")[:4], r["format"]
        c = cov["by_year_format"].setdefault(f"{y}|{fmt}", collections.Counter())
        c["pilot_listed"] += 1
        st = status.get(r["seqNumber"])
        c[f"doc_{st or 'not_yet_fetched'}"] += 1
        rec = by_seq.get(r["seqNumber"])
        if rec is None:
            continue
        c["parsed"] += 1
        c["usable"] += int(E.usable(rec))
        for k in ("sales", "total_income", "net_profit", "pbt", "eps_basic"):
            c[f"has_{k}"] += int(rec["items"][k] is not None)
        c["has_sales_key"] += int(rec["sales_key"] is not None)
        c["has_ytd_net_profit"] += int(rec["ytd"].get("net_profit") is not None)
        c["has_comparative_yago"] += int(bool((rec.get("comp") or {}).get("yago")))
        c[f"quality_{rec['publish_quality']}"] += 1
        for f in rec["flags"]:
            cov["flags"][f] += 1
        cov["basis"][rec["basis"]] += 1
    by_sym: dict[tuple[str, str], dict[int, dict]] = collections.defaultdict(dict)
    for rec in recs:
        by_sym[(rec["symbol"], rec["basis"])][E.month_index(rec["period_end"])] = rec
    rc = collections.Counter()
    for (sym, basis), by in by_sym.items():
        for m, v in E.reconcile(by).items():
            rc[v] += 1
    cov["reconciliation_quarter_vs_ytd"] = dict(rc)
    cov["flags"] = dict(cov["flags"])
    cov["basis"] = dict(cov["basis"])
    cov["by_year_format"] = {k: dict(v) for k, v in sorted(cov["by_year_format"].items())}
    (OUT / "coverage.json").write_text(json.dumps(cov, indent=1))
    return cov


def main() -> None:
    cov = build()
    print(json.dumps({k: v for k, v in cov.items() if k != "by_year_format"}, indent=1))
    for k, v in cov["by_year_format"].items():
        print(k, {a: b for a, b in v.items() if a in ("pilot_listed", "doc_ok", "doc_no_link", "doc_absent", "doc_not_yet_fetched", "parsed", "usable", "has_sales_key", "has_net_profit", "has_ytd_net_profit")})


if __name__ == "__main__":
    main()
