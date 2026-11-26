# Research reset, work packages 0–3 · 26 Nov 2026 (evening)

The owner supplied a "research reset" blueprint. Its claim: A1 has never seen a broad point-in-time fundamental panel (valuation, quality, investment, payout). It also proposed new sources: the PhdSatyam annual-report panel, CMIE Prowess via VIT Chennai, historical brokerage estimates and index-membership history. This note records what was checked, what was built and the one scored study.

**Grade:** EXPLORATORY_HISTORICAL. All 407 benchmark origins are exposed (`holdout_exposure.json`, `exposure_update_20261126`).

**Unchanged:** DIST_RISK_v1, RANGE_IV_v1, STACK_FWD_v1/v2, REV_FWD_v1, their journals, the scheduler and the product.

## WP0: crosswalk (is the idea new?)

- **What A1 consumes.** `agg_all_signals_a1.py` takes 53 features. The earnings family (`earnings.py`) is growth, acceleration, margin, loss and an own-history proxy. It has no valuation, balance-sheet, cash-flow, accrual, investment or payout characteristic.
- **Ledger search.** I searched `docs/forecasting/**` and `tools/personal/**` for book-to-market, accruals, earnings yield, asset growth, cash-flow yield, ROE/ROA/ROIC, profitability, quality factor, Piotroski and valuation. No study has tested a value, quality, investment or payout characteristic.
  - The only "accrual" hits are scheduling language, not the factor.
  - Index rebalancing appears once, in the 25 Nov candidate screen, as **MISSING DATA**.
- **Verdict.** The fundamental family is genuinely untested. The blueprint's code reading is correct.

## WP1 source decision: the filings we already hold, not a third-party panel

The cheapest point-in-time source was already on disk.

- **What it is.** The exchange XBRL results collected for the earnings pilot (`research/nse-results-docs`, 15,020 XBRL documents, 539 symbols). Each document carries its exchange dissemination stamp.
- **What the filings contain:**
  - **Profit and loss:** every filing from 2018.
  - **Cash-flow statement:** half-year (Sep) and annual (Mar) filings from H1 FY2021 (Sep 2020).
    - The older `in-bse-fin` taxonomy tags it in the main quarter column; that convention is flagged.
    - Checked on INFY FY21: operating cash flow 23,224 cr, profit to owners 19,351 cr.
  - **Full balance sheet:** half-year and annual filings from H1 FY2023 (Sep 2022).
    - Before that, annual filings give paid-up capital and "reserves excluding revaluation reserves".
  - **Shares:** paid-up value ÷ face value, in every filing.
- **Why these and not PhdSatyam.** Every figure is the filer's own as-published number, with its first public time. There is no later fill, restatement or repair. That removes the hindsight problem the blueprint raised about the PhdSatyam panel.

**Tool:** `tools/personal/fund_pit_a1.py`, parser `FUND_XBRL_V1`. Stages: facts → qa → features → feasibility → protocol → run.

**Tests:** `backend/tests/test_fund_pit_a1.py`, 7 tests, synthetic fixtures. They cover:
- undefined-context handling;
- the cash-flow column convention, the reserves rule and the zero rule;
- trailing-twelve-month arithmetic and basis consistency;
- future-document invisibility and staleness;
- the market-cap unit guard;
- the financial-sector exclusions.

### Field-level QA (outcome-free)

| Gate | Result |
|---|---|
| Q1: implied shares vs exchange issue size (MCAP files, 2024-02+, 5,383 filings) | 95.8% within 2%, 98.0% within 10%, 0.46% off by ≥ 10⁴ |
| Q2: assets = equity + liabilities (4,425 balance sheets) | 100% within 0.5% |
| Q3: dissemination time present | 100% |
| Q5: book ÷ paid-up outside [0.01, 10⁴] | 1.6% |

**Independent-extraction cross-check.** I compared our extraction with PhdSatyam's `fin_core_wide.csv.gz` (sha 800538a6…, CC BY 4.0, used only as an independent extraction). Agreement within 1% on rows that PhdSatyam marks clean:

| Field | Agreement |
|---|---|
| Total assets | 97.2% |
| Operating cash flow | 93.8% |
| Owners' equity (balance sheet) | 94.2% |
| Dividends paid | 91.3% |
| Net profit | 91.0% |

**Fixed stratified sample, 60 issuer-years** (FY2019–26 × financial/non-financial, seed 20261126; 314 cells). Agreement within 1%:

| Field | Agreement |
|---|---|
| Assets | 97% |
| Operating cash flow | 96% |
| Dividends | 91% |
| Net profit | 89% |

