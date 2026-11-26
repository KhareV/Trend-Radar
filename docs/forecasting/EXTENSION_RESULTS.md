# Extension study results (19 Nov 2026)

Pre-registration `preregistration-long-v3.json` (+ amendments D1, D2). Real NSE data only; every security survives to today (survivor-conditioned) in every universe, PIT250/PIT150 are the 250/150 most liquid names AS OF each origin. p-values are conservative and one-sided. Hyper-parameters were chosen on 2019-22, so years before 2019 carry a mild look-ahead.

## A. Long walk-forward out-of-sample record, 2012-01-03 → 2025-09-15 (716 weekly origins, 20-session horizon, frozen hyper-parameters)

### ALL

| signal | mean RankIC | p | uplift over frozen v1 (mean, p) | years better than v1 |
|---|---|---|---|---|
| V1 | 0.0423 | 0.003 | — | — |
| MOM12_1 | 0.0461 | 0.001 | 0.0037, 0.220 | 7/14 |
| RIDGE | 0.0581 | 0.000 | 0.0157, 0.027 | 10/14 |
| ELASTICNET | 0.0573 | 0.000 | 0.0149, 0.032 | 10/14 |
| GBT | 0.0530 | 0.000 | 0.0107, 0.070 | 10/14 |
| NN3 | 0.0561 | 0.000 | 0.0137, 0.072 | 11/14 |
| ENSEMBLE | 0.0602 | 0.000 | 0.0179, 0.017 | 11/14 |

Random-score null: 99th percentile of the mean RankIC = 0.0067.

### PIT250 trained

| signal | mean RankIC | p | uplift over frozen v1 (mean, p) | years better than v1 |
|---|---|---|---|---|
| V1 | 0.0374 | 0.013 | — | — |
| MOM12_1 | 0.0417 | 0.006 | 0.0042, 0.240 | 7/14 |
| RIDGE | 0.0507 | 0.001 | 0.0133, 0.083 | 10/14 |
| ELASTICNET | 0.0494 | 0.001 | 0.0120, 0.100 | 10/14 |
| GBT | 0.0464 | 0.000 | 0.0090, 0.144 | 10/14 |
| NN3 | 0.0464 | 0.001 | 0.0090, 0.237 | 11/14 |
| ENSEMBLE | 0.0515 | 0.000 | 0.0140, 0.077 | 11/14 |

Random-score null: 99th percentile of the mean RankIC = 0.0090.

### PIT150 trained

| signal | mean RankIC | p | uplift over frozen v1 (mean, p) | years better than v1 |
|---|---|---|---|---|
| V1 | 0.0283 | 0.093 | — | — |
| MOM12_1 | 0.0347 | 0.032 | 0.0065, 0.133 | 8/14 |
| RIDGE | 0.0336 | 0.047 | 0.0053, 0.361 | 7/14 |
| ELASTICNET | 0.0308 | 0.056 | 0.0025, 0.451 | 7/14 |
| GBT | 0.0308 | 0.034 | 0.0025, 0.486 | 6/14 |
| NN3 | 0.0385 | 0.019 | 0.0102, 0.320 | 10/14 |
| ENSEMBLE | 0.0371 | 0.030 | 0.0089, 0.326 | 9/14 |

Random-score null: 99th percentile of the mean RankIC = 0.0119.

### ALL eval PIT250

| signal | mean RankIC | p | uplift over frozen v1 (mean, p) | years better than v1 |
|---|---|---|---|---|
| V1 | 0.0374 | 0.013 | — | — |
| MOM12_1 | 0.0417 | 0.006 | 0.0042, 0.240 | 7/14 |
| RIDGE | 0.0521 | 0.001 | 0.0147, 0.049 | 10/14 |
| ELASTICNET | 0.0509 | 0.001 | 0.0134, 0.059 | 10/14 |
| GBT | 0.0468 | 0.000 | 0.0094, 0.117 | 10/14 |
| NN3 | 0.0490 | 0.001 | 0.0116, 0.202 | 11/14 |
| ENSEMBLE | 0.0533 | 0.000 | 0.0159, 0.049 | 11/14 |

Random-score null: 99th percentile of the mean RankIC = 0.0090.

### ALL no liquidity feature

