# Liquid-250 benchmark, price-basis audit and new-information decision · 25 November 2026

**Status:** every result below is a **HISTORICAL REPLAY** on previously exposed data.

**Starting evidence:**
- `COVERAGE_AUDIT_20261125.md`: the population is narrowed to the as-of liquid 250;
- `RESEARCH_RECEIPT_BASELINE_RECON_20261125.md`: the baseline reconciliation.

**Not changed:**
- the saved replay-v18b predictions;
- the retired four-arm study;
- the frozen DIST_RISK_v1 contract;
- the live journal;
- the Friday scheduler.

No live outcome was read and no model was fitted. The comparators are ZERO and the matured historical median.

## Commands and digests

**Commands:** `backend/.venv312/bin/python tools/personal/liquid250_benchmark_20261125.py STAGE`, run in this order:
1. `freeze`
2. `availability`
3. `basis`
4. `benchmark`

`availability` refuses to run unless the issuance hash verifies.

**Output folder:** `private-data/research/liquid250-benchmark-20261125/`.

| Artifact | sha256 (first 16 hex) |
|---|---|
| Script `liquid250_benchmark_20261125.py` | `7d822a9f1e00d226` |
| `issuance.json` (canonical issuance hash `51b5c43b29a3ef5a…`) | `70b0f3e2028b8fb7` |
| `issuance.npz` | `6a8693940bc24d4d` |
| `availability.json` / `.npz` | `2c25f9f1321d7b35` / `00a4b4bac9f22807` |
| `basis.json` | `a07c94f45d10fcd8` |
| `benchmark.json` | `5a89ba7c0a575ff1` |

**Inputs** (digests recorded in the baseline receipt):

| Input | Scope |
|---|---|
| Exchange bhavcopy archive | 4,703 usable files from 2007-06-01; manifests `bc8ec96b…` |
| NSE symbol changes | `4b836d0a…` |
| NSE `delisted.csv` | |
| Provider store with the price-basis sidecar | Comparison only; manifest `ebbcaf92…`, sidecar `333d0cdf…` |
| Replay-v18b TOP250 generation | Row lists only, used to label "previously covered"; `f613f494…` |

**Archive panel** (`bhavpanel.build_panel`):
- 4,134 exchange identities, of which 2,260 are kept;
- 627 rename joins;
- 596 split-signature events.

## 1. Benchmark construction

**Origins:** 773 weekly origins, the first session of each ISO week, 2012-01-03 to 2026-10-19. The 407 exposed origins (2019-01-07 to 2026-10-19) are the reporting set. The earlier origins only feed the matured-history comparator.

**Frozen before any later bar was read** (`freeze`; hash written first):

| Element | Rule |
|---|---|
| Roster | Top 250 by the 60-session median traded value **before** the origin; at least 120 observed sessions; every exchange identity, including later-delisted names (`pitroster`; equality with `roster_at` asserted on sample origins) |
| Eligibility | The replay's own rule (`panelfeat.compute`) on the exchange-adjusted panel at the origin: at least 250 of 253 bars, 63-session median traded value of at least ₹1 crore, no daily move above 35% in the lookback, all 18 price features finite |
| Delivery | **Omitted** |
| Issued set | Roster and eligible |
| Peer breadth | Share of the **as-of roster** with mom63 > 0 (`pitroster.peer_breadth`) |

**Peer-breadth checks, all passing:**
- Recomputing on arrays truncated at each origin gives identical breadth.
- An injected future entrant (a new listing at 2019-05-27, immediately the most liquid name) leaves the breadth at the 40 earlier origins unchanged. It enters the roster once it has 120 observed sessions.
- The legacy panel-wide breadth is computed over the 2,260 names retained using their whole history. It differs from the as-of breadth by 0.085 on average (at most 0.31), so it must not be used as a peer feature.

**Exposed origins:**

| Count | Stock-dates |
|---|---|
| Roster | 100,501 (equals the coverage audit) |
| Not in the archive panel | 0 |
| Ineligible at the cutoff | 4,574 |
| **Issued** | **95,927** |

**Availability, recorded after the freeze** (exposed origins):

| Status | Stock-dates | Treatment |
|---|---|---|
| Scored, full path observed | 94,964 | Scored |
| Scored, entry and exit observed, interior gap | 695 | Scored, counted |
| Exit bar missing, stock still trading | 234 | All on **2025-01-06**: its exit session is the Saturday budget session 2025-02-01, whose bhavcopy file the archive lacks. Flagged as an **invalid operational week**, never replaced |
| Terminal consideration unknown (identity ended, no record in held masters; mergers) | 30 | **Kept in the issuance denominator**, unscored |
| Terminal, delisting record | 4 | Kept in the denominator, unscored |
| Entry bar missing | 0 | 1 on the full grid |

