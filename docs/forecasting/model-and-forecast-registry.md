# Model and forecast registry

## Models (all numpy, fixed pre-registered hyper-parameters, refit at each origin on matured rows)
| Model | Role | Estimated on real data | Status |
|---|---|---|---|
| MOM63, MOM126_21, REV5, LOWVOL63, PROX126 | simple single-feature baselines (sign fixed in advance) | no fit | RESEARCH_ONLY |
| RIDGE_RANK (λ=1 on standardised columns) | linear | yes | RESEARCH_ONLY; no skill |
| ELASTICNET_RANK (α=0.05, l1=0.5) | regularised linear | yes | RESEARCH_ONLY; no skill |
| RANDOM_CONTROL, ELASTICNET_SHUFFLED | negative controls | — | behave as no-information, as required |
| BASE_RATE, LOGIT_RIDGE | Track B | yes | NO_VALID_FORECAST; not better than the base rate |
| legacy_v1 | incumbent | **cannot be recomputed as-of** (needs 253 closes) | comparison NOT_RUN |
| Gradient-boosted tree, NN3, P18 candidates | challengers | **not run** (no library installed and no dependency added for ~3–17 independent blocks; effective sample does not support a network; P18 has no real-data estimator) | NOT_RUN |

## Forecast status (what the product shows)
* Track A (cross-sectional): `NO_VALID_FORECAST`. Track B (own direction/return): `NO_VALID_FORECAST`. The Forecasts page shows the hindcast aggregate as research only; no probability, price target or BUY/SELL is shown.
* `legacy_v1` remains the default and is unchanged. Kill switch: the section appears only when `TR_HINDCAST_SUMMARY` points at a valid summary; removing that file (or the env var) restores the previous page without touching history, results or ledgers.

## Prospective shadow journal: remains DISABLED
`forecast/log.py` (append-only, hash-chained, outcomes written separately after maturity) is implemented and untouched. It is not enabled because (1) no model has reached even a documented `HINDCASTED` robustness level, and the log refuses a model without a valid forecast, and (2) the saved scan ends 2026-11-09 while today is 2026-11-18: predictions emitted now from that cutoff would not be prospective, since nine sessions of prices already exist. A genuinely prospective journal needs a fresh scan taken before the outcome window (the owner can run `./trendradar refresh --yes-contact-yahoo`, subject to the Yahoo-terms note in `data-source-access-and-vintages.md`).

## Ledger heads (run `hindcast-20261118T180911Z`)
Recorded in `experiment-registry.json` (predictions 300 records, outcomes 270 records; chain verified by `verify_ledger`).
