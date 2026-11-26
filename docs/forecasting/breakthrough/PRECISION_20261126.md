# Precision-first continuation · 26 Nov 2026 (21:15–21:45 IST)

This continues the owner's precision-first directive. It is source feasibility and data quality only.
- **No new model fit:** none.
- **No new outcome test:** none.
- **No sixth registration:** none.
- **Unchanged:** contracts, journals, scheduler and product. The sealed journals were re-hashed and are identical (55 files).
- **Not on this Mac:** the owner's package files (`source_examples.json`, `verify_examples.py`). Their values were rebuilt from the directive text as test fixtures.

**Tools added:**
- `tools/personal/precision_checks_20261126.py`: stages `a1`, `a2`, `a3`, plus two prospective pure functions.
- `tools/personal/sec_guidance_preflight.py`: stages `fetch`, `clock`, `wit_nse`.
- `tools/personal/wit_guidance_extract.py`: needs pypdf from system python3.

**Tests added:**
- `backend/tests/test_precision_checks_20261126.py`: 4 tests.
- `backend/tests/test_sec_guidance_rules.py`: 9 tests.

**Outputs** are under `research/precision-20261126/` and `research/sec-guidance/` (28 MB, raw content-addressed, with a manifest).

## Decision table

| Item | Status | Key numbers |
|---|---|---|
| A1 filing-basis selection | **CONFIRMED_DEFECT**; material in 2019 only | 1,362 issued rows (1.4%) affected; 2019 8.0%, 2020 2.3%, ≤ 0.3% later |
| A2 market-cap proxy | **CONFIRMED_DEFECT**; effect on valuation ranks **MATERIALITY_NOT_ESTABLISHED** | 8.0% of rows > 5% error; rank agreement 0.996 (B/M), 0.985 (E/Y) |
| A3 RANK_STACK attribution | Reproduced; descriptive attribution only | Gain sits in the training design (C − A +0.0102), not rank aggregation |
| B SEC guidance (ACN, CTSH, INFY exhibits) | **SOURCE_FEASIBLE** after a declared-contact retry (first attempt 403) | Accenture 11 of 11 comparable (passes gate); Cognizant 8 of 11 (73%) |
| B Wipro guidance via the exchange | **SOURCE_FEASIBLE**, below the 80% coverage gate; single issuer, so **UNDERPOWERED** | 8 of 11 pairs comparable (73%); fixture +1.42% reproduced |
| C exposure transmission | **BLOCKED_SOURCE** (shock exhibits) + **UNDERPOWERED** (planning) | MDE 2.7 pp sector-level at 31 clusters; within-IT IC MDE 0.12 |
| D FADA retail vs wholesale | **PARKED** | No lawful inventory: the listing renders no list without scripts; no matched wholesale |
| New protocol | **none READY_FOR_NEW_PROTOCOL** | |

## A1: acquisition clock census

**Inputs:**
- listing: 50,435 rows from 1,043 files (`nse-results` + `nse-integrated`);
- manifest: 24,728 entries (sha `25ee811b…`);
- frozen identities via the liquid-250 context symbols. 10 windows that map to more than one identity were quarantined.

**Counts:**
- 28,132 issuer-periods in total. 17,682 have both bases.
- In **13,524** the standalone filing was public strictly first. **None of those standalone filings was fetched**, because the collector keeps only the consolidated document once one exists. This confirms the directive's reading of `pilot_rows`.

**Gap from first standalone to first consolidated publication:**
- median 2.4 minutes, 90th percentile 24 minutes, usually the same results release;
- **648 issuer-periods** with a gap above 1 day; 99th percentile 328 days.

**Benchmark rows between the two publication sessions:** **1,362 of 95,927 issued rows (1.42%; date-balanced 1.41%)**, on 163 origins (maximum 23% of one origin).

| Year | Affected rows | Share of issued rows |
|---|---|---|
| 2019 | 993 | **8.0%** |
| 2020 | 289 | 2.3% |
| 2021 | 37 | 0.30% |
| 2022 | 17 | 0.14% |
| 2023–26 | ≤ 13 per year | ≤ 0.11% |

Survivors make up 99.9% of the affected rows. Issuers with no listing file at all (later-delisted names) are UNKNOWN; they are not counted as omissions.

