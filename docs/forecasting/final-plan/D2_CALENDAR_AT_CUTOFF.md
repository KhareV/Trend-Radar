# D2 at cutoff: does an issuer reporting calendar known before issue identify stocks whose 20-session range needs adjusting? (22 Nov 2026)

**Disposition: RETIRE the issuer-calendar residual-quantile adjustment (Stage B criterion B4 failed; Stage C was not run). The at-cutoff gap itself is real; what was not shown is that issuer-specific timing adds anything over a market-wide reporting season plus the fact that a stock has already filed.** Grade EXPLORATORY_HISTORICAL (2012–2026 was already exposed to v13, v17 and the d2check diagnostic). Nothing was journaled; the live issuance path, the weekly scheduler, `DIST_RISK_v1` and its confirmation contract (hash 26667e7d…), every earlier registration and the production UI are untouched. No network request, no paid data, no new collection.

Registration (frozen before any flag was built or scored): `docs/forecasting/preregistration-d2-calendar-at-cutoff-v1.json`, body hash **445e60eb1c630b6f551c95fa165aff395bb68670e7f6aef1ccf8d3282e8e43dc** (the runner refuses to start if the file does not match its own hash). Code: `backend/app/forecast/reportcal.py` (pure functions), `tools/personal/d2_calendar.py` (stages 0, A, B), `backend/tests/test_reportcal.py` (19 tests, 16 of 16 mutants killed). Results: `private-data/research/d2cal/`.

## 0. Reconciliation with the owner handoff of 22 Nov 2026
| Handoff statement | Check against the files | Result |
|---|---|---|
| Dossier copy matches the earlier upload, SHA-256 starts b7ec911d | `TrendRadar_Research_Decision_Dossier.md` = b7ec911d4d4044df5181a5ea4b098e1cba2e62501f38c0fc06d1c5aec819ca75 | confirmed (the earlier upload itself was not available to compare) |
| §9 spec, script and results exist under the d2check scratchpad | found; preserved with hashes (table below) | confirmed |
| Historical reproduction matched the incumbent aggregates | `d2check.py` re-run unchanged from a copy: `d2check-results.json`, `rows-ALL.json`, `rows-PIT250.json` are byte-identical to the saved ones; v13 check 0.0 (ALL) and 2.6e-16 (PIT250) | confirmed |
| 715 origins per universe; 457 / 431 qualifying | reproduced again by the new code (stage 0): class counts identical in both universes, 457 / 431 qualifying, coverage means within 1e-9 | confirmed |
| Event-row coverage 46.45% / 51.35% (ALL), 47.06% / 51.97% (liquid 250); differences −3.55, −2.94, −2.67, −1.94 pp from nominal; gaps −4.90 and −4.91 pp | recomputed from the saved results: 46.45 / 51.35, 47.06 / 51.97; −3.55 / −2.94 (50%), −2.67 / −1.94 (90%); gaps −4.899 and −4.906 | arithmetic confirmed |
| UNKNOWN = 226,124 of 404,845 (55.9%) and 37,692 of 149,892 (25.1%) | class counts sum to 404,845 and 149,892; shares 55.85% and 25.15% | confirmed; they are table-wide denominators, as the handoff says |
| "The original ~39% mixed-season inference overstated the miss" | measured event coverage is 46.5% / 47.1% | consistent |
| Actual disclosure dates are ex post | yes: used here on the LABEL side only | handled (section 2) |
| Population: current-name issuers in the filing store | the results store has 533 symbols; of the 404,845 ALL rows in the primary window, **56.4% have no prior (NO_PRIOR)** and 43.6% have one; for PIT250, 25.9% have none | the finding describes the covered issuer intersection only |
| Gaussian headroom 0.10–0.24%, power in 9–11 quarters | planning illustrations in the handoff; not re-derived here | not used for any decision |

