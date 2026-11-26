# Point-in-time Indian analyst EPS revisions: data-access decision · 25 November 2026

**Inputs read:**
- `CANDIDATE_SCREEN_20261125.md`;
- ADR-FC-01 (`docs/DECISION_LOG.md`);
- the frozen TR_LIQ250_BENCHMARK_V2 contract (`BENCHMARK_V2_FREEZE.json`, `2414b82a…`);
- the 23 Nov Decision Memo §5 (D1 source decision) and Dossier Review Addendum v2 §3.1;
- public product documentation.

**Constraints observed:**
- No data was purchased and no provider was contacted.
- The benchmark, the live confirmation study and the Friday schedule are untouched.
- No outcome was read for any revision signal. One outcome-free statistic of the frozen v2 labels (within-date cross-sectional dispersion) is used below to translate effect sizes.

## 1. What is held, documented and unknown

**Held entitlements and authorised access: none.**
- No estimates extract, vendor credential, licence record, sample or broker-report panel exists in the project, the research store or the local configuration. The 23 Nov memo records the same.
- ADR-FC-01 (option c) covers only paced, honest-client collection from **NSE / NSE Indices / Yahoo** for local derived tables. It grants nothing for a licensed estimates vendor.
- **Therefore no sample is authorised, and the outcome-blind coverage check cannot be run.** No reconstructible issuer revision exists in held data: the held earnings records are issuer actuals and their filing amendments, not analyst estimates.

| Claim | Documented (public) | Sample-verified | Unknown |
|---|---|---|---|
| LSEG I/B/E/S Point-in-Time: daily snapshots of the QFS and History files from 1 Jan 2000, some activation dates back to 1980 | Yes (LSEG/WRDS material) | No | India coverage by year; exited names |
| I/B/E/S Detail History (analyst-level): international data from 1987 | Yes | No | India start; contributor depth per issuer |
| I/B/E/S delivery: updated weekly with daily timestamping; whether broker identities must be anonymised depends on broker entitlements | Yes | No | Activation vs delivery time against 15:30 IST |
| S&P Capital IQ Estimates: point-in-time snapshot with a timestamp when a detail is collected or corrected; global, history from 1996; broker and analyst coverage; 600+ contributors (HDFC Securities added for 200+ Indian companies) | Yes | No | India coverage by year; regional-contributor gaps |
| FactSet Estimates PIT consensus (local-midnight snapshots) and a separate detail datafeed | Yes (memo §5) | No | Whether the detail is contemporaneous and vintaged for India |
| Corrections, withdrawals ("stopped" estimates), fiscal-period and share-basis fields | Documented in general | No | Retention of the original value after a correction, for India |
| Rights for local retention, historical research and derived display | No | No | All |
| Price | No | No | All (₹0 budget recorded) |

## 2. The smallest sample that would prove reconstruction

**One issuer, two vintages.** A detail extract for **one liquid-250 issuer**, e.g. INFY, at two snapshot dates 21 sessions apart, for example the snapshots active at 15:30 IST on 2025-10-27 and 2025-11-25. It must carry:
- the security identifier mappable to the ISIN (INE009A01021);
- fiscal period (FY and period end) and measure (EPS), with basis (GAAP / normalised, diluted / basic), currency (INR) and share basis or split flag;
- the estimate value at each vintage;
- the analyst or broker pseudonym, stable across vintages;
- announcement (report) date, **activation** (vendor entry) time and the client **delivery** time;
- correction and "stopped" / withdrawal flags, with the superseded value retained.

**What the trace must show:**
- **With contributor detail:** a continuing analyst who changed the estimate (same identifier at both vintages, different value) is distinct from one who entered (absent at the first vintage) or left (stopped, or older than 90 days at the second). The dossier rule uses breadth = (up − down) / matched contributors, ties included, over the **same matched set** at both ends, with at least 3 matched analysts.
- **With aggregate consensus only:** it supports **only** the change in the consensus mean or median and in the number of estimates between two vintages. That change mixes genuine revisions with entry, exit and staleness. It cannot isolate within-analyst revision (the Chen et al. rule) and is **not** the D1 measure.

**One-year gate, only if the trace passes.** Weekly snapshots for the 52 frozen origins 2025-10-27 to 2026-10-19. Denominators are declared now, before any count:
- **Universe:** every issued v2 stock-date on those origins: **11,965 stock-dates, 330 identities, 105 of which are not issued at the final origin**. Exited names stay in.
- **Coverage gate (≥ 70%)** = stock-dates with ≥ 3 matched analysts at both ends of the 21-session lookback, all estimates younger than 90 days at each end, active before 15:30 IST on the origin date ÷ 11,965.
- **Non-zero revision gate (≥ 30%)** = stock-dates in the coverage numerator with breadth ≠ 0 ÷ 11,965.
- **Kept distinct:**
  - **missing** (no estimate or fewer than 3 matched): counted, never zero;
  - **unchanged** (matched, breadth = 0);
  - **non-zero**.
