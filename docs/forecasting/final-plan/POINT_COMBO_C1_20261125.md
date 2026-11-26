# POINT_COMBO_C1: current verdict (record completed 25 Nov 2026; supersedes the headings further down)

**C1 is closed on recorded labels and on documentary/provider-supported labels. With no proxy label trusted, it is unresolved under these label assumptions. Work on C1 stops here.** An upper bound above 0.10 pp under worst-case labels is not a reason to fit another C1 variant.

| Label assumption (issued denominators: each stock 1 / (407 × issued at its origin)) | First-origin events (primary) | 20-session persistence (sensitivity) |
|---|---|---|
| **Recorded labels.** Scored denominators: certified 0.05808 / 0.06871. Issued denominators, 34 unscored at worst case: | **0.0583** | **0.0690** |
| **All-issued, no proxy label trusted** (9,275 rows at worst case). Shared-parameter bound; the independent-row bound is in brackets | **0.1207** (0.1278): **unresolved under these label assumptions** | **0.1364** (0.1439): **unresolved under these label assumptions** |
| **Documentary + verified provider-supported** (2,973 rows at worst case) | **0.0796** (0.0822) | **0.0915** (0.0941) |

Margin: 0.10 pp. The walk-forward fit was not run and will not be run.

**Scope:**
- **Inputs:** the saved A1 PRICE_RIDGE and ALL_RIDGE forecasts. Their feature lookbacks run on the provider-derived panel calendar.
- **Targets:** v2 price returns, next regular open to the 20th regular close.
- **Population:** 407 exposed origins; 95,927 issued rows, 95,893 scored. Median MAE 8.2362 pp.
- **Class:** convex weights on the two ridge deviations from the median, plus ±2 pp per event family. One parameter set per fixed 13-origin block.
- **Not covered:** a regular-session feature rebuild, other members, within-block variation, and larger caps.

**Post-result selection (recorded):**
- In the addendum below, the provider-corroboration rule was adopted after the rowwise bound had crossed 0.10.
- The heading "CERTIFIED CLOSED" was therefore conditional on that choice. It is replaced by the three lines above.

## Correction of the corroboration credit (part A, 25 Nov)

**The defect:** `point_combo_c1_proxybound.py` inferred `same_clock` from v1 == v2. I re-audited all 6,309 credited rows on actual dates and identity (`point_combo_c1_finish.py`).
- The v2 entry/exit came from the clock record (`benchmark-verify-20261125/clock.json`).
- The provider entry/exit came from panel[i+1] and panel[i+20].
- Identity: the provider ticker had to be an exchange symbol of the same permanent identity and map to no other identity.
- Adjustment sources were traced row by row.

| Credited rows | Count | Example |
|---|---|---|
| Dates match, identity verified, no shared adjustment | **6,302** | AARTIIND, origin 2019-09-30: both windows 2019-10-01 open → 2019-11-01 close; v2 +8.5622 pp, provider +8.5622 pp |
| Dates mismatch | **1** | HDFCLIFE, origin 2025-01-13 (CLOCK_CORRECTED). v2 exits 2025-02-10, the provider 2025-02-07. Both exchange closes are 635.70, so v1 == v2 by coincidence and the old test missed it. **Now untrusted.** |
| Cannot be verified | **6** | FORCEMOT, origin 2026-01-05: the store ticker FORCEMOT.NS serves more than one exchange identity. **Now untrusted** (counted conservatively). |

**Price and adjustment sources:**
- **v2 label:** the exchange's raw daily CM files. Corporate actions follow the reconciliation status. The unarchived session's close is restored from the next file's PREVCLOSE.
- **Evidence:** the provider's (Yahoo) adjusted open/close (`replay_earnings.exec_log`). The provider has no bar on the gap session, so it never uses the PREVCLOSE restoration.
- **Shared adjustment:** none of the 6,302 matching rows shares one. No price-basis sidecar correction (exchange bars) falls inside a window, and no label status uses a provider record or the provider-corroborated class.
- **Limit of independence:** the provider is a second processing and adjustment pipeline, not a second primary market record; both ultimately reflect NSE trades.