**Defect found while reconciling (not in the handoff): the older results listing has a hole.** The 2022-06-30 quarter is missing for about 70 issuers that have the quarters on both sides (355 issuers against about 410 and 423 in the neighbouring quarters). Under the §9 label rule a window containing such an issuer's real release would be called NONE. This study adds a **HOLE** label class (excluded from event and non-event groups) and a predictor-side **NO_PRIOR** class. In the primary window 3,246 ALL rows and 1,664 PIT250 rows are HOLE; the original rule, used only for the reproduction, still gives 121,985 / 76,609 NONE.

**Eligibility rules that look to both sides of the origin.** Audited: (a) the §9 label rule UNKNOWN ("a disclosure within 200 sessions before and after") looks both ways; it is used on the label side only and is replaced on the predictor side by an as-of NO_PRIOR mask. (b) The incumbent's `clean` mask excludes a row when any |return| exceeds the cap in sessions t−20…t+21 (`riskfeat.targets`), so it looks 21 sessions forward; it is part of the frozen incumbent (v13/v17), identical for flagged and unflagged rows, and was not changed (a limit: not tested whether corporate-action-heavy windows differ between the groups). (c) The incumbent's universe (`eligible`, PIT250) is built from trailing windows only (as-of). No ±400-session rule exists in these paths.

**Related records.** The v24 India VIX futility annotation the handoff asked for is added in `INDIA_VIX_RANGE_V24.md` (dated population note; the registration file is untouched). `DIST_RISK_v1` is independent of this study.

## 1. Recovered and frozen reference (previously inspected development data)
| Artifact | sha256 |
|---|---|
| `d2check/spec.json` (frozen 22 Nov 2026 before any coverage was computed) | 3399174ce37f5ba2a6170151dd53778eab06e05170cd90cd52eefd4b5d2f864d |
| `d2check/d2check.py` | 19b78b6868fd9162aa2f7ca9552078fc7ed12e8ed8c1261a6322ef4ed435cd55 |
| `d2check/d2check-results.json` | 8268654a766b0105e56b9bba1e6cbcfe123cdfedcfab524aea65f058e4fba5e2 |
| `rows-ALL.json` / `rows-PIT250.json` | 235a5b46… / 2453dbc9… |
Copies: `private-data/research/d2cal/recovered/` (originals) and `d2cal/rerun/` (the unchanged script re-run, identical outputs). Scratch origin: `/private/tmp/claude-501/…/96160c0b-…/scratchpad/d2check/`. The sample (2013-01 to 2024-08, 715 origins per universe) is labelled **previously inspected development data**.

## 2. Design as executed (see the registration for the full text)
* **Grid.** The v17 origins are the FIRST session of each ISO week (942 Mondays, 59 Tuesdays of 1,001 weekly origins since 2007); cutoff 15:30 IST that session, entry 09:15 next session, exit 15:30 on t+20. The live policy issues after the Friday close for a Monday entry, so the historical grid has its cutoff about four calendar days later relative to the reporting calendar. Primary analysis on the historical grid (it is what reproduces the incumbent); the flag diagnostics were also computed on a Friday-cutoff grid (section 4). An outcome evaluation on the Friday grid was NOT_RUN (it needs a different incumbent derivation).
* **Predictor (at cutoff).** Only first disclosures stamped at or before 15:30 IST on the origin session are read. For each calendar quarter end E that could report in the window: if E's first disclosure had already arrived it is resolved (cannot fire again); otherwise the predicted date is E plus last year's lag of the same issuer for the same quarter (a single fixed prior). **F1** if a predicted date falls inside [date(t+1), date(t+20)] (delta 0 days, frozen), **F0** if every non-resolved quarter has a prior and none falls inside, **NP** if a prior is missing (new listing, missing history, hole, off-calendar period) — NP is never counted as "no event". Comparators: **C2** = the same with the MEDIAN lag of all issuers for E minus one year plus the same resolved rule; **C0** = the v17 calendar season.
* **Label side (scoring only).** INSIDE / PRE_ENTRY / AMBIGUOUS / NONE / UNKNOWN as in §9, plus HOLE. All 100% of stamps carry a time of day, so AMBIGUOUS is empty; 60.7% of filings are after 15:30. PRE_ENTRY (reaction already in the entry price) is reported separately.
* **Sources.** Older results listing for period ends to 2024-12-31 (357–491 issuers per quarter 2018–2024) and the integrated-filing list for period ends from 2025-03-31 (467–494). **The two sources share no period end**, so duplicates, fiscal dates and time zones could not be cross-checked on overlapping periods (a recorded limit); the 2025-03-31 quarter (467) is below both neighbours (491 and 480). All timestamps are IST wall-clock. Primary window: t+20 on or before 2024-09-30 (no source transition inside any label); later segment (2024-10 to 2026-03) reported separately and unable to change a verdict.

