#!/usr/bin/env python3
"""Renders docs/forecasting/IMPLEMENTATION_PLAN_RECONCILIATION.md and RESEARCH_TOURNAMENT_EVIDENCE.md from the live tree (file hashes are computed now) and model-registry.json."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
F = ROOT / "docs/forecasting"


def h(p):
    f = ROOT / p
    return f"`{p}` sha256:{hashlib.sha256(f.read_bytes()).hexdigest()[:12]}" if f.is_file() else f"`{p}` (absent)"


rows = [
 ("S0 Preserve/baseline", "backup, v1 parity, no data lost", "PRESERVE_VERIFIED", [h("docs/forecasting/00-current-state-audit.md")], "audit written; v1 untouched; the personal workspace has a verified 10 Nov backup; the dirty tree (323 paths) is preserved, nothing reset/cleaned/committed", "none", "n/a", "full backend suite 3,520/3,521 then the one failure repaired (see handoff); golden v1 differential test is inside the suite", "NOT_RUN as a separate gate"),
 ("S1 Coverage / 1-year mystery", "per-listing coverage; root cause; Yahoo access method", "PRESERVE_AND_EXTEND", [h("tools/personal/forecast_coverage.py"), "docs/forecasting/data-coverage.csv (git-ignored)"], "cause = PRICE_HISTORY_DAYS=380 (config.py:26 -> fetcher.py:152); 262 shared sessions; 248/301 counts not reproducible; owner directed a longer download on 19 Nov: bounded 16-symbol probe then 501-symbol backfill (serial, paced, no block signals): 1,400-7,750 bars per symbol back to 1996; Yahoo terms still restrict automation (owner's risk)", "none (no new request)", "n/a", "tool run; reviewed by security agent (provenance literals noted)", "PASS_WITH_RESIDUALS"),
 ("S2 As-of research store, TRI, identity", "additive versioned store, effective-dated membership, TRI", "PRESERVE_AND_EXTEND (partial)", [h("backend/app/forecast/longhist.py"), h("backend/app/forecast/panelfeat.py"), h("tools/personal/history_backfill.py")], "persistent history store built (history-max: 499 securities, raw OHLC + Adj Close + dividends/splits, manifest with sha256, resumable, separate from published generations; ^NSEI calendar from 2007-09); causal feature tensor proven by poisoning; STILL MISSING: historical membership/delistings (CURRENT_SURVIVOR_CONDITIONED), total-return index, corporate-action vintages", "reuses P01-independent loader; no change to published generations", "n/a", "test_panelfeat (causality, loader conventions)", "quant review (long-history): see independent-review"),
 ("S3 Hindcast engine", "pre-registered origins, mature labels, purge/embargo, ledgers", "IMPLEMENT_NEW (done)", [h("backend/app/forecast/hindcast.py"), h("backend/app/forecast/hindcast_run.py"), h("docs/forecasting/preregistration.json")], "implemented and run on the real panel; two independent reviews; repairs M1-M5 and security 1-11", "reuses forecast/targets.py (build_panel, breaks) and research.py (holm, t_pvalue)", "DEVELOPMENT_EXPOSED (holdout_exposure.json)", "36+ tests incl. leakage poison, maturity, ledger tamper, Monte-Carlo size", "PASS_WITH_RESIDUALS x2; re-review of the repaired tree NOT_RUN"),
 ("S4 Model tournament", "v1, Ridge, Elastic Net, one tree, conditional NN3 (+ amendment: StockMixer, DIVINE, Kronos, Chronos-2, TiRex-2, TimesFM)", "PRESERVE_AND_EXTEND", [h("docs/forecasting/model-registry.json"), h("backend/app/forecast/model_registry.py")], "on the long history: v1 recomputed as-of (parity 0.9998), baselines, Ridge, Elastic Net, boosted trees (scikit-learn), NN3 (numpy), one ensemble, negative controls; selection on 2019-22, frozen, locked test 2023-25 once: all learned models NOT_SUPPORTED vs v1 (RankIC ~0.04 but about half disappears without one liquidity feature = consistent with a survivorship or size-liquidity effect (a genuine illiquidity premium would look the same; untested); uplift over v1 not significant; signal fades in 2025). Pretrained/foundation candidates: registered with verified sources, NOT downloaded or run", "hindcast.py estimators", "n/a (no new outcome inspected)", "registry validator tests", "NOT_RUN for the registry"),
 ("S5 Long-only simulation, costs", "next-open fills, sourced fees, actual turnover, paired", "PRESERVE_AND_EXTEND", [h("backend/app/forecast/costs.py")], "line-item date-aware fee model; simulation (3 periods) with exit costs; no TRI/ETF comparison; no independent fee oracle beyond the quant reviewer's hand check", "supersedes research.py's flat 0.438%", "DEVELOPMENT_EXPOSED", "cost oracle tests, retained-name and cash tests", "quant review covered it"),
 ("S6 UI and shadow journal", "wire real artifacts; reveal; prospective journal", "PRESERVE_AND_EXTEND", [h("frontend/components/forecast/ForecastsClient.tsx"), h("backend/app/forecast/service.py"), h("backend/app/forecast/shadow.py")], "Forecasts page now shows: one-year hindcast aggregate, long-history study (locked test table + verdicts), current research ranking (percentiles only, RESEARCH_ONLY) and prospective-journal counts; reveal-outcome UI NOT_IMPLEMENTED; shadow journal ENABLED (tools/personal/shadow_run.py): first records are origin 2026-11-17, flagged by a ledger note as not strictly prospective", "existing Forecasts page and status API (no second service)", "n/a", "frontend gates (see handoff)", "security + UX-shape review (security agent); dedicated UX audit NOT_RUN"),
 ("S7 Adversarial closure", "independent quant/security/UX/test-adequacy", "PRESERVE_AND_EXTEND", [h("docs/forecasting/independent-review.md")], "quant and security agents run; architecture, UX-accessibility and test-adequacy auditors NOT_RUN; repaired tree not re-reviewed", "n/a", "n/a", "see handoff", "PARTIAL"),
 ("AI / news", "keep Groq/OpenRouter/Cloudflare read-only; no new grants", "PRESERVE_VERIFIED", ["no file changed"], "copilot reads only `horizons` from forecast status (security review); no provider call by this work; no new grant", "n/a", "n/a", "unchanged suite", "n/a"),
]
L = ["# Implementation plan reconciliation (19 Nov 2026)", "",
     "Three authorities: (i) the original S0–S7 mandate and addenda, (ii) the code and evidence actually in the tree (hashes computed when this file was generated), (iii) the research-led model amendment. The planner could not see the private checkout; the implementation column below is from this tree. Fields not meaningful for a row are `n/a`; anything unverified is `UNKNOWN` or `NOT_RUN`.", "",
     "| workstream | original clause | disposition | path + hash | actual state / evidence | reused / changed | holdout exposure | newly run tests | independent review |", "|---|---|---|---|---|---|---|---|---|"]
for r in rows:
    L.append("| " + " | ".join([r[0], r[1], r[2], "<br>".join(r[3]), r[4], r[5], r[6], r[7], r[8]]) + " |")
reg = json.loads((F / "model-registry.json").read_text())
L += ["", "## Models (full detail in `model-registry.json` and `RESEARCH_TOURNAMENT_EVIDENCE.md`)", "", "| model | tier | status | disposition | reason |", "|---|---|---|---|---|"]
disp = {"INSUFFICIENT_DATA": "PRESERVE_AND_EXTEND", "NOT_RUN": "UNKNOWN_REQUIRES_CODE_INSPECTION" , "DEFERRED_WITH_REASON": "DEFER_INSUFFICIENT_EVIDENCE", "REJECTED": "REJECT_WITH_RATIONALE", "SOURCE_VERIFIED": "IMPLEMENT_NEW (registry only)", "LICENSE_VERIFIED": "IMPLEMENT_NEW (registry only)", "RESEARCHED": "IMPLEMENT_NEW (registry only)"}
for e in reg["models"]:
    L.append(f"| {e['name']} | {e['tier']} | {e['status']} | {disp.get(e['status'], e['status'])} | {e['reason'][:230]} |")
L += ["", "## Required statements", "",
      "* **Holdout:** DEVELOPMENT_EXPOSED for the whole history; no confirmation exists (`holdout_exposure.json`). Current evidence is retrospective and exploratory only.",
      "* **v1:** no score, weight, chart or route was changed; v1 cannot be recomputed as-of, so the incumbent comparison is NOT_RUN.",
      "* **One path:** no second forecasting service or ledger; the hindcast ledgers are research artefacts in the private data directory, `forecast/log.py` remains the (disabled) forward journal, and there is one Forecasts page.",
      "* **Rights:** no new provider grant, no credential touched, no spending, no trading, no new automated Yahoo request.",
      "* **Synthetic vs real:** all earlier accepted P15–P18 tests were synthetic engineering tests; the only real-data financial evidence is the hindcast, which supports nothing.",
      "* **Pretrained models:** none was downloaded, loaded, smoke-tested or evaluated. They are SOURCE_VERIFIED / LICENSE_VERIFIED at most.", ""]
(F / "IMPLEMENTATION_PLAN_RECONCILIATION.md").write_text("\n".join(L), encoding="utf-8")

T = ["# Research tournament evidence (19 Nov 2026)", "",
     "Machine: " + json.dumps(reg["machine"]) + ". " + reg["rules"] + ".", "",
     "**No pretrained model has a Mac memory/latency observation, a paired date×stock sample or an OOS result, because none was downloaded or run.** Rows below show only what was verified from official pages on 18 Nov 2026.", "",
     "| model | official source | licence (verified?) | revision | pretraining / NSE overlap | status | why not further |", "|---|---|---|---|---|---|---|"]
for e in reg["models"]:
    T.append(f"| {e['name']} | {'<br>'.join(e['official_sources']) or '—'} | {e['licence']} ({'yes' if e['licence_verified'] else 'no'}) | {e['weight_revision']} | {e['pretraining']} / {e['nse_overlap_risk']} | {e['status']} | {e['reason'][:260]} |")
T += ["", "## Verified literature facts (listing pages read 18 Nov 2026)", "",
      "* arXiv 2611.12141 (9 Nov 2026, single author): preregistered, 160 blind cells for five frozen foundation models on NQ/ES intraday futures, none beat no-change (Hansen SPA p=1.000); price-level correlation and within-day RankIC looked like skill but were explained by trivial baselines. Not an NSE daily cross-sectional test.",
      "* arXiv 2606.27100 (25 Jun 2026): five liquid US equities; pretrained models won 8 of 10 task comparisons against scratch neural baselines but beat the random walk only for Chronos on AMZN and Moirai-2.0 on GOOG (one-sided Diebold–Mariano).",
      "* arXiv 2610.02866 (DIVINE, 2 Oct 2026): exists; no code or weights link on the listing; markets not named there.",
      "* IIMA Indian factor library: Oct 1993–Dec 2025, daily/monthly/yearly factors, CMIE-sourced, values may be revised retroactively, no stated terms beyond citation. Not downloaded; it cannot replace stock-level OHLCV, membership or TRI.",
      "* TimesFM: MLX backend documented for 3.0 only; 3.0 weights are non-commercial/non-production; 2.5 weights Apache-2.0.", ""]
(F / "RESEARCH_TOURNAMENT_EVIDENCE.md").write_text("\n".join(T), encoding="utf-8")
print("ok")
