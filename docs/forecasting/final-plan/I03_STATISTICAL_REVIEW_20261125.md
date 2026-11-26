# I03 independent statistical review of the DIST_RISK_v1 confirmation scorer · interpretation memo for the owner · 25 November 2026

**Data:** generated and disposable only.
- No live journal, outcome, scoring vintage or drift state was read.
- The frozen contract (`preregistration-confirm-dist-v1.json`, `52674dd5…`) and the scorer source (`distmetrics.py` `b89182b4…`, `inference.py` `62734e78…`, `distconfirm.py` `63107ab7…`) are unchanged.
- The sample size (26 counted weekly origins), dates (not before 14 Jun 2027), thresholds and the single decision are preserved.

## Written down before any simulation

**Protocol:** `i03-review-20261125/protocol.json` (body sha256 `6486cde7…`).
**Amendment 1:** `716ae6b6…`, recorded before any bulk replicate. It adds a second, rehearsal-matched noise regime, because the first design was much less noisy than the documented 2025 software rehearsal.
**Script:** `tools/personal/i03_sim_20261125.py` (`a48fb534…`).
**Results:** `results.json` (`18469725…`).

| Item | Value |
|---|---|
| Decision alpha | One-sided **0.025** for both claims (non-inferiority; superiority). Bounds are reported at 95% |
| Practical margins | Non-inferiority: deterioration < **1%** of B_HIST's mean pinball. Superiority: gain > **1%**. Superiority is evaluated only when the MDE is ≤ **1%** |
| Size gate | Worst one-sided empirical size at nominal 0.05 ≤ **0.075** |
| Sample size | **26** origins |
| Block lengths | Conservative-stack bootstrap min(13, n // 4) = **6**. Size-gate nulls **13, 26 and 52** (300 replicates each). Block-t uses 8 groups |
| Null scenarios | True relative effect r = **−1%** (non-inferiority boundary: a claim is false) and **+1%** (superiority boundary). Also −2%, 0, +2%, +3%, +5% |
| Dependence | **IID**: non-overlapping 20-session windows. **OVERLAP**: weekly origins, windows overlap by 15 sessions. **CLUSTER**: OVERLAP plus a GARCH(1,1) market variance shared by all stocks, so baseline losses vary over time |
| Noise regimes | **LOW**: equal-skill forecasters, per-stock scale noise only. **REHEARSAL**: plus a persistent per-origin mis-scaling of each forecaster, calibrated on generated data to the rehearsal's ≈ 1.3–1.5% spread of the realised relative difference |
| Replicates | **2,000** per setting at the two boundaries, **1,000** elsewhere (54,000 in total), each with an independent seed |
| Monte Carlo uncertainty | Wilson 95% interval on every rate. A false-claim rate counts as **miscalibrated** only if its lower bound exceeds 0.025. A test counts as **underpowered** where false claims are controlled but detection above the boundary is below 80% |

**How each history is generated:**
- 200 stocks, Student-t(5) shocks and two forecasters issuing quantiles.
- Losses come from the scorer's own `pinball_matrix`.
- The effect is injected as d_t = r·L_HIST,t + (L_HIST,t − L_RISK,t), so the true ratio of means equals r while the noise keeps realistic overlap, heavy tails and volatility clustering.
- Every history goes through **`distmetrics.decide(rows)`** at 26 weekly origins.
- The coverage criteria (1), (2), (4) and (5) are held passing, so the verdict isolates criterion (3) and the superiority claim.
- The reported bound bisection (`_upper_deterioration`) never enters a decision and was stubbed for speed. **240 boundary replicates run fully unpatched gave identical verdicts (0 mismatches).**

## Findings

**Which block lengths actually vary at n = 26.** Variance of the circular-null mean over 2,000 draws:

| Null block | 6 | 8 | 13 | **26** | **52** |
|---|---|---|---|---|---|
| IID | 1.7e-8 | 1.6e-8 | 8.7e-9 | **2.7e-41** | **2.8e-41** |
| OVERLAP | 3.1e-8 | 2.5e-8 | 1.7e-8 | **6.5e-41** | **6.6e-41** |
| CLUSTER | 3.6e-8 | 3.4e-8 | 2.3e-8 | **1.1e-40** | **1.0e-40** |

- Blocks of **26 and 52 only rotate the centred 26-point sample**. Their null means are zero to machine precision, and across all 54,000 replicates their measured size was **never above 0.000**.
- **The size gate's "worst case" is therefore always the 13-origin null alone**, estimated from 300 draws: mean 0.011–0.039, single replicates up to 0.29.
- The gate failed **3–16%** of histories under LOW noise and **14–21%** under REHEARSAL noise. A failed gate makes the inference "unreliable", and no claim can then be made.

**False claims at each boundary** (rate [Wilson 95%]). The nominal level is 0.025.

| Setting | Non-inferiority claimed at r = −1% | SUPERIOR at r = +1% | Superiority p < 0.025 at +1%, ignoring both gates |
|---|---|---|---|
| LOW · IID | 0.0135 [0.0093, 0.0196] | 0.0095 [0.0061, 0.0148] | 0.0095 [0.0061, 0.0148] |
| LOW · OVERLAP | 0.0130 [0.0089, 0.0190] | 0.0115 [0.0077, 0.0172] | 0.0115 [0.0077, 0.0172] |
| LOW · CLUSTER | 0.0165 [0.0118, 0.0231] | 0.0060 [0.0034, 0.0105] | 0.0060 [0.0034, 0.0105] |
| REHEARSAL · IID | 0.0155 [0.0109, 0.0219] | 0.0015 [0.0005, 0.0044] | 0.0165 [0.0118, 0.0231] |
| REHEARSAL · OVERLAP | 0.0230 [0.0173, 0.0305] | 0.0010 [0.0003, 0.0036] | 0.0230 [0.0173, 0.0305] |
| REHEARSAL · CLUSTER | 0.0150 [0.0105, 0.0213] | 0.0010 [0.0003, 0.0036] | 0.0150 [0.0105, 0.0213] |

**No false-claim rate is miscalibrated.** Every lower bound is below 0.025, and every point estimate is at or below nominal. Beyond the margin (r = −2%), non-inferiority was claimed in at most 0.4% of histories.

**Detection above each boundary** (rate; the Wilson half-width is about ±0.03 or less):

| Setting | Non-inferiority at r = 0 / +1% / +2% / +5% | SUPERIOR at +2% / +3% / +5% | Superiority verdict UNDERPOWERED at +3% / +5% | Share of histories with MDE ≤ 1% |
|---|---|---|---|---|
| LOW · IID | 0.79 / 0.96 / 0.97 / 0.97 | 0.77 / 0.95 / 0.90 | 0.01 / 0.08 | 0.92–0.99 |
| LOW · OVERLAP | 0.79 / 0.96 / 0.96 / 0.96 | 0.75 / 0.93 / 0.84 | 0.04 / 0.13 | 0.87–0.99 |
| LOW · CLUSTER | 0.78 / 0.96 / 0.96 / 0.93 | 0.65 / 0.77 / **0.50** | 0.18 / **0.44** | 0.52–0.99 |
| REHEARSAL · IID | **0.13** / 0.41 / 0.62 / 0.83 | 0.01 / 0.03 / 0.02 | 0.72 / 0.81 | **0.02–0.04** |
| REHEARSAL · OVERLAP | **0.13** / 0.35 / 0.58 / 0.79 | 0.02 / 0.04 / 0.03 | 0.67 / 0.76 | **0.03–0.05** |
| REHEARSAL · CLUSTER | **0.11** / 0.30 / 0.50 / 0.77 | 0.01 / 0.02 / 0.01 | 0.61 / 0.76 | **0.01–0.02** |

## What the simulations support

1. **The scorer is not miscalibrated; it is underpowered under realistic noise.**
   - It holds its 0.025 promise at both claim boundaries across independent, overlapping and volatility-clustered histories, under both noise levels.
   - Under rehearsal-like noise it rarely confirms a model that is truly as good as the baseline: non-inferiority at r = 0 in 11–13% of histories, and at r = +1% in 30–41%.
2. **Superiority will almost certainly read UNDERPOWERED** under realistic noise. The MDE stays above 1% in 95–99% of histories. A raw superiority test would detect a true +5% gain 66–81% of the time, but the MDE gate withholds the verdict.
3. **The 26- and 52-origin size-gate nulls are inert at n = 26.** The gate reduces to a single 13-origin, 300-draw estimate. It never produced a false claim in these simulations, but it **randomly blocks** 14–21% of realistic histories, which then cannot be CALIBRATED whatever the true effect.
4. **Under low noise and volatility clustering, power can fall as the true gain grows.** At +5% with clustered baselines, 44% of histories are labelled UNDERPOWERED. The effect term r·L_t inflates the series' standard deviation and so the MDE. This is a property of the frozen MDE rule, not a false claim.

## Where sensitivity remains

- **The noise level is anchored to one software rehearsal** (r 2.39%, 97.5% bound −0.67%). Live dependence could be stronger: longer regimes, or sharper co-movement of the two models' errors.
- **The generating processes are stylised:** normal-quantile forecasters and Student-t(5) shocks. Real D_RISK vs B_HIST errors may be more skewed.
- **The coverage criteria were held passing and not simulated.** The rehearsal showed that one week can move criterion (4) and flip the verdict.
- **The scorer's bootstrap uses a fixed seed (0)**, so a given series always yields the same p-values. The rates above describe variation across histories, not across seeds.

## How to read each eventual registered verdict

| Registered outcome | Reading |
|---|---|
| **CALIBRATED** (non-inferiority claimed) | **Strong.** In none of the simulated settings did the scorer claim non-inferiority more than 2.3% of the time when the model was truly 1% worse. |
| **INCONCLUSIVE** (coverage passed, non-inferiority not claimed or the gate failed) | **Weak; not evidence of inferiority.** Under realistic noise a model of equal or slightly better skill ends here most of the time (59–89% of histories at r = 0 to +1%), and 14–21% of histories land here through a random gate failure alone. |
| **UNCALIBRATED** | Driven by the coverage criteria (1) and (4), which this review did not stress. Read it as a statement about interval coverage on these 26 weeks, which the rehearsal showed can be fragile. |
| **SUPERIOR** | **Strong** if it occurs (false claims ≤ 1.2% at the +1% boundary), but it is improbable at n = 26. |
| **UNDERPOWERED** | **The expected outcome.** It says only that 26 weeks cannot resolve a 1% gain. It is neither failure nor support. |
| **NOT_SUPPORTED** | Rare under realistic noise. It occurs only when the MDE is ≤ 1% and the superiority bound is still not met. |

## Proposals for a future study (not applied; the frozen scorer, n, dates, thresholds and single decision are unchanged)

1. **Size-gate nulls:** use null blocks that vary at the actual n (for example 4, 6, 8 and 13), or a sieve/AR null, instead of 26 and 52. Raise gate replicates, or give a fixed gate seed and replicate count, so the gate's own Monte Carlo error is not a source of verdict randomness.
2. **MDE:** compute it from the series centred on its effect-free component (or from a pre-specified noise estimate) so that large true gains cannot inflate it.
3. **Labelling:** report "gate failed" separately from "non-inferiority not shown" inside INCONCLUSIVE.
4. **Sample size:** for a confirmatory superiority question, size it by simulation under rehearsal-like noise. Twenty-six weeks resolves a 1% gain only in low-noise worlds.