## 3. Timing and causality tests
* `test_reportcal.py` (19 tests): 15:30 arrival boundary, the already-filed (resolved) rule, post-cutoff stamps ignored (deleted, moved ±30 and +400 days), a missing prior is NP and never F0, the market comparator reads only arrived filings and needs 30 issuers, window edges and delta exact to the day, label timing classes (cutoff, entry open, intraday), the HOLE rule, first-disclosure selection (earliest stamp, revisions and lags over 200 days ignored), 29 February. Mutation check: 16 mutants (arrival `<`, no resolved rule, market lag reading the future, NP folded into F0, no holes, hole needing only one neighbour, UNKNOWN ignoring either side, both window edges, revisions counted, lag cap, wrong prior year, prediction sign and source) all killed after five weak tests were strengthened. Two harness defects were found and fixed along the way: a stale bytecode cache from a same-length mutant made the unmutated suite look broken, and a restore from an outdated backup briefly overwrote `reportcal.py`; the file was re-created and its hash matches the executed version (0a83043a…), and all three stages were then re-run on the final tree with byte-identical outputs.
* **Real-data invariance (N2):** for 60 random origins and every ticker, deleting every post-cutoff filing, and separately shifting every post-cutoff stamp by +30 days, changed **0 of 271,200** flag evaluations.
* **Isolation:** the study writes only under `private-data/research/d2cal/` and `docs/`; it imports no journal, shadow or scheduler module and calls no network function.

## 4. Stage A (return-blind): flag quality against the actual filing label
Primary window, origins with enough rows: ALL 606 / PIT250 606; rows with a verifiable label and a prior: 172,260 of 174,209 (ALL, availability 98.9%) and 108,693 of 109,757 (PIT250, 99.0%).
| | ALL | PIT250 |
|---|---|---|
| precision P(INSIDE given F1) / P(INSIDE given F0) | 0.748 / 0.192 | 0.757 / 0.188 |
| precision gap (criterion ≥ 0.45, lower bound ≥ 0.35) | **0.504** [0.450, 0.547] | **0.515** [0.458, 0.561] |
| recall / false-alarm rate / informedness J | 0.563 / 0.116 / 0.421 | 0.585 / 0.114 / 0.442 |
| market-lag comparator C2: J | 0.217 | 0.226 |
| J(F) − J(C2) (criterion ≥ 0.05, lower bound > 0) | **+0.205** [0.158, 0.243] | **+0.216** [0.170, 0.256] |
| permuted-flag control J (|J| ≤ 0.02) | 0.000 | 0.000 |
| F1 rows whose reaction was already in the entry price (PRE_ENTRY) | 1.8% [1.2, 2.4] | 1.4% [1.0, 1.9] |
| median / 90th percentile absolute date error on F1 INSIDE rows | 4 / 13 days | 4 / 13 days |
| F1 INSIDE rows within 1 day of a window edge; missed events within 3 days of an edge | 8.6%; 36% | 8.8%; 36% |
**Gate A: PASS in both universes (A1–A6).** By year the informedness of F rose from about 0.24–0.31 (2016–2020) to 0.54–0.64 (2021–2024), always above C2's. The delta sensitivity (return-blind): delta 3 gives J 0.455, delta 7 gives 0.480 (more recall, more false alarms), the frozen delta 0 was kept. **Grid:** historical first-session grid gap 0.496 / J 0.414; Friday-cutoff grid gap 0.474 / J 0.397 on the same store population: discrimination under the live Friday policy is nearly the same. The later segment (2024-10 to 2026-03, 75 origins) is better still (gap 0.65, J 0.60); its priors come from the older listing. The season comparator C0 flags 86% of events but also 55% of non-events (precision 0.42 in season, 0.12 out). (A first run printed nonsense for the descriptive C0 table because of a bitwise inversion of a Python bool; fixed and re-run, all other outputs byte-identical.)

