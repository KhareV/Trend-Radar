# BR1–BR3 closure audit and Friday readiness · 25 Nov 2026 (19:00–20:30 IST)

**Scope:** verification only. No experiment was repeated, no new architecture search was run, no sealed outcome or live journal outcome was read, nothing was spent, and nothing was published, deleted or pushed.

**Changes made:**
- `tools/personal/stack_fwd.py`:
  - fixed partial-issue counting;
  - added refusals on stale or missing inputs;
  - stamped the amendment hash into records.
- One hash-linked amendment to STACK_FWD_v1; v1 is unchanged.
- Dated wording corrections in the breakthrough documents.

No product file changed.

## Receipts

| # | Item | Verdict | Evidence |
|---|---|---|---|
| 1 | Origin/listing identity of every saved expert | **PASS**, no defect | Reconstruction and permutation controls below |
| 2 | BR1 cutoff, labels, preprocessing, amendment timing, denominators, futility, multiplicity | **PASS with scope notes**; no numerical correction | Pair checks below; notes appended to the master report and the missing-information map |
| 3 | STACK_FWD_v1 isolated verification | **FAIL → FIXED** (2 defects), **19/19 isolated tests PASS** after fixes; scorer on matured records **NOT_RUN** | Scratch suite; amendment 1 |
| 4 | Rating reconciliation, SLB scope, census/inventory versions, "exhausted" wording | **PASS** (records corrected) | Dated notes in the receipts |
| 5 | Friday operations, read-only | **PASS**, with one ordering dependency now enforced in code; external backup **BLOCKED** (owner destination) | Status outputs below |

## 1. Expert identity alignment

**Files that carry an issuer id (`a`):**
- A1 (PRICE_RIDGE, ALL_RIDGE, ALL_GBT) and OPT (OPT_RIDGE, OPT_GBT): the id sequence equals the A1 row table on all 182,245 rows.
- The clock-fixed members join BR1 **by key** on (origin, a).

**Files that carry only the date index**, proved by reconstruction from the original generation inputs:
- **Sequence models (TCN, GRU):**
  - the 60-session input tensor was rebuilt from the exchange panel using each row's panel row `k`;
  - `k == row_of[a]` on **every** row;
  - the ranks match the saved tensor **exactly** (maximum difference 0.0, on 182,245 rows, 773 dates and 3 time steps);
  - **permutation control:** shuffling the identities on one date gives a difference of 0.94, so the check can fail.

  Predictions are written positionally from the tensor rows (code).
- **SHP:** the 9 ownership features were rebuilt from the held filing store into scratch and are **bit-identical** to the saved file (0 differing cells of 182,245 × 9). Predictions fill an array of the A1 row length by mask (code). Per origin, the rank correlation with ALL_RIDGE is at least 0.79 on all 251 SHP origins.

**Supporting checks:**
- The A1 features and the STACK_FWD work directory agree bit for bit on all 182,245 historical rows (9.66 M cells).
- Labels used by BR1 equal the frozen v2 labels by key (maximum difference 0.0).
- No duplicate (origin, a); an injected duplicate is caught.

**Coverage:**

| Expert | Full grid (182,245 rows) | Issued benchmark (95,927 rows) |
|---|---|---|
| A1, OPT and clock-fixed members | 52.6% | 100% |
| TCN, GRU | 52.6% | 100% |
| SHP | 32.4% | 61.6% |

Benchmark rows scored: 95,893.

**Conclusion:** BR1's positional joins are correct, so no rerun was needed.

## 2. BR1 method audit

**Training cutoff:** the rule is j + 22 ≤ s on the panel index. It was checked against regular-session exits reconstructed from the held exchange files (Muhurat-only weekdays and weekends excluded; the reconstruction reproduces all 29 shifted exits in `clock.json`).

| Training rows | Pairs | Violations | Tightest slack |
|---|---|---|---|
| Exposed (W1/W2/W4) | 80,975 | **0** | 2 regular sessions |
| Grid (W3) | 229,927 | **0** | 2 regular sessions |

The project's default holiday calendar was not used for this check: it does not cover the early years, and its weekday fallback understates exits.

**Other checks:**
- **Matured labels and median:** the assemble stage asserts that the matured median equals the frozen issued table on all 95,927 rows.
- **Preprocessing:**
  - the decomposition uses each date's own expert predictions, never labels;
  - the 1/99 clip uses training rows only;
  - the scale-free variant divides by the date's own prediction SD.
