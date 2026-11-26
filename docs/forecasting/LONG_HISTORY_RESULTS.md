# Long-history results (19 Nov 2026)

Run `long-20261118T194739Z` (private data). Pre-registration `preregistration-long.json` sha256 `a2cbeea64b09d4b2…`; frozen choices sha256 `a2dc47b5933fc609…` written at `2026-11-18T19:53:13+00:00` BEFORE the locked stage. Evidence grade RECONSTRUCTED_PRICE_HINDCAST on a CURRENT-SURVIVOR universe (can bias momentum-type results upward); benchmark = equal-weight eligible universe (^NSEI/^CRSLDX are price indices, shown as reference only). Matched cohort: only securities the frozen v1 could score, for every model.

## Validation (2019-01 → labels ending before 2023-01; the only period used to choose settings)

| model (H20) | mean RankIC | p (conservative, one-sided) | blocks | share of origins > 0 |
|---|---|---|---|---|
| ELASTICNET#0 | 0.0625 | 0.022 | 49 | 0.67 |
| ELASTICNET_SHUFFLED | -0.0325 | 0.985 | 49 | 0.21 |
| GBT#1 | 0.0663 | 0.010 | 49 | 0.68 |
| LOWVOL63 | 0.0043 | 0.678 | 49 | 0.44 |
| MOM12_1 | 0.0476 | 0.060 | 49 | 0.62 |
| MOM63 | 0.0119 | 0.407 | 49 | 0.58 |
| NN3#5 | 0.0729 | 0.004 | 49 | 0.69 |
| PROX252 | 0.0296 | 0.259 | 49 | 0.59 |
| RANDOM_CONTROL | -0.0025 | 0.742 | 49 | 0.50 |
| REV5 | 0.0053 | 0.496 | 49 | 0.53 |
| RIDGE#0 | 0.0619 | 0.030 | 49 | 0.65 |
| V1 | 0.0432 | 0.076 | 49 | 0.65 |

Chosen (one of six settings per family, by validation RankIC at 20 sessions): {"ELASTICNET": 0, "GBT": 1, "NN3": 5, "RIDGE": 0}; ensemble members: ['NN3', 'GBT', 'ELASTICNET']. Grid fits counted in the family: 24.

## Locked test (2023-01-02 → labels end before 2025-10-16): evaluated once, nothing tuned

### H20: 142 origins 2023-01-02 → 2025-09-15

| model | mean RankIC | p (cons., one-sided) | blocks | uplift vs v1 (mean, p cons., one-sided) | uplift vs MOM63 | IC 1st half | IC 2nd half |
|---|---|---|---|---|---|---|---|
| ELASTICNET | 0.0411 | 0.014 | 34 | 0.0141, 0.424 | 0.0471 | 0.0552 | 0.0267 |
| ELASTICNET_SHUFFLED | 0.0110 | 0.508 | 34 | -0.0160, 0.907 | 0.0170 | 0.0000 | 0.0223 |
| ENSEMBLE | 0.0419 | 0.012 | 34 | 0.0149, 0.424 | 0.0479 | 0.0547 | 0.0288 |
| GBT | 0.0404 | 0.012 | 34 | 0.0134, 0.371 | 0.0464 | 0.0533 | 0.0272 |
| LOWVOL63 | -0.0228 | 0.804 | 34 | -0.0498, 0.885 | -0.0169 | -0.0850 | 0.0412 |
| MOM12_1 | 0.0376 | 0.106 | 34 | 0.0106, 0.518 | 0.0435 | 0.0938 | -0.0203 |
| MOM63 | -0.0060 | 0.626 | 34 | -0.0330, 0.999 | — | 0.0462 | -0.0596 |
| NN3 | 0.0362 | 0.037 | 34 | 0.0092, 0.612 | 0.0422 | 0.0457 | 0.0266 |
| PROX252 | 0.0108 | 0.278 | 34 | -0.0162, 0.816 | 0.0168 | 0.0264 | -0.0052 |
| RANDOM_CONTROL | -0.0047 | 0.972 | 34 | -0.0317, 0.982 | 0.0013 | -0.0007 | -0.0088 |
| REV5 | 0.0055 | 0.948 | 34 | -0.0216, 0.971 | 0.0114 | -0.0043 | 0.0155 |
| RIDGE | 0.0407 | 0.020 | 34 | 0.0137, 0.414 | 0.0467 | 0.0571 | 0.0240 |
| V1 | 0.0270 | 0.161 | 34 | — | — | 0.0858 | -0.0335 |

