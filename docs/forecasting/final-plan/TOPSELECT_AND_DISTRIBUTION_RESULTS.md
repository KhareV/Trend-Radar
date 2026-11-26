# Top-selection, return-distribution and journal corrections (21 Nov 2026)

Status: **EXPLORATORY_HISTORICAL for every number below; no forecast of this workstation is validated; confirmation AWAITING_INDEPENDENT_OUTCOMES.** Mandate: owner instruction "autonomous forecasting research and local product delivery" (21 Nov 2026), under the existing forecasting mandate and the news amendment. Engineering status and predictive status are reported separately in section 8.

## 1. Starting point, verified from code and saved results (not from progress messages)
| Fact | Evidence |
|---|---|
| Full backend suite on the frozen tree before this work | 3,722 collected, 3,722 passed, 0 failed/errors/skipped, source unchanged, four groups exit 0 (run 19:00-19:30 IST, output in the session scratchpad) |
| Earnings study | 19,588 manifest rows (17,939 documents); F38E minus F30 -0.0012 / -0.0020 RankIC; FUTILE in all three variants (EARNINGS_PILOT.md sections 10-11) |
| Five `EARN_F38E_v1` records | origin 2026-11-19, `written_utc` 2026-11-21T13:24Z (after the 20 Nov entry close), `earnings_matched_share_of_eligible` 0.0 (no eligible stock had any earnings feature), grade `SHADOW_ENTRY_KNOWN`: no earnings information and not prospective (section 6) |
| 2025-26 earnings gap | the exchange filing-list endpoint returns no quarter after 31-Dec-2024 (EARNINGS_PILOT.md section 12) |
| Eligibility look-ahead audit (`panelfeat.compute`) | eligibility = a close today, at least `LOOKBACK - 3` trailing bars, a trailing 63-session median traded value above the floor and no trailing big-move flag: every term is a trailing window, so no later observation admits or removes a stock; PIT250 is the as-of top 250 by that trailing median. Training rows whose label is missing (ended listings) are dropped, which makes the TRAINING set survivor-conditioned even on the PIT panel (evaluation keeps unresolved names visible, 0.1-0.2% of picks) |

## 2. Target ledger (the "H20" ambiguity, resolved by versioning)
| Id | Definition | Used by |
|---|---|---|
| `Y_CC_v1` | adjusted close(t+1) to close(t+1+H) | training label, per-origin rank IC, `shadow.score_matured`, every price-candidate journal record (`longrun.Study.label`, `hindcast.label_cc`) |
| `Y_EXEC_v1` | exchange-adjusted open(t+1) to close(t+H) (simple return) | the executable simulator `execsim.py` (registered policy: enter at the next open, exit at the close of the 20th session), the decile and top-20 diagnostics |
| `Y_EXEC_LOG_v1` | log of `Y_EXEC_v1` | the return-distribution study v13 and the distribution journal |
For H = 20 the two windows differ in entry price (close versus open of session t+1) and in exit (session t+21 versus t+20). Every new record states its `target_version`; outcomes carry the version of the record they score.

## 3. Universes (coverage reconciled before comparing)
| Study | Panel | Securities | Notes |
|---|---|---|---|
| frozen ranking study, journal, live product, earnings v11 | `history-max` live store | 499 current names (487 eligible at the latest origin) | survivor-conditioned |
| PIT rescoring, sensitivity, v12, v13 | `pit/panel.npz` | about 2,260 including ended listings | universe ALL (mean 759 eligible per origin in v13; the v1 composite needs more history, so earlier tables with v1 finite had a median 551) and PIT250 (as-of top 250 by traded value); identity joins, dividends and terminal proceeds carry the defects of PIT_PANEL_AUDIT.md |
The earnings (499-name) and v12/v13 (PIT panel) results are therefore not directly comparable; none is compared across panels here.

