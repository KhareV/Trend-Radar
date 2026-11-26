# Neural candidates, sector features, delivery data and the final combination (19 Nov 2026)

Pre-registrations `preregistration-long-v4.json` (+ amendment V4-A1), `-v5.json`, `-v6.json`, `-v7.json`, `-v8.json` (+ amendments). Real NSE data only; 499 survivors in every universe (PIT250 = the 250 most liquid names AS OF each origin). One-sided conservative p-values; Holm family 385 with unfinished tests counted as p = 1. Nothing was tuned. Independent local re-implementations; not the authors' code or results.

## v4 — neural candidates, profile `base` (2012-08-21 → 2026-10-12, 739 weekly origins, H20)

| signal | universe | mean RankIC | uplift over v1 | p | Holm p | years better than v1 |
|---|---|---|---|---|---|---|
| V1 | ALL | 0.0422 | — | — | — | — |
| V1 | PIT250 | 0.0370 | — | — | — | — |
| ENSEMBLE | ALL | 0.0568 | 0.0146 | 0.039 | — | 0.67 |
| ENSEMBLE | PIT250 | 0.0491 | 0.0121 | 0.084 | — | 0.67 |
| SM | ALL | 0.0169 | -0.0253 | 0.988 | 1.000 | 0.27 |
| SM | PIT250 | 0.0136 | -0.0234 | 0.975 | 1.000 | 0.40 |
| SM_NOSTOCK | ALL | 0.0268 | -0.0154 | 0.938 | 1.000 | 0.40 |
| SM_NOSTOCK | PIT250 | 0.0239 | -0.0132 | 0.890 | 1.000 | 0.47 |
| SM_NOLIQ | ALL | 0.0263 | -0.0159 | 0.901 | 1.000 | 0.33 |
| SM_NOLIQ | PIT250 | 0.0251 | -0.0119 | 0.819 | 1.000 | 0.40 |
| MASTER | ALL | 0.0432 | 0.0011 | 0.475 | 1.000 | 0.53 |
| MASTER | PIT250 | 0.0350 | -0.0020 | 0.567 | 1.000 | 0.53 |
| GRU | ALL | 0.0371 | -0.0051 | 0.810 | 1.000 | 0.53 |
| GRU | PIT250 | 0.0338 | -0.0032 | 0.756 | 1.000 | 0.47 |
| DIVINE_STYLE | ALL | 0.0170 | -0.0252 | 0.984 | 1.000 | 0.33 |
| DIVINE_STYLE | PIT250 | 0.0121 | -0.0249 | 0.978 | 1.000 | 0.27 |
| COMBO_ENS_V1 | ALL | 0.0578 | 0.0156 | 0.001 | 0.219 | 0.87 |
| COMBO_ENS_V1 | PIT250 | 0.0506 | 0.0136 | 0.003 | 1.000 | 0.73 |
| COMBO_ALLNN_ENS_V1 | ALL | 0.0601 | 0.0179 | 0.025 | 1.000 | 0.80 |
| COMBO_ALLNN_ENS_V1 | PIT250 | 0.0501 | 0.0131 | 0.153 | 1.000 | 0.67 |
| COMBO_ALLNN | ALL | 0.0413 | -0.0008 | 0.531 | 1.000 | 0.47 |
| COMBO_ALLNN | PIT250 | 0.0335 | -0.0035 | 0.680 | 1.000 | 0.60 |

Random-score 99th percentile of the mean RankIC: ALL 0.0054, PIT250 0.0065.

Seed spread of the mean RankIC (three seeds, before rank-averaging): SM [0.005, 0.011, 0.018]; SM_NOSTOCK [0.023, 0.022, 0.025]; SM_NOLIQ [0.023, 0.023, 0.012]; MASTER [0.033, 0.03, 0.042]; GRU [0.034, 0.034, 0.037]; DIVINE_STYLE [0.006, 0.009, 0.023].

