# Research frontier: TRADE_STRUCTURE_A1 gates and two engineering fixes · 26 Nov 2026 (22:25–22:55 IST)

This follows the owner's research-frontier directive. The predictive run (Gate 5) is frozen but **not run**: the owner set it for after the Friday operations and after backup capacity is in place.

- **No new download.**
- **No outcome evaluated.**
- **Unchanged:** contracts, journals, scheduler and product.

## Engineering fixes (from the owner's code review)

**1. Executable top-20** (`precision_checks_20261126.py a3b`, output `precision-20261126/a3b_top20_executable.json`).
- **What changed:** picks are now made on the issued cross-section from predictions alone, before any label is known. Unresolved picks are counted and bounded at the origin's lowest and highest resolved return. Previously the top-20 was selected among label-resolved rows.
- **Effect:** immaterial. Only 1–3 picks are unresolved across 407 origins.

| Variant | Top-20 excess (pp) | Bounds |
|---|---|---|
| A (STACK) | 0.689 | [0.685, 0.696] |
| B | 0.673 | [0.669, 0.680] |
| C | 0.749 | [0.740, 0.770] |
| D | 0.528 | no unresolved picks |

**2. SEC denominator and vintages** (`sec_guidance_extract.py`).
- **Denominator:** scheduled releases are now enumerated from the filing list, independent of extraction. A release whose period fails to parse stays in the denominator as UNPARSED. None did, so the counts are unchanged: ACN 11 of 11, CTSH 8 of 11.
- **Interim releases** are kept as separate information vintages. Example: Cognizant's Q1 2020 pair now records the 9 Apr 2020 interim release (preliminary 3.4–3.6% constant-currency growth), which preceded the scheduled 7 May result.

## TRADE_STRUCTURE_A1 (`tools/personal/trade_structure_a1.py`)

### Gate 1, novelty: PASS for trade counts; overnight gaps only partly new

- **Trade counts:** no study has used the number of trades or the average trade value. The `avg_trade…` hits are `avg_traded_value`, a liquidity floor.
- **Overnight gaps:** the raw daily gap was one input channel of the ENS_RANK_E1 sequence learners. A1 has no explicit overnight/intraday decomposition.

### Gate 2, source: PASS

Census of all 4,810 held bhavcopy files (`trade-structure-a1/census_files.csv`):
- **Presence:** the trade-count field (`TOTALTRADES` in the old format, `TtlNbOfTxsExctd` in UDiFF) is in every file from mid-2011 on (52.6% of 2011 files, 100% from 2012), with no parse errors.
- **Validity:** on EQ/BE/BZ rows the field is finite, positive and an integer (100%), and never exceeds traded quantity.
- **Units:** continuous across the July 2024 format change. Median value per trade was about ₹9.6k in old-format 2024 and ₹10.1k in UDiFF 2024.

### Features (outcome-blind)

**Matching:** each issuer-session is matched to its bhavcopy row by a symbol of its frozen identity **and** exact raw close. 2,419,295 sessions matched with 0 ambiguous; the unmatched sessions are mainly before the field existed. The source is survivorship-free: delisted names are in the exchange files.

**Definitions:**
- Average trade value A = turnover ÷ trades.
- Windows are disjoint: short [i−20, i], long [i−83, i−21]; sessions with |log return| > 0.4 are excluded.

| Feature | Definition |
|---|---|
| `ats_lvl63` | log median A over [i−62, i] |
| `ats_chg21` | log(median A, short window ÷ long window) |
| `trd_chg21` | the same ratio for the trade count |
| `on21`, `id21` | sums of adjusted overnight log(O/C₋₁) and intraday log(C/O) |
| `oid_contrast21` | id − on |

**Coverage:** about 100% of all A1 rows from 2012.

### Gate 4, redundancy against the 53 A1 features (outcome-blind; `gate4.json`)

| Feature | Max \|median within-origin rank corr\| | Median rank-space R² on all 53 | Closest A1 feature |
|---|---|---|---|
| `ats_chg21` (gated) | 0.49 | **0.52** | volume_trend |
| `trd_chg21` | 0.62 | 0.61 | volume_trend |
| `ats_lvl63` | 0.69 | 0.65 | log_traded_value |
| `on21` | 0.29 | 0.41 | range21 |
| `id21` | 0.86 | 0.84 | mom21 |
| `oid_contrast21` (gated) | 0.61 | **0.602** | mom21 |