## The tightening

All untrusted rows in a block share one parameter vector, and an unknown row's gain is at most |pred − m|. The procedure:
1. Sum the weighted |pred − m| over the block's untrusted rows first.
2. Maximise that sum over the class second. The function is convex, so the maximum is at one of the 3 × 16 = 48 vertices (triangle (0,0), (1,0), (0,1) × β ∈ {−2, 2}⁴). This matches the geometry the LP certificate solved.
3. Add the certified trusted-row gain on the same issued denominators.

It is still an upper bound, because the two maxima may use different parameters.

**Checks:**
- **Fixture:** two rows, d1 = [1, 0], d2 = [0, 1], one event on row 2. The independent bound is 4, the vertex bound 3, and the maximum over 20,000 random interior points 2.988.
- **Real blocks:** the vertex bound never exceeded the independent-row bound in any block.
- **Weights:** the issued-row weights sum to 1 in every case, so every row is counted once.
- **Duality gaps:** at most 4.2e-7. The dual bound is used, so this slack is already inside the bound.

**Artifacts:** `private-data/research/point-combo-c1/finish/`
- `finish.json`: `032db00cc64c88f4`
- `credited_audit.csv.gz`: `511552e4738c7893`
- `blocks-*.csv`
- script `tools/personal/point_combo_c1_finish.py`: `32fb4098…`

The inputs were re-verified against the spec and the certificate hashes before reuse: `e2a76a42`, `cb23adcc`, `70dd78c4`, `9207d0d8`, `25e567a1`, `5e880f9d`, `789e5da7`, `90b87089`.

---

*The original receipt and the first addendum follow unchanged.*

# POINT_COMBO_C1: a bounded median + ridge + disclosure-event point combination · 25 November 2026

## Verdict: RULED OUT ON THIS REPLAY

**The finding that determined it:** the step-3 model class is convex weights on the matured median and the two A1 ridge forecasts, plus each event family shifted by at most ±2 pp. Even with its weights and shifts chosen **with hindsight, separately in every 13-origin refit block**, it beats the median by only **+0.058 pp**. That is +0.069 pp under the 20-session persistence variant, against the +0.10 pp margin.

A walk-forward fit of the same class uses one parameter set per refit block, chosen on earlier data. It cannot exceed this bound, whatever penalty or constraint is applied.

**Next action: close this family.** No prospective candidate is registered.

**Status:** EXPLORATORY_HISTORICAL, on already-inspected dates; offline. Nothing changed in the website, TR_LIQ250_BENCHMARK_V2, DIST_RISK_v1, RANGE_IV_v1, either journal or the Friday scheduler. The contract (`52674dd5…`), the RANGE_IV_v1 registration (`dbd0e44a…`) and the scheduler plist (`c1ba374d…`) are unchanged.

## Inputs and the missing brief

**`TrendRadar_Sol_Continuation.md` is not present on this Mac.** I searched the checkout, Downloads, Documents, Desktop, the research store, Spotlight and the full data volume.
- Steps 1–2 are fully specified in the owner's instruction and ran on the actual files.
- Step 3's brief-only parameters (weight-constraint form, fixed penalty value, event-coefficient bounds) are unresolved. They **do not affect the verdict**, because the class bound above holds for any penalty and for any constraint inside the instruction's permitted interval [L − c, U + c].

**Registry check:** there is no exact predecessor. The nearest are:
- the 23 Nov ensemble tilt (one-slope tilt of the median by a rank: +0.0027 pp, CLOSED);
- v7 (equal-weight rank combination);
- A1 (unconstrained 53-feature stack: MAE 8.355 vs 8.236).

None tests a bounded median + ridge + event combination.

**Commands:**
1. `backend/.venv312/bin/python tools/personal/point_combo_c1.py inputs`
2. `backend/.venv312/bin/python tools/personal/point_combo_c1.py screen`
3. `backend/.venv312/bin/python tools/personal/point_combo_c1_blockbound.py`

Output folder: `private-data/research/point-combo-c1/`.

