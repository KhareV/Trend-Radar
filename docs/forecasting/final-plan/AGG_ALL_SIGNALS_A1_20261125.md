# AGG_ALL_SIGNALS_A1: every held signal combined · 25 November 2026

**Owner's question:** do the small increments add up if everything is combined, and does a combined model reach the targets for point accuracy, ranking or probability of gain?

**Status:** **EXPLORATORY_HISTORICAL**. The evaluation origins (2019-01-07 to 2026-10-19) were previously exposed.

**Not touched:** DIST_RISK_v1, the live journal, Friday issuance and the confirmation contract. TR_LIQ250_BENCHMARK_V2 was read only, and the retired four-arm family was not re-run.

## Protocol (frozen before any computation)

**Files:**
- Protocol `agg-all-signals-a1/protocol.json`, body sha256 **`1b00454f…`** (file `ddd9026c…`).
- Script `tools/personal/agg_all_signals_a1.py` (`0f7c2b3f…`).
- Outputs: features `36bac146…`, predictions `70dd78c4…`, results `3b56f599…`.

**Commands:** `backend/.venv312/bin/python tools/personal/agg_all_signals_a1.py features`, then `fit`, then `score`.

**Families** (53 features, all as of the origin):

| Family | Content | Coverage |
|---|---|---|
| Price | 18 features | 100% |
| Volatility | EWMA scale | 100% |
| Sector | 8 features; peer statistics over the as-of roster only | 78–100% |
| Delivery | 4 features, lagged one session | 92% |
| Earnings | 8 as-filed features | 39–71% |
| Announcements | 6 v8.1 features | 78% (store issuers) |
| Insider and pledge | 4 features | 78% |
| Orders | ORDER_Q0 z | 78% |
| Market context | 3 features | 100% |

Store-only feeds carry missing indicators.

**Models:**
- price-only ridge, as the comparator;
- all-family ridge;
- all-family gradient-boosted trees with fixed settings;
- **STACK = the average of the all-family ridge and trees** (primary).

**Training:** walk-forward, refitted every 13 origins on matured rows only (j + 22 ≤ s), from 2012.

**Endpoints:**
- **E1:** point MAE vs the matured median; the claim needs a one-sided 95% lower bound above 0.10 pp plus the label allowance.
- **E2:** ranking. (a) Spearman IC; (b) top-20 minus the universe, net of the full BASE round trip (0.426%) every origin.
- **E3:** probability of gain, scored by Brier vs the base rate.

Inference uses 26-origin blocks, with Holm over the four claims.

## Results (407 origins, 95,893 stock-dates)

**E1, point error: combining everything makes the forecast worse.**

| Forecast | Date-balanced MAE (pp) | Gain vs median [95%] |
|---|---|---|
| Matured median | **8.236** | n/a |
| Zero | 8.240 | n/a |
| Price-only ridge | 8.255 | −0.019 [−0.060, +0.025] |
| All-family ridge | 8.262 | −0.026 [−0.081, +0.028] |
| All-family trees | 8.745 | −0.509 [−1.177, −0.055] |
| **STACK (primary)** | 8.355 | **−0.118 [−0.385, +0.106]** (no claim) |

**Post-hoc diagnostic** (labelled as such; the same predictions, not refitted):
- **The damage comes from market-level timing.** The trees move the date-average forecast with a standard deviation of 4.0 pp across dates. Ridge moves it by 0.5 pp.
- **The cross-sectional part alone** (median + each prediction's deviation from its date mean) gains at most **+0.008 pp** (all-family ridge, [−0.000, +0.017]).
- With these 53 held features and these two model families (ridge and boosted trees, walk-forward), the broad point-MAE threshold was not reached. *[Wording corrected 25 Nov 2026: this is a result for this design, not a limit on point forecasting in general; untested inputs and other model classes are not covered.]*

**E2, ranking: a real, modest skill that combining improves somewhat.**

| Score | Mean daily IC [95%] | Top-20 minus universe, gross pp per 20 sessions [95%] |
|---|---|---|
| **STACK** | **0.052 [0.028, 0.082]**, conservative p 0.003, **Holm 0.012: CLAIM** | 0.69 [0.25, 1.38] |
| All-family ridge | 0.046 [0.019, 0.075] | 0.76 [0.24, 1.30] |
| All-family trees | 0.044 [0.022, 0.072] | 0.49 [0.06, 1.11] |
| Price-only ridge | 0.034 [−0.004, 0.071] | 0.29 [−0.36, 0.87] |
| Raw 12-1 momentum | 0.031 [−0.008, 0.067] | 1.00 [0.33, 1.68] |

- **STACK minus price-only IC:** +0.018 [−0.006, +0.050], p 0.16. Combining raised the ranking correlation by about half, but the increment is **not established**.
- **Top-20 net of costs:**
  - STACK +0.26 pp per 20 sessions [−0.18, +0.95]: **no claim**;
  - momentum +0.58 [−0.09, +1.25].
- **The combined model's gain sits in the middle ranks, not at the top.** This repeats the earlier finding (PIT_RESCORE: deciles 3–8): for picking only the top 20, plain momentum is at least as good.

**E3, probability of gain: no skill.**

| Probability model | Brier (lower is better) | vs base rate |
|---|---|---|
| Base rate (matured share of gains) | **0.2497** | n/a |
| All-family logistic | 0.2505 | −0.0009 [−0.0042, +0.0017] |
| Price-only logistic | 0.2509 | n/a |
| **STACK** | 0.2549 | −0.0052 [−0.0119, +0.0015] (no claim) |

**Reliability:** predicted probabilities spread from 0.28 to 0.72, but the realised share of gains stays at 0.50–0.53 in every bin up to 0.7. Whether a stock rises over 20 sessions was not predictable beyond the base rate.

## Answer to the owner's question

**No: the increments do not add up for point accuracy, and the protocol's prediction (E1 falls short) held.**
- Stacking all nine families gave a worse point forecast than the matured median.
- Even the cleanest cross-sectional version gains under 0.01 pp, against the 0.10 pp needed.
- The non-price families overlap with price information, and the flexible learner mostly learned to time the market, which adds error.

**Where combination does help:**
- **Ranking:** STACK's correlation with subsequent returns (0.052) is the only claim that survives correction. It is about 1.5× price-only or momentum, but the increment itself is not statistically established.
- **Net top-20 selection:** no edge established after costs; momentum alone does as well.

**Probability of gain:** no model beats the base rate.

**What would be justified next** (not done; each would need its own registration):
1. A **prospective** ranking record for STACK's cross-sectional score, journalled like the earlier shadow ranks, to test the 0.05 IC on unseen weeks.
2. If a "precise" numeric forecast is still wanted, the honest product is the **calibrated range** (DIST_RISK_v1, confirmed by the factorial as the right design) plus the median, not a sharper point.

For the held families as combined here, the broad 0.10 pp point-MAE target was not reached, and no further combination of the same inputs is proposed. *[Wording corrected 25 Nov 2026: the earlier sentence called the target "unattainable on held data"; that generalised one study and one class bound (POINT_COMBO_C1) into a universal limit, which neither establishes.]*
