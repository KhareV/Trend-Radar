# FINAL FORECASTING STRATEGY

## What TrendRadar should forecast
| Output | Track | Horizon | Status today | Rule |
|---|---|---|---|---|
| Cross-sectional rank percentile (frozen v1) | A | H20 (H5/H60 secondary, descriptive) | RESEARCH_ONLY | default ranking; label as research until prospective evidence |
| Combined rank (ENSEMBLE ⊕ V1, equal weight) | A | H20 | EXPERIMENTAL (shadow) | shown as research percentile, never as a forecast of return |
| 20-session realised volatility / downside (5% quantile) | R (new) | H20 | NOT_RUN → Stage 2 | the most plausible first VALIDATED output |
| Single-stock up/down probability, expected return, price target | B | any | UNAVAILABLE | invalidated (calibration slope ~0.1); never shown |
| Portfolio, trade or profit statements | — | — | UNAVAILABLE | never |

**Why:** returns are dominated by noise at stock level (RankIC 0.04–0.07 after every effort); risk persists and is the one quantity users can act on with a defensible forecast. Horizon stays H20 (matches label maturity and sample size; H5 is noisier, H60 loses origins). Horizons are not changed because another produced a better metric.

## Data
Prices/OHLCV (history-max, refreshed), corporate actions as provided (not fully adjusted), benchmark price indices (not total-return), delivery (MTO), announcements (raw store), sector labels (current, not point-in-time). No paid or synthetic sources. Fundamentals/XBRL earnings: optional, only with its own registration.

## Models
Frozen baselines first: naive, v1, EWMA/HAR (risk). Candidate families: regularised linear (ElasticNet/Ridge F30), HistGradientBoosting, 3-model rank-average ensemble. No further neural or foundation-model work for returns. Complexity enters only when a pre-registered, hash-frozen study shows Holm-significant gain over the simpler model.

## Evaluation
As-of walk-forward, weekly origins, matured labels only, embargo 1, purged overlap, conservative p = max(HAC, worst thinned non-overlap), Holm over the whole registered family, ALL and PIT250, period split (≤2018, 2019-22, 2023-25, 2025-10→), yearly consistency, random-score and shuffled-label controls, v1 as incumbent. Details: `FORECAST_VALIDATION_AND_PROMOTION_STANDARD.md`, `EXPERIMENT_REGISTRY_PLAN.md`.

## Success and failure
* **Success:** (a) a self-updating, honestly labelled system; (b) ≥26 matured prospective H20 origins scored; (c) any output reaching VALIDATED only through the standard.
* **Failure (honest outcome):** `NO_VALIDATED_FORECAST` — v1 plus the labelled research ranking remain; the system abstains rather than invent confidence.

## Unavailable until validated
Everything except rank percentiles with a RESEARCH_ONLY badge. No probabilities, targets, returns or advice.