| signal | mean RankIC | p | uplift over frozen v1 (mean, p) | years better than v1 |
|---|---|---|---|---|
| V1 | 0.0423 | 0.003 | — | — |
| MOM12_1 | 0.0461 | 0.001 | 0.0037, 0.220 | 7/14 |
| RIDGE | 0.0498 | 0.001 | 0.0075, 0.167 | 8/14 |
| ELASTICNET | 0.0489 | 0.001 | 0.0066, 0.180 | 8/14 |
| GBT | 0.0452 | 0.000 | 0.0028, 0.381 | 8/14 |
| NN3 | 0.0487 | 0.000 | 0.0064, 0.276 | 9/14 |
| ENSEMBLE | 0.0518 | 0.000 | 0.0095, 0.148 | 9/14 |

Random-score null: 99th percentile of the mean RankIC = 0.0067.

### PIT250 no liquidity feature

| signal | mean RankIC | p | uplift over frozen v1 (mean, p) | years better than v1 |
|---|---|---|---|---|
| V1 | 0.0374 | 0.013 | — | — |
| MOM12_1 | 0.0417 | 0.006 | 0.0042, 0.240 | 7/14 |
| RIDGE | 0.0464 | 0.003 | 0.0089, 0.184 | 9/14 |
| ELASTICNET | 0.0448 | 0.003 | 0.0074, 0.213 | 9/14 |
| GBT | 0.0426 | 0.001 | 0.0051, 0.300 | 9/14 |
| NN3 | 0.0414 | 0.005 | 0.0040, 0.470 | 10/14 |
| ENSEMBLE | 0.0468 | 0.002 | 0.0093, 0.198 | 11/14 |

Random-score null: 99th percentile of the mean RankIC = 0.0090.

### Pre-registered decision rule (part A models)

Holm family = 282 (30 part-A paired tests + 120 part-B/C paired tests + 96 + 36 earlier looks counted as p=1).

| model | verdict | Holm p ALL | Holm p PIT250 | failed clauses |
|---|---|---|---|---|
| RIDGE | NOT_SUPPORTED | 1.000 | 1.000 | (i) Holm-significant uplift over v1 in BOTH ALL and PIT250 |
| ELASTICNET | NOT_SUPPORTED | 1.000 | 1.000 | (i) Holm-significant uplift over v1 in BOTH ALL and PIT250 |
| GBT | NOT_SUPPORTED | 1.000 | 1.000 | (i) Holm-significant uplift over v1 in BOTH ALL and PIT250 |
| NN3 | NOT_SUPPORTED | 1.000 | 1.000 | (i) Holm-significant uplift over v1 in BOTH ALL and PIT250 |
| ENSEMBLE | NOT_SUPPORTED | 1.000 | 1.000 | (i) Holm-significant uplift over v1 in BOTH ALL and PIT250 |

### Where the uplift comes from: by period (ensemble minus frozen v1, mean of yearly RankIC differences)

The 2019-22 window is where the hyper-parameters were chosen (in-sample); only 2023-25 is post-selection. The pooled figures above mix all three.

| universe | 2012-18 (pre-selection) | 2019-22 (selection window, in-sample) | 2023-25 (post-selection) |
|---|---|---|---|
| ALL | 0.0155 | 0.0249 | 0.0159 |
| PIT250 | 0.0149 | 0.0244 | 0.0006 |
| PIT150 | 0.0084 | 0.0182 | 0.0026 |

After the settings were chosen the ensemble's edge over v1 is about +0.016 across all surviving stocks and about zero (+0.001) among the 250 most liquid: the recent edge sits in the least-liquid names.

### Cohort size by year (why ALL and PIT250 are not independent replications)

| year | median eligible names | share of weekly origins with more than 250 eligible (PIT250 actually restricts) | more than 150 |
|---|---|---|---|
| 2012 | 181 | 0% | 100% |
| 2013 | 180 | 0% | 100% |
| 2014 | 249 | 46% | 100% |
| 2015 | 248 | 40% | 100% |
| 2016 | 248 | 42% | 100% |
| 2017 | 296 | 100% | 100% |
| 2018 | 307 | 100% | 100% |
| 2019 | 294 | 100% | 100% |
| 2020 | 314 | 100% | 100% |
| 2021 | 373 | 100% | 100% |
| 2022 | 387 | 100% | 100% |
| 2023 | 418 | 100% | 100% |
| 2024 | 425 | 100% | 100% |
| 2025 | 449 | 100% | 100% |

