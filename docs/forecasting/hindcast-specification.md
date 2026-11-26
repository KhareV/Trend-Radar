# Hindcast specification (as implemented in `backend/app/forecast/hindcast.py`, `hindcast_run.py`)

Registered before any outcome was computed: `preregistration.json` (sha256 in every ledger record), plus two amendments made before any result existed (`preregistration-amendments.json`: D1 execution basis, D2 penalty scale).

## Conventions (distinct, never mixed)
For a decision after the close of session t (all bars up to t available; features use only columns ≤ t):
* **Statistical label (cc):** `close(t+1) → close(t+1+H)`, adjusted close-to-close. H=20 covers sessions t+2..t+21. Research quantity, not a fill.
* **Executable-proxy label (oc):** `open(t+1) → close(t+H)`, covering sessions t+1..t+20. Reported separately as an IC; it is a different interval from cc.
* **Simulation basis (amendment D1):** trade at `open(t+1)`, each period `open(t+1) → open(t+1+H)`, so re-selection decisions are executable. Costs on actual executed deltas.
* Track A target: cross-sectional rank of the cohort-relative cc return. No Nifty 500 TRI exists locally, so the benchmark is the cohort mean (`UNIVERSE_RELATIVE`); a common benchmark does not change within-date ranks, so Track A measures ranking skill, not whether a stock rises.
* Track B target: own cc return > 0 (probability), compared with the training base rate.

## Origins, training, validation
* Origins: first session of each ISO week from session index 126 (feature warm-up).
* Training for origin t: origins j with `j+1+H+1 ≤ t` (label ended and one-session embargo), expanding, refit every origin, at least 8 matured origins. `AsOfView.label_cc` raises `LabelNotMature` otherwise.
* Cross-sectional rank normalisation, standardisation and fits use only matured training rows; nothing is global.
* Locked test: **impossible** (history ≈ 1 year). No result can exceed `RESEARCH_ONLY`.
* H60 is `NOT_EVALUABLE`: 126 warm-up + 8 matured origins + 60-session outcome exceed 262 sessions.

## Features (5, all as-of)
mom63, mom126_skip21, rev5, lowvol63, prox126. A row with a missing bar or a suspected unadjusted corporate action in its feature window is excluded, not imputed. Excluded by rule: current sector tags, current Yahoo ratios, legacy_v1 composite, news.

## Inference
Date-wise Spearman RankIC (a constant score counts as IC 0); mean over origins; Newey–West/Bartlett SE (lag ⌈H/5⌉−1, floor 1). With 12 overlapping origins the raw HAC p-value is about 3x oversized (16% rejections at nominal 5% in a Monte-Carlo MA(3) null, a test in `test_hindcast.py`), so **the p that feeds multiple-testing control is the larger of the HAC p and the worst thinned non-overlapping p** (origins at least H sessions apart, every starting phase). **Holm** runs over a family of 45 = 18 executed tests (H5 and H20 × nine methods, negative controls included) + 9 unevaluable H60 cells + 18 earlier same-data looks (RESEARCH_LEDGER_20261111), the last two counted as p=1. Adjusted p-values are released only with at least 6 independent blocks (⌊(last origin + 1 + H − first origin)/H⌋). Ties in cross-sectional ranks get average ranks.

## Simulation (mechanics only)
Rebalance on real origins (first test origin, then the first origin ≥ H sessions later); trade at open(t+1); period open(t+1) → open(t+1+H); buys are paid from cash (no implicit borrowing); retained names pay nothing; everything is sold at the end and exit costs are charged; period returns are net of each period's own costs; the equal-weight reference is gross and labelled so.

## Ledgers
`predictions.ndjson` and `outcomes.ndjson` (private data directory) are append-only, hash-chained (each record carries the previous hash; `verify_ledger` detects in-place edits, reordering and duplicates; a truncation or a complete recomputed rewrite is detected only against the head and record count recorded in `experiment-registry.json`; the chain proves post-hoc integrity of a one-pass retrospective run, not pre-commitment), one prediction record per (model, horizon, origin) holding the whole cohort's scores, and a separate outcome record per prediction. A run refuses an existing run directory so records are never duplicated. The run is deterministic (two runs of unchanged code gave identical ledger heads).
