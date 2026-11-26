#!/usr/bin/env python3
"""Appends the machine-written RESULTS section to docs/forecasting/final-plan/EARNINGS_PILOT.md once the earnings pipeline has finished: final coverage by year/format, the registered v11 verdict with its numbers (all
universes and variants), and the journal state of the earnings candidate. Numbers are copied, never interpreted; the evidence grade is stated. Idempotent per pipeline run (a second call for the same verdict hash adds nothing)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
RES = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
DOC = ROOT / "docs/forecasting/final-plan/EARNINGS_PILOT.md"


def f(x, nd=4):
    return "n/a" if x is None else f"{x:+.{nd}f}"


def main() -> None:
    cov = json.loads((RES / "earnings/coverage.json").read_text())
    v11 = json.loads((RES / "v11/v11-results.json").read_text())
    tag = f"<!-- earn-results {v11.get('prereg_sha256', '')[:12]} {cov.get('manifest_rows')} -->"
    text = DOC.read_text()
    if tag in text:
        return
    L = ["", tag, f"## 10. Results (auto-written {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())} by earn_summary.py; EXPLORATORY_HISTORICAL)", "",
         f"Documents: {cov['manifest_rows']} manifest rows ({cov['manifest_status']}), parser {cov['parser']}, flags {cov['flags']}, basis {cov['basis']}, quarter-vs-year-to-date reconciliation {cov['reconciliation_quarter_vs_ytd']}.", "",
         "| year|format | pilot filings | document ok | parsed | usable | sales key | net profit | YTD net profit | as-filed year-ago comparative |", "|---|---|---|---|---|---|---|---|---|"]
    for k, v in cov["by_year_format"].items():
        L.append(f"| {k} | {v.get('pilot_listed', 0)} | {v.get('doc_ok', 0)} | {v.get('parsed', 0)} | {v.get('usable', 0)} | {v.get('has_sales_key', 0)} | {v.get('has_net_profit', 0)} | {v.get('has_ytd_net_profit', 0)} | {v.get('has_comparative_yago', 0)} |")
    L += ["", f"**Registered verdict (primary): {v11['verdict']}** (pre-registration hash {v11.get('prereg_sha256')}).", ""]
    for name, var in v11["variants"].items():
        L.append(f"* variant `{name}`: verdict {var['decision']['verdict']}; records used {var['records_used']}; criteria {json.dumps(var['decision']['per_universe'])}")
    prim = v11["variants"]["primary"]["universes"]
    for u, r in prim.items():
        s = r.get("ens_F38E_minus_F30", {})
        L += ["", f"### {u}: {r.get('matched_origins')} matched origins ({r.get('first_matched_origin')} to {r.get('last_matched_origin')})"]
        if s.get("n", 0) >= 3:
            L.append(f"* ENSEMBLE(F38E) minus ENSEMBLE(F30): {f(s['mean_diff'])} RankIC, conservative p {s['stack']['p_max']:.4f}, size gate {s['gate']['status']}, share positive {s['share_positive']:.2f}, years positive {s['share_years_positive']:.2f}, futility upper bound {f(s['futility']['upper_one_sided'])}")
            L.append(f"* versus frozen v1 (matched): {f(r['ens_F38E_minus_V1']['mean_diff'])}; F30 ensemble versus v1: {f(r['ens_F30_minus_V1']['mean_diff'])}")
            L.append("* single-feature matched rank IC: " + ", ".join(f"{k} {f(v['mean_ic'])}" for k, v in r["single_feature_ic"].items()))
            L.append("* matched share of eligible names by year: " + ", ".join(f"{y} {100 * x:.0f}%" for y, x in r["coverage_by_year"].items() if x > 0))
            ex = r.get("executable")
            if ex:
                L.append(f"* executable top-20 (25 lakh, matched names, {ex['first']} to {ex['last']}): " + ", ".join(f"{k} {100 * v:.1f}%" for k, v in ex["annualised_net"].items()) + "; paired " + "; ".join(f"{k} {100 * v['annualised_diff']:+.1f} [{100 * v['ci95_annualised'][0]:+.1f}, {100 * v['ci95_annualised'][1]:+.1f}]" for k, v in ex["paired"].items()))
        else:
            L.append(f"* not evaluable: {s}")
    st = json.loads((RES / "earnings/pipeline-state.json").read_text()) if (RES / "earnings/pipeline-state.json").exists() else {}
    L += ["", f"Pipeline state: {json.dumps({k: v.get('status') for k, v in st.items()})}.", "", "No result above is a validated forecast. The Forecasts page shows the same verdicts in its context-study table."]
    DOC.write_text(text + "\n".join(L) + "\n")


if __name__ == "__main__":
    main()