### H5: 145 origins 2023-01-02 → 2025-10-06

| model | mean RankIC | p (cons., one-sided) | blocks | uplift vs v1 (mean, p cons., one-sided) | uplift vs MOM63 | IC 1st half | IC 2nd half |
|---|---|---|---|---|---|---|---|
| ELASTICNET | 0.0322 | 0.001 | 137 | 0.0191, 0.086 | 0.0369 | 0.0353 | 0.0290 |
| ELASTICNET_SHUFFLED | -0.0008 | 0.599 | 137 | -0.0139, 0.862 | 0.0039 | 0.0000 | -0.0017 |
| ENSEMBLE | 0.0336 | 0.001 | 137 | 0.0205, 0.084 | 0.0383 | 0.0357 | 0.0314 |
| GBT | 0.0311 | 0.001 | 137 | 0.0181, 0.113 | 0.0359 | 0.0335 | 0.0288 |
| LOWVOL63 | 0.0002 | 0.495 | 137 | -0.0128, 0.704 | 0.0050 | -0.0240 | 0.0248 |
| MOM12_1 | 0.0201 | 0.100 | 137 | 0.0071, 0.194 | 0.0249 | 0.0434 | -0.0035 |
| MOM63 | -0.0048 | 0.669 | 137 | -0.0178, 0.987 | — | 0.0184 | -0.0282 |
| NN3 | 0.0317 | 0.001 | 137 | 0.0186, 0.112 | 0.0364 | 0.0328 | 0.0306 |
| PROX252 | 0.0043 | 0.351 | 137 | -0.0088, 0.782 | 0.0091 | 0.0105 | -0.0020 |
| RANDOM_CONTROL | -0.0008 | 0.586 | 137 | -0.0138, 0.848 | 0.0040 | 0.0022 | -0.0038 |
| REV5 | 0.0253 | 0.023 | 137 | 0.0123, 0.331 | 0.0301 | 0.0287 | 0.0220 |
| RIDGE | 0.0314 | 0.002 | 137 | 0.0183, 0.090 | 0.0362 | 0.0336 | 0.0291 |
| V1 | 0.0131 | 0.181 | 137 | — | — | 0.0390 | -0.0132 |

### H60: 133 origins 2023-01-02 → 2025-07-14

| model | mean RankIC | p (cons., one-sided) | blocks | uplift vs v1 (mean, p cons., one-sided) | uplift vs MOM63 | IC 1st half | IC 2nd half |
|---|---|---|---|---|---|---|---|
| ELASTICNET | 0.0846 | 0.069 | 11 | 0.0282, 0.354 | 0.0759 | 0.1202 | 0.0485 |
| ELASTICNET_SHUFFLED | 0.0501 | 0.183 | 11 | -0.0063, 0.870 | 0.0414 | 0.0773 | 0.0225 |
| ENSEMBLE | 0.0746 | 0.072 | 11 | 0.0182, 0.444 | 0.0658 | 0.0935 | 0.0553 |
| GBT | 0.0667 | 0.077 | 11 | 0.0103, 0.518 | 0.0579 | 0.0871 | 0.0459 |
| LOWVOL63 | -0.0723 | 0.920 | 11 | -0.1287, 0.937 | -0.0810 | -0.2009 | 0.0583 |
| MOM12_1 | 0.0706 | 0.153 | 11 | 0.0143, 0.836 | 0.0619 | 0.1744 | -0.0347 |
| MOM63 | 0.0087 | 0.753 | 11 | -0.0477, 0.998 | — | 0.1025 | -0.0865 |
| NN3 | 0.0647 | 0.109 | 11 | 0.0083, 0.525 | 0.0559 | 0.0625 | 0.0668 |
| PROX252 | 0.0059 | 0.898 | 11 | -0.0505, 0.931 | -0.0028 | 0.0275 | -0.0161 |
| RANDOM_CONTROL | -0.0071 | 0.962 | 11 | -0.0634, 0.984 | -0.0158 | -0.0015 | -0.0127 |
| REV5 | 0.0059 | 0.961 | 11 | -0.0505, 0.994 | -0.0028 | -0.0136 | 0.0257 |
| RIDGE | 0.0852 | 0.078 | 11 | 0.0289, 0.308 | 0.0765 | 0.1273 | 0.0426 |
| V1 | 0.0564 | 0.328 | 11 | — | — | 0.1643 | -0.0532 |