Coverage is 95,659 / 95,927 = **99.72%**. That is why 406 of 407 dates are scored.

## 2. What the change of price basis does

**Matched rows:** 84,814 stock-dates on the exposed origins have an executable return on both sources: the exchange archive, and the provider store with its sidecar.

**Window classes:**

| Class | Definition | Rows |
|---|---|---|
| ORDINARY | No adjustment-factor change above 0.1% in either source | 68,849 |
| DIVIDEND_LIKE | A change of 0.1–5% | 15,187 |
| CORPORATE_ACTION | A change above 5% | 778 |

**Jump flag:** a single-day move of at least 35% in the adjusted series inside the return window:

| Jump case | Rows |
|---|---|
| None | 84,640 |
| Exchange only | 152 |
| Provider only | 5 |
| Both | 17 |

**Inputs.** All 18 features correlate at 0.969–0.99996 between the bases, and the median absolute difference is near zero. Eligibility agrees for 142,643 of 143,405 issued-and-mapped stock-dates over the 2012–2026 grid; the store marked the other 762 ineligible.

**Executable return**, exchange minus provider (simple-return pp):

| Rows | n | Mean | Median | Mean abs | Share \|diff\| > 0.5 pp |
|---|---|---|---|---|---|
| All | 84,814 | −0.250 | 0.000 | 0.450 | 13.5% |
| Ordinary, no jump | 68,701 | **−0.049** | 0.000 | **0.072** | 1.1% |
| Dividend-like, no jump | 15,166 | **−0.545** | −0.483 | 1.164 | 64.3% |
| Corporate action (factor change > 5%) | 778 | +0.520 | +0.732 | 7.061 | 96.5% |
| Jump in the exchange series only | 152 | **−66.0** | −66.3 | 66.0 | 97.4% |
| Jump in the provider series only | 5 | **+80.6** | +79.5 | 80.6 | 100% |

**Comparator errors on identical rows** (date-balanced MAE pp; bias; RMSE; 406 dates):

| Rows | Exchange ZERO | Exchange HIST_MEDIAN | Provider ZERO | Provider HIST_MEDIAN | Exchange − provider, median MAE [95% block] |
|---|---|---|---|---|---|
| All | 8.086; −1.23; 11.54 | 8.071; −0.51; 11.49 | 7.999; −1.48; 11.23 | 7.975; −0.59; 11.15 | +0.096 [+0.053, +0.150] |
| Ordinary, no jump | 7.881; −1.33; 11.08 | 7.863; −0.61; 11.02 | 7.858; −1.37; 11.04 | 7.840; −0.49; 10.97 | +0.023 [+0.009, +0.046] |
| Dividend-like, no jump | 7.838; −1.40; 10.79 | 7.833; −0.69; 10.74 | 8.026; −2.33; 11.07 | 7.947; −1.44; 10.94 | −0.114 [−0.242, −0.023] |
| Corporate action (235 dates) | 9.328 | 9.466 | 11.138 | 11.146 | −1.680 [−2.548, −0.253] |

The last column's bracket is the paired exchange-minus-provider MAE of the historical median.

**The bases disagree materially, and each disagreement traces to specific records:**

1. **Exchange series: unadjusted splits, bonuses and rights issues** (152 window rows; −66 pp on average).
   - **TATASTEEL, ex-date 2022-07-28:**
     - the bhavcopy row shows PREVCLOSE 959.40 (not re-based), CLOSE 100.35, quantity 137,156,107;
     - the ISIN changed INE081A01012 → INE081A01020 the next day;
     - the archive's split check (quantity jump within ×1.6 of the inverse price ratio) missed it because volume rose about 17×.
   - The same pattern appears for CESC 2021, IRB 2023, BAJAJFINSV 2022 and ADANIPOWER 2025-09-22.
   - In the full panel, 1,094 single-day moves of at least 35% remain. 189 belong to names the store holds:
     - in 170 the provider's split-adjusted raw price stays flat, so they are corporate actions;
     - the ISIN changes in only 60 of those 170 (bonuses keep their ISIN).
   - So the archive alone cannot tell bonuses from genuine collapses.