**Decision:**
- **Trade family:** PASS. About 48% of the average-trade-size change is not explained by A1.
- **Overnight/intraday contrast:** **STOP**, failing the pre-set R² ≤ 0.6 rule by 0.002.
- **`on21`:** it alone looks distinct, but it was not the gated feature. Testing it now would be selection after the result, so it is recorded as an observation only.

### Gate 5: frozen, not run

**Freeze:** protocol `5bfea7b5…`, script `8c34eab6…`.

**Hypotheses:**
- **Primary:** TRADE_STACK, i.e. A1's design + `ats_lvl63`, `ats_chg21`, `trd_chg21` with A1's own objective, against the saved STACK.
- **Secondary:** TRADE_C, the rank objective with a raw average, against C (exploratory comparator).

**Rules:** the v11 decision rule, Holm over the two, a within-origin permuted-feature placebo refit, and the executable top-20 descriptive.

**Disclosure:** an earlier freeze (`61841c0a…`, script `9470546d…`) was superseded before any evaluation.
- At 22:45 IST I started `run` by mistake while meaning only to check its guard. It was outside the weekly window, so it began fitting.
- It was stopped during the first walk-forward fits. No prediction or result file was written, and no IC was computed.
- The protocol was then re-frozen with a hard `NOT_BEFORE = 2026-11-30 06:30 IST` guard. `run` now refuses before then, and still refuses inside any Friday 16:00 – Monday 06:30 window.
- The superseded protocol is kept as `protocol.superseded-61841c0a.json`.

**Tests:** `backend/tests/test_trade_structure_a1.py`, 3 tests. They cover both file formats, the trade-count validity guards, an unknown schema, disjoint windows, the decomposition identity and the window refusal.

## Owner-facing items from this directive (no action taken)

- **SEBI/NSE research-data channel.** The December 2024 circular allows up to 2 GB a year free for eligible researchers. It needs an academic project through VIT and the supervisor, and the owner's eligibility check. Nothing was requested.
- **Trade-wise FPI records.** SEBI publishes them with a six-month delay, so they cannot drive a contemporaneous predictor. Parked. Nothing was downloaded.
- **CDSL fortnightly sector FPI flows.** The first-publication clock is unverified. Not started.


## Gate 5 result (run 2 Dec 2026, 01:16 IST, after the not-before date; one run): FUTILE

**Run details:**
- **Freeze:** protocol `5bfea7b5…`, script `8c34eab6…`. Both were verified at run time, together with the input and A1-artifact hashes.
- **Outputs:** results.json `47b9cb13…`, predictions.csv.gz `657e75e4…`.
- **Sample:** 407 exposed origins. Inference uses the ADR-FC-02 conservative p and a 26-origin block bootstrap.

| Score | IC | 95% CI |
|---|---|---|
| STACK (incumbent) | 0.0518 | [0.027, 0.082] |
| TRADE_STACK (A1 objective + trade family) | 0.0488 | [0.022, 0.081] |
| C (rank objective, raw average) | 0.0620 | [0.036, 0.091] |
| TRADE_C (rank objective + trade family) | 0.0633 | [0.037, 0.094] |
| Placebo (trade features permuted within origin, A1 objective) | 0.0526 | [0.027, 0.083] |

| Comparison | Gain | 95% CI | Holm p | One-sided upper | Positive origins / years | Decision |
|---|---|---|---|---|---|---|
| **Primary** TRADE_STACK − STACK | −0.0030 | [−0.0092, +0.0020] | 0.90 | 0.0012 | 45% / 3 of 8 | **FUTILE** |
| Secondary TRADE_C − C | +0.0013 | [−0.0034, +0.0059] | 0.68 | 0.0052 | 53% / 5 of 8 | **FUTILE** |

**Placebo control:** +0.0008 [−0.0038, +0.0039], passes.

**Reading:** trade-count and average-trade-size information is new relative to A1 (Gate 4: about 48% of the size change is unexplained). Even so, it adds no ranking information on these origins, under either training objective. Every upper bound is below the 0.010 margin.

**Unchanged:** the overnight/intraday decomposition (stopped at Gate 4), and C as an exploratory comparator with no promotion.

**Reopen condition:** none for this family. A different microstructure source (order-book or tick data through the academic channel) would be a new mechanism, not a rerun.