Track B at 20 sessions (142 origins): Brier base 0.2445, logistic 0.2449, boosted 0.2466; Brier skill vs base rate: logistic -0.0016, boosted -0.0088; boosted calibration slope 0.10 (halves 0.03 / 0.41), mean predicted 0.556 vs realised 0.585.

Economics: 31 rebalance periods (2023-01-02 … 2025-09-15), trades at the next open, costs.py scenarios, exit costs charged. NSEI price-index reference total return over the span (no dividends): 0.389.

| scenario/K | model | net total return | costs Rs | turnover x capital |
|---|---|---|---|---|
| BASE/K20 | ELASTICNET | 164.6% | 158452 | 71.7 |
| BASE/K20 | ENSEMBLE | 160.1% | 153863 | 69.5 |
| BASE/K20 | EW_UNIVERSE_gross | 89.2% | 0 | 4.4 |
| BASE/K20 | EW_UNIVERSE_net | 75.7% | 110909 | 6.0 |
| BASE/K20 | GBT | 173.5% | 173463 | 78.7 |
| BASE/K20 | MOM63 | 79.5% | 150074 | 67.2 |
| BASE/K20 | NN3 | 178.5% | 175199 | 79.4 |
| BASE/K20 | RANDOM_CONTROL | 95.0% | 206178 | 93.3 |
| BASE/K20 | RIDGE | 161.5% | 164146 | 74.4 |
| BASE/K20 | V1 | 121.0% | 153175 | 68.7 |
| OPTIMISTIC/K20 | ELASTICNET | 169.6% | 123888 | 72.5 |
| OPTIMISTIC/K20 | ENSEMBLE | 165.0% | 120367 | 70.3 |
| OPTIMISTIC/K20 | EW_UNIVERSE_gross | 89.2% | 0 | 4.4 |
| OPTIMISTIC/K20 | EW_UNIVERSE_net | 76.1% | 107955 | 6.0 |
| OPTIMISTIC/K20 | GBT | 178.8% | 135577 | 79.6 |
| OPTIMISTIC/K20 | MOM63 | 82.8% | 117560 | 67.9 |
| OPTIMISTIC/K20 | NN3 | 184.3% | 137091 | 80.4 |
| OPTIMISTIC/K20 | RANDOM_CONTROL | 100.8% | 162018 | 94.8 |
| OPTIMISTIC/K20 | RIDGE | 166.5% | 128305 | 75.3 |
| OPTIMISTIC/K20 | V1 | 124.9% | 119948 | 69.4 |
| CONSERVATIVE/K20 | ELASTICNET | 150.2% | 257531 | 69.4 |
| CONSERVATIVE/K20 | ENSEMBLE | 146.0% | 249947 | 67.2 |
| CONSERVATIVE/K20 | EW_UNIVERSE_gross | 89.2% | 0 | 4.4 |
| CONSERVATIVE/K20 | EW_UNIVERSE_net | 74.6% | 119767 | 5.9 |
| CONSERVATIVE/K20 | GBT | 158.4% | 281987 | 76.0 |
| CONSERVATIVE/K20 | MOM63 | 69.7% | 243624 | 65.2 |
| CONSERVATIVE/K20 | NN3 | 161.7% | 283877 | 76.5 |
| CONSERVATIVE/K20 | RANDOM_CONTROL | 78.6% | 330074 | 88.8 |
| CONSERVATIVE/K20 | RIDGE | 147.0% | 266838 | 71.9 |
| CONSERVATIVE/K20 | V1 | 109.7% | 248871 | 66.7 |
| BASE/K10 | ELASTICNET | 212.6% | 183380 | 85.1 |
| BASE/K10 | ENSEMBLE | 129.6% | 147945 | 68.3 |
| BASE/K10 | EW_UNIVERSE_gross | 89.2% | 0 | 4.4 |
| BASE/K10 | EW_UNIVERSE_net | 75.7% | 110909 | 6.0 |
| BASE/K10 | GBT | 195.6% | 175612 | 81.4 |
| BASE/K10 | MOM63 | 97.8% | 147949 | 68.1 |
| BASE/K10 | NN3 | 177.5% | 173112 | 80.1 |
| BASE/K10 | RANDOM_CONTROL | 88.5% | 205263 | 95.0 |
| BASE/K10 | RIDGE | 190.7% | 170569 | 79.1 |
| BASE/K10 | V1 | 109.4% | 181619 | 83.9 |
| BASE/K30 | ELASTICNET | 137.2% | 144354 | 63.5 |
| BASE/K30 | ENSEMBLE | 151.8% | 147166 | 64.7 |
| BASE/K30 | EW_UNIVERSE_gross | 89.2% | 0 | 4.4 |
| BASE/K30 | EW_UNIVERSE_net | 75.7% | 110909 | 6.0 |
| BASE/K30 | GBT | 133.4% | 146163 | 64.2 |
| BASE/K30 | MOM63 | 105.8% | 149268 | 65.1 |
| BASE/K30 | NN3 | 164.0% | 165850 | 73.4 |
| BASE/K30 | RANDOM_CONTROL | 75.5% | 198921 | 87.7 |
| BASE/K30 | RIDGE | 127.8% | 145090 | 63.8 |
| BASE/K30 | V1 | 131.7% | 135248 | 58.6 |