2. **Provider series: misdated adjustments.**
   - VEDL 2026-04-30: the exchange re-based PREVCLOSE (×0.351, a demerger) and the provider did not; provider-only jump, +80 pp.
   - TATACOMM 2019-08 and M&MFIN 2020-06/07: the provider's raw prices switch adjustment level inside the window, showing +43% and +23% where the exchange shows −11% and −25%.
   - MOTHERSON 2021-12: the provider's back-adjustment produces a +52% gain where the exchange shows −6%.
   - These defects are the same class as the 22 Nov sidecar repairs, in further names.
3. **Dividends: a definitional difference, not a defect.** The exchange chain is a **price** return; the provider's adjusted close is close to a total return. Dividend windows differ by −0.48 pp (median), with the exchange lower.

**Interpretable comparisons:**
- Ordinary windows without a jump agree to 0.07 pp mean absolute and 0.02 pp in comparator MAE, in **81% of matched rows**.
- Dividend windows are interpretable only with the basis stated (price vs total return).
- Corporate-action windows are **not interpretable on either basis** until an exchange corporate-action record exists.
- The aggregate exchange-vs-provider MAE gap (+0.096 pp) is a mixture of these and is not a property of either basis.

## 3. Exchange-basis liquid-250 benchmark (HISTORICAL REPLAY)

**Comparator, HIST_MEDIAN:** the pooled median simple return of every issued-and-scored row of the matured grid origins (j + 22 ≤ i, from 2012).

**Groups:**
- **Previously covered:** a saved v18b TOP250 prediction exists for that stock and date.
- **Newly covered:** the remainder of the issued set.

**Bracket for corporate actions:**
- **AS_BUILT:** every scored row, which keeps unadjusted actions as fake moves (pessimistic).
- **SCREENED:** drops rows with a ≥35% single-day move in the return window, which also drops genuine collapses (optimistic). Rows dropped: 169 previously covered, 37 newly covered.

| Group | Issued | Scored (coverage) | Terminal unknown in denominator | Issuers scored | Dates | ZERO MAE; bias; RMSE | HIST_MEDIAN MAE; bias; RMSE | Median − zero, MAE gain [95% block] |
|---|---|---|---|---|---|---|---|---|
| Previously covered, as built | 84,958 | 84,735 (99.74%) | 0 | 394 | 406 | 8.084; −1.23; 11.53 | **8.075**; −0.89; 11.51 | +0.008 [−0.015, +0.039] |
| Previously covered, screened | | 84,566 | | | 406 | 7.979; −1.35; 11.18 | **7.970**; −1.01; 11.15 | +0.009 [−0.014, +0.040] |
| Newly covered, as built | 10,969 | 10,924 (99.59%) | 34 | 202 | 406 | 9.622; −0.31; 14.67 | **9.668**; +0.03; 14.67 | **−0.047 [−0.083, −0.013]** |
| Newly covered, screened | | 10,887 | | | 406 | 9.446; −0.49; 14.17 | **9.491**; −0.15; 14.16 | −0.046 [−0.082, −0.012] |
| **Union, as built** | 95,927 | 95,659 (99.72%) | 34 | 594 | 406 | 8.311; −1.09; 12.00 | **8.308**; −0.75; 11.98 | +0.003 [−0.020, +0.033] |
| **Union, screened** | | 95,453 | | | 406 | 8.196; −1.22; 11.62 | **8.192**; −0.88; 11.59 | +0.004 [−0.019, +0.033] |

**Per-date coverage:** median 100%; minimum 0%, on the invalid operational week 2025-01-06.

**What the benchmark says:**
- In the liquid 250, the matured median and zero are **indistinguishable**: union gain +0.003 pp [−0.020, +0.033].
- The newly covered names are about 1.6 pp harder to forecast (MAE 9.67 vs 8.08). There the median is slightly **worse** than zero.
- A future candidate must beat the stronger of the two on the union rows.
- The 0.10 pp practical margin is about 1.2% of the union MAE.

## 4. New-information feasibility decision

**Dossier:** `TrendRadar_Independent_Research_Decision_Dossier_2026-11-23.md` §5 (sha256 prefix `c7d9a291193e04a8`) ranks:
1. own-guidance revisions;
2. dated firm-specific exposure × an observable surprise;
3. guidance width, which is a range objective, not a point return.