Before about 2017 PIT250 is identical to ALL for much of the sample, and the eligible pool grows from ~180 to ~470 names as survivors accumulate, so the universe comparison is confounded with era. The 'weaker among liquid stocks' pattern is therefore suggestive, not established.

## B/C. Pretrained zero-shot models and combinations (PIT250, 20-session origin grid from 2019)

Evidence grade: RETROSPECTIVE_PRETRAINED_CHECKPOINT (pretrained models) / RECONSTRUCTED_PRICE_HINDCAST. Pretrained checkpoints post-date every evaluated origin (retrospective). Ridge-stack weights (fitted on 2019-22 only): {"ENSEMBLE": 0.058, "V1": 0.002, "CHRONOS2": 0.011, "TIREX2": 0.019, "TIMESFM": -0.012, "KRONOS": 0.013}.

### validation: 52 origins 2019-01-07 → 2022-12-05 **(IN-SAMPLE: the ensemble settings and the stack weights were chosen on these origins; not evidence)**

| signal | mean RankIC | p (cons., one-sided) | uplift over v1 (mean, p) |
|---|---|---|---|
| CHRONOS2 | 0.0287 | 0.066 | -0.0041, 0.602 |
| CHRONOS2+TIREX2+TIMESFM+KRONOS | 0.0180 | 0.130 | -0.0149, 0.782 |
| ELASTICNET | 0.0637 | 0.063 | 0.0308, 0.086 |
| ENSEMBLE | 0.0670 | 0.046 | 0.0341, 0.057 |
| ENSEMBLE+CHRONOS2 | 0.0571 | 0.053 | 0.0242, 0.012 |
| ENSEMBLE+CHRONOS2+TIREX2+TIMESFM+KRONOS | 0.0384 | 0.078 | 0.0055, 0.340 |
| ENSEMBLE+KRONOS | 0.0455 | 0.014 | 0.0127, 0.452 |
| ENSEMBLE+TIMESFM | 0.0486 | 0.088 | 0.0157, 0.086 |
| ENSEMBLE+TIREX2 | 0.0559 | 0.065 | 0.0231, 0.015 |
| ENSEMBLE+V1 | 0.0562 | 0.085 | 0.0233, 0.023 |
| ENSEMBLE+V1+CHRONOS2+TIREX2+TIMESFM+KRONOS | 0.0405 | 0.091 | 0.0076, 0.213 |
| GBT | 0.0600 | 0.027 | 0.0272, 0.094 |
| KRONOS | -0.0125 | 0.754 | -0.0454, 0.863 |
| MOM12_1 | 0.0391 | 0.086 | 0.0063, 0.266 |
| MOM63 | 0.0073 | 0.640 | -0.0256, 0.980 |
| NN3 | 0.0656 | 0.045 | 0.0328, 0.120 |
| RANDOM_CONTROL | 0.0187 | 0.023 | -0.0141, 0.711 |
| RIDGE | 0.0626 | 0.073 | 0.0297, 0.089 |
| RIDGE_STACK(ENSEMBLE,V1,CHRONOS2,TIREX2,TIMESFM,KRONOS) | 0.0662 | 0.048 | 0.0333, 0.035 |
| TIMESFM | 0.0091 | 0.317 | -0.0237, 0.891 |
| TIREX2 | 0.0250 | 0.111 | -0.0078, 0.690 |
| V1 | 0.0329 | 0.163 | — |

### locked: 36 origins 2023-01-02 → 2025-09-08 (post-selection but only ~36 origins: very low power, a 95% interval for the uplift is about +/-0.07)