### Pre-registered decision rule applied to the locked test (H20)

Holm family = 96 (locked paired tests + validation grid fits + 36 earlier same-data looks as p=1).

| model | verdict | Holm p (uplift vs v1) | failed clauses | economics (BASE, K=20) |
|---|---|---|---|---|
| RIDGE | NOT_SUPPORTED | 1.000 | (i) paired uplift over v1 with Holm p<0.05; (iii) uplift positive in both halves | net 1.615 vs EW 0.757 |
| ELASTICNET | NOT_SUPPORTED | 1.000 | (i) paired uplift over v1 with Holm p<0.05; (iii) uplift positive in both halves | net 1.646 vs EW 0.757 |
| GBT | NOT_SUPPORTED | 1.000 | (i) paired uplift over v1 with Holm p<0.05; (iii) uplift positive in both halves | net 1.735 vs EW 0.757 |
| NN3 | NOT_SUPPORTED | 1.000 | (i) paired uplift over v1 with Holm p<0.05; (iii) uplift positive in both halves | net 1.785 vs EW 0.757 |
| ENSEMBLE | NOT_SUPPORTED | 1.000 | (i) paired uplift over v1 with Holm p<0.05; (iii) uplift positive in both halves | net 1.601 vs EW 0.757 |

## Exposed recent year (2025-10-16 →): DEVELOPMENT_EXPOSED, NOT confirmation

### H20: 52 origins 2025-10-20 → 2026-10-12

| model | mean RankIC | p (cons., one-sided) | blocks | uplift vs v1 (mean, p cons., one-sided) | uplift vs MOM63 | IC 1st half | IC 2nd half |
|---|---|---|---|---|---|---|---|
| ELASTICNET | 0.0268 | 0.360 | 13 | -0.0298, 0.985 | -0.0134 | 0.0102 | 0.0447 |
| ELASTICNET_SHUFFLED | 0.0172 | 0.508 | 13 | -0.0394, 0.858 | -0.0230 | 0.0009 | 0.0347 |
| ENSEMBLE | 0.0382 | 0.258 | 13 | -0.0184, 0.955 | -0.0020 | 0.0268 | 0.0505 |
| GBT | 0.0402 | 0.176 | 13 | -0.0164, 0.960 | 0.0000 | 0.0286 | 0.0527 |
| LOWVOL63 | -0.0006 | 0.676 | 13 | -0.0571, 0.991 | -0.0408 | -0.0018 | 0.0007 |
| MOM12_1 | 0.0746 | 0.031 | 13 | 0.0181, 0.442 | 0.0345 | 0.0697 | 0.0800 |
| MOM63 | 0.0402 | 0.307 | 13 | -0.0164, 0.940 | — | 0.0512 | 0.0283 |
| NN3 | 0.0406 | 0.228 | 13 | -0.0160, 0.961 | 0.0004 | 0.0354 | 0.0461 |
| PROX252 | 0.0524 | 0.176 | 13 | -0.0042, 0.836 | 0.0122 | 0.0648 | 0.0391 |
| RANDOM_CONTROL | 0.0063 | 0.732 | 13 | -0.0503, 0.955 | -0.0339 | 0.0083 | 0.0041 |
| REV5 | 0.0077 | 0.980 | 13 | -0.0489, 0.973 | -0.0325 | 0.0039 | 0.0117 |
| RIDGE | 0.0291 | 0.349 | 13 | -0.0275, 0.984 | -0.0111 | 0.0117 | 0.0478 |
| V1 | 0.0566 | 0.151 | 13 | — | — | 0.0645 | 0.0481 |

