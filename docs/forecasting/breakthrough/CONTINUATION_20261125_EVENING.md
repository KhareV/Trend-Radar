# Continuation after the closure audit · 25 Nov 2026 (evening): evidence table

**Scope:** no BR1 rerun, no repeat of closure tasks and no architecture sweep. The three forward contracts, their journals and outcome sealing are unchanged. No payment, vendor contact, push or destructive operation was made.

## Evidence table

| Step | Item | Status | Evidence | Next dependency |
|---|---|---|---|---|
| 1 | Disk and checkpoint hashes before write-heavy work | **Completed** | 28 GiB free (94% used). 16:53: 5/5 OK; 19:25: 4/4 OK; both preserved | — |
| 1 | External backup | **Blocked** | Plan written: `PRESERVATION_PLAN_20261125.md` (complete private state + code + plist, separate encrypted secrets, quiesced, verified restore with ledger/registration checks and tests). Local checkpoints do not protect against disk failure | Owner: destination, passphrase custody, schedule |
| 1 | Commit or push | **Not run** | — | Owner authorization |
| 2 | Durable isolated STACK_FWD tests | **Completed** | `backend/tests/test_stack_fwd.py` + `stack_fwd_child_scenarios.py`: **30/30 pass**, run in a child process with HOME in a temporary directory, fake data and a synthetic calendar; the live journal is hashed before and after (unchanged) | — |
| 2 | Pilot-time fit reuse vs v1 + amendment 1 | **Completed** | Scenario: LATE pilot fit, then the first PROSPECTIVE Friday reuses it; refit after 13 counted origins | — |
| 2 | Crash/retry, concurrency, stale inputs, synthetic matured scoring, provenance, keyed identity | **Completed** | Scenarios pass. **New fix: run lock.** Ledger reads the chain head once per process, so two concurrent emits could have forked the chain and bricked the journal; emit and score now hold an exclusive non-blocking lock. ISSUE_COMPLETE now records the origin's exchange-file hash, its mtime and the frozen-id map | — |
| 2 | **Keyed identity across file additions** | **Defect found and fixed** | Issuer ids `a` are alphabetical ranks among the identities in the held files, so a new listing shifts every later id. Removing the files after 2026-10-19 moved 171,015 of 182,245 frozen ids. Friday's live prediction was unaffected (live rows use one fresh table), but the **registered refit** would have trained on other issuers' features and labels. Fix: map frozen ids to current ids by frozen symbol tag plus "trading at the origin", fail closed on ambiguity, and re-key labels through the map. On today's files all 182,245 pairs resolve with 0 moved. 4 scenario tests added | Re-verified automatically at every emit (`frozen_id_map` in ISSUE_COMPLETE) |
| 2 | Real-feature PIT truncation | **Completed, qualified** | The real STACK_FWD feature build was run on mirrors with provider history, exchange files and delivery files cut at 2023-06-12 and 2026-10-19, with the cutoff as the live origin. Price, volatility and momentum features: identical. Differences only in sector-relative features (2023: 182 of 244 live rows, max 0.055; **181 of 182 explained by symbol renames after the cutoff** changing current-static sector labels, a known non-PIT disclosure), plus rename-dependent store lookups (delivery 13 rows, announcements/insider 10). 2026 cut: 44 Financial Services rows, max 0.0036, cause **not identified** (no rename or new symbol in that sector). No real-store file written by the builds. The live emit is by construction the truncated build | The adjustment vintage of provider prices is not testable by truncation (later split/dividend adjustment stays in older bars) |
| 2 | Contract | **No change** | v1 and amendment 1 unchanged (hashes `df8078d7…` / `8e54b107…`). The lock, refusals, provenance and id map change neither what is counted nor what is scored | — |
| 2 | Actual matured prospective scoring | **Calendar-dependent** | First possible exit around 2026-12-28 | Time |
| 3a | SLB fee features | **Completed: FUTILE** | Feasibility passed. SLB_FEE_A1 (`a8f319ee…`) run once: level −0.0001, stress +0.0006 (upper bounds 0.0007 / 0.0017). Univariate −fee IC +0.029 | Closed |
| 3b | Procurement awards | **Completed: STOP** | No earlier public time than LODR disclosures; inside the bounded order family | — |
| 3c | Power generation | **Partially probed: PARKED** | Archive 2017-09 → 2026-11-23 confirmed; bulk route (JS) and dated plant-to-owner map not built; sector-limited reach | Owner interest in a power-sector study |
| 3d | Trade statistics | **Blocked** | No first-release vintages; no firm exposure history | A vintage archive and an exposure source |
| 3e | GDELT | **Feasible in principle; not run** | Open terms; 15-minute timestamps; liquid-250 names found in every sample file | Owner OK for ≈ 13 GB pilot / ≈ 1.2 TB full transfer |
| 3 | Analyst revisions | **Blocked** | No entitlement or authorised sample held; nothing requested | Owner |
| 3 | Rating direction | **Not run** | Needs independently verified direction annotations under a new protocol | — |
| 4 | Friday 27 Nov operations | **Not yet: calendar** | Verified ready (receipt `CLOSURE_AUDIT_20261125.md` §5). Nothing issued now | Fri 18:30 IST onward, in order: refresh (auto) → `range_iv_shadow.py emit`, `score`, `status` → `stack_fwd.py emit`, `status`, before Mon 09:15 IST |
| — | Focused tests | **Completed** | **211/211 pass**: test_stack_fwd, distconfirm, hindcast, inference, publicview, refresh_plan, release_boundary, scheduled_refresh, tradingcal, disposable_roots. No product (`backend/app`, `frontend`) file changed, so a full regression is not required | — |
| — | Live state | **Unchanged** | STACK_FWD chain head `a6488d42…` (241 records); plist `c1ba374d…`; DIST and RANGE_IV registrations unchanged; app healthy | — |

## Honest reading

- **Point target:** no tested lead changes it.
- **Ranking:**
  - Two more free inputs (SLB quantity and SLB fee) predict on their own (IC +0.020 / +0.029) but add nothing beyond the options comparator.
  - One open lead remains feasible: GDELT company news. It needs a large but free transfer.
- **STACK_FWD pre-issue checks:** most consequential was the identity renumbering, which would have silently corrupted the first registered refit. It is fixed and tested before any prospective record exists.