| Artifact | sha256 (16 hex) |
|---|---|
| `spec.json` (locked before any outcome was joined; canonical body `77421662fa59dc18`) | `e2a76a42e581425c` |
| `issued_table.csv.gz` (all 95,927 issued rows: m, PRICE_RIDGE, ALL_RIDGE, four flags × two persistence rules, feed status; no outcome) | `cb23adccdf9d0a24` |
| `screen.json` | `9902a4ad0d5768ea` |
| `class_bound.json` | `f49e9b47dd456cbf` |
| `point_combo_c1.py` / `point_combo_c1_blockbound.py` | `27df659a130dcd50` / `776ce4649ca2de71` |

| Input | sha256 (16 hex) |
|---|---|
| A1 rows | `7d75687c6cc31d7d` |
| A1 predictions | `70dd78c4e752f19e` |
| A1 protocol | `ddd9026cf0bf2900` |
| A1 results | `3b56f599a0fa05b5` |
| A1 code | `0f7c2b3f4b684b09` |
| v2 labels | `9207d0d8a86686e5` |
| Benchmark freeze | `2414b82a70cfc3b2` |
| Issuance | `70b0f3e2028b8fb7` |
| Order events | `5fafa9f73ac7f983` |
| Candidate-screen code | `3413435481ea664e` |

## Step 1: reconciliation and provenance

**Counts reconciled:** 407 origins, **95,927 issued, 95,893 scored** (34 unscored terminal rows kept in the issued accounting). The join is on (origin, permanent identity `a`).

**Members:**
- `m`: the benchmark's matured median (pooled v2 labels of grid origins j + 22 ≤ i). Its date-balanced MAE reproduces **8.2362 pp** exactly.
- `PRICE_RIDGE` and `ALL_RIDGE`: the A1 **numerical** ridge predictions in simple-return pp. The A1 source was checked: ridge on clipped `expm1(v2)·100` labels, walk-forward refit every 13 origins on matured rows, out-of-sample at every exposed origin.
- No ranks and no published STACK figures were used.

**Cutoff and clock:**
- Event disclosures count only if published at or before 15:30 IST on the origin date (first eligible origin).
- No origin-evening derivatives data were used.
- **Known deviation:** A1's member features use the provider-derived panel calendar, not the regular-session clock (BENCHMARK_VERIFICATION §1). They are causal, but not on the policy feature clock.

**Event flags,** reproducing the candidate screen exactly. Rules: 7-day episode merge, first eligible origin as primary, 20-session persistence as the variant, and overlapping family caps add.

| Family | First-origin rows | Persistence rows |
|---|---|---|
| Promoter sale | 440 | 1,972 |
| Pledge creation | 521 | 1,959 |
| Pledge invocation | 21 | 100 |
| Binding order (ORDER_Q0) | 32 | 149 |

**10,401 issued rows have no disclosure feed** (non-store issuers): MISSING_FEED, no adjustment, kept distinct from an observed absence.

## Step 2: best-case (oracle) screen

**Gain over the median:** |y − m| − max(0, L − c − y, y − U − c), averaged within origin, then equally over origins.

**Hand checks** (passed in code):
- inside the interval: y 1.5, m 1, [0, 2] → 0.5;
- outside: y 5 → 1.0 (= U − m);
- overlapping events, c = 4: y 5 → 4.0;
- events only, y −3, c 2 → 2.0;
- a missing label stays missing (excluded, bounded separately).

| Variant (first-origin events) | Scored mean pp [95% block] | Issued lower / upper | Documentary rows only | Uncertain labels at max |
|---|---|---|---|---|
| Ridge range alone | **+0.409** [0.371, 0.463] | 0.409 / 0.409 | 0.409 | 0.410 |
| Events alone | **+0.019** [0.012, 0.026] | 0.019 / 0.019 | 0.019 | 0.019 |
| Both | **+0.427** [0.385, 0.488] | 0.427 / 0.428 | 0.427 | 0.429 |

