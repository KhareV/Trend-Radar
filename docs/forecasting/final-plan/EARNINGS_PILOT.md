# Earnings pilot: as-filed quarterly results (20 Nov 2026)

Status: **pipeline engineering complete and tested; collection complete (19,588 documents processed); the registered historical study ran on 21 Nov 2026 and is FUTILE in every variant (section 10): the eight as-filed earnings features add nothing measurable to the price + sector + delivery candidate; EXPLORATORY_HISTORICAL; predictive validation: none; prospective records under `EARN_F38E_v1` exist and none has matured.** Mandate: owner instruction "signed earnings features" under the existing mandate and the news amendment (AMD-13..AMD-19 in `MANDATE_RECONCILIATION_20261120.md`; ADR-FC-08; R-FC-15).

## 1. Source audit and numerical coverage (done BEFORE any signal)
| Fact | Finding |
|---|---|
| Filing list (`corporates-financial-results`, quarterly) | 40,833 filings of 499 securities, 2007-2025, consolidated and standalone, old and new format, all non-cumulative; exact broadcast time for all but 2,188 rows (mostly 2007); dissemination time from 2018 only for about half. Carries NO financial values. |
| Per-filing document, new format (2018 Q2 onward) | XBRL file with the full income statement (revenue from operations, other income, total income, expenses, profit before tax, tax, profit for the period, owners' share, EPS), a current-quarter column and a year-to-date column in rupees (`LevelOfRounding` stated). 324 of 1,155 first-year (2018) preferred-basis filings have **no link** (28%), 209 of 1,459 in 2019; later years almost complete. About 11% of the first XBRL filings have no quarter column (annual-results taxonomy). |
| Per-filing document, old format (2007-2018) | HTML detail page ("Amount (Rs. in lakhs)"): net sales/income from operations, total expenditure, other income, profit before tax, tax, net profit for the period, EPS. A minority return 404. |
| Market-wide date query | returns HTTP 200 with an empty list: unusable; the incremental refresh is triggered by the announcements store instead. |
| Analyst consensus / pre-release expectation | **none available**: no feature may be called a surprise. |
| Delisted securities | filings not collected (only the 499 current names): survivor-conditioned. |

Pilot scope fixed before collection: for each (security, period end) the consolidated filings if any exist, otherwise the standalone ones, ALL versions: 26,026 filings (11,091 new format, 14,935 old format); phase 1 = new format (all), phase 2 = old format from 2012 (about 8,500); old filings before 2012 and filings with no timestamp stay out. Collector `tools/personal/nse_results_docs_sync.py` (paced >= 1.5 s, honest User-Agent, no cookies, stop on 401/403/429 or a non-document page, 404 recorded as `absent`, raw bytes stored gzip with sha256 and retrieval time; 11 tests incl. stop rules, pacing, idempotence, mutation-checked). Coverage report: `private-data/research/earnings/coverage.json` (`tools/personal/earn_build.py`): per year and format listed / fetched / parsed / usable / each figure present / year-to-date present / comparatives present / publication-stamp quality / extraction flags / quarter-vs-year-to-date reconciliation.

## 2. Extraction rules (`backend/app/forecast/earnings.py`, parser `e1-2026-11-20`)
* The figure is read **only from the filing's own quarter column**, identified by the column's stated reporting period (start/end facts), falling back to the context definition, and as a last resort (main context undefined) by the taxonomy's column convention (flagged `COLUMN_BY_CONVENTION`) and only when the stated end date equals the listing's. Some filings define the year-to-date column with the quarter's dates: context definitions alone are not trusted. Year-to-date figures are kept separately and used to **reconcile** quarters (Q2-Q4: YTD(q) minus YTD(q-1) must equal the quarter within 1% of the larger value plus 0.1% of revenue; a mismatch makes the quarter missing).
* Units: XBRL in rupees (`INR`); HTML only when "Rs. in lakhs/crores/thousands/millions" is stated; otherwise every money figure is missing and the record is unusable (`UNIT_UNKNOWN`).
* Ambiguity stays missing: '-', blank, non-numeric, a label matching two different values, two columns with different values for the same element, an implausible magnitude (loss or profit above three times total income), a period that disagrees with the listing, a DOCTYPE/entity declaration (refused), an unparseable file. Missing never becomes zero.
* Publication time = later of broadcast and dissemination stamps (same function as the announcement feed), assigned to the first session whose close is at or after it (date-only 00:00:00 and 15:30:00 go to the next session); a filing with no stamp is unusable; single-stamped records can be delayed by whole sessions (sensitivity).
* Basis: consolidated preferred; year-on-year always on the SAME basis and the SAME revenue definition (`revenue_ops` or, for banks without a revenue line, `total_income`); the year-ago base is the filer's **own as-filed comparative column in the same document** when present (it carries any restatement known at that date), else the stored filing of the quarter twelve months earlier. Versions: a later resubmission replaces an earlier one only from its own session; later filings never change earlier sessions (poison tests).

## 3. Features (8) and names
`e_rev_yoy` (revenue growth on the year), `e_rev_accel` (its change from the previous quarter), `e_np_yoy` ((profit minus year-ago profit)/|year-ago profit|, clipped), `e_np_accel`, `e_margin` (profit / top line), `e_margin_chg` (margin minus year-ago margin), `e_loss`, `e_sue_proxy`. The last is a **seasonal-random-walk-with-drift proxy** from the company's own previous four year-on-year changes and is called a proxy everywhere; it is not an earnings surprise (no pre-release expectation exists). Quarters older than 200 days at an origin expire.

## 4. Candidate, evidence and promotion
Candidate **F38E** = F30 (price + sector + delivery) + the eight features, identical learners and frozen settings. Historical test: `preregistration-long-v11-earnings.json` (hash recorded in the results), matched observations, registered margin +0.010 IC, size-gated conservative p < 0.025, positive-share and calendar-year criteria, futility on the upper bound; variants delay +2 sessions and consolidated-only; results EXPLORATORY_HISTORICAL; no validated label either way. Prospective records: candidate version `EARN_F38E_v1` (`earnshadow.py`), same ledger rules as the price journal, parser version and hash of the visible documents in every record, own matured-outcome counts; records of other candidates never count for it.

## 5. Integration
Training/inference: `featstudy.FeatureStudy`, `earnshadow.emit`; saved model artifacts: `modelio.py` (content-addressed, hashed into every record, round-trip tested, GBT pickle loaded only after the hash matches); journaling: `shadow_run emit` writes the earnings candidate next to the price candidates; UI: Forecasts page shows the earnings-augmented percentile (experimental), each stock's latest filed quarter as context (display only), the candidate's journal state and the context-study table; refresh: step `earnings` in `./trendradar refresh` after the announcements (it needs them as its trigger), freshness label "As-filed company results".

## 6. Announcement study re-run (corrected timing rule)
`long_v8.py` re-run into `v8r` (delay 0) and `v8r-delay2` (+2 sessions for single-stamped records); the original `v8` results are untouched; summary rows in `context-studies.json`.

## 7. Limits
Survivor-conditioned (499 current names); XBRL begins late 2018, HTML summary pages before; GST (July 2017) and Ind-AS transitions distort year-on-year growth around those dates; bank layouts differ; consolidated/standalone switches make comparisons missing, never mixed; revenue definitions change over time (flagged by `sales_key`); only quarterly figures (no balance sheet, cash flow, segments, guidance text or asset-quality ratios).

## 8. Not run
Analyst-consensus surprise; delisted-security filings; restated prior-period figures beyond the filer's own comparative columns; deflated Sharpe and Model Confidence Set for the new candidate.

## 9. Execution state and results
`tools/personal/earn_pipeline.py` waits for the collector (by PID), then rebuilds the parsed records and coverage report, runs the registered v11 study, writes `context-studies.json`, journals the earnings candidate and scores matured outcomes; each step is recorded in `earnings/pipeline-state.json`. Results and the final coverage table are appended below when the pipeline reports DONE.

### Execution log (21 Nov 2026, 02:20 IST)
* Collection COMPLETE: 19,588 manifest rows (17,939 documents stored, 1,049 absent/404, 576 no link, 24 empty 200 responses, 0 blocks). Two interruptions, both transient and handled: a network drop (stop after five consecutive errors; now resumed by `tools/personal/earn_collect_supervised.sh` after a 5-minute cool-down) and one HTTP 200 with an EMPTY body (document 102297), which is now recorded as `empty` instead of tripping the block-page rule (non-empty non-documents and 401/403/429 still stop collection; tests added).
* Numerical coverage (`earnings/coverage.json`, parser e1-2026-11-20): usable quarterly figures for about 98-99% of fetched documents from 2012; no old-format documents were collected before 2012; 576 XBRL filings in 2018-2019 had no link; quarter-vs-year-to-date reconciliation OK 9,036 / MISMATCH 151 (set to missing) / not checkable 7,907. Flags: AMBIGUOUS_TAX 1,084, COLUMN_BY_CONVENTION 419, DOCUMENT_UNPARSEABLE 76, NO_QUARTER_COLUMN 59, IMPLAUSIBLE 41.
* The registered v11 study was first started at 02:00 and STOPPED BY THE OWNER at about 02:20 before writing any output; on the owner's instruction it was restarted at 18:10 on 21 Nov and finished at 18:54 (about 44 minutes), followed by the context row, the first `EARN_F38E_v1` journal records (five learners, origin 2026-11-19) and scoring (no outcome has matured).
* Re-run (collection is finished, so no waiting): `backend/.venv312/bin/python tools/personal/earn_pipeline.py` (about 45 minutes).

<!-- earn-results d9e143084a3b 19588 -->
## 10. Results (auto-written 2026-11-21 13:24 UTC by earn_summary.py; EXPLORATORY_HISTORICAL)

Documents: 19588 manifest rows ({'no_link': 576, 'ok': 17939, 'absent': 1049, 'empty': 24}), parser e1-2026-11-20, flags {'NO_QUARTER_COLUMN': 59, 'AMBIGUOUS_TAX': 1084, 'IMPLAUSIBLE': 41, 'COLUMN_BY_CONVENTION': 419, 'DOCUMENT_UNPARSEABLE': 76}, basis {'CONSOLIDATED': 12126, 'STANDALONE': 5817}, quarter-vs-year-to-date reconciliation {'NA': 7907, 'OK': 9036, 'MISMATCH': 151}.

| year|format | pilot filings | document ok | parsed | usable | sales key | net profit | YTD net profit | as-filed year-ago comparative |
|---|---|---|---|---|---|---|---|---|
| 2007|Old | 737 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2008|Old | 985 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2009|Old | 989 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2010|Old | 1034 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2011|Old | 1072 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2012|Old | 1170 | 1040 | 1040 | 1026 | 1024 | 1028 | 0 | 0 |
| 2013|Old | 1195 | 1052 | 1052 | 1040 | 1037 | 1040 | 0 | 0 |
| 2014|Old | 1193 | 1054 | 1054 | 1041 | 1041 | 1041 | 0 | 0 |
| 2015|Old | 1170 | 1035 | 1035 | 1023 | 1023 | 1023 | 0 | 0 |
| 2016|Old | 1683 | 1501 | 1501 | 1486 | 1485 | 1486 | 0 | 0 |
| 2017|Old | 1706 | 1493 | 1493 | 1480 | 1483 | 1483 | 0 | 0 |
| 2018|New | 1155 | 825 | 825 | 782 | 783 | 783 | 745 | 16 |
| 2018|Old | 384 | 334 | 334 | 332 | 332 | 332 | 0 | 0 |
| 2019|New | 1459 | 1214 | 1214 | 1196 | 1200 | 1200 | 1139 | 3 |
| 2020|New | 1490 | 1473 | 1473 | 1464 | 1473 | 1467 | 1384 | 0 |
| 2021|New | 1528 | 1504 | 1504 | 1498 | 1504 | 1501 | 1433 | 0 |
| 2022|New | 1538 | 1510 | 1510 | 1502 | 1507 | 1505 | 1460 | 0 |
| 2023|New | 1669 | 1657 | 1657 | 1652 | 1657 | 1657 | 1605 | 0 |
| 2024|New | 1778 | 1777 | 1777 | 1773 | 1777 | 1777 | 1777 | 0 |
| 2025|New | 474 | 474 | 474 | 472 | 474 | 474 | 474 | 0 |
| ????|Old | 1617 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

**Registered verdict (primary): FUTILE** (pre-registration hash d9e143084a3bfcda85fe2307a6108419ce51a8449a73f835e4164dfe9f9f475c).

* variant `primary`: verdict FUTILE; records used 17939; criteria {"ALL": {"1_mean_ge_margin": false, "2_stack_p_lt_0.025_and_size_gate_ok": false, "3_share_positive_gt_0.55": false, "4_years_positive_ge_0.60": false, "futile": true}, "PIT250": {"1_mean_ge_margin": false, "2_stack_p_lt_0.025_and_size_gate_ok": false, "3_share_positive_gt_0.55": false, "4_years_positive_ge_0.60": false, "futile": true}}
* variant `delay2`: verdict FUTILE; records used 17939; criteria {"ALL": {"1_mean_ge_margin": false, "2_stack_p_lt_0.025_and_size_gate_ok": false, "3_share_positive_gt_0.55": false, "4_years_positive_ge_0.60": false, "futile": true}, "PIT250": {"1_mean_ge_margin": false, "2_stack_p_lt_0.025_and_size_gate_ok": false, "3_share_positive_gt_0.55": false, "4_years_positive_ge_0.60": false, "futile": true}}
* variant `cons_only`: verdict FUTILE; records used 12125; criteria {"ALL": {"1_mean_ge_margin": false, "2_stack_p_lt_0.025_and_size_gate_ok": false, "3_share_positive_gt_0.55": false, "4_years_positive_ge_0.60": false, "futile": true}, "PIT250": {"1_mean_ge_margin": false, "2_stack_p_lt_0.025_and_size_gate_ok": false, "3_share_positive_gt_0.55": false, "4_years_positive_ge_0.60": false, "futile": true}}

### ALL: 703 matched origins (2012-01-30 to 2025-07-14)
* ENSEMBLE(F38E) minus ENSEMBLE(F30): -0.0012 RankIC, conservative p 0.7164, size gate OK, share positive 0.48, years positive 0.36, futility upper bound +0.0031
* versus frozen v1 (matched): +0.0278; F30 ensemble versus v1: +0.0290
* single-feature matched rank IC: e_rev_yoy +0.0205, e_rev_accel +0.0178, e_np_yoy +0.0284, e_np_accel +0.0201, e_margin +0.0122, e_margin_chg +0.0259, e_loss -0.0277, e_sue_proxy +0.0253
* matched share of eligible names by year: 2012 81%, 2013 89%, 2014 88%, 2015 86%, 2016 82%, 2017 84%, 2018 83%, 2019 87%, 2020 93%, 2021 95%, 2022 93%, 2023 95%, 2024 96%, 2025 52%
* executable top-20 (25 lakh, matched names, 2012-01-31 to 2026-11-19): V1 21.6%, ENS_F30 28.6%, ENS_F38E 28.4%; paired ENS_F38E minus ENS_F30 -0.1 [-1.7, +1.6]; ENS_F38E minus V1 +4.6 [-0.6, +10.1]; ENS_F30 minus V1 +4.7 [-0.3, +10.2]

### PIT250: 703 matched origins (2012-01-30 to 2025-07-14)
* ENSEMBLE(F38E) minus ENSEMBLE(F30): -0.0020 RankIC, conservative p 0.8177, size gate OK, share positive 0.46, years positive 0.36, futility upper bound +0.0029
* versus frozen v1 (matched): +0.0229; F30 ensemble versus v1: +0.0250
* single-feature matched rank IC: e_rev_yoy +0.0163, e_rev_accel +0.0193, e_np_yoy +0.0244, e_np_accel +0.0231, e_margin +0.0134, e_margin_chg +0.0223, e_loss -0.0254, e_sue_proxy +0.0291
* matched share of eligible names by year: 2012 81%, 2013 89%, 2014 88%, 2015 86%, 2016 83%, 2017 86%, 2018 83%, 2019 87%, 2020 93%, 2021 95%, 2022 93%, 2023 95%, 2024 97%, 2025 52%
* executable top-20 (25 lakh, matched names, 2012-01-31 to 2026-11-19): V1 18.7%, ENS_F30 24.6%, ENS_F38E 21.3%; paired ENS_F38E minus ENS_F30 -2.6 [-4.4, -0.9]; ENS_F38E minus V1 +1.3 [-3.8, +6.8]; ENS_F30 minus V1 +4.0 [-1.0, +9.2]

Pipeline state: {"collection": "OK", "build_records": "OK", "study_v11": "OK", "context_report": "OK", "journal_emit": "OK", "journal_score": "OK", "write_results_section": "OK", "pipeline": "DONE" (the line above was written while the last step ran)}.

No result above is a validated forecast. The Forecasts page shows the same verdicts in its context-study table.

## 11. Interpretation (written by hand after the result; EXPLORATORY_HISTORICAL)
* **Registered verdict: FUTILE** in all three variants (primary, +2-session delay for single-stamped records, consolidated only), in both universes. Earnings-augmented ensemble minus the same price + sector + delivery ensemble on matched observations: ALL -0.0012 RankIC (p 0.72), PIT250 -0.0020 (p 0.82); delay-2 -0.0009 / -0.0015; consolidated-only (31% coverage) -0.0033 / -0.0051. Positive in only 36% of calendar years. The executable top-20 comparison is no better (PIT250: -2.6 percentage points [-4.4, -0.9] against the price candidate).
* The features are not worthless in isolation (matched single-feature rank IC up to +0.028 for profit growth, +0.026 for margin change, +0.025 for the own-history proxy, -0.028 for the loss flag) but they are already carried by the price, sector and delivery features; adding them does not improve the ranking.
* The apparent +0.023 to +0.028 gain over frozen v1 is the F30 ensemble's existing gap to v1 (+0.025 to +0.029), not an earnings effect.
* Limits that bear on the reading: survivor-conditioned (499 current names); the result applies to this feature set, these learners and this horizon (H20); old-format HTML summaries give no year-to-date or comparative columns, so pre-2018 year-ago bases come from the stored earlier filing; 2025 coverage is 52% and 2026 none because the matured-label rule and the documents end there. No analyst-consensus data exists, so nothing here measures an earnings SURPRISE.
* Consequence: the earnings candidate is not promoted. The prospective `EARN_F38E_v1` records continue as an experimental shadow only to document that nothing was assumed; earlier records cannot validate a later-designed candidate.

## 12. Why there are no 2025-26 earnings features: trace from discovery to expiry (21 Nov 2026)
| Stage | Finding (evidence) |
|---|---|
| Listing discovery (`corporates-financial-results?index=equities&period=Quarterly&symbol=<S>`) | Re-queried live on 21 Nov 2026 for RELIANCE: 130 rows, newest period end **31-Dec-2024**, newest broadcast **2025-01-16**, identical to the stored file (fetched 20 Nov). Across the 458 stored symbols that have rows, the newest period end is 2024-12 for all but two. Date-range variants of the same endpoint return the same rows (RELIANCE since 01-01-2025: only the two Dec-2024 rows) and one stale-period filing for the whole of Oct-Nov 2026 (GAMMONIND, period 30-Jun-2024, broadcast 3 Nov 2026). **The legacy endpoint stopped receiving new quarters after the Dec-2024 results; this is a source-side limit, not a collector fault.** |
| New exchange format | The exchange now publishes results as Integrated Filing iXBRL pages (`nsearchives.nseindia.com/corporate/ixbrl/INTEGRATED_FILING_INDAS_<internal id>_<ddmmyyyyHHMMSS>_iXBRL_WEB.html`, with NBFC, bank, insurance and other templates; filings dated through July 2026 exist). The filename carries the filing timestamp, but the internal id cannot be derived and **no enumeration endpoint was found**; the exchange's XBRL information page describes the templates only. |
| Announcements feed (the refresh trigger) | 513,651 local announcements, 557 described "Integrated Filing- Financial" (233 + 237 in Jan-Feb 2025, then a handful a month: 17 in May 2025, 3-9 a month later), all with PDF attachments; after March 2025 the feed carries almost no primary results announcements, so `nse_results_incremental.py` finds no trigger. Extracting figures from signed PDFs was not attempted (extraction-quality and unit risks; the mandate keeps ambiguous values missing). |
| Documents and parser | All 17,939 stored documents parse (section 10). None is newer than the Dec-2024 quarter. |
| Expiry | A quarter older than 200 days at an origin expires: the Dec-2024 quarter (published Jan-Mar 2025) expired by about October 2025, so by 2026 every eligible stock has no earnings feature (matched share 0.0 at the 19 Nov 2026 origin). |
| Consequence | The earnings candidate cannot produce a genuine forecast today. `earnshadow.emit` now ABSTAINS (writes nothing, explicit `INSUFFICIENT_EARNINGS_COVERAGE`) when fewer than 40 eligible stocks have any earnings feature (the registered matching rule). The five records written on 21 Nov for origin 2026-11-19 are classified by an appended NOTE (not edited, not deleted): written after the entry close and containing no earnings information; excluded from every evidence counter and score. |
| What would change this | A source that enumerates the Integrated Filing iXBRL pages (or a documented per-symbol API for them) with the filing timestamp, plus a parser for that taxonomy (it differs from the old results taxonomy: a new parser version, tested on at least one real filing end to end, with the same missing-stays-missing rules). Until then the earnings result stands as: FUTILE on 2012-2024 data, not testable on 2025-26. |

## 13. Restoring 2025-26 coverage: the integrated-filing source, one traced filing, and the coverage gate (22 Nov 2026)
**Dependency found.** The exchange's own list `https://www.nseindia.com/api/integrated-filing-results?index=equities&type=Integrated%20Filing-%20Financials&symbol=<S>` (the data service behind its Integrated Filing page; found through a third-party description and VERIFIED by one request with the honest User-Agent, JSON, no cookies, no impersonation) returns, per filing: `broadcast_Date` (IST), `creation_Date`, `qe_Date` (quarter end), `consolidated` (Consolidated/Standalone), `type_Sub` (Original / revision) and `revised_Date`, `seq_Id`, and direct links to the XBRL instance and an HTML rendering. It supersedes `corporates-financial-results`, which returns nothing after the December 2024 quarter. For RELIANCE it returns 14 filings, seven quarters (31-Mar-2025 to 30-Sep-2026) in both bases, with no gap.

**One filing traced end to end (RELIANCE, quarter ended 30-Sep-2026, consolidated, original, filing id 207709).**
| Step | Evidence |
|---|---|
| Discovery | list row above; raw list stored gzip with sha256 and retrieval time (`nse-integrated/RELIANCE.json.gz`, `manifest.ndjson`) |
| Publication timestamp | `broadcast_Date` 30-Oct-2026 21:32:55 IST; cross-checked against the HTML file name (`..._30102026213255_...`, 24-hour clock: 21:32:55) and the XBRL file name (`..._30102026093254_...`, a 12-hour clock without am/pm: 09:32:54 = 21:32:54): three stamps agree to one second; only the broadcast stamp is used |
| Document | XBRL instance 103,242 bytes, sha256 `5e596d6e...`, stored raw; contexts OneD (1 Jul-30 Sep 2026) and FourD (1 Apr-30 Sep 2026), units INR (`decimals -7`), `LevelOfRounding` Crores |
| Numerical values | revenue from operations Rs 3,328,610,000,000 (Rs 332,861 crore), other income Rs 57,930,000,000, total income Rs 3,386,540,000,000, expenses Rs 3,000,410,000,000, profit before tax Rs 386,130,000,000, tax Rs 93,630,000,000, profit for the period Rs 295,500,000,000, basic EPS 18.88; year to date revenue Rs 6,447,110,000,000. Internal checks: revenue + other income = total income; total income - expenses = profit before tax |
| Independent rendering | the HTML page shows the same figures in lakhs with Indian digit grouping (revenue 3,32,86,100 lakh, other income 5,79,300 lakh, total income 3,38,65,400 lakh): identical after unit conversion |
| Parser | existing `earnings.parse_document` through the new adapter (`integrated_filing.py`): usable, flags none, publication quality BOTH, `sales_key` revenue_ops; all 7 RELIANCE integrated filings usable |
| Features at the origin 2026-11-20 | revenue growth +28.57% on the year, profit growth +33.76%, margin 8.88%, loss flag 0: equal to a hand calculation from the two raw documents (Sep-2026 against Sep-2025, same basis, same revenue definition) |
| Stock page | the latest filed quarter now appears in the stock forecast panel as dated, sourced context with its age in days ("filed N days before this forecast"), flagged when older than the 200-day expiry, and labelled not an input of the range |

**Coverage across issuers and quarters** (measured by `tools/personal/integrated_coverage.py`, written to `earnings/integrated-coverage.json`): see the results lines appended below once the collection of all lists and documents has finished. **Gate for CURRENT earnings output** (candidate records of `EARN_F38E_v1`): the usable share of expected issuers must be at least 0.85 in the latest completed quarter and at least 0.80 in each of the last four; until the measured gate is open `shadow_run emit` writes nothing for the candidate (`COVERAGE_GATE_CLOSED`), and the emitter additionally needs at least 40 matched names and half of the eligible stocks. The context card on the stock page is display of dated filed facts and is shown with its age whatever the gate says.

**Weekly maintenance.** `nse_integrated_sync.refresh` (called by the existing earnings step) polls only securities whose stored list still lacks the latest quarter whose filing window has opened (never-fetched first, then least recently polled, at most 200 lists, no request outside the window or more than 30 days after the filing deadline), then the documents and the parsed records are rebuilt; the step reports STALE when the newest stored filing is older than 120 days.

**Measured coverage (22 Nov 2026; 499 securities of the configured universe; parser e2-2026-11-22; 7,093 list rows, 3,695 integrated documents stored of 3,696 in scope, one absent; 5 securities return no rows at all: ABBOTINDIA, MCX, HEG, ICICIPRULI, BAYERCROP):**

| Quarter end | Issuers expected | Listed by the exchange | Document fetched | Usable figures (top line + net profit, no critical flag) | Usable share | Year-on-year computable | Banks usable / expected | Gaps (count by cause) |
|---|---|---|---|---|---|---|---|---|
| 2025-03-31 | 471 | 465 | 465 | 444 | 94.3% | 417 | 79 / 80 | no list row 6, unusable or missing figures 21 |
| 2025-06-30 | 477 | 474 | 474 | 464 | 97.3% | 433 | 79 / 80 | no list row 3, unusable or missing figures 10 |
| 2025-09-30 | 483 | 480 | 480 | 468 | 96.9% | 444 | 80 / 81 | no list row 3, unusable or missing figures 12 |
| 2025-12-31 | 497 | 494 | 494 | 483 | 97.2% | 450 | 83 / 84 | no list row 3, unusable or missing figures 11 |
| 2026-03-31 | 497 | 494 | 494 | 480 | 96.6% | 438 | 82 / 84 | no list row 3, unusable or missing figures 14 |
| 2026-06-30 | 497 | 493 | 493 | 483 | 97.2% | 464 | 83 / 84 | no list row 4, unusable or missing figures 10 |
| 2026-09-30 | 499 | 493 | 493 | 476 | 95.4% | 467 | 83 / 84 | no list row 6, unusable or missing figures 17 |

Gate for current earnings output: **OPEN** (rule: latest >= 0.85 and each of the last four >= 0.80; shares {'2025-12-31': 0.9718, '2026-03-31': 0.9658, '2026-06-30': 0.9718, '2026-09-30': 0.9539}).
Causes of the remaining gaps, from the documents themselves: life and general insurers (templates IFLI, IFGI, IFInsuranceIndAs: premium-based top lines and surplus definitions are not comparable, so they stay missing by design), 19 year-end March-2025 filings with no quarter column (the annual-results layout the parser refuses), and 3-6 securities per quarter with no list row at all. Before parser e2 the usable share was 90.2% in the latest quarter because banks (26 issuers, 144 filings) lacked a bank flag; the fix is recorded in `preregistration-long-v15-amendment-1.json` (hash `520e954d...`) before any v15 result.
Revisions: 578 of the 7,093 rows are revisions (`type_Sub` Revision); they carry no broadcast stamp and are published at their revision time, as later versions that take effect only from their own session (the earlier version stays in force until then).
A successful fetch is not coverage: the table counts a filing only when the parsed record is usable AND carries a top line and a net profit. 'Banks' are issuers the parser flags as banks (old listing flag or the bank template).

## 14. Result with the restored 2025-26 coverage (v15; registered in `preregistration-long-v15-earnings-restored.json`, hash `70567790...`, amended once by `preregistration-long-v15-amendment-1.json`, hash `520e954d...`, before any v15 number existed; EXPLORATORY_HISTORICAL)
The candidate (F38E = F30 + eight earnings features), the frozen learners and the comparators are unchanged; only the data changed (22,583 parsed records, 3,695 of them integrated filings; parser e2). Horizon: 20 sessions (cross-sectional rank).
| | ALL (mean 759 eligible per origin) | PIT250 |
|---|---|---|
| **A. Pooled, 769 matched origins (2012-01-30 to 2026-10-19; matched share 81-97% by year, 96% in 2025 and 2026)** | | |
| F38E minus F30, rank IC | **+0.0002** (conservative p 0.48; years positive 47%; one-sided upper bound +0.0044) | **-0.0018** (p 0.81; 40%; upper bound +0.0028) |
| Registered verdict | **FUTILE** (the v11 verdict stands; v11 on the shorter sample gave -0.0012 / -0.0020) | **FUTILE** |
| F38E minus F30, executable top-20 net return, 25 lakh, 20 names | -0.7 points a year [-2.6, +1.1] | -3.0 points [-4.9, -1.3] |
| **B. Restored window only, 82 weekly origins from 2025-04-01 to 2026-10-19 (matched share 96%, 95-98% in every origin quarter)** | | |
| F38E minus F30, rank IC, mean [95% block interval] | **+0.0117** [+0.0069, +0.0213]; conservative p 0.015; share of origins positive 66%; effective independent origins 48 | **-0.0003** [-0.0013, +0.0076]; p 0.96; 52%; 71 |
| Smallest difference detectable (80% power, one-sided 5%) | 0.0107 | 0.0087 |
| Registered state | **UNDERPOWERED** (the detectable difference is 0.0007 above the +0.010 margin, so the rule does not let the point estimate count) | **FUTILE** (upper bound +0.0070 < +0.010) |
| Executable net return in the window, F38E / F30 / v1 | 13.4% / 15.7% / 6.9%; F38E minus F30 -1.9 points [-7.5, +4.0] | 4.9% / 8.8% / 7.5%; -3.6 points [-8.4, -0.5] |
* **What this says.** Restoring the data does not change the pooled conclusion: the eight earnings features add nothing measurable to the price + sector + delivery model (upper bounds +0.0044 and +0.0028 against a worthwhile +0.010). The single window where the point estimate is positive (all names, +0.0117 with an interval above zero) is one of two universes, is not confirmed in the liquid top 250 (-0.0003), is not registered as evaluable (detectable 0.0107 just above the margin), is a data-availability subsample, and does not give a better portfolio (the executable difference is negative in both universes). It is recorded as a hypothesis for more matured prospective origins, not as a finding.
* **Benefit over the comparator.** None demonstrated: pooled difference +0.0002 / -0.0018 rank IC and -0.7 / -3.0 points a year of net executable return against the frozen price baseline F30.
* Single-feature matched rank IC over the full sample (ALL): profit growth +0.030, margin change +0.026, own-history proxy +0.026, revenue growth +0.023, loss flag -0.028: unchanged in sign and size from v11.
* **Current output.** With the measured coverage gate open (section 13), the first prospective records of `EARN_F38E_v1` were written for the origin 2026-11-20: 470 of 489 eligible stocks matched (96.1%), written before the entry open, parser e2, grade `PROSPECTIVE_SHADOW` (5 records = one distinct date; the five earlier records of origin 2026-11-19 stay excluded by the appended note). The candidate remains EXPERIMENTAL: the registered historical verdict is FUTILE and the restored window gives no evaluable support. The stock page shows each stock's latest filed quarter as dated context with its age.
