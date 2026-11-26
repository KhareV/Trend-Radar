# 00 — Current-state audit (18 November 2026)

Labels: **REPORTED** = taken from earlier handoffs/docs; **REPRODUCED** = checked in this run against the actual tree or data.

## Repository (REPRODUCED)
* Branch `main`, HEAD `3978dbb` ("update for 19th October"); 323 paths dirty/untracked (`git status --porcelain=v1`). Nothing was committed, reset, cleaned, stashed or pushed. The P00–P21 work, the Groq copilot, the router and this forecasting work all live only in the dirty tree.
* The running app (`./trendradar start`, loopback) is unchanged by this run except that a new optional section reads an aggregate summary file (see below).

## Why only about a year of history (REPRODUCED)
* `backend/app/config.py:26` `PRICE_HISTORY_DAYS = 380`; `backend/app/data/fetcher.py:152` requests `start = utcnow - (380 + 10) days` with `auto_adjust=True`, bulk `yf.download(..., threads=YFINANCE_THREADS)`, **no `period="max"`**. 390 calendar days are about 262 trading sessions. This is an **application lookback cap (`APP_LOOKBACK_CAP`)**, not a Yahoo limit. Daily Yahoo history is not limited to one year; no new request was made to measure the real maximum (see `data-source-access-and-vintages.md`).
* Saved export (scan 2026-11-10, run `9f3336d7…`): 500 per-security files, 262 shared sessions 2025-10-16 → 2026-11-09, one phantom holiday session removed; 486 listings have all 262 sessions; 12 are too new; 1 has no bars (see `data-coverage.csv`, 487/12/1 by bottleneck category). The earlier reported counts "248 chart rows" and "301 universe-aligned sessions" were **not reproducible** from the current export; the only counts that reconcile are 262 per stock and 262 shared.

## Forecast code trace (REPRODUCED)
* Every horizon returns `NO_VALID_FORECAST` from `backend/app/forecast/service.py` (`sufficiency()` in `evaluation.py` compares aligned sessions to a per-horizon minimum). The P18 `backend/app/research/candidates/` code is an interface exercised with synthetic features; **no model was ever estimated on real data** before this run, and `RIDGE_RANK_EVENT` has no event history.
* `legacy_v1` needs 253 closes (`backend/app/scans/orchestrator.py:34`), so it **cannot be recomputed at any historical origin** with 262 sessions; the mandate's "frozen v1 at each historical date" comparison is therefore NOT_RUN.
* The earlier research family (`forecast/research.py`) already reported "nothing supported, nothing rejectable"; the new engine does not overwrite it.
* The forward prediction log (`forecast/log.py`) exists, is disabled, and refuses models without a valid forecast.

## Providers (REPRODUCED from the owner's CLI output, 18 Nov 2026, no keys shown)
Groq, Cloudflare Workers AI and OpenRouter (`nvidia/nemotron-3.5-super-vl:free`) each have a key, their own data grant and a successful read-only `data_status` test. NVIDIA Build is evaluation-only. None of these calls tests or supports return forecasting; no historical price rows were sent to any of them and this run made no provider call.

## Baseline tests (REPRODUCED)
See `FINAL_FORECASTING_HANDOFF.md` for the exact final runs; earlier counts (backend 3,485/3,485, frontend 32 of 33 gates) are REPORTED history, not evidence about the current tree.

## Phase reconciliation
No phase record was rewritten and no acceptance recorded. P21 remains AWAITING_OWNER_ACCEPTANCE (not signed by the assistant). This work is a scoped research workstream under the owner's personal-local scope; it changes no gate, tier or rights logic.
