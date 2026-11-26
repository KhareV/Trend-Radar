# Range factorial: volatility scale × residual pool · RANGE_FACTORIAL_R1 · 25 November 2026

**Status:** **EXPLORATORY_HISTORICAL**, on previously exposed data. This is a separate research version.

**Not read or changed:** DIST_RISK_v1, the Friday issuance, the confirmation contract and its rules, and TR_LIQ250_BENCHMARK_V2 (frozen).

## Registry check

**Not a duplicate.**
- v13 (`preregistration-long-v13-distribution.json`) compared:
  - D_RISK and D_EWMA: time-varying scale × pooled standardised residuals;
  - B_POOL: fixed scale × pooled;
  - B_HIST: fixed scale × the stock's own history.
- v17 decomposed v13 by cohort only.
- No study separated the two choices, and the cell **time-varying scale × stock-specific residuals** was never run.
- This study also uses a different population, endpoint and clock: v2, the liquid-250 union on the regular-session clock.

## Protocol (frozen before any computation)

**File:** `private-data/research/range-factorial-r1/protocol.json`, body sha256 **`cc8f0a96…`** (file `5351d36b…`).
**Script:** `tools/personal/range_factorial_r1.py` (`c725bea2…`). It refuses to run if the protocol hash does not verify.
**Results:** `results.json` (`51374b09…`).
**Command:** `backend/.venv312/bin/python tools/personal/range_factorial_r1.py`.

**Common to all cells:**

| Item | Setting |
|---|---|
| Population | TR_LIQ250_BENCHMARK_V2 exposed origins 2019-01-07 to 2026-10-19 |
| Target | v2 label in log units (first regular open to the 20th regular close) |
| Quantiles | 0.05, 0.25, 0.5, 0.75, 0.95 |
| Training cutoff | A grid row j enters at origin i only if j + 22 ≤ i (the policy exit precedes the origin; verified) |
| Residuals | Each residual is a label divided by the scale **known at its own origin**: a prediction made before its outcome |

**Scale:**
- **Fixed:** none.
- **Time-varying:** EWMA, s = √(20 × EWMA variance), λ 0.94, |daily log return| capped at 0.35, at least 60 observations, from the exchange-adjusted archive up to the origin.

**Pools:**
- **Pooled:** all matured grid rows from 2012, with equal-date weights.
- **Stock-specific:** the stock's own matured grid rows within the trailing 756 sessions, at least 60, otherwise abstain. **F_S is the existing own-history reference forecast**: the v13 B_HIST rule on the weekly grid.

**Statistics:**
- **Primary statistic:** mean pinball over the five levels per row, then per origin, then the equal-date mean.
- **Main effects:**
  - SCALE = ½[(F_P − T_P) + (F_S − T_S)];
  - STOCK = ½[(F_P − F_S) + (T_P − T_S)];
  - interaction = (F_P − T_P) − (F_S − T_S).
- **Margin:** 0.5% of the F_P loss (the v24 range margin).
- **Inference:** one-sided conservative stack p, 26-origin blocks, Holm over SCALE and STOCK.

**Criteria:**
- **Coverage:** pooled 90% coverage in [0.87, 0.93], 50% coverage in [0.46, 0.54], and yearly 90% coverage within 0.05 of 0.90 in at least 80% of years.
- **Width:** reported. A miscalibrated cell is not preferred; among calibrated cells within the margin, the narrower wins.

**Overlap, abstention and label sensitivity:**
- **Overlap:** inference on per-origin means with 26-origin moving blocks.
- **Abstention:** reported on the full population, with stock-specific cells falling back to the pooled cell with the same scale.
- **Label sensitivity:** label-uncertain and provider-term rows removed.

## Results: identical rows

**79,753 stock-dates, 407 origins** (83.2% of the 95,893 scored). Pinball is in log-return units.

| Cell | Scale × residuals | Mean pinball | 90% coverage | 50% coverage | Mean 90% width | Calibrated |
|---|---|---|---|---|---|---|
| F_P | Fixed × pooled | 0.026067 | 0.923 | 0.534 | 0.367 | **No**: yearly 90% coverage 0.81 (2020), 0.956 (2023), 0.961 (2025) |
| F_S (reference) | Fixed × own | 0.026101 | 0.882 | 0.496 | **0.326** | Yes, narrowly; under-covers |
| **T_P** | **EWMA × pooled** | **0.025771** | **0.900** | **0.494** | 0.356 | **Yes**: yearly 90% coverage within 0.05 of 0.90 in every year except 2020 (0.843) |
| T_S | EWMA × own | 0.026415 | 0.875 | 0.481 | 0.354 | Yes, narrowly; under-covers |