### H5: 55 origins 2025-10-20 → 2026-11-02

| model | mean RankIC | p (cons., one-sided) | blocks | uplift vs v1 (mean, p cons., one-sided) | uplift vs MOM63 | IC 1st half | IC 2nd half |
|---|---|---|---|---|---|---|---|
| ELASTICNET | 0.0355 | 0.017 | 52 | 0.0083, 0.500 | 0.0179 | 0.0150 | 0.0569 |
| ELASTICNET_SHUFFLED | -0.0053 | 0.779 | 52 | -0.0325, 0.986 | -0.0230 | -0.0104 | 0.0000 |
| ENSEMBLE | 0.0376 | 0.009 | 52 | 0.0104, 0.470 | 0.0199 | 0.0100 | 0.0662 |
| GBT | 0.0442 | 0.001 | 52 | 0.0170, 0.329 | 0.0265 | 0.0190 | 0.0702 |
| LOWVOL63 | 0.0109 | 0.308 | 52 | -0.0163, 0.800 | -0.0068 | 0.0063 | 0.0156 |
| MOM12_1 | 0.0397 | 0.013 | 52 | 0.0126, 0.211 | 0.0221 | 0.0297 | 0.0502 |
| MOM63 | 0.0177 | 0.183 | 52 | -0.0095, 0.845 | — | 0.0279 | 0.0071 |
| NN3 | 0.0261 | 0.044 | 52 | -0.0011, 0.712 | 0.0084 | -0.0094 | 0.0629 |
| PROX252 | 0.0273 | 0.102 | 52 | 0.0001, 0.676 | 0.0097 | 0.0324 | 0.0221 |
| RANDOM_CONTROL | 0.0090 | 0.031 | 52 | -0.0182, 0.881 | -0.0086 | 0.0048 | 0.0134 |
| REV5 | 0.0134 | 0.171 | 52 | -0.0138, 0.796 | -0.0042 | -0.0087 | 0.0364 |
| RIDGE | 0.0376 | 0.013 | 52 | 0.0104, 0.451 | 0.0199 | 0.0175 | 0.0585 |
| V1 | 0.0272 | 0.083 | 52 | — | — | 0.0289 | 0.0254 |

### H60: 44 origins 2025-10-20 → 2026-08-17

| model | mean RankIC | p (cons., one-sided) | blocks | uplift vs v1 (mean, p cons., one-sided) | uplift vs MOM63 | IC 1st half | IC 2nd half |
|---|---|---|---|---|---|---|---|
| ELASTICNET | 0.0435 | 0.562 | 4 | -0.0297, 0.970 | 0.0202 | 0.0405 | 0.0468 |
| ELASTICNET_SHUFFLED | 0.0000 | — | 4 | -0.0732, 0.973 | -0.0233 | 0.0000 | 0.0000 |
| ENSEMBLE | 0.0463 | 0.466 | 4 | -0.0269, 0.975 | 0.0230 | 0.0384 | 0.0550 |
| GBT | 0.0434 | 0.436 | 4 | -0.0299, 0.986 | 0.0201 | 0.0307 | 0.0573 |
| LOWVOL63 | -0.0300 | 0.995 | 4 | -0.1033, 0.999 | -0.0534 | -0.0118 | -0.0501 |
| MOM12_1 | 0.0831 | 0.220 | 4 | 0.0099, 0.712 | 0.0598 | 0.0737 | 0.0934 |
| MOM63 | 0.0233 | 0.528 | 4 | -0.0499, 1.000 | — | 0.0337 | 0.0119 |
| NN3 | 0.0488 | 0.363 | 4 | -0.0244, 0.957 | 0.0255 | 0.0427 | 0.0555 |
| PROX252 | 0.0616 | 0.436 | 4 | -0.0116, 0.932 | 0.0383 | 0.0738 | 0.0482 |
| RANDOM_CONTROL | 0.0006 | 0.917 | 4 | -0.0726, 0.982 | -0.0227 | 0.0049 | -0.0040 |
| REV5 | -0.0099 | 0.997 | 4 | -0.0831, 0.987 | -0.0332 | -0.0200 | 0.0012 |
| RIDGE | 0.0464 | 0.552 | 4 | -0.0268, 0.961 | 0.0231 | 0.0409 | 0.0524 |
| V1 | 0.0732 | 0.326 | 4 | — | — | 0.0805 | 0.0653 |