- **Also reported:** independent update dates, issuer concentration (top-10 issuers' share of non-zero rows) and the activation-to-delivery lag distribution.

## 3. Would the source be worth buying for this objective?

**The objective:** v2's date-balanced MAE gain over the matured median must exceed 0.10 pp after the label allowance.

**Effect size required** (outcome-blind translation):
- Under the Laplace error model (b = 8.24 pp, the v2 union median MAE), a correctly signed conditional shift with cross-sectional RMS r improves MAE by about r²/(2b).
- **A gain of 0.10 pp needs r ≈ 1.28 pp.** With the v2 labels' within-date cross-sectional SD of **9.4 pp** (median over dates), that is an **incremental correlation of about 0.14** between the revision signal and the 20-session return, beyond what the median already captures.
- **To be detectable with the available history** (true gain 0.17 pp; below), r ≈ 1.67 pp, an incremental correlation of about **0.18**.
- The project's documented realistic range for any equity signal (`reports/Indian equity forecasting evidence.md`) is an IC of **0.04–0.07**. That converts to r = 0.38–0.66 pp and an **expected MAE gain of 0.009–0.026 pp**.
- The required correlation is **2–4.5 times the top of that range**.

**History required** (planned paired comparison: candidate vs HIST_MEDIAN on identical v2 rows, equal dates, 26-origin block bootstrap, one-sided 95% lower bound > 0.10 + 0.01 allowance, 80% power):
- Date-level noise is scaled from the strict TOP250 ridge-vs-median comparison (95% half-width 0.0255 pp over 397 dates), multiplied by 1.7 for the larger forecast spread such a signal must have.

| True gain | Evaluation origins needed | Years |
|---|---|---|
| 0.15 pp | 736 | 14 |
| 0.17 pp | 327 | 6.3 |
| 0.20 pp | 145 | 2.8 |

Add at least 3 years of training history before the first evaluated origin, for one shrunk coefficient refitted on matured labels. **A decisive test therefore needs point-in-time detail from about 2013**, unless the true gain is far larger than any documented signal.

## 4. Decision: REJECT THE SOURCE FOR THE BROAD WEEKLY POINT-MAE OBJECTIVE

- No authorised sample exists, so availability for India is **documented only, not sample-verified**.
- More decisively, even perfect point-in-time data would need an incremental correlation of about 0.14 to reach 0.10 pp, and about 0.18 to show it with 6 years of evaluation. At the documented realistic signal strength the expected gain is 0.009–0.026 pp.
- A bulk purchase is **not recommended**. No sample or quote is sought for this objective. No experiment is drafted.

**If the owner changes the objective** (for example to cross-sectional **ranking**, where an IC of 0.04–0.07 matters), the request below is the exact specification to send. Sending it is the owner's action.

| Item | Specification |
|---|---|
| Product | LSEG I/B/E/S Detail History **plus** I/B/E/S Point-in-Time (analyst-level, India); alternatively S&P Capital IQ Estimates with point-in-time detail |
| Fields | Instrument ID → ISIN map with history; fiscal period, period end; measure (EPS) and basis; currency; split / share basis; estimate value; analyst and broker pseudonyms (stable); report date; activation timestamp; delivery timestamp; correction / stop flags with superseded values; snapshot ID |
| Vintage depth | Point-in-time detail from **2013** (training) through 2026, including issuers that later delisted or were renamed |
| Free sample | One issuer at two vintages (§2), then 52 weekly snapshots for the §2 universe (11,965 stock-dates, 330 identities) |
| Permitted-use questions | Local retention after the term; historical backtesting on a personal Mac; derived features shown on a private page; whether broker identities must be anonymised (entitlement-dependent); redistribution none; behaviour on termination |
| Price | List price for India-only point-in-time detail by year range; academic or personal tier; sample cost (₹0 target per the budget record) |

The benchmark, the live confirmation study and the Friday schedule are unchanged.

**Sources (public documentation):**
- [LSEG point-in-time / I/B/E/S launch notes](https://www.thomsonreuters.com/en/press-releases/2017/december/thomson-reuters-drives-greater-backtesting-and-historical-analysis-with-launch-of-ibes-point-in-time)
- [LSEG I/B/E/S broker estimates catalogue](https://www.lseg.com/en/data-catalogue/company-data/ibes-estimates/broker-estimates)
- [LSEG data for quant research brochure](https://www.lseg.com/content/dam/data-analytics/en_us/documents/brochures/lseg-data-for-quant-research-brochure.pdf)
- [WRDS I/B/E/S webinar Q&A](https://wrds-www.wharton.upenn.edu/documents/2250/IBES_Webinar_Brief_QA_Clean_Final.pdf)
- [WRDS LSEG vendor page](https://wrds-www.wharton.upenn.edu/pages/about/data-vendors/lseg)
- [VU library I/B/E/S guide](https://libguides.vu.nl/finding-data/ibes)
- [S&P Capital IQ Estimates (Marketplace)](https://www.marketplace.spglobal.com/datasets/s-p-capital-iq-estimates-(1))
- [S&P Capital IQ Estimates product page](https://www.spglobal.com/market-intelligence/en/solutions/capital-iq-estimates)
- [HDFC Securities research on S&P Capital IQ Pro](https://www.spglobal.com/marketintelligence/en/news-insights/blog/hdfc-securities-investment-research-now-available-through-sp-capital-iq-pro)
- The FactSet links in the 23 Nov Decision Memo §5.
