P16 independent quant/temporal/methodology audit. Read-only; scratch scripts are in /tmp/scr/audit_q/ (e1..e17, h.py harness). All paths below are under /Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/backend.

## 0. Caveats

**The tree changed while I audited it.** At 23:25-23:27 IST, service.py, contracts.py, registry.py, signals.py and lab_routes.py were rewritten by someone else. I re-read service.py, contracts.py, registry.py and stats.py after the edits, and line numbers below are post-edit. execution.py, evaluate.py, pit.py, portfolio.py, walkforward.py and costs.py were untouched since 21:07, so those findings are stable.

**Test result on the current tree.** `.venv312/bin/python -m pytest tests/test_lab_*_p16.py -q` gave 191 passed, 1 failed in 130 s. The failure is `test_lab_lifecycle_p16.py::test_hostile_or_inconsistent_specifications_are_refused[over2-TOO_MANY_CONFIGURATIONS]`. It is probably the mid-edit contracts.py, which now raises at the pydantic layer. The earlier run, before the edits, was 169 passed. The tree must be re-run once it is stable.

**Fixes already landed during my audit.**
- code_hash now covers archive.py, identity.py, market_contract.py and others (service.py:30).
- `_prior_exposure` was added (service.py:178).
- `_trial` now converts ValueError and similar into a FAILED record (service.py:372).
- Registry hash chain.
- Grid validation.

I verified what remains of each below.

## 1. Findings

### F1. HIGH (meets the CRITICAL "invalid shown as valid" definition when it occurs). A book that never held a position is a valid, selectable, "significant" result.

- **Where.** evaluate.py:130-137 builds an empty target when no signal exists (the book liquidates to cash). evaluate.py:258-263 (`primary`) and evaluate.py:190-197 (`metrics`) report TOTAL_RETURN, EXCESS_TOTAL_RETURN and max_drawdown as AVAILABLE for a flat-cash book. Only Sharpe is flagged ZERO_VOLATILITY.
- **No gate anywhere.** Nothing checks fills, exposure, or the fraction of skipped or empty decisions. The per-decision coverage `cov` is discarded at evaluate.py:130 for the paper path. `decision_counts` appears only in fold_details.
- **Reproducers.**
  - `/tmp/scr/audit_q/e3.py`: primary TOTAL_RETURN with `eligibility.include_listing_ids=[]`. Result: SELECTED_TEST_PENDING with validation_score 0.0, then TEST_EVALUATED with total_return AVAILABLE 0.0, 0 fills, `empty_target: 5` of 5, and max_drawdown AVAILABLE 0.0.
  - `/tmp/scr/audit_q/e7.py`: EXCESS_TOTAL_RETURN with a falling benchmark (-0.2% per day). The zero-fill book is selected with validation_score +0.0296 and `selected_p` 0.005. The test reports `primary_value` +0.0545, which is just -benchmark return. Exposure is 0.0.
  - `/tmp/scr/audit_q/e4.py`: a 6-session vendor outage for all names blanks momentum_12_1 for about 252 sessions. Every fold then has `empty_target` 3 of 3, total_return 0.0, and the trial is COMPLETED with validation_score 0.0 and SELECTED.
- **Same family.**
  - Warm-up folds with no signal average in as 0.0.
  - A late bar vendor (available_at past the 60-minute cutoff) also gives empty signals and liquidation.
  - If only one name has a signal, the book is 100% in that name, because weights are 1/len(chosen) and top_n is only a maximum.
- **Correct expected value.** A run with zero MARKET_FILLs, or exposure 0, or a fraction of empty or skipped decisions above a threshold, must report TOTAL_RETURN, EXCESS_TOTAL_RETURN and max_drawdown as UNDEFINED with reason `NEVER_INVESTED` or `INSUFFICIENT_COVERAGE`. The trial must be ineligible for selection and for the p-value family, and the UNDEFINED state must flow into `_trial.validation_score`. Distinguish "data absent, hold the book" (skipped) from "empty target, liquidate". Surface `cov` per decision and in aggregate.
- **Tests needed.**
  - Zero-fill run with TOTAL_RETURN and EXCESS_TOTAL_RETURN primaries yields no selection.
  - A falling benchmark does not make cash win.
  - Outage fold and warm-up fold: a trial with an undefined or low-coverage fold is not scored.
  - A minimum-breadth rule is exercised.

