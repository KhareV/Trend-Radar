# Final forecasting handoff (19 November 2026)

Links: [reconciliation](IMPLEMENTATION_PLAN_RECONCILIATION.md) · [tournament evidence](RESEARCH_TOURNAMENT_EVIDENCE.md) · [long-history results](LONG_HISTORY_RESULTS.md) · [one-year hindcast](historical-results.md) · [holdout record](holdout_exposure.json) · [model registry](model-registry.json) · [independent review](independent-review.md)

> **Current status (25 Nov 2026): read §27 first.** It is the owner decision record: accuracy today, the four forecasting questions, CLOCKFIX_R1, next-study decisions, stock-page reconciliation, the Friday checklist and the recommendation. §1 below is the 19 Nov summary.

## 1. The answer, plainly
**A validated, highly accurate forecast engine does not exist, and this work does not produce one.** What exists is a complete, tested research-and-evidence engine plus an honest result: on 11+ years of real NSE history, learned ranking models show a small ranking signal that is **not clearly better than your existing technical score (frozen v1)**, is largely explained by a survivorship signature, and fades in 2025. Single-stock up/down probabilities are not valid. Frozen v1 remains the default. The engine is now collecting the only evidence that can settle the question: a tamper-evident prospective journal.

## 2. State of the repository
Branch `main`, HEAD `3978dbb`, 328 dirty or untracked paths (everything from P00–P21, the copilot, router and this work lives only in the working tree). Nothing was committed, pushed, reset, cleaned, stashed, deployed or traded; no paid service; no provider call by this work; no secret read or printed. The app runs locally (loopback) and was rebuilt and restarted at the end.

## 3. Why the app showed only a year, and what was done
`PRICE_HISTORY_DAYS = 380` (`backend/app/config.py:26`) → `data/fetcher.py:152` downloads the last 390 calendar days (~262 sessions), adjusted, with no `period="max"`: an application cap, not a Yahoo limit. You then directed a larger download (personal, local-only). Yahoo's terms still restrict automated collection without express permission; your direction is not Yahoo's permission, so that residual risk is yours (R-FC-02). Conduct: a seeded 16-symbol probe first (1,400–7,750 daily bars each), then a serial, paced (1 s), stop-on-block, resumable backfill of all 499 scored securities plus ^NSEI and ^CRSLDX into `private-data/research/history-max` (raw OHLC, Adj Close, volume, dividends and splits kept separately; manifest with sha256). 501 symbols, no failures, no rate-limit or block signal. Bars go back to 1996 for the oldest names; the session calendar (^NSEI) starts 2007-09-17; eligible stocks per origin grow from ~190 (2010) to ~450 (2025). Not obtained: total-return indices, historical index membership, delisted names, corporate-action vintages.