- **Events beyond the ridge range:** +0.018 pp (first-origin); +0.076 pp under 20-session persistence, where events alone reach +0.079 and both +0.485.
- **Member spread:** U − L has mean 0.85 pp and median 0.72 pp.
- **What passes the oracle:** only per-row hindsight about which side of the median each return falls. It permits step 3 but is not a forecast. **The events alone cannot clear the margin even with hindsight.**

## Step 3: the fit (not run) and the class bound

The locked walk-forward fit could not be run as the brief defines it, because its penalty and constraint parameters exist only in the missing brief.

**The class bound settles the question without them:**

| Hindsight choice of parameters | Gain over the median (pp) |
|---|---|
| One constant convex weighting over all 407 origins (best: 0.85 median, 0.15 ALL_RIDGE) | **+0.0008** |
| Best convex weights per 13-origin block, numerical component only | **+0.053** |
| Same plus a per-block event shift in [−2, +2] per family, first-origin | **+0.058** (8 of 32 blocks above 0.10) |
| Same, 20-session persistence | **+0.069** (9 of 32 blocks) |

**Attribution, from the same per-block hindsight fits:**
- events beyond the numerical component: +0.005 pp (first-origin) or +0.015 pp (persistence);
- **the increments do not aggregate to 0.10**.

A real walk-forward fit would also fall back to the median for the first 52 origins and choose its weights on earlier data, so it would land lower still.

## What this answers

- The two ridge forecasts do carry some complementary information: a hindsight per-row choice between them and the median would gain +0.41 pp.
- That information is not stable or knowable in advance. A single best weighting gains +0.0008 pp, and even quarterly hindsight weights gain only +0.053 pp.
- Disclosure events are too sparse to matter: 1–4% of rows, adding +0.005 to +0.015 pp.
- **This bounded median + ridge + event family is closed on this replay.**

---

# Addendum (25 Nov 2026): joint certification of the blockwise class bound

## CERTIFIED CLOSED ON THIS REPLAY (both variants), with one stated condition

**Scope of the verdict:**
- **Input clock:** the saved A1 member forecasts, whose feature lookbacks use the provider-derived panel calendar, not the regular-session policy clock. A regular-session feature rebuild would be a different experiment.
- **Targets:** v2 PRICE_RETURN labels of TR_LIQ250_BENCHMARK_V2.
- **Model family:** `pred = m + w1 (PRICE_RIDGE − m) + w2 (ALL_RIDGE − m) + Σ β_k flag_k`, with w1, w2 ≥ 0, w1 + w2 ≤ 1 and −2 ≤ β_k ≤ 2 pp. One parameter set is shared by every stock-date of a 13-origin refit block.
- **Population:** 407 exposed origins; 95,893 scored rows (95,927 issued in the coverage accounting).

**Result:** solved jointly as a linear program with a dual certificate, the best hindsight gain over the median is:
- **+0.0581 pp** for first-origin events (primary);
- **+0.0687 pp** for 20-session persistence (a labelled sensitivity, not promoted).

**Label sensitivity, with the condition:**
- If every proxy and uncertain label is allowed any value (rowwise worst case), the upper bounds rise to 0.128 and 0.144 pp. That alone would make both variants **DATA-LIMITED**.
- Restored-session labels independently corroborated by the provider series (same clock, within 0.10 pp, the CORPORATE_ACTION_RECONCILIATION §4 rule) are trusted; all other labels stay at rowwise worst case. Then the bounds are **0.082 pp** (primary) and **0.094 pp** (persistence), both at or below the margin.
- I chose this corroborated bound **after** the rowwise bound had crossed. Its justification is the independent provider source and a tolerance fixed in an earlier study, not this result. If the corroboration is not accepted, read both variants as DATA-LIMITED.

**Consequences:**
- Under the decision rule, **neither variant's walk-forward fit was run**. No coefficients were fitted with the 0.01 penalty, so there are no ablations and no seed-612 interval.
- The original receipt above is preserved unchanged.

**Correction to the original receipt:**
- Its bound came from a sequential grid search (weights first, then each event shift). That was a lower estimate of the class optimum, not a bound.
- Its sentence "for any constraint inside [L − c, U + c]" overstated the result: the bound covers this convex-weight, bounded-shift class only, not arbitrary forecasts inside the per-row interval.
- The joint LP below replaces it.