- **Fallback and denominators:**
  - before 52 training origins exist, every candidate equals the matured median;
  - a missing expert enters as zero deviation;
  - gains are date-balanced over all 95,893 scored rows.
- **Futility:** one-sided upper 95% moving-block bootstrap bound (block 26, 4,000 draws). The two-sided 95% intervals in the report are separate.
- **Multiplicity, amendment timing, scope of H1, scope of the IC requirement, injection test:** see the notes appended to `BREAKTHROUGH_MASTER_REPORT.md` and `MISSING_INFORMATION_MAP.md`.
  - The amendment was recorded during the first pilot run, after the diagnostics and the review, and before any pilot value was read. Times come from the session transcript and file times; no persistent run log exists.
  - No frozen record was rewritten.

## 3. STACK_FWD_v1

**Suite:** run in isolated scratch with a sandbox journal, registration, amendment and exchange-file directory. Fakes were used for the data context and the model fit; the live journal and registration were never written. The suite is at `/private/tmp/claude-501/-Users-Home-Downloads-trendradar-milestone-1-Trend-Radar/96160c0b-7933-47af-81fa-0cf1c41541b7/scratchpad/stackfwd_test/test_stack_fwd.py`.

| Test | Result |
|---|---|
| Registration hash verifies | PASS |
| Friday origin written before the next open → PROSPECTIVE | PASS |
| Thursday → PILOT; Friday written after Monday 09:15 → LATE | PASS |
| Same origin again → refused, nothing written | PASS |
| Refit only after 13 counted origins (2026-12-25 holiday correctly not counted) | PASS (fits at counted 0 and 13) |
| **Crash part-way through an issue** | **FAIL before the fix**: 2 of 5 records were left graded PROSPECTIVE, the origin was counted, and a retry was refused. **PASS after:** the partial issue is closed as ISSUE_ABANDONED, the retry completes once, and only the complete issue counts |
| Hash chain after crash and retry | PASS |
| Scorer skips incomplete issues and unmatured exits | PASS |
| Amendment hash in every record; amendment cannot be rewritten; tampered amendment stops emit | PASS |
| **Stale inputs** (panel behind the last final session; origin exchange file missing; empty roster) | **Not handled before**: an empty roster would have produced a zero-record issue counted as PROSPECTIVE. **PASS after:** each case is refused and nothing is written |
| Same origin issues normally once inputs are complete | PASS |

**Contract handling:**
- v1 (`df8078d7…` file, registration sha `c1a82fae…`) is unchanged.
- The counting fix narrows what counts (an issue must be complete), so it is recorded as **amendment 1**: `preregistration-stack-fwd-v1-amendment-1.json`, sha `09caca8f…`, hash-linked to v1, recorded before any PROSPECTIVE record exists. **Decision: adopt.** It is strictly more conservative.
- The stale-input refusals write nothing and do not change which issued records count, so they are an operational precondition, not a contract change.

**Comparator and power, made explicit in amendment 1:**
- The only claim is the **absolute** STACK IC versus zero.
- The increment over momentum is descriptive. Its power is about 0.12 at the A1 increment (+0.018), so it is unpowered.
- The A1 effective sample was 126 of 407 overlapping origins, which gives about 48 effective origins at 156 counted.
- Absolute-IC power is 0.61 at IC 0.05 and 0.27 at IC 0.03.

**Read-only checks on live state:**
- The v1 hash verifies.
- The live journal chain verifies: 241 LATE pipeline-test records with no issue id, which remain uncounted and unscored.
- The model `1ba5b2d9…` bytes match the index.
- Status shows counts only.
- Schema and transform parity: the reused model and the live features use the same 53 feature names and families, and the design transform is per-origin ranks with no state carried across origins.

**First eligible issue (Fri 27 Nov):** it **reuses** the pilot-time model `1ba5b2d9…`, fitted on rows matured by the 2026-11-20 panel index, with counted-at-fit 0. That is v1's "fit at the first emit, then every 13 counted origins". The next refit comes after 13 counted origins.

**Not run:**
- the scorer on matured records (none exist before about 2026-12-25);
- a point-in-time truncation test of the live feature build. PIT safety is inherited from A1's code and its review, plus the parity result above.

## 4. Records corrections