- **Who is wrong in the disagreements.** Most of the large ones sit on PhdSatyam's side: rows filled from the next report (fills), zeros, and ×1000 unit errors (e.g. ICICIBANK FY25 54.4 vs 54,418 cr). Our zero-valued annual totals (0.3%) are now treated as missing.
- **Book from reserves (2018–22) was weak at first:** only 67% agreement, because some filers leave reserves blank. The fixed rule now uses reserves only when they exceed 5% of paid-up capital, which gives 87% agreement.
- **Conclusion on PhdSatyam:** it is a useful discovery index. Its own flags (fills, replacements, unit inference) confirm the blueprint's warning, and it would add hindsight if ingested.

### Coverage and the survivorship trap

Share of issued liquid-250 rows covered:

| Feature | Coverage |
|---|---|
| Earnings yield | 45% (2019) → 84–88% (2024–26) |
| Book-to-market | 45% → 90% |
| Cash-flow yield | 2021+ |
| Accruals and capex intensity | late 2022+ |
| Asset growth | late 2023+ |

**Availability tracks survival.**
- **Coverage by later survival:** 69–98% for identities still in today's Nifty 500, against 0–5% for names that later left. This is because the results documents were collected for the current-universe symbol list.
- **Consequence for the design:** a model that can see missingness would learn "missing means later delisted". So the joint model is linear on within-origin ranks with missing set to 0 and no indicator. The overlay keeps uncovered rows at their incumbent rank.
- **Diagnostic:** an availability-only tilt is reported to show the size of the trap.

## WP2: historical brokerage estimates (source check only)

I fetched the two cited public PDFs once each, under the honest User-Agent.

- **Motilal Oswal INFY results update ("14 January 2026"):**
  - The PDF CreationDate is 16 Jan 2026 11:12 IST, two days after the cover date. This confirms that a document date is not a dissemination time.
  - Adj. EPS FY26/27/28E is 70.9 / 76.2 / 84.6. The blueprint said 76.3; 76.2 is what the document prints.
- **"Morning India" (2 Apr 2026, CreationDate 08:39 IST):**
  - Its valuation table has **360 companies**, each with rating, price, target and three years of EPS, P/E, P/B and ROE.
  - INFY FY27E is 78.1, confirmed.
  - So one broker's estimates rose 76.2 → 78.1 between January and April.
