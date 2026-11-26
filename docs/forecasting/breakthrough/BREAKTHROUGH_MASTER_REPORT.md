# Breakthrough cycle 1: can the measured increments combine? · 25 November 2026

**Grades, kept separate:**

| Dimension | Grade |
|---|---|
| (1) Data/PIT and reproducibility | **Good**: expert rows asserted aligned; frozen median reproduced; independent review found no leakage |
| (2) Research feasibility | **Done** for combination; the source census is done |
| (3) Exploratory historical improvement | **None material**: best +0.0034 pp |
| (4) Independent confirmatory evidence | **None** |
| (5) Product integration | **Unchanged**: nothing qualified |
| (6) Preservation | **Local restore-tested checkpoint**; an external copy is still needed |

## The answer

**No. The existing increments do not combine into a material point-forecast gain.** All eleven saved out-of-sample experts were combined:
- with a LAD stack of their cross-sectional parts, with and without their market-timing parts;
- with a residual absolute-loss tree;
- with a volatility-conditioned stack.

**Results:**
- **Best:** **+0.0034 pp** (scale-free W1) and **+0.0032 pp** (W3 residual tree), against the +0.10 pp margin. **Every candidate is futile**: its one-sided 95% upper bound is below +0.10.
- **Hindsight:** even with weights chosen per 13-origin block on the block's own outcomes, the stack class reaches only **0.063 pp**.

**Why:**
1. **The experts are mostly the same information.** Ridges correlate 0.60–0.94 with each other (the clock-fixed ones 1.00); trees 0.87.
2. **Real diversity exists only across families** (ridge, tree, sequence: 0.1–0.3), and every family is weak (rank IC 0.02–0.05).
3. **Every expert's market-timing part loses** (0.02–0.46 pp). Adding timing to the stack costs 0.137 pp.
4. **The gap is about information, not method.** A +0.10 pp gain needs a stock-specific signal with **rank IC ≈ 0.20** to the realised outcome (hindsight curve on actual labels). That is **four times** the best held information.
5. **The method is not the bottleneck.** A planted IC 0.20 signal fed through the same walk-forward stack is recovered at **+0.088 pp** [0.065, 0.115].

**Scope and status:**
- **Scope:** TR_LIQ250_BENCHMARK_V2; 407 origins; 95,927 issued and 95,893 scored rows; next regular open to the 20th regular close; simple return in pp; date-balanced MAE; matured median 8.2362 pp. Every candidate falls back to the median and is scored on all rows.
- **Status:** EXPLORATORY_HISTORICAL. Every origin was inspected by earlier studies. No sealed outcome, live journal or prospective record was read.

## What was run (traceable)

| Step | Evidence |
|---|---|
| Preservation | Checkpoint `TrendRadar/backups/source-checkpoints/20261125T1653` (54 MB): git bundle (HEAD 3978dbb, verifies), 2,320 modified/untracked files, opaque journals/ops/authority, plist. **Restore-tested** in a temp directory: 2,320/2,320 hashes match. **Same disk**, so an external copy is still needed |
| Protocol | `research/breakthrough-20261125/br1/protocol.json`, sha256 `1e65dacd…`, frozen before any computation |
| Amendment 1 | `amendment-1.json` `bb63ffce…`, recorded **before** any pilot result was read, after the independent review |
| Diagnostics | `diagnose.json` (per-expert decomposition, correlations, Pearson feasibility curves) |
| Pilots | `pilots.json`, `pilot_predictions.csv.gz` |
| Amendment results | `amendment-1-results.json` (W1 variants, rank-copula curves, injection test, futility, alignment) |
| Code | `tools/personal/br1_complementarity.py`, `tools/personal/br1_amendment1.py` |
| Review | tr-quant-auditor (read-only): no leakage; five material/minor findings, all addressed in amendment 1 |
| Solver note | W2's LAD stalled in HiGHS simplex (degenerate common columns). `lad()` was switched to HiGHS interior point (same estimand) before any result was read; the run restarted |

## Complementarity audit (diagnostics, recorded labels)

| Expert | Coverage | Raw gain vs median (pp) | Market-timing part only | Cross-sectional part only | Cross-sectional IC |
|---|---|---|---|---|---|
| PRICE_RIDGE | 100% | −0.019 | −0.022 | +0.004 | 0.034 |
| ALL_RIDGE | 100% | −0.026 | −0.034 | +0.008 | 0.046 |
| ALL_GBT | 100% | −0.509 | −0.462 | −0.114 | 0.044 |
| OPT_RIDGE | 100% | −0.026 | −0.032 | +0.006 | 0.042 |
| OPT_GBT | 100% | −0.515 | −0.456 | −0.123 | 0.050 |
| PRICE_RIDGE_CF | 100% | −0.018 | −0.021 | +0.004 | 0.035 |
| ALL_RIDGE_CF | 100% | −0.026 | −0.035 | +0.008 | 0.047 |
| SHP_RIDGE | 61.6% | −0.021 | −0.023 | +0.001 | 0.022 |
| SHP_GBT | 61.6% | −0.254 | −0.230 | −0.048 | 0.029 |
| TCN (score) | 100% | n/a | n/a | n/a | 0.029 |
| GRU (score) | 100% | n/a | n/a | n/a | 0.038 |

