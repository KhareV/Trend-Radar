# Corporate-action reconciliation of the exposed liquid-250 benchmark · 25 November 2026

**Status:** **HISTORICAL REPLAY**. Delivered before any further model is fitted.

**Continues from:** `LIQUID250_BENCHMARK_AND_SOURCE_DECISION_20261125.md`.

**Question:** are the 20-session return labels reliable enough to distinguish a 0.10 pp improvement between models?

**Answer:** yes, for the reconciled union population, with a stated label allowance (decision at the end).

**Not touched:**
- the saved replay predictions;
- the retired four-arm study;
- the DIST_RISK_v1 contract;
- the live journal;
- the Friday scheduler.

No live outcome was read. Nothing was collected: only held records were used, under ADR-FC-01.

## Commands and digests

**Commands:**
1. `backend/.venv312/bin/python tools/personal/ca_reconcile_20261125.py freeze`
2. `backend/.venv312/bin/python tools/personal/ca_reconcile_20261125.py evidence`
3. `backend/.venv312/bin/python tools/personal/ca_reconcile_20261125.py measure`
4. `backend/.venv312/bin/python tools/personal/ca_cases_20261125.py`

**Output folder:** `private-data/research/ca-reconcile-20261125/`.

| Artifact | sha256 (first 16 hex) |
|---|---|
| `ca_reconcile_20261125.py` | `f4c4f3d7cc0769d0` |
| `ca_cases_20261125.py` | `aa46c1aa1fb137c6` |
| `frozen-benchmark.json` (copies and hashes of the benchmark artifacts) | `751771c5e75541b5` |
| `evidence.json` | `e7f8f2bf1d440fd3` |
| `labels.csv.gz` | `a165af5bd400ae2c` |
| `dividends.csv.gz` | `653784385a241369` |
| `raw-panel.npz` | `37188b51fcd177e3` |
| `measure.json` | `99960f25c2bb6b96` |
| `cases.json` | `4b14b29d3c253cf9` |

## 1. Frozen benchmark and definitions

**Frozen copies** in `frozen-benchmark/`, each hash-checked against the source:

| Artifact | sha256 prefix |
|---|---|
| `issuance.json` (canonical issuance hash `51b5c43b…`) | `70b0f3e2…` |
| `issuance.npz` | `6a869394…` |
| `availability.json` | `2c25f9f1…` |
| `availability.npz` | `00a4b4ba…` |
| `basis.json` | `a07c94f4…` |
| `benchmark.json` | `5a89ba7c…` |
| The benchmark script | `7d822a9f…` |

**Unchanged:** the population (issued set), the comparators (ZERO; HIST_MEDIAN = pooled median of matured issued-and-scored grid rows from 2012, j + 22 ≤ i) and equal-date weighting. The comparator is recomputed on whichever label set is being scored.

**Primary target, unchanged: PRICE_RETURN.**
- The position is bought with **one share** at the raw open of t+1 and valued at the raw close of t+20.
- **Splits, bonuses and consolidations** multiply the share count by their terms.
- **Entitlements the exchange valued** by re-basing PREVCLOSE on the ex-date (rights, demergers, schemes) are valued at that re-basing. This is equivalent to selling the entitlement at the exchange's theoretical value.
- **Cash dividends are excluded.**

**Secondary target, separate label: SHAREHOLDER_RETURN_DIV.**
- The primary target plus cash dividends with ex-date in t+2 to t+20, per share, not reinvested.
- Dividend records exist only for names in the store.

## 2. Evidence inventory (held records only)