- **Why it matters.** This is a daily cross-sectional single-broker estimate snapshot, a stronger candidate than per-company reports.
- **Why it is not collected.** The archive URLs carry a page-count suffix, so they cannot be enumerated; a history means crawling DSIJ's listing pages, a third-party bulk collection whose terms have not been checked.
- **Status at first:** BLOCKED on an owner decision (rights and terms for bulk collection from DSIJ, and Motilal Oswal's report disclaimer). Nothing beyond the two PDFs was fetched.
- REV_FWD_v1 is unaffected. Backfilled data would never enter its sealed cohort.

**Owner decision, 26 Nov 2026 (later):** "continue and complete this is completely for personal use". This authorises personal-use collection from public pages under the same conduct as ADR-FC-01 (c):
- honest User-Agent, ≥ 3.5 s between requests;
- robots.txt respected;
- no login, CAPTCHA or subscriber bypass;
- nothing redistributed.

**Discovery result: BLOCKED_BY_SOURCE (no public archive).**
- DSIJ's robots.txt allows general access (`Allow: /`) and reserves only AI training.
- The public market-reports page lists only a handful of recent files, and its newest Morning India notes are dated 24–26 Aug 2026, so it is not even current.
- The page's own "View All" control is an ASP.NET postback. Submitting it once redirected to the homepage, and the page offers login and registration. The archive appears to be for subscribers only.
- The underlying S3 bucket was **not** enumerated, and URLs were **not** guessed. The file names carry an unguessable page-count suffix, and probing would sidestep the site's interface.
- Motilal Oswal's public research page is fed by `/spreadsheets/research-report.json`. It holds 52 recent retail reports, the newest dated December 2025, and no daily valuation tables.
- **Conclusion:** a point-in-time history of broker estimates cannot be rebuilt from public sources. The remaining routes are:
  - a licensed point-in-time estimate product, the analyst-revisions decision of 25 Nov;
  - CMIE Prowess, if VIT's licence covers estimates;
  - forward capture, which REV_FWD_v1 already does with Yahoo consensus.

## WP3: index membership (source check only)

`aditya-jha/nse-historical-membership`: MIT code, **CC0 data**, 41 indices, pushed 26 Nov 2026.

- **What it covers:** broad-index membership is reliable from April 2018. F&O membership runs to 28 Oct 2026.
- **Dates:** the press-release URLs (`ind_prs<DDMMYYYY>`) give announcement dates. Effective dates come from the parsed PDFs.
- **What it makes possible:** a FLOW_EVENT_A1 pilot on Nifty index inclusions and exclusions, comparing announcement-to-effective drift against matched non-events. Before that, the circulars would need verifying and the March 2020 postponement handling checking.
- **Status at first:** not started. The blueprint asks for one scored round first.

### FLOW_EVENT_A1: STOPPED at the outcome-blind power gate

**Tool and archive.** `tools/personal/flow_event_a1.py`. The archive is kept at `research/index-membership/` (tarball sha `ed33d182…`, with a manifest). Only data files are read; none of the repository's code is run.

**Event definition:**
- **Indices and weights:** pending inclusion (+) or exclusion (−) in Nifty 50, Next 50, Midcap 150 or Smallcap 250, tier weights 4 / 2 / 1 / 0.5.
- **Known from:** the first session after the press-release date. The releases come out after market hours.
- **Pending while:** the index funds' trade, at the last session before the effective date, is after the origin.
- **Supersession:** the latest known release replaces earlier ones, which covers the March 2020 postponement (18 Feb release superseded on 16 Mar).
- **Checked against a known case:** BEL and TRENT released 23 Aug 2024, effective 30 Sep 2024. Other release dates come from the file names and were not checked individually.

**Primary design, fixed before any outcome:**
- **Abnormal return:** each event's signed abnormal v2 return at its first pending origin, measured against the 5 nearest same-origin non-events in traded-value rank and 63-day momentum rank.
- **Statistic:** the mean over announcement clusters, with a cluster bootstrap.
- **Secondary:** the benchmark overlay IC.

**Feasibility, with labels read only for random pseudo-events:**

| Quantity | Value |
|---|---|
| Event-row counts | 2,368 events; 1,348 pending issued rows (1.4% of rows); 305 first-pending rows (166 inclusions, 139 exclusions) |
| Announcement clusters | 29 |
| Active origins | 100 |
| Placebo SD of the cluster-mean abnormal return | 1.38 pp |
| 80% MDE (minimum detectable effect) | **3.4 pp**, against the 2.0 pp gate |

**Decision:** STOP: UNDERPOWERED. No outcome test was run, and the gate was not loosened.

**Implications:**
- With semi-annual reviews, the 2019–26 window holds too few independent announcements to resolve plausible inclusion effects of 1–3 pp.
- Event rows are 1.4% of benchmark rows, so even a real effect would barely move the rank IC.
- **Reopen condition:** longer history from 2014 (needs the pre-2018 releases verified) or a pooled multi-market design. A sixth contract for this is not justified.

**Tests:** `backend/tests/test_flow_event_rank_obj_a1.py`. They cover release-after-hours timing, pending until the index trade, supersession and tier netting.

## CMIE Prowess via VIT Chennai

The library pages list Prowess. Individual student access, permitted export volumes and vintage (point-in-time) history are unverified. These are the owner's to check with the library. No credentials were used or requested.

## FUND_PIT_A1 (scored study): FUTILE

### Features

Eight signed characteristics, all fixed before any outcome. "Trailing" means trailing-twelve-month (TTM) values.

| Family | Features |
|---|---|
| VALUE | earnings yield, book-to-market, cash-flow yield |
| QUALITY | ROE, −accruals |
| INVESTMENT | −capex intensity, −asset growth |
| PAYOUT | dividend yield |

**Definitions:**
- **Market cap:** shares at the period end × raw close at the period end × exchange-adjusted price ratio to the origin.
- **Trailing sums:** year-to-date + previous annual − year-ago year-to-date, all on the same basis and all known at the origin.
- **Financials:** banks, NBFCs and insurers get no industrial cash-flow, accrual or investment features.

**Comparator:** the registered incumbent STACK (A1 saved predictions), on identical rows.

**Window:** 387 origins, 2019-05-27 to 2026-10-19. The window starts at the first origin with ≥ 60% row coverage.

**Feasibility, outcome-blind:**
- QA gates passed.
- FUND_ALL covers 83% of window rows.
- Median within-origin rank correlation with STACK is −0.10 (new information).
- Placebo 80% MDE is 0.0015.

**Pre-freeze review:** independent `tr-quant-auditor`, PASS_WITH_RESIDUALS, no look-ahead. Its three mandatory fixes were applied before freezing:
- JOINT is scored only on fitted origins.
- The availability diagnostic has no noise.
- Controls run through the JOINT ridge.

The should-fixes were applied too: all external inputs are hashed, a covered-only gain is reported, odd year-to-date lengths are refused, and 3 tests were added (10 in total).

**Freeze:** protocol `d2289eac…`, script `a9d49a63…`. One run, results.json `f4a96526…`.

### Results

Paired gain in within-origin Spearman IC over STACK. Inference: ADR-FC-02 conservative p, 26-origin block bootstrap. STACK's own IC on the window is 0.0515 [0.024, 0.078].

| Candidate | Gain | 95% CI | One-sided upper | Positive origins | Decision |
|---|---|---|---|---|---|
| FUND_ALL (fixed equal-weight overlay, weight 0.20) | −0.00004 | [−0.0049, +0.0055] | 0.0048 | 45% | **FUTILE** |
| JOINT_RANK (walk-forward ridge, rank target, 351 origins) | −0.0050 | [−0.0137, +0.0034] | 0.0023 | 46% | **FUTILE** |
| VALUE | +0.0007 | [−0.0044, +0.0070] | 0.0061 | 47% | FUTILE |
| QUALITY | −0.0018 | [−0.0043, +0.0002] | −0.0002 | 43% | FUTILE |
| INVESTMENT | +0.0008 | [−0.0014, +0.0035] | 0.0030 | 31% | FUTILE |
| PAYOUT | +0.0016 | [−0.0016, +0.0047] | 0.0042 | 39% | FUTILE |

**Covered rows only (survivorship-conditioned):** FUND_ALL −0.0018 [−0.0080, +0.0055].

**Univariate signed IC on covered rows (descriptive):**

| Feature | IC | 95% CI |
|---|---|---|
| Earnings yield | −0.002 | — |
| Book-to-market | +0.008 | — |
| Cash-flow yield | +0.013 | — |
| ROE | −0.020 | [−0.040, −0.005] |
| −accruals | +0.021 | [−0.006, +0.042] |
| −capex intensity | +0.016 | — |
| −asset growth | −0.001 | — |
| Dividend yield | +0.015 | — |

ROE is the only interval clear of zero, and its sign is opposite to the quality prior. No per-year pattern is stable.

### Controls

| Control | Result | Pass? |
|---|---|---|
| Shuffled label, overlay | +0.00001 | pass |
| Placebo (permuted among covered rows) | −0.0004 | pass |
| Planted IC 0.15, overlay | +0.022 [0.021, 0.024] | pass |
| Planted IC 0.15, JOINT | +0.093 [0.081, 0.111] | pass |
| Shuffled label, JOINT (refit on permuted labels) | **−0.0032** [−0.0059, +0.0007] | **fails** the frozen \|mean\| < 0.003 rule by 0.0002 |

**On the failed JOINT control:**
- The CI covers 0.
- The sign is negative. That is the cost of a ridge fitting noise features, not leakage, which would push it positive.
- It implies JOINT's −0.005 is mostly that same fitting cost.
- It does not change the decision.

**Availability-only diagnostic:** +0.0023 [0.0003, 0.0047]. The survivorship channel exists, is small, and sits below the 0.005 qualification line. Both designs exclude it.

### What this does and does not show

**It shows:** on these 387 exposed origins, point-in-time value, quality, investment and payout characteristics from the filers' own as-published XBRL add no ranking information to STACK. Every upper bound is below the 0.010 useful margin, and the fitted combination does no better than the fixed one.

**Point MAE was not tested.** With IC increments near zero, no point gain is possible under the 25 Nov rank-copula bound.

**It does not show** that fundamentals are useless in general. Untested:
- the 2012–2018 history before the balance sheet was in XBRL;
- names absent from the document collection, the later-delisted ones (survivorship);
- horizons other than H20;
- expectations (surprise versus estimates), which remain the untested mechanism (WP2).

**Reopen condition:** materially different information, such as analyst expectations or a survivorship-free document set, not another reweighting of these factors.

### Reproduce

`backend/.venv312/bin/python tools/personal/fund_pit_a1.py facts|qa|features|feasibility`. `protocol` and `run` refuse to repeat. All runtimes are seconds to minutes, local files only.

| Artifact under `research/fund-pit-a1/` | sha256 |
|---|---|
| facts | `e037ee61…` |
| features | `bef4d625…` |
| qa | `425dcf1c…` |
| feasibility | `b9b43f88…` |
| results | `f4a96526…` |

## WP4: RANK_OBJ_A1 (objective-aligned refit of STACK): NOT_SUPPORTED, not futile

**Crosswalk.** Rank targets were used before, but only in the neural sequence learners (ENS_RANK_E1) and the long-history hindcast models. A1's design was never refitted with a rank objective. WP4 therefore changes only the objective; the information is unchanged, so this is not an architecture sweep.

**Tool:** `tools/personal/rank_obj_a1.py`.

**What stays identical to A1:**
- the A1 design matrix (`agg_all_signals_a1.design`);
- the walk-forward blocks: refit every 13 exposed origins, train only on origins at least 22 sessions back, last-25% validation;
- the ridge penalty scale and alpha grid;
- the GBT hyper-parameters.

**What changes:**
- **Target:** the within-origin centred rank of the label.
- **Weighting:** every origin weighs the same.
- **Ridge:** a weighted ridge, with alpha chosen by weighted validation MSE on the rank target.
- **GBT:** squared loss on the rank target, with date-balanced weights.
- **Combination:** RANK_STACK is the mean of the two models' within-origin ranks.

**Machinery gate.** The same loop run with A1's own objective reproduces the saved ALL_RIDGE exactly: maximum difference 0.0 over 95,927 rows.

**Freeze:** protocol `046d854b…`, script `8888b50e…`. One run, results.json `6859707a…`.

**Results.** Inference: 407 exposed origins, conservative p, 26-origin block bootstrap. The first five rows are mean rank ICs; the last two are paired IC gains.

| | IC | 95% CI |
|---|---|---|
| STACK (incumbent) | 0.0518 | [0.027, 0.082] |
| **RANK_STACK** | **0.0615** | [0.033, 0.091] |
| ALL_RIDGE → RANK_RIDGE | 0.0460 → 0.0523 | gain +0.0063 [−0.019, +0.026] |
| ALL_GBT → RANK_GBT | 0.0438 → 0.0528 | gain +0.0090 [−0.007, +0.025] |
| **Paired gain RANK_STACK − STACK** | **+0.0097** | **[−0.0115, +0.0244]** |
| Gain significance and consistency | | conservative p 0.18; one-sided 95% upper bound 0.022; positive origins 55.3%; positive years 6 of 8 (2020 and 2023 negative) |

- **Decision (v11): NOT_SUPPORTED.**
  - The mean sits just under +0.010 and p is far above 0.025.
  - It is **not FUTILE**: the upper bound of 0.022 leaves room for a useful gain.
  - This is the only candidate in the 26 Nov round whose interval reaches the useful margin.
- **Both members improve,** the ridge and the GBT, so the gain is not one model.
- **RANK_STACK is a different ordering:** its median rank correlation with STACK is 0.73.
- **The top 20 get worse:** top-20 excess return is 0.53 pp against STACK's 0.69 pp, a difference of −0.15 pp [−0.84, +0.33]. The rank objective raises the average ordering, not the extreme picks.

**Reading.** Aligning the training objective with the rank-IC evaluation is the most plausible improvement found on the existing information. But 407 exposed origins cannot establish it: the CI half-width is about 0.018 against a 0.010 margin. About 54 earlier looks at these dates also argue against reading +0.0097 at face value.

**What would settle it** is prospective evidence, and even that is slow. A forward record of RANK_STACK next to STACK_FWD_v1 would need several years of weekly origins to resolve a 0.010 difference. Using the 407-origin interval as a guide, 156 counted origins give a half-width of about 0.03.

**Status:** an owner decision, not a registration. Neither the production ranking nor any contract changed.

**Tests:** `backend/tests/test_flow_event_rank_obj_a1.py` covers the rank target and the weighted ridge.

## Summary of the reset (26 Nov 2026)

| Work package | Outcome |
|---|---|
| WP0 crosswalk | Fundamentals untested before: confirmed |
| WP1 FUND_PIT_A1 | **FUTILE** (all upper bounds < 0.010) |
| WP2 broker estimates | **BLOCKED_BY_SOURCE** (no public point-in-time archive; subscriber archive not bypassed) |
| WP3 FLOW_EVENT_A1 | **STOP: UNDERPOWERED** at feasibility (MDE 3.4 pp) |
| WP4 RANK_OBJ_A1 | **NOT_SUPPORTED, not futile** (+0.0097 [−0.012, +0.024]) |

The point target (0.10 pp MAE) is untouched by all of these. No new IC increment is large enough to move it.