## 4. What was built (all local, all tested)
* `forecast/longhist.py`, `panelfeat.py`: loader (adjustment factor applied to raw OHLC; invalid bars NaN, never repaired) and a **causal** feature tensor (poison test: nothing after t changes any feature at ≤ t).
* `forecast/v1_asof.py`: the **unchanged** v1 signal functions recomputed as-of at past dates. Parity against the saved 10 Nov scan: correlation 0.9998 across 499 stocks, 88% within 0.5 points (differences = provider data revisions). v1's score, weights and UI were not touched.
* `forecast/longrun.py`, `tools/personal/long_run.py`: stage-locked study (a label that reaches the stage's end raises `StageLeak`; the locked stage refuses to run without a hashed frozen-choices file and refuses a second run). Estimators: ridge, elastic net, boosted trees (scikit-learn), a numpy 3-layer MLP, one rank-average ensemble, random and shuffled-label controls.
* `forecast/shadow.py`, `tools/personal/shadow_run.py`: hash-chained prospective journal (duplicates refused, outcomes scored only after maturity, last-session-only origin, partial bars refused, late writes graded `SHADOW_ENTRY_KNOWN`).
* `forecast/costs.py`: sourced Indian delivery cost line items, date-aware, actual executed deltas, exit costs.
* `forecast/model_registry.py` + `model-registry.json`: 27 candidates; statuses cannot claim a run without a measured Mac observation, a revision, and a results reference.
* Forecasts page: one-year hindcast aggregate, long-study table with verdicts and the survivorship caveats, a **research ranking** (percentiles only, RESEARCH_ONLY), prospective-journal counts. Server-side readers rebuild every payload from an allow-list.

## 5. Empirical results (pre-registered: `preregistration-long.json`, hash recorded in the frozen file)
Selection on 2019-01..2022 (one of six settings per family, by 20-session RankIC), choices frozen and hashed; **one** locked test on origins 2023-01-02..2025-09 (labels end before 2025-10-16); the already-seen last year reported separately.

| Locked test, 20 sessions (142 weekly origins, 34 independent blocks) | mean RankIC | p (conservative, one-sided) | uplift over frozen v1 |
|---|---|---|---|
| Ensemble | 0.042 | 0.012 | +0.015 (p 0.42) |
| Ridge / Elastic Net / Boosted trees / NN3 | 0.041 / 0.041 / 0.040 / 0.036 | 0.020 / 0.014 / 0.012 / 0.037 | +0.014 / +0.014 / +0.013 / +0.009 (p ≈ 0.4–0.6) |
| frozen v1 (as-of) | 0.027 | 0.161 | — |
| MOM63 / random control | −0.006 / −0.005 | 0.63 / 0.97 | — |

Pre-registered verdict (applied mechanically by `long_report.py`): **all five candidates NOT_SUPPORTED** (they fail the paired-uplift-over-v1 clause and the both-halves clause). Independent review and post-hoc looks (descriptive, change no verdict):
* **Survivorship signature:** the universe is today's survivors. Removing the single feature `log_traded_value` cuts the Ridge's RankIC from 0.041 (p 0.02) to 0.021 (p 0.15). The signal is positive in 2023–24 blocks and about zero or negative from late 2024 (2025 blocks −0.03 to +0.06).
* **Exposed year (2025-10-16 →, already seen, not confirmation):** v1 20-session RankIC 0.057 vs ensemble 0.038; no uplift.
* **Track B (own up/down probability):** boosted Brier skill vs the base rate −0.009 and calibration slope 0.10 on the locked period → **NO_VALID_FORECAST**; no probability is shown anywhere.
* **Portfolio simulations are not evidence.** Top-20 learned portfolios showed 160–178% over 31 periods against a net equal-weight reference of 76% — but that reference was cost-artifacted (87.6% without a flat per-scrip fee), random top-20 portfolios average 66% ± 18%, and the equal-weight *survivor* universe returned ~89% against ~26% for the ^NSEI price index over the same periods. Survivorship flatters every number; the UI shows none of them.
* 5- and 60-session horizons behave similarly (small positive RankIC for learned models, no significant uplift over v1).

## 5b. Extension: longer record, liquid universes, pretrained models, combinations (see EXTENSION_RESULTS.md)
You asked for everything to be tried, including ensembles and the pretrained models from the research prompts, on real data only. Done on this 16 GB MacBook Air M5 (isolated environments outside the repo; weights from the official Hugging Face repos; no synthetic data). Pre-registered first (`preregistration-long-v3.json`; amendments V3-D1..D4: Kronos context, Kronos single sample for compute, a repeated combination run after a loader defect omitted TimesFM, review repairs).
* **Part A, 13-year walk-forward 2012 → 2025-09 (716 weekly origins), frozen hyper-parameters.** The existing technical score (frozen v1, recomputed as-of) shows a positive ranking signal in this record (RankIC 0.042 over all survivors, p 0.003; 0.037 in the 250 most liquid; 0.028, not significant, in the 150 most liquid). The learned ensemble's pooled uplift over v1 is +0.018 (p 0.017, uncorrected) over all survivors, +0.014 (p 0.077) in the top-250, +0.009 (p 0.33) in the top-150; it roughly halves when the single liquidity feature is removed; after Holm correction (family 282) nothing is significant: all five learned models **NOT_SUPPORTED**. **But the pooled number is mostly not clean out-of-sample evidence:** by period the ensemble's gain over v1 is +0.016 / +0.025 / +0.016 (all survivors) in 2012-18 / 2019-22 (the window used to choose the settings, in-sample) / 2023-25, and +0.015 / +0.024 / **+0.001** in the top-250. After the settings were frozen the edge sits in the least-liquid names. The universe comparison is also era-confounded (the eligible pool grows from ~180 to ~470 names, and top-250 equals all names for much of the early sample).
* **Part B, four pretrained models zero-shot** (Chronos-2, TiRex-2, TimesFM 2.5, Kronos-small; one fixed configuration each; top-250 liquid stocks, every 20 sessions from 2019): RankIC in 2023-25 about 0.011 for the first three and −0.002 for Kronos-small (which is indistinguishable from zero, a single sampled path), against frozen v1 0.024 on that grid. With only 36 dates the 2023-25 test has very little power, so the fair statement is: **no pretrained model showed a detectable advantage over v1**; in the already-seen last year Chronos-2 read higher than v1 (0.082 vs 0.057, 13 origins). Measured on this Mac: Chronos-2 1.1 GB peak, 0.7 s per origin (GPU); TiRex-2 0.9 GB, 1.7 s; TimesFM 2.5 2.1 GB, 13 s (CPU); Kronos-small 0.6 GB, 39 s.
* **Part C, combinations** (rank averages and a ridge stack fitted on 2019-22 only): in the in-sample validation window several ensemble combinations read above v1 (that is where they were chosen; not evidence). In the post-selection 2023-25 test none showed a detectable advantage (36 dates), the best, ensemble + v1, tying v1.
* **Independent review of this extension:** PASS_WITH_RESIDUALS (no leakage; the pooled uplift overstated the clean evidence, the universe comparison was era-confounded, Kronos and "none beats v1" were over-worded, the Holm family omitted the first combination run: all corrected above and in EXTENSION_RESULTS.md). Residuals: Kronos used one sample per series and a reused seed; the liquidity ablation removes only one of several correlated liquidity proxies; clause (iv) (random null) is weak.
* **Honest bottom line:** there is a small ranking edge for the learned ensemble over v1 in the broad survivor-only universe that has not been shown to persist after the settings were frozen in the liquid names, depends on a size/liquidity effect that survivorship can mimic (a genuine illiquidity premium would look the same; untested), and does not survive multiple-testing correction. **No model reaches "highly accurate"; a rank correlation of about 0.05 is a small edge.** Frozen v1 stays the default; the ensemble stays RESEARCH_ONLY; the prospective journal is the only route to confirmation.

## 6. Hypotheses and models not run
Chronos-2, TiRex-2, TimesFM 2.5 and Kronos-small WERE run (section 5b). Still not run: Kronos-base/large, FinCast, Moirai, StockMixer, a DIVINE-style encoder, MASTER and graph models; they are registered with sources verified from official pages, nothing more. Reasons: no torch or third-party model code was installed; no confirmatory period remains for a retrospective checkpoint test; the one thing that could change the conclusion (historical membership/delisted names) is missing data, not a missing model. They can be added with their own pre-registration, counted in the multiple-testing family, and run only on the prospective journal or a fresh locked block.

## 7. Prospective journal (the only remaining test)
`./backend/.venv312/bin/python tools/personal/shadow_run.py emit --run <long-run dir>` after each completed session (needs fresh prices: `history_backfill.py --mode backfill --refresh`, a full re-fetch, ~1 hour); `score` when windows mature; `status` for counts. The first 18 records (origin 2026-11-17) are flagged by a ledger note as **not** strictly prospective (the entry close was already public when written). Strictly prospective records begin with the next emission. Evidence needs months: 20-session labels and dozens of origins.

## 8. Gates actually run on the final tree
* Backend full suite (19 Nov 2026, final tree incl. the extension study and its review repairs): **3,558 / 3,558 passed** (expected = executed, 0 missing, 0 duplicates, 0 failures, 0 errors, 0 skipped; every group exit 0; source unchanged during the run).
* Frontend gates: **33 / 33 gates exit 0, source unchanged** on the same tree: unit 226, lint, TypeScript, default and all-flags builds, browser suites (unified 60, personal 22, config 66, real-stack journeys 49, plus every per-feature suite); `git diff --check` clean. The app was then rebuilt (`./trendradar build`), restarted and `/api/v2/serving/forecast/status` verified live through port 3000: the `long_study.extension` block (long walk-forward, pretrained, combos, verdicts), research ranking (RESEARCH_ONLY) and journal are present; no buy, sell, price-target or probability field exists anywhere in the 348 keys. One earlier run of the P17 event-study fixture failed transiently and passed alone and in the final full run (treated as an intermittent flake, not a defect).
* Independent reviews (separately prompted, read-only): one-year hindcast quant and security (PASS_WITH_RESIDUALS ×2), long-history quant (PASS_WITH_RESIDUALS; no leakage found; three major findings repaired or disclosed). Architecture, UX-accessibility and test-adequacy auditors and a re-review of the repaired tree: **NOT_RUN**. Hosted CI: NOT_RUN.

## 9. What you can and cannot conclude
* You can conclude: the data, as-of machinery, evaluation discipline and journal are real and tested; v1 reproduces; learned models have not demonstrated an edge over v1 on survivor-only data.
* You cannot conclude: that any model is accurate, profitable or better than v1; that returns shown anywhere are achievable; that single-stock probabilities are reliable.
* To move forward: (1) historical index membership/delisted names (to remove survivorship), (2) a total-return benchmark, (3) months of prospective journal, (4) further candidates (StockMixer, DIVINE-style, MASTER, Kronos-base, FinCast, Moirai) each with its own pre-registration and counted in the Holm family. Chronos-2, TiRex-2, TimesFM 2.5 and Kronos-small have already been run zero-shot (EXTENSION_RESULTS.md): no detectable advantage over frozen v1.

## 10. Rollback / kill switch
Remove `private-data/research/hindcast-latest/*.json` or `shadow/forecast-current.json` (or unset `TR_LONG_SUMMARY`, `TR_FORECAST_CURRENT`, `TR_SHADOW_JOURNAL`, `TR_HINDCAST_SUMMARY`) and the extra Forecasts sections disappear; v1, history and ledgers are untouched. `./trendradar stop` stops the app.

## 11. Addendum, 19 Nov 2026 (evening): neural candidates, sector and delivery features, final combination
Full tables: `NEURAL_AND_FEATURE_RESULTS.md`; pre-registrations `preregistration-long-v4.json` (+V4-A1 long profile), `-v5`, `-v6`, `-v7`, amendments V56-D1. Holm family now 354.
* **Neural candidates (local re-implementations, no official code or weights; torch 2.15 on Apple MPS in an isolated venv):** StockMixer-style (and no-stock-mixing / no-liquidity ablations), MASTER-style, GRU, DIVINE_STYLE. Both profiles (24/8 and 120/40 epochs), 739 weekly origins 2012-08 to 2026-10, 3 seeds. Mean RankIC ALL: v1 0.042; MASTER 0.043 / 0.035; GRU 0.018-0.019; SM 0.017 / 0.022; SM_NOSTOCK 0.027 / 0.024; SM_NOLIQ 0.026 / 0.029; DIVINE_STYLE 0.024. **All NOT_SUPPORTED; none beats v1.**
* **Features:** sector-relative (F22), NSE delivery-percentage from the official MTO archive (F26), both (F30): ensemble RankIC ALL 0.058 -> 0.063 / 0.065 / 0.069 (PIT250 0.050 -> 0.053 / 0.054 / 0.059); best single learner ElasticNet F30 0.069 (uplift +0.014, p 0.002, Holm 0.57). **All NOT_SUPPORTED** (no Holm-significant uplift). A defect (`rank_norm_cols` zero-filling a feature for all stocks if any stock was missing it) was found because two learners gave bit-identical results; it was repaired, the first sector run was voided and both studies were rerun (amendment V56-D1). Sector labels are the current universe's (not point-in-time); delivery quantities are unadjusted.
* **Final combination (v7):** members ENSEMBLE + V1 (neural archs failed the pre-2019 inclusion rule). Pooled 2023-onward uplift over v1 +0.0085 (p 0.27) ALL, +0.003 (p 0.59) PIT250: **NOT_SUPPORTED**. The 18-feature ensemble was used (F30 had not been selected in advance); an F30 combination would be a post-hoc, exploratory look and was not run as a decision.
* **Conclusion:** the engine, features and evaluation are real and tested; the ranking signal is small (RankIC about 0.04-0.07 in survivor data), fades after 2023, and is survivorship-conditioned. **No model is validated as accurate or better than frozen v1; v1 stays the default.** The journal now also records V1 and COMBO_ENS_V1 (equal-weight rank average) prospectively; that, not more backtesting on 499 survivors, is the route to confirmation.
* Still NOT_RUN: Kronos-base, FinCast, Moirai, point-in-time membership/delisted names, total-return benchmark, hosted CI, re-review of the repaired tree, human validation.
* **Announcements / news (v8, `preregistration-long-v8.json` + amendments V8-A1..A3, Holm family 385):** the public NSE corporate-announcements feed (513,279 records, 499 securities, exact time stamps) was tagged by deterministic rules (no AI reads text). Event study, 7 groups x 1/5/20 sessions: every group's 20-session excess return (0.66-1.17%) is at or below the unconditional survivor drift (1.05%); best case RESULTS W20 p 0.0002 = Holm 0.072; **no group is a signal**. Negative-news risk flag: 11.1% of events fell >10% below the index in 20 sessions vs 10.2% base (ratio 1.09, 95% interval 0.95-1.22): **not supported, no flag offered**. Six announcement features (F36 = F30 + 6): ensemble RankIC ALL 0.0688 -> 0.0716, PIT250 0.0589 -> 0.0628 (uplift +0.003/+0.004, Holm 1.0): **NOT_SUPPORTED**. Risk R-FC-13. Journal emission of the new records still needs a fresh price refresh (NOT_RUN).

## 12. Addendum, 19 Nov 2026 (night): unified refresh lifecycle, risk-target study, risk shadow
Plan documents: `docs/forecasting/final-plan/` (A-H). Pre-registration `preregistration-long-v9.json` (Holm family 393).
* **Single refresh lifecycle (Stage 1, built, tested, run for real):** `./trendradar refresh --yes-contact-yahoo` now scans (as before) and then runs `tools/personal/refresh_all.py`: research history (only if behind; full paced re-fetch, 40-60 min), NSE delivery files (new days), NSE announcements (incremental: one market-wide request per <=3-day chunk from watermark - 3 days; append-only store with versions, corrections kept, atomic chunks, watermark advances only past stored chunks), prospective journal emit + score. Failure policy (tested, mutation-checked): failed scan stops everything; stale history blocks the journal; announcements/MTO never block anything. `private-data/research/sync-status.json` (`TR_SYNC_STATUS_V1`) feeds a `freshness` block and a freshness strip on the Forecasts page; an OK older than 10 days reads as stale; a missing or damaged file reads UNKNOWN. `--skip-research-sync` scans only. No scheduler, no login item, no AI provider.
* **Real run result:** scan published (latest bar 2026-11-19), history refreshed (501 files), MTO/announcements OK, journal OK. Announcement store: 514,924 records, 98.998% of panel symbols had an announcement in the last 90 days. Defects found and fixed on the way: fallback record key collided on time alone for legacy records without `seq_id` (void store set aside, rebuilt, regression test); my own dry run once recorded a false "prices OK" (corrected; standalone runs can no longer claim prices).
* **v9 risk-target study (retrospective, 773 weekly origins 2012-2026):** a fixed ridge on 12 trailing risk features forecasts next-20-session variance far better than EWMA (QLIKE 0.264 vs 0.346 ALL, 0.256 vs 0.328 PIT250; Holm ~0; better in every period and in 100% of years) and better than HAR (0.264 vs 0.290 ALL, Holm 0.009; PIT250 0.256 vs 0.280, Holm 0.112). **Verdict by the pre-registered rule: NOT_SUPPORTED** (PIT250 vs HAR misses Holm 0.05; downside semivariance not better than HAR). Strongest result of the programme but survivor-only and retrospective.
* **Risk shadow:** `backend/app/forecast/riskshadow.py` journals RIDGE_RISK, HAR, EWMA, NAIVE variance forecasts prospectively (`risk-predictions.ndjson`, hash-chained) and scores them at maturity (`risk-outcomes.ndjson`, QLIKE); first 4 records, origin 2026-11-19, PROSPECTIVE_SHADOW. The ranking now carries an EXPERIMENTAL `risk_pct`. Promotion needs the standard: >= 26 matured weekly prospective origins (about 7 months), conservative p < 0.05 after Holm, positive in both halves.
* **Journal state:** ranking journal 42 records (24 prospective, origin 2026-11-19; the 18 of 2026-11-17 stay flagged not prospective), 0 outcomes (earliest possible: 20 sessions after 2026-11-19). Keep running `./trendradar refresh --yes-contact-yahoo` about weekly.
* **Still NOT_RUN:** Stage 3 membership history (survivorship quantification), Kronos-base/FinCast/Moirai, total-return benchmark, hosted CI, re-review of the repaired tree, human validation, P21 owner signature.

## 13. Addendum, 20 Nov 2026: deep-research report, Code Writer prompt, first implementation items
* **Report:** `reports/Indian equity forecasting evidence.md` (notes in `research_notes/Indian equity forecasting evidence/`). Findings: the binding constraints are data (survivorship: about 32-33% of 2008/2013 NSE names are gone under today's symbols) and evaluation power (12.6 independent 20-session blocks per year, about 193 over 2012-2026; the earlier "about 3 per year" was wrong), not the model; realistic daily-data rank IC 0.04-0.07; ranking and risk are realistic targets, Track B probabilities and single-stock tail forecasts stay unavailable; the expected outcome for return ranking is `NO_VALIDATED_FORECAST`.
* **Self-contained Code Writer prompt:** `docs/forecasting/final-plan/TREND_RADAR_FINAL_AUTONOMOUS_CODE_WRITER_PROMPT.md` (work items 0-11, hard rules, persistence protocol, completion gates, tiers S0-S3 [RECOMMENDED thresholds awaiting ratification]).
* **Implemented:** `inference.py` (power/MDE arithmetic, Newey-West, EWC fixed-b, 8-block Ibragimov-Mueller, block bootstrap, Romano-Wolf; 9 tests, 4 survivors-turned-killed mutants; sizes in `INFERENCE_STACK_VERIFICATION.md`), `leakage_audit.py` (6 automated checks + 4 NOT_RUN data-gated; 5 tests, 4 mutants killed; run on the real panel: PASS), `breakeven.py` + measured dispersion (`NET_OF_COST_BREAKEVEN.md`).
* **v9 verification:** unit of inference and bias correction confirmed in the code; under the full stack the ridge-vs-HAR risk advantage has unadjusted p 0.014 (all stocks) / 0.039 (top 250) and is positive in 12 of 14 years: modest and not robust enough for the registered Holm family; decisive against EWMA. Verdict NOT_SUPPORTED unchanged.
* **Open owner decisions:** ADR-FC-01 terms route for NEW bulk collection (gates the point-in-time universe build), ratification of the acceptance thresholds, and the other items in report section 8. **Not started (gated or later):** point-in-time universe rebuild, re-scoring on it, risk study v10, signed event features (XBRL SUE etc.), Model Confidence Set / Mincer-Zarnowitz, deflated Sharpe (formula to verify).

## 14. Addendum, 20 Nov 2026 (owner amendments: panel/evaluator audit and news integration)
* **Reconciliation and amendments:** `docs/forecasting/final-plan/MANDATE_RECONCILIATION_20261120.md` (AMD-01..AMD-12): inference-size gate (the v9 risk differential is heavy-tailed and fails the size gate; COVID-2020 origins), futility on the upper bound, measured SD/effective-n and simulated power, conservative timestamp rules and timestamp-quality flags, session-aware source-derived freshness, withdrawal of the RankIC ceiling and permanent closures, acceptance standard v2, exact-H=20 evaluator policy (the variable-exit variant was never run on real data and is reverted), "survivorship-free" wording withheld until the audit.
* **Executable evaluator** (`execsim.py`): entry at next open, exact 20-session holds, pooled cash, integer shares, ADV cap, sourced costs, terminal-haircut grid; 11 mutation-checked tests incl. reconciliation with y_exec.
* **Historical traded-universe panel** (`bhavpanel.py`, `pit_build.py`, `pit_audit.py`, `pit_rescore.py`): built from the NSE daily archive (about 4,900 files, 2007-06 onward); audit and rescoring results are recorded in `PIT_PANEL_AUDIT.md` and `pit-results.json` when complete; the panel is NOT called survivorship-free.
* **News amendment:** source audit `NEWS_SOURCE_AUDIT_20261120.md`; scheduled-FOMC adapter and features (`newsfeat.py`, 4 tests, 2 mutants killed); v10 matched ablation on the risk target registered (hash `cc1b5e9a...`) and run: **NOT_SUPPORTED**. Results-filing-list tool for authentic results timestamps written (`nse_results_listing_sync.py`, not yet run at scale). GDELT blocked (HTTP 429, no workaround); RBI feeds hold only the latest 10 items; numeric earnings history, RBI history and exposure data are staged dependencies. Contextual display, exploratory history and prospective validation stay separate.
* **Final gate chain (20 Nov, frozen tree):** backend 3,659/3,659 passed, source unchanged. Frontend 32 of 33 in the full chain: live-journeys J11 showed one console 404 at widths 390 and 1440 (backend log shows an OperationalError in the same second); the gate passed when re-run alone. Recorded as an unresolved non-reproducible flake, cause unproven (it has failed once before). App rebuilt, restarted and live-checked (freshness OK for 2026-11-19, 30 ranking rows with `risk_pct`, no forbidden keys).
* **Status:** engineering complete: false (signed results features, ranking-learner artifacts and the J11 cause remain; the capital/cost sensitivity is DONE: `pit_sensitivity.py`, PIT_RESCORE_RESULTS.md addendum: ENSEMBLE does not beat v1 executably at any capital, cost, spacing or concentration tested (the IC advantage sits in the middle deciles, not the top 20); MOM12_1 is not distinguishable from v1). Predictive validation: none; confirmation AWAITING_INDEPENDENT_OUTCOMES.
* **Historical-panel results (exploratory):** `PIT_PANEL_AUDIT.md`, `PIT_RESCORE_RESULTS.md`. On the survivorship-reduced panel the frozen learned ensemble beats v1 in rank IC by +0.041 (ALL) / +0.033 (PIT250), size-gated stack p 0.0007 / 0.0065 (uncorrected, exploratory), but is not better than v1 in the executable ₹5 lakh long-only simulation (-2 to -5 points a year, intervals spanning zero); both beat random picks by 6-14 points. Capital/cost sensitivity is not run. Pending: results-listing collection (resumable, restarted), signed results features, ranking-learner artifacts, final gate chain.


## 15. Addendum, 20 Nov 2026 (owner instruction: signed earnings features; remaining artifacts, news reporting, J11)
* **Earnings pilot** (`final-plan/EARNINGS_PILOT.md`, AMD-13..19, ADR-FC-08, R-FC-15): as-filed quarterly results from the exchange's per-filing documents (XBRL 2018+, HTML summary pages 2012-2018); numerical coverage audited before any signal; parser `earnings.py` (quarter column only, stated units, ambiguity stays missing, consolidated preferred, same-basis same-definition year-on-year, as-filed comparatives, version handling, publication-session rule; 22 tests, mutation-checked); collector `nse_results_docs_sync.py` (11 tests incl. stop rules); eight features, the last an own-history PROXY (never called a surprise); candidate F38E registered in `preregistration-long-v11-earnings.json` (matched observations against the same price baseline; hash in the study file) BEFORE any earnings score was computed. **Result (21 Nov 2026, EXPLORATORY_HISTORICAL): collection complete (19,588 documents processed: 17,939 stored, 1,049 absent, 576 without link, 24 empty); the registered study is FUTILE in all three variants and both universes: ensemble with the eight earnings features minus the same price + sector + delivery ensemble = -0.0012 RankIC (ALL, p 0.72) and -0.0020 (PIT250, p 0.82); the apparent gain over v1 is the existing F30 gap, not an earnings effect; not promoted (EARNINGS_PILOT.md sections 10-11). Prospective `EARN_F38E_v1` records (five learners, origin 2026-11-19) are in the journal; none has matured.**
* **Saved model artifacts** for the ranking learners (`modelio.py`; `weights_sha256` / `member_weights_sha256` in every journal record; round-trip, tamper, path and length tests); `longrun.Study.scores(capture=...)` exposes the fitted learners.
* **Prospective candidate** `EARN_F38E_v1` (`earnshadow.py`, `featstudy.py`): own candidate version, parser version and visible-document hash in every record, own status block on the Forecasts page; earlier records cannot validate it.
* **Refresh lifecycle:** new step `earnings` (after announcements; skipped if they are stale; never blocks prices/history/journal); freshness SLA one session; `nse_results_incremental.py` (trigger = announcements with a results tag; the market-wide results query is empty).
* **UI:** Forecasts page: earnings-augmented percentile column (experimental), latest filed quarter per stock (context only), candidate journal block, context-studies table (announcements v8.1 re-run, scheduled-FOMC risk pilot v10, earnings v11) with verdicts and evidence grades and an explicit separation note; one new personal-stack browser test.
* **Announcement study re-run** under the corrected publication-time rule (`v8r`, `v8r-delay2`), reported beside the original numbers.
* **J11 live-journey flake: root cause found and fixed.** The anonymous console error "Failed to load resource: 404" is the browser's fallback request for `/favicon.ico` (the app only had `app/icon.svg`); Chrome issues it at a timing-dependent moment, so J11 failed in 5 of 48 and 2 of 48 repeated runs and passed in 60 of 60 after adding `frontend/app/favicon.ico`. The guard now records the failing resource URL of any console resource error and any failed non-API response. (The backend `OperationalError` that was logged in the same second as the first failure is not needed to explain the 404 and was not reproduced in the 120 repeated runs; its own cause is unproven and stays recorded as an open observation.)
* **Checks run on this tree (20 Nov):** backend full run 3,720 of 3,721 passed, source unchanged; the one failure was the claims-wording ratchet (my new Forecasts text added the identifier/label `predictions`), reviewed (counts of journal entries, not claims), label reworded to "journal entries", inventory regenerated, module re-run 75/75; the full run was not repeated after the one-file inventory regeneration. Frontend chain: 32 of 33 gates; the failing one was the personal unified gate, where my new browser test used a non-exact region locator (fixed) and the dashboard test at 768 px timed out waiting for a status line while the machine was saturated by the study jobs (load flake); the unified gate re-run alone passed (exit 0). App rebuilt, restarted, live-verified (`earnings_candidate` and `context_studies` present, freshness lists the new `earnings` step as UNKNOWN until its first sync). Announcement re-run: verdict NOT_SUPPORTED (ALL +0.0034 RankIC p 0.125, PIT250 +0.0041 p 0.095; +2-session delay +0.0026 p 0.286).
* **Status:** engineering complete: false until a clean full backend and frontend re-run on the final tree is recorded (the earnings pipeline itself finished: registered result FUTILE, context row and first `EARN_F38E_v1` journal records written); research: no candidate validated (the earnings candidate is FUTILE); confirmation AWAITING_INDEPENDENT_OUTCOMES.

## 16. Addendum, 21 Nov 2026 (owner instruction: autonomous forecasting research and local product delivery; deferred broad checks)
Single durable status record. Details and numbers: `final-plan/TOPSELECT_AND_DISTRIBUTION_RESULTS.md`, `final-plan/EARNINGS_PILOT.md` sections 10-12.
* **Code and data versions.** Tree = the dirty working tree on `3978dbb` (nothing committed). Journal code: `shadow.py` (candidate-aware `chain_key`, outcomes inherit grade and candidate, scoped NOTEs), `earnshadow.py` (abstains below 40 matched names), new `distshadow.py` (candidate `DIST_RISK_v1`). Service: `service.stock_forecast` / `research_universe` (+ `_policy_event`), routes `/api/v2/serving/forecast/stock/{ticker}` and `/forecast/universe`. Frontend: `components/forecast/StockForecastPanel.tsx`, Forecasts-page lookup, stock-page panel. Studies (private data): `v12` top-selection, `v13` return range, `v14` Fed content; preregistrations `preregistration-long-v12-topselect.json` (22ac8851...), `-v13-distribution.json` (261221d4...), `-v14-fed-content.json` (a735557b...), confirmation contract `preregistration-confirm-dist-v1.json` (26667e7d...). Parser/source: `policyevents.py`, `fed_events_sync.py`; collector fixes (`empty` status, supervisor script) and `refresh_all.py` fixes (index.json crash, earnings staleness).
* **Completed this session.** Full backend suite on the pre-session tree 3,722/3,722 (read from the saved result). Earnings: FUTILE (all variants); 2025-26 gap traced to the exchange listing endpoint (no quarter after 31-Dec-2024). Journal defects repaired and the five `EARN_F38E_v1` records excluded by an appended NOTE. Top-selection v12 INCONCLUSIVE (alignment excluded as cause; ensemble top-20 lacks extreme winners; momentum remains the comparator). Return range v13 INCONCLUSIVE (calibrated, +1.5-1.6% pinball over own history, no median skill; width criterion mis-specified, rule not changed). Fed policy pilot v14: exposure persistence NOT_SUPPORTED, drift UNDERPOWERED. Eligibility look-ahead audit clean.
* **Best baseline.** Ranking: frozen v1 stays the default (12-minus-1 momentum is the serious comparator). Range: the stock's own trailing 3-year quantiles. Candidate evidence: only development data; no candidate validated.
* **Last completed job (21 Nov 2026).** `./trendradar refresh --yes-contact-yahoo`: the scan published (latest bar 2026-11-20) but the lifecycle's prices step crashed on `export/stocks/index.json` (a ticker LIST read as a stock payload): fixed (regression test reproduces the exact error on the old code); `refresh_all.py` then ran history (re-fetched, about 50 minutes), delivery files, announcements and the journal, all OK; the earnings step now reports STALE (newest stored filing published 2025-04-16; the exchange listing returns no newer quarter) and the earnings candidate abstains. Nothing is running now.
* **Journal after this refresh.** Price journal 71 records / 48 prospective / 2 distinct prospective origins (2026-11-19, 2026-11-20) / 0 outcomes; risk journal origins 2026-11-19, 2026-11-20 (8 records); distribution journal `DIST_RISK_v1`: 4 records, origin 2026-11-20, all 489 eligible stocks forecast, written 2026-11-21T15:30Z, before the entry open of Monday 23 Nov 2026 09:15 IST (PROSPECTIVE_SHADOW); earnings candidate: 5 records (excluded), none new. Fresh-process reproduction of the 4 real distribution records from their hash-checked weights and the pinned data: all reproduced (max difference 5e-07, the six-significant-digit rounding).
* **Real-data verification through the normal user path (Chrome, live app, `./trendradar start --detach --frontend prod`).** Forecasts page lookup of RELIANCE: state AVAILABLE, origin 2026-11-20, 90% range -10.1% to +13.4%, 50% range -3.6% to +5.3% (own 3-year history: 90% -8.2% to +10.1%), rank 33 of 489, evidence verdicts INCONCLUSIVE / INCONCLUSIVE, prospective counts shown; the stock page `/stock/RELIANCE.NS` shows the same panel with identical values; the API returns the same origin and values; GROWW (a recent listing) shows the range and states that the own-history comparison lacks history; DUMMYVEDL1 reports NOT_IN_RESEARCH_UNIVERSE; an invalid symbol returns 422; no console or HTTP errors. The EXPIRED state is covered by unit tests and the stubbed browser test, not live (no live forecast is old enough). The older-forecast row shows "not yet matured" until about 18-21 Dec 2026.
* **Next executable commands.** `./trendradar start` (app); weekly after the 15:30 IST close and before the next 09:15 IST open: `./trendradar refresh --yes-contact-yahoo` (scan, then the research lifecycle; this is the ONLY recurring mechanism: no scheduler or login item was installed, by standing rule). Status: `backend/.venv312/bin/python tools/personal/shadow_run.py status`. Score matured outcomes: `shadow_run.py score` (also run by the refresh). Re-run of any study: `tools/personal/long_v12_topselect.py`, `long_v13_distribution.py`, `long_v14_fed.py` (about 25 / 1 / 1 minutes), then `context_report.py`.
* **Due sessions.** First strictly prospective origin: see the journal lines below (entry open on Monday 23 Nov 2026 09:15 IST). Its windows mature 20 sessions after the origin (the API estimates 2026-12-18; exchange holidays make it later). The registered confirmation endpoint is 26 matured weekly origins, decision not before 2027-06-14; superiority over history is UNDERPOWERED for years (about 260 weekly origins needed for a 1.3% detectable gain).
* **Missed-run policy.** The Mac sleeping or a skipped week simply produces no record for that week; nothing is ever backdated: a record written after its planned entry open is graded SHADOW_ENTRY_KNOWN and never counts. Refresh needs the app stopped and network access; if the scan fails nothing else runs (refresh_plan failure policy).
* **What would change the decision.** A prospective result under the registered contracts (range: calibration and non-inferiority at 26 matured origins; ranking: promotion standard G); a source enumerating the Integrated Filing iXBRL pages (reopens the earnings question for 2025-26); a content-bearing domestic or sector event source with exposure data (reopens the news question).
* **Deferred checks (broad suites).** Backend full suite: last run 3,722/3,722 on the tree BEFORE this session's edits; changed since: `shadow.py`, `earnshadow.py`, `distshadow.py` (new), `service.py`, `serving_routes.py`, `policyevents.py` (new), tools and tests. Frontend 33-gate chain: last 32/33 (unified gate passed alone); changed since: `StockForecastPanel.tsx` (new), `ForecastsClient.tsx`, `StockClient.tsx`, `v2legacy.ts`, `unified.spec.ts`. Targeted checks run on the changed code: journal/risk/earnings/distribution modules (35 tests), per-stock service and context (15), refresh lifecycle (17 incl. new regressions), policy events (6), collector (12), registry (11), typecheck, lint, and the new Playwright test at four widths. The broad suites were then run once on the frozen release candidate: **backend 3,760 of 3,760 passed** (0 failures, 0 errors, 0 skipped; four groups exit 0; source unchanged; run 21:10-21:40 IST 21 Nov 2026; before it the claims inventory was regenerated after reviewing 17 new identifier/label entries, module 75/75); the frontend 33-gate chain found one real defect on its first run (the Forecasts-page lookup made a failing request, `/forecast/universe` answering 404, in a workspace with no research ranking: console error caught by the unified gate); fixed (an absent ranking is a 200 with an empty list and a sentence on the page; regression assertions added; claims inventory regenerated after review of the one removed identifier), then the **chain was re-run in full: 33 of 33 gates exit 0, source unchanged** (unit 226; unified browser 68 passed, including the named-stock journey at four widths; run 22:08-22:37 IST) and the backend suite was re-run on the final tree: **3,760 of 3,760 passed** (0 failures, 0 errors, 0 skipped, source unchanged; run 22:38-23:06 IST). App rebuilt and restarted (``./trendradar start --detach --frontend prod``); the live Chrome journey was repeated on the final build: same origin and values, no console or HTTP errors.
* **Status.** Engineering: the integrated local research release is delivered and verified (suites above, real-data journey); NOT_RUN and open: independent model re-review of this session's changes, hosted CI, human usability validation, the P21 owner signature, the content-bearing domestic/sector news pilot, 2025-26 earnings (source blocked), up-move probability (UNAVAILABLE). Research: no candidate validated; confirmation AWAITING_INDEPENDENT_OUTCOMES; claims that passed: none; claims awaiting evidence: ranking (promotion standard), return range (contract above); UNAVAILABLE: up-move probability.

## 17. Addendum, 22 Nov 2026 (owner instruction: recurring refresh, Integrated Filing trace, restored earnings coverage)
* **Preserved.** The verified research release, the frozen return-range confirmation contract (`preregistration-confirm-dist-v1.json`, hash `26667e7d...`) and its stream: the distribution journal, the price and risk journals were not changed or re-written (a re-emit of the 20 Nov origin skipped 24 + 4 + 4 duplicates and wrote nothing to them).
* **Does the existing mechanism schedule the weekly recording? No.** The launcher states it never installs a background service or schedules; the backend's APScheduler is disabled by the launcher and is a scan-only scheduler of the older app; there were no TrendRadar launchd jobs or crontab entries; `./trendradar refresh` is one-shot and needs the app stopped. So one thin job was added around the existing command (nothing duplicated).
* **The job (installed, authorised by the owner on 22 Nov 2026).** User LaunchAgent `com.trendradar.weekly-refresh` (`~/Library/LaunchAgents/com.trendradar.weekly-refresh.plist`, loaded, `launchctl list` shows exactly one; `tools/personal/schedule_install.py install | status | next | uninstall`): every Friday 18:30 local time (the Mac is on Asia/Kolkata; the installer refuses another zone), `RunAtLoad` false, `caffeinate -i` around the run, absolute paths. **Next scheduled run: Friday 27 Nov 2026 18:30 IST.** It runs `tools/personal/scheduled_refresh.py`, which: decides in IST whether the weekly origin is still recordable (the Friday session is final from 16:00; the latest start is 06:30 IST on the Monday, because the refresh takes 70-90 minutes and the record must be written at least 45 minutes before the 09:15 entry open); takes a lock; stops the app if it is running; calls the existing `./trendradar refresh --yes-contact-yahoo`; restarts the app only if it was running; appends one line to `private-data/research/scheduled-refresh-log.ndjson` (decision, reason, times, steps, whether the origin was recorded inside the window).
* **If the Mac is asleep (the same decision function, run for each possible wake time; launchd runs a calendar job missed during sleep once, at wake):** awake at 18:30 -> RUN; wakes Fri 22:10, Sat, Sun, or Mon before 06:30 -> RUN (the entry open is still far enough ahead); wakes Mon 06:30 or later, including after the 09:15 open -> MISSED; wakes Mon evening or Tue-Thu -> MISSED (the weekly origin is the Friday session; no midweek origin is created). A MISSED line fetches nothing and writes nothing to any journal: that week's origin simply does not exist, and a record written after its planned entry would in any case be graded SHADOW_ENTRY_KNOWN and never count. I did not run `pmset` to wake the Mac (it needs administrator rights); `sudo pmset repeat wakeorpoweron F 18:25:00` would do so if wanted. Sleep is currently prevented by `caffeinate` processes started earlier this week; the job holds its own while running.
* **Verified.** 26 tests for the window, wake cases, run path, lock, log and installer; the job was started by launchd from `~/Downloads` with exit 0 (dry-run through a temporary job with the identical command line, then removed; macOS did not block the folder); the launcher works under launchd's minimal environment; a child detached with `start_new_session` survives the job's exit (tested, plus `AbandonProcessGroup`). Not run: a full real scheduled refresh (it would re-contact Yahoo for about 70-90 minutes); the first real one is Friday 27 Nov.
* **Integrated Filing traced end to end** (EARNINGS_PILOT.md section 13): legitimate discovery source (the exchange's own list, verified with the honest User-Agent), publication timestamp (three stamps agree), numerical values (XBRL and the HTML rendering agree after unit conversion), parser, features equal to a hand calculation, stock page context with age. **Coverage restored:** 499 lists, 7,093 rows, 3,695 documents; usable share of expected issuers 94.3-97.3% per quarter (latest 95.4%); year-on-year computable for 88-94%; gate for current earnings output OPEN; insurers and 19 year-end March-2025 filings stay missing; 5 securities have no rows. Defects found and fixed on the way: banks lost their top line (no bank flag in the list: parser e2, registered amendment), 578 revision rows had no broadcast stamp (published at their revision time), the weekly step now re-measures coverage (a failure closes the gate) and reports STALE when no new filing arrives.
* **Research result (v15).** Same candidate, frozen baseline: pooled FUTILE (+0.0002 ALL, -0.0018 PIT250; 769 matched origins); restored window (82 origins, 96% matched) ALL +0.0117 [+0.0069, +0.0213] UNDERPOWERED (detectable 0.0107 vs margin 0.010), PIT250 -0.0003 FUTILE; executable net difference negative. First prospective `EARN_F38E_v1` records written (origin 2026-11-20, 470 matched). The domestic/sector event pilot was NOT started: the earnings route was not blocked (RBI's archive page is dynamic, one request showed only the current-rates snapshot).
* **Counter fix.** The price journal's status counted the earnings candidate's records once they became prospective; it now counts price candidates only (regression test).
* **Checks.** Focused during the work (collector, adapter, coverage, scheduler, parser, journal and service modules; typecheck and lint). Release verification of the final tree: backend full suite **3,818 of 3,819 passed** (the one failure was the claims-wording ratchet flagging one more use of the word 'forecast' in the panel's earnings sentence, a time reference; reviewed, inventory regenerated, module 75/75; a clean full re-run was deliberately NOT repeated at the owner's instruction, so the 3,819-test record is 3,818 + the module re-run); frontend checks stage 5 of 5 gates (unit 226, lint, typecheck, both builds), unified browser gate 68 passed, the other 31 browser gates not re-run (their code did not change; last full chain 33/33 on 21 Nov). App rebuilt and restarted; live Chrome journey repeated: RELIANCE shows the restored 30-Sep-2026 filing with its age, page and API agree, no console or HTTP errors.

## 18. Addendum, 22 Nov 2026 (owner instruction: autonomous forecasting research and local product delivery, third mandate; timing audit, earnings-input labelling, revisions, path quality, range decomposition)
Engineering status and predictive status are kept apart. **Predictive: still no validated forecast; frozen v1 stays the default; the frozen return-range contract and its weekly stream are untouched.** Single status record; older sections are history.

**A. Timing policy against the exchange calendar (built, tested).** `backend/app/forecast/tradingcal.py` (holiday master `nse-holidays.json`, synced by `tools/personal/nse_calendar_sync.py`; the current year only, special weekend sessions are not listed and are a stated limit) drives `scheduled_refresh.py`: origin = last regular session of an ISO week (a holiday Friday moves it to Thursday); window = 16:00 IST finality to the latest start (next open - 45 min margin - 120 min run budget); several missed weeks after a long sleep are accounted one `ORIGIN_MISSED` per due origin, idempotently, never backdated; the issuance deadline is passed to the refresh (`TR_ISSUE_DEADLINE_UTC`) and enforced again at journal write (`DEADLINE_PASSED`). Five moments are kept apart in the record and the stock view: origin, data cutoff, candidate freeze, issuance, first executable entry (older records show "not stored" and the first two derived). The five `EARN_F38E_v1` rows of origin 2026-11-19, written after the entry close with zero earnings content, stay excluded; an informational (non-excluding) NOTE records, machine-readably, the 19 of 489 eligible stocks without earnings input of origin 2026-11-20 and why. Authorised job `com.trendradar.weekly-refresh`: loaded, **next natural run Fri 27 Nov 2026 18:30 IST, NOT YET OBSERVED** (the first natural run must be verified from `scheduled-refresh-log.ndjson` after it; nothing will run unattended unless the Mac is awake or wakes into the window, a missed entry stays a missed entry). Test/operational log isolation: autouse isolation in `backend/tests/conftest.py`; a fresh run of the log-touching modules left the real log and both journals byte-identical.

**B. Earnings input is labelled per stock (built, live-verified).** "Rows 489 of 489" counted only stocks with a model score, which exists for every eligible stock (earnings columns neutral-filled). Now: 470 of 489 with an as-filed feature (EARNINGS_USED); 19 without, each with a reason (8 quarter-versus-year-to-date reconciliation mismatch, 7 readable filing without a comparable top line (insurers: premium income), 3 no filing stored, 1 expired); the earnings-based percentile is shown only for the 470 (a dash with a screen-reader reason otherwise); the aggregate and per-stock panel say which stocks supplied earnings information; price-driven scores are labelled; scoring of the earnings candidate uses the matched names with the all-names figure beside it. Traced end to end for RELIANCE (used) and KAYNES (reconciliation mismatch) through display file, API and the real Chrome UI with no console or HTTP errors. A layout defect that this change introduced (hidden reason text escaping its scroll box at 390 px, page overflow) was caught by the unified browser gate and fixed (`relative` on the table wrapper), then the gate passed 68/68.

**C. Revisions (verified and one gap closed).** A real pair: ITI consolidated Mar-2026 original 2026-05-29 (net profit 3,751 mn, margin 0.598), revision 2026-06-02 23:10 (4,361 mn, margin 0.695): the as-of feature is the original on the 29th, missing on 1-2 June, the revision from 3 June (the first session whose open is after the revision, i.e. the original vintage is never replaced before the revision was public). 252 issuer-quarter-basis groups have more than one version; only 8 version pairs change a headline figure (median 9 days from original to revision, 90th percentile 108, longest 462). **Gap found**: the incremental path only polls issuers missing the latest quarter, so a later revision of an already complete issuer was undiscoverable. Built `nse_integrated_sync.revisit` (bounded: up to 40 issuers with a filing in the last 120 days plus a rotating sweep of 10 others per weekly run, least recently polled first; same pacing, honest User-Agent, stop on refusal), the earlier list kept as a dated vintage when the exchange's list changes, new rows counted in the manifest and the refresh output; regression tests. Issuer/quarter exclusions are explicit (insurers, reconciliation mismatches, expired features, delisted issuers without a stored filing). Regression guard for the RELIANCE value (ISIN INE002A01018, disseminated 2026-10-30 21:32:55 IST): quarterly revenue Rs 332,861 crore, never the year-to-date 644,711 or the segment line 362,268 (synthetic mirror test plus a real-document test that skips when the private cache is absent).

**D. Track A, path-quality tie-break inside momentum bands: v16, INCONCLUSIVE, not supported (set aside).** `preregistration-long-v16-path-quality.json`; PIT250 powered (MDE 0.28 pp): continuity minus momentum -0.18 pp; ALL +0.35 pp (MDE 1.19 pp) and below a plain volatility tie-break (-0.37 pp). Details and artefact caveats (the sector concentration diagnostic is uninformative): `final-plan/PATH_QUALITY_AND_INTERVAL_RESULTS.md`.

**E. Track B, interval-score decomposition of the return range: v17 (diagnostic), no verdict label, no v2 candidate.** The v13 models were re-derived and matched the saved aggregates to 2.6e-16; the gain over a stock's own history is broad (every volatility and liquidity tercile, in and out of results season, both halves, both universes, 12 of 14 years), the v13 width-criterion failure is an under-coverage artefact (the history baseline needs about +6% width to reach D_RISK's coverage), and the remaining miscalibration is a common market-return component (lower-tail misses in down years, upper-tail in up years) that no stock-level shrinkage can fix. No DIST_RISK_v2 registered.

**F. Domestic (RBI) event pilot: BLOCKED_BY_SOURCE for automated collection; NOT_RUN.** On 22 Nov 2026 one request to the RBI website's `robots.txt` with the project's honest User-Agent returned HTTP 418 "Unauthorised Access" (an access refusal); per the standing rule no further request, no other User-Agent, no workaround. Power diagnosis from the design alone (about six scheduled decisions a year; a minority change the rate; the Fed pilot with 32 events was NOT_SUPPORTED): a hit-rate test over n rate-change events needs a hit rate near 0.5 + 2.8 x 0.5 / sqrt(n) for 80% power at 2.5% (about 0.86 at n = 15), i.e. the pilot would be UNDERPOWERED for any plausible effect. An alternative the owner can choose: manually download the RBI policy statements / repo-rate history into a local folder, and the pilot is built from those files (no automated access).

**G. Historical replay with quantified news: PARTLY BUILT.** Done: the post-cutoff deletion/poisoning invariance check on the REAL store (`tools/personal/replay_invariance.py`: frozen v1 composite and all four range models identical when every price, volume and benchmark value after the origin is overwritten; mutation-checked: poisoning from the origin session itself makes it fail). NOT_RUN: the full consecutive-origin replay with as-of event/source/ingest timestamps, the six-arm identical-record comparison (price, +controls, +company facts, +sector/global content, combined, calendar-only control), abstention reporting, and the inspectable replay view in the stock history page. Items 5-6 (factor-residual momentum, buy/hold band, retrieval-based path neighbours, revision-delta pilot, architecture triage): NOT_RUN.

**Verification (three tiers).** Focused during work (collector, adapter, scheduler, calendar, journal, service, parser modules; typecheck and lint). Proportionate release check of the changed shipped code: backend affected-area slice **471 passed** (claims ratchet included), earlier combined module run 166 passed; frontend typecheck and lint clean, unified browser gate **68/68**, app rebuilt and restarted, live trace verified. **Deferred, NOT re-run on this tree:** the full backend suite (last full record 3,818/3,819 plus module re-run on 21-22 Nov), the other 31 frontend gates (code unchanged), hosted CI, independent review, human validation. P21 signature not recorded.
**Next best action:** let the Friday 27 Nov run happen and verify it; after 26 matured weekly origins (about the end of May 2027) read the first confirmation of the range candidate; decide the RBI-by-hand option.

## 19. Addendum, 22 Nov 2026 (later; owner instruction: cached filings replay, one dated stock on the website, aggregate across eligible dates, domestic pilot separately)
Predictive status unchanged: **no validated forecast; frozen v1 default; the weekly confirmation stream and the v15 verdict untouched.** Details: `docs/forecasting/final-plan/REPLAY_EARNINGS_AND_DOMESTIC_RESULTS.md`.
* **Replay (v18, registered then run; INCONCLUSIVE).** A separate registered numeric-return pair (ridge on price/sector/delivery columns with and without the eight as-filed earnings features, plus availability-only and shuffled-content controls) on identical stock-origin pairs, 407 weekly origins 2019-2026. All eligible: +0.064% squared-error reduction [+0.011, +0.114], conservative p 0.041, rank IC +0.0066 (margin 0.100% not reached; content-specific against both controls; sits in the less liquid names and 2022-24); liquid 250: +0.016%, flat; restored 2025-26 window about zero. Predictions are stored before scoring (hash-chained manifest verified by the scorer). Not integrated into any default or journal.
* **Website.** The stock page (Forecasts-page lookup and `/stock/<ticker>`) shows the aggregate on every stock and the dated example on INFY.NS (origin 2026-01-05, the registered rule applied exactly after an independent review found the first run, INTELLECT.NS, had dropped its 120-day clause; INTELLECT is kept as a disclosed superseded record): cutoff, the usable filing with units and the year-ago base, the excluded later release, predicted log returns with ranks, the realised -4.02% with its cross-sectional rank, the price-only range under its own name. API: `replay` block of `/api/v2/serving/forecast/stock/{ticker}` (env `TR_REPLAY_SUMMARY`, `TR_REPLAY_EXAMPLE`, allow-listed reader). Regenerate: `backend/.venv312/bin/python tools/personal/replay_earnings.py all` (about one minute).
* **Invariance.** `replay_earnings_invariance.py` on the real store: post-cutoff filings, revisions and prices poisoned -> features of 499 stocks and predictions of all models identical; an eligible change is detected; a post-cutoff revision does not replace the original vintage.
* **Domestic pilot.** The two PIB documents were fetched once each and parsed (9 Apr 2025 18:14 IST -25 bp to 6.00%; 6 Jun 2025 16:48 IST -50 bp to 5.50%; stance not stated, kept missing). RBI host untouched. Two events cannot test anything: NOT_TESTABLE_WITH_THE_AVAILABLE_SOURCES; exposure tags are static, not dated.
* **Checks.** Focused during the work. Release check of the changed shipped code: backend replay/PIB/service/claims modules and the affected-area slice, the affected-area backend modules 220/221 first run (the one failure was the claims-wording ratchet flagging the word 'predicted' in the replay panel and its types; reviewed as qualified model-output labelling under the 'historical replay, not a forecast' label, inventory regenerated, module 75/75), the unified browser gate 68/68 (the named-stock spec at four widths with axe and overflow checks), frontend typecheck and lint clean, app rebuilt and restarted; the weekly journals and the scheduler log are byte-identical to before this work, live Chrome journey on real data at 1280 and 390 px with no console or HTTP errors. Deferred, NOT re-run: the full backend suite and the 31 other frontend gates (last full runs 21-22 Nov), hosted CI, independent review, human validation. First natural scheduled run is still pending (Fri 27 Nov 2026 18:30 IST).
* **Not done.** F30/F38E ensemble ranks of the example (not stored by v15, not reproduced); a news-conditioned interval or distribution (no registered pair); fixed-rule replays for announcements and the Fed (both NOT_SUPPORTED in earlier studies); items 5-6 (factor-residual momentum, buy/hold band, path neighbours, revision-delta); expectation-based surprise.

## 20. Addendum, 22 Nov 2026 (completion pass: residual momentum, revision-delta, band, triage; frozen-candidate release checks)
Details: `docs/forecasting/final-plan/RESIDUAL_MOMENTUM_AND_QUEUE.md`. **v19 residual momentum registered then run: FUTILE in both universes** (residual minus raw momentum -0.22 pp ALL, -0.11 pp PIT250; upper bounds below the +0.25 pp margin; the momentum sleeve's market beta equals the universe's). Revision-delta pilot closed as too thin (8 changed pairs, two unit-scale corrections). Buy/hold band NOT_RUN (needs a registered execution-policy version; queue position 1). Path neighbours, new architectures and extra data sources: NOT_RUN with reasons. Unregistered, not a candidate: volatility-adjusted momentum beat raw momentum in net execution in both universes, now seen twice on exposed prices; only a registered prospective candidate can settle it.

**Release verification of the frozen candidate (22 Nov 2026, source snapshot of the tree after the v19 work).** Backend full suite: 3,866 collected, 3,866 executed, 3,865 passed, 1 failed (`test_hindcast.py::test_ranking_reader_keeps_percentiles_only_and_strips_extras`: a stale key-set assertion; my earlier per-stock earnings labelling added an `earn_status` key to the ranking rows; the test was updated, module re-run green; not a product defect), 0 errors, 0 skipped, source unchanged, three isolated groups. Frontend chain: 33 of 33 gates exit 0, source unchanged. After the suite, tests only were added or changed (no product code): the stale key set, a raw-timestamp (non-circular) availability test with a 16:00-after-close probe (a first version let a mutant that moves the close to 17:00 survive; strengthened and the mutant is now killed), a scorer refusal on a tampered manifest chain, and a pin of the dated example against the registered selection rule; affected modules re-run: 79 passed (earnings, hindcast, replay view); the earlier affected-area slices (claims 75/75, service, scheduler, integrated filing) were green. The production build was rebuilt (`./trendradar build --ui unified`: the gate chain leaves its own build variants) and the app restarted: healthy, frontend prod; live Chrome journey on real data at 1280 and 390 px: INFY.NS replay example (origin 2026-01-05, excluded release published 2026-01-14 20:38 IST, realised -4.02%, price-only range under its own name) with no console or HTTP errors; the weekly journals and scheduler log are byte-identical to before this work. Independent review of the replay (quantitative auditor, read-only): PASS_WITH_RESIDUALS, residuals in REPLAY_EARNINGS_AND_DOMESTIC_RESULTS.md section 6. NOT_RUN: hosted CI, a second independent review of the later changes, human validation, P21 signature; first natural scheduled run still pending (Fri 27 Nov 2026 18:30 IST). Cosmetic known issue: the example's rupee amounts show without thousands separators (for example 44490.00 crore).

## 21. Addendum, 22 Nov 2026 (later; owner instruction: how close were the predicted percentage returns, then the next experiment)
Details: `docs/forecasting/final-plan/ACCURACY_AND_NEXT_EXPERIMENTS.md`. Predictive status unchanged: no validated forecast; earnings INCONCLUSIVE; weekly stream intact.
* **Measured typical miss** (407 dates, simple 20-session % return, actual stock returns): model without earnings 8.46 pp (liquid 250: 8.11), with earnings 8.46 (8.11), zero 8.48 (8.13), historical average 8.47 (8.11); biases -0.86/-0.86/-1.88/-0.89 pp. Earnings did not beat either simple baseline by the meaningful 0.10 pp margin (best 0.02 pp). 27% of the squared error is the shared date move (knowing it would cut the miss to 7.24 pp); 73% stock-specific.
* **Website**: accuracy block + per-model typical miss on the stock page next to the INFY example; API/browser agree (20 values, two widths); rupee formatting fixed (Indian grouping). Focused checks only (typecheck, lint, the named-stock mock spec at four widths, a live Chrome comparison). Broad suites deferred: the last full runs (backend 3,866, frontend 33 gates) cover the tree before this change; changed since: `ReplayPanel.tsx`, `lib/v2legacy.ts`, the mock spec, `tools/personal/replay_earnings.py`.
* **v21 market-plus-stock: FUTILE** (market-state forecast out-of-sample R-squared about 1%; no MAE gain; the historical median is a negligibly better centre). **v22 RBI policy shocks (published workbook, 112 events): NOT_SUPPORTED** as an ex-post measurement; limits: ex-post factors, dates only, static exposure.
* **Queue** (unchanged order for the execution-cost track): buy/hold band first; volatility-adjusted momentum stays a comparator (no prospective candidate registered: its evidence is development-only, seen three times on exposed prices); path neighbours; the scheduler's first natural run (Fri 27 Nov 2026 18:30 IST) is to be read from `scheduled-refresh-log.ndjson`, not before.

## 22. Addendum, 22 Nov 2026 (later; owner instruction: audit of the 407-date accuracy comparison)
Details: `docs/forecasting/final-plan/ACCURACY_AUDIT.md`. **Result: the headline accuracy numbers reproduce exactly; a verified price-basis defect in five securities of the 499-name store was found and corrected; typical misses and paired gains moved by at most 0.003 pp, but the registered earnings-replay verdict moved from INCONCLUSIVE to FUTILE (effect 0.064% -> 0.055% against a 0.10% margin; futility bound 0.105-0.108% -> 0.096-0.098%, stable over 12 seeds). The earnings candidate stays experimental; weekly journals untouched.**
* **Defect**: the provider (Yahoo) adjusted CDSL 2:1 (2017-07-03), CGCL 4:1, GPIL 5:1, MOTILALOFS 4:1 (2024-01-01) and TRENT 3:2 (2026-01-01) one session early (stored bar = exchange bar / ratio; verified from the exchange's own bhavcopy), manufacturing 33-80% one-day falls; TRENT's -33% was below the 35% break threshold and never excluded. Live store only; the PIT panel has none of these names and its breaks are exchange-consistent.
* **Repair**: `app/forecast/pricebasis.py` sidecar (`history-max/price-basis-corrections.json`, default on, `TR_PRICE_BASIS=off` reproduces the original; double-correction guard; mutation-checked tests). The first scheduled refresh (Fri 27 Nov 2026 18:30 IST) will use corrected inputs for these five securities; frozen journal records (including TRENT's at origins 2026-11-17/19/20, built on the uncorrected series) are left as they are.
* **Rebuilt**: replay v18b (stock page now shows it, with a data-audit block); v21 and v22 re-run (unchanged verdicts FUTILE / NOT_SUPPORTED). Affected, NOT rebuilt: the v11/v15 earnings-ensemble studies (same store; verdicts FUTILE).
* **Next experiment** (input screen passed): structured insider purchases/sales and promoter pledges from the exchange's `corporates-pit` list; next action: register, then collect the full history for the 499 securities and re-check coverage and power before any fit. Nothing was collected beyond 22 targeted corporate-action lists, 15 probe/sample requests and one RBI-shock workbook.
* **Checks** (focused only): backend 347 affected tests + the new price-basis tests (5 passed, mutation-checked), typecheck and lint, the named-stock mock spec at four widths, live Chrome comparison (26 values, two widths). Deferred: the full backend suite and the other frontend gates (last full runs 3,866 / 33 gates predate the sidecar, the loader hook, the replay panel changes and the launcher env change).

## 23. Addendum, 23 Nov 2026 (owner instruction: bound check, price-data versions, promoter-purchase hypothesis)
Details: `docs/forecasting/final-plan/ACCURACY_AUDIT.md` section 7 and `docs/forecasting/final-plan/PROMOTER_PURCHASES_V23.md`. Predictive status unchanged: nothing validated; v18b, the original replay and the frozen journals preserved (byte-identical).
* **Bound corrected.** The audit's loose sentence (change <= sum(w d)) was wrong when a row's current contribution is nonzero: the exact per-row change is [-(d + c), +(d - c)] (hand example: +3.0 / 0.0 / actual +2.0: c = +1, d = 3, a true actual of -5 changes it by -4). Tested by hand example and brute force (`app/forecast/auditbounds.py`); table labels fixed; no number changed.
* **Price-data versions recorded** in `shadow/price-data-versions.json` (outside the hash chains): 88 records, all on the uncorrected provider series (37 reproduce their data hash from it; 51 no longer reproducible because the provider re-adjusted history later); new records state `price_basis` themselves; TRENT's recorded frozen-v1 score 52.82 (2026-11-20) vs 70.66 on the corrected series (2026-11-19: 47.20 / 66.91; 2026-11-17: 44.94 / 64.89); shown on TRENT's stock page.
* **v23 promoter open-market purchases: registered, inventoried, UNDERPOWERED, stopped before any fit.** 605 independent issuer-episodes (182 issuers, 224 calendar weeks, 86% sharing a week, 49% in 2019-20); the registered placebo-outcome power gate failed (5.7% power at a 2 pp shift for the primary condition; smallest detectable shift about 4 pp at 80% power); no event outcome was read; sales and pledges untouched.
* **Checks** (focused): auditbounds, pricebasis, replay-view and service tests (see below), typecheck/lint, the mock spec, live check of the TRENT note. Deferred: the full backend suite and frontend gates (last full runs predate the loader sidecar, the pricebasis/auditbounds modules and the panel changes).

## 24. Addendum, 23 Nov 2026 (later; owner instruction: offline reproducibility of an issued forecast after the provider revises history)
Predictive status unchanged. Frozen confirmation contract, the Friday scheduler and the 88 original records (with their documented hash-reproducibility status in `shadow/price-data-versions.json`) are untouched; the live journal files are byte-identical.
* **What the generation store already retained (inspected first).** Model artifacts (content-addressed `.bin` per learner/horizon, sha256 in the record) and the distribution weights. NOT retained: the input data behind `data_sha256` (a hash of adjusted closes only), the filing versions, delivery arrays, sector labels, universe/eligibility, corporate-action inputs, feature configuration, code, or the displayed values per origin (the 'current' file is overwritten). A hash did not resolve to data.
* **Built.** `app/forecast/inputstore.py` (write-once content-addressed blobs; per-security-per-year price chunks, per-year delivery chunks, per-month filing versions, provider dividend/split columns, price-basis sidecar, eligibility mask, universe, feature constants, frozen choices, registration hashes, every forecast-package source file, library versions, and a manifest that lists every blob) and, in `tools/personal/shadow_run.py`: the weekly emit body as `emit_all(...)` (journal, inputs, clock as parameters), `snapshot_origin`, `reproduce` and the options `--journal/--asof/--no-snapshot`; each NEW record states `input_manifest_sha256` (or the retention failure, which never blocks issuance); the displayed values of every origin are kept in `journal/displays/`. The refactored emit was checked equal to the pre-refactor code on the real inputs (29 price/earnings, 4 risk, 4 distribution records and the display file identical).
* **Proof through the normal path (disposable journal, real data): `backend/.venv312/bin/python tools/personal/prove_reproducibility.py`** (about ten minutes; report in `/private/tmp/trendradar-repro-proof/proof-report.json`): two weekly origins issued from a working copy of the provider history; the copy then changed (60 securities re-adjusted with a new dividend, five last bars revised, one security deleted, the correction sidecar removed); a re-issue from the changed copy differs in all 29 records (so the revision matters); in fresh processes forbidden (audit hook) from reading the working copy and the live research store, `shadow_run.py reproduce` rebuilt each origin from the retained snapshot: input hash equals the manifest and every record, eligibility identical (485 and 489), all 37 records per origin identical field for field (including every model-artifact hash), displayed values identical (485 and 489 rows) and identical through `service.stock_forecast` for five stocks; a corrupted blob and a missing blob each made the reproduction fail; the guard refuses reads.
* **Storage.** First origin 66.4 MB stored (124.9 MB raw; about 20,000 small files, `du` about 124 MB because of block overhead); each later weekly origin about 4.5 MB stored (1,503 new blobs, 29,208 reused; `du` a little more); displays about 0.23 MB per origin: about 0.25 GB a year. The first Friday run on the live journal also writes the first snapshot (about 66 MB, about 25 s).
* **Unresolved dependencies.** (1) Retraining reproduction needs the same library versions (now pinned and compared in the manifest; a different environment is reported, not hidden); the model artifacts themselves are retained and hash-verified. (2) Code is retained by content and hashed; reproduction runs the CURRENT code and reports whether its hash equals the issuance hash (re-running the exact old code is not automated). (3) Origins issued before this change (the 88 records) have no snapshot and keep their documented status. (4) The live-journal path with snapshots first runs on Friday 27 Nov 2026: proven on a disposable journal and equivalent to the old emit, but not yet exercised on the live journal; a retention failure is stated in the records and never blocks the recording. (5) The earnings candidate's coverage gate state is captured in the manifest; the gate file itself is a live input.
* **Audit statement corrected.** 'About a fifth of rows' was the SHARE OF THE POSSIBLE UPWARD CHANGE (18.7%), not a row share; the actual minimum from the sorted weighted contributions is 5,146 of 159,191 rows (3.2%) for the gain over the historical average (`tools/personal/audit_min_rows.py`); details in ACCURACY_AUDIT.md section 2. **v23 stays closed as underpowered; no real event outcome was read.**
* **Checks** (focused): `test_inputstore.py` (7, dedupe and hash-check mutants killed), shadow/earnshadow/distshadow/riskshadow/issuance/scheduler/refresh/pricebasis/auditbounds modules 106 passed. Deferred: full backend suite and frontend gates (the frontend was not changed in this step).

## 25. Canonical queue and addendum, 22 Nov 2026 (standing execution mandate: `docs/forecasting/STANDING_EXECUTION_MANDATE.md`; this section is the ONE queue)
State at checkpoint (22 Nov 2026 ~16:55 IST): app healthy (prod), disk 87 GB free, tree dirty (nothing committed/pushed), scheduler `com.trendradar.weekly-refresh` loaded, 0 runs (never fired), last journal origin 2026-11-20, 88 original records and the frozen confirmation contract (`preregistration-confirm-dist-v1.json`) untouched (live journal hashes unchanged: scheduled-refresh-log 8131b6891db6, predictions 0281d52ec54d, distribution 9c690e3ec1da).
| # | item | state | next action / trigger | completion test | evidence |
|---|---|---|---|---|---|
| 1 | Natural scheduled run | WAITING_FOR_DATE: Fri 27 Nov 2026 18:30 IST (window closes Mon 30 Nov 06:30 IST) | after it: `backend/.venv312/bin/python tools/personal/schedule_install.py status`; `tail -3 "$HOME/Library/Application Support/TrendRadar/private-data/research/scheduled-refresh-log.ndjson"`; `sync-status.json` journal step note must read `input snapshot retained <sha>`; then `backend/.venv312/bin/python tools/personal/shadow_run.py reproduce --journal <research>/shadow --origin 2026-11-27 --workdir /private/tmp/trendradar-live-repro --forbid <research>/history-max` and compare with `shadow/displays/forecast-2026-11-27.json` | wrapper+child exit 0, one origin 2026-11-27 with 37 records, no duplicates, reproduce `all_pass`, app healthy. A missed or failed run is recorded as it occurred; never backdated | `scheduled-refresh-log.ndjson`, `inputs/manifests.ndjson` |
| 2 | Snapshot-failure and release integrity | DONE (this session) | none | see below | `tools/personal/prove_snapshot_failure.py`, `backend/app/forecast/replaystatus.py` |
| 3 | Execution-cost experiment (buy/hold band) | DONE: registered, run once, INCONCLUSIVE in all four families | EXEC_BAND_v2 only if a new registration is justified (see results doc) | n/a | `docs/forecasting/final-plan/EXEC_BAND_V1_RESULTS.md`, `preregistration-exec-band-v1.json` |
| 4 | Next prediction study | DONE for this cycle: v24 India VIX as an input of the named-stock return range, registered, power-gated, run once: FUTILE (gain +0.003% ALL / -0.000% PIT250 against a 0.50% margin; placebo MDE 0.06-0.07%). Bulk-deal screen done and REJECTED for now (see below); no further screening candidate is ready | reopen only on a trigger below | a registration or a rejection with reopen triggers | `docs/forecasting/final-plan/INDIA_VIX_RANGE_V24.md`, `preregistration-long-v24-india-vix-range.json` |
| 5 | Website release | DONE 22 Nov 2026: snapshot digest c6c78816a1f46f9fe060f0ce4642efab69b2c76d8a405fbb65939e0d0fb6ee3b (826 files under backend/app, backend/tests, frontend/{app,components,lib,tests}, tools) passed backend 3,898/3,898 (4 groups exit 0, source unchanged) and frontend 33/33 gates (unit, lint, typecheck, both builds, personal, unified 68 passed, v2 suites, private snapshot; source unchanged); prod UI rebuilt with `./trendradar build --ui unified`, app restarted and inspected live: covered stock AVAILABLE (replay status PREDATES_RETENTION: the 3 live origins predate retention), unknown stock NOT_IN_RESEARCH_UNIVERSE, malformed ticker 422, matured replay (INFY 2026-01-05) and aggregate present, pages 200 | next snapshot only when the next material product change lands (the first Friday run will show RETAINED_VERIFIED for origin 2026-11-27) | gates on the delivered snapshot | `$TMPDIR` gate outputs listed in the session; digest above |
| 6 | DIST_RISK_v1 confirmation | WAITING_FOR_DATE: 26 counted weekly origins, earliest decision 14 Jun 2027 (the contract governs) | keep the weekly stream; no change | contract decision on unseen origins | `preregistration-confirm-dist-v1.json` |
| 7 | Closed by evidence | v21 FUTILE, v22 unsupported ex post, v23 UNDERPOWERED (real event outcomes unread), v18b earnings FUTILE, accuracy audit closed | reopen only on new source evidence | n/a | sections 21-23 |
| 8 | Prospective volatility-adjusted momentum candidate (RESIDUAL_MOMENTUM_AND_QUEUE.md section 5 item 2) | CLOSED_BY_EVIDENCE 22 Nov 2026: never registered before; NOT_EVALUABLE prospectively under its development metric; NOT added to the weekly job | reopen only on a trigger in the item 8 note below | n/a | `tools/personal/momva_power.py` -> `private-data/research/momva/power.json`; note below |
| 9 | D2 at cutoff: issuer reporting calendar known before issue (owner handoff of 22 Nov 2026) | DONE 22-23 Nov 2026, RETIRE (Stage A PASS, Stage B FAIL on B4; Stage C not run). The calendar flag reconstructed from filings that had arrived by the cutoff separates under-covered stocks: D_RISK central-50% coverage 46.2% flagged vs 50.4% unflagged (ALL; gap -4.15 pp [-5.21, -3.03]; PIT250 -4.24 pp), robust to half, stratum, issuer, volatility and calendar quarter, zero under permuted flags, 0 of 271,200 flags changed by deleting or moving post-cutoff filings; but a market-lag plus already-filed flag separates at least as well on the origins where it can (-7.5 pp), so issuer-specific timing adds nothing measured. Nothing fitted, nothing journaled | reopen only on a trigger in the record (an independent sample for a filed / not-yet-filed reporting-status adjustment, or an owner request for a no-claim comparator) | registered criteria A1-A6 and B1-B5 (B4 failed) | `docs/forecasting/final-plan/D2_CALENDAR_AT_CUTOFF.md`, `preregistration-d2-calendar-at-cutoff-v1.json` (445e60eb…), `tools/personal/d2_calendar.py`, `backend/app/forecast/reportcal.py`, `private-data/research/d2cal/` |
Material sources and what they support: ACCURACY_AUDIT.md (corrected comparison, 5,146/159,191 minimum rows), PROMOTER_PURCHASES_V23.md (underpowered), section 24 (offline reproduction), RESIDUAL_MOMENTUM_AND_QUEUE.md (band proposed; now run), `preregistration-confirm-dist-v1.json` (frozen counting/cutoff/rollback), NET_OF_COST_BREAKEVEN.md and cost-model.md (costs), STANDING_EXECUTION_MANDATE.md (authority and loop).
**Item 2 result (snapshot failure through the normal path).** Section 24 proved the success path and tamper controls only; an actual retention failure had not been tested. Induced on a disposable journal with real data (`backend/.venv312/bin/python tools/personal/prove_snapshot_failure.py`, about 90 s, PROVED): with the journal's `inputs` path blocked, `shadow_run.py emit` exited 0, wrote the 29 price records (and the risk/range/earnings records) and the display file, every record states `input_manifest_sha256: null` and `input_snapshot: FAILED: NotADirectoryError ...`, the emit result and the refresh step note say `INPUT SNAPSHOT NOT RETAINED (NotADirectoryError)` (step status stays OK because the forecast was issued; the freshness strip shows the note), and the stock API/page report `replay_status SNAPSHOT_FAILED`. With retention working, a fresh process resolves the origin to `RETAINED_VERIFIED` (manifest and all 30,711 listed blobs present), one removed blob gives `RETAINED_INCOMPLETE`, a restored blob gives `RETAINED_VERIFIED` again. New: `replaystatus.py` (RETAINED_VERIFIED / RETAINED_INCOMPLETE / SNAPSHOT_FAILED / PREDATES_RETENTION / NO_RECORD; read-only), `as_of.replay_status` and the journal `replay_status_by_origin` counts in the API, a "Rebuild from kept inputs" row on the stock page, tests (`test_replaystatus.py` 4, step-note and stock-service tests, browser mock assertion added, not yet run). **Contract handling:** `preregistration-confirm-dist-v1.json` is silent about input retention; it counts a record by timing and exclusion only (`counts_as_prospective` reads the grade and NOTE scopes, never `input_snapshot`), so a record whose snapshot failed still counts, keeps its PROSPECTIVE_SHADOW grade and is flagged not replayable. This is recorded as an ambiguity, not changed: a failed snapshot does not alter the counting rule, and no confirmatory rule was touched. If the owner wants failed-retention origins excluded, that is a decision to take BEFORE the first confirmatory counting, via an appended NOTE.
**Item 3 result.** See `EXEC_BAND_V1_RESULTS.md`: turnover -45 to -86%, costs saved 3.7-5.0 pp of NAV a year, V1 net +3.6 (ALL) and +4.0 (PIT250) pp a year with the Bonferroni lower bound below zero and 11-15% idle cash (criterion 4 fails); momentum net +0.2 / +1.2 pp (gross forgone 3.7-3.9 pp). INCONCLUSIVE everywhere; nothing integrated.

**Item 4 result (v24) and screening record.** `docs/forecasting/final-plan/INDIA_VIX_RANGE_V24.md`: the exchange's India VIX (a dated market expectation, 4,054 sessions collected, 68 paced requests; endpoint cap of 70 rows handled by paging) added as one ridge feature of the range model: gain +0.003% (ALL) and -0.000% (PIT250) of mean pinball, conservative p 0.46/0.51, upper 95% bound +0.04%, never above the best of eight shifted-VIX placebos; FUTILE with a gate-verified minimum detectable gain of 0.06-0.07% against a 0.50% margin. Other options screened on inventory/timing/power and NOT run: sector lead-lag (static current sector labels, and sector features were already NOT_SUPPORTED in v7: information overlap); index-review inclusion/exclusion events (about two dated review dates a year, so about 30 independent weeks in 14 years: underpowered by the v23 logic); quarterly shareholding-pattern changes (filed in clusters at deadlines, filing lag about three weeks: few independent dates, mechanism weak at 20 sessions); FII/DII flow series (market-level, same limit as VIX); more price-only variants (excluded by the mandate). Reopen triggers: stock-level option implied volatilities with history (none located), a dated exposure/edge dataset for a transmission model, or a measured-event source with at least several thousand independent issuer-weeks.

**Checkpoint, 22 Nov 2026 ~18:50 IST (session close).** Queue state: 1 waiting for Fri 27 Nov 2026 18:30 IST (collector configured, launchd job loaded, 0 runs, window closes Mon 30 Nov 06:30 IST; a missed run is recorded as MISSED and never backdated); 6 waiting (14 Jun 2027); 2, 3, 4 (this cycle), 5 done. Pending checks: none for this snapshot; NOT_RUN: the full gates for any change made after digest c6c78816…, hosted CI. New files this cycle (all uncommitted): `backend/app/forecast/{inputstore,replaystatus,auditbounds}.py`, `execsim.simulate_roll`, tools `prove_reproducibility`, `prove_snapshot_failure`, `band_inventory`, `long_exec_band`, `nse_vix_sync`, `long_v24_vix`, registrations `preregistration-exec-band-v1.json` (fcf752e7…) and `preregistration-long-v24-india-vix-range.json` (825444ea…). Next ready screening candidate: NSE bulk/block-deal disclosures (probe first). Next runnable commands: after Friday, `backend/.venv312/bin/python tools/personal/schedule_install.py status` and the reproduce command in row 1.

**Bulk-deal screen (22 Nov 2026, REJECTED for now; nothing stored, no outcome read).** The exchange's `bulk-block-short-deals` history (honest UA, no cookies, 3.2 s apart; capped at 70 rows per request, so windows were split down to single days: 134 requests for 1 Sep-20 Nov 2026) returned 3,840 bulk-deal rows over 12 weeks in 429 symbols, of which only 127 rows (3.3%, 34 symbols) fall in the 499-name universe the website forecasts: about 190 in-universe issuer-weeks a year (about 170 with a buy leg). Fields are date, symbol, client name, side, quantity and weighted price, with no broadcast time to the minute (end-of-day publication) and no client category. The probe rows already show equal-quantity, equal-price buy and sell legs between two named parties on one day (negotiated transfers, no net buying), and the share of such matched crosses was not measured because the rows are not informative enough to justify a 14-year pull. Rejected because: the in-universe breadth after removing matched crosses is unknown and probably a fraction of the 190, the signed institutional content cannot be separated without client categories, and the history depth of the endpoint is unverified. Reopen when: a sample shows at least about 600 in-universe net-buy episodes in distinct weeks after removing matched crosses (the v23 power logic: a detectable shift of about 4 pp needs this breadth or more), or client categories become available.

**Item 8 note: prospective volatility-adjusted momentum (reconciliation of section 25 with RESIDUAL_MOMENTUM_AND_QUEUE.md section 5 item 2; added 22 Nov 2026).** Search of the registrations, registries, journals, code and handoff found NO registration, closure or blocker: section 20 says "no prospective candidate registered", the earlier queue omitted it from section 25, and the only definitions are the development comparators of v16/v19 (C1 = mom12_1 divided by the standard deviation of the 231 formation-window daily returns, C0 = mom12_1, top-20 equal weight, executable open(t+1) to close(t+20), M1 margin +0.25 pp, ALL and PIT250). Feasibility was therefore decided from the development series (no new score, window or parameter; same validity rules and `pick_metrics`; 773 weekly origins 2012-01 to 2026-10; `tools/personal/momva_power.py`):
| comparison | development mean (ALL / PIT250) | sd per origin | effective n | minimum detectable (80% power) | weekly origins needed at the margin |
|---|---|---|---|---|---|
| C1 minus C0, M1 (margin +0.25 pp) | +0.06 / +0.13 pp | 2.76 / 2.40 pp | 313 / 262 | 0.39 / 0.37 pp | 1,853 / 1,679 (32-36 years) |
| C1 minus V1, M1 (margin +0.25 pp) | +0.40 / +0.26 pp | 4.59 / 3.16 pp | 271 / 267 | 0.69 / 0.48 pp | 5,919 / 2,850 (55-114 years) |
| C1 minus C0, rank IC on Y_CC (provisional delta 0.03) | +0.005 / +0.007 | 0.034 / 0.040 | 144 / 156 | 0.007 / 0.008 | 43 / 53, but the development upper 95% bound is 0.010 / 0.012, already below delta |
| C1 minus V1, rank IC (delta 0.03) | +0.008 / +0.012 | 0.062 / 0.077 | 276 / 305 | 0.009 / 0.011 | 74 / 103, development upper bound 0.014 / 0.019, below delta |
**Disposition.** The queue's premise that "only sealed future outcomes can settle it" does not hold for the metric the development evidence rests on: the executable top-20 return difference is too noisy, so a prospective contract on M1 would be NOT_EVALUABLE for decades (the development effect, +0.06 to +0.13 pp against C0, is also below the +0.25 pp margin it would have to clear), and on the journal's native rank-IC statistic the development series already place the C1 advantage below the standard's provisional delta. A contract written now would either never complete or be expected to resolve FUTILE; neither adds evidence, and adding a stream to the weekly job would only add records that can support no claim. So: no registration, no change to the weekly job, C1 stays a development comparator; nothing was journaled and so nothing is counted (the 88 original records, the DIST_RISK_v1 contract and its counters are untouched). **Weekly-job separation (verified from code and existing tests, no change needed):** a versioned candidate has its own chain key (`chain_key` includes `candidate_version`; `test_chain_key_keeps_the_legacy_form_and_a_candidate_version_never_collides`), its own ledger kind or version filter (`distshadow.status` reads only `DIST_PREDICTION` of `DIST_RISK_v1`; `earnshadow.status` only `EARN_F38E_v1`; price status excludes versioned records), per-candidate NOTE exclusion scopes, and a late candidate record never enters any prospective counter (`test_a_late_candidate_sharing_an_origin_with_prospective_price_records_never_enters_any_prospective_counter`). **If ever reopened, the counting rule to freeze is the existing one:** one counted origin per ISO week, the earliest strictly prospective non-excluded record, written before the 09:15 IST entry open, grade PROSPECTIVE_SHADOW, late records SHADOW_ENTRY_KNOWN and never counted. **Reopen triggers:** (1) an independent development sample (for example the broader NSE traded-universe panel once its corporate-action and terminal-payoff uncertainties are resolved) in which C1 minus C0 on M1 is at least about 0.4 pp with both calendar halves positive; (2) a lower-noise registered statistic whose delta is derived from the executable simulation and lies below the development effect; (3) an owner request to journal C1 as a no-claim comparator (it then needs no contract and can never support a claim).

**Item 9 note: D2 at cutoff (owner handoff "Decision after the two dossier reviews", 22 Nov 2026; reconciled 22-23 Nov 2026).** Full record: `docs/forecasting/final-plan/D2_CALENDAR_AT_CUTOFF.md`. Reconciliation: the dossier hash (b7ec911d…), the d2check spec/script/results (preserved with hashes under `private-data/research/d2cal/recovered`, re-run unchanged from a copy with byte-identical outputs) and the handoff's arithmetic (coverage gaps, UNKNOWN denominators 226,124 of 404,845 and 37,692 of 149,892) all check; 715 origins per universe and 457 / 431 qualifying origins reproduce exactly. Found and handled: the older results listing misses the 2022-06-30 quarter for about 70 issuers (a HOLE class on the label side, NO_PRIOR on the predictor side), the two filing sources share no period end (transition not cross-checkable), the historical grid is the first session of the ISO week while the live policy issues after the Friday close (flag discrimination is nearly the same on a Friday grid; an outcome evaluation on that grid is NOT_RUN), and the incumbent's `clean` mask looks 21 sessions forward (unchanged, disclosed). The registration (445e60eb…) fixed the flag, the screens and the Stage C design before any flag was related to a return. Stage A (return-blind) passed (precision 0.75 vs 0.19, J 0.42 vs 0.22 for the market-lag comparator, availability 98.9%); Stage B failed B4 in both universes, so Stage C (the three treatments, primary endpoint and guardrails) was not run. A 'filed / not-yet-filed reporting-status' adjustment is the only thing worth a future registration, and it needs an independent sample because its gap was seen in these outcomes. The same handoff's v24 note is recorded as a dated population annotation in `INDIA_VIX_RANGE_V24.md` (the panel actually loaded is the 2,260-identity traded-universe panel, not a 499-name store). D1 (analyst revisions), D3 (weak-name veto, shelved) and R (comparator) are unchanged and need no action; the ELIN notice and vendor items were not touched (no external contact, no spend). `DIST_RISK_v1`, the journal, the scheduler and all earlier registrations were not touched.

**Item 6 note: DIST_RISK_v1 issuance cadence and confirmation endpoint (23 Nov 2026; owner instruction "implement the repairs" after the readiness audit `TrendRadar_DIST_RISK_v1_Confirmation_Scorer_Readiness_2026-11-23.md`).** The contract is unchanged (body hash 26667e7d…). Owner resolutions and pinned choices are in `docs/forecasting/final-plan/DIST_CONFIRMATION_RESOLUTIONS_20261123.md`.

(1) **Issuance** now follows the v13 63-session refit cadence (`distshadow.fit_plan`: ANCHOR, RETRY, REUSE, REFIT). Each record carries `fit_origin_session`, `fit_age_sessions`, `refit_cadence_sessions` and `sessions_since_prior_fit`. An unverifiable fit is the abstention `FIT_PROVENANCE_UNVERIFIED`, flagged on the refresh note as `RANGE NOT ISSUED (...)`. The first live issue (2026-11-20) is the cadence anchor, admitted by the exact entry hashes of its four records; its fit was re-derived bit for bit from the store as of that close.

(2) **Endpoint:** `shadow_run.py confirm` → `distconfirm.confirm`.
- Weeks are selected from issuance metadata only.
- The `score` step captures a content-addressed scoring vintage (closes t−21..t+21) once t+21 exists, and writes `range-state.json`. That file is the drift monitor, which exposes state only; the stock page hides a WITHDRAWN range.
- Price payloads are opened only at the gate (26 counted weeks matured through t+21, and not before 2027-06-14). There is one immutable receipt `confirmation-decision.json`.
- `distshadow.status` is now count-only, with no interim look. `status` and `note` honour `--journal`.

(3) **Verification:** focused tests (`test_distcadence.py` 5, `test_distconfirm.py` 15, plus `test_distshadow`, `test_refresh_all`, `test_stock_forecast_service`); 9 of 9 mutants killed; a Friday 27 Nov rehearsal through `emit_all` on a copy of the live distribution ledger (REUSE of the 20 Nov fit, PROSPECTIVE_SHADOW); and a software rehearsal on 27 weekly 2025 origins through the real emit, independently recomputed (per-origin losses within 7e-18, r 2.5364% in both). The rehearsal verdict is INCONCLUSIVE (not evidence): the 97.5% bound on deterioration was 1.05% against the 1% margin, while the 95% bound was 0.22%. The owner's resolution R1 (decide at 0.025) is what decides that edge. Backend release check: `tools/verify_backend_suite.py --workers 4`: **3,937 of 3,937 collected tests executed and passed** (4 isolated groups, all exit 0; 0 failures, 0 errors, 0 skipped; source digest unchanged during the run; completeness record copied to the evidence folder). The frontend gates were not run: no frontend source changed and the API shape is unchanged..

Evidence: `private-data/research/confirm-repair-20261123/` (scripts, outputs, rehearsal journal, SHA256SUMS). Queue item 6 stays WAITING_FOR_DATE (14 Jun 2027).

**Item 6 note, second round (23 Nov 2026, later; owner instruction on operational drift and the midweek wording).** The contract is unchanged (body 26667e7d…). The live records are unchanged (distribution ledger file `9c690e3e…`; no confirmation or range file written). Resolutions R4 and R5 are recorded in `docs/forecasting/final-plan/DIST_CONFIRMATION_RESOLUTIONS_20261123.md`.

(1) **Drift (R5).**
- **Measure:** D_RISK's pooled 90% coverage on clean, four-model common-support stock-weeks, by origin month.
- **A month qualifies only if:** it has closed; every counted origin in it has matured through t+21 or has a documented terminal status (an invalid counted week); and it has at least 3 evaluable counted origins.
- **Trigger:** two adjacent qualifying calendar months outside [0.80, 0.97] give a sticky withdrawal (`distconfirm.drift_decision`, `drift_state`, `write_drift_state`).
- **Regression tests:** January breaches; February's first three weeks read 77.5% on 25 Mar but February does not qualify while its fourth week is pending, and the completed February is 83.2%, so the state is AVAILABLE throughout. A missing or thin February does not bridge January–March breaches. A terminal week does not block its month. A pure-rule test covers closure, pending, minimum count, calendar adjacency including across a year end, and above-band breaches. Stickiness holds when later exclusions would undo a breach.

(2) **Midweek wording (R4).** The earliest-*origin* reading contradicted "midweek records … do not count". Now only a week's scheduled weekly origin can count: the last regular Monday–Friday session, taken from the store's sessions once the week's vintage exists, otherwise from the exchange calendar. Other origins are listed as `midweek_not_counted`, never counted, so no manual midweek issue is countable. Live effect: none (1 counted week, 2026-11-20; no midweek issue).

(3) **Rehearsal re-run under R4.** Saturday 1 Feb 2025 (a special session) is midweek, so the sample becomes 10 Jan – 11 Jul 2025. The verdict is UNCALIBRATED (software rehearsal, not evidence): criterion 4 fails, with D_RISK's 90% coverage 92.7% against B_HIST's 88.5%, while criterion 3 now passes (97.5% bound 0.67%). The independent recomputation agrees (r 2.3935% in both). One week moved the verdict across two categories: expect a fragile live decision.

(4) **Checks.** 17 of 17 mutants killed; focused modules 78 passed; backend release check: `tools/verify_backend_suite.py --workers 4` (second run, after the R4/R5 change): **3,943 of 3,943 collected tests executed and passed** (4 isolated groups, all exit 0; 0 failures, 0 errors, 0 skipped; source digest unchanged during the run; completeness record `backend-completeness-run2.json` in the evidence folder). The frontend gates were not run: no frontend source changed.. Evidence: `private-data/research/confirm-repair-20261123/` (`rehearsal-journal-reconciled`, `rehearse2.py`, `independent2.py`, `mutants2.py`, `SHA256SUMS`).

**Research note (23 Nov 2026): the ensemble rank as a point-forecast tilt is CLOSED for the current-name universe, 2023–2026.** Owner task: "Does the existing ensemble rank improve individual-stock 20-session point forecasts?"
- **Novelty:** no equivalent test existed. v21's TILT used the ridge forecast's deviation from HIST_MEAN, with no fitted slope.
- **Spec:** frozen first, `private-data/research/ensemble-tilt-20261123/spec.json` (sha256 2a57dbb5…).
- **Design:** HIST_MEDIAN (the v21 definition) plus β × the centred percentile of the saved, frozen long-history ENSEMBLE H20 score (long-20261118T194739Z; members chosen on 2019–2022). β is fitted by date-weighted absolute loss on strictly earlier matured pairs and refitted every 13 dates. Rows and population are identical to v21 (v18b replay); the script first reproduced v21's saved MAEs exactly.
- **Result:** 164 dates, 2023-07-31..2026-10-12.

| | MAE improvement | 95% block interval |
|---|---|---|
| ALL | +0.0027 pp | [−0.0051, +0.0110] |
| TOP250 | +0.0009 pp | [−0.0069, +0.0081] |

- **Displacement:** mean forecast move 0.37 / 0.29 pp. The rank still orders outcomes (top-quintile median +0.58 pp vs bottom −0.27 pp, relative to the date median).
- **Verdict:** CLOSE (upper bound < 0.10 pp); EXPLORATORY_HISTORICAL. Memo: `TrendRadar_Ensemble_Rank_Point_Forecast_Memo_2026-11-23.md` (owner research folder). The broad point-return question still rests on new information (D1), not on re-weighting this rank.

**Item 6 note, third round (23 Nov 2026; owner instruction "fix the two calendar issues identified in the Monday review").** The contract, issued forecasts, live ledger (file sha256 `9c690e3e…`, no outcome, confirmation or range file) and the `com.trendradar.weekly-refresh` job are unchanged.

(1) **Stock page exit date.**
- **Source:** `service.stock_forecast` computed entry and exit with `_add_weekdays`, a Monday–Friday count that ignored exchange holidays. The page showed "Exit, about 2026-12-18" with the note "Dates are calendar estimates and do not know exchange holidays".
- **Fix, at the source:** a shared `tradingcal.Calendar.planned_window` (the session arithmetic the scorer uses), with the basis stated as EXCHANGE_CALENDAR, or WEEKDAY_RULE where the stored holiday master does not cover the window. The API adds `exit_planned` and `session_calendar` (`exit_about` is kept, with the same value). The panel says "Exit, planned" only on the exchange calendar and names the holidays in the window.
- **Before → after, on the local stock page** (Chrome render, `private-data/research/calendar-fix-20261123/before.png` → `after-final.png`): origin 2026-11-20, entry 2026-11-23, exit **2026-12-18 → 2026-12-21** (holiday 2026-11-24). The API matches.

(2) **Holiday Friday versus missing Friday file.**
- **Rule (R4 amendment in `DIST_CONFIRMATION_RESOLUTIONS_20261123.md`):** `distconfirm.scheduled_origin` now takes the scheduled weekly origin from the official exchange calendar alone. The price store only detects a **data gap** (`data_gaps` in the endpoint output).
- **Side-by-side tests** (disposable journals, `test_holiday_friday_versus_missing_friday_file`):
  - official holiday Friday: Thursday counts, no gap;
  - trading-day Friday with its local file missing: gap recorded, Friday stays scheduled, Thursday is midweek and not countable;
  - the same without a stored calendar for the year (weekday rule): gap recorded, not countable;
  - a complete store reports no gap.
- **Mutants:** the two (store sessions decide again; gap not recorded) are both killed.
- **Operational:** sync the 2027 holiday master (`nse_calendar_sync.py`) before the first 2027 holiday week. Without it, a 2027 holiday week reads as a data gap and its week is not counted (conservative).

(3) **Checks.**
- Backend 3,948/3,948 (`verify_backend_suite.py`, source unchanged).
- Frontend lint and typecheck clean; unit 226 passed.
- Unified browser gate: first run 36 passed, 2 failed, 30 not run. The failures were the dashboard data-date test at 1024 and 1440 px, which timed out with "Loading leaderboard data" while the backend suite was using the CPU. The re-run on an idle machine passed 68/68; the failures were timing, not this change.
- The production UI was rebuilt and the app restarted (loopback-only, healthy), and the page re-verified.

**Calendar sync check (23 Nov 2026; owner instruction "sync the 2027 holiday calendar").**
- **2027 is not yet published by the exchange.** `nse_calendar_sync.py` (one request, honest User-Agent) returned the same 2026-only master as on 21 Nov: raw sha256 `8903f442…`, 20 capital-market holidays. The stored file was UNCHANGED; `last_checked_utc` is 2026-11-23T09:54:41Z. A first fetch went to a scratch path before the live file was touched.
- **Defect found and fixed.** The sync replaced the whole file with whatever years the response contained. When the master switches to 2027, it would have erased 2026: the 24 Nov holiday of the open window, and the official calendar of every counted 2026 week. The sync now keeps the years the response no longer lists (`years_kept_from_earlier_responses`, `earlier_raw_files`); a year the response does list is replaced whole. The return shape is unchanged for an ordinary sync.
- **Test:** `test_when_the_master_switches_year_the_earlier_year_is_kept_not_erased`, covering the 2026 → 2027 switch, a window across the year end, the Good Friday 2027 week origin, and idempotence. Scheduler and calendar tests: 95 passed.
- **2027 arrives automatically.** The weekly scheduled run already re-syncs the calendar before every Friday decision (`scheduled_refresh.load_calendar(refresh=True)`), so 2027 is picked up at the first Friday run after the exchange publishes it, with 2026 kept. Until then, 2027 dates use the weekday rule. A 2027 holiday Friday would show as a data gap and its week would not count.

**Stock page: research data shown (23 Nov 2026; owner request "the stock page doesn't showcase the data and metrics gathered; the graph is still very small").** Display only: no score, gate, contract, journal record, issued forecast, outcome or scheduler entry changed; no provider was contacted.
- **Chart.** 600 px tall on wide screens (520 px from the `sm` width, 420 px on phones), with ranges 3M/6M/1Y (scan data, daily) and 3Y/5Y/Max (local research store, weekly candles, 50/150/200-session averages computed on the daily closes), and a log-scale toggle. The long ranges read `GET /api/v2/serving/forecast/stock/{ticker}/price-history` (`service.stock_price_history`, `longhist.load_symbol`). `load_symbol` builds one security with the same row code and price-basis corrections as `load_store`; on the real store it equals the research panel row exactly for ATHERENERG, TRENT, GPIL and RELIANCE. RELIANCE Max shows 1,001 weekly candles from 2007-09-17. Ather has history only since its listing on 2025-05-06, so 5Y and Max both show its 81 weeks.
- **Measured inputs panel** (`StockContextPanel`, `GET …/{ticker}/context`, `app/forecast/stockcontext.py`). It shows 33 values the research code computes at the latest session, each with its percentile among the eligible stocks (ties share their rank). The values are grouped as:
  - momentum and trend;
  - risk, including beta, stock-specific volatility and the experimental RIDGE_RISK forecast;
  - liquidity and NSE delivery;
  - sector-relative;
  - rule-tagged announcement counts.

  The panel also shows the 8 latest exchange announcements, and an insider-trading summary for the last 180 days, grouped by person category and mode, with no names.
  - The file is built by `tools/personal/stock_context.py` into private-data `research/stock-context.json` (about 19 s; 499 stocks, 489 eligible, as of 2026-11-20).
  - The refresh's journal step rebuilds it after scoring. A failure only prefixes the step note with "STOCK CONTEXT NOT REBUILT" and never blocks the journal.
  - The workstation passes `TR_STOCK_CONTEXT` and `TR_PRICE_STORE` (read-only).
- **Forecast card.** The stale "history has 270 sessions" message is replaced: no validated forecast, with a link to the research forecast on the same page, and the technical score labelled as not a forecast.
- **Earnings line.** Net margin now shows 2 decimals below 10% (Ather 0.09% had displayed as "0%"). When no year-ago quarter is filed (a recent listing), the line says year-on-year change is unavailable.
- **Unchanged, as frozen v1/provider fields:** "200-day MA rising: Unavailable" (needs 200 + 20 closes in the scan window) and the provider Beta "—". The measured-inputs panel now gives a 63-session beta.
- **Tests:** `backend/tests/test_stockcontext.py` (4): single-symbol equality including a split correction, tie percentiles and unit conversion, newest-first shortened announcements, an insider summary without names, UNAVAILABLE states and ticker validation. The unified browser expectation for the margin wording was updated.
- **Claims inventory (regulatory C-02).** The guard flagged 9 changed entries, all the word "forecast" in route paths, identifiers, imports or disclaimers ("No valid forecast", "Nothing here is a forecast", "too few to test as a forecasting signal"); none is a claim. Reviewed, then regenerated with `python -m tests.claims_scan --write`.
- **Gates:** backend 3,953 executed, with 1 failure (the claims guard above, then fixed; `source_unchanged` true). After regenerating, the guard passes. Frontend lint, typecheck and unit 226 pass; unified browser 68/68 on an idle machine (an earlier run under CPU load had the known dashboard timing failure, plus the margin wording expectation, now updated). The old and new `load_store` were compared over the whole store (499 × 4,705): every array is identical.

**Monday 23 Nov 2026 check: official prices and a disposable midweek issuance (owner instruction; nothing live written).**
- **RELIANCE, NSE CM bhavcopy of 23 Nov** (UDiFF, sha256 `bad85475…`, published by 16:34 IST): open 1,381.00, close 1,351.00, both from the single EQ row; day-one return 100 × (close / open − 1) = **−2.1723%**. Previous close 1,377.50 equals the store's 20 Nov close.
- **Disposable store.** A copy of `history-max` with Monday's bars appended from the official files: the bhavcopy for 499 stocks, and NSE `ind_close_all_23112026.csv` (published 17:25 IST) for ^NSEI and ^CRSLDX. Symbols changed on the exchange were matched through NSE's symbol-change list (HEG→HEGAM, ICICIPRULI→ICICILIFE). No stock showed a corporate action effective Monday (NSE's previous close equals the stored close for all). The method was validated first by rebuilding Friday 20 Nov from NSE's files: all 501 series equal the provider's bars exactly.
- **Issuance** (`shadow_run.py emit --run long-20261118T194739Z --store <copy> --journal <copy>`, `TR_ISSUE_DEADLINE_UTC` 25 Nov 03:00Z):
  - 4 DIST_RISK_v1 records for origin 2026-11-23 (D_RISK, D_EWMA, B_POOL 489 stocks; B_HIST 479, as on 20 Nov).
  - Fit mode **REUSE**: fit origin 2026-11-20, fit age 1 session, the same weights file `dist-2026-11-20-1be0343d3384.json` (sha256 `1be0343d…`).
  - `data_sha256` differs, as it must, since it hashes the closes visible at the origin.
  - The ranking, risk and earnings journals were written to the copy too. The input snapshot was retained (about 66.5 MB).
- **Selector.** It counts only the 20 Nov week. The Monday issue is listed in `midweek_not_counted` (scheduled origin 2026-11-27, EXCHANGE_CALENDAR, no data gap).
- **Live state unchanged** (before/after sha256 of every file): journal (44 files), price store (503 files), the scheduler plist and its launchd state, and nothing modified anywhere under private-data.
- **Noted, not changed:** `planned_entry_not_before_utc` is the documented weekday lower bound (Tue 24 Nov 09:15 IST). The real entry for a Monday origin is Wed 25 Nov because of the 24 Nov holiday. Scoring uses the session calendar, so outcomes are unaffected.

**Trend Template and Mansfield Stage 2 on the stock page (23 Nov 2026; owner instruction to trace ATHERENERG.NS and fix the cause).** Display only: no score, flag, ranking, scan file, generation or journal changed; the frozen legacy_v1 kernel (scanner.py, data/, signals/) is untouched.
- **Trace, ATHERENERG.NS.** Both panels come from scan run 3 (`scan_date` 2026-11-21, session 2026-11-20, generation `d8d3e0e5…`, manifest `88fba20c…`). The price history is the scan database's 271 daily bars, 2025-10-16 to 2026-11-20.
  - *Trend Template:* the scanner evaluated 8 criteria on those bars and stored only `trend_template_score` 100 and `trend_template_pass` 1. The page's checklist is rebuilt by `routes._get_tt_criteria` from stored values: close 1,935.40; MA50 / MA150 / MA200 1,618.65 / 1,314.49 / 1,168.33; 52-week closing range 601.35 to 1,945.00; RS rank 99. "200-day MA rising" was hard-coded None for every stock. The scanner had it True: MA200 1,168.33 against 1,047.35 twenty-two sessions earlier.
  - *Mansfield:* `compute_mansfield` on the stock ∩ ^NSEI common dates (270; the scan's ^NSEI lacks 2026-01-15), 30-week MA = 150 sessions: stage 2, RS 2.0373, score 100. It is stored as a SQLite Boolean, so the API carries 1.
- **Cause.** Two display defects; the scores were right.
  - (1) `SetupCard` tested `=== true`, so a recorded 1 was tinted active but labelled "Not present". Every other reader uses truthiness.
  - (2) The checklist never carried the scanner's "200-day MA rising".
  - Composite: Ather's 82.94 equals the weighted sum of its saved component scores, with trend template 20.0 pts and Mansfield 5.0 pts. Rerunning the scanner's functions on the saved inputs reproduces every Trend Template and Mansfield score and flag for all 499 stocks.
- **Same pattern elsewhere (20 Nov scan, 499 stocks).**
  - Mislabelled "Not present": Mansfield Stage 2 for 199 stocks, Pocket Pivot for 113, Volume Surge for 86.
  - "200-day MA rising" was shown unavailable for all, while the scanner had True for 212 and False for 285. 102 passing stocks listed it as unavailable. 4 failing stocks (CHOLAFIN, IDFCFIRSTB, IIFL, PERSISTENT) showed no failing criterion.
  - HEG and ICICIPRULI have 87 bars (their symbols changed), so the scanner produced no template.
- **Fix.**
  - `SetupCard` reads 0/1 flags by truthiness and states "Present" or "Not present" (`data-state`); the types now declare `boolean | 0 | 1 | null`.
  - `app/serving/tt_criteria.py` reads "200-day MA rising" back from the recorded score and pass flag. Every criterion weighs 12.5, so this is exact; anything that does not add up stays unavailable. It is used by the serving view (published generation) and by `routes.py` (future exports).
  - On the 20 Nov records it agrees with the scanner for all 497 evaluable stocks; the 2 short-history stocks stay unavailable.
- **Tests.**
  - `backend/tests/test_tt_criteria.py` (24): the weights guard, read-back cases, never-guess cases, and equality with the frozen scanner on synthetic prices including short history.
  - `test_scan_orchestrator.py`: the served record equals the original except the completed item, which agrees with the pass flag.
  - Unified browser test "the stock page shows the Trend Template and Mansfield Stage 2 exactly as the scanner recorded them" at 4 widths.
  - Mutants: the old strict check, no serving completion, no pass-flag guard, and guessing are all killed.
- **Ather, before → after (stock page).** Composite 82.94 → 82.94 (unchanged). Trend Template "All criteria met" with "200-day MA rising: Unavailable" → "All criteria met" with "200-day MA rising: Pass". Mansfield Stage 2 "NOT PRESENT" (card tinted active; RS 2.04) → "PRESENT" (RS 2.04).
- **Gates:**
  - Backend: 3,986 executed with 1 failure, `test_personal_workstation`'s exact-equality assertion on the served record. That was the deliberate change; it was updated like the orchestrator test (identical except the completed item, which must agree with the pass flag). The touched modules then passed (223, including the claims guard).
  - Frontend: lint, typecheck and unit 226 pass; unified browser 72/72 (68 + the new test at 4 widths).
  - Live page after the rebuild: Ather composite 82.9 (API 82.94), all 8 items Pass including "200-day MA rising", Mansfield "PRESENT"; PERSISTENT shows "200-day MA rising: Fail" and "Some criteria not met"; no console errors.
  - Preserved: scan.sqlite sha256 `564feb6b…` unchanged, nothing under fresh-scan modified, forecast journal identical (44 files), `frontend/public/data` unmodified.

**Issuer-guidance census, Gate 0 (23 Nov 2026; outcome-blind; changes no gate, journal or contract).** Run under the graph review addendum's study card. Frozen spec sha256 `ecc982dd…`; evidence in private-data `research/guidance-census-20261123/`; memo `TrendRadar_Guidance_Census_Gate0_2026-11-23.md` in the research context folder. Attachments were collected under ADR-FC-01 conduct; issuer sites and wires were not collected.
- **Frame and metadata.** 210 weekly origins (2019, 2020, 2022, 2024), 75,521 eligible issuer-weeks, zero weeks kept. A possibly qualifying document is present in 52.8% of them (date-weighted), so the metadata ceiling is 1.06 pp.
- **Reading.**
  - 180 sampled possible issuer-weeks (411 documents, scans read by OCR, ZIP bundles opened): 0 confirmed comparable revenue-guidance changes. 2 unchanged (TARIL, Sun Pharma), 1 first numeric issue (Mazagon Dock), 3 other-metric, 3 qualitative-ambiguous, 1 corrupt bundle (SBIN).
  - Non-hit audit of excluded categories: 28 of 30 clean. A "Book Closure" attachment bundled an annual report with a qualitative outlook.
- **Traces.** Changed pair: Infosys FY25 1–3% (18 Apr 2024) → 3–4% (18 Jul 2024), u = 1.5. Non-hit: CGCL, week of 27 Sep 2024.
- **Bounds on broad MAE gain under the 2 pp cap.**
  - Strongest defensible: 0.494 pp (point 0.082); deployed-policy reading 0.383 pp.
  - Missing outcomes by availability: 0 at every origin, so resolved-only is also 0.494; 0.505 under a per-date q = 0.98 floor.
- **Decision: RESOLVE ONE NAMED DATA GAP, unread-document coverage.** Read 120 possible issuer-weeks per year and 330 excluded-category documents; with no numeric revision found the bound falls to 0.079 pp, which would stop the broad candidate. Register that extension with the deployed-policy U as the decision bound. Not advanced: the lower bound on usable displacement is about 0.
- **Projection check (later, 23 Nov 2026; no further reading).**
  - The 0.079 pp projection reproduces exactly (0.04563 + 0.02467 + 0.00845). Its 120 / 330 are totals. But it assumed zero positive cells; at the pilot's frozen-class rates it is 0.196 pp.
  - The pilot under-applied the audio rule in 2 cells: corrected 0.519 pp (`correction-20261123-audio.json`); the original 0.494 pp is kept in `results.json`.
  - **Blocker:** under the frozen classes, audio-only call records alone are 3.13% of the date-weighted frame, so the ceiling is about 0.08–0.12 pp and no feasible equal-date sample settles 0.10 pp (P ≤ 0.53 at n = 2,000). Design v2 is saved as a DRAFT and is not frozen.
  - The numerical-feature-only rule is a separate follow-up chosen after the pilot, needing owner registration.
- **Numerical-feature-only follow-up (separate post-pilot study, registered on the owner's instruction; spec-v3 sha256 `6511f204…` frozen before any draw).**
  - 400 equal-date draws with replacement. Re-query plus 1,007 documents under ADR-FC-01; independent blind second reader; union rule; single look.
  - Result: k = 6, made up of 1 confirmed change (SOLARINDS FY20: "5% to 10%" became "down 7% to 8%", u = 2) and 5 unavailable documents. U = **0.0647 pp** ≤ 0.10, so **STOP** the broad numerical-guidance candidate for the deployable policy on this frame. Counting ITI (FY21 MoU turnover target, first issue) gives 0.0714 pp, the same decision.
  - Readers' κ = 0.66; the first-reader screen missed ITI ("Crs"). Live journals are unchanged and the pilot's 0.494 pp is preserved. Memo section "Follow-up study".

**Checkpoint, 26 Nov 2026 (principal quant-ML prompt; Phases 0-1).** Read-only except this entry, `breakthrough/CONSOLIDATION_20261126.md` and one local commit the owner asked for.
- **Tree:** 385 porcelain entries = 45 modified + 340 untracked paths = 2,381 files (the docs' ~380 / 1,537 / 2,357 are entries / the P21 digest scope / the 25 Nov 21:02 checkpoint list). On the owner's instruction everything except the 10 `backend/tmp*` test folders was committed locally as `30e4281` on new branch `wip/state-20261126` (neutral author; no secrets: the stored key appears nowhere, only fake fixtures). **Push REFUSED** by GitHub: `Permission to abeer555/Trend-Radar.git denied to KhareV`; nothing pushed. `main` is still `3978dbb`.
- **Remote visibility:** unauthenticated GitHub API on `abeer555/Trend-Radar` returns HTTP 200, i.e. the repository is **public**; its 503 tracked `frontend/public/data` files (49 MB, NSE-derived) are publicly readable (R-PU-01 / R-P21-20 now checked, not changed).
- **Protection:** 26 GiB free (95% used); no running job; launchd `com.trendradar.weekly-refresh` loaded, never fired, plist sha `c1ba374d…` = checkpoint copy. Newest checkpoint `backups/source-checkpoints/20261125T2102` verifies (CHECKPOINT.sha256 OK) but lacks the 24 files of 26 Nov (REV_FWD_v1 and STACK_FWD_v2 registrations, tools, tests). **No off-disk copy exists** (only `Macintosh HD` mounted): code changes wait for an owner destination.
- **Sealed journals:** 55 files under `shadow`, `stack-fwd`, `stack-fwd-v2`, `rev-fwd`, `range-iv-shadow` hashed without parsing (listing sha `ff5ab2d5…`, scratch `p0/sealed_before.sha256`), for a before/after check.
- **Reproduced:** matured median MAE **8.236246** pp (407 origins, 95,893 rows; |diff| 5e-12) and STACK IC **0.0517994**, CI95 [0.027473, 0.081766], conservative p 0.00303 (block 26, 3,000 boot, seed 0), from `agg-all-signals-a1/rows.csv.gz` `7d75687c…`, `predictions.csv.gz` `70dd78c4…`, `results.json` `3b56f599…`; script `scratchpad/p0/repro_anchor.py` `266258f5…` (independent median; uses `L.exposed()` for the origin list only).
- **Docs vs tree:** `holdout_exposure.json` (as_of 19 Nov) does not record the 407 v2 exposed origins or the 2026-10-26 fresh-origin check; the four "untested free leads" were already screened in `LEADS_FEASIBILITY_20261125.md` (so Phase 2 E is answered, not rerun).
- **Phase 1:** classification, cross-track duplication map (tracks share no imports; canonical = Track F modules for real data), do-not-rerun and redundant-artifact lists in `breakthrough/CONSOLIDATION_20261126.md`. The Track F and V2 Holm implementations agree on 2,000 random families. Proposals only.
- **Next:** Phase 2 outcome-blind screens A-I (scratchpad scripts only until an off-disk copy exists).

**Checkpoint, 26 Nov 2026 ~15:00 IST (Phase 2 screens; record `breakthrough/SCREENS_20261126.md`).** No candidate related to an outcome; labels read only with placebo/synthetic signals.
| # | item | state | next action / trigger | completion test | evidence |
|---|---|---|---|---|---|
| 10 | H monetise ranking (broad tilt / hedged) | STOP: STACK replaces 61% of its top quintile per 20 sessions vs momentum 25%; expected net paired gain vs v1 +0.06 pp (negative at 1.5x turnover / 2x spread) vs placebo MDE 0.63 pp | reopen if STACK_FWD confirms IC >= 0.05 AND a turnover-controlled variant is registered | n/a | SCREENS_20261126.md |
| 11 | G momentum regime | STOP: 4 stress episodes 2019-26 (9 since 2012) | none (~0.6 episodes/yr) | n/a | same |
| 12 | C concentrated information | STOP: results-window rows need IC 0.37 within, top-vol 0.31; only a hindsight oracle lowers the bar | an ex-ante identifier of large-move rows | n/a | same |
| 13 | A horizons 1-5 | STOP: breakeven gross IC at H5 0.054-0.093 (reversal), 0.027-0.045 (mom21) | owner registers an accuracy-only H5 target | n/a | same |
| 14 | D correlation peer groups | GO (independent: 0.40 vs static-sector peer mom, 43% overlap; MDE ≈ 0.005-0.008 < 0.010) | **blocked on the off-disk copy** (new study code); one run mirroring ATTN_A1 (fixed-weight overlay on the OPT comparator) | frozen protocol, one run, auditor review | same |
| 15 | F insider feed | GO as a DATA REPAIR: feed moved to `/api/corporates-pit-gg` (226 filings 17-25 Nov; XBRL with the old fields; no pre-May history; old records carry `xbrl` links for an equivalence test) | **owner decision** whether live STACK_FWD_v1 consumes it; code blocked on the off-disk copy | parser reproduces old JSON fields exactly on pre-May XBRL | same |
| 16 | B prospective intraday capture | PARKED: needs a market-hours collector (owner authority) | owner authority | n/a | same |
| 17 | I analyst estimates | memo: question whether an institutional entitlement exists | owner | n/a | same |

**Checkpoint, 26 Nov 2026 ~15:45 IST (Phase 3).** Off-disk copy: branch `wip/state-20261126` pushed to the owner's fork `KhareV/Trend-Radar` (PUBLIC, as every fork of a public repo); fresh clone restore-tested (tree `e914d87f…` identical; registration hashes match). The private research store and the sealed journals are NOT off-disk (must not go to a public fork). Sealed journals re-hashed: unchanged (55 files); scheduler plist `c1ba374d…` and launchd state unchanged.
- **Row 14 (D) DONE: CPEER_A1 FUTILE** (`breakthrough/CPEER_A1_20261126.md`; protocol `75b5c149…`, tool `71b25619…`, results `e79642a9…`). CPEER_MOM −0.0056 [−0.0126, +0.0029] (upper 0.0018 < 0.010); CPEER_REL −0.0037; univariate peer-momentum IC −0.014; controls pass (shuffled label ≈ 0, random peers −0.0017, planted IC 0.15 recovered +0.032 [0.030, 0.034]). Pre-run tr-quant-auditor review PASS_WITH_RESIDUALS (hash check done; deviations recorded: top-20 descriptive not run; placebo seed SEED+1). Reopen only with dated economic-link data.
- **Row 15 (F) IN PROGRESS** (owner: restore store, STACK_FWD_v1 unchanged): `tools/personal/nse_pit_gg.py` writes only to `research/news/nse-pit-gg/` (invisible to every reader of `news/nse-pit/*.json.gz`; test `backend/tests/test_nse_pit_gg.py` 5/5). Equivalence v1 (150 old XBRL, 1,635 records): mode and transaction type 100%, person category 86% (218 of 232 misses are `-` vs absent), holdings % 64%, because filers enter percents or fractions; the three count features (pledge create, pledge invoke, net trades) depend only on category/mode and agree; only promoter net selling (% points) needs the scale. Parser V2 resolves the scale per filing from shares / exchange issue size (MCAP files from 2024-02); equivalence v2 on 2024-02..2026-04 running.
- **Row 15 (F) DONE (store restored; v1 unchanged)** (`breakthrough/INSIDER_FEED_RESTORE_20261126.md`). Equivalence v2 (120 files, 1,011 records): category 100%, mode/type 99.8%, holdings % 98.3/98.0%, all fields 97.5%, 8 left missing; promoter net-selling deltas 20/20. Store `news/nse-pit-gg`: 2,926 records, 130 symbols, May–26 Nov 2026 (the endpoint starts the week of 29 Apr, exactly where the old feed stops). `DATA_PULL_20261126.md` carries a dated correction. **Owner decisions opened:** (1) let STACK_FWD_v1 read the restored feed (removes its mismatch; changes a sealed record's inputs); (2) a STACK_FWD v3 with INSIDER restored (new cohort); (3) the stock page insider summary (product change). Weekly upkeep is manual: `backend/.venv312/bin/python tools/personal/nse_pit_gg.py list <dd-mm-yyyy> <dd-mm-yyyy>`, then `fetch`, then `build`.
- **Phase 3 count:** 1 registered study (CPEER_A1, FUTILE) + 1 data repair; the other screens stopped before any fit. No product code changed, so the broad gates were not required and were NOT_RUN; focused tests 183/183 (new parser test, STACK_FWD v1/v2, REV_FWD, claims inventory).

**Scoreboard, 26 Nov 2026 (all numbers reproduced or measured this session unless marked).**
| Target | Frozen margin | Best verified | Interval | Grade | Next action |
|---|---|---|---|---|---|
| Point return, 20 sessions (median MAE 8.2362 pp, reproduced) | +0.10 pp | +0.0034 (BR1; receipt, not rerun) | hindsight ceiling of held experts 0.063 | EXPLORATORY_HISTORICAL | closed for held information; ~IC 0.20 needed, not lowered by concentration (screen C) |
| Ranking (STACK IC 0.0518, reproduced) | +0.010 IC over the comparator | no overlay passes (CPEER_A1 −0.0056; earlier SLB/ATTN/SHP ≤ +0.002) | STACK [0.0275, 0.0818] | EXPLORATORY_HISTORICAL; STACK_FWD v1/v2 PROSPECTIVE_PENDING | wait for 156 counted origins (≥ Nov 2029) |
| Ranking, executable (net of cost) | lower bound > 0 vs v1 under stress | expected +0.06 pp / 20 sessions vs MDE 0.63 | — | screen only | stop (turnover 61% vs 25%) |
| Range (pinball) | 0.5% of loss | DIST_RISK +1.5%; IV range +1.08% [0.69, 1.49] (receipts) | Holm 0.067 | PROSPECTIVE_PENDING (≥ 14 Jun 2027 / ≥ 26 Nov 2027) | keep the weekly emits |
| Risk (QLIKE) | Holm vs HAR | ridge 0.264 vs HAR 0.290 (receipt) | not Holm-significant in PIT250 | EXPLORATORY_HISTORICAL | owner: register a risk contract? |
| Probability of gain | Brier skill > 0 | −0.005 (receipt) | — | no skill | none |

**Checkpoint, 26 Nov 2026 16:50 IST (owner's narrow pre-Friday directive).**
- **Pushed commit verified:** `git ls-remote kharev refs/heads/wip/state-20261126` = local HEAD `5f3e8ffa8620606e2aac41d1fc75b1eaff53f1a4`.
- **Exposure register:** dated update appended to `holdout_exposure.json` under key `exposure_update_20261126`.
  - The 12 earlier keys are unchanged. The prior version is kept as `holdout_exposure.v1-asof-20261119.json` (sha256 `4dd67621…`, also in git at `30e4281`); the new file is `609e39c1…`.
  - It records the 407 v2 origins as EXPOSED (dates and hash listed) and 2026-10-26 as EXPOSED on 26 Nov.
  - It records the 366 pre-2019 issuance origins as exposed as training labels, and states that no matured origin is unexposed.
  - It was built from origin lists only. It is uncommitted and not pushed: a new public push needs owner authority.
- **Disk:** 19 GiB free (26 GiB at 14:00 IST), with the TrendRadar footprint unchanged at 13 GB. The drop is outside this project, which was not touched.
- **Not done (needs owner authority):** the encrypted off-disk backup of private state, which needs a destination and passphrase from the owner. It covers the research store including the 988 MB GDELT sample, the analyst snapshots, the `nse-pit-gg` raw files, all journals, authority and workspaces, and the secrets encrypted separately. The public source branch is NOT a private-state backup.
- **Test count wording:** the 183 tests run on 26 Nov are a focused set (the new parser, STACK_FWD v1/v2, REV_FWD, claims inventory). This is not the earlier 284-test focused set and not a full regression.
- **Next:** stop until the natural Friday run (Fri 27 Nov 18:30 IST). Then work through row 1, then the four manual steps in order, each emit followed by status, stopping on any unexplained refusal. Report count-only.

**Checkpoint, 26 Nov 2026 20:25 IST (owner's research-reset blueprint; receipt `breakthrough/RESEARCH_RESET_20261126.md`).**
- **Row 18, WP0 crosswalk. DONE.** A1 has no valuation, quality, investment or payout characteristic, and no study in the ledger has tested one. The blueprint's code reading is confirmed.
- **Row 19, WP1 FUND_PIT_A1. DONE: FUTILE.**
  - **Source:** the held as-filed exchange XBRL (15,020 documents), not a third-party panel.
    - Cash-flow statements from Sep 2020; balance sheets from Sep 2022; profit and loss from 2018.
    - Dissemination stamp leads to the first session.
  - **QA:**
    - shares vs exchange issue size: 95.8% within 2%;
    - assets = equity + liabilities: 100%;
    - independent check against the PhdSatyam extraction, on rows it marks clean: 91–97% within 1%. On a fixed 60-issuer-year sample: assets 97%, operating cash flow 96%.
  - **Survivorship:** feature availability tracks later survival (69–98% vs 0–5%). The joint model is therefore linear on ranks with no missingness signal.
  - **Review and freeze:** pre-freeze `tr-quant-auditor` review PASS_WITH_RESIDUALS, with three mandatory fixes applied. Protocol `d2289eac…`, one run.
  - **Result**, on 387 origins against STACK:
    - FUND_ALL −0.00004, upper 0.0048;
    - JOINT_RANK −0.0050, upper 0.0023 (351 origins);
    - VALUE, QUALITY, INVESTMENT and PAYOUT all have upper bounds below 0.010.
  - **Controls:** pass, except the JOINT shuffled-label control at −0.0032 against the frozen 0.003 bound. Its CI covers 0, and the sign is the cost of fitting noise, not leakage. Availability-only +0.0023 (not qualified).
  - **New code:** `tools/personal/fund_pit_a1.py` and `backend/tests/test_fund_pit_a1.py` (10 tests). Claims inventory and new tests: 87 pass.
- **Row 20, WP2 brokerage estimates. BLOCKED (owner).**
  - Two public PDFs were verified. The January INFY FY27E is 76.2 (the blueprint said 76.3). The PDF was created two days after its cover date.
  - The 2 Apr "Morning India" table lists 360 companies with EPS FY1–3.
  - A history needs bulk collection from DSIJ, whose terms are unchecked. Nothing more was fetched.
- **Row 21, WP3 index membership. SOURCE FOUND.** `aditya-jha/nse-historical-membership` is CC0, reliable from 2018-04, with announcement and effective dates. The FLOW_EVENT pilot has not started.
- **Row 22, CMIE Prowess (VIT Chennai). OWNER.** Access and export rights need checking with the library.
- **Unchanged:** all five prospective contracts, the journals, the scheduler and the product. No push or commit: the new files and the exposure-register update are local.
- **Disk:** 13–15 GiB free, fluctuating. The TrendRadar footprint is unchanged at 13 GB; the drop is outside the project.
- **Next:** stop until the natural Friday run, as in the 16:50 checkpoint.

**Checkpoint, 26 Nov 2026 20:45 IST (owner: "continue and complete this is completely for personal use").** The decision is recorded as authority for personal-use collection from public pages under ADR-FC-01 (c) conduct: honest UA, ≥ 3.5 s pacing, robots.txt respected, no login, CAPTCHA or subscriber bypass, nothing redistributed.
- **Row 20, WP2. BLOCKED_BY_SOURCE.**
  - DSIJ's archive sits behind its "View All" postback, which redirected to the homepage; the page offers login. The public listing is stale (newest Morning India 26 Aug 2026).
  - Motilal's public JSON has 52 recent retail reports.
  - The bucket was not enumerated and URLs were not guessed.
  - No public point-in-time estimate history exists.
- **Row 21, WP3 FLOW_EVENT_A1. STOP: UNDERPOWERED.**
  - CC0 archive kept at `research/index-membership` (sha `ed33d182…`).
  - 305 first-pending issued event rows, 29 announcement clusters. Placebo 80% MDE 3.4 pp against the 2.0 pp gate. No outcome test was run.
- **Row 23, WP4 RANK_OBJ_A1. NOT_SUPPORTED, not futile.**
  - Same A1 design and blocks (the machinery reproduces ALL_RIDGE exactly). Only the objective changes: within-origin rank target, date-balanced.
  - Protocol `046d854b…`, one run.
  - RANK_STACK IC 0.0615 vs STACK 0.0518. Gain +0.0097 [−0.0115, +0.0244], p 0.18, upper 0.022; 55% of origins and 6 of 8 years positive; top-20 −0.15 pp.
  - **Owner decision open:** a prospective record. It would take years to resolve 0.010.
- **New code and tests:**
  - `tools/personal/flow_event_a1.py`, `tools/personal/rank_obj_a1.py`;
  - `backend/tests/test_flow_event_rank_obj_a1.py` (3 tests).
- **Unchanged:** contracts, journals, scheduler and product. Nothing committed or pushed.
- **Next:** stop until the natural Friday run (Fri 27 Nov 18:30 IST).

**Checkpoint, 26 Nov 2026 21:50 IST (owner's precision-first directive; receipt `breakthrough/PRECISION_20261126.md`).** No fit, no new outcome test, no registration.
- **Row 24, A1 filing-basis selection. CONFIRMED_DEFECT, material in 2019 only.**
  - 13,524 earlier-public standalone filings were never fetched.
  - 1,362 issued rows (1.4%) were affected; 2019 8.0%, 2020 2.3%, ≤ 0.3% later.
  - The `asof_select` fix is tested, not applied. The re-fetch queue is 181 issuer-periods (owner).
- **Row 25, A2 market-cap proxy. CONFIRMED_DEFECT.**
  - 8.0% of 30,320 rows have > 5% error.
  - Cause: the adjusted-price carry, which picks up dividend re-basing, plus unit/identity mismatches.
  - Valuation-rank agreement is 0.996 / 0.985, so materiality for the ranking result is not established.
  - The `cap_at_origin` fix is tested.
- **Row 26, A3 RANK_STACK attribution. Descriptive.**
  - The gain is the training design: C − A +0.0102. Rank aggregation contributes nothing.
  - No contract.
- **Row 27, B SEC guidance. BLOCKED_SOURCE.** `www.sec.gov/Archives` returned 403 for a contactless User-Agent. An owner decision is needed on a declared-contact User-Agent.
- **Row 28, B Wipro via the exchange. SOURCE_FEASIBLE but UNDERPOWERED.** 12 of 12 releases fetched; 8 of 11 pairs comparable (73%, below the 80% gate). The fixture reproduced at +1.42%.
- **Row 29, C IT exposure. BLOCKED_SOURCE + UNDERPOWERED.** Planning MDE 2.7 pp sector-level; within-IT IC 0.12.
- **Row 30, D FADA. PARKED.**
- **Tests:** 13 new (`test_precision_checks_20261126.py`, `test_sec_guidance_rules.py`).
- **Correction (closeout review).**
  - The Wipro actual now comes from explicit "Quarter ended" labels; the ±25% proximity rule is removed. Results are unchanged at 8 of 11.
  - Market-cap repair is incomplete until a dated share-count history covers issuance, buybacks, rights issues and mergers.
  - The 181-issuer-period re-fetch waits until after Friday and more free disk.
- **SEC follow-up, 22:20 IST.** The owner supplied a dedicated contact for the User-Agent; it is held in an environment variable only, never in the repository.
  - The retry returned 200. Clock confirmed: Accepted 06:48:16 ET = 16:18:16 IST.
  - Bounded sample: Accenture 11 of 11 comparable (passes the 80% gate); Cognizant 8 of 11 (73%); Infosys FY2019 regional mix confirmed.
  - **B is now SOURCE_FEASIBLE. C stays UNDERPOWERED.** No protocol.

**Checkpoint, 26 Nov 2026 22:55 IST (owner's research-frontier directive; receipt `breakthrough/TRADE_STRUCTURE_20261126.md`).**
- **Fixes:**
  - Executable top-20: immaterial. A 0.689, C 0.749 [0.740, 0.770].
  - SEC: the denominator now comes from the filing list, and the interim vintage is recorded. Counts are unchanged.
- **Row 31, TRADE_STRUCTURE_A1. Gates 1, 2 and 4 pass for the trade family.**
  - The trade-count field is present from 2011.
  - 2.42M sessions matched on symbol + exact close, 0 ambiguous.
  - `ats_chg21`: R² 0.52 on the 53 A1 features.
  - **The overnight/intraday contrast STOPS at Gate 4 (R² 0.602).**
- **Gate 5 frozen, not run:** protocol `5bfea7b5…`. `run` refuses before Mon 30 Nov 06:30 IST.
  - An accidental start at 22:45 was stopped during fitting. No prediction or result was written, no outcome was read, and the first freeze is superseded and kept.
- **Next:**
  1. The Friday run.
  2. Then, Monday after 06:30 IST: `backend/.venv312/bin/python tools/personal/trade_structure_a1.py run`, about 20 minutes, if backup capacity is in place.

**Checkpoint, 2 Dec 2026 01:20 IST: the week of origin 2026-11-27 was NOT issued (count-only check; no outcome read).**
- **DIST_RISK_v1:** the operations receipt shows 2026-11-27 **ABSTAINED**.
  - The scheduled refresh started at 18:30 IST and ended at 18:32 with outcome FAILED. Its prices step reported "the scan did not complete", and every later step was SKIPPED.
  - The scan finished but scored only **472 of 500** real securities (94.4%), below the 95% guard.
  - The shortfall is 24 INSUFFICIENT_HISTORY names forming one contiguous alphabetical block (LICI … RVNL), each with exactly 11 valid closes, plus 3 with no usable close. That is the signature of one truncated provider batch; every ticker has a 27 Nov row.
  - No manual retry (`./trendradar refresh --yes-contact-yahoo`) ran before the Mon 30 Nov 06:30 IST latest start.
- **The four manual studies** (`range_iv_shadow`, `stack_fwd`, `rev_fwd`, `stack_fwd_v2`) have no 2026-11-27 record. Counted origins are still 0 for each.
- **Recovery:** the week is lost. Nothing is backdated.
- **Next opportunity:** Fri 4 Dec 18:30 IST (PENDING).
- **Proposal (owner decision; scheduler not changed):** let the scheduled job retry the refresh a bounded number of times inside the window when prices fail the coverage guard. Otherwise a person must re-run it before Monday 06:30.

**Checkpoint, 2 Dec 2026 01:45 IST: row 31, TRADE_STRUCTURE_A1, run once: FUTILE.**
- Protocol `5bfea7b5…`.
- Primary: TRADE_STACK − STACK −0.0030 [−0.0092, +0.0020], upper 0.0012.
- Secondary: TRADE_C − C +0.0013 [−0.0034, +0.0059], upper 0.0052.
- Placebo +0.0008, passes.
- Receipt: `breakthrough/TRADE_STRUCTURE_20261126.md`.
- **Next:** the Friday 4 Dec operations.
- **Unchanged:** contracts, journals, scheduler and product.
- **Next:** stop until the natural Friday run.

## 26. Addendum, 24 Nov 2026 (owner implementation mandate: audit findings I01–I16)

The full receipt is `docs/forecasting/final-plan/IMPLEMENTATION_RECEIPT_20261124.md`. It covers dispositions, the fixture map, the end-to-end proof, the final gates and the verdict.

**Sealed public projection (I01, I08, I09)**
- One server-side projection, `app/forecast/publicview.py`.
- Live DIST_RISK_v1 outcomes are sealed until the receipt.
- Range state is AVAILABLE, WITHDRAWN or UNKNOWN.
- Each head (ranking, range) has its own exchange-calendar clock.
- Stock API schema is now `TR_STOCK_FORECAST_V2`.

**Session-bound refresh (I12)**
- The issue requires prices and history verified for this invocation's expected session.

**Operations receipt (I11, I14)**
- `app/forecast/opsreceipt.py`, available as `shadow_run.py ops`, `/forecast/operations` and a Forecasts-page panel.

**Versioned point-in-time interfaces**
These sit beside unchanged legacy code:
- I05: `iter_known` / `load_events_known_at`
- I06: PIT_ROSTER_V1
- I15: RELEASE_TIMING_V1
- I02: PATH_OBSERVATION_V1
- I07: EXEC_OPEN_V2
- I16: `rank_target_v2`
- I03, I04, I10, I13: EVAL_INTERFACE_V1

**Two further defects repaired**
- **Fall-back to the live store.** The issuing tools ignored `TRENDRADAR_HOME` and could write a rehearsal into the live store. Fixed by `tools/personal/trhome.py` and `test_disposable_roots.py`.
- **Restore claims.** They now count runtime and provider-basis drift.

**Preserved**
- The contract (file `52674dd5…`, canonical `26667e7d…`).
- The live journal (stat unchanged).
- The scheduler (plist `c1ba374d…`).

**Pending**
- The natural Friday 27 Nov 18:30 IST run. Afterwards, check it with `shadow_run.py ops`.

## 27. Owner decision record, 25 Nov 2026 (consolidates the 25 Nov receipts; supersedes §1 and every earlier "next step" for current status)

**Scope:**
- **Sources:** the dated receipts in `docs/forecasting/final-plan/*_20261125.md` and their result artifacts (hashes below).
- **Run here:** nothing new was fitted, backtested or registered.
- **Live records:** live outcomes, scoring vintages and drift state stay sealed.
- **Labels:** measured = errors on historical dates; hindsight = a mathematical ceiling, not a forecast; prospective = records written before their outcome.

### 27.1 How accurate is TrendRadar today?

**Short answer:** **no tested point model has demonstrated the prespecified 0.10 percentage-point MAE improvement over the matured median on TR_LIQ250_BENCHMARK_V2.** *(Wording corrected 25 Nov 2026; the earlier sentence said that nothing measured beats the median.)*
- **The median's typical miss is 8.24 percentage points.**
- The learned point models scored directly on these rows (A1) were slightly worse; the best was PRICE_RIDGE at −0.019 pp.
- **Some diagnostic estimates are small and positive**, all far below the margin (listed after the table).
- **Hindsight ceilings:** the certified upper gain is 0.0581 pp for the primary C1 class and **0.0904986 pp for the clock-corrected primary C1 class**, both on recorded labels. Both are below 0.10 pp.

**Frame:**
- **Benchmark:** TR_LIQ250_BENCHMARK_V2 (freeze `2414b82a…`).
- **Horizon:** 20 regular NSE sessions. Entry at the **open of the first regular session after the origin**; exit at the **close of the 20th regular session**; simple return, exchange-basis labels (v2).
- **Universe:** the as-of liquid-250 roster.
- **Sample:** 407 weekly origins, 2019-01-07 to 2026-10-19 (all already inspected). 95,927 stock-dates issued; 95,893 with a recorded outcome.
- **Metric:** date-balanced MAE (stocks equal within a date, dates equal).

| Forecast | Measured MAE (pp) | Paired gain vs median (pp) [95% block CI] | Hindsight ceiling on gain (pp) | Prospective |
|---|---|---|---|---|
| **Matured median** (pooled median of outcomes known by the origin; about +0.45%) | **8.2362** | n/a | n/a | n/a |
| Zero return | 8.2400 | −0.004 [−0.041, +0.027] (median vs zero +0.004) | n/a | n/a |
| A1 PRICE_RIDGE (best measured learned model) | 8.2551 | **−0.019 [−0.060, +0.025]** | n/a | n/a |
| A1 ALL_RIDGE (53 features) | 8.2621 | −0.026 [−0.081, +0.028] | n/a | n/a |
| A1 STACK (ridge + trees) | 8.3545 | −0.118 [−0.385, +0.106] | n/a | n/a |
| C1: median + two ridges + disclosure events (convex, ±2 pp) | not measured (no fit was justified) | n/a | **0.0581** (recorded labels, certified); unresolved under worst-case proxy labels (0.1207) | n/a |
| C1 class with the members rebuilt on the regular-session clock (CLOCKFIX_R1) | **not measured** | n/a | **0.0904986** (recorded labels) | n/a |
| Any point-return forecast | n/a | n/a | n/a | **none exists.** The live studies are a ranking journal and the return-range study; their outcomes are sealed. |

**Small positive diagnostic estimates, preserved with their uncertainty.** None is a demonstrated 0.10 pp improvement, and their populations differ:

| Forecast | Comparator | Population | Gain of the forecast over the comparator (pp) [95% CI] | Source |
|---|---|---|---|---|
| Matured median | Zero return | TR_LIQ250_BENCHMARK_V2 rows | +0.004 [−0.027, +0.041] | BENCHMARK_VERIFICATION |
| Matured median + the cross-sectional part of the all-family ridge (each prediction's deviation from its date mean) | Matured median | TR_LIQ250_BENCHMARK_V2 rows | +0.008 [−0.000, +0.017] | AGG_ALL_SIGNALS_A1 |
| Four-arm objective × weighting challenger, best arm A4 (absolute simple-return loss, equal dates) | Historical median of the same rows (HIST_MEDIAN) | Earlier v18b replay rows (499-name store), **not** the v2 benchmark | ALL +0.052 [0.008, 0.081]; TOP250 +0.039 [0.006, 0.067]; every arm's upper bound below 0.10, margin excluded | RESEARCH_RECEIPT_BASELINE_RECON |
| Matured median tilted by one slope on the frozen ensemble rank | Matured median | v18b rows | ALL +0.0027 [−0.005, +0.011]; TOP250 +0.0009 [−0.007, +0.008] | §25 research note, 23 Nov |

Source: A1 `results.json` `3b56f599…`, C1 `certificate.json` `25e567a1…`, CLOCKFIX `headroom.json` `ca6a9cde…`.

**What an 8.24 pp miss means:**
- Suppose the median forecasts **+0.5%** for a stock over the next 20 sessions (about a month). On a typical date, the actual return lands about **8 points away** on average, e.g. −7.5% or +8.5%.
- **Half of all misses exceed 6.0 pp, 29% exceed 10 pp, and 7% exceed 20 pp.** In turbulent months, the average miss for the whole date ranged up to 38.9 pp (best date: 4.7 pp).
- A forecast that "beats the median by 0.10 pp" would shave about 1% off that typical miss. No measured or bounded candidate does.

### 27.2 The four questions, separately

| Question for a user | Baseline | Strongest measured result | Coverage | Evidence status | What would change the status |
|---|---|---|---|---|---|
| **Point return:** "What return should I expect over the next 20 sessions?" | Matured median, MAE 8.236 pp | No tested model has demonstrated the 0.10 pp improvement: best A1 model PRICE_RIDGE −0.019 pp on these rows; small positive diagnostics only (§27.1). Ceilings: 0.058 (primary C1 class) and 0.0904986 (clock-corrected primary C1 class), both on recorded labels | All 407 origins, 95,893 rows | **No demonstrated improvement over the median. Measured; bounded.** | A dated, stock-specific input expected to move forecasts by roughly 1.3 pp RMS in the right direction. This is a **planning estimate**, not a measured threshold (assumptions in §27.7). None is held or documented as obtainable (§27.4). |
| **Ranking:** "Which stocks are likely to do better than the others?" | Momentum 12-1, IC 0.031 [−0.008, +0.067]; PRICE_RIDGE IC 0.034 | **A1 STACK IC 0.052 [0.027, 0.082]**, Holm p 0.012: the only claim (exploratory, exposed dates). Over price-only it adds +0.018 [−0.006, +0.050], **not established**. Top-20 net of costs not established (momentum is as good). | 407 origins | **Exploratory historical claim; not confirmed prospectively.** | A prospective ranking record of STACK under its own registration, with fresh origins clearing its margin. A1 named this as the next justified step; it has not been registered. |
| **Probability of gain:** "How likely is this stock to be up in 20 sessions?" | Base rate, Brier 0.2497 | STACK_PROB Brier 0.2549 (worse); skill −0.005 [−0.012, +0.001] | 407 origins | **No skill.** | A model whose Brier skill over the base rate has a lower bound above 0 on fresh origins. No candidate is pending. |
| **Return range:** "What range of outcomes is plausible?" | The stock's own 3-year history | DIST_RISK_v1: +1.5% pinball (v13, p 0.002, coverage 90.1% / 50.1%; INCONCLUSIVE under its rule). Implied-vol range (OPT_A1): +1.08% [+0.69, +1.49] on F&O rows (Holm 0.067, not cleared). | DIST_RISK: all eligible stocks. RANGE_IV: F&O stocks (215 at the pilot). | **Two prospective studies running, both sealed.** DIST_RISK_v1 decision not before 14 Jun 2027 (26 counted weeks). RANGE_IV_v1 not before 2027-11-26 (52 counted weeks; 0 counted so far). | Their single registered decisions. The I03 review: read CALIBRATED / SUPERIOR as strong, and INCONCLUSIVE / UNDERPOWERED as uninformative. |

**The STACK figures reconciled** (all verified in the result files):

| Figure | Definition and sample | Source |
|---|---|---|
| **0.0518** [0.0275, 0.0818] | STACK = **mean of the two point predictions** (ALL_RIDGE, ALL_GBT); within-origin Spearman; 407 origins | AGG_ALL_SIGNALS_A1 `results.json` |
| **0.0544** [0.0288, 0.0847] | STACK = **equal-weight average of within-origin ranks** of the same two models; same 407 origins | `opt-a1/results.json` (STACK_A1) and `ens-rank-e1/results.json` (STACK): identical values |
| **0.0587** | ENS_FULL / ENS_DIVERSE (adds TCN, GRU, momentum); gain over the rank STACK +0.004, n.s. | ENS_RANK_E1 |
| **0.0327** [0.006, 0.062] | **STACK_OPT** (A1 + options features), on **251 origins from 2022-01-03** | SHP_A1 (comparator for the ownership family) |
| 0.04 (v1), 0.058 → 0.069 (19 Nov) | Different universes (499-name survivor store; PIT250) and earlier panels | §11, §12. **Not comparable** to the liquid-250 figures; no reconciliation is possible without rerunning them on v2 rows (not done) |

### 27.3 CLOCKFIX_R1 recorded (verified 25 Nov)

**Verification:**
- **Frozen spec:** verifies (`35768665…`; every input hash re-checked).
- **Reproduction:** the saved PRICE_RIDGE and ALL_RIDGE are reproduced **bit for bit** on all 95,927 issued rows.
- **Headroom artifact** (`ca6a9cde…`): 95,893 scored rows, 0 fallbacks.

**Recorded result:** the **upper gain of the corrected primary C1 class on recorded labels is 0.0904986 pp** (0.0580781 + mean D 0.0324205). **No corrected MAE was measured.** The gate closed the question before any corrected error was computed.

**Scope:** this does **not** replace the original C1 label-sensitivity results, which apply to the uncorrected members:
- documentary + provider-supported: 0.0796 primary, 0.0915 persistence;
- no proxy trusted: 0.1207 primary, 0.1364 persistence (unresolved under those label assumptions);
- the persistence variant certified at 0.0687.

Each would need its own calculation with the corrected members.

**For future researchers:** use the regular-session panel builder `build_regular_panel` in `tools/personal/clockfix_r1.py`. It:
1. chains every held exchange file with the original identities;
2. samples on regular sessions;
3. keeps missing bars missing.

The A1 panel (`bhavpanel.build_panel`) silently drops the returns of exchange sessions off the provider calendar. Worked traces (`clockfix-r1/description.json`):
- **RELIANCE 2019-04-08:** affected; mom63 0.2237 → 0.2032; D 0.113 pp.
- **RELIANCE 2023-06-12:** control; D 0.004 pp.

Receipt: `final-plan/CLOCKFIX_R1_20261125.md`.

### 27.4 Proposed next studies: decision table

**Kinds of closure:**
- **Failed test:** run, and the result was null or below margin.
- **Bound:** a mathematical ceiling below the margin, so no fit can help.
- **Inaccessible:** the input cannot be obtained with a verifiable vintage under present permissions.
- **Parked:** testable, but the expected evidence is too weak to justify a test.

| Family | Latest receipt | What was tested | Kind | Smallest new evidence that would reopen it |
|---|---|---|---|---|
| Earnings (as-filed results) | `ACCURACY_AUDIT.md` (v18b); `EARNINGS_PILOT.md` §13–14 (v11/v15) | Ranking IC uplift of 8 as-filed features (v11/v15: −0.0012 / −0.0020, FUTILE); point MSE in the replay (+0.055% relative vs a 0.10% margin, FUTILE after the price-basis audit) | **Failed test** | A different representation with its own registration, e.g. a true earnings surprise against point-in-time consensus. That needs analyst estimates (inaccessible below). |
| Issuer guidance | §25 guidance census; `TrendRadar_Guidance_Census_Gate0_2026-11-23.md` | Numeric revenue-guidance revisions on 400 equal-date draws: k = 6 (1 confirmed change) | **Bound** (U = 0.0647 pp ≤ 0.10) | Evidence that numeric guidance revisions are far more frequent than 6 in 400 issuer-weeks, e.g. a dated machine-readable guidance feed covering most of the roster |
| News and announcements | `NEURAL_AND_FEATURE_RESULTS.md` (v8/v8.1) | 513k NSE announcements, rule-tagged: event returns and rank features (+0.003 IC) | **Failed test** | A dated news source with issuer mapping verified on a sample, plus a mechanism not already covered by the v8 tags. GDELT is untested and **parked** (mapping unverified, low expected value). |
| Dated firm exposures × surprises (FX, RBI, Fed) | `LIQUID250_BENCHMARK_AND_SOURCE_DECISION_20261125.md`; `CANDIDATE_SCREEN_20261125.md` | FX exposure: only 32 of 594 issuers have any wording, and no dated FX-surprise series is held. RBI/FOMC: 46 / 23 independent events vs ≥ 155 needed | FX: **inaccessible**. Policy events: **bound / underpowered** | A vintaged firm-level exposure dataset (filed hedging or revenue-mix tables with dates) covering most of the roster |
| Insider, pledge and order events | `CANDIDATE_SCREEN_20261125.md`; `ORDER_AWARDS_FEASIBILITY_20261125.md`; `PROMOTER_PURCHASES_V23.md` | Union of the event families at a 2 pp cap: 0.087 pp; orders 0.0007 pp; promoter purchases underpowered | **Bound** | Amounts or event counts several times larger than held, e.g. attachments for the 89% of order records whose amount is unheld (the bound shows even that stays below 0.10) |
| C1 combination and larger ensembles | `POINT_COMBO_C1_20261125.md`; `CLOCKFIX_R1_20261125.md`; `ENS_RANK_E1_20261125.md`; `AGG_ALL_SIGNALS_A1_20261125.md` | C1 class certified (0.0581; 0.0905 with the clock fix). Point stacking (A1: worse). Ranking ensembles (+0.004 n.s.) | C1: **bound**. A1 point and ENS ranking: **failed tests** | New member forecasts with materially different information (not re-fits of held features), such that the C1 headroom formula (certified gain + mean D) could exceed 0.10 |
| Mutual-fund demand | `NEXT_SOURCE_MF_AND_ISSUANCE_20261125.md` | Rule verified (SEBI §5.1.1, 10 days); Nippon sample parsed; access probed at ten fund houses | **Inaccessible** (historical vintages unverifiable; HDFC refused with 403; script-only portals; flows not disclosed). Historical study **parked** | A prospective first-seen log of every fund house's monthly file, plus access to the refusing and script-only portals (or a licensed consolidated feed) |
| Net share issuance | `ISSUANCE_DECISION_20261125.md` | Provenance, vintages, an exact origin reconciliation (209 usable origins), corporate-action audit, power. External India series: 2013–2025 spread −0.17%/month [−0.85, +0.52] | **Parked** (weak expected evidence plus limited history; the exchange holds no pre-Sep-2021 quarterly counts) | A test-era India estimate with a positive lower bound (decisive), or an official timestamped pre-2021 quarterly share-count series |
| Analyst EPS revisions | `ANALYST_REVISIONS_ACCESS_DECISION_20261125.md` | Access only: no entitlement held. For point MAE, would need incremental correlation ~0.14 vs a realistic 0.04–0.07 | **Inaccessible** (licensed; owner spend); for point MAE also **bound** | An owner decision on a point-in-time vendor sample (LSEG I/B/E/S PIT or S&P CIQ Estimates PIT) for a **ranking** objective |

Every other idea without new evidence stays parked.

### 27.5 What the stock page shows vs the evidence

**Checked from the source and the safe aggregate files that feed the page:** `StockForecastPanel.tsx`, `ReplayPanel.tsx`, `app/forecast/service.py`, `context-studies.json`, and `replay-v18b/replay-summary.json` / `replay-example.json`. Live outcomes are not displayed and were not read.

| Element | How it is labelled | Distinguishable? |
|---|---|---|
| Dated example | INFY.NS, origin 2026-01-05, shown only on INFY's page: "HISTORICAL REPLAY, made on 2026-11-22 … not a forecast issued on that date and not part of the prospective journal" | Yes |
| Historical baseline | Replay section, "How far off were the predicted returns? (historical sample)"; forecasts named "Historical average (outcomes known at the date)", "Forecast of zero return", "Model with/without earnings" | Yes, but see the correction below |
| Experimental rank | "Where this stock ranks (research only)" … "a percentile … not an expected return, not a probability and not a price target" | Yes |
| Prospective range | "Likely range of the return … (experimental)", plus the evidence grade "recorded before the entry (prospective)", the range state, and "Outcomes … sealed … until its single confirmation decision (not before 14 June 2027)" | Yes |
| Overall | "Experimental research forecast. Not validated." and "No forecast of this workstation is validated …" | Yes |

**One overstatement to correct (proposed only; not changed here).**

**The problem:**
- The replay accuracy table heads its rows `"All eligible stocks"` and `"The 250 most traded"` (`ReplayPanel.tsx` line 19).
- Its figures (8.46 / 8.11 pp for the model without earnings) come from the **v18b replay of the 499-name current-survivor store**: provider-basis and panel-clock labels.
- The canonical benchmark is the as-of liquid-250 v2 (median 8.24 pp). A reader can take "The 250 most traded" to mean the benchmark population.

**Smallest correction:**
- **Labels:** change them to `"All eligible stocks of the 499-name store"` and `"The 250 most traded of the 499-name store"`. That is the wording the same component already uses in `UNI`, at line 43.
- **One sentence after `{a.accuracy.error_definition}`:** "These figures come from an earlier replay of today's 499-name store; the frozen point-in-time liquid-250 benchmark (TR_LIQ250_BENCHMARK_V2, same 407 dates) gives a historical-median miss of 8.24 pp."

**Optional, lower priority:** "Likely range" could read "Estimated range". The historical coverage (90.1% at the 90% level) supports the wording, but the range is unconfirmed prospectively.

### 27.6 The owner's Friday checklist (from the installed configuration; 27 Nov 2026 is the first natural run)

**DIST_RISK_v1, automatic** (also refreshes data and the ranking journal):
1. **Installed and loaded:** LaunchAgent `com.trendradar.weekly-refresh` (`~/Library/LaunchAgents/com.trendradar.weekly-refresh.plist`, sha `c1ba374d…`). It runs `caffeinate -i …/tools/personal/scheduled_refresh.py` every **Friday 18:30**; the Mac's time zone is Asia/Kolkata.
   - Status 25 Nov: loaded, not running, **runs = 0**, next run 2026-11-27 18:30 IST.
   - Check with `backend/.venv312/bin/python tools/personal/schedule_install.py status`.
2. **Window:**
   - **Opens** when the Friday session is final (**16:00 IST**).
   - **Latest start** is **06:30 IST Monday**: the 09:15 open minus a 45-minute margin minus a 120-minute run budget.
   - **Record deadline:** 08:30 IST Monday, 45 minutes before the entry open.
   - **If the Mac sleeps:** launchd starts the job on wake and the same window decides.
   - **If Friday is an exchange holiday:** Thursday is the scheduled origin. A missing Friday price file is a data gap and never makes Thursday count.
3. **Missed issue:** outside the window the run is **MISSED**. Nothing is fetched, recorded or backdated, and each closed origin gets one `ORIGIN_MISSED` line in `private-data/research/scheduled-refresh-log.ndjson`. The operations receipt is `shadow_run.py ops` or the Forecasts page's Operations panel.
   - **If the fit cannot be verified:** the range abstains as `FIT_PROVENANCE_UNVERIFIED` and the refresh note shows `RANGE NOT ISSUED`.
4. **What to do:** keep the Mac on power, or let it wake by Monday 06:30 IST. Afterwards, glance at the operations receipt. **Do not** open the journal outcomes, which are sealed.

**RANGE_IV_v1, manual** (not in the refresh; adding it was denied by permission, and `refresh_all.py` has no RANGE_IV step):
1. After the Friday session's CM **and** F&O bhavcopies are published (evening IST) and **before Monday 09:15 IST**, run in order:
   1. `backend/.venv312/bin/python tools/personal/range_iv_shadow.py emit`
   2. `… score`
   3. `… status`
2. **Counting rule (registration `dbd0e44a…`):** only the last regular session of each ISO week counts, and only when written after both files are published and before the next 09:15 IST open.
   - **Later records:** kept as **LATE**, never counted.
   - **Midweek or pilot records:** kept, never counted.
   - **A missed Friday:** no record and no backfill. It shows only as an absent origin; status lists the counted origins, and RANGE_IV has no separate missed log.
3. **Status 25 Nov:** one pilot origin (2026-11-23, PILOT_MIDWEEK, 215 records), **0 of 52** counted, 0 outcomes. Evaluation is not before 2027-11-26.
4. **Never** run `emit` before the Friday close. I emitted nothing and changed neither schedule.

### 27.7 Recommendation

**Pause new point-model experiments.**

**Why:**
- Every held input family, their combinations, and the regular-session rebuild are now either failed tests or bounded below the 0.10 pp margin on the frozen benchmark.
- The remaining sources are inaccessible or carry weak expected evidence.

**The named dependency that would lift the pause:** the owner obtaining a **point-in-time, dated, stock-specific input expected to move liquid-250 forecasts by roughly 1.3 pp RMS in the right direction**.
- **This is a planning estimate**, not a measured threshold.
- **Its assumptions:** absolute errors around the median follow a Laplace distribution with scale b = 8.24 pp. Each row's forecast shift equals the true offset of its conditional centre, so its direction and size are correct. Under those, the MAE gain is about δ²/(2b), and 0.10 pp needs δ ≈ √(2 × 8.24 × 0.10) ≈ 1.28 pp RMS across rows.
- **What would change the number:** the estimate depends on the density of errors near the centre, which is assumed, not measured. Noisy or partly wrong shifts help less than correct ones, so a real input would need to carry more information than this figure suggests.
- The only documented candidate is **point-in-time analyst estimate revisions**: a licensed vendor sample under an ADR-FC-01 / spend decision.
- On present evidence even that targets **ranking** (an expected point gain of 0.009–0.026 pp), not point MAE.

**Until then, effort goes to:**
- the two running prospective range studies (DIST_RISK_v1, RANGE_IV_v1), including the manual RANGE_IV Friday steps;
- optionally, registering the prospective STACK ranking record that A1 named. That is a ranking study, not a point-model experiment.

## 28. Breakthrough cycle 1, 25 Nov 2026 (owner's breakthrough mandate): increments do not combine

**Full record:** `docs/forecasting/breakthrough/` (`BREAKTHROUGH_MASTER_REPORT.md`, `RESEARCH_CROSSWALK.md`, `research_inventory.json`, `MISSING_INFORMATION_MAP.md`, `SOURCE_CANDIDATES.csv`, `NEXT_DECISIONS.md`, `INTEGRATION_AND_VERIFICATION.md`, `BREAKTHROUGH_PROGRESS.md`).

**Preservation:** a local checkpoint (git bundle, 2,320 changed or untracked files, opaque journals) was restore-tested 2,320/2,320. It sits on the same disk, so an external copy is still needed.

**What was combined:** 11 saved out-of-sample experts on TR_LIQ250_BENCHMARK_V2 (protocol `1e65dacd…`, amendment 1 `bb63ffce…` after an independent review that found no leakage).

**Results (exploratory historical; every candidate is futile, i.e. its one-sided upper bound is below +0.10):**

| Candidate | Gain vs median (pp) |
|---|---|
| W1, cross-sectional LAD stack | +0.0001 |
| W1, scale-free | +0.0034 |
| W3, residual absolute-loss tree | +0.0032 |
| W2, adding market timing | −0.137 |
| W4, volatility-gated | −0.035 |
| Hindsight ceiling of the stack class | 0.063 |

**Why they don't combine:** the experts are redundant within families (ridges 0.60–1.00). Diversity exists only across families, and every family is weak (rank IC 0.02–0.05).

**What +0.10 pp would need (rank-copula hindsight curve on actual labels):** a stock-specific signal with **rank IC ≈ 0.20**. A planted IC 0.20 signal fed through the same stack is recovered at +0.088 pp, so the method works and information is the binding constraint.

**No product change.**

**Next:** see NEXT_DECISIONS. Owner blockers: the external backup destination, and a PIT analyst-estimates spend decision (realistic value is for ranking).

**Cycle 2 (25 Nov 2026): STACK_FWD_v1 registered and pipeline-tested; SLB probe partial.**
- **Registration:** `docs/forecasting/preregistration-stack-fwd-v1.json` (`df8078d7…`). Evaluated once after 156 counted weekly origins, not before 2029-11-26; power 0.61 at a true IC of 0.05.
- **Tool and journal:** `tools/personal/stack_fwd.py`, with its own journal at `private-data/research/stack-fwd/`.
- **Pipeline test:** origin 2026-11-20 gave 241 records, graded LATE (not counted); the hash chain verifies.
- **Weekly manual step:** after the Friday refresh finishes **and after the RANGE_IV_v1 emit** (which fetches the exchange files), and before Monday 09:15 IST, run `stack_fwd.py emit`. *(Order corrected in the closure audit; emit now refuses stale inputs.)*
- **SLB:** the public archives exist, but the report key and fields are unresolved.

**Cycle 3 (25 Nov 2026): securities lending FUTILE; credit ratings PARKED.**
- **Securities lending:** the public SLB files were resolved and downloaded (814 files; open positions on 70.8% of rows, fee on 20.4%). SLB_A1 (protocol `859d3925…`): overlay +0.0021 IC, upper bound 0.0050 < 0.010, so FUTILE. Univariate −SI IC +0.020 (redundant with options).
- **Credit ratings:** 4,392 disclosures, 89% without readable direction, 6 adverse events; PARKED.
- **State:** every ₹0 branch tested so far is closed, futile or parked. *(Narrowed in the closure audit: four free leads remain untested, and SLB fee features are untested; see `breakthrough/CLOSURE_AUDIT_20261125.md`.)* The rest needs the owner or calendar time.
- **Receipt:** `docs/forecasting/breakthrough/CYCLE3_SLB_AND_RATINGS.md`.

**Closure audit (25 Nov 2026, BR1–BR3; receipt `docs/forecasting/breakthrough/CLOSURE_AUDIT_20261125.md`):**
- **Expert alignment:** proven by reconstruction (tensor, SHP and A1 features bit-identical; permutation controls fail). No BR1 rerun needed.
- **BR1 cutoff:** 0 violations on 80,975 and 229,927 pairs, against reconstructed regular-session exits. Scope notes were added.
- **STACK_FWD_v1:** two defects fixed before the first eligible issue:
  - a partial issue could be counted (amendment 1, `09caca8f…`, hash-linked; v1 unchanged);
  - stale or missing inputs could produce an uncounted pilot or an empty counted issue (now refused).

  19/19 isolated tests pass.
- **Friday order:** refresh (automatic) → RANGE_IV_v1 emit → STACK_FWD_v1 emit.
- **Focused tests:** 175/175 pass. No product file changed.
- **Wording:** "exhausted" was narrowed to the tested scope; four free leads remain untested.

**Evening continuation (25 Nov 2026; receipt `docs/forecasting/breakthrough/CONTINUATION_20261125_EVENING.md`):**
- **STACK_FWD_v1 pre-issue:** durable isolated tests, 30/30. Two more defects were fixed before any prospective record; v1 and amendment 1 are unchanged:
  - **Issuer ids are not stable:** they are alphabetical ranks among the held files' identities, so the registered refit would have trained on mismatched issuers. Frozen ids are now mapped by symbol tag plus "trading at the origin", failing closed, and labels are re-keyed through the map.
  - **Concurrent runs** could fork the journal chain; a run lock was added.
- **Real-feature PIT truncation:** price features are identical. Sector-relative differences come mostly from post-cutoff renames (static sector labels, already disclosed). The 2026 residual is tiny (0.0036) and its cause is unidentified.
- **Leads:**
  - SLB fee: SLB_FEE_A1 FUTILE; univariate IC +0.029.
  - Procurement: STOP.
  - Power: PARKED.
  - Trade: BLOCKED.
  - GDELT: feasible in principle; needs the owner's OK for the transfer.
- **Tests:** focused 211/211 pass.
- **External backup:** plan written; still BLOCKED on a destination.

**Night closeout (25 Nov 2026):**
- **PIT closeout** (`breakthrough/EVENING_PIT_CLOSEOUT_20261125.md`):
  - Every truncation discrepancy is attributed exactly. At 2026-10-19 it is one renamed peer (ICICIPRULI→ICICILIFE, label Unknown in the full build). At 2023-06-12 it is 22 renamed issuers. A label swap reproduces 100% of both.
  - Post-cutoff perturbation leaves features bit-identical, so the computation is causal.
  - Frozen-model impact: negligible for a live issue (rank correlation 0.99996); material for 2023 history (0.865), because of today's static symbol/sector mapping, which has no dated vintage.
  - The id map and label re-key are hardened (39/39 isolated tests).
  - Contract unchanged; a v2 with alias-aware labels is proposed for the owner.
- **GDELT preflight** (`breakthrough/GDELT_PREFLIGHT_20261125.md`): STOP by frozen gates. Precision proxy 0.17, coverage 0.378, top-10 0.72. BigQuery was not queried (no authorised access); owner SQL provided.

**Post-night acceptance (25 Nov 2026; `breakthrough/POST_NIGHT_ACCEPTANCE_20261125.md`):**
- **State:** unchanged since the 20:49 receipt.
- **STACK_FWD tests:** 40/40 (sector-table provenance per issue added; method unchanged).
- **Historical STACK claim:** QUALIFIED. The sector table is a 7 Jun 2026 snapshot looked up by latest symbol, and stores are symbol-keyed.
- **v2 design study (outcome-blind):** a point-in-time symbol rule plus ETF exclusion changes live ranks negligibly (0.998) but worsens history without a dated sector table. No dated source was found (13 archive captures, none 2021–23). v2 NOT registered.
- **GDELT:** STOP preserved.
- **Friday 27 Nov:** pending.

**Free-data run (25–26 Nov 2026; `breakthrough/FREE_DATA_RUN_20261126.md`):**
- **Yahoo analyst revisions:** 211/225 roster names covered, no free history. Registered as forward-only **REV_FWD_v1** (`39da05a8…`); weekly manual `rev_fwd.py emit` after the RANGE_IV_v1 emit, before Mon 09:15 IST; tests 15/15.
- **Wikipedia attention (ATTN_A1):** FUTILE (univariate IC −0.0007).
- **NSE bulk/block deals:** STOP (2.6% reach).
- **Short selling:** STOP (sparse).
- **Point target:** still not reachable.

**26 Nov 2026 sync (`breakthrough/PERFORMANCE_AND_SYNC_20261126.md`):**
- **NSE data:** synced to 25 Nov.
- **Yahoo scan:** withheld (Yahoo NaN closes for 25 Nov at 00:20 IST).
- **Friday contingency:** if prices FAIL at 18:30, rerun `./trendradar refresh --yes-contact-yahoo` later inside the window.
- **First fresh origin (26 Oct):** STACK IC −0.065, momentum −0.146 (one date; no conclusion).

**26 Nov 2026 data pull (`breakthrough/DATA_PULL_20261126.md`):**
- **NSE inputs:** current to 25 Nov.
- **Insider-disclosure feed:** dead since ~1 May 2026. A1 INSIDER features have decayed to ≈ 0, which materially shifts STACK ranks (rank correlation 0.967, top-20 16/20). v1 is unchanged, and per-issue provenance is recorded.
- **Yahoo:** pending; a watcher retries until 10:00 IST.

**STACK_FWD_v2 (26 Nov 2026; `breakthrough/STACK_FWD_V2_20261126.md`):**
- **Design:** STACK without the dead INSIDER family. The announcement replacement isn't viable, and BSE returned 403.
- **Registration:** `2f26cada…`; tests 45/45.
- **Exploratory:** IC 0.0502 vs v1 0.0518.
- **Weekly step:** `stack_fwd_v2.py emit` after the v1 and REV emits.