### F2. MEDIUM-HIGH. The held-out window is single-use per experiment, not per window, and the disclosure is partial.

- **Where.** service.py:178-194 (`_prior_exposure`), computed only at lock time (service.py:165). It is excluded from the manifest hash.
- **Reproducer.** `/tmp/scr/audit_q/e2b.py`, run on the current code.
  - A and B are both locked and searched before either is tested. B's manifest shows `prior_test_exposure: []` even though A's test consumed the same window first.
  - C registered after A and B (different seed, family and title) shows PREVIOUSLY_EXPOSED_WINDOW, but its test still runs.
  - After the test, `test_status` collapses to EVALUATED, and the exposure is not in the TEST record, `result_hash`, `compare()` or export.
  - Nothing adjusts p-values or Holm for cross-experiment reuse. `research_family` is free text, so `family_experiments` is evadable.
  - The check requires the same universe_id and benchmark_id, so a different benchmark on the same market is invisible.
- **Correct behaviour.** Compute exposure at test time, not only at lock. Key it on the archive fingerprint digest plus overlapping test sessions, regardless of universe or benchmark. Store it in the TEST payload (so it enters `result_hash`) and in compare and export. Either refuse a second test on an overlapping window, or add a mandatory label and a cross-experiment multiplicity count to the headline.
- **Test needed.** Lock A and B, test A, test B: B must show exposure at test time. Also a variant with a different benchmark.

### F3. MEDIUM-HIGH. The overlap correction is anti-conservative. Block length = overlap and HAC lag = overlap-1 do not control size.

- **Where.** evaluate.py:343-344 and 357, service.py:238-243 (`_block`), stats.py:206-233.
- **Maths.**
  - Labels of horizon H sampled every s sessions have triangular autocorrelation ρ_k = 1 - ks/H. For H = (q+1)s this is exactly the equal-weight MA(q) with ρ_l = (q+1-l)/(q+1).
  - The true long-run variance is q+1. Newey-West Bartlett with L=q gives 1 + 2Σ_{l=1..q}((q+1-l)/(q+1))², which is 2.75 for q=3 and 5.375 for q=7.
  - So the SE is understated by 17-18%.
  - A moving-block bootstrap with b = q+1 has the same Bartlett-type bias.
- **Reproducer.** `/tmp/scr/audit_q/e13.py` runs `stats.mean_pvalue_gt_zero` and `hac_mean` on simulated MA(q) series under a true null. Rejection rates at nominal 5% one-sided:

| n | q | block | bootstrap | HAC t > 1.645 |
|---|---|---|---|---|
| 12 | 3 | 4 | 18.5% | 18% |
| 20 | 3 | 4 | 13% | 14% |
| 30 | 3 | 4 | 13% | 13.5% |
| 40 | 7 | 8 | 14.5% | 14.5% |
| 80 | 3 | 5 | 9.7% | 10% |
| 160 | 3 | 6 | 9.7% | 11% |

  - The control cases are fine: iid n=20 gives 5.3% and iid n=80 gives 5.3%. The bias persists as n grows.
- **Fix.** Use a block of at least 2-3 times the overlap (or the bandwidth-optimal rule), or a rectangular kernel and lag q for a known MA(q) label structure. Alternatively, test on non-overlapping subsamples. Calibrate against a Monte-Carlo size test.
- **Test needed.** Monte-Carlo size under MA(q) at the production block and lag, asserting size ≤ ~6.5%.

### F4. MEDIUM. The Reality Check p-value is not about the selected trial.

- **Where.** service.py:401-407 and stats.py:271.
- **What happens.** `rc.best` is the argmax of mean pooled daily return. The selection is argmax of mean fold Sharpe. For SHARPE the RC is also on mean excess return, not Sharpe.
- **Reproducer.** `/tmp/scr/audit_q/e5.py`, random-walk worlds, SHARPE, top_n 1-6.
  - Seed 0: selected `t_3bca…` but `rc.best` is `t_182d…`, `rc.p` 0.527.
  - Seed 2: selected `t_7177…` but `rc.best` is `t_3bca…`.
  - Seeds 1, 3, 4, 5 happen to coincide.