## 4. Why better rank correlation gave a weaker top-20 (v12; pre-registered, `preregistration-long-v12-topselect.json`, hash `22ac8851...`)
Same frozen learners and features, three training targets, identical origins (773 weekly, 2012-2026), universes ALL and PIT250, picks chosen from the scores before any outcome is read, unresolved picks counted (0.1-0.2%).
| ALL (kept panel) | top-20 mean 20-session return | share of top 20 in the realised top decile (chance 10%) | share above the median | rank IC (exec target) | turnover per origin |
|---|---|---|---|---|---|
| v1 | 1.56% | 16.2% | 50.9% | +0.047 | 47% |
| 12-minus-1 momentum | 1.90% | 18.4% | 51.5% | +0.052 | 16% |
| ensemble, journal target (C0) | 1.44% | 8.5% | 56.9% | +0.094 | 43% |
| ensemble, executable target (E1) | 1.39% | 8.3% | 56.9% | +0.095 | 49% |
| ensemble, top-decile objective (T1) | 2.03% | 19.3% | 49.7% | -0.032 | 29% |
PIT250: v1 1.45%, momentum 1.58%, C0 1.26%, E1 1.18%, T1 1.27%; top-decile share 15.8 / 16.7 / 8.2 / 7.9 / 18.2%.
* **Diagnosis.** The ensemble's rank gain is real in the middle and bottom of the ranking (above-median hit rate 57% against 51%; worst decile -0.70% against -0.08%) but its top-20 contains few extreme winners (8.5% in the top decile, below the 10% that random picks give): an equal-weight top-20's mean is driven by the right tail, which the ensemble avoids.
* **Alignment (H12a) is excluded as the cause**: E1 minus C0 is -0.05 points (ALL) and -0.08 (PIT250) with a one-sided 95% upper bound of +0.09 / +0.03, below the registered +0.25-point margin.
* **Top objective (H12b)**: T1 minus momentum +0.13 points (p 0.34), minus v1 +0.47 (p 0.14) in ALL; in PIT250 T1 equals the control (+0.007) and is below v1 (-0.19) and momentum (-0.32). Executable net return at 25 lakh, 20 names, 10 bp: ALL kept T1 13.8%, momentum 12.3%, ensemble 10.0%, v1 9.3%; PIT250 kept T1 4.3% (worst), v1 9.0%, momentum 9.5%. T1's overall rank correlation is negative: it ranks only the top slice.
* **Registered verdicts: E1 INCONCLUSIVE, T1 INCONCLUSIVE** (neither supportive, neither futile against both incumbents in both universes). 12-minus-1 momentum remains the serious comparator: it ties or beats every learned arm on net executable return in the top-250 universe and turns over least.
* A 39-origin smoke run (stride 20, separate directory, flagged `MECHANICS_SMOKE_NOT_A_RESULT`) preceded the full run; nothing was changed after seeing it.

