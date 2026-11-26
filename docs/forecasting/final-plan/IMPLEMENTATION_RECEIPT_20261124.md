# Implementation receipt · 24 November 2026 · integrity mandate (audit findings I01–I16)

Scope: engineering only. Nothing was fitted, tuned, researched, deployed, committed or bought, and no live outcome, hit, scoring vintage, drift statistic or interim aggregate was opened. Research starts in a separate assignment.

## 1. Active tree and preserved contracts

**Revision and dirty tree.** `HEAD` is `3978dbb79118e08760a55ebfcd6629fb3af69bbb`. The tree has 45 modified tracked paths (unchanged from the audit snapshot) and 2,220 untracked paths (the audit's 2,206 plus the 14 files added here). A clean checkout of `HEAD` omits all of this work.

**File digests.** Baseline and final digests of every touched file are in the session scratch directory: `mandate24/baseline-digests.txt` and `final-digests.txt`. Pre-edit copies of every modified file are under `mandate24/orig/`.

**Preserved, with how each was checked:**

| Item | Value | How verified |
|---|---|---|
| Registration file sha256 | `52674dd5…` | Before and after |
| Canonical contract digest | `26667e7d…` | `distconfirm.check_contract`, unchanged |
| Live journal | No content opened | Size, mtime and mode only (`stat`): identical before and after |
| Live journal contents | 5 files plus 39 artifacts | No outcome ledger, no range-state file |
| Scheduler plist sha256 | `c1ba374d…` | Unchanged; still one LaunchAgent; the natural job was not invoked |

**Frozen paths not edited:**
- the scorer (`distconfirm.read_outcomes`, `distmetrics`);
- the cadence;
- the 26-week sample, the 20-session horizon, the maturity rules and 14 June 2027;
- `execsim`;
- `nnprotocol.rank_target`;
- `Store.iter_current` and `load_events_from_store`;
- the `bhavpanel`/`panelfeat` construction;
- the legacy_v1 kernel.

`distconfirm.confirm` was only refactored: its waiting counts moved into `_waiting`, and `test_distconfirm.py` passes unchanged.

## 2. Dispositions

Classes:
- **REPAIRED**: defect reproduced, fixed, test shows the before and after.
- **VERSIONED**: legacy kept, a new versioned interface with an offline entry point.
- **CHARACTERISED**: frozen behaviour pinned by a test, with its limitation documented.

| ID | Disposition | What changed | Evidence |
|---|---|---|---|
| I01 | REPAIRED | `publicview.py` is the single server-side projection (details below). The route sends `Cache-Control: no-store`; the schema is `TR_STOCK_FORECAST_V2`; `stock_history` is operator-only. | `test_publicview.py` (two protected histories give byte-identical API responses; issue-time fields survive; historical, unclassifiable, mismatched-receipt, chain-tamper and unreadable-ledger cases). Before: the old suite test `test_an_older_immutable_forecast_shows_its_matured_outcome_next_to_it` asserted the realised value was shown. |
| I08 | REPAIRED | `publicview.range_state` gives AVAILABLE, WITHDRAWN or UNKNOWN; details below. | `test_only_a_verified_available_state_shows_the_range` (9 cases) and `test_a_corrupt_state_file_is_never_overwritten…` |
| I09 | REPAIRED | `publicview.head`: each head carries its own origin, horizon, entry, exit and lifecycle. Expiry is the close of the 20th exchange session, not 28 days. Feed staleness is reported separately. Hits use stored log values. | `test_a_holiday_delays_expiry_beyond_the_old_28_day_rule` (day 29: old EXPIRED, now IN_WINDOW), mixed-origin test, `test_hits_are_decided_at_full_precision…` |
| I11 | REPAIRED (view) | The operations receipt reports, per issue: each leg's support, the four-leg intersection, the D_RISK 50% issuance floor, and the registered 95% four-leg floor. | 100 eligible with 49 own-history forecasts: a complete quartet with 49 common names, below 95% |
| I12 | REPAIRED | `refresh_plan.run_plan(expected_session, invocation)`: the journal runs only when prices and history are verified for this invocation's completed exchange session (details below). | `test_a_stale_recorded_history_ok_cannot_satisfy_a_new_issue`, missing Friday data vs holiday Friday, optional outage degrades only its dependents. Real command, disposable home: the control run (history unverified) gave `issue prevented by {'journal': 'history is UNKNOWN'}`. |
| I14 | REPAIRED (view) | `opsreceipt.build` (CLI `shadow_run.py ops`, API `/forecast/operations`, panel on the Forecasts page). Details below. | `test_opsreceipt.py` (8 cases) |
| I05 | VERSIONED | `announce_store.iter_known`, `iter_versions`, `observed_through`; `announce.load_events_known_at`. Details below. | V1 yesterday / backdated V2 tomorrow: the legacy view returns `[]`, the new view V1. Equal timestamps; no vintage / observed zero / unobserved; duplicate rows. |
| I06 | VERSIONED | `pitroster.roster_at` / `peer_breadth` (PIT_ROSTER_V1). Details below. | Future liquidity and a future entrant leave the roster, ranks, evidence and breadth unchanged. Legacy: the future entrant changes earlier membership. A 150-observed-day listing over a 298-session span: the legacy rule admits it, the strict rule does not. |
| I15 | VERSIONED + missing link | `releasetiming` (RELEASE_TIMING_V1). Details below. | Day-t delivery received at 17:00 IST is not admissible for 15:30 but is for 18:30; unknown receipt; manifest vs file name; US DST conversion |
| I02 | VERSIONED + CHARACTERISED | `pathobs.observe` (PATH_OBSERVATION_V1) keeps the observation states apart (details below). `legacy_clean` equals the frozen expression. | Interior gap hiding a 0.405 log move (frozen flag "clean", new `undetectable_span`); complete path with a breach; unresolved exit; post-origin split re-basing |
| I07 | VERSIONED | `execopen` (EXEC_OPEN_V2): `freeze_orders` uses information through the close of t only; outcome states and reserve rule below. | Hand reconciliation: 50×102 + 100×51 = 10,200, costs 10.20, cash 11,000 → 789.80. Legacy characterised: `ExecData.raw_open` is NaN for the name whose entry-day close is missing. |
| I16 | VERSIONED | `nnprotocol.rank_target_v2` (average ranks). | Identity-to-target equal under permutation (the legacy differs); all tied gives 0; missing and masked excluded; no ties gives a result identical to the legacy |
| I03 | CHARACTERISED | `evalinterface.null_is_rotation`. At n=26, blocks of 26 and 52 only rotate the centred sample (mean 0 to 1e-12); block 13 varies. A passing size check over those cells is not evidence of correct size. The registered calculation is unchanged. | `test_at_n26_null_blocks…` |
| I04 | CHARACTERISED + interface | `evalinterface.PairedLosses` keeps the per-date pairs. Hand numbers below. No interval or rule is substituted. | `test_the_published_ratio…` |
| I10 | Interface | `RangeEvalSpec`, `check_alignment`, `pool_weights`, `LEGACY_COMPARISON_CONFOUNDS`. Details below. Matched-pooling experiments are left for research. | `test_range_comparisons…` |
| I13 | Interface | `PointEvalSpec.mismatches`, `date_balanced_mae`, `support_counts`. Hand check below. The 2×2 experiment is unrun. | `test_date_balanced_mae_by_hand…` |

### Detail by finding

**I01: public projection (`publicview.py`)**
- **Issue class** comes from trusted metadata only: candidate, grade, written time and a verified hash chain.
- **PROTECTED or UNCLASSIFIABLE** records expose issue-time fields only. The outcome ledger is not even opened for them.
- **RELEASED** requires the live receipt of this contract: status DECIDED, the canonical sha, 26 counted origins, decided on or after 14 June 2027 and not in the future. It applies only to origins up to the last counted one.
- **AUTHORISED_HISTORICAL** covers only rehearsal-grade records written before the registration, and only in a journal holding no live record.
- **Withheld range:** when the range state is not AVAILABLE, the history also withholds every interval.

**I08: range state**
- AVAILABLE, WITHDRAWN or UNKNOWN.
- Absent, corrupt, invalid, undated, stale (more than 10 days) or future-dated all give UNKNOWN, with a reason. Only AVAILABLE shows the range.
- Only the state is published.
- A corrupt file is never overwritten.

**I12: issue prerequisites**
- The journal runs only when prices and history are verified for this invocation's completed exchange session. Either they ran now with coverage through that session, or their recorded state was written for that session.
- Every step records its invocation and expected session.
- The summary lists steps run, steps left as recorded, degraded inputs, and what prevented the issue.

**I14: operations receipt**
- Per scheduled week: PENDING, OPEN, ISSUED, ISSUED_PARTIAL, ISSUED_LATE, ABSTAINED or MISSED.
- Also attempts, the scheduler's missed-week accounting, NOTE exclusions, midweek issues (never counted), and the published counts (`distconfirm.counts`, which never decides).
- It reads no outcome and writes nothing.

**I05: filing revisions**
- `iter_known` returns the latest version known by the cutoff.
- A later correction is a later event.
- Ties are deterministic.
- "Unobserved" is kept apart from "zero".

**I06: strict roster**
- Uses only bars at or before the origin.
- Membership counts observed days, not the index span.
- Evidence per member: listing span, left-censored listing, stopped trading.

**I15: release timing**
- Each observation carries its session, dissemination time, receipt time, source and basis.
- Policies: 15:30 and 18:30 IST, with a declared lag for an unknown receipt.
- The receipt is never inferred from a file name.
- **Missing link:** historical delivery manifests have no retrieval time, so no authorised vintage exists to trace. The backfill now writes `retrieved_utc`.

**I02: path observation states**
- endpoint vs full path;
- interior gaps;
- observed breach vs undetectable span;
- terminal state and known/unknown proceeds;
- price basis, action vintage and re-basing.

**I07: opening execution**
- `fill_at_open` outcomes: FILLED, UNFILLED_NO_OPEN (cash stays idle), UNFILLED_CASH, UNKNOWN_FILL.
- A reserve fills only under the predeclared trigger, time and price (open of t+2).
- `value_at` marks an unresolved valuation rather than imputing it.

**I04: hand numbers.** d = (1, 1, 0, 1, −0.5, 1, 1, −0.5, 1, 0) and mean B = 4.8, so r = 0.5/4.8. That equals the frozen aggregate and is not the mean of ratios. The frozen test series is d + m·mean(B), never d + m·B_t. The two have equal means and different variances, checked against Var(d) + m²Var(B) + 2m·Cov(d, B).

**I10: range interface**
- A pool row maturing after the fit cutoff is refused.
- Unequal supports are refused.
- Row-weighted vs date-weighted banks are flagged.
- The legacy D_RISK vs B_HIST comparison changes four things at once: the scale model, the pooling, the calibration provenance and the bank weighting.

**I13: hand check.** Date 1 has errors 1, 2 and 3 pp; date 2 has 10 pp. Date-balanced MAE is 6; row-pooled is 4. The denominators reconcile: all eligible, observable, candidate-covered, comparator-covered, paired.

### Also repaired during this mandate

**Disposable-root fall-back (defect).** `refresh_all`, `shadow_run`, `scheduled_refresh` and `stock_context` resolved the research store from `Path.home()` even when `TRENDRADAR_HOME` was set. Only the scan export honoured it. A rehearsal with `TRENDRADAR_HOME` set to a temporary directory would therefore write the journal into the live store.
- Fix: `tools/personal/trhome.py` gives one root and refuses a `TRENDRADAR_HOME` that disagrees with HOME, because about 30 child tools derive their paths from HOME.
- `test_disposable_roots.py` runs child processes and fails if any default path resolves outside the disposable home, or if a mismatched root is accepted.

**Restore claims.** `reproduce` reported a runtime change without counting it, and never stated the provider basis. It now issues `restore.claim`: BYTE_IDENTICAL_REPRODUCTION, REPRODUCED_WITH_DRIFT (CODE / RUNTIME / PROVIDER_BASIS changed or unchecked) or NOT_REPRODUCED. A missing blob is still refused by `verify_manifest`.

### Independent review

A separate read-only security auditor reviewed the serializer and the alternate routes:
- every route, the copilot, the exporter, caches, and timing and exception channels.

It found **no outcome leak**, and one mandatory issue: the history re-published a withheld range. That is **fixed**.

Advisory items:
- **Fixed:**
  - receipt validity;
  - chain and historical-class trust;
  - per-part error isolation;
  - stale state;
  - error text from the score step no longer reaches the website;
  - a replay example from the live window is refused;
  - the policy text says the sealing is presentational, because prices are public.
- **For the owner:** `risk_shadow` publishes a realised-variance QLIKE advantage of a separate study. It is weakly correlated with the sealed range. Only DIST_RISK_v1 has a no-interim-look contract.

**Governance note (possible past exposure).** Before today, the stock page and API would have shown realised values and hits for scored live records. The live journal holds **no outcome ledger** (filenames only, checked by `stat`). No record of that kind has existed yet: the first live window matures on 21 Dec 2026. So by construction no exposure could have occurred. No live data was queried to establish this.

## 3. Fixture checklist (audit integrity review, 17 fixtures)

| Fixture | Test (result) |
|---|---|
| Information arrives before decision (15:29 vs 15:31) | `test_announce.py::test_session_assignment_is_conservative` (existing, pass); `releasetiming` cutoff tests (pass) |
| Latest known revision per key | `test_pit_contracts.py::test_a_backdated_correction…` (pass; the legacy is characterised) |
| Causal peer membership | `test_pit_contracts.py::test_future_liquidity_and_a_future_entrant…` (pass) |
| As-known actions (post-origin split) | `test_pricebasis.py` (existing, pass); `pathobs` re-basing (pass); `test_distshadow.py::test_nothing_after_the_origin_changes_a_forecast` (existing, pass) |
| Outcome-independent issue (change t+21 price) | `test_distshadow.py::test_nothing_after_the_origin_changes_a_forecast` (existing, pass); `test_publicview` two-history invariance (pass) |
| Training-only transforms | `test_eval_interfaces.py::test_the_replay_trainer_is_invariant_to_poisoned_labels…` (pass); `test_longrun.py::test_training_only_uses_matured_labels…` (existing, pass) |
| Horizon embargo, H5/H20/H60 | `test_eval_interfaces.py::test_a_label_exactly_at_the_maturity_boundary…[5,20,60]` (pass); `test_longrun.py` (existing) |
| Missingness, stale and duplicates | `test_pit_contracts.py::test_duplicate_feed_rows_count_once`; `test_eval_interfaces.py::test_a_missing_feed_day_stays_unknown…`; `test_delivery.py` (existing) (all pass) |
| Exchange clock (holiday Friday / missing Friday / weekend special / DST) | `test_scheduled_refresh.py`, `test_tradingcal.py`, `test_distconfirm.py` R4 (existing, pass); `test_opsreceipt.py` missing-Friday and holiday cases; DST test (pass) |
| Per-head times | `test_publicview.py::test_mixed_rank_and_range_origins…` (pass) |
| Exchange-horizon expiry | `test_publicview.py::test_a_holiday_delays_expiry…` (pass) |
| Blinded public projection | `test_publicview.py::test_two_protected_histories…` (pass, byte-identical HTTP) |
| Traceable restore | `test_inputstore.py::test_a_corrupted_or_missing_blob_is_detected` (existing); `test_eval_interfaces.py::test_a_restore_claims_byte_identity…` (pass) |
| Stale refresh | `test_opsreceipt.py` I12 cases; `test_refresh_plan.py` (existing) (pass) |
| Complete clean observation | `test_pit_contracts.py::test_an_interior_gap_hides_a_breach…` (pass) |
| Opening selection | `test_pit_contracts.py` I07 cases (pass) |
| Size calibration at short T | `test_eval_interfaces.py::test_at_n26_null_blocks…` (pass) |

## 4. What users will see

**Stock page and API (schema V2):**
- Each head (ranking, return range) shows its own origin, entry, exit and state.
- The return range shows its verification state: verified available, withdrawn, or "verification unavailable: the range is withheld".
- Feed freshness is reported separately from the forecast clocks.
- Earlier forecasts show the range as issued. Their outcome cells read "sealed until the registered decision", with a policy note.

**Live site until the next score step:** the live journal currently has **no range-state file**. The live range will therefore show "verification unavailable" until the weekly refresh's score step writes one; the natural run is Friday 27 Nov at 18:30 IST.

**Forecasts page:** a "Weekly return-range issues" panel listing:
- scheduled weeks, attempts, issued, missed and midweek issues;
- the four-leg support;
- the counted weeks of 26.

## 5. End-to-end proof (disposable root)

**Setup:**
- `HOME` set to a temporary directory holding a copy of the 23 Nov store (real NSE bars), the public holiday master, the frozen-choices file and an empty journal.
- The prices step was recorded as a labelled REHEARSAL FIXTURE, because the scan contacts the provider.

**Runs of the normal research-refresh command (`refresh_all.py`):**
1. **Control (history unverified):** the journal was SKIPPED, with `history is UNKNOWN`.
2. **Real run:**
   - history was verified with no network;
   - the journal issued origin 2026-11-23, four models, an ANCHOR fit, 489 eligible (B_HIST 479);
   - the score step wrote AVAILABLE.
   - The grade is SHADOW_ENTRY_KNOWN: the existing entry rule ignores the 24 Nov holiday. That is conservative and pre-existing.

**Website check:** the launcher started on alternate ports in that home, and the website served:
- the record as PROTECTED/SEALED, with entry 2026-11-25 (holiday-aware) and exit 2026-12-22;
- range AVAILABLE;
- `no-store`;
- an operations view with 20 Nov MISSED (not backfilled) and 23 Nov as midweek.

Chrome rendered it at 1440 px and 390 px with no page overflow. Screenshots: `mandate24/e2e/stock-*.png`.

**Afterwards:** the live journal stat, the contract and the scheduler were unchanged.

## 6. Verification on the final tree

All runs were on the final active tree.

| Gate | Command | Result |
|---|---|---|
| Backend release suite | `python3 tools/verify_backend_suite.py --output <dir> --workers 4` | **4,057 of 4,057 executed and passed**. 4 isolated groups, all exit 0; 0 failures, 0 errors, 0 skipped; source digest unchanged during the run. Warnings: 6 + 2 + 14 + 30 (deprecation notices, including starlette's httpx TestClient). |
| Frontend lint and types | `npm run -s lint`, `npm run -s typecheck` | Pass, no output |
| Frontend unit | `npx playwright test -c playwright.v2-unit.config.ts --workers=4` | **226 of 226 passed** |
| Unified browser gate (API to browser, 390, 768, 1024 and 1440 px) | `./trendradar build --ui unified` then `npx playwright test -c playwright.unified.config.ts` | **72 of 72 passed**; see the note below |
| Disposable-root render | Chrome, 1440 and 390 px (§5) | 2 of 2 passed |

**Unified-gate note.** The first full run gave 55 passed, 1 failed and 16 did not run.
- The failure was a 5-second wait on the dashboard's "Data as of" banner, on the first test of a newly started stack at 1440 px. That code is unchanged by this work.
- The run overlapped the tail of the previous backend suite, which is the known CPU-load timing issue.
- The 1440 px project was rerun on the idle machine: **18 of 18 passed**.

**Earlier backend run (superseded).** One backend run before the final one found 2 failures, both repaired:
1. **Claims ratchet:** six new uses of the word "forecast" (route docstrings, heads table, sealed note, `ForecastHead`). They were reviewed (no accuracy, validation or advice claim) and the allowlist was regenerated with `python -m tests.claims_scan --write`.
2. **Replay-example guard:** it rejected a non-date origin in the hostile-content fixture. Narrowed to refuse only a real date on or after 2026-11-20.

**Protected-contract checks after all runs:**
- registration file sha256 `52674dd5…`, unchanged;
- live journal `stat` identical (5 files, 39 artifacts);
- scheduler plist `c1ba374d…`, unchanged, still one LaunchAgent;
- no live outcome, scoring vintage, drift statistic or log content was opened.

## 7. Next scheduled event (pending)

The natural Friday 27 Nov 2026 18:30 IST run is **PENDING**: it has not happened at the time of writing.

**Safe check afterwards (read-only, no outcome):**
`backend/.venv312/bin/python tools/personal/shadow_run.py ops`

Expect:
- week 2026-11-27 ISSUED, with four models and four-leg support of at least 95%;
- week 2026-11-20 ISSUED;
- `last_refresh_steps.journal` OK for invocation session 2026-11-27.

Then open the Forecasts page: the "Weekly return-range issues" panel shows the same. A miss shows as MISSED and is never backfilled.

## 8. Verdict

**Engineering readiness for the research phase: READY, with scoped residuals.**

The website, the refresh path and the point-in-time research interfaces are implemented and tested on disposable roots. The live study is sealed at the presentation layer, and its contract is untouched.

**Remaining by scope:**
1. **Owner decision:** whether the risk-shadow QLIKE aggregate (a separate study) should be hidden while DIST_RISK_v1 is sealed.
2. **Data:** no historical receipt vintages exist for delivery files (I15); future research must use a lag policy for those dates.
3. **Research:**
   - adopt the versioned interfaces (PIT_ROSTER_V1, `load_events_known_at`, EXEC_OPEN_V2, RANK_TARGET_V2, EVAL_INTERFACE_V1) in new candidates only;
   - run the I03 independent size study, the I10 matched-pooling study and the I13 2×2 study.
4. **Pending real-world event:** the first natural scheduled issue on 27 Nov.

**What would change the verdict:**
- a failed or missed natural issue on 27 Nov;
- a range state that stays UNKNOWN after it;
- any route found to expose a protected outcome.

## Addendum, 25 Nov 2026: release-boundary review

**Policy read**
- The contract says only: "ONE decision, no interim look".
- This receipt's 24 Nov wording ("origins up to the last counted one") was the only per-stock disclosure rule.
- That wording, as implemented (`origin <= last counted origin`), **granted broader access than "the decided sample"**: midweek and NOTE-excluded records dated before the last counted week would have been released.

**Defects found**
- The receipt check sorted the counted origins without removing duplicates. A 26-entry receipt with one date twice passed.
- Nothing tied the receipt's dates to the journal's own counted selection.

**Repair (`publicview.py`)**
- RELEASED only for an origin that is **one of the receipt's counted origins**.
- The receipt must:
  - hold exactly 26 **distinct**, exact ISO dates;
  - equal `distconfirm.selection(journal)[:26]` (issuance metadata only);
  - carry the contract sha, status DECIDED and the live grade;
  - be decided on or after 2027-06-14 and not in the future.
- Midweek, NOTE-excluded and after-sample records stay **withheld**.

**Tests:** `backend/tests/test_release_boundary.py`, 8 cases, using a genuine receipt written by `distconfirm.confirm`.

The journal holds 27 Friday issues (one NOTE-excluded) and three midweek issues: one before the first counted week, the builder's Wednesday, and one between the last two Fridays.

| Check | Result |
|---|---|
| Rows that disclose | Exactly the 26 counted origins |
| The four other rows | Sealed |
| Public API (8 newest rows) | Excluded Friday and late midweek sealed beside released counted weeks |
| Regression | All four withheld rows would have been released under the 24 Nov rule |
| Receipts releasing nothing | Duplicate date, 25 entries, a foreign date, a non-ISO date, decided before 2027-06-14, decided in the future |

The two superseded synthetic-receipt tests in `test_publicview.py` were removed. Related suites: 82 passed.

**Decision needed from the owner (contract silent):** whether, after the decision, outcomes of midweek, NOTE-excluded and after-sample DIST_RISK_v1 records may be shown. Until decided they stay withheld.

**Holiday discrepancy, pinned and not changed.** Same test file: `test_the_holiday_discrepancy_between_issuance_grade_and_displayed_entry_is_pinned`.
- The issuer grades against `distshadow.entry_open_utc`, which is a weekday rule.
- The page plans entry on the exchange calendar.
- For a Monday origin before a Tuesday holiday:
  - the grade's entry is Tuesday 09:15 IST;
  - a record written on the holiday is SHADOW_ENTRY_KNOWN (never counted);
  - the page shows entry on Wednesday, BEFORE_ENTRY.
- Live grades are preserved.

**Backend verification of the release-boundary repair (25 Nov).**

**Command:** `python3 tools/verify_backend_suite.py --output <scratch>/backend-final3 --workers 4`, run on the tree containing the repair.

**Result: exit 0.** 4,063 of 4,063 collected tests executed and passed:
- 4 isolated groups, all exit 0;
- 0 failures, 0 errors, 0 skipped;
- source digest unchanged during the run;
- warnings 7 + 3 + 35 + 6 (deprecation notices).

**Scope of the earlier counts:**
- The 4,057-test result in §6 belongs to the preceding tree, before `test_release_boundary.py` and the repair.
- The 82 focused tests also passed before this full run.