- **Why it matters.** `compare()` publishes `reality_check_p` (service.py:619) as if it belonged to the selection. Since V_sel ≤ V_best, the selected trial's snooping-adjusted p is ≥ the reported RC p.
- **Fix.** Either compute the RC statistic in the primary metric's units, or report `best == selected`, or refuse the label. Report RC p as "for the best-mean candidate X".
- **Test needed.** Assert `rc.best == selected.trial_id` or an explicit mismatch flag.

### F5. MEDIUM. Dividend entitlement is revision-id-order dependent when a split and a dividend share a date.

- **Where.** execution.py:123 sorts actions by (effective_date, revision_id), and execution.py:131 reads `held.shares` after an earlier split in the loop has already multiplied them. corporate_actions.py documents terms as "cash per pre-action share".
- **Reproducer.** `/tmp/scr/audit_q/e8.py`, 100 shares, 2:1 split and a 5.0 dividend both on the same ex date.
  - Split revision id sorts first: dividends_net = 1000.
  - Dividend revision id sorts first: dividends_net = 500.
  - Correct per the documented terms: 500 either way.
- **Fix.** Snapshot entitled shares at the start of the session, before any split in that session.
- **Test needed.** The two id orders give identical cash.

### F6. MEDIUM. A corporate action with `available_at` = None is silently dropped from the realized world.

- **Where.** pit.py:198 (`r["available_at"] is not None and ...`). The archive allows null `available_at` for this kind (archive_contracts.py:42).
- **Reproducer.** `/tmp/scr/audit_q/e11.py`: SPL split archived with `available_at=None`.
  - With availability set: SPLIT_OR_BONUS event applied, total_return +0.30%.
  - With None: no event, total_return -7.5%, max_drawdown -7.7%. This is a phantom loss from raw prices halving on unchanged shares.
  - Nothing is flagged.
- **Correct behaviour.** The event happens regardless of when it was learned. Either apply it by ex_date, or raise `ACTION_AVAILABILITY_UNKNOWN` and block, as UNSUPPORTED_ACTION_TERMS already does.
- **Test needed.** An action with null `available_at` on a held name raises or blocks.

### F7. MEDIUM. Factor mode: a future corporate action removes a listing from earlier cross-sections.

- **Where.** pit.py:177-189 (`realized_bars(adjust=True)` is cached per segment) and evaluate.py:284-303 (`NO_ENTRY_BAR`).
- **Mechanism.** `reconstruct_as_known` refuses RIGHTS and MERGER once their effective date is ≤ the last bar of the whole segment window. The state becomes ADJUSTMENT_REFUSED with empty bars, and the listing is mislabelled `NO_ENTRY_BAR` for every period in the segment, including periods that end before the event.
- **Reproducer.** `/tmp/scr/audit_q/e17.py`: MERGER on ins_ccc at session 340. lst_ccc is `NO_ENTRY_BAR` in all early periods, so the sample's composition depends on a later event. Takeover targets are exactly the names dropped.
- **Fix.** Adjust and refuse per decision window (cutoff the action set at the exit date). Report the real reason `ADJUSTMENT_REFUSED`.
- **Test needed.** A merger after the exit date must not change an earlier period's n_outcomes.

### F8. MEDIUM. Survivorship and coverage validity are never surfaced in lab outputs.

- **Where.** pit.py:44 and 126 store `survivorship` and `validity` on the Snapshot, but nothing in evaluate.py, service.py or the fingerprint exposes them.
- **Effects.**
  - `fingerprint()` omits each universe dataset's `coverage_json.includes_inactive_listings`.
  - The `base["gaps"]` states (MEMBERS_EXCLUDED, INACTIVE_COVERAGE_NOT_DECLARED, SAVED_NON_PIT_BASIS) are dropped when the snapshot is OK.
  - A licensed archive with undeclared inactive coverage would be labelled `labels: []`, and export would watermark it "LICENSED_DATA_RESULT" with no survivorship warning beyond the static CLAIMS.