| signal | mean RankIC | p (cons., one-sided) | uplift over v1 (mean, p) |
|---|---|---|---|
| CHRONOS2 | 0.0109 | 0.511 | -0.0127, 0.704 |
| CHRONOS2+TIREX2+TIMESFM+KRONOS | 0.0106 | 0.506 | -0.0130, 0.659 |
| ELASTICNET | 0.0101 | 0.369 | -0.0135, 0.656 |
| ENSEMBLE | 0.0148 | 0.343 | -0.0088, 0.596 |
| ENSEMBLE+CHRONOS2 | 0.0169 | 0.388 | -0.0067, 0.606 |
| ENSEMBLE+CHRONOS2+TIREX2+TIMESFM+KRONOS | 0.0160 | 0.361 | -0.0076, 0.599 |
| ENSEMBLE+KRONOS | 0.0119 | 0.349 | -0.0117, 0.580 |
| ENSEMBLE+TIMESFM | 0.0197 | 0.385 | -0.0039, 0.558 |
| ENSEMBLE+TIREX2 | 0.0180 | 0.520 | -0.0056, 0.585 |
| ENSEMBLE+V1 | 0.0231 | 0.509 | -0.0004, 0.511 |
| ENSEMBLE+V1+CHRONOS2+TIREX2+TIMESFM+KRONOS | 0.0217 | 0.379 | -0.0019, 0.533 |
| GBT | 0.0128 | 0.409 | -0.0107, 0.617 |
| KRONOS | -0.0024 | 0.532 | -0.0260, 0.665 |
| MOM12_1 | 0.0252 | 0.515 | 0.0017, 0.449 |
| MOM63 | -0.0078 | 0.910 | -0.0314, 0.977 |
| NN3 | 0.0186 | 0.272 | -0.0050, 0.554 |
| RANDOM_CONTROL | -0.0093 | 0.822 | -0.0328, 0.814 |
| RIDGE | 0.0098 | 0.404 | -0.0138, 0.665 |
| RIDGE_STACK(ENSEMBLE,V1,CHRONOS2,TIREX2,TIMESFM,KRONOS) | 0.0169 | 0.333 | -0.0067, 0.573 |
| TIMESFM | 0.0114 | 0.627 | -0.0122, 0.667 |
| TIREX2 | 0.0110 | 0.735 | -0.0126, 0.689 |
| V1 | 0.0236 | 0.605 | — |

### exposed: 13 origins 2025-11-03 → 2026-10-05 (already seen; development data)

| signal | mean RankIC | p (cons., one-sided) | uplift over v1 (mean, p) |
|---|---|---|---|
| CHRONOS2 | 0.0824 | 0.084 | 0.0254, 0.613 |
| CHRONOS2+TIREX2+TIMESFM+KRONOS | 0.0574 | 0.331 | 0.0003, 0.859 |
| ELASTICNET | 0.0280 | 0.296 | -0.0290, 0.922 |
| ENSEMBLE | 0.0273 | 0.326 | -0.0298, 0.943 |
| ENSEMBLE+CHRONOS2 | 0.0672 | 0.171 | 0.0101, 0.675 |
| ENSEMBLE+CHRONOS2+TIREX2+TIMESFM+KRONOS | 0.0598 | 0.298 | 0.0027, 0.865 |
| ENSEMBLE+KRONOS | -0.0104 | 0.796 | -0.0674, 0.985 |
| ENSEMBLE+TIMESFM | 0.0470 | 0.346 | -0.0101, 0.876 |
| ENSEMBLE+TIREX2 | 0.0558 | 0.241 | -0.0013, 0.814 |
| ENSEMBLE+V1 | 0.0481 | 0.180 | -0.0089, 0.786 |
| ENSEMBLE+V1+CHRONOS2+TIREX2+TIMESFM+KRONOS | 0.0651 | 0.217 | 0.0081, 0.813 |
| GBT | 0.0468 | 0.238 | -0.0102, 0.841 |
| KRONOS | -0.0386 | 0.924 | -0.0956, 0.948 |
| MOM12_1 | 0.0668 | 0.023 | 0.0098, 0.600 |
| MOM63 | 0.0373 | 0.272 | -0.0198, 0.936 |
| NN3 | 0.0063 | 0.469 | -0.0507, 0.993 |
| RANDOM_CONTROL | -0.0021 | 0.542 | -0.0591, 0.918 |
| RIDGE | 0.0318 | 0.287 | -0.0252, 0.897 |
| RIDGE_STACK(ENSEMBLE,V1,CHRONOS2,TIREX2,TIMESFM,KRONOS) | 0.0399 | 0.266 | -0.0172, 0.846 |
| TIMESFM | 0.0430 | 0.418 | -0.0140, 0.902 |
| TIREX2 | 0.0574 | 0.239 | 0.0003, 0.835 |
| V1 | 0.0571 | 0.086 | — |

Pretrained and combined signals cover only 2019 onward and cannot satisfy clause (i); they are reported, not promoted. Any promotion beyond RESEARCH_ONLY needs prospective journal evidence.