**Rating census:**
- The 45 records missing from my receipt table are 44 withdrawals and 1 positive-outlook revision. The total reconciles to 4,392.
- "Adverse events are rare" was corrected. Direction is unknown for 89% of disclosures, so 6 is a lower bound on identified adverse actions, not a count.

**SLB:** only the open-position ratio was tested; fee features are untested. Reopen conditions were added.

**Census and inventory versions:**
- `SOURCE_CANDIDATES.version.json` (v3, 21 rows, with history) added.
- The inventory is now `TR_RESEARCH_INVENTORY_V2` with 21 rows. The 19-family cycle-1 v1 is preserved as `research_inventory_v1_cycle1_20261125.json`.

**Wording:** "All free branches exhausted" was narrowed to "every branch tested so far" in the progress log, the handoff and CLAUDE.md. Four free leads remain untested, and their priority is in `NEXT_DECISIONS.md`. None was started.

**Vendor estimates:** guardrail recorded. Only an existing institutional entitlement or an authorised sample may be used, and no purchase or contact happens without the owner's approval of scope.

## 5. Friday operations (verified without triggering anything)

**Required order for 27 Nov:**

| Step | When | Command | Check |
|---|---|---|---|
| 1. DIST_RISK_v1 + refresh | **Automatic**, Fri 18:30 IST (LaunchAgent `com.trendradar.weekly-refresh`, Weekday 5, 18:30; window Fri 16:00 → Mon 06:30 latest start) | none | `backend/.venv312/bin/python tools/personal/schedule_install.py status`; `backend/.venv312/bin/python tools/personal/shadow_run.py ops`; `private-data/research/scheduled-refresh-log.ndjson` |
| 2. RANGE_IV_v1 | After Fri 16:00, before Mon 09:15 IST. It fetches its own exchange files | `backend/.venv312/bin/python tools/personal/range_iv_shadow.py emit`, then `… score`, then `… status` | status counts only |
| 3. STACK_FWD_v1 | **After both** step 1 has finished (index history must include Fri 27 Nov) **and** step 2 (exchange file for 27 Nov). Before Mon 09:15 IST | `backend/.venv312/bin/python tools/personal/stack_fwd.py emit`, then `… status` | Refuses with STALE_INPUTS if either input is behind; rerun after fixing |

**Dependency found:**
- STACK_FWD's panel calendar comes from the provider index history, which the Friday refresh updates.
- Its exchange files are fetched only by RANGE_IV's emit.
- Before this audit, running STACK too early would have issued a non-counted PILOT, or an empty issue counted as PROSPECTIVE. Both are now refused.

**Status checked now (read-only):**

| Check | Result |
|---|---|
| LaunchAgent | Loaded, not running, never run; plist sha `c1ba374d…` unchanged |
| Operations receipt | 2026-11-20 ISSUED; one opportunity PENDING; MISSED 0 |
| RANGE_IV_v1 | 1 PILOT_MIDWEEK origin (215 records); 0 counted |
| STACK_FWD_v1 | 1 LATE origin (241); 0 counted |
| Index history | Ends 2026-11-20 |
| Exchange files | Held through 2026-11-23 |

**Disk and backup:**
- **Disk:** 26 GiB free of 460 (94% used). The TrendRadar data directory is 12 GB. This Friday needs well under 1 GB, but the margin should be watched.
- **Local checkpoint:** `TrendRadar/backups/source-checkpoints/20261125T1925` (28 MB). It holds:
  - 2,340 modified and untracked working-tree files, including this receipt, the amendment and `stack_fwd.py` sha `3a9a6902…`;
  - today's research outputs since 16:53 (BR1 pilots, the STACK_FWD journal and models, SLB, ratings): 832 files;
  - the plist.

  It was **restore-tested** in scratch: 2,340/2,340 and 832/832 file hashes match. It is on the same disk.
- **External backup:** **BLOCKED**; it needs an owner-selected destination.

**Tests:**
- **Focused backend tests:** 175/175 PASS (tradingcal, hindcast ledger, inference, refresh plan, scheduled refresh, distconfirm, publicview, release boundary).
- **Full regression:** not run. No product file changed since the 16:53 checkpoint: no file under backend/app, backend/tests, frontend/app, components, lib or tests is newer.

## Not done (and why)

- **No new source probe:** the four untested free leads are prioritised, not started.
- **No external backup:** it needs an owner-selected destination.
- **No commit or push:** that needs owner approval.
- **No live emit:** a live emit would create a real record before the eligible origin.
