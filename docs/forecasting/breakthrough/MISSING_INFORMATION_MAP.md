# Missing-information map · 25 November 2026 (breakthrough cycle 1)

## Where the 20-session point error comes from, and what a +0.10 pp gain would need

All numbers are on TR_LIQ250_BENCHMARK_V2: 407 origins, 95,893 scored rows, matured-median MAE 8.2362 pp. Source: `br1/diagnose.json`.

The error has two parts:
- **Common move.** This is the date's median return relative to the matured median, i.e. what the whole liquid-250 does together. Its SD across dates is **5.70 pp**.
- **Cross-sectional residual.** This is each stock's return around its date's median. Its within-date SD is **9.40 pp** (median over dates).

**Feasibility curves (HINDSIGHT_DIAGNOSTIC: actual labels, synthetic signals, not forecasts).** The method: give the forecaster a signal with correlation ρ to the realised component, scale it optimally (ρ × σ), and measure the actual date-balanced MAE gain over the median, averaged over 10 noise seeds.

| ρ (signal correlation) | Gain from a cross-sectional signal (pp) | Gain from a common-move signal (pp) |
|---|---|---|
| 0.03 | 0.002 | −0.002 |
| 0.05 | 0.004 | 0.002 |
| 0.07 | 0.007 | 0.004 |
| 0.10 | 0.015 | 0.004 |
| 0.14 | 0.030 | 0.018 |
| 0.20 | 0.064 | 0.023 |
| 0.30 | 0.158 | 0.080 |

**Corrected after the independent review (amendment 1): rank-copula version.** A signal with a given **Spearman IC** to the realised residual, optimally scaled:

| Spearman IC | Hindsight gain (pp) |
|---|---|
| 0.05 | 0.006 |
| 0.10 | 0.024 |
| 0.15 | 0.057 |
| **0.20** | **0.104** |
| 0.25 | 0.163 |

**Planted-signal check:** the BR1 walk-forward stack, given a planted IC 0.20 expert, recovered **+0.088 pp** [0.065, 0.115]. The machinery works.

**Reading (Pearson terms; the rank-IC equivalent for the cross-sectional case is ≈ 0.20):** a +0.10 pp gain needs either of these:
- a stock-specific signal correlated about **0.24–0.25** with the realised cross-sectional residual, **across the whole roster**;
- a market-timing signal correlated about **0.32** with the realised monthly common move.

These figures are from actual heavy-tailed labels, not a Laplace or Gaussian formula. They are higher than the earlier Laplace planning estimate (≈ 0.14), which this supersedes as a planning figure. A signal covering a share q of rows needs a proportionally stronger effect on those rows.

**Where the existing experts are** (date-balanced Spearman IC of each expert's cross-sectional deviation):

| Experts | IC |
|---|---|
| Ridges (PRICE, ALL, OPT, clock-fixed) | 0.034–0.047 |
| Trees (ALL_GBT, OPT_GBT) | 0.044–0.050 |
| Sequence models (TCN, GRU) | 0.029–0.038 |
| SHP (2022+) | 0.022–0.029 |

Their common (market-timing) parts **lose** 0.02–0.46 pp against the median.

**The redundancy structure explains why combining cannot close the gap:**
- **Within families:** the ridges correlate 0.60–0.94 with each other, and the clock-fixed ridges 1.00 with the originals. The trees correlate 0.87.
- **Between families:** ridge, tree and sequence correlate only 0.1–0.3. That is real diversity, but every family is weak.
- **Best possible combination:** optimally combined, the families give an implied IC of about **0.06–0.07**. That is consistent with the measured ensemble (ENS_FULL 0.0587) and worth about **0.005–0.008 pp** on the curve, an order of magnitude short.

## Error classes and the information each would need

| Error class | Prior tested families | Missing data field | Why held data can't substitute | Candidate source | Vintage proof needed | Reach | Test or rejection condition |
|---|---|---|---|---|---|---|---|
| Common monthly move (5.7 pp SD) | A1 trees (timing loses 0.46 pp), US rates (−0.023), RBI/Fed (NOT_SUPPORTED), India VIX (FUTILE) | A month-ahead market-direction predictor with ρ ≈ 0.3 | Every price/macro/vol variant tried had negative value; monthly equity-premium predictability in the literature is far below ρ = 0.3 | None identified | n/a | 100% | Any candidate must first show date-level ρ on matured history with a ≥ 0.2 lower bound before a point test |
| Stock-specific expectation shocks | As-filed earnings (FUTILE), guidance (bound 0.065), calls (CALLX_E1 failed) | **Point-in-time consensus and revisions** (earnings surprise vs expectation; revision breadth) | As-filed numbers are not surprises; calls are delayed copies; guidance is rare | FactSet Estimates PIT, LSEG I/B/E/S PIT (paid; ₹0 constraint) | Original distribution timestamps, revision and withdrawal history, India coverage depth | ~80–95% of liquid-250 if covered | Owner spend decision. Then an outcome-blind coverage census on one year of PIT snapshots. Documented ICs of 0.04–0.07 elsewhere imply the point target is out of reach even then; the ranking objective is the realistic use |
| Flow / forced trading | Margin funding (+0.005 IC, declining), MF portfolios (blocked), ownership (null) | Leverage-stress events (haircut changes, eligibility removals), actual fund flows | Aggregate books measure levels, not forced selling | NSE margin files + exchange circulars on haircut/eligibility changes; AMFI scheme flows | Circular dates; first-seen logs | Episodic | Reopen only with a dated stress-event series and ≥ 50 independent episodes |
| Credit stress | Bonds (reach 4.8%), pledges (bounded) | Traded yields, rating actions | Price-only bond file; few issuers | Rating rationales (ICRA/CRISIL/CARE/IndRa); exchange bond yields | Archive dates | <10% of rows | Specialist downside/range study only; never a broad point claim |
| Sector demand shocks | Sector momentum features (in A1) | Physical activity data (power generation, trade volumes, vehicle registrations) mapped to dated firm exposures | No dated firm-level exposure data | NPP/CEA/CEEW, DGCI&S, VAHAN/SIAM | Release calendars, revision policy | Sector-limited (≈ 3% of rows for power) | Sector specialist study only, after a verified issuer mapping |
| Data artefacts | Label reconciliation, clock fix (≈ 0.02 pp member change) | — | Done | — | — | — | Closed: corrections move errors by < 0.03 pp |

## What this means

The broad +0.10 pp point target needs information about **realised stock-specific outcomes at rank IC ≈ 0.20 (Pearson ≈ 0.25) across the whole roster**, or **market timing at ≈ 0.3**. No held, ₹0-accessible or documented source is near either:
- the best held information reaches about 0.05;
- combining all held families reaches about 0.06–0.07.

The one dense, orthogonal, information-distinct source not yet held is **point-in-time analyst expectations**. It is paid, and its documented strength elsewhere (0.04–0.07) is still far from 0.25. It would matter mainly for **ranking**, where +0.010 IC is a meaningful margin.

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
