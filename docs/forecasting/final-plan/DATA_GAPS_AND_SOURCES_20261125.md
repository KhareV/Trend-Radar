# Data gaps and sources for ranking, range and probability skill · 25 November 2026

**Scope:** ranking skill (IC), calibrated ranges (pinball, coverage) and probability of gain on the liquid-250 population. Point MAE is out of scope here: the held families, as combined in `AGG_ALL_SIGNALS_A1_20261125.md`, did not reach the margin (a result for that design, not a general limit; wording corrected 25 Nov 2026).

**Evidence base:**
- what the held families delivered (A1, ENS_RANK_E1, the candidate screen);
- public documentation;
- **verified** single-file probes (25 Nov 2026), fetched with the project's paced, honest client under ADR-FC-01 (c). Probes are stored with hashes in `source-probes-20261125/manifest.ndjson`.

## What the held data can and cannot do

**Held families:** price, volatility, sector, delivery, earnings, announcements, insider and pledge activity, orders, and market context.
- Combined, they give ranking IC **0.054** (STACK). Larger ensembles add about 0.004 (not significant), and probability-of-gain skill is nil.
- The non-price families add about +0.018 IC (not established). They are sparse, store-only or overlapping with price.

**The gap is inputs that are:**
1. **dense:** available for most liquid-250 stocks every week;
2. **independent of the price history;**
3. **dated before the cutoff.**

## Ranked inventory

| # | Data | What it adds | Source | Access | Status |
|---|---|---|---|---|---|
| 1 | **Stock options and futures**: settlement prices, OI, underlying, by strike and expiry | Implied volatility (range scale), skew and call-put IV spread (documented cross-sectional predictors), variance risk premium, futures basis, OI positioning; covers the F&O stocks (about 200, most of the liquid 250), daily | NSE F&O bhavcopy, official and free. Old format `content/historical/DERIVATIVES/YYYY/MON/foDDMONYYYYbhav.csv.zip` (to 5 Jul 2024); UDiFF `content/fo/BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip` (from 8 Jul 2024) ([NSE derivatives reports](https://nseindia.com/all-reports-derivatives)) | **Sample-verified** (2019-01-15 and 2025-01-15) | **Backfilling 2011-11 to 2026-11** (raw kept, plus derived tables); study OPT_A1 registered (`93d9c97a…`) |
| 2 | **Exchange corporate actions, all securities** (ex-date, record date, purpose with terms: splits, bonuses, rights, dividends with amounts) | Removes the benchmark's proxy-label layer (provider split terms); dividend-inclusive returns for all names; dividend-yield feature | NSE daily PR zip `archives/equities/bhavcopy/pr/PRddmmyy.zip` → `Bc<ddmmyy>.csv` (official, free) | **Sample-verified** (2019 and 2025 files) | **Backfilling with item 1** |
| 3 | **Market cap and issue size** per stock | Size; net share issuance (a documented factor); float context | Same PR zip → `MCAP<ddmmyyyy>.csv` | Verified in 2025; **absent in the 2019 file** (depth to be measured from the backfill) | Backfilling |
| 4 | **Mutual-fund monthly portfolios** (scheme-level holdings) | Institutional ownership level and change; fund-flow pressure (dense for liquid names, monthly) | AMFI portfolio disclosure and each AMC's monthly or fortnightly portfolio, mandated by the SEBI Master Circular ([AMFI portfolio disclosure](https://www.amfiindia.com/online-center/portfolio-disclosure), [SEBI formats](https://www.sebi.gov.in/sebi_data/commondocs/may-2023/Formats%20for%20Master%20Circular%20for%20Mutual%20Funds%20as%20on%20March%2031,%202023_p.pdf)) | Documented; **not yet probed**. Files are per AMC in varying Excel layouts, so this is a parsing project | Next candidate after OPT_A1 |
| 5 | **Shareholding pattern** (quarterly: promoter, FPI, DII, public) | Ownership changes (FPI/DII accumulation) | NSE corporate filings, per-company XBRL ([NSE shareholding filings](https://www.nseindia.com/companies-listing/corporate-filings-shareholding-pattern)); bulk vendor feed via NSE Data & Analytics (licensed) | Documented; per-company requests | Candidate; quarterly and slow-moving |
| 6 | **Bulk and block deals** | Large-holder trades | NSE report pages with CSV download ([NSE bulk/block deals](https://www.nseindia.com/report-detail/display-bulk-and-block-deals)); historical archive section | Documented | Low reach (sparse events; v23 found about 3% row overlap) |
| 7 | **Analyst consensus and revisions** | Expectation revisions (dense for covered names) | Licensed: LSEG I/B/E/S PIT, S&P Capital IQ Estimates, FactSet. Unofficial: Trendlyne Forecaster (about 900 companies, history shown on site; terms to check) ([Trendlyne Forecaster](https://help.trendlyne.com/support/solutions/articles/84000383175-what-are-forecaster-or-analyst-estimates-)) | Documented only. Point-in-time vintages **unverified** | Rejected for point MAE (`ANALYST_REVISIONS_ACCESS_DECISION_20261125.md`); for **ranking** a vendor sample is still the strongest paid option |
| 8 | **FPI and DII daily flows** (aggregate) | Market-level positioning; ranges and market timing, not the cross-section | NSDL FPI reports, Latest/Monthly/Archive with Excel export ([NSDL FPI](https://www.fpi.nsdl.co.in/web/Reports/Latest.aspx), [SEBI FPI statistics](https://www.sebi.gov.in/statistics/fpi-investment/latest.html)) | Documented | Low value for ranking; possible range input |
| 9 | **News tone** | Firm-level news sentiment | GDELT 2.0 GKG, free, BigQuery, updated every 15 minutes ([GDELT data](https://gdeltproject.org/data.html), [GKG 2.0](https://blog.gdeltproject.org/introducing-gkg-2-0-the-next-generation-of-the-gdelt-global-knowledge-graph/)) | Documented; Indian company matching unverified | Low expected value (v8 announcement tags already NOT_SUPPORTED) |
| 10 | Securities lending, F&O ban list, MWPL | Short-side pressure | NSE reports | Documented in general | Covered partly by item 1's open interest |

## What has been done on 25 Nov 2026

- **Items 1–3 verified and backfilling.**
  - Two paced workers on disjoint date ranges, about one request each every 1.2 s, honest user agent, stop on 401/403/429.
  - Output: `nse-fo-pr-raw/` (raw zips, hashed in the manifests), `nse-fo/` (derived options and futures, two nearest expiries, ±25% strikes, active only) and `nse-pr/` (`Bc` corporate actions and slim market-cap tables).
- **OPT_A1 frozen** before any option-derived number existed.
  - Primary: ranking IC gain over STACK.
  - Secondary: an implied-volatility-scaled range against the R1 favoured cell.

## Not done (owner decisions)

- No purchase or vendor contact (item 7).
- Collection from any non-NSE site beyond public documentation pages (items 4, 5, 8 and 9) is not yet started. AMFI and NSDL are official public portals; GDELT is open data. Each would be a paced, single-user collection under the same conduct.