| Source | Scope held | Gives | Quality |
|---|---|---|---|
| Exchange corporate-actions list (`news/nse-corporate-actions`, targeted 22 Nov collection) | **21 symbols** with records (22 fetched) | Ex-date, type, terms in the subject (e.g. "Face Value Split (Sub-Division) – From Rs 5/- To Re 1/-") | Highest; tiny scope |
| Exchange daily files (bhavcopy, 4,703 + 102 off-calendar) | Every identity | PREVCLOSE re-basing (the exchange's own adjustment), ISIN change, raw open and close | Exchange record. A move or an ISIN change only flags; it never sets terms |
| Exchange notices (`nse-announcements`) | **429 symbols**, store names only | Action type and record date with announcement timestamp; terms rarely | Exchange record; type and date |
| Provider records (`history-max` Dividends / Stock Splits) | **451 symbols**, store names only | Split or bonus ratio, dividend amount (provider amounts are split-adjusted; restored) | Third party |
| NSE masters (symbol change, delisted, EQUITY_L) | All | Identity joins, delisting events | No terms |

**Records found:**

| Source | Records |
|---|---|
| Provider | 517 splits or bonuses; 9,799 dividends |
| Exchange notices | 78 bonus, 54 split, 22 rights, 13 scheme, 2,911 dividend |
| Exchange list | 9 split, 9 bonus, 5 rights, 7 scheme, 287 dividend, 57 other |

**No exchange action record of any kind is held for the 202 newly covered issuers.** They lie outside the store, the notice archive and the targeted list.

**Found while building the evidence: the exchange chain drops whole sessions.**
- At 48 sessions the daily files' PREVCLOSE disagrees with the previous archived close for most securities.
- 27 of these are **real sessions missing from the panel calendar** (it is taken from the provider's index history) whose daily files **are held**, e.g. 2019-01-01, 2019-02-13 and 2019-03-29.
- The rest are **unarchived special sessions** (the session names are inferred from the calendar position of each gap): Muhurat (2019-10-27, 2020-11-14, 2023-11-12, 2026-11-08), Saturday sessions (2020-02-01, 2024-01-20, 2024-03-02, 2024-05-18) and budget days (2025-02-01, 2026-02-01).
- The frozen chain silently omitted each such session's price move.
- **Restoration:**
  - from the held file's close where it exists, which also separates a stock's own re-basing on the next session;
  - otherwise from the next file's PREVCLOSE, with a restoration above 10% marked unresolved (confounded).

**The missing 1 Feb 2025 file:**
- No copy exists in any local archive searched (the research store and Downloads).
- Its closes are recovered from the 3 Feb 2025 file's PREVCLOSE, an exchange record: 1,666 securities.
- Check against the provider's 1 Feb day move: **462 of 463** store names match to within 0.05%.
- The frozen benchmark keeps its INVALID_OPERATIONAL_WEEK disposition. The reconciled population includes the week's 234 stock-dates with evidence class EXCHANGE_NEXT_FILE_PREVCLOSE.

## 3. Hand-reconciled cases

Each case holds 1 share from the raw open of t+1. Return = shares × exit close / entry open − 1.

| Case | Origin, window | Evidence (source, date; known at issuance?) | Entry open | Shares / entitlement at exit | Exit close | Frozen label | Reconciled PRICE_RETURN |
|---|---|---|---|---|---|---|---|
| **Split**, TATASTEEL 1:10 | 2022-07-04 (entry 07-05, exit 08-01) | Provider split ×10 on 2022-07-28 (later evidence). Exchange notice "record date … Split" announced 2022-07-08 17:03 (after the cutoff, so not known at issuance). Daily file: PREVCLOSE 959.40 not re-based, close 100.35; ISIN change on 07-29 (flag) | 862.00 | 10 shares | 108.25 | −87.44% | **+25.58%** (provider's own: +25.58%) |
| **Bonus**, BPCL 1:1 | 2024-05-27 | Exchange notice "record date for Bonus is 22-Jun-2024", announced 2024-05-09 18:12 (**known at issuance**). Provider ×2 on 2024-06-21. Daily file not re-based (close/prevclose 0.491) | 657.95 | 2 shares | 296.30 | −54.97% | **−9.93%** |
| **Rights**, M&MFIN 2020 | 2020-06-29 | Exchange notice of the rights record date (announced 2020-07-20, later). **No exchange re-basing**; terms not in any held record | 172.40 | 1 share plus an entitlement of **unknown value** | 128.80 | −25.29% | **UNRESOLVED**: frozen value kept; bound = the ex-date move |
| **Merger, unknown proceeds**, HDFC Ltd into HDFC Bank | 2023-06-19 (last HDFC bar 2023-07-12) | No HDFC notice is held (not a store name). The held HDFC Bank notices never state the swap ratio | 2,653.95 | Unknown number of HDFC Bank shares | None | TERMINAL_CONSIDERATION_UNKNOWN | **UNRESOLVED**: stays in the issuance denominator, unscored |
| **Dividend window**, BPCL ₹58 | 2021-08-23 | Provider dividend 58.0 on 2021-09-16 (later evidence) | 453.00 | 1 share plus ₹58 cash | 413.80 | −8.65% | PRICE_RETURN **−8.65%** (unchanged). SHAREHOLDER_RETURN_DIV **+4.15%** |
| **Provider adjustment on the wrong date**, TATACOMM | 2019-08-26 | No event in the daily files. The provider's raw price switches level inside the window | 420.00 | 1 share | 372.80 | −11.24% | **−11.24%** (exchange basis unaffected; the provider shows +42.96%) |
| **Demerger without re-basing**, VEDL | 2026-04-06 | Exchange list: scheme, ex-date 2026-04-30. The exchange did **not** re-base (close/prevclose 0.351). The frozen chain's split check had neutralised it as if it were a split | 700.05 | 1 share plus shares of the resulting companies of **unknown value** | 316.40 | +28.76% | **UNRESOLVED**: true value lies between −54.80% and +28.76%; frozen value kept |
| **Genuine crash**, YESBANK | 2020-02-17 | −56.1% on 2020-03-06. No action record; the provider's split-adjusted series moved identically | 37.35 | 1 share | 60.45 | +61.85% | **+61.85%** (kept; GENUINE_MOVE_CORROBORATED) |

Evidence available at issuance (notices announced before the origin's 15:30 IST close) is kept separate from evidence used later to resolve the outcome. In these cases only BPCL's bonus notice was known at issuance.

## 4. Effect on the same rows

**Classes of the 182,142 issued grid rows with both endpoints:**

| Class | Rows |
|---|---|
| No event | 136,426 |
| Resolved | 31,943 |
| Dividend records only (no price-return change) | 13,323 |
| **Unresolved** | **435** |
| Genuine move corroborated | 8 |
| ISIN change only | 7 |

**Exposed origins:**

| Correction | Stock-dates | Changed > 0.01 pp | Mean \|change\| | 99th percentile | Store rows matching the provider within 0.05 pp, before → after |
|---|---|---|---|---|---|
| Session-gap restoration only | 10,495 | 10,438 | 1.63 pp | 8.4 pp | 3.1% → **88.3%** (mean \|diff\| 1.72 → 0.14 pp) |
| Share-count correction | 339 | 337 | 35.5 pp | 107 pp | 0.0% → **95.5%** (mean \|diff\| 34.9 → 0.66 pp) |
| Recovered week 2025-01-06 (previously unscored) | 234 | n/a | n/a | n/a | n/a |
| Unresolved (frozen value kept) | 272 | n/a | n/a | n/a | n/a |
| No event or dividend only | 84,779 | 0 | n/a | n/a | n/a |

**Date-balanced MAE (pp):**

| Group | Label set | Dates | Stock-dates | Issuers | ZERO MAE; bias; RMSE | HIST_MEDIAN MAE; bias; RMSE | Median − zero, MAE gain [95% block] |
|---|---|---|---|---|---|---|---|
| Previously covered | Frozen | 406 | 84,735 | 394 | 8.084; −1.23; 11.53 | 8.075; −0.89; 11.51 | +0.008 [−0.015, +0.039] |
| | Values corrected, same rows | 406 | 84,735 | 394 | 7.992; −1.35; 11.24 | 7.981; −0.94; 11.20 | +0.011 [−0.019, +0.049] |
| | **Reconciled (plus the recovered week)** | **407** | **84,958** | **394** | **7.992; −1.34; 11.23** | **7.982; −0.92; 11.20** | **+0.011 [−0.020, +0.049]** |
| | Reconciled, unresolved dropped | 407 | 84,754 | 394 | 7.968 | 7.957 | +0.011 [−0.020, +0.051] |
| Newly covered | Frozen | 406 | 10,924 | 202 | 9.622; −0.31; 14.67 | 9.668; +0.03; 14.67 | −0.047 [−0.083, −0.013] |
| | Values corrected, same rows | 406 | 10,924 | 202 | 9.634 | 9.692 | −0.057 [−0.099, −0.018] |
| | **Reconciled** | **407** | **10,935** | **202** | **9.627; −0.31; 14.70** | **9.685; +0.10; 14.70** | **−0.058 [−0.100, −0.018]** |
| | Reconciled, unresolved dropped | 407 | 10,867 | 201 | 9.439 | 9.498 | −0.058 [−0.101, −0.017] |
| **Union** | Frozen | 406 | 95,659 | 594 | 8.311; −1.09; 12.00 | 8.308; −0.75; 11.98 | +0.003 [−0.020, +0.033] |
| | Values corrected, same rows | 406 | 95,659 | 594 | 8.231 | 8.226 | +0.005 [−0.025, +0.042] |
| | **Reconciled** | **407** | **95,893** | **594** | **8.231; −1.19; 11.75** | **8.226; −0.77; 11.72** | **+0.004 [−0.025, +0.041]** |
| | Reconciled, unresolved dropped | 407 | 95,621 | 593 | 8.188 | 8.183 | +0.005 [−0.026, +0.043] |

**Decomposition of the HIST_MEDIAN MAE change** (pp), from frozen to reconciled with unresolved rows dropped:

| Group | Value correction (same rows) | Row change (recovered week) | Row loss (unresolved dropped) |
|---|---|---|---|
| Previously covered | −0.094 | +0.001 | −0.025 |
| Newly covered | +0.024 | −0.007 | −0.187 |
| Union | −0.082 | −0.000 | −0.043 |

ZERO moves alike. **Label correction changes the level of every comparator's error by about 0.08 pp**, which is close to the 0.10 pp margin. It moves the **paired** comparator difference by at most 0.011 pp: union +0.003 → +0.004; newly covered −0.047 → −0.058.

**Unresolved stock-dates on the exposed origins: 272 of 95,893 (0.28%)**:
- previously covered: 204;
- newly covered: 68.

| Cause (grid-wide rows) | Rows |
|---|---|
| Rights or scheme entitlement without exchange re-basing (notice) | 97 |
| Session gap confounded (unarchived session, restoration > 10%) | 79 |
| Price jump with no action record | 72 |
| Bonus notice without terms | 37 |
| Entitlement without re-basing (exchange list) | 16 |
| Record–price conflict | 12 |
| Split notice without terms | 3 |

**Can their effect be bounded?** Each unresolved row's true label lies between its frozen value and the alternative. The alternative is the price move neutralised, or the entitlement worth the ex-date move (a stated assumption). For any two models whose forecasts differ by at most s on a row, the row's contribution to their paired MAE difference can change by at most 2 · min(|label range|, s).

**Bound on a paired 0.10 pp model comparison**, date-balanced, pp, as the mean over dates (largest single date in brackets):

| Forecast spread s | Union | Previously covered | Newly covered |
|---|---|---|---|
| 1 pp | 0.005 (0.07) | 0.004 (0.04) | 0.015 (0.50) |
| 2.5 pp | 0.012 (0.18) | 0.010 (0.11) | 0.037 (1.25) |
| 5 pp | **0.023** (0.35) | 0.018 (0.22) | **0.073** (2.50) |
| 10 pp | 0.042 (0.70) | 0.032 (0.44) | **0.145** (5.00) |

**Not detectable from held records:** share-count actions that move the price by less than 35% (e.g. a 2:3 bonus) in names with no record. Windows with a 28–35% fall or a 40–60% rise number 16 of 10,401 rows for non-store names and 100 of 85,526 for store names. They are too few to move the bound materially.

**Secondary label, SHAREHOLDER_RETURN_DIV** (store-mapped rows only; 85,526 stock-dates, 9,061 with a dividend; 407 dates):

| Label | ZERO | HIST_MEDIAN |
|---|---|---|
| PRICE_RETURN | 8.003 | 7.992 |
| SHAREHOLDER_RETURN_DIV | 8.013 | 7.998 |

- Dividends raise realised returns, so bias becomes more negative: ZERO −1.33 → −1.44 pp.
- The comparator median here comes from the price-return pool; it is not recomputed on dividend-inclusive returns.
- No dividend records exist for the newly covered names, so this label cannot be built for the union.

## 5. Decision: PROCEED ON THE RECONCILED POPULATION, WITH A STATED LABEL ALLOWANCE

**Population:** the reconciled exposed liquid-250 union.
- 407 dates, 95,893 stock-dates, 594 issuers.
- Corrected values plus the recovered week 2025-01-06.
- The 272 unresolved stock-dates are carried at their frozen values.
- 34 merger and terminal rows stay in the denominator, unscored.

**The labels can distinguish a 0.10 pp improvement between models.**
- The paired effect of every unresolved row is bounded at **0.023 pp mean over dates for forecasts within 5 pp of each other** (0.042 pp at 10 pp).
- So a comparison qualifies when its paired lower bound clears **0.10 pp plus the allowance** computed at the comparison's own forecast spread.
- Report all three alongside: dropping the unresolved rows, the frozen labels, and the bound.

**Scope limit inside this decision:** no stand-alone claim about the **newly covered** names. Their allowance reaches 0.07–0.15 pp at realistic spreads, and no exchange action record is held for any of them.

**Smallest external dependency** for removing the allowance, or for claims on newly covered names: the exchange's corporate-actions list (ex-date, purpose, terms) for **every** identity in the liquid-250 roster, plus scheme or merger consideration records. Collecting it is new bulk collection, which waits on ADR-FC-01.

**Still open:** the owner's earlier decision on disclosing midweek, excluded and after-sample confirmation rows. The live confirmation stream and the Friday schedule are untouched.