## 5. Named-stock return range (v13; pre-registered, `preregistration-long-v13-distribution.json`, hash `261221d4...`)
Target `Y_EXEC_LOG_v1`; models D_RISK (ridge risk-model scale x pooled standardised quantiles), D_EWMA, B_POOL, B_HIST (the stock's own trailing 3-year quantiles); 715 weekly origins 2013-01 to 2026-10, identical observations (about 745 stocks per origin in ALL, 247 in PIT250, 99.9% resolved), clean windows primary.
| | ALL | PIT250 |
|---|---|---|
| D_RISK minus B_HIST, mean pinball loss | +1.54% (p 0.002, better in 70% of weeks, 86% of years) | +1.63% (p 0.006; 61%; 79%) |
| 90% range coverage: D_RISK / B_HIST (nominal 90) | 90.1% / 88.5% | 90.1% / 88.3% |
| 50% range coverage | 50.1% / 49.8% | 50.4% / 49.5% |
| mean 90% width (log): D_RISK / B_HIST | 0.3854 / 0.3851 | 0.3537 / 0.3495 |
| D_RISK minus D_EWMA | +1.01% (p 0.0007) | +1.10% (p 0.0007) |
| median error against predicting zero (MAE) | -0.24% (p 0.999): no skill | -0.13% (p 0.94): no skill |
* **Registered verdict INCONCLUSIVE, not supportive**: criteria 1-4 passed (margin, p, shares, calibration) but criterion 5 (the range no wider than the history baseline's) failed by 0.08% (ALL) and 1.2% (PIT250). The criterion was badly specified: the history baseline's 90% range held only about 88% of outcomes, so it was narrower because it was under-covering; width should be compared at matched coverage. The rule was NOT changed after the result; a re-specified rule can only be registered for prospective records (candidate `DIST_RISK_v1`).
* **What is and is not supported (development data)**: a risk-scaled range that is close to nominal and a little sharper than a stock's own history; the ridge risk model adds to the EWMA scale; the middle of the range is not a direction forecast. Probability of an up move or of beating a benchmark remains UNAVAILABLE (registered separately; earlier calibration slope about 0.1).

## 6. Journal corrections (append-only; originals untouched)
Defects found by reading the code and the real ledger, repaired with regression tests (mutation-checked):
1. Outcomes hard-coded `PROSPECTIVE_SHADOW`, and `status` counted an outcome as prospective if its ORIGIN had any prospective record: the five earnings records share origin 2026-11-19 with 24 genuine records, so their outcomes would have counted. Now an outcome inherits the grade and candidate version of the prediction it scores and is counted only on its own grade.
2. Deduplication and outcome keys had no candidate version. Now `chain_key` = candidate version + origin + model + horizon (the original key form is kept when no candidate exists).
3. A ledger NOTE excluded an origin for every candidate; it may now be scoped to one candidate (`about_candidate_version`).
4. The earnings emitter wrote records even when no stock had an earnings feature. It now abstains (writes nothing, explicit `INSUFFICIENT_EARNINGS_COVERAGE`) below the registered 40 matched names.
5. A NOTE was appended (`shadow_run.py note`) for the five `EARN_F38E_v1` records: written after the entry close, zero earnings content, one distinct date at most; excluded from every evidence counter and score. Counters after the correction: price journal 47 records, 24 prospective, 1 distinct prospective origin, 0 outcomes; earnings candidate 5 records, 0 prospective, 0 distinct prospective origins. The derived display file lost its `earn_pct` values (derived from records with no earnings content; backup kept in the session scratchpad) and states the abstention.
6. New: distribution journal `distribution-forecasts.ndjson` / `distribution-outcomes.ndjson` (candidate `DIST_RISK_v1`): weights saved content-addressed and hashed into each record, reproduced after a restart from the file and the pinned panel, prospective only when written before the planned entry OPEN, explicit abstention (`TRAINING_UNAVAILABLE`, `INSUFFICIENT_COVERAGE`), outcomes keep missing entry or exit prices explicit.

## 7. Ranked queue of the next feasible experiments
1. **Prospective accrual** (no new code): every `./trendradar refresh` before an entry open adds one genuine origin for the ranking, risk and range candidates. The earliest informative checkpoint is 26 matured weekly origins; the first record's window matures 20 sessions after its entry. Highest information per unit of effort because it is the only evidence that can confirm anything.
2. **Register a matched-coverage width rule for the range forecast** before any prospective outcome is read (cheap, removes the one defect of v13); do not re-run v13 on the same prices to sign it off.
3. **Source for 2025-26 earnings**: an enumeration of the Integrated Filing iXBRL pages plus a new parser version; the only route to test earnings where the filings matter. Blocked by source discovery, not by modelling.
4. **A real content-bearing global event** (an official policy announcement with an extracted change and units, linked to a pre-forecast sector or issuer exposure): not started in this session; needs a source and exposure data (RBI archive NOT_RUN; GDELT blocked 429).
5. **Deflated Sharpe, Model Confidence Set and Mincer-Zarnowitz for the registered candidates**: NOT_RUN; only meaningful on prospective data.
Not proposed: more learners, further top-objective variants, momentum-plus-learner blends tuned on these prices (repeated tuning on the same prices is not a route to sign-off).

## 8. Status
Engineering: journal fixes, distribution journal, per-stock service and route, Forecasts-page lookup, stock-page panel and the Fed content pilot are implemented; the frozen release candidate passed the full backend suite (3,760/3,760) and the 33-gate frontend chain (33/33; one defect found by the chain and fixed first), and the real-data journey was verified in Chrome on the live app (FINAL_FORECASTING_HANDOFF.md section 16). Predictive: no candidate validated; ranking default stays frozen v1; earnings FUTILE; announcements and FOMC NOT_SUPPORTED; top-selection INCONCLUSIVE; return range INCONCLUSIVE (best development evidence of the session, calibrated, modest, no direction). Confirmation: AWAITING_INDEPENDENT_OUTCOMES.