| candidate | verdict | failed clauses |
|---|---|---|
| SM | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years; (iii) PIT250 RankIC >= 0.03 |
| SM_NOSTOCK | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years; (iii) PIT250 RankIC >= 0.03 |
| SM_NOLIQ | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years; (iii) PIT250 RankIC >= 0.03 |
| MASTER | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years |
| GRU | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years |
| DIVINE_STYLE | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years; (iii) PIT250 RankIC >= 0.03 |
| COMBO_ENS_V1 | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes |
| COMBO_ALLNN_ENS_V1 | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes |
| COMBO_ALLNN | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years |

## v4 — neural candidates, profile `long` (2012-08-21 → 2026-10-12, 739 weekly origins, H20)

| signal | universe | mean RankIC | uplift over v1 | p | Holm p | years better than v1 |
|---|---|---|---|---|---|---|
| V1 | ALL | 0.0422 | — | — | — | — |
| V1 | PIT250 | 0.0370 | — | — | — | — |
| ENSEMBLE | ALL | 0.0568 | 0.0146 | 0.039 | — | 0.67 |
| ENSEMBLE | PIT250 | 0.0491 | 0.0121 | 0.084 | — | 0.67 |
| SM | ALL | 0.0220 | -0.0201 | 0.951 | 1.000 | 0.33 |
| SM | PIT250 | 0.0205 | -0.0165 | 0.897 | 1.000 | 0.40 |
| SM_NOSTOCK | ALL | 0.0235 | -0.0187 | 0.979 | 1.000 | 0.33 |
| SM_NOSTOCK | PIT250 | 0.0197 | -0.0173 | 0.952 | 1.000 | 0.33 |
| SM_NOLIQ | ALL | 0.0287 | -0.0135 | 0.876 | 1.000 | 0.40 |
| SM_NOLIQ | PIT250 | 0.0270 | -0.0100 | 0.792 | 1.000 | 0.40 |
| MASTER | ALL | 0.0350 | -0.0072 | 0.933 | 1.000 | 0.27 |
| MASTER | PIT250 | 0.0320 | -0.0050 | 0.900 | 1.000 | 0.40 |
| GRU | ALL | 0.0184 | -0.0238 | 0.989 | 1.000 | 0.33 |
| GRU | PIT250 | 0.0173 | -0.0197 | 0.965 | 1.000 | 0.40 |
| DIVINE_STYLE | ALL | 0.0235 | -0.0187 | 0.939 | 1.000 | 0.33 |
| DIVINE_STYLE | PIT250 | 0.0202 | -0.0168 | 0.906 | 1.000 | 0.40 |
| COMBO_ENS_V1 | ALL | 0.0578 | 0.0156 | 0.001 | 0.219 | 0.87 |
| COMBO_ENS_V1 | PIT250 | 0.0506 | 0.0136 | 0.003 | 1.000 | 0.73 |
| COMBO_ALLNN_ENS_V1 | ALL | 0.0604 | 0.0182 | 0.041 | 1.000 | 0.87 |
| COMBO_ALLNN_ENS_V1 | PIT250 | 0.0538 | 0.0168 | 0.061 | 1.000 | 0.80 |
| COMBO_ALLNN | ALL | 0.0389 | -0.0032 | 0.696 | 1.000 | 0.53 |
| COMBO_ALLNN | PIT250 | 0.0357 | -0.0013 | 0.614 | 1.000 | 0.60 |

Random-score 99th percentile of the mean RankIC: ALL 0.0054, PIT250 0.0065.

Seed spread of the mean RankIC (three seeds, before rank-averaging): SM [-0.001, 0.015, 0.029]; SM_NOSTOCK [0.016, 0.017, 0.02]; SM_NOLIQ [0.015, 0.024, 0.02]; MASTER [0.024, 0.026, 0.03]; GRU [0.014, 0.012, 0.015]; DIVINE_STYLE [0.011, 0.016, 0.026].

