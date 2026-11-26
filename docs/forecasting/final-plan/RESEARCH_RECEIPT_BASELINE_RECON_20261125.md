# Research receipt · 25 November 2026 · baseline reconciliation and the 2×2 challenger

**Data:** exposed development data only: the replay-v18b origins, 407 weekly origins from 2019-01-07 to 2026-10-19. The live confirmation stream was not opened.

**Script:** `tools/personal/baseline_recon_20261125.py`.

**Output folder:** `private-data/research/baseline-recon-20261125/`. The replay directory was read only.

## Commands

`backend/.venv312/bin/python tools/personal/baseline_recon_20261125.py STAGE`, run in this order:
1. `dataset`
2. `baseline`
3. `refit`
4. `protocol`
5. `challenger`

The challenger refuses to run unless the baseline reconciled exactly and the protocol hash verifies.

## Digests (sha256, first 16 hex)

- dataset.json 3c6dabbd68542aa2
- baseline.json 0697e768ceabaea5
- refit.json 2d3c8fedd964393c
- challenger-protocol.json 232fc25fcb56e9bd
- challenger.json 52c01c1f1129feb1
- dataset-ALL.npz 9cfc1268d7d8e627
- dataset-TOP250.npz 667d077c28e9d741
- challenger-ALL.npz a139910f4dc41326
- challenger-TOP250.npz 6159b9a1d7b89242

**Inputs** (full values in `dataset.json`):

| Input | sha256 |
|---|---|
| History manifest | `ebbcaf92…` |
| Price-basis sidecar | `333d0cdf…` |
| Replay generation, ALL | `59d8fcef…` |
| Replay generation, TOP250 | `f613f494…` |
| Published accuracy | `3901d96a…` |
| Earnings records | `52f4458c…` |
| Bhavcopy manifests | `bc8ec96b…` |
| MTO manifests | `04e3fb24…` |
| Symbol changes | `4b836d0a…` |

**Protocol:** canonical `e4702eda…`, written before any challenger score existed.

## Definitions

- **Information cutoff:** the origin's close, 15:30 IST.
- **Entry:** open of t+1. **Exit:** close of t+20. The simple return is exp(log return) − 1.
- **Price basis:** provider-adjusted, plus the exchange-verified sidecar (the v18b basis).
- **Incomplete paths:**
  - legacy rows need both endpoints;
  - strict rows also need every close from t+1 to t+20.
- **Terminal proceeds** without an exit close are UNKNOWN: unobservable, counted, never imputed.
- **Delivery receipt times are unknown** for historical data. The strict rule omits delivery. A one-session lag is reported only as an assumption.
- **Filings:**
  - the earnings features already select the latest version published by each cutoff, per security, basis and period (`earnings.compute`);
  - the announcement-store reader (I05) is not used by this replay;
  - the challenger uses no filing features.
- **Strict roster:** `pitroster` on 4,703 exchange bhavcopy files, 4,134 identities, 627 rename joins.
  - Broad: top 700 by as-of traded value, at least 120 observed days.
  - Liquid: top 250.

## Counts (per-origin identities asserted at all 407 origins)

Each identity was checked: eligible = observable + terminal unknown; legacy = strict with prediction + outside the roster; strict observable = full path + interior gap; roster = in store + not in store.

| Universe | Dates | Issuers (legacy / strict with prediction) | Eligible per origin | Strict roster | Strict roster not in store (no saved prediction) | In store, no saved prediction | Strict scored rows |
|---|---|---|---|---|---|---|---|
| ALL | 407 (399 scored) | 484 / 481 | 391.5 | 685.1 | 295.4 | 16.1 | 149,694 (375 per date) |
| TOP250 | 407 (397 scored) | 432 / 395 | 250.0 | 246.9 | 29.1 | 4.2 | 85,068 (214 per date) |

Each model had a forecast for every legacy row. Terminal-unknown rows: 6 (ALL) and 1 (TOP250). Interior gaps: 12 and 3 rows.

Scored-row coverage of the strict roster is about 55% (ALL) and 86% (TOP250). Most of the remainder are names outside the 499-name store, which no saved model can score.

## Baseline reconciliation

Date-balanced MAE, percentage points.