## 1. Inputs re-verified

| Check | Result |
|---|---|
| `spec.json` canonical body | `77421662fa59dc18…` verifies (file `e2a76a42…`) |
| `issued_table.csv.gz` | `cb23adcc…` matches the spec |
| A1 numerical predictions | `70dd78c4…` matches the spec |
| v2 labels | `9207d0d8…` matches the spec |
| Median date-balanced MAE | **8.2362 pp** reproduced |
| Earlier grid gains | **0.058057 / 0.068671 pp** reproduced to 1e-15 (`class_bound.json` 0.058057 / 0.068671) |

**Commands:**
1. `backend/.venv312/bin/python tools/personal/point_combo_c1_certify.py`
2. `backend/.venv312/bin/python tools/personal/point_combo_c1_proxybound.py`

Outputs are in `private-data/research/point-combo-c1/certify/`.

| Output | sha256 (16 hex) |
|---|---|
| `certificate.json` | `25e567a1cc1d85db` |
| `blocks-first.csv` | `5e880f9d6e5cde7f` |
| `blocks-persist.csv` | `789e5da73eaea3ac` |
| `proxy_bound.json` | `90b8708938b4c9b1` |
| `point_combo_c1_certify.py` | `251260a562a9edc6` |
| `point_combo_c1_proxybound.py` | `8345eeebc57ddb78` |

## 2. The linear program and its certificate

**Formulation**, per block:
- minimise Σ wᵢ eᵢ subject to ±(w1 d1ᵢ + w2 d2ᵢ + Fᵢβ − rᵢ) ≤ eᵢ, eᵢ ≥ 0, w1 + w2 ≤ 1, plus the bounds above;
- rᵢ = y − m and d = member − m, in simple-return pp;
- wᵢ = 1 / (origins in block × scored stocks in the origin): stocks equal within an origin, origins equal within the block.

**Replay aggregate:** each block is weighted by its actual number of origins. There are 31 blocks of 13 and a final block of 4. No penalty is used.

**Solver:** scipy 1.18.1 HiGHS.

**Dual certificate:** the HiGHS inequality multipliers, projected onto dual feasibility (every eᵢ coefficient wᵢ − λ⁺ᵢ − λ⁻ᵢ ≥ 0) and evaluated as a Lagrangian over the box. This gives a **valid lower bound on the minimum loss** for any multipliers, so baseline loss − dual bound is a valid upper bound on the achievable gain.

| | First-origin (primary) | Persistence (sensitivity) |
|---|---|---|
| Blocks solved, status | 32 / 32 OPTIMAL | 32 / 32 OPTIMAL |
| Largest primal − dual gap | 4.3e-14 | 3.6e-14 |
| **Old sequential grid gain** | **0.05806 pp** | **0.06867 pp** |
| **Joint LP gain (primal)** | **0.05808 pp** | **0.06871 pp** |
| **Certified upper gain (baseline − dual)** | **0.05808 pp** | **0.06871 pp** |
| Grid solution feasible in every block | yes | yes |
| Joint ≤ grid loss in every block (tol 1e-7) | yes | yes |
| Blocks where joint strictly beats grid | 22 | 24 |
| Largest block improvement over grid | 0.0002 pp | 0.0003 pp |
| Blocks with joint gain > 0.10 | 8 of 32 (max 0.253) | 9 of 32 (max 0.285) |
| Median fitted weights (w1, w2) | 0.00, 0.03 | 0.00, 0.05 |

Per-block statuses, primal losses, dual bounds, gaps, coefficients and grid solutions are in `blocks-*.csv`.

**Hand-checkable fixture** (in code; asserted on every run):
- **Setup:** one origin with two stocks; m = 0; PRICE_RIDGE − m = [1, 1]; ALL_RIDGE − m = [0, 0]; y = [−1, +1]; stock A carries an event.
- **Weights first:** every w1 in [0, 1] gives the same loss 2, so the tie stays at the median (w1 = 0). The event step then picks β = −1, for date-balanced loss **0.5**.
- **Jointly:** w1 = 1 with β = −2 fits both stocks exactly, for loss **0**, with dual bound 0.
- **Lesson:** a sequential search can miss the joint optimum. On the real rows the miss was at most 0.0003 pp per block.