**Row-gain correlations:** the ridges' row-level gains correlate 0.78–0.98 with each other, and the trees' 0.84–0.90. Ridge-to-tree gains correlate −0.18 to +0.08. Their wins come on different rows, but the trees' wins are dominated by large timing losses.

## Model comparison (walk-forward, fallback to the median on every row)

| Candidate | MAE (pp) | Gain vs median [95%] | Futile vs 0.10 | Rows with a non-fallback forecast | IC of the adjustment | Notes |
|---|---|---|---|---|---|---|
| Matured median | 8.2362 | n/a | n/a | n/a | n/a | Benchmark |
| W1 cross-sectional LAD stack (primary, λ 0.01) | 8.2362 | +0.0001 [−0.0095, +0.0084] | yes | 83.9% | 0.025 | Weights end on OPT_GBT, ALL_RIDGE_CF, GRU |
| W1 unpenalised | 8.2397 | −0.0035 [−0.0149, +0.0064] | yes | 83.9% | n/a | n/a |
| W1 scale-free | 8.2329 | +0.0034 [−0.0067, +0.0135] | yes | 83.9% | n/a | n/a |
| W2 = W1 + market-timing parts | 8.3728 | −0.1365 [−0.3759, +0.0358] | yes | 83.9% | 0.031 | 2021 alone −0.81 |
| W3 residual absolute-loss tree, nested shrink | 8.2330 | +0.0032 [−0.0019, +0.0085] | yes | 70.7% | 0.044 | Shrinkage chosen 0–0.5 |
| W4 vol-tercile conditional stack | 8.2709 | −0.0346 [−0.0822, −0.0026] | yes | 82.8% | 0.031 | Conditional gating overfits |
| H1 hindsight W1 class (per-block in-sample) | n/a | **0.063** (ceiling, not a forecast) | n/a | n/a | n/a | n/a |
| Injection test: W1 + planted IC 0.20 expert | 8.1480 | +0.0882 [0.0652, 0.1146] | no | n/a | n/a | Machinery check |

**Multiplicity:** Holm over W1–W4: W3 0.736, the others 1.0. The intervals are 26-origin block-bootstrap percentile intervals. The decision lower bound is the 2.5th percentile, which is stricter than the protocol's one-sided wording. That is stated explicitly.

## What information is missing (full map: `MISSING_INFORMATION_MAP.md`; census: `SOURCE_CANDIDATES.csv`)

**Requirement:** a whole-roster stock-specific signal with **rank IC ≈ 0.20**, or market timing with correlation ≈ 0.3.

**Where held and ₹0 sources stand:** the best reaches about 0.05, and all of them combined about 0.06–0.07.

**The single dense, information-distinct source not held: point-in-time analyst expectations** (FactSet / LSEG I/B/E/S PIT).
- It is paid, which runs into the ₹0 constraint.
- Its documented ICs elsewhere (0.04–0.07) are still short of 0.20 for point MAE.
- Its realistic value is for **ranking**, where +0.010 IC is a meaningful margin.

**Untested free sources:** SLB lending reports, rating rationales, GDELT, and sector activity data.
- All are narrow or unverified in reach.
- None is a plausible route to IC 0.20 across the roster.
- Each has a defined outcome-blind probe in the census.

## What this cycle did not do, and why

- **No product change.** No candidate qualified. The website keeps the frozen v1 ranking, the honest research panels and the existing prospective studies.
- **No second-cycle source pilot** this session. The census ranks the candidates; the next step for each is in `NEXT_DECISIONS.md`.
- **Not run:** the full regression suite. No product code changed; this cycle added two research scripts and docs only.

## Closure-audit notes (25 Nov 2026; this report's numbers and the frozen BR1 records are unchanged)

- **Row alignment, grade (1):** this was first only asserted. It is now **proven by reconstruction**:
  - every expert's inputs were rebuilt from the original generation inputs and match the saved files bit for bit (A1 features, SHP features, the sequence tensor);
  - identifiers match on every row;
  - deliberate within-date permutation fails.

  Details are in `CLOSURE_AUDIT_20261125.md`.
- **Scope of the IC ≈ 0.20 requirement:** a hindsight diagnostic. The planted signal is Gaussian-copula, equally informative on every row, and optimally scaled from a seven-point grid. A signal concentrated on large-move rows could reach +0.10 pp with a lower average IC, and one covering only part of the roster needs a stronger effect where it applies. "Four times the best held information" is a ratio of rank ICs under this model, not a general law.
- **Scope of H1 (0.063 pp):** this bounds only linear stacks of these 11 experts' cross-sectional parts, with weights chosen per 13-origin block. It is not a bound on other model classes or other inputs.
- **Injection test:** a machinery check. It shows the walk-forward stack can recover 85% (0.088 of 0.104 pp) of a planted IC-0.20 signal. It does not show that W1 is the best possible combiner.
- **Multiplicity:** the Holm family was W1–W4. The amendment variants (unpenalised, scale-free) and the injection test were outside it. Including them would only raise p-values, and no claim depends on them.
- **Amendment timing:** amendment 1 was recorded at 17:08:52 IST:
  - **after** the diagnostics and the independent review, which used actual labels in hindsight;
  - **while** the first pilot run (started 16:57) was in progress.

  No pilot value had been read at that point. The first values appeared at 17:42 IST, after the solver change and restart.