| candidate | verdict | failed clauses |
|---|---|---|
| SM | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years; (iii) PIT250 RankIC >= 0.03 |
| SM_NOSTOCK | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years; (iii) PIT250 RankIC >= 0.03 |
| SM_NOLIQ | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years; (iii) PIT250 RankIC >= 0.03 |
| MASTER | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years |
| GRU | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years; (iii) PIT250 RankIC >= 0.03 |
| DIVINE_STYLE | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years; (iii) PIT250 RankIC >= 0.03 |
| COMBO_ENS_V1 | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes |
| COMBO_ALLNN_ENS_V1 | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes |
| COMBO_ALLNN | NOT_SUPPORTED | (i) Holm-significant uplift over v1 in BOTH universes; (ii) uplift in >= 60% of years |

## v5 — sector-relative and market-residual features (26 features)

2012-01-03 → 2026-10-12, 772 weekly origins, frozen learners, H20.

| feature set | model | universe | mean RankIC | uplift over the 18-feature twin | p | Holm p | years better |
|---|---|---|---|---|---|---|---|
| F26 | RIDGE | ALL | 0.0636 | 0.0080 | 0.008 | 1.000 | 0.73 |
| F26 | ELASTICNET | ALL | 0.0663 | 0.0115 | 0.002 | 0.705 | 0.73 |
| F26 | GBT | ALL | 0.0527 | 0.0008 | 0.594 | 1.000 | 0.53 |
| F26 | NN3 | ALL | 0.0597 | 0.0051 | 0.191 | 1.000 | 0.73 |
| F26 | ENSEMBLE | ALL | 0.0646 | 0.0063 | 0.053 | 1.000 | 0.73 |
| F18 | ENSEMBLE / V1 | ALL | 0.0584 / 0.0432 | — | — | — | — |
| F26 | RIDGE | PIT250 | 0.0553 | 0.0067 | 0.021 | 1.000 | 0.67 |
| F26 | ELASTICNET | PIT250 | 0.0565 | 0.0093 | 0.008 | 1.000 | 0.73 |
| F26 | GBT | PIT250 | 0.0454 | -0.0006 | 0.586 | 1.000 | 0.33 |
| F26 | NN3 | PIT250 | 0.0468 | 0.0013 | 0.355 | 1.000 | 0.53 |
| F26 | ENSEMBLE | PIT250 | 0.0537 | 0.0036 | 0.129 | 1.000 | 0.67 |
| F18 | ENSEMBLE / V1 | PIT250 | 0.0501 / 0.0382 | — | — | — | — |

| feature set | verdict |
|---|---|
| F26 | NOT_SUPPORTED |

## v6 — NSE delivery-percentage features

2012-01-03 → 2026-10-12, 772 weekly origins, frozen learners, H20.

| feature set | model | universe | mean RankIC | uplift over the 18-feature twin | p | Holm p | years better |
|---|---|---|---|---|---|---|---|
| F22 | RIDGE | ALL | 0.0596 | 0.0040 | 0.179 | 1.000 | 0.67 |
| F22 | ELASTICNET | ALL | 0.0585 | 0.0038 | 0.199 | 1.000 | 0.67 |
| F22 | GBT | ALL | 0.0587 | 0.0068 | 0.184 | 1.000 | 0.80 |
| F22 | NN3 | ALL | 0.0590 | 0.0044 | 0.289 | 1.000 | 0.67 |
| F22 | ENSEMBLE | ALL | 0.0631 | 0.0047 | 0.257 | 1.000 | 0.60 |
| F30 | RIDGE | ALL | 0.0666 | 0.0109 | 0.008 | 1.000 | 0.67 |
| F30 | ELASTICNET | ALL | 0.0687 | 0.0139 | 0.002 | 0.626 | 0.93 |
| F30 | GBT | ALL | 0.0588 | 0.0069 | 0.202 | 1.000 | 0.67 |
| F30 | NN3 | ALL | 0.0634 | 0.0088 | 0.144 | 1.000 | 0.73 |
| F30 | ENSEMBLE | ALL | 0.0688 | 0.0104 | 0.019 | 1.000 | 0.67 |
| F18 | ENSEMBLE / V1 | ALL | 0.0584 / 0.0432 | — | — | — | — |
| F22 | RIDGE | PIT250 | 0.0514 | 0.0028 | 0.210 | 1.000 | 0.67 |
| F22 | ELASTICNET | PIT250 | 0.0499 | 0.0027 | 0.206 | 1.000 | 0.67 |
| F22 | GBT | PIT250 | 0.0516 | 0.0057 | 0.044 | 1.000 | 0.87 |
| F22 | NN3 | PIT250 | 0.0467 | 0.0012 | 0.327 | 1.000 | 0.60 |
| F22 | ENSEMBLE | PIT250 | 0.0530 | 0.0030 | 0.159 | 1.000 | 0.60 |
| F30 | RIDGE | PIT250 | 0.0573 | 0.0087 | 0.022 | 1.000 | 0.73 |
| F30 | ELASTICNET | PIT250 | 0.0584 | 0.0112 | 0.005 | 1.000 | 0.80 |
| F30 | GBT | PIT250 | 0.0521 | 0.0061 | 0.134 | 1.000 | 0.73 |
| F30 | NN3 | PIT250 | 0.0527 | 0.0072 | 0.160 | 1.000 | 0.73 |
| F30 | ENSEMBLE | PIT250 | 0.0589 | 0.0089 | 0.026 | 1.000 | 0.80 |
| F18 | ENSEMBLE / V1 | PIT250 | 0.0501 / 0.0382 | — | — | — | — |

