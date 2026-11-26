# Next information source: mutual-fund demand, then net share issuance · 25 November 2026

## Owner-facing verdict

**Part A, C1 (finished; no further C1 work).** Upper bounds against the 0.10 pp margin:

| Label assumption | Primary | Persistence | Reading |
|---|---|---|---|
| Recorded labels | 0.0583 (scored 0.05808) | 0.0690 (scored 0.06871) | Below the margin |
| Documentary + verified provider-supported | 0.0796 | 0.0915 | Below the margin |
| No proxy label trusted | 0.1207 | 0.1364 | **Unresolved under these label assumptions** |

Re-auditing the provider corroboration: of the 6,309 credited rows, **6,302** match on dates and identity with no shared adjustment, **1** has mismatched dates (HDFCLIFE: equal closes made v1 = v2 by coincidence), and **6** cannot be verified (a store ticker shared by two identities). The full correction is at the top of `POINT_COMBO_C1_20261125.md`.

**Part B: no new source justifies an experiment today.**
- **Mutual-fund demand from AMC/AMFI monthly portfolios is BLOCKED.**
  - Historical first availability cannot be verified, and post-posting replacements are documented but unrecoverable.
  - Breadth, all-house change and flow pressure cannot be built under present access: one of the three largest fund houses refuses automated access, four use script-only portals, and flows are not disclosed.
  - The one constructible measure (a single fund house's active share change) reaches about 62% of the roster and overlaps the quarterly MF change already tested as null.
- **The alternative, net share issuance from the exchange's daily issue-size field, passes provenance, reach and mechanism. It is blocked by history depth.**
  - The field starts 1 Feb 2024, so a detectable increment is 0.012–0.018 IC. Held families have added at most about 0.004 to STACK; that is context, not a ceiling on an untested signal (wording corrected 25 Nov 2026; superseded by `ISSUANCE_DECISION_20261125.md`).
- **The smallest evidence that would change these decisions** is in section 4.

**Labels used below:**
- **[OBS]**: an observation on actual files, with path and hash;
- **[ASSUMP]**: an assumption;
- **[PROPOSED]**: a test proposed, not run.

No forward return, label or live outcome was read for part B. Every number below is outcome-blind.

## 0. Files and versions used

**Receipts and code read** (the latest dated addenda take precedence over the CLAUDE.md summaries):
- `POINT_COMBO_C1_20261125.md`, with its current verdict, addendum and certification scripts;
- `BENCHMARK_VERIFICATION_20261125.md` (freeze `2414b82a…`);
- `CORPORATE_ACTION_RECONCILIATION_20261125.md`;
- `AGG_ALL_SIGNALS_A1_20261125.md` (results `3b56f599…`);
- `DATA_GAPS_AND_SOURCES_20261125.md`;
- `SHP_A1_AND_RANGE_IV_SHADOW_20261125.md` (results `e2d43a1e…`, protocol `2157aae7…`);
- `OPT_A1_20261125.md` (results `54bee0d9…`, protocol `93d9c97a…`);
- `ENS_RANK_E1_20261125.md` (results `47e9a0d8…`);
- `CANDIDATE_SCREEN_20261125.md`;
- `ANALYST_REVISIONS_ACCESS_DECISION_20261125.md`;
- `ORDER_AWARDS_FEASIBILITY_20261125.md`;
- the earnings v11/v15 preregistrations, the source of the +0.010 IC margin.

**Continuation brief:** `TrendRadar_Sol_Continuation.md` is **not present** (checkout, `~/Downloads`, `~/Downloads/TrendRadar_Research_Context/` and Spotlight were searched). The research context folder contains the 22–24 Nov dossiers. Later local receipts supersede their "next task" suggestions.

**Registry:** `docs/forecasting/experiment-registry.json` is the 18 Nov hindcast trial ledger and holds no 25 Nov study. The dated receipts listed above are the study registry used for the map.

## 1. Evidence map (from the dated receipts)

**Common frame unless noted:**
- **Benchmark:** TR_LIQ250_BENCHMARK_V2. Target: v2 price return from the next regular open to the 20th regular close.
- **Cutoff:** 15:30 IST on the origin.
- **Origins:** 407 exposed (2019-01 to 2026-10), all already inspected.
- **Margin:** point MAE 0.10 pp against the matured median (8.236 pp).

| Endpoint | Family (receipt) | Universe / coverage | Comparator | Incremental result | Overlap | Status and reason |
|---|---|---|---|---|---|---|
| Point MAE | Matured median vs zero (BENCHMARK_VERIFICATION) | 95,893 scored | Zero | +0.004 [−0.027, +0.041] | n/a | Equivalent: the baseline is flat |
| Point MAE | As-filed earnings, v18b replay (ACCURACY_AUDIT) | 94–97% usable per quarter | Same model without earnings | +0.055% relative | Earnings are also in A1 | FUTILE |
| Point MAE | 4-arm objective × weighting (BASELINE_RECON) | 407 origins | Median | +0.03 to +0.05 pp, every upper bound < 0.10 | n/a | STOPPED |
| Point MAE | Ensemble-rank tilt (23 Nov) | v18b rows | Median | +0.0027 [−0.005, +0.011] | Same ranks as A1 | CLOSED |
| Point MAE | A1 STACK, 53 features (AGG_ALL_SIGNALS_A1) | 95,893 | Median | MAE 8.355 vs 8.236 (**worse**) | All held families | Not reached with this design (not a general limit; wording corrected 25 Nov 2026) |
| Point MAE | Insider, pledge and order events (CANDIDATE_SCREEN, ORDER_AWARDS) | Store issuers only: 10,401 issued rows have no feed | Median | Bounds 0.087 pp and 0.0007 pp | Sparse (1–4% of rows) | Stopped by the bound |
| Point MAE | POINT_COMBO_C1 (this date) | 95,927 issued | Median | Class bound 0.058 pp on recorded labels; 0.121 with no proxy label trusted | Uses A1 members | Closed / unresolved under worst-case labels; no further work |
| Point MAE | Analyst revisions (ACCESS_DECISION) | Not held | Median | Would need incremental correlation ~0.14 | n/a | Rejected for point MAE |
| Ranking IC | A1 STACK (AGG_ALL_SIGNALS_A1) | 407 origins | Momentum 0.031; price-only 0.034 | IC 0.052 [0.028, 0.082], Holm 0.012; increment over price +0.018 **not established** | n/a | The only ranking claim |
| Ranking IC | ENS_RANK_E1 (TCN and GRU) | 407 | STACK | +0.004, n.s. | Member correlation 0.15–0.24 | Closed |
| Ranking IC | OPT_A1 options/corporate features | F&O names (~200 of 250) | STACK | +0.0001 [−0.005, +0.006]; F&O rows +0.003 [−0.003, +0.011] | Options IV vs EWMA | No IC gain |
| Ranking IC | SHP_A1 quarterly ownership (FPI, MF, DII, promoter) | MF 96%, FPI/DII 80% | STACK_OPT | −0.003 [−0.015, +0.003]; univariate ΔMF +0.002 | Overlaps monthly MF (section 2) | Tested, null |
| Ranking IC | v8 announcements; v11/v15 earnings | All / PIT250 | v1 / price twin | +0.003; −0.0012 / −0.0020 | n/a | NOT_SUPPORTED / FUTILE |
| Top-20 net (secondary) | OPT_A1 option-informed book | F&O | STACK | +0.23 pp [+0.07, +0.40], p 0.013, secondary | n/a | Not a primary claim |
| Probability of gain | A1 classifiers | 407 | Base rate | No skill | n/a | Closed |
| Range pinball | DIST_RISK_v1 (v13; live contract) | All eligible | Own-history range | +1.5% (v13 INCONCLUSIVE) | n/a | **Prospective; sealed**; decision not before 14 Jun 2027 |
| Range pinball | RANGE_FACTORIAL_R1 | 79,753 rows | Pooled fixed | EWMA × pooled +1.14% [+0.33, +1.94]; not beyond the 0.5% margin | n/a | Favours the DIST_RISK design |
| Range pinball | OPT_A1 implied-volatility range (**historical**) | F&O rows (66,535) | EWMA range | **+1.08% [+0.69, +1.49]**, conservative p 0.034, Holm 0.067: narrowly not cleared | Same scale family as DIST_RISK | Exploratory. Confirmation only through the **separate** prospective RANGE_IV_v1 shadow (registration `9c5a1080…`; evaluated once after 52 counted weeks, not before 2027-11-26) |
| Range pinball | v24 India VIX; D2 calendar | All | D_RISK | FUTILE; RETIRED | n/a | Closed |

**Earlier trials of the proposed sources:**
- **Mutual-fund monthly portfolios:** never collected or probed (DATA_GAPS item 4: "not yet probed").
  - The nearest tested quantity is SHP_A1's quarterly MF % and its change: the same ownership concept, all fund houses, quarterly, filed by the issuer. The result was null.
- **Net share issuance:** never tested. The exchange issue-size field (DATA_GAPS item 3) was backfilled but no family uses it.

## 2. First source: stock-level mutual-fund demand from official AMC/AMFI monthly portfolios

### 2.1 The rule and the route **[OBS]**

**The rule:** SEBI Master Circular for Mutual Funds (as on 31 Mar 2024, circular SEBI/HO/IMD/IMD-PoD-1/P/CIR/2024/90), §5.1.1:
> "Mutual Funds/ AMCs shall disclose portfolio (along with ISIN) as on the last day of the month / half-year for all their schemes on their respective website and on the website of AMFI within 10 days from the close of each month/ half-year respectively in a user-friendly and downloadable spreadsheet format."

The footnote cites CIR/IMD/DF/21/2012 (13 Sep 2012), SEBI/HO/IMD/DF2/CIR/P/2018/92 (5 Jun 2018), SEBI/HO/IMD/DF3/CIR/P/2020/130 (22 Jul 2020) and SEBI emails of 30 Sep 2020 and 17 Nov 2022. Debt schemes: fortnightly, within 5 days.
- Copy read: the AMC-hosted official PDF, [Taurus MF copy of the SEBI Master Circular](https://www.taurusmutualfund.com/sites/default/files/downloads/SEBI_Master_Circular_for_MF_27_6_2024.pdf), p. 115.
- A Master Circular dated 20 Mar 2026 also exists on [sebi.gov.in](https://www.sebi.gov.in/sebi_data/commondocs/mar-2026/Offsite%20Inspection%20formats%20Master%20Circular%20for%20Mutual%20Funds%20as%20on%20March%2020%202026_p.pdf). Its §5.1.1 text was not retrieved **[ASSUMP: unchanged]**.

**AMFI's role:** [AMFI's portfolio-disclosure page](https://www.amfiindia.com/online-center/portfolio-disclosure) is a **directory of links**, not a consolidated holdings file.
- Fetched 25 Nov: it lists **53 named fund houses** across 56 hosts. There are 58 monthly-portfolio links, 56 distinct.
- Saved as `mf-probe-20261125/amfi_amc_list.json`.

**Access probe of ten large fund houses** (one paced request each, honest user agent):

| Access | Fund houses |
|---|---|
| Static spreadsheet archive | Nippon (2012–2026, about 161 monthly links), DSP (2013–2026, 350 links), PPFAS (2013–2020 links seen) |
| Links rendered by script, none in HTML | SBI, Axis, UTI, Aditya Birla Sun Life |
| Refused automated access | **HDFC (HTTP 403)**; per the conduct rule, not retried |
| Directory link stale | **ICICI Prudential (404)** |
| Year strings found; file format not confirmed | Kotak |

### 2.2 Vintage, availability and revision checks **[OBS]**

**Sample:** Nippon India MF monthly workbooks for Jun, Jul, Aug, Sep and Oct 2026, and Jun 2019 (the Reliance-era file). They are stored with hashes under `private-data/research/mf-probe-20261125/raw/` (`MANIFEST.sha256`). They were parsed in an isolated interpreter with `parse_untrusted.py` (`54fd3bf9…`) and `sheetnames_untrusted.py` (`397e74fa…`).

| File | Server Last-Modified (UTC) | Wayback first capture of the file (UTC) | Other evidence |
|---|---|---|---|
| 30-Jun-26 | Thu 09 Jul 2026 10:42 | n/a | Within 10 days, if Last-Modified is the first posting |
| 31-Jul-26 | Fri 07 Aug 2026 13:11 | n/a | Within 10 days, same condition |
| **31-Aug-26** | **Thu 17 Sep 2026 13:50** | 03 Oct 2026, digest equal to today's file | The link was **absent** on the archived listing page of 1 Sep 10:05 UTC and **present** on 16 Sep 09:24 UTC. Posting was therefore between 1 and 16 Sep, then **the file was replaced on 17 Sep**. The version first posted cannot be recovered. |
| 30-Sep-26 | Fri 09 Oct 2026 14:25 (19:55 IST) | 09 Oct 2026 19:11, digest equal to today's | First posting after the 15:30 cutoff of 9 Oct |
| 31-Oct-26 | Mon 09 Nov 2026 10:13 | none | n/a |
| 31-Mar-25 / 31-Oct-25 | n/a | 10 Sep 2025 / 14 Apr 2026 | First captures **months** after publication |
| 30-Jun-19 | **03 Jul 2025** (a re-upload) | 21 May 2023 (two different digests that day) | The workbook's internal "Last Saved" time is 09 Jul 2019 10:25, preparation not publication. The listing also holds a `RVSD-…-revised.xls` file. |

**What this shows:**
- **Recent months:** server timestamps and archive captures give usable evidence of first availability.
- **History:** neither does. Server timestamps reflect re-uploads, and archive captures are sparse and late.
- **Revisions happen:** the 17 Sep replacement and the "revised" files show this. Their historical content cannot be reconstructed.
- **Consequence:** a historical study can only use the regulatory rule ("by the 10th"), an **assumption of compliance** that the Aug-26 case cannot confirm.

### 2.3 Constructibility of the three quantities

| Quantity | Status | Evidence |
|---|---|---|
| Change in shares held, one fund house | **CONSTRUCTIBLE** | Quantity by ISIN per scheme. ISIN mapped through the exchange file of the month's last session. The market value equals quantity × exchange close (BAJAJFINSV: 1,498,817 × ₹2,021 = ₹30,291 lakh, exactly as filed). No ISIN changes occurred in Jun–Oct 2026; across a split or bonus the ISIN and quantity change and need the exchange Bc record. |
| Change in shares held, all fund houses | **BLOCKED at present** | Needs 53 fund houses each month. One of the three largest refuses automated access, four of the ten probed need script-rendered portals, and one directory link is dead. The historical fund-house set changes through mergers and renames (Reliance → Nippon 2019; L&T → HSBC; IDFC → Bandhan), all requiring scheme-level identity maps. |
| Breadth across independent fund houses | **BLOCKED** (same reason) | The denominator is the set of fund houses with equity schemes reporting that month. The AMFI directory gives today's set, not history. |
| Flow pressure (Coval–Stafford/Lou style) | **NOT CONSTRUCTIBLE from held files**; at best **IMPLIED_FLOW** | Portfolio files carry holdings, not subscriptions or redemptions. Implied scheme flows would need every scheme's month-end AUM and NAV (AMFI NAV history), which are not held. Any version would be labelled IMPLIED_FLOW, not actual flows. |
| Price vs share effect | **Separable** | ΔValue = (q₁ − q₀)·P₁ + q₀·(P₁ − P₀). In the sample, **7–42 rows per month rose in value with no share increase**. The price term is the median 57–70% of each value change on active schemes. |

**Scheme mix matters [OBS]:**
- Of Nippon's 103 holding sheets in Jun–Oct 2026, **57 are passive** (ETFs and index funds), **2–3 are arbitrage** and 1 is a fund of funds.
- Passive and arbitrage holdings move with index rebalancing and hedged positions, not discretionary demand.
- The largest "all schemes" change in the sample, LODHA in September, is entirely an index reconstitution: Nifty Next 50 ETF out, Midcap 150 ETF and index fund in.
- Any defensible measure must use **active schemes only**.

### 2.4 Worked example (active schemes) **[OBS]**

**Source and timing:**
- **Source:** `NIMF-MONTHLY-PORTFOLIO-30-Sep-26.xls` ([link](https://mf.nipponindiaim.com/InvestorServices/FactsheetsDocuments/NIMF-MONTHLY-PORTFOLIO-30-Sep-26.xls); sha256 `f8b25ced…`). Portfolio date 30 Sep 2026.
- **First availability:** about 19:55 IST on Fri 9 Oct 2026 (server Last-Modified 14:25 UTC; Wayback first capture 19:11 UTC with the same digest).
- **Rule availability:** 10 Oct 23:59 IST.
- **First eligible benchmark origin:** **Mon 12 Oct 2026**, cutoff 15:30 IST.

**Identity:** ISIN INE918I01026 → exchange symbol BAJAJFINSV in the 30 Sep 2026 CM file → permanent identity `ident 471` (`a` = 408); a single ISIN in both months.

**Raw rows** (sheet, quantity, value in ₹ lakh):

| Scheme | 31 Aug 2026 | 30 Sep 2026 |
|---|---|---|
| LE: Nippon India Focused Fund | 1,498,817; 30,291.09 | none |
| IT: Nippon India Innovation Fund | 389,667; 7,875.17 | none |
| QP: Nippon India Quant Fund | 10,396; 210.10 | 10,396; 179.95 |
| MI: Conservative Hybrid Fund | 6,610; 133.59 | 6,610; 114.42 |

**Calculation:**
- Active shares fell 1,905,490 → 17,006, so Δlog q = **−4.72**.
- ΔValue = −₹38,216 lakh. The share term is −₹32,690 lakh; the price term is −₹5,526 lakh (close ₹2,021 → ₹1,731).
- The decline is mostly selling, not price.

**What the existing feature set knew at 12 Oct:**
- mom21 −10.7%, mom63 −9.9%, mom12_1 −1.8%, signed delivery −11.6, log traded value 21.1;
- the latest shareholding filing then known was the **June** quarter (broadcast 18 Jul 2026): MF 8.46% of shares, ΔMF +0.11 pp.

The September exit is genuinely new information at that origin. It is one fund house's decision, about 3 to 6 weeks after the trades.

### 2.5 Reach on the liquid-250 roster **[OBS, sample: Nippon only]**

| Portfolio month | First eligible origin (10-day rule) | Roster | Held by any Nippon scheme | Held by an active scheme |
|---|---|---|---|---|
| Jun 2019 | 2019-07-15 | 238 | 86.6% | 60.5% |
| Jun 2026 | 2026-07-13 | 233 | 94.4% | 63.9% |
| Jul 2026 | 2026-08-17 | 232 | 92.7% | 62.9% |
| Aug 2026 | 2026-09-15 | 230 | 91.3% | 62.6% |
| Sep 2026 | 2026-10-12 | 227 | 91.6% | 62.1% |
| Oct 2026 | after the last issued origin | 225 | 92.4% | 64.0% |

**Month-to-month, active schemes, latest roster:**
- **Unchanged:** 30–35% of held names keep exactly the same share count.
- **|Δ| ≥ 1%:** 59–66% of held names.
- **Spread:** SD of Δlog q is 0.16–0.50; entries and exits 1–5 a month.

**Carry-forward:** of 15 weekly origins from 13 Jul to 19 Oct 2026, only **4 (27%)** receive a newly disclosed month. The other 73% would repeat the same value.

**Full-history estimate [ASSUMP]:**
- **Nippon alone:** about 170 monthly files (2012–2026).
- **All fund houses:** unknown, because the archives for four of the ten largest could not be read statically and one refused access.

**Overlap with existing features** (12 Oct 2026; active Aug→Sep Δlog q; Spearman, n = 138):
- mom21 +0.05, mom63 −0.06, mom12_1 −0.05, rev5 +0.04, signed delivery +0.05, log traded value −0.10;
- **Nippon quarterly Δlog q (Jun→Sep) vs the SHP ΔMF of the Sep-2026 quarter: +0.34** (all schemes: +0.44; n = 134 / 198). This descriptive comparison uses filings known by 23 Nov.

The monthly single-house signal is largely new relative to momentum. It is substantially aligned with the quarterly MF ownership change that SHP_A1 already tested as null.

### 2.6 Endpoint and bounds (set from the mechanism, before any return)

**Mechanism:** discretionary fund buying or selling either carries information or exerts price pressure. Either way, it predicts **which stocks outperform**. That is a **ranking** endpoint:
- within-origin rank IC of the baseline plus the feature, against the baseline;
- margin **+0.010 IC**, as in the v11 and v15 earnings preregistrations (the only ranking-specific margin in a prior protocol).

**If someone proposed point MAE instead** (no defensible cap exists, so this is the required gain):
- **Fresh-month origins only:** affected rows ≈ 62% × 27% of stock-origins. Each would need an average MAE gain of **0.10 / (0.62 × 0.27) ≈ 0.60 pp**.
- **Carried weekly:** **≈ 0.16 pp** per affected row.
- Under the Laplace error (b = 8.24), a 0.16 pp gain needs a correct shift of ≈ √(2 × 8.24 × 0.16) ≈ **1.6 pp RMS**: the IC ≈ 0.14 regime already rejected for analyst revisions.

**Power for the ranking endpoint [ASSUMP]:**
- The OPT_A1 paired IC-gain interval over 407 overlapping origins had half-width 0.0058 (SE ≈ 0.003).
- Monthly releases give at most about 94 independent disclosure periods on the exposed replay.
- To clear 0.010 with a lower bound above zero, the true increment would need to be ≈ 0.016–0.020 IC. The univariate quarterly ΔMF IC was +0.002.

### 2.7 Decision on the first source

**Fails two decisive gates:**
1. **Usable vintages:** historical first availability cannot be verified, and post-posting revisions are documented but unrecoverable. Only a compliance assumption ("by the 10th") remains.
2. **Reach of the defensible measures:** breadth and all-fund-house share change cannot be built under the present access conduct (HDFC 403; script-only portals; stale directory link). Flow pressure needs scheme flows that are not held.

**What remains constructible:** a single-fund-house active share change. It reaches only about 62% of the roster and updates at 27% of origins. It overlaps the already-null quarterly MF change at 0.34–0.44. Its plausible increment (≤ 0.005 IC) sits below the detectable 0.016–0.020.

**Recorded as:** BLOCKED for an experiment now (not "tested").

**Smallest evidence that would change this:**
- **(a)** A prospective vintage log: poll the AMFI directory and every fund house's monthly page daily from the next month-end. Record first-seen times and digests. This gives honest first availability and revisions going forward.
- **(b)** An owner decision on collecting from the script-rendered portals, and permission or a licensed consolidated holdings feed for the fund houses that refuse automated access.
- **(c)** With both, the experiment becomes feasible prospectively. A 12-month log gives about 12 independent periods: enough to measure reach and lag, not yet to test the ranking margin.


## 3. Alternative source: net share issuance from the exchange's own daily issue-size field

**Why this one:** it ranks highest among the untested entries of the evidence map (DATA_GAPS item 3) and is feasible.
- It **changes the information available at forecast time**: no held family uses shares outstanding.
- It needs **no new collection**: the exchange's PR files are already held under ADR-FC-01 (c).
- It is a documented cross-sectional predictor (net share issuance) **[ASSUMP: the US literature's direction and size are not verified here for Indian large caps]**.

**Lagged global or domestic news, considered and ranked lower:**
- the v8 announcement tags were NOT_SUPPORTED;
- issuer mapping for GDELT is unverified;
- the earlier RBI, FOMC and PIB pilots were NOT_SUPPORTED or NOT_TESTABLE.

### 3.1 Provenance and timing **[OBS]**

**Source:** the NSE daily PR zip → `MCAP<ddmmyyyy>.csv` (Symbol, Series, Issue Size, Close, Market Cap), held as `nse-pr/<date>-mcap.csv.gz`.
- **Depth:** 690 sessions, **2024-02-01 to 2026-11-19**. Earlier PR zips carry no MCAP table: the field starts on 1 Feb 2024.

**Publication time:** the exchange archive's Last-Modified for `PR190826.zip` is 2026-08-19 11:06:04 UTC and for `PR201126.zip` 2026-11-20 11:05:04 UTC, both about **16:35 IST the same day**.
- These come from one HEAD request each, under the existing NSE conduct.
- That is after the 15:30 cutoff, so **origin o uses the previous session's file** (about 23 hours of margin).
- Historical posting times are not verifiable **[ASSUMP: the same end-of-day schedule]**.

**Splits and bonuses:** these change the issue size without new money. Two independent signals remove them:
- **(a) Exchange Bc records.** These write splits as "FVSPLT FRM RS 10 TO RS 2". My first parser missed that wording, a defect found on the worked example and fixed.
- **(b) Price continuity.** A day-over-day issue-size ratio ≥ 1.2 or ≤ 1/1.2 with market cap nearly unchanged (|log(size ratio × price ratio)| < 0.15) is a re-basing.

| Rows on exposed origins | Count |
|---|---|
| Both signals agree | 602 |
| Continuity only (Bc record missing; e.g. ANGELONE's 2026 10-for-1 split has **no** Bc record) | 194 |
| Bc only | 0 |
| Both signals, but disagree by more than 5% (e.g. a bonus and an issuance in the same year) | 58: **flagged, not resolved** |

**Identity:** exchange symbol + series EQ/BE/BZ → permanent identity through the benchmark's symbol history (`info[a]["symbols"]`), reading the latest symbol first.

### 3.2 Worked example **[OBS]**

**RBLBANK** (identity 3463), using the exchange MCAP files:

| File | Issue size | Close | Market cap |
|---|---|---|---|
| 2026-07-01 | 619,423,213 | ₹361.80 | ₹22,411 cr |
| **2026-07-31** | **1,548,558,033** | ₹375.50 | ₹58,148 cr |

**What the jump is:**
- No Bc record and no re-basing (the price rose).
- **New shares**, a 2.5× increase. This is consistent with the preferential allotment announced months earlier **[ASSUMP: the announcement date is not checked here; the exchange file records completion, not the news]**.

**Timing:** the 31 Jul file was posted about 16:35 IST on Fri 31 Jul. The **first eligible origin is Mon 3 Aug 2026**.

**Calculation:** 12-month net issuance = log(1,548,558,033 / (609,009,791 × 1.0)) = **0.933**. It was 0.017 at the 27 Jul origin. `changed_since_prev_origin` is true only on 3 Aug; the later origins carry the same value forward.

**What the existing features knew at 3 Aug:** mom63 +0.151, mom12_1 +0.427, log traded value 21.24, revenue growth (as filed) +0.055, promoter net selling 0. None of them encodes the share count.

### 3.3 Reach, variation and overlap

**Sample:** exposed origins from the first MCAP file, 142 origins and 33,104 stock-origins.

| Year | Issue size present | 12-month issuance computable | Non-zero (\|x\| > 0.1%) |
|---|---|---|---|
| 2024 | 98.8% | 0% (no 12-month history yet) | n/a |
| 2025 | 97.3% | 87.7% | 32.1% |
| 2026 | 95.6% | 95.6% | 32.6% |

- **Distribution:** of 19,664 rows with the measure, 35.4% are non-zero and 16.4% exceed 1%. Only 1.0% are negative (buybacks). The median is 0.000, the 90th percentile 0.039, the 99th 0.338.
- **Large residuals:** 406 rows still exceed |0.18| after split and bonus removal: mergers, preferential issues, QIPs and rights.
- **Fresh information:** only **3.0%** of stock-origins see the issue size change since the previous origin. The rest repeat a known value.
- **Overlap** (mean within-origin Spearman, 89 origins, outcome-blind):

| Feature | Spearman |
|---|---|
| Momentum (mom63) | −0.005 |
| mom12_1 | +0.031 |
| Size (log traded value) | +0.024 |
| Promoter net selling | −0.000 |
| Volatility (vol63) | +0.134 |
| As-filed revenue growth | +0.183 |

The measure is largely distinct, with partial overlap with growth and volatility, as expected: growing firms issue.

**History:**
- **Daily field:** 12-month issuance is computable from **2025-02-10**, so **89 exposed origins** (about 20 independent 20-session periods).
- **Extension:** the held quarterly shareholding XBRL (7,515 raw filings with a total-share count) adds 2022-09 to 2024-01. There, **82.6%** of liquid-250 rows have both a current and a four-quarters-earlier total known by the cutoff (74 origins; `tools/personal/issuance_shp_extension_20261125.py`).
- **Combined:** about **215 exposed origins**, quarterly-updated before 2024 and daily after. Before 2024, split removal would rely on exchange re-basing (the reconciliation's EXCHANGE_DAILY_REBASE) and Bc records **[PROPOSED]**.

### 3.4 Endpoint and power (set from the mechanism, before any return)

**Mechanism:** issuers subsequently underperform non-issuers. That is a **ranking** endpoint: within-origin IC of the baseline plus issuance against the baseline. The margin is **+0.010 IC** (the v11/v15 precedent). No point-MAE claim is proposed.

**Power [ASSUMP]**, using SE ≈ 0.003 × √(407 / n) from OPT_A1's paired IC-gain interval:

| History | Origins | SE | Detectable increment (80% power, one-sided 2.5%) |
|---|---|---|---|
| Daily field only | 89 | 0.0064 | **≈ 0.018 IC** |
| With the quarterly extension | ≈ 215 | 0.0041 | **≈ 0.012 IC** |

Held families added between −0.003 and +0.004 IC to STACK. That is prior context, not a ceiling for an untested signal (wording corrected 25 Nov 2026). Issuance is non-zero on only a third of rows.

## 4. Decision

**Mutual-fund demand: BLOCKED for an experiment now** (section 2.7):
- historical first availability is unverifiable and revisions are unrecoverable;
- breadth, all-house change and flow pressure cannot be built under the present access (HDFC 403; four script-only portals; stale ICICI link; flows not disclosed);
- the constructible single-house measure reaches about 62% of the roster, updates at 27% of origins, and overlaps the already-null quarterly MF change (0.34–0.44).
- **No preregistration draft:** the gates in step 10 are not met.

**Net share issuance: no experiment justified on the exposed replay. The measured blocker is history depth:**
- **Gates passed:** provenance and timing (official daily file, posted about 16:35 IST, previous-session rule), reach (88–96% computable), distinct mechanism (|ρ| ≤ 0.03 with momentum, size and insider selling), and split handling (two independent signals, residual conflicts flagged).
- **Gate failed:** the field starts 2024-02-01, so the detectable increment is 0.012–0.018 IC. Prior families' increments (≤ 0.004) are context, not a ceiling (wording corrected 25 Nov 2026; the decision is redone in `ISSUANCE_DECISION_20261125.md`).
- **Expected result if run now:** INCONCLUSIVE or FUTILE.

**Smallest new evidence that would change each decision:**
1. **Issuance:** an outcome-blind build of the mixed-frequency series for 2022-09 to 2026-10 **[PROPOSED]**. It would confirm the 82.6% coverage, the pre-2024 split handling and about 215 usable origins. Even then the decision changes only if either:
   - credible external evidence shows the large-cap Indian increment can reach about 0.012 IC, for example a replication with a reported IC or spread on NSE large caps; or
   - enough fresh origins accumulate. At about 50 a year, a forward-only record needs about 287 counted origins (**about 5.5 years**) to detect 0.010.
2. **Mutual-fund demand:** a prospective vintage log of the AMFI directory and every fund house's monthly file (first-seen time and digest), plus an owner decision on the script-rendered portals and on HDFC's refusal or a licensed consolidated feed.

## 5. What was not done

- No return, label, live journal, scoring vintage or drift statistic was read for part B.
- The website, TR_LIQ250_BENCHMARK_V2, DIST_RISK_v1, RANGE_IV_v1, both journals and the Friday scheduler are unchanged.
- **Network use:**
  - one paced fetch of the AMFI directory and of ten fund-house pages (HDFC refused; not retried);
  - seven Nippon workbook downloads;
  - Wayback CDX queries and three archived listing pages;
  - the SEBI circular PDF from an AMC host;
  - three NSE HEAD requests.
- No purchase, no provider contact, no commit.

**Part B artifacts:**
- `private-data/research/mf-probe-20261125/`: `MANIFEST.sha256`, `holdings.json` `6acb074d…`, `sheet_classes.json` `ad54da28…`, `probe.json` `d1e2412f…`, raw workbooks;
- `private-data/research/issuance-probe-20261125/`: `probe.json` `3073b3dc…`, `rows.csv.gz` `17beb5d7…`;
- tools: `tools/personal/mf_probe_20261125.py` `bf72c6e1…`, `tools/personal/issuance_probe_20261125.py` `2802d655…`, `tools/personal/issuance_shp_extension_20261125.py` `07bc1da5…`.