Track B at 20 sessions (52 origins): Brier base 0.2568, logistic 0.2541, boosted 0.2514; Brier skill vs base rate: logistic 0.0105, boosted 0.0209; boosted calibration slope 0.92 (halves 1.87 / 0.03), mean predicted 0.539 vs realised 0.458.

Economics: 11 rebalance periods (2025-10-20 … 2026-09-15), trades at the next open, costs.py scenarios, exit costs charged. NSEI price-index reference total return over the span (no dividends): -0.111.

| scenario/K | model | net total return | costs Rs | turnover x capital |
|---|---|---|---|---|
| BASE/K20 | ELASTICNET | -1.0% | 35595 | 15.5 |
| BASE/K20 | ENSEMBLE | 3.9% | 32405 | 14.1 |
| BASE/K20 | EW_UNIVERSE_gross | 4.6% | 0 | 1.7 |
| BASE/K20 | EW_UNIVERSE_net | -0.3% | 48015 | 2.7 |
| BASE/K20 | GBT | 11.6% | 35162 | 15.4 |
| BASE/K20 | MOM63 | 10.7% | 34656 | 15.0 |
| BASE/K20 | NN3 | 2.7% | 33266 | 14.5 |
| BASE/K20 | RANDOM_CONTROL | 6.3% | 49358 | 21.8 |
| BASE/K20 | RIDGE | 1.3% | 34282 | 14.9 |
| BASE/K20 | V1 | 20.8% | 30677 | 13.1 |
| OPTIMISTIC/K20 | ELASTICNET | -0.2% | 27938 | 15.6 |
| OPTIMISTIC/K20 | ENSEMBLE | 4.6% | 25451 | 14.1 |
| OPTIMISTIC/K20 | EW_UNIVERSE_gross | 4.6% | 0 | 1.7 |
| OPTIMISTIC/K20 | EW_UNIVERSE_net | -0.1% | 46704 | 2.7 |
| OPTIMISTIC/K20 | GBT | 12.5% | 27617 | 15.4 |
| OPTIMISTIC/K20 | MOM63 | 11.5% | 27262 | 15.0 |
| OPTIMISTIC/K20 | NN3 | 3.4% | 26129 | 14.5 |
| OPTIMISTIC/K20 | RANDOM_CONTROL | 7.5% | 38650 | 21.9 |
| OPTIMISTIC/K20 | RIDGE | 2.1% | 26939 | 14.9 |
| OPTIMISTIC/K20 | V1 | 21.5% | 24209 | 13.1 |
| CONSERVATIVE/K20 | ELASTICNET | -3.4% | 58186 | 15.3 |
| CONSERVATIVE/K20 | ENSEMBLE | 1.7% | 53001 | 13.9 |
| CONSERVATIVE/K20 | EW_UNIVERSE_gross | 4.6% | 0 | 1.7 |
| CONSERVATIVE/K20 | EW_UNIVERSE_net | -0.7% | 51998 | 2.7 |
| CONSERVATIVE/K20 | GBT | 9.2% | 57524 | 15.2 |
| CONSERVATIVE/K20 | MOM63 | 8.3% | 56498 | 14.8 |
| CONSERVATIVE/K20 | NN3 | 0.4% | 54325 | 14.3 |
| CONSERVATIVE/K20 | RANDOM_CONTROL | 3.0% | 80784 | 21.4 |
| CONSERVATIVE/K20 | RIDGE | -1.0% | 55960 | 14.7 |
| CONSERVATIVE/K20 | V1 | 18.6% | 49822 | 12.9 |
| BASE/K10 | ELASTICNET | -2.0% | 35792 | 16.2 |
| BASE/K10 | ENSEMBLE | -5.4% | 35506 | 16.1 |
| BASE/K10 | EW_UNIVERSE_gross | 4.6% | 0 | 1.7 |
| BASE/K10 | EW_UNIVERSE_net | -0.3% | 48015 | 2.7 |
| BASE/K10 | GBT | 4.4% | 36551 | 16.6 |
| BASE/K10 | MOM63 | 11.4% | 35288 | 16.0 |
| BASE/K10 | NN3 | -6.6% | 35527 | 16.1 |
| BASE/K10 | RANDOM_CONTROL | -0.5% | 47274 | 21.6 |
| BASE/K10 | RIDGE | -7.7% | 35808 | 16.2 |
| BASE/K10 | V1 | 13.3% | 34967 | 15.8 |
| BASE/K30 | ELASTICNET | 2.4% | 34802 | 14.5 |
| BASE/K30 | ENSEMBLE | 2.2% | 32214 | 13.4 |
| BASE/K30 | EW_UNIVERSE_gross | 4.6% | 0 | 1.7 |
| BASE/K30 | EW_UNIVERSE_net | -0.3% | 48015 | 2.7 |
| BASE/K30 | GBT | 10.1% | 33624 | 14.0 |
| BASE/K30 | MOM63 | 15.8% | 33838 | 13.9 |
| BASE/K30 | NN3 | 8.7% | 33999 | 14.2 |
| BASE/K30 | RANDOM_CONTROL | 4.0% | 48879 | 20.8 |
| BASE/K30 | RIDGE | -0.1% | 34068 | 14.2 |
| BASE/K30 | V1 | 13.8% | 28262 | 11.3 |