**Closed-study bounds used, nothing repeated:**
- Rank 1 was stopped by the 23 Nov guidance census: k = 6 of 400, ceiling U = 0.0647 pp ≤ 0.10.
- Rank 3 needs the same guidance pairs (one confirmed change) and is not a point-return candidate.
- Earnings (v15/v18b FUTILE), announcements (v8.1 NOT_SUPPORTED), promoter purchases (v23 UNDERPOWERED), India VIX (v24 FUTILE), the RBI and Fed transmission pilots (v22 and v14 NOT_SUPPORTED, static or ex-post exposures), the D2 calendar (retired) and price-feature or rank variants (closed) stay closed.

**Selected: rank 2, dated firm-specific exposure.** The mechanism: a dated macro surprise known before entry, multiplied by a firm's **previously filed** net exposure, shifts that firm's 20-session return relative to the median.

**Records check** (all held filings searched; no outcome read):

| Requirement | Held evidence | Verdict |
|---|---|---|
| Firm-level exposure filed before the cutoff, with timestamps | 22,583 quarterly-result documents (publish timestamps held). Only **335** contain any geographic or export revenue wording, from **39** issuers. 46 contain "unhedged" or "foreign currency exposure" text. None is a structured net-exposure value. Annual-report financial-risk notes (Ind AS 107: foreign-currency assets and liabilities, hedged amounts) are **not held** | **Absent** |
| Liquid-250 coverage | 32 of the 594 issuers issued on the exposed origins (5.4%) have any such wording, mostly "outside India" segment notes (ONGC, IRCON, POWERGRID) | Far below a usable share |
| Revision history | Result documents carry versions; exposure fields do not exist to revise | Not evaluable |
| Dated surprise before entry | No USD/INR fixing, forward or other FX surprise series is held (only India VIX and the RBI policy workbook) | **Absent** |
| Unique event dates | Not computable without a surprise series | Not evaluable |
| Overlap with existing features | Static sector tags and ex-post factor betas already failed (v14, v22). Without a filed exposure the candidate reduces to them | Duplicate if built from held data |

**Decision: STOP the exposure candidate.** The exact dependency is two vintaged sources, neither held:
1. **Issuer-level net foreign-currency exposure**, or a geographic revenue split, with each original filing's publication timestamp and later revisions, for at least the liquid-250 issuers: annual-report financial-risk notes or a structured equivalent.
2. **A dated FX surprise series** published before the next open. Example: the FBIL USD/INR reference rate against a pre-dated forward.

Acquiring either is new bulk collection, which waits on the open owner decision ADR-FC-01 (terms of use). No mechanism, comparator or registration is issued. The future evaluation period stays untouched.

**Not selected and not advanced:** the only held timestamped source not yet studied is structured promoter **sales and pledges** (the v23 note's "separate future hypotheses"). The dossier does not rank it, and v23 found the related purchase family underpowered. It would need its own power screen before any registration.

## Unresolved dependencies

| Dependency | Effect | Owner of the fix |
|---|---|---|
| Exchange corporate-action record (ex-date, purpose, ratio) for every identity. The held announcements cover only the 504 store names | Unadjusted splits, bonuses and rights in the exchange basis: 152 matched window rows here, 206 issued rows screened out, plus lookback exclusions under the 35% rule | Data (new source; ADR-FC-01) |
| Missing bhavcopy file for the Saturday session 2025-02-01 | One invalid operational week (234 issued rows) | Data (one archive file) |
| Total-return basis (dividend records for non-store names) | Exchange returns are price returns; −0.48 pp in dividend windows | State the basis; or obtain the dividend record |
| Terminal consideration for ended identities (mergers such as HDFC) | 34 issued rows unscored, kept in the denominator | Scheme-of-arrangement records |
| Provider adjustment misdating (VEDL 2026, TATACOMM, M&MFIN, MOTHERSON) | Affects only the provider comparison basis | Extend the price-basis sidecar if the provider basis is used again |

## Recommendation

1. **Adopt the exchange-basis liquid-250 benchmark as the reference for new historical research.** Report it with:
   - the bracket (as built vs screened);
   - price-return basis stated;
   - the invalid week flagged.

   Union HIST_MEDIAN MAE is 8.308 pp as built and 8.192 pp screened, over 406 dates, 594 issuers and 99.72% coverage. Zero is equally good.
2. **The single candidate, dated firm-specific exposure, is STOPPED** for want of two named vintaged sources. No other dossier candidate has demonstrable timestamped records and an open bound.
3. **The next justified step is the exchange corporate-action record**, not a new information source. Without it, corporate-action windows remain uninterpretable on the reference basis.
