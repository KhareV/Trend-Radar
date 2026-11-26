# Benchmark verification and freeze · 25 November 2026

**Status:** **HISTORICAL REPLAY** on exposed data only.

**Starting evidence:**
- `CORPORATE_ACTION_RECONCILIATION_20261125.md`;
- the frozen liquid-250 issuance manifest (canonical hash `51b5c43b…`).

**Not touched:**
- the original saved forecasts;
- the frozen benchmark copies;
- the reconciled labels (all read only);
- the retired four-arm family;
- the DIST_RISK_v1 contract;
- the live journal (sealed);
- the Friday scheduler.

No model was fitted.

## Commands and digests

**Commands:**
1. `backend/.venv312/bin/python tools/personal/benchmark_verify_20261125.py clock`
2. `backend/.venv312/bin/python tools/personal/benchmark_verify_20261125.py compare`

The identical-row effect table comes from a short script recorded in the run log (`v1-v2-effect.json`).

**Output folder:** `private-data/research/benchmark-verify-20261125/`.

| Artifact | sha256 (first 16 hex) |
|---|---|
| `benchmark_verify_20261125.py` | `cb511d19408d1876` |
| `labels-v2.csv.gz` (columns `frozen`, `v1`, `v2` per issued grid row) | `9207d0d8a86686e5` |
| `clock.json` | `3e52eeaf84fedb66` |
| `compare.json` | `c57ce2a9fc68b937` |
| `v1-v2-effect.json` | `d899df4392e92cc9` |
| **`BENCHMARK_V2_FREEZE.json`** (the frozen benchmark version) | `2414b82a70cfc3b2` |

## 1. Session clock

**Documented policy** (`app/forecast/tradingcal.py`):
- A **regular** session is a Monday to Friday that is not a holiday.
- Special weekend sessions are never regular.
- Entry is the first regular session after the origin.
- Exit is the 20th regular session, counting the entry as the first.
- The label is available at the exit session's close.

**Independent enumeration from held exchange evidence:**
- A weekday with an exchange daily file is a regular session.
- The exception is a Diwali **Muhurat-only** weekday: an Oct/Nov file whose total traded value is below 30% of the trailing 20-file median. 13 such days are found.
- 2017-07-10 is also low-turnover, but it was an exchange outage and remains regular.
- A weekday without a file is a holiday.
- None of the files falls on a holiday listed in the held 2026 master.

**Where the benchmark's calendar departs from the policy.** The benchmark counts sessions on a calendar taken from the provider's index history, which has a different set of days:

| Departure | Days |
|---|---|
| Regular sessions **missing** from the provider-derived calendar, with files held | 19 since 2011; 2 inside exposed windows (2019-02-13, 2019-03-29); 2019-01-01 feeds only the history pool |
| Non-regular sessions **counted** by the panel | Muhurat weekdays 2017-10-19, 2018-11-07, 2021-11-04, 2022-10-24, 2024-11-01, 2025-10-21; the Saturday session 2025-02-01 |
| Weekend Muhurat and Saturday sessions with no file | Counted by neither clock. **Index unaffected**; their price moves were already restored in the reconciliation (prices, not indices) |

**Result over the 407 exposed origins:**

| Check | Count |
|---|---|
| Entry date matches | 406 |
| Exit date matches | 378 |
| Exit one regular session later under the policy (a Muhurat weekday or the Saturday was counted inside the window) | 19 |
| Exit one regular session earlier (a missing regular session inside the window) | 8 |
| Benchmark exit on a non-regular session | 2 |
| Origin not a regular session | 1 (2022-10-24, a Muhurat Monday, kept as an information cutoff: its close is real) |

The two non-regular exits are 2025-01-06 → exit 2025-02-01 (Saturday) and 2025-09-22 → exit 2025-10-21 (Muhurat). Over the full 2012–2026 grid, 89 exits and 5 entries differ.

**Representative cases:**

