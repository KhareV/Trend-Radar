# Path-quality tie-break (v16) and interval-score decomposition of the return range (v17), 22 Nov 2026

Status: **EXPLORATORY_HISTORICAL for every number below; no forecast of this workstation is validated.** Both studies were registered (hash-frozen) before any result: `preregistration-long-v16-path-quality.json` (hash `9d0dacfb...`) and `preregistration-long-v17-interval-decomposition.json` (hash `11ff86cc...`). Code `tools/personal/long_v16_pathquality.py`, `long_v17_intervals.py`; results in the private research store (`v16/`, `v17/`). Nothing was changed after a result was seen. A stride-15 mechanics run of v16 was made first (separate directory, never read as a result); the same stride trick cannot be used for v13/v17 (thinning the origins leaves too few matured training rows, so v13's own smoke scored 0 origins), so v17 relied instead on a stop-if-not-reproduced check against the saved v13 aggregates.

## 1. v16: does path quality ("many small steps" versus "a few big jumps") rank stocks inside narrow momentum bands?
Hypothesis from the published continuity ("frog in the pan") literature (Da, Gurun and Warachka, Review of Financial Studies 2014; US 1927-2007, monthly, before costs): a learner-free tie-break inside momentum bands. Measure fixed before any result: ID = sign(12-1 return) x (share of negative days minus share of positive days) over sessions t-251..t-21, lower is better; band width chosen on 2012-2018 from {5, 10, 20} (5 won with an average advantage of only +0.046 pp, the others were negative), evaluation block 2019-01 to 2026-10 (407 weekly origins), executable target open(t+1) to close(t+20), the same 20 picks / fills / costs for every method. Comparators: plain momentum C0, single-window volatility-adjusted momentum C1, a volatility tie-break inside the same bands (VOL), random order inside the bands (RND).

| Evaluation block, mean 20-session return of the 20 picks | ALL | PIT250 |
|---|---|---|
| plain momentum C0 | 1.93% | 2.17% |
| volatility-adjusted momentum C1 | 2.17% | 2.06% |
| **continuity tie-break ID5** | 2.28% | 1.99% |
| volatility tie-break VOL5 (control) | 2.66% | 2.05% |
| random inside the bands RND5 (control) | 2.16% | 1.95% |
| ID5 minus C0 (conservative p; minimum detectable effect) | +0.35 pp (p 0.23; MDE 1.19 pp) | **-0.18 pp** (p 0.96; MDE 0.28 pp) |
| ID5 minus C1 | +0.11 pp (p 0.41) | -0.07 pp |
| ID5 minus VOL5 | **-0.37 pp** | -0.06 pp |
| ID5 minus RND5 | +0.12 pp | +0.04 pp |
| executable net, kept panel (C0 / C1 / ID5 / VOL5) | 13.0 / 17.1 / 17.4 / 22.5% | 16.9 / 16.3 / 14.7 / 15.8% |

* **Registered verdict: INCONCLUSIVE** (neither supportive nor futile in both universes; criteria 1-4 failed in both). The PIT250 result is the most informative because the test is powered there (MDE 0.28 pp): continuity is below plain momentum and no better than random ordering inside the bands. In ALL the difference is positive but far inside the noise (MDE 1.19 pp) and **disappears against the volatility tie-break**, so whatever the ALL gain is, it is not path quality; it is volatility.
* **Reading**: path quality adds nothing beyond a volatility tie-break; the specification is **not supported and is set aside** (the registered failure condition: the gain disappears against C1/C3 or is explained by other characteristics). Artefact diagnostics were clean (zero-return day share 0.9% versus 1.0%; band-limited days no higher; picks' median traded value 2.1x the universe's versus 1.4x for momentum's picks in ALL). The sector-concentration diagnostic is uninformative (Herfindahl 1.0): the PIT panel has sectors for only the 499 live names, so nearly all picks are "Unknown". That diagnostic is NOT a result.
* **Unregistered observation, not a finding**: in ALL the volatility tie-break control beat plain momentum by +0.73 pp (executable net 22.5% versus 13.0%) while in PIT250 it did not (-0.12 pp), so it is a survivor-universe/small-stock effect; it is **not** a candidate and is not tested further (tuning on the same prices is not a route to sign-off).

## 2. v17: where does the v13 return-range gain come from, and why was its width criterion failed?
The v13 per-observation quantiles were not saved. The three models were therefore re-derived by the identical code; the re-derived mean pinball, pooled coverage and mean width per model matched the saved v13 values to **2.6e-16 relative difference** in both universes before anything else was read. 715 weekly origins, clean variant, the same observations.

| Primary result | ALL | PIT250 |
|---|---|---|
| D_RISK better than the stock's own history, mean pinball | +1.54% [1.1, 2.3] | +1.63% [1.0, 2.5] |
| ... weighted interval score (90%) | +3.55% | +3.42% |
| 90% interval, observation-weighted coverage: D_RISK / B_HIST | 90.1% / 88.5% | 90.1% / 88.3% |
| mean 90% width: D_RISK / B_HIST | 0.383 / 0.386 | 0.354 / 0.350 |
| **B_HIST inflated by one factor to D_RISK's coverage (descriptive, fitted on the evaluated data)** | factor 1.061 -> width 0.409 | factor 1.069 -> 0.374 |

* **The width criterion failed because of under-coverage, confirmed**: at equal coverage D_RISK's range is about 6% narrower than its own-history competitor's (0.383 versus 0.409; 0.354 versus 0.374). The v13 verdict stays INCONCLUSIVE; the rule is not rewritten.
* **The gain is not concentrated.** Pinball advantage by volatility tercile +1.4 / +1.8 / +1.4% (ALL), liquidity tercile +1.4 / +1.7 / +1.5%, in-season +1.7% versus out-of-season +1.2%; first half +1.14%, second half +1.93% (ALL); the same signs in PIT250. It is positive in 12 of 14 calendar years (ALL); the two negative years (2013, 2014: the training cold start) and 2023 have intervals that include zero.
* **Where the miss penalty sits**: the own-history baseline under-covers most in the high-volatility tercile (87.0% versus D_RISK 90.3%) and in 2020 (77% versus 83%): the risk model adapts to a volatility regime faster. Both models under-cover in 2013, 2018, 2020 and 2026 with **lower-tail** misses (D_RISK 9.0 / 10.1 / 8.8 / 5.3%) and over-cover in 2014, 2017, 2021, 2023 with **upper-tail** misses: the signs are opposite in down and up markets, i.e. an unmodelled common market-return component (the range is built for the stock, not for the market's own 20-session move, which the stock-level model cannot forecast).
* **No shrinkage or width-calibrated candidate (DIST_RISK_v2) was registered**: the decomposition shows no stock-level width or tail-miss pattern that is stable across cohorts, halves and universes; the one systematic pattern is the market-return component, which no stock-level shrinkage can fix and which would require forecasting the market. DIST_RISK_v1 and its weekly confirmation contract are untouched; nothing here upgrades it.
* Limits: development data; survivor-conditioned training even on the PIT panel; the matched-coverage factor is fitted in-sample; cohort cells are origin-clustered (block interval over origins, 26 blocks); no hypothesis test was registered, so no verdict label.