| feature set | verdict |
|---|---|
| F22 | NOT_SUPPORTED |
| F30 | NOT_SUPPORTED |

## v7 — final combination (members chosen only from origins before 2019)

Members chosen by the pre-registered rule: **ENSEMBLE, V1** (selection mean RankIC before 2019, ALL: V1 0.0469, ENSEMBLE 0.0595, SM 0.0189, SM_NOSTOCK 0.0300, SM_NOLIQ 0.0329, MASTER 0.0377, GRU 0.0376, DIVINE_STYLE 0.0250).

| period | universe | combo | v1 | ensemble | uplift vs v1 (p) | years better than v1 | uplift vs ensemble (p) |
|---|---|---|---|---|---|---|---|
| 2019_2022 | ALL | 0.0644 | 0.0426 | 0.0693 | 0.0217 (0.017) | 1.00 | -0.0049 (0.913) |
| 2023_2025_09 | ALL | 0.0386 | 0.0268 | 0.0388 | 0.0118 (0.199) | 1.00 | -0.0002 (0.570) |
| 2025_10_onward | ALL | 0.0557 | 0.0566 | 0.0382 | -0.0009 (0.843) | 0.00 | 0.0175 (0.359) |
| POOLED_2023_onward | ALL | 0.0431 | 0.0346 | 0.0387 | 0.0085 (0.273) | 0.75 | 0.0045 (0.298) |
| 2019_2022 | PIT250 | 0.0524 | 0.0322 | 0.0609 | 0.0202 (0.067) | 1.00 | -0.0085 (0.963) |
| 2023_2025_09 | PIT250 | 0.0239 | 0.0202 | 0.0159 | 0.0037 (0.592) | 0.67 | 0.0081 (0.304) |
| 2025_10_onward | PIT250 | 0.0543 | 0.0533 | 0.0382 | 0.0010 (0.727) | 0.50 | 0.0161 (0.491) |
| POOLED_2023_onward | PIT250 | 0.0319 | 0.0289 | 0.0217 | 0.0030 (0.594) | 0.50 | 0.0102 (0.200) |

Verdict: **NOT_SUPPORTED**.

## v8 — NSE corporate announcements (rule-tagged; no AI reads any text)

513,279 announcements, 499 securities, exact time stamps (later of announcement and dissemination time; after-close and date-only stamps go to the next session). Event study: mean return in excess of ^NSEI from the close of the session after the announcement session; p = max(date-clustered, month-clustered), two-sided; Holm family 385.