| Case | Origin | Benchmark entry → exit | Policy entry → exit | Example label (frozen / reconciled v1 / clock-corrected v2) |
|---|---|---|---|---|
| Ordinary (378 origins) | 2019-01-07 | 01-08 → 02-04 | Same | RELIANCE 16.81 / 16.81 / 16.81% |
| Muhurat weekday counted inside the window (17 origins) | 2021-10-11 | 10-12 → 11-10 | 10-12 → **11-11** | RELIANCE −3.60 / −3.60 / **−3.42%** |
| Muhurat as the **entry** (the benchmark bought at the 1-hour Diwali session's open) | 2025-10-20 | **10-21** → 11-19 | **10-23** → 11-20 | HDFCBANK −1.13 / −1.13 / **−0.70%** |
| Saturday session plus missing file (4 origins; one exits on it) | 2025-01-06 | 01-07 → **02-01** (no file) | 01-07 → **02-03** | HDFCBANK unscored / −1.40 / **−2.16%** |
| Regular session missing from the calendar (8 origins) | 2019-01-21 | 01-22 → 02-19 | 01-22 → **02-18** | RELIANCE −0.53 / −1.36 (move of 02-13 restored) / **−1.03%** |

**Restored prices vs changed indices** (exposed rows):

| Change | Rows |
|---|---|
| Reconciliation restored a missed session's price move | 10,526 |
| Clock changed the entry or exit index | 6,732 |
| Both | 2,548 |
| Clock correction undecidable because a corporate action fell between the two exits (kept at v1) | 0 (5 on the pre-exposure grid) |

**Reach into training and features:**
- **Training cutoffs:**
  - every matured label pair the comparator used, (j, i) with j + 22 ≤ i, was checked: 229,927 pairs;
  - **0 have a policy exit on or after the using origin's date**;
  - the 2-session embargo absorbs every one-session shift, so **no target leaks into a cutoff**.
- **Feature lookbacks:**
  - 254 of 407 origins (59,524 issued rows) have a 253-bar lookback that counts a non-regular bar;
  - 67 origins (15,937 rows) have a lookback that misses a regular session.
  - The frozen issuance used those panel features and is **kept unchanged**: eligibility is a frozen input, not a target.
  - The next candidate must compute its features on the policy clock.

**The historical target was wrong in 6,732 exposed rows.** The corrected replay is versioned as **v2**. Effect on **identical rows** (95,893 scored stock-dates, 407 dates; date-balanced MAE, pp):

| Group | Rows | ZERO v1 → v2 | HIST_MEDIAN v1 → v2 | Median − zero, MAE gain v1 → v2 [95% block, v2] |
|---|---|---|---|---|
| Previously covered | 84,958 | 7.992 → 8.003 | 7.982 → 7.993 | +0.011 → +0.010 [−0.021, +0.049] |
| Newly covered | 10,935 | 9.627 → 9.632 | 9.685 → 9.689 | −0.058 → −0.057 [−0.098, −0.018] |
| **Union** | 95,893 | 8.231 → **8.240** | 8.226 → **8.236** | +0.004 → **+0.004** [−0.027, +0.041] |

**The clock moves error levels by about 0.01 pp and the paired comparison by less than 0.001 pp.**

## 2. ZERO vs the matured median with actual forecast disagreement

**Pair.** d = |error of ZERO| − |error of HIST_MEDIAN| per row (positive favours the median), averaged per date, then over dates (equal-date weighting).

**Forecast spread:** the actual spread on each row is |median − 0|, identical within a date. Its mean is **0.416 pp**.

**Reconciliation of all 95,927 issued stock-dates, each in exactly one class:**

| Class | Stock-dates | Meaning |
|---|---|---|
| Documentary | 86,652 | Label from exchange records only |
| Proxy-labelled | 8,969 | Rests on provider split terms (corroborated by price) or on an unarchived session's PREVCLOSE taken as its close |
| Uncertain | 272 | Frozen value kept; evidence incomplete |
| Unscored | 34 | Merger or terminal consideration unknown |
| **Total** | **95,927** | Asserted equal per date |

Both comparators exist on all 407 dates. **The coverage gap where either prediction is missing is 0.**

**Bounds** (shifts of the mean over dates, pp), from narrowest to widest:

| Layer | Basis | Shift of the mean over dates | Envelope with the 95% block interval |
|---|---|---|---|
| Sampling only | 26-origin moving-block bootstrap of the 407 date means | n/a | **[−0.027, +0.041]**, point **+0.004** |
| Central assumption-based sensitivity | Uncertain labels within their evidence range: frozen value vs the move neutralised, or an entitlement worth the ex-date move | [0.000, +0.001] | [−0.027, +0.041] |
| **Documentary (assumption-free)** | Uncertain **and** unscored rows free within ±spread. This holds for any label, because \|(\|y−a\| − \|y−b\|)\| ≤ \|a−b\| | [−0.001, +0.002] | **[−0.028, +0.042]** |
| Plus proxy assumptions failing | Proxy rows also free within ±spread | [−0.044, +0.037] | [−0.071, +0.078] |
| Plus actions never identified | 46 sub-threshold candidate rows (28–35% falls or 40–60% rises with no record) also free | ≈ ±0.0003 | **[−0.071, +0.078]** |

**How both enter a 0.10 pp decision.**
- A claim that one forecast beats the other by the margin needs the **lower** edge of the chosen envelope above +0.10 pp, or the upper edge below −0.10.
- A claim that they are equivalent within the margin needs the whole envelope inside (−0.10, +0.10).
- The sampling interval is the primary statistic. The label layers widen it additively; the bounds are not resampled.
- Here even the widest envelope, **[−0.071, +0.078]**, lies inside ±0.10.
- **Conclusion:** the matured median and zero are **equivalent within 0.10 pp** on this population. Neither beats the other by the margin, and the conclusion survives every label check.
- The newly covered names alone are a different matter: v2 gain −0.057 [−0.098, −0.018]. There the median is slightly worse than zero, and that group stays out of scope for stand-alone claims.

## 3. Decision

**Usable population:**
- the frozen as-of **liquid-250 union**: 407 exposed weekly origins (2019-01-07 to 2026-10-19), 95,927 issued stock-dates, 594 issuers;
- scored 95,893;
- the 34 terminal-unknown rows stay in the denominator.

**Usable endpoint: PRICE_RETURN, version v2.**
- One share bought at the raw open of the first **regular** session after the origin.
- Valued at the raw close of the **20th regular session**.
- Share-count changes by documented terms; exchange-valued entitlements at the exchange's re-basing; unarchived-session moves restored from the next file's PREVCLOSE.
- Dividends excluded. SHAREHOLDER_RETURN_DIV is a separate label, available for store names only.

**The comparator conclusion survives** the clock check, the reconciliation and every label bound: median ≈ zero, within ±0.08 pp at worst.

**Smallest unresolved data dependency that could change it.** Of all the layers, only the proxy-assumption layer moves the envelope materially (±0.04 pp). Even then the conclusion holds with 0.02 pp to spare. The smallest record that would remove that layer is **the exchange's corporate-actions list (ex-date, purpose, terms) for the liquid-250 roster**, which would replace the provider's split terms. Two other items are smaller still:
- the daily files of the unarchived weekend sessions (Muhurat Sundays, the 2020/2024/2026 Saturday and Sunday sessions);
- merger consideration for the 34 terminal rows.

Any new collection waits on ADR-FC-01.

**Benchmark frozen** as **TR_LIQ250_BENCHMARK_V2** (`BENCHMARK_V2_FREEZE.json`, sha256 `2414b82a…`). It holds:
- the population, endpoint and v2 labels;
- the comparator and weighting definitions;
- the label-allowance rule;
- hashes of every input and script.

**Baseline cleanup stops here.** The next distinct research candidate is evaluated against this version, with its features computed on the policy clock. The four-arm family stays retired. The live confirmation stream stays sealed, and its disclosure question (midweek, excluded and after-sample rows) is still the owner's.