**Two mechanisms:**
1. **Pre-mandate quarterly periods, FY2018–19.** For example, a "consolidated" row for the June 2018 quarter appeared about 351 days after the standalone, so that quarter was invisible for nearly a year.
2. **Annual results.** For March 2019 and March 2020, the consolidated filing came a median 32 and 16 days after the standalone.

**Publication-time quality** of the earlier standalone filings: 11,991 have both stamps (BOTH); 1,533 are AN_ONLY, i.e. the announcement stamp only.

**Materiality.** Under the proposed rule (more than 5% of rows in any year), this is material for 2019 only. FUND_PIT_A1's 2019 year carried 37 origins of the 387-origin window, and its 2019 gain was −0.014. Whether a correction changes the full-window conclusion (upper bound 0.0048) is **not established**: no corrected run was made.

**Re-fetch queue:** **181 issuer-periods**, standalone documents from the exchange archive. Not downloaded; that needs an owner decision.

**Prospective fix (designed and tested, not applied):** `asof_select`. Among documents public at the cutoff it picks the preferred basis, so a later consolidated filing never hides an earlier standalone one. Tests cover the standalone→consolidated sequence, revisions and future-document injection.

## A2: market-cap accuracy vs the exchange MCAP file

**Reference:** the exchange's daily MCAP file, issue size × close, posted after the close, so QA only. 2024-02-05 to 2026-10-19: 142 origins, **30,320 matched rows** (91.6% of issued rows). FUND's reference choice was reproduced read-only: the latest fresh filing with shares.

**Accuracy:**
- The raw close matches the exchange close on every row (no PRICE_MISMATCH).
- **Absolute error:** median 0.06%, 90th percentile 4.2%, 95th percentile 7.1%.
- **Share of rows above a threshold:** **> 2%: 21.2%; > 5%: 8.0%; > 10%: 3.0%**.
- **Bias:** median 0.
- **After FUND's own market-cap range rule:** 7.9% above 5%.
- **By year (> 5%):** 2024 7.1%, 2025 7.9%, 2026 9.3%.

**Strata:**

| Stratum | Rows | > 5% error |
|---|---|---|
| Shares match (±1%) | 27,959 | 4.6% |
| Issuance / buyback (stale shares) | 1,636 | 39% |
| Split/bonus factor round trip | 129 | 52% |
| Unresolved corporate action | 234 | 41% |
| Large share mismatch (unit or identity) | 362 | 100% |

**Cause in the shares-match stratum.** The error equals the change in the exchange-panel adjustment factor exactly (correlation 1.000; 99.9% of rows above 5% explained). The adjusted-price carry picks up the exchange's dividend and other re-basings. Cash dividends must not enter market cap; the directive's suspicion is confirmed.

**Valuation-rank agreement** (same numerators, exchange cap vs estimate, within origin):
- book-to-market: median rank correlation **0.996** (minimum 0.963), top/bottom-quintile agreement 0.991;
- earnings yield: median **0.985** (minimum 0.955), quintile agreement 0.990.

**Adjudication of 60 rows** (30 largest, one per issuer, plus 30 fixed-random, seed 20261126). This is automated cause attribution from the filings' own paid-up and face-value facts, the exchange issue size and close, and the panel factor. It is not a manual page reading.

| Sample | Unit/identity mismatch | Unresolved corporate action | Shares OK |
|---|---|---|---|
| 30 largest | 20 | 5 | 5 |
| 30 random | 1 | 1 | 28 |

**Materiality:**
- Under the proposed OR-rule, the row-error criterion is met (8.0% > 5%).
- The rank criterion is not met (0.985–0.996 ≥ 0.98).
- So the defect is real, but its effect on the ranking result is small. A corrected FUND study would only be considered after complete source QA and an owner decision.

**Prospective fix (tested, incomplete):** `cap_at_origin` = raw origin close × period-end shares × share-count factors (splits and bonuses only) with ex-dates in (period end, origin]. Before 2024, the factors would come from the exchange corporate-action files (`nse-pr/*-bc.csv`, held from 2011).