- **Fix.** Carry the worst snapshot validity and gaps into the manifest and TEST payload. Refuse or label a PARTIAL universe.
- **Test needed.** A universe without `includes_inactive_listings` produces a visible survivorship flag on the result.

### F9. MEDIUM-LOW. Delisting treatment.

- **Where.** pit.py:212-214 (`delist_date`) and execution.py:135-142.
- **Problem.** Any `listing.valid_to` is treated as a delisting and written off at recovery_fraction × last_close (default 0).
  - `market_status` is ignored.
  - SUCCESSION records are parsed at asof.py:118 but never applied.
  - A rename or migration is therefore written off, which is pessimistic but wrong.
- **Fix.** Require MarketStatus.DELISTED, or refuse with UNSUPPORTED.
- **Related.**
  - Halted names are stale-marked at the last close indefinitely (execution.py:153-163), which is optimistic. `stale_marks` is counted but not gated.
  - In factor mode, names with a missing exit bar and no delisting are dropped as NO_EXIT_BAR (evaluate.py:314), which is an outcome-dependent exclusion. The coverage figure is disclosed but nothing is gated.

### F10. LOW-MEDIUM. Participation cap uses the full-session volume, known only at the close.

- **Where.** execution.py:248, applied to an at-open fill.
- **Fix.** Use trailing ADV known at t, or document the assumption.
- **Related.** Sizing divides by the fill-session price (execution.py:218-219). The notional equals w × E_ref (E_ref is the prior-close equity, execution.py:185), so there is no return bias, but it is a MOC or value-order assumption that is not stated in LIMITATIONS. I judge it acceptable but undocumented.

### F11. LOW. `holding_horizon_sessions` is a no-op in PAPER_SIMULATION.

- **Where.** Used only by `purge` (evaluate.py:48-49).
- **Reproducer.** `/tmp/scr/audit_q/e14.py`, segment (40,99): H=5 gives 11 decisions and total_return 0.082514; H=10 gives 10 decisions and 0.082520. The only difference is one dropped final decision.
- **Effect.** A grid on this key creates pseudo-trials that differ only by noise from sample trimming.
- **Fix.** Reject the key in paper mode, or implement the hold.

### F12. LOW. Other.

- **Duplicate trials after int coercion.** The grid `[2, 2.5]` for top_n collapses to the same trial id (`/tmp/scr/audit_q/e9.py`). `trials_total` counts duplicates, and the first search returns SEARCH_INCOMPLETE until the second call. Fractional values for GRID_KEYS are silently truncated at service.py:56.
- **Total wipeout.** Exactly-zero equity (zero costs, all-in, delisted; `/tmp/scr/audit_q/e8.py` "wipeout") makes `stats.returns_from_equity` raise ValueError. In a trial this is now recorded as FAILED, so the worst outcomes drop out of the candidate and Holm family. In `run_test` (service.py:467) there is no handler, so a wipeout in the held-out test gives a 503 and a permanently unrecordable test (selective reporting).
- **SAVED_GENERATION.** There is no maximum age on the saved generation: decisions 15-35 sessions after the last publication reuse it silently (`/tmp/scr/audit_q/e15.py`).
- **compare().** It marks experiments comparable when only the cost `schedule_label` matches. Test window, archive_as_of, cost numbers, initial capital and hit_target are not compared (service.py:621).
- **Test segments.** Nothing at lock verifies the test window can host at least 3 rebalances for the selected trial, so a test could be un-runnable after the search.
- **Unused constants.** MAX_REBALANCES and MAX_LISTINGS are imported but never enforced.
- **fold_details.** It carries `labels: []`. Only the top-level selection carries the SYNTHETIC label.
- **No-effect controls.**
  - The negative control compares a best-of-grid selected trial against random single draws, so its p is not selection-adjusted.
  - Newey-West is applied to daily simulation returns with L = every_n - 1, which is a heuristic.
- **Platform float.** `**` in annualised_return depends on libm, so the hash may differ in the last ulp across platforms.