Pinball improvement relative to the F_P loss: positive means better. The interval is a 95% moving-block interval with 26-origin blocks.

| Contrast | Improvement [95% interval] | One-sided p vs the 0.5% margin |
|---|---|---|
| **SCALE** main effect | −0.04% [−0.80, +0.74] | 0.95 |
| **STOCK** main effect | **−1.30% [−2.43, −0.26]** (own residuals are worse) | 1.0 |
| **Interaction** | **+2.34% [+1.77, +2.93]** | p vs 0 = **0.0007** |
| T_P vs F_P (the scale change, with pooled residuals) | **+1.14% [+0.33, +1.94]** | 0.146 |
| F_S vs F_P | −0.13% [−1.42, +1.04] | 0.92 |
| T_S vs F_P | −1.33% [−2.96, +0.14] | 1.0 |
| T_P vs F_S (the reference) | +1.26% [+0.23, +2.42] | 0.092 |
| T_S vs F_S (the reference) | −1.21% [−2.04, −0.38] | 1.0 |
| **T_S vs the better single change (T_P)** | **−2.47% [−3.54, −1.46]** | 1.0 |

**Label sensitivity:** 79,326 rows, with label-uncertain and provider-term rows removed. Every contrast is within 0.04 percentage points of the table above. T_P vs F_P is +1.13% [+0.33, +1.95], and the interaction is +2.37%.

## Full eligible population with abstention

All 95,893 scored stock-dates. The stock-specific cells abstain on **16,140 rows (16.8%)** with under 60 own matured observations and fall back to the pooled cell with the same scale.

| Policy | Mean pinball | 90% coverage | 50% coverage | Mean 90% width |
|---|---|---|---|---|
| F_P | 0.027355 | 0.912 | 0.519 | 0.367 |
| F_S + fallback | 0.027382 | 0.878 | 0.488 | 0.333 |
| **T_P** | **0.027074** (−1.03% vs F_P) | **0.901** | **0.498** | 0.374 |
| T_S + fallback | 0.027608 | 0.880 | 0.488 | 0.373 |

## Decision

1. **Which change contributes.**
   - **The time-varying scale** improves the range, **but only when its residuals are pooled**: T_P vs F_P is +1.1%.
   - **Stock-specific residuals make every combination worse**: main effect −1.3%.
   - The two choices interact strongly (+2.3%, p 0.0007), so the averaged "scale" main effect is near zero (−0.04%) and does not describe either arm.
2. **Does the combination add anything?** **No.** Scale plus own residuals (T_S) is 2.5% worse than the scale change alone and is the worst cell on the full population. A stock's own bank holds at most about 150 weekly residuals in the 756-session window (at least 60 are required), which is a small sample for 5% and 95% quantiles.
3. **Pooled fixed baseline vs the dynamic model.**
   - **On average loss, the pooled fixed-scale baseline is not shown to be worse by the practical margin.** T_P's gain is +1.1% with a lower bound of 0.33%, below the 0.5% margin (p 0.146). In that sense the simple baseline **performs about as well** on pinball.
   - It **fails calibration over time**: 90% coverage of 0.81 in 2020 and 0.94–0.96 in 2022–2026. The dynamic pooled model holds 0.89–0.93 in every year except 2020 (0.84).
   - Under the frozen criteria (a miscalibrated cell is not preferred), **T_P is the preferred specification**.
   - **This is not a loss improvement established beyond the margin.**
4. **Against the existing own-history reference (F_S):**
   - T_P is +1.26% [+0.23, +2.42] better (p 0.092 vs margin) and better calibrated (0.900 vs 0.882).
   - F_S is narrower only because it under-covers.
   - **On the full population** the own-history method cannot forecast 16.8% of rows at all.

**Consequence for DIST_RISK_v1** (informational only; nothing changed): its design is a time-varying (ridge) scale with pooled standardised residuals, which is **the cell this factorial favours**. Replacing the pool with stock-specific residuals would make it worse. There is no case for a stock-specific variant, and no new prospective candidate is proposed.
