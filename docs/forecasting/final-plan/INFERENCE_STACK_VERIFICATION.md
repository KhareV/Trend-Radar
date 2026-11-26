# Inference stack and v9 verification (20 Nov 2026)

Source: `reports/Indian equity forecasting evidence.md` section 5 and the risk researcher's inference flag. Code: `backend/app/forecast/inference.py`, tests `backend/tests/test_inference.py` (9 tests; two mutants found surviving at first and killed by adding golden-value and autocorrelation assertions).

## 1. Verification of the v9 risk inference (report items a-e)
| Item | Finding | Status |
|---|---|---|
| (a) unit of inference | `long_v9.py` forms ONE observation per origin date: the cross-stock mean QLIKE; paired differences are formed per origin (`LR.paired`). Stock-origin rows are not pooled. | PASS |
| (b) log-variance bias correction | `predict()` returns `exp(fit + 0.5 * residual variance)` for RIDGE, GBT and HAR. The residual variance is the in-sample training residual (slightly optimistic for flexible models). EWMA/NAIVE are direct variance estimates. | PASS with note |
| (c) conservative p | `hindcast.conservative_p` = max(Newey-West lag 3, worst thinned 20-session-spaced t-test). Sound for the mechanical overlap of weekly origins; it does NOT protect against slow regime persistence. | PARTIAL: stack added |
| (d) Model Confidence Set | not run | NOT_RUN |
| (e) MSE on variance + Mincer-Zarnowitz | not run | NOT_RUN |

## 2. Full stack applied to the registered v9 comparisons (717 origins; unadjusted p, one-sided)
| Universe | Comparison | mean diff | NW | EWC | 8-block t | block bootstrap | MAX |
|---|---|---|---|---|---|---|---|
| ALL | RIDGE vs HAR | 0.0263 | 0.0000 | 0.0016 | 0.0137 | 0.0002 | **0.0137** |
| ALL | RIDGE vs EWMA | 0.0822 | 0.0000 | 0.0000 | 0.0000 | 0.0002 | 0.0002 |
| ALL | GBT vs HAR | 0.0247 | 0.0000 | 0.0024 | 0.0157 | 0.0002 | 0.0157 |
| PIT250 | RIDGE vs HAR | 0.0243 | 0.0003 | 0.0069 | 0.0392 | 0.0002 | **0.0392** |
| PIT250 | RIDGE vs EWMA | 0.0719 | 0.0000 | 0.0000 | 0.0000 | 0.0002 | 0.0002 |
| PIT250 | GBT vs HAR | 0.0232 | 0.0003 | 0.0073 | 0.0359 | 0.0002 | 0.0359 |

The paired-differential series decays quickly (autocorrelation 0.14-0.17 at lag 4 weeks, about 0.04 at lag 13), so near-unit-root persistence is not the situation here. **Reading:** the ridge risk model beats EWMA decisively under every test; its advantage over HAR is real-looking (positive in 12 of 14 calendar years) but modest, and under the most conservative test it is p = 0.014 (all stocks) and 0.039 (top 250) BEFORE any multiple-testing correction. With a small confirmatory family (alpha 0.05/3 = 0.0167) the all-stock comparison would pass and the top-250 comparison would not. The pre-registered verdict (NOT_SUPPORTED, Holm family 393) stands; this table is a post-hoc diagnostic, not a decision. Files: `private-data/research/v9/v9-series-{ALL,PIT250}.json`, `v9-inference-stack.json`.

## 3. Size of the tests under simulated nulls (400 reps, T = 300, nominal 5%)
| Null | Newey-West lag 3 | EWC | 8-block t | stack MAX |
|---|---|---|---|---|
| iid | within noise of 5% | < 9% | < 9% | <= EWC |
| MA(3) overlap | within noise | < 9% | < 9% | <= EWC |
| AR(0.95) regime persistence | **27.8%** | 16.0% | 10.8% | 10.3% |

Even the stack over-rejects under near-unit-root persistence (too few effective independent blocks for any test to be exact). It roughly halves the error; it does not remove it. Use the stack as the default carried p-value and keep reporting the independent-block count, power and MDE.

## 4. Not implemented (status NOT_RUN)
Deflated Sharpe ratio (formula symbols garbled in the extraction; verify against the paper first), Model Confidence Set, Giacomini-White/Diebold-Mariano wrappers, Mincer-Zarnowitz.

## 5. Addendum (20 Nov 2026): empirical size under the series' own dependence, and the COVID-2020 finding
Section 3's AR(0.95) table was a toy null. Using nulls that preserve the MEASURED dependence (circular block bootstrap of the demeaned development series; `tools/personal/empirical_size_study.py`, `private-data/research/v9/empirical-size-study.json`): IC series (SD 0.17-0.18, kurtosis about 5): stack size 1.5-5.8% at nominal 5% (ALL V1 1.5%, ENSEMBLE 1.5%, ENSEMBLE-V1 5.8%; PIT250 4.3%, 3.3%, 5.2%). **QLIKE differential ridge-vs-HAR (skewness -10.2, kurtosis 128.6): every test rejects 21-31%** (stack 22.8% ALL, 21.5% PIT250); ridge-vs-EWMA is fine (stack 1.5-2.5%). A longer bootstrap block (26-104) does not repair it (22-31%). The cause is a crash cluster: the worst origins are 2020-02-17 to 2020-03-23 (ridge under-predicted the incoming volatility), differential -0.34 to -1.35 against a typical +0.04; ridge is better at 86% of origins (median +0.038) and +0.033 on average without the five worst. Consequently the p-values of section 2 (0.014 / 0.039) are **unreliable** and the registered NOT_SUPPORTED verdict is unchanged. Remedy: `inference.gate_p` (size gate) and a registered robust statistic (5% winsorised mean and a block sign test; exploratory winsorised stack p about 0.001) with the crash-origin loss reported separately. Measured effective independent weekly origins: about 245 (V1, ENSEMBLE) and 272 (paired), i.e. about 16-18 per year.