| group | window | events | mean excess return | p | Holm p |
|---|---|---|---|---|---|
| RESULTS | W1 | 24508 | -0.02% | 0.3473 | 1.000 |
| RESULTS | W5 | 24107 | 0.05% | 0.6562 | 1.000 |
| RESULTS | W20 | 22175 | 1.17% | 0.0002 | 0.073 |
| CREDIT_RATING | W1 | 5236 | 0.06% | 0.1428 | 1.000 |
| CREDIT_RATING | W5 | 4820 | 0.34% | 0.0039 | 1.000 |
| CREDIT_RATING | W20 | 4000 | 0.81% | 0.0121 | 1.000 |
| MGMT_CHANGE | W1 | 14511 | 0.01% | 0.7615 | 1.000 |
| MGMT_CHANGE | W5 | 13264 | 0.10% | 0.2317 | 1.000 |
| MGMT_CHANGE | W20 | 10420 | 0.82% | 0.0016 | 0.627 |
| ACQ_AGREEMENT | W1 | 5685 | 0.02% | 0.5358 | 1.000 |
| ACQ_AGREEMENT | W5 | 5031 | 0.11% | 0.3105 | 1.000 |
| ACQ_AGREEMENT | W20 | 3861 | 0.83% | 0.0057 | 1.000 |
| PAYOUT | W1 | 6381 | -0.01% | 0.8933 | 1.000 |
| PAYOUT | W5 | 6318 | 0.16% | 0.2658 | 1.000 |
| PAYOUT | W20 | 6169 | 0.95% | 0.0251 | 1.000 |
| NEG_LEXICON | W1 | 3582 | -0.01% | 0.8273 | 1.000 |
| NEG_LEXICON | W5 | 3078 | 0.16% | 0.2050 | 1.000 |
| NEG_LEXICON | W20 | 2499 | 0.66% | 0.0460 | 1.000 |
| POS_LEXICON | W1 | 2703 | -0.02% | 0.6870 | 1.000 |
| POS_LEXICON | W5 | 2283 | 0.13% | 0.3538 | 1.000 |
| POS_LEXICON | W20 | 1758 | 0.93% | 0.0178 | 1.000 |

Unconditional survivor drift (all stock-sessions, same entry convention): W1 0.05%, W5 0.25%, W20 1.05%. An event group's excess return only means something relative to this.

NEG_LEXICON risk flag: 2499 events, 11.1% fell more than 10% below the index within 20 sessions against a base of 10.2% (ratio 1.09, 95% interval 0.95-1.22): **NOT_SUPPORTED**.

| feature set | model | universe | mean RankIC | uplift over F30 twin | p | Holm p | years better |
|---|---|---|---|---|---|---|---|
| F36 | RIDGE | ALL | 0.0704 | 0.0039 | 0.070 | 1.000 | 0.67 |
| F36 | ELASTICNET | ALL | 0.0723 | 0.0036 | 0.115 | 1.000 | 0.60 |
| F36 | GBT | ALL | 0.0606 | 0.0018 | 0.590 | 1.000 | 0.60 |
| F36 | NN3 | ALL | 0.0656 | 0.0022 | 0.182 | 1.000 | 0.67 |
| F36 | ENSEMBLE | ALL | 0.0716 | 0.0028 | 0.166 | 1.000 | 0.60 |
| F36 | RIDGE | PIT250 | 0.0615 | 0.0042 | 0.041 | 1.000 | 0.73 |
| F36 | ELASTICNET | PIT250 | 0.0627 | 0.0043 | 0.047 | 1.000 | 0.73 |
| F36 | GBT | PIT250 | 0.0556 | 0.0036 | 0.452 | 1.000 | 0.60 |
| F36 | NN3 | PIT250 | 0.0548 | 0.0021 | 0.188 | 1.000 | 0.60 |
| F36 | ENSEMBLE | PIT250 | 0.0628 | 0.0039 | 0.046 | 1.000 | 0.73 |

Feature set F36: **NOT_SUPPORTED**.

## v9 — risk targets (next-20-session variance and downside semivariance)