## Post-hoc diagnostics of the locked block (added after the independent review; descriptive, change no verdict)

These are further looks at the already-consumed locked block (`holdout_exposure.json`). They can only lower confidence.

**1. Survivorship signature.** The frozen Ridge at 20 sessions, with feature columns removed (a zeroed rank feature carries no information):

| features | mean RankIC | p (conservative, one-sided) |
|---|---|---|
| all features | 0.0407 | 0.020 |
| without log traded value | 0.0212 | 0.152 |
| without liquidity vol beta range | 0.0305 | 0.120 |

About half of the learned ranking signal rides on `log_traded_value` (smaller, less liquid names did better), the classic signature of a universe made of TODAY'S survivors; without it the signal is not statistically distinguishable from zero. Top-20 picks sit at a low traded-value percentile.

**2. RankIC by 63-session block (frozen Ridge, H20):** 2023-01: +0.080, 2023-04: +0.083, 2023-07: +0.081, 2023-10: +0.038, 2024-01: +0.030, 2024-04: +0.042, 2024-07: +0.098, 2024-10: -0.012, 2025-01: -0.034, 2025-04: +0.056, 2025-07: -0.040. The signal fades through 2024-25 and is negative in several late blocks.

**3. Null distributions instead of single draws.** Random scores: mean RankIC -0.0002, 95th percentile 0.0071, 99th 0.0114 (200 seeds). Shuffled-label elastic net: 95th percentile 0.0295, maximum 0.0338 (30 shuffles). The single-draw controls in the tables above were weak: RANDOM_CONTROL was one lucky seed, and ELASTICNET_SHUFFLED had all-zero weights (IC exactly 0) for about half of the locked period, so clause (ii) was not a meaningful test; this table replaces it. The learned models' 0.040 exceeds both null ranges but is not far outside the shuffled-label spread.

**4. The equal-weight benchmark was artifacted.** With the flat Rs15.34 per-scrip DP fee applied to about 200 tiny trims per rebalance, the net equal-weight figure fell to 75.7%; without that fee it is 87.6% (gross 89.2%). A random top-20 portfolio averages 66.4% (sd 17.8%, 5th-95th percentile 41%-97%) over the same 31 periods, so the earlier 'random 95%' was a lucky seed. The ^NSEI price index (no dividends) returned 25.5% over the same periods versus about 89% for the equal-weight SURVIVOR universe: the survivor universe itself is hugely flattered, so no portfolio number in this study is evidence of achievable returns. Pre-registered clause (iv) used the artifacted benchmark; it is amended (not used for the verdict, which already fails clause (i)).