## 5. Stage B (frozen incumbent D_RISK on the rows flagged at issuance; nothing fitted)
Population: rows with F1 or F0 (the deployable, at-cutoff population; label not required), origins with at least 10 of each: **409 (ALL) and 386 (PIT250)** of 606, 2013-01-28 to 2024-08, mean rows per origin F1 114 / F0 177 (ALL) and 75 / 108 (PIT250). Rows by class in the primary window: ALL F1 46,988, F0 129,723, NP 228,134 (of 404,845); PIT250 F1 29,661, F0 81,413, NP 38,818 (of 149,892).
| central 50% coverage | ALL | PIT250 |
|---|---|---|
| F1 (flagged at issuance) | 46.20% | 46.50% |
| F0 | 50.35% | 50.73% |
| nominal shortfall of F1 | −3.80 pp | −3.50 pp |
| **gap F1 − F0 (B1: upper bound < −1.5 pp)** | **−4.15 pp [−5.21, −3.03]** | **−4.24 pp [−5.23, −2.95]** |
| 90% coverage gap | −3.20 [−3.75, −2.51] | −2.99 [−3.60, −2.06] |
| below 5% / above 95% gap | +1.37 / +1.83 pp | +1.28 / +1.72 pp |
| first half / second half (B2) | −4.38 / −3.92 | −4.17 / −4.31 |
| permuted flags N1 (B3: interval includes 0) | −0.01 [−0.05, +0.04] | −0.03 [−0.09, +0.04] |
| stratified by origin × volatility × liquidity / issuer-demeaned (B5: both ≤ −1.0 pp) | −3.95 / −4.19 | −4.67 / −4.26 |
| low / high lagged-volatility tercile | −4.54 / −4.16 | −4.48 / −3.20 |
| 47 calendar-quarter clusters: mean, share negative, SD | −4.14 pp, 91%, 3.6 pp | −4.26 pp, 87%, 3.9 pp |
| in-season / out-of-season origins | −4.24 / −3.62 | −4.64 / −1.62 (interval includes 0, 51 origins) |
| NP rows c50 (context) | 48.7% | 49.5% |
| **B4: gap(F) − gap(C2) on the same origins (upper bound must be < 0)** | **+2.66 pp [+1.39, +3.95]** (131 origins) | **+1.80 pp [+0.25, +3.25]** (123 origins) |
**Gate B: B1, B2, B3, B5 pass; B4 FAILS in both universes, so the registered verdict is FAIL and Stage C (the treatments, the primary endpoint and the guardrails) was not run.** The ex-post gap of the earlier diagnostic was −4.9 pp; the at-cutoff flag recovers about 85% of it, so the handoff's expectation that the at-cutoff gap would be smaller is borne out only modestly. B4: on the origins where the market-lag flag can split the rows into two groups of at least 10 (about a third of the origins), that flag's coverage gap is **−7.5 pp (ALL) / −7.8 pp (PIT250)**, larger than the issuer flag's gap on the same origins (about −4.9 pp ALL, −6.0 pp PIT250, from the paired differences). The common calendar plus "has this stock already filed?" separates under-covered from well-covered stocks at least as well as issuer-specific timing; the issuer prior is better at identifying who reports inside the window (section 4) but not at identifying who is mis-covered.