**Still pending:** share-count changes through issuance, buybacks, rights issues and mergers between filings. These need a dated share-count history (the exchange issue size from 2024-02; before that, the filings' paid-up capital plus corporate actions). Until it exists, such rows must be marked cap-uncertain. No corrected feature panel has been built, and FUND is not to be rerun until one passes the exchange-reference check.

**Code checks:**
- The period-state key is (period end, ytd months), without basis. That is safe only because the store holds one basis per period; a two-basis store would need basis in the key.
- Exact-zero totals are missing, while zero dividends are kept.
- Capex uses `abs()`.
- TTM uses one basis and year-to-date lengths of 3, 6, 9 or 12 months.

## A3: RANK_STACK attribution (saved predictions only, 407 exposed origins)

**Inputs:**
- `agg-all-signals-a1/predictions.csv.gz` (`70dd78c4…`);
- `rank-obj-a1/predictions.csv.gz` (`288c511c…`).

**Alignment:** row order, `i`, `a` and STACK are asserted identical. All 95,927 issued rows carry all four predictions, and 95,893 carry labels.

**Ranking rule:** ranks are computed on the issued cross-section **before** dropping the 34 unlabeled rows, as the directive requires. This gives D = 0.0614685. Ranking after dropping them reproduces the recorded 0.0614826 exactly, so the 1.4e-5 difference is that rule alone. A = 0.0517994, exact.

| Score | IC | 95% CI | Top-20 excess (pp) |
|---|---|---|---|
| A original, raw average (STACK) | 0.0518 | [0.027, 0.082] | 0.69 |
| B original, rank average | 0.0544 | [0.028, 0.084] | 0.67 |
| C rank-objective, raw average | **0.0620** | [0.036, 0.091] | **0.75** |
| D rank-objective, rank average (RANK_STACK) | 0.0615 | [0.033, 0.091] | 0.53 |

| Difference | Gain | 95% CI |
|---|---|---|
| B − A (aggregation, original models) | +0.0026 | [−0.0078, +0.0107] |
| D − B (training design, given rank aggregation) | +0.0070 | [−0.0113, +0.0205] |
| D − C (aggregation, new models) | −0.0005 | [−0.0123, +0.0076] |
| C − A (training design, given raw average) | **+0.0102** | [−0.0033, +0.0218] |
| D − A (total) | +0.0097 | [−0.0115, +0.0243] |

**Reading** (descriptive, after the result; no promotion):
- The improvement sits in the training design: rank target, date weights and the tree's loss, which cannot be separated.
- Rank-averaging adds nothing on the new models, and it is what lowers the top-20 excess. C keeps the IC and has the best top-20.
- C was **not** pre-specified. Choosing it now would be selection after the result.

**Planning** (the directive's numbers, which match this run's interval): half-width ≈ 0.029 at 156 origins. A 156-origin forward contract for **superiority** over +0.010 is not justified, so none was opened.

## B: original-vintage management guidance

**Access test, at 2026-11-26 15:54 UTC, with the honest User-Agent and no contact field:**
- `data.sec.gov/submissions/CIK0001467373.json` returned 200. The older page `-submissions-001.json` also returned 200 (sha `c742b18d…`).
- Accenture has exactly **12** results 8-Ks (item 2.02) filed 2019–2021.
- The JSON `acceptanceDateTime` is UTC: `2020-03-19T10:48:16Z` = 06:48:16 EDT = 16:18:16 IST, which matches the directive's index-page time.
- All 12 were accepted after 15:30 IST (16:18–17:24 IST).

**Refusal:** the first `www.sec.gov/Archives` filing-index request returned **403** (the 2020-03-19 index), and per conduct all SEC requests stopped there. SEC's access policy asks automated clients to declare a contact in the User-Agent. Doing that means sending the owner's email to SEC, which needs explicit owner approval. Cognizant, Wipro 6-K and the Infosys 20-F were not requested.

**Wipro through the exchange (same press release as its 6-K, exchange-disseminated):**
- **Fetch:** the 12 results-day "Press Release" announcements of 2019–2021 were fetched, 12 of 12, through attachment URLs taken from the held announcement records (ADR-FC-01 (c) conduct).
- **Dissemination:** 15:37–16:36 IST, all after the 15:30 close.

**Pairs** (guidance in release k for the next quarter, first actual in release k+1; IT Services, USD million):

| Guidance release | Range | First actual | Deviation from midpoint | Status |
|---|---|---|---|---|
| 18 Jan 2019 | 2,047–2,088 | 2,075.5 | +0.39% | comparable |
| 16 Apr 2019 | 2,046–2,087 | 2,038.8 | −1.34% | comparable |
| 17 Jul 2019 | 2,039–2,080 | 2,048.9 | −0.51% | comparable |
| 15 Oct 2019 | 2,065–2,106 | 2,094.8 | +0.45% | comparable |
| 14 Jan 2020 | 2,095–2,137 | 2,073.7 | −2.00% | comparable |
| 15 Apr 2020 | — | 1,921.6 | unknown | WITHHELD (stated) |
| 14 Jul 2020 | — | 1,992.4 | unknown | NOT_STATED (no outlook in the release) |
| 13 Oct 2020 | 2,022–2,062 | 2,071.0 | **+1.42%** | comparable (= owner fixture) |
| 13 Jan 2021 | 2,102–2,143 | 2,152.4 | +1.41% | comparable |
| 15 Apr 2021 | 2,195–2,238 | 2,414.5 | — | NOT_COMPARABLE: the guidance "does not include revenue from … Capco and Ampion" |
| 15 Jul 2021 | 2,535–2,583 | 2,580.0 | +0.82% | comparable |

**Correction (26 Nov, after the owner's closeout review).** The first extractor took the quarterly figure in annual (Q4) releases by numerical proximity to the earlier guidance midpoint (±25%). That rule could reject a genuinely large deviation because it was large, so it has been removed.

The period now comes only from the document's explicit labels:
- an actual is read only inside a "Results for the Quarter ended <date>" section (Year sections are ignored);
- a guidance pair needs "Outlook for the Quarter ending <date>" to equal that quarter-end date.

The results are unchanged: 8 of 11 comparable, with the same deviations. The proximity rule had picked the labelled quarterly value in all three April releases. A test shows that an unusually large quarter is still taken (`test_period_comes_from_explicit_labels_not_number_size`; `test_sec_guidance_rules.py` 10 of 10).

**Status split:**

| Measure | Result |
|---|---|
| Documents retrieved | 12 of 12 |
| Economically comparable pairs | 8 of 11 |
| Pairs independently verified against a fixture | 1 of 8 |

**Coverage gate:** 8 of 11 comparable (**73%**, below the 80% gate). The shortfall is genuine absence (2 COVID quarters) and scope (1), not extraction quality, so there is no repair round.

**Verification:** 1 of 8 values was verified against an independent fixture. The other 7 come from the evidence spans and have not been independently adjudicated. The currency-restated vintages are in the releases' own "Guidance restated based on actual currency realized" table, which was not yet extracted.

**Power:** a single issuer's own guidance, 0.4% of benchmark rows and about 31 quarterly events 2019–26, is **UNDERPOWERED** for any benchmark claim.

## C: exposure transmission

**Coverage:**
- IT exporters in the issued liquid-250: median 14 names per origin (9–16), 22 identities, 5.6% of rows.
- The held announcement metadata shows quarterly results and press-release attachments for INFY, WIPRO, TCS, HCLTECH and TECHM. The attachments themselves (exposure tables) were not fetched.

**Shock sources:** the Accenture and Cognizant exhibits are on the refused host, so **BLOCKED_SOURCE**.

**Planning power** (from exposed-history dispersion only; no candidate signal evaluated; `c_power_planning.json`):
- The IT-sector-minus-market H20 return has an SD of 6.0 pp across 407 origins.
- 80% MDE for a sector-level shock: **2.7 pp** at 31 independent clusters, 1.9 pp at 62 with ACN + CTSH. This is optimistic, because the 20-session overlap is ignored.
- An exposure-weighted within-IT ordering (n ≈ 14) needs IC ≈ **0.12** for 80% power over 31 events.
- **UNDERPOWERED** for both readings before any outcome test.

## D: FADA

- `fada.in/robots.txt` returns 200; it holds content signals only.
- `press-release-list.php` returns 200 but only a 3.6 KB page shell with no document links. The list is loaded by script, and no data endpoint was sought (no hidden-endpoint search).
- No lawful inventory and no matched domestic wholesale series exist, so **PARKED** per the directive.


## B follow-up: declared-contact SEC access (26 Nov 2026, 22:05–22:20 IST)

**Authority.** The owner supplied a dedicated contact address for SEC's fair-access User-Agent. It is passed only through the `SEC_UA_CONTACT` environment variable at run time, so it is not in any repository file or manifest.

**Access.**
- **One retry:** the same filing index that refused before (Accenture, 2020-03-19) returned **200**.
- **Clock confirmed:** the index page states "Accepted 2020-03-19 06:48:16" ET = 16:18:16 IST, matching the submissions JSON's UTC field.
- **Bounded sample** (pre-declared, serial, ≥ 3.6 s apart, 15 GiB disk floor enforced; the store is now 29 MB):
  - Accenture: 12 results 8-Ks;
  - Cognizant: 13 candidates, i.e. 12 scheduled releases plus the 9 Apr 2020 interim update that withdrew guidance;
  - Infosys: the FY2019 20-F.
- **No refusals.**

**Extraction** (`tools/personal/sec_guidance_extract.py`). Periods come only from explicit labels:
- **Accenture:** "expects revenues for the <n> quarter of fiscal <yyyy>". Actuals are taken unrounded from the income statement, in thousands, under its "Three Months Ended <date>" header, cross-checked against the headline quarter word.
- **Cognizant:** the income-statement header and value in millions. When a guidance label omits the year, the year is the next such quarter after the release's own reported quarter.
- **Metrics are kept apart:** USD ranges versus constant-currency growth ranges. Cognizant's footnoted "translating to … ($X–$Y billion)" range is kept as a second, distinct meaning.
- **Tests:** `test_sec_guidance_rules.py` 12 of 12.

| Source | Scheduled pairs | Comparable | Share | Notes |
|---|---|---|---|---|
| Accenture (USD) | 11 | **11** | **100%** | Deviations +0.33% to +5.95%. Fixtures reproduced with unrounded actuals: Nov 2019 +2.80% (fixture +2.81%, rounded), Feb 2020 +1.29% (+1.27%), May 2020 +0.38% (+0.46%) |
| Cognizant | 11 | 8 | 73% | 5 constant-currency (pp, −1.2 to +2.6) and 3 USD (2021: +0.62% to +3.27%). 3 not stated: the 2020 quarters had full-year guidance only. Fixture Q2 2019: translated USD +0.27% (fixture +0.24%, rounded actual), CC +0.3 pp |
| Wipro (exchange) | 11 | 8 | 73% | See above |

**Gate.** Accenture passes the 80% proceed-to-expanded-census gate. Cognizant and Wipro do not, because of genuine absence and a change of metric, not extraction quality.

**Infosys FY2019 20-F** (accepted 2019-06-19 12:38:08 ET = 22:08:08 IST) confirms the regional mix: 60.5% North America, 24.1% Europe, 12.9% rest of world, 2.5% India. It also gives financial services and insurance as 32.0% of revenue. These are annual marginals, not a joint table, and are not multiplied together.

**Status change.**
- **B:** SEC access is now **SOURCE_FEASIBLE** with a declared contact. One source, Accenture, passes the coverage gate.
- **C:** stays **UNDERPOWERED** on the planning numbers. Detecting a sector-level shock needs a 2.7 pp 20-session effect at 31 Accenture releases, about 1.9 pp with Cognizant; detecting an exposure-weighted ordering within IT needs IC ≈ 0.12.

So the sources now work, but the transmission mechanism still lacks enough independent events. **No candidate is READY_FOR_NEW_PROTOCOL.** A protocol would need a materially larger independent event base, such as several external sources with distinct release dates, before power is plausible.

## Unchanged and open

**Preserved conclusions:**
- FUND fixed overlays FUTILE; the JOINT shuffled-label control failure stays qualified.
- RANK_OBJ NOT_SUPPORTED, not FUTILE.
- FLOW stopped at an MDE of 3.4 vs 2.0 pp.

**Rank IC and point MAE.** The rank-copula bounds are conditional on their stated assumptions. They are not universal limits: two forecasts with the same ranks can have different point MAE.

**Owner decisions:**
1. ~~A declared-contact User-Agent for SEC Archives~~: supplied and used, see the B follow-up.
2. Re-fetching the 181 omitted standalone issuer-periods.
3. Any corrected FUND study (A1/A2), only after full source QA.
4. Commit and push.
5. The encrypted off-device backup (destination and passphrase).