## 3. Coverage and label sensitivity

**Bound used for uncertain rows:** for any parameters and any label, a row's gain |y − m| − |y − pred| is at most |pred − m|. Within the class, |pred − m| ≤ D_r = max(|PRICE_RIDGE − m|, |ALL_RIDGE − m|) + 2 × (active families). D_r is the rowwise worst-case forecast disagreement.
- **Bound formula:** an upper bound is the certified LP bound on the trusted rows plus the weighted sum of D_r over the untrusted rows.
- **Why not the per-row oracle's sensitivity:** the per-row oracle's small sensitivity (±0.001) was **not** reused. It does not transfer to a blockwise fit.

**Rows (scored 95,893; issued 95,927):**
- **Documentary:** 86,652 rows, trusted.
- **Restored-session proxies:** 8,646 rows.
  - 6,309 are corroborated: same clock in v1 and v2, and within 0.10 pp of the provider's adjusted executable return.
  - 2,337 are not corroborated and take the worst case.
- **Provider-terms proxies:** 323 rows, worst case.
- **Uncertain:** 272 rows, worst case.
- **Unscored:** 34 rows, worst case on issued denominators.
- **No disclosure feed:** 10,401 issued rows (MISSING_FEED). Their event flags are zero by construction; their members are present.

| Upper bound on the class gain (pp) | First-origin | Persistence |
|---|---|---|
| Scored rows, labels as recorded (certified) | 0.0581 | 0.0687 |
| Issued population, scored labels as recorded + 34 unscored at worst case (issued denominators) | 0.0584 | 0.0690 |
| Trusted rows only (documentary + corroborated), certified | 0.0561 | 0.0665 |
| + uncertain at worst case | +0.0024 | +0.0025 |
| + provider-terms proxies at worst case | +0.0031 | +0.0034 |
| + uncorroborated restored-session proxies at worst case | +0.0203 | +0.0214 |
| + unscored at worst case | +0.0003 | +0.0003 |
| **Total, corroborated sensitivity** | **0.0822** | **0.0941** |
| Rowwise worst case on every proxy and uncertain row, no corroboration | 0.1279 | 0.1441 |

**What moves the closure claim:**
- **The 34 unscored rows:** +0.0003 pp.
- **The uncertain labels:** +0.002 pp.
- **The proxy labels** are the only thing that could carry the bound past 0.10. They do so only if one assumes the 6,309 restored-session labels that agree with the independent provider series are wrong.

## 4. Decision

| Variant | Certified scored bound | With the stated label sensitivity | Rule applied | Walk-forward fit |
|---|---|---|---|---|
| First-origin events (primary) | 0.058 | **0.082** (rowwise, no corroboration: 0.128) | ≤ 0.10: closed | Skipped |
| 20-session persistence (labelled sensitivity) | 0.069 | **0.094** (rowwise, no corroboration: 0.144) | ≤ 0.10: closed | Skipped |

**Covered by this closure:** with the A1 member forecasts as saved (panel-calendar feature clock), no blockwise-constant convex weighting of the two ridge forecasts plus bounded event shifts can beat the median by 0.10 pp on these 407 origins. Choosing the parameters with hindsight on the very outcomes they are scored on does not change that. No walk-forward fit of the class (any penalty, 52-origin minimum, median fallback) can do better than its hindsight bound.

**Not covered:**
- members rebuilt on the regular-session feature clock;
- other member models;
- parameters that vary within a block;
- event caps above 2 pp.

**Live systems unchanged:** the website, the v2 benchmark, DIST_RISK_v1, RANGE_IV_v1, both journals and the Friday scheduler. Verified: contract `52674dd5…`, RANGE_IV_v1 registration `dbd0e44a…`, plist `c1ba374d…`.