## 6. What this does and does not establish
* Established on exposed history, in the covered issuer intersection (43.6% of ALL rows, 74.0% of PIT250 rows have a prior): the price-only range is about 4 pp too narrow at the central 50% (90%: 3 pp) for stocks the at-cutoff calendar flags, against stocks it does not flag, same week, robust to half, stratum, issuer, volatility tercile and calendar quarter; it is absent from permuted flags; reconstructing the flag needs nothing after the cutoff (0 of 271,200 changed).
* Not established: any improvement from adjusting the range (nothing was fitted); that issuer timing adds anything over the common calendar and the filed/not-filed fact (B4 says it does not on the origins where this can be tested); anything about stocks outside the filing store, about the Friday policy's outcome coverage (NOT_RUN), or about 2025–26 outcomes in the primary decision.
* No claim of better point returns, downside protection or trading performance follows from a range study.

## 7. Recommendation and reopen triggers
**RETIRE** the issuer-calendar residual-quantile adjustment as specified (and Stage C with it). Not IMPROVE_THE_SOURCE: prior availability is 98.9% where a label exists, the flag is reconstructible from past information and invariant to later filings, the Friday grid behaves like the historical grid. Not PROPOSE_PROSPECTIVE_CONFIRMATION: a gate failed. The one observation worth keeping is a different, unregistered treatment variable, a **filed / not-yet-filed reporting-status** adjustment (C2-type), whose gap on the splittable origins is larger than the issuer flag's. It has been seen in the outcome data of this study, so any design built on it needs an independent sample or a prospective stream and a new registration with its own power computation; none was created (stop before creating one). The quarter-cluster SD of the gap (3.6–3.9 pp) puts the detection of a gap of this size at about five calendar quarters, but showing that a fix closes it is a longer horizon (the handoff's 9–11 quarters for ±4 pp equivalence was not re-derived here). Reopen if: an independent development sample or the broader traded-universe panel with an extended filing store confirms the C2-type gap, or the owner asks for a no-claim reporting-status comparator.

## 8. Hashes and reproduction
| File | sha256 |
|---|---|
| registration `preregistration-d2-calendar-at-cutoff-v1.json` body | 445e60eb1c630b6f551c95fa165aff395bb68670e7f6aef1ccf8d3282e8e43dc (file f6ba8b36…) |
| `tools/personal/d2_calendar.py` | 4d2204b4158adcc94db482a4e15815039f88fdc75f0419b64ae218d89ebec0cb (before this record; the file is the executed version) |
| `backend/app/forecast/reportcal.py` | 0a83043ab830dbf78507b9a8eadf03cf57b6a3449675fcae359c74862adf1d4b |
| `backend/tests/test_reportcal.py` | 19 tests (incl. the isolation check: no journal, scheduler or network import, no journal-writing call, writes only under `d2cal`) |
| `d2cal/stage0-reproduction.json` | cc44d6ba7c5aa7964c8ad7dd6efe2046b095745d893e1a1573a8f7fa59e0fcdc |
| `d2cal/stageA-results.json` / `stageA-verdict.json` | 3d65dce4a74b3c80708e67dd0585a1febe2f73e99e8a315c1fea1fe9e8bc6da5 / 7336be658fe48276e06af6ed3e92fe51053eaa077f4c8e85d962c9ef43ee9d92 |
| `d2cal/stageB-results.json` / `stageB-verdict.json` | b17944b4cf889aa60c650f7c8293299467586696a8bfa281e91e8a9847d2adea / 631a4ddf29e63c1ecc935bc612ad1dc34bc8d0cdc749902751153f114882fc83 |
Reproduce (about 2 minutes each, local files only): `backend/.venv312/bin/python tools/personal/d2_calendar.py --stage 0`, then `--stage A`, then `--stage B` (each refuses to run if the registration hash or the previous verdict does not match). NOT_RUN: Stage C, the Friday-grid outcome evaluation, hosted CI, the full backend and frontend gates for this change (only focused tests were run; the study adds no product code).