## 2. Verified OK (executed unless marked "read")

- **Look-ahead and locking.**
  - Two worlds differing only in everything from session pool_end+1 onward gave identical trials and selection (`/tmp/scr/audit_q/e1.py` and `e12.py`): close prices, a benchmark rewritten from 388 on, volume collapsed to 3 shares, a late-known master revision delisting AAA at session 410, a BBB split and a CCC dividend in the test window. Each was run in PAPER (SHARPE and EXCESS with a liquidity filter) and FACTOR modes. The ceiling holds against the snapshot cache, `delist_on`, actions, `closes_before`, `avg_traded_value` and `regime` (the latter three read).
  - The existing perturbation test starts its poison at test_start+2, which does not pin the boundary. Mine does.
  - `first_feasible_index` is `bisect_right` on opens, so the first open is strictly after t. NEXT_OPEN and NEXT_CLOSE never fill in the decision session (read; the existing accounting tests cover it).
  - Every cutoff must be before the next open (lock).
  - SAVED path: `published_at` comes from the trusted P03 receipt and `session_date` ≤ the decision session (replay.py:472); fixed-width microsecond strings make the string max safe.
- **Full-chain arithmetic.** `/tmp/scr/audit_q/e10.py`, hand-computed: fill price = open × (1 + 5bp), the 5% participation cap clips the buy, and charges (3bp brokerage + 18% GST + 10bp STT + 1.5bp stamp) match the ledger to all digits. The reconciliation is ok.
- **Determinism.** The test result_hash and manifest_hash are identical across PYTHONHASHSEED 0, 1, 42 and random (`/tmp/scr/audit_q/e6.py`).
- **Walk-forward arithmetic.**
  - Purge = max(H, every_n)+1 equals the factor exit index d+1+H, and the pool end is test_start-1-embargo.
  - Train and validation segments are chronological, and sessions beyond the segment are absent from Env.
  - The DB triggers enforce TRIAL after LOCK and before SELECTION, SELECTION before TEST, and unique single-use keys (read; the rewritten registry adds a hash chain).
- **Statistics.**
  - Sharpe, vol (n-1), √252, CAGR (n ≥ 21), drawdown (including the start equity), IR, beta (cov/var_b) and hit rate (strict >) match their definitions.
  - Spearman uses average ranks, minimum 5 names, and ties and constant columns are handled.
  - Holm and BH are textbook. Reality Check uses one shared resample with a bootstrap-centred statistic.
  - The one-sided p is centred on the mean, with (1+hits)/(B+1).
  - Benchmark gaps are never filled. Pairs are skipped and `coverage` is reported.
- **Corporate actions.**
  - A split-effective-day purchase is not double-split. A dividend is credited to shares held before the ex date's trades.
  - Sells precede buys. A binary search finds the largest affordable quantity including charges.
  - Slippage direction is correct. Missing volume is rejected, never assumed. A missing bar gives a rejected order or a stale mark, never a fabricated fill.
- **Foundation.** The P15 additive `bars` key causes no regression: test_replay_p15 and test_audit_regressions_p15 passed (96).

## 3. What the existing tests do NOT cover

- Zero-fill or zero-coverage books with TOTAL_RETURN or EXCESS primaries; only SHARPE is tested.
- Test-window reuse across experiments, including lock-before-test ordering.
- Size or calibration under MA(q) dependence at the production block and lag (the existing tests use iid noise).
- RC best ≠ selected.
- Same-date split plus dividend order.
- A null-`available_at` action.
- A future merger or rights action excluding a name from earlier factor periods.
- Survivorship and coverage flags in lab output.
- A wipeout equity of exactly 0 inside `run_test`.
- A SUCCESSION or non-DELISTED `valid_to`.
- Open ≠ close bars in the full chain. The synthetic fixture has open=high=low=close and constant volume 1000, so gap, participation and fill-price behaviour is exercised only in Env unit tests.
- SAVED staleness, and `holding_horizon` as a no-op.
- The cross-process hash on a different platform.

Main files: /Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/backend/app/research/lab/{evaluate,execution,pit,stats,service}.py