2012-01-03 → 2026-10-19, 773 weekly origins; QLIKE (lower is better); paired difference = baseline minus candidate (positive = candidate better); p one-sided conservative; Holm family 393.

| universe | candidate vs baseline | mean QLIKE (cand / base) | mean paired diff | p | Holm p | years better | 2019-22 | 2023-25 | 2025-10→ |
|---|---|---|---|---|---|---|---|---|---|
| ALL | RIDGE:VAR20 vs HAR:VAR20 | 0.2635 / 0.2898 | 0.0263 | 0.000 | 0.009 | 0.86 | 0.0105 | 0.0407 | 0.0260 |
| ALL | RIDGE:VAR20 vs EWMA:VAR20 | 0.2635 / 0.3457 | 0.0822 | 0.000 | 0.000 | 1.00 | 0.0786 | 0.0790 | 0.1014 |
| ALL | GBT:VAR20 vs HAR:VAR20 | 0.2651 / 0.2898 | 0.0247 | 0.000 | 0.016 | 0.86 | 0.0098 | 0.0414 | 0.0243 |
| ALL | RIDGE:DOWN20 vs HAR:DOWN20 | 0.4171 / 0.4248 | 0.0077 | 0.264 | 1.000 | 0.86 | -0.0280 | 0.0421 | 0.0192 |
| ALL | RIDGE:VAR20 vs NAIVE:VAR20 | 0.2635 / 0.4738 | 0.2103 | 0.000 | — | 1.00 | 0.2185 | 0.1968 | 0.1999 |
| ALL | HAR:VAR20 vs EWMA:VAR20 | 0.2898 / 0.3457 | 0.0559 | 0.000 | — | 1.00 | 0.0681 | 0.0383 | 0.0754 |
| PIT250 | RIDGE:VAR20 vs HAR:VAR20 | 0.2559 / 0.2802 | 0.0243 | 0.000 | 0.112 | 0.86 | 0.0026 | 0.0466 | 0.0266 |
| PIT250 | RIDGE:VAR20 vs EWMA:VAR20 | 0.2559 / 0.3278 | 0.0719 | 0.000 | 0.000 | 1.00 | 0.0665 | 0.0639 | 0.0861 |
| PIT250 | GBT:VAR20 vs HAR:VAR20 | 0.2569 / 0.2802 | 0.0232 | 0.000 | 0.126 | 0.86 | 0.0036 | 0.0468 | 0.0257 |
| PIT250 | RIDGE:DOWN20 vs HAR:DOWN20 | 0.4292 / 0.4353 | 0.0061 | 0.315 | 1.000 | 0.86 | -0.0327 | 0.0490 | 0.0172 |
| PIT250 | RIDGE:VAR20 vs NAIVE:VAR20 | 0.2559 / 0.4395 | 0.1837 | 0.000 | — | 1.00 | 0.1754 | 0.1692 | 0.1695 |
| PIT250 | HAR:VAR20 vs EWMA:VAR20 | 0.2802 / 0.3278 | 0.0477 | 0.000 | — | 0.93 | 0.0638 | 0.0173 | 0.0595 |

Risk model RIDGE_RISK: **NOT_SUPPORTED**. Descriptive (rank correlation of forecast vs realised variance): ALL EWMA:VAR20 0.54, GBT:VAR20 0.61, HAR:DOWN20 0.47, HAR:VAR20 0.50, NAIVE:VAR20 0.49, RIDGE:DOWN20 0.56, RIDGE:VAR20 0.61; PIT250 EWMA:VAR20 0.56, GBT:VAR20 0.63, HAR:DOWN20 0.48, HAR:VAR20 0.51, NAIVE:VAR20 0.51, RIDGE:DOWN20 0.57, RIDGE:VAR20 0.63.

## Reading

Nothing here is a validated edge. Verdicts are the pre-registered rules applied mechanically; a Holm p of 1.000 means the test cannot survive the multiple-testing correction, not that the effect is zero. All results use survivor-only data; RankIC values near 0.03-0.06 are the realistic ceiling for this kind of signal and are not returns. The frozen v1 composite stays the primary ranking.