| Step | Universe | ZERO | HIST_MEAN | HIST_MEDIAN | R_BASE | R_EARN |
|---|---|---|---|---|---|---|
| Published (accuracy.json) | ALL | 8.4806 | 8.4682 | n/a | 8.4616 | 8.4590 |
| Reproduced (exact to 1e-9; bias and RMSE too) | ALL | 8.4806 | 8.4682 | n/a | 8.4616 | 8.4590 |
| Common legacy rows | ALL | 8.461 | 8.543 | 8.479 | 8.442 | 8.439 |
| Plus strict roster | ALL | 8.426 | 8.506 | 8.445 | 8.407 | 8.404 |
| Plus full path (strict) | ALL | 8.426 | 8.506 | 8.445 | 8.407 | 8.405 |
| Published | TOP250 | 8.1290 | 8.1123 | n/a | 8.1078 | 8.1073 |
| Reproduced (exact) | TOP250 | 8.1290 | 8.1123 | n/a | 8.1078 | 8.1073 |
| Strict | TOP250 | 7.990 | 8.056 | 8.005 | 7.974 | 7.974 |

**Saved ridge reproduced from code:** maximum |log difference| 0.0 at all 407 origins in both universes, with the same missing pattern. **The baseline reconciles.**

**Attribution**, ALL / TOP250, change in MAE:

| Source | Effect | Notes |
|---|---|---|
| Date set (8 early dates without at least 1,000 matured strict-history rows) | −0.020 / −0.026 pp on every forecast | |
| History window (2019+ instead of 2012+) | about +0.095 pp | HIST_MEAN only |
| Roster | −0.035 / −0.11 pp | |
| Missingness (full path) | +0.0002 pp | |
| Weighting | row-pooled MAE 0.10 / 0.05 pp **lower** than date-balanced | |
| Timing (refit with delivery omitted, vs same day) | +0.0034 / +0.0023 pp | |
| Timing (one-session lag, assumption) | +0.0014 / +0.0003 pp | |

No unidentified residual remains: published and common-row results match exactly.

**Strict paired results vs HIST_MEDIAN:** 95% moving-block bootstrap, block 26 origins.

| Forecast | ALL | TOP250 |
|---|---|---|
| R_BASE | +0.039 pp [0.005, 0.063] | +0.032 pp [0.005, 0.056] |
| R_EARN | +0.041 pp [0.007, 0.065] | +0.032 pp |
| ZERO | +0.019 pp [−0.093, 0.090] | n/a |
| HIST_MEAN | −0.061 pp | n/a |

**Bias:** ZERO −1.82 pp; the models −0.81 pp; HIST_MEDIAN −0.93 pp (ALL).

## Four-arm challenger

Strict rows, delivery omitted, the replay's folds, embargo and alpha budget. All results are **EXPLORATORY_HISTORICAL**.

| Arm | ALL MAE | Gain vs median [95%] | TOP250 MAE | Gain vs median [95%] | Holm p (margin 0.10) |
|---|---|---|---|---|---|
| A1 squared log, equal rows | 8.410 | +0.035 [0.001, 0.059] | 7.976 | +0.029 [0.002, 0.055] | 1.0 / 1.0 |
| A2 squared log, equal dates | 8.405 | +0.041 [0.006, 0.068] | 7.977 | +0.028 [0.003, 0.054] | 1.0 / 1.0 |
| A3 absolute simple, equal rows | 8.396 | +0.049 [0.004, 0.075] | 7.967 | +0.038 [0.004, 0.065] | 1.0 / 1.0 |
| A4 absolute simple, equal dates | 8.393 | +0.052 [0.008, 0.081] | 7.966 | +0.039 [0.006, 0.067] | 1.0 / 1.0 |

Comparator HIST_MEDIAN: 8.445 (ALL), 8.005 (TOP250). Every arm scores the identical rows.

## Decision: STOP THIS MODEL FAMILY

- Every arm's 95% **upper** bound is below the 0.10 pp margin, so the margin is excluded, not just unreached.
- The objective and weighting differences are about 0.01–0.02 pp.

**Open items:**
- A data dependency (not repaired): about 43% of the strict broad roster per date is outside the 499-name store. A survivorship-free store with saved predictions would be needed before any broad-universe claim.
- An owner decision is needed on the disclosure of midweek, excluded and after-sample rows after the confirmation decision (`IMPLEMENTATION_RECEIPT_20261124.md`, addendum).

## Verification of the release-boundary repair

**Command:** `python3 tools/verify_backend_suite.py --workers 4`, run after the release-boundary repair.

**Result:** **4,063 of 4,063 executed and passed**.
- 4 groups, all exit 0;
- 0 failures, 0 errors, 0 skipped;
- source digest unchanged during the run.
