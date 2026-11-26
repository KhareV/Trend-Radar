# Net share issuance as a ranking input: outcome-blind decision · 25 November 2026

## Owner verdict: STOP. No preregistration.

**The gate that failed: plausible precision against the external evidence.**
- **Measured test size:** 209 origins have at least 40 usable stocks, from 2022-10-24.
- **Detectable increment:** the original v11 ranking rule needs a true incremental IC of about **0.014–0.019** for 80% power. An increment exactly at the +0.010 margin passes at most **50%** of the time.
- **External evidence for the test era:** the only India series with this definition is Global Factor Data's `chcsho_12m`. Its low-minus-high issuance spread is **−0.17% a month (95% CI −0.85 to +0.52) for 2013–2025**. That is no evidence of a positive premium at all.
- **Earlier evidence:** the positive evidence is pre-2013 (vw_cap +0.69% a month, t 1.9; equal-weighted t 0.4). The Sehgal–Pandey abstract (BSE 500, 1995–2012) also falls in that window.

**A second limit:** the exchange gives no usable share counts before the September 2021 quarter. 176 of the 407 exposed origins (2019-01 to 2022-06) have no feature.

**Data checks passed:**
- **Vintages:** daily and quarterly have exchange timestamps.
- **Coverage:** 69–96% within the covered regimes.
- **Corporate-action handling:** daily counts are clean. Quarter-end counts agree with the daily counts exactly in 80.1% of overlapping pairs and within 0.1% in 93.0%. 2.4% differ by more than 5%: split timing, plus one persistent unexplained case.

**Everything below is outcome-blind:** no issuance forward return, live outcome or label was read.

**Labels:**
- **[OBS]**: observed on files, with path and hash;
- **[ABSTRACT]**: from an abstract only;
- **[DATA]**: verified in downloaded data or code;
- **[ASSUMP]**: an assumption.

**Inputs used:**
- `NEXT_SOURCE_MF_AND_ISSUANCE_20261125.md` and its probes;
- the corrected `POINT_COMBO_C1_20261125.md` (C1 treated as finished);
- `SHP_A1_AND_RANGE_IV_SHADOW_20261125.md`, `OPT_A1_20261125.md` (results `54bee0d9…`), `AGG_ALL_SIGNALS_A1_20261125.md`;
- `CORPORATE_ACTION_RECONCILIATION_20261125.md`, the v2 freeze (`2414b82a…`);
- `docs/forecasting/preregistration-long-v11-earnings.json` and its v15 restatement.

`TrendRadar_Sol_Continuation.md` is absent. The mutual-fund study stays parked.

## 1. External evidence

| Source | Universe, years, size | Issuance definition | Publication lag | Horizon, comparator | Effect (published units) | Uncertainty | Verified how |
|---|---|---|---|---|---|---|---|
| Sehgal & Pandey (2013), *Management and Labour Studies* 38(4):505–515, [DOI 10.1177/0258042X13514888](https://journals.sagepub.com/doi/10.1177/0258042X13514888) | BSE 500, 1995–2012 | "Net stock issues" (formula not seen) | Not seen | "Post-event returns", controlling for size, value and momentum (Fama–French) | **Negative** relation between net issues and later returns | Not available | **[ABSTRACT]** only ([EconPapers](https://econpapers.repec.org/RePEc:sae:manlab:v:38:y:2013:i:4:p:505-515)); SAGE full text refused automated access (HTTP 403) |
| Global Factor Data (Jensen–Kelly–Pedersen), India `chcsho_12m` factor ([manifest](https://jkpfactors-data.s3.amazonaws.com/public/availability.json), Last-Modified 2026-08-04) | Indian stocks in the JKP dataset, 1989-09 to 2025-12; median 476–617 stocks; thinnest leg median 31–89 | `chcsho_12m = (shares·adjfct)/lag12(shares·adjfct) − 1`; split-adjusted 12-month change (`market_chars.sas`, line 148) | Market-based monthly shares; no accounting lag | 1-month return of low-minus-high issuance portfolios (`direction` = −1); no other control | % a month: **1995–2012** vw_cap +0.686 (t 1.88), vw +0.993 (t 2.05), ew +0.129 (t 0.41). **2013–2025** vw_cap **−0.168** (t −0.48), vw −0.163, ew −0.092. **2019–2025** vw_cap +0.213 (t 0.95) | vw_cap 95% (Newey–West, 6 lags): 1995–2012 [−0.03, +1.40]; **2013–2025 [−0.85, +0.52]**; 2019–2025 [−0.23, +0.65] | **[DATA]**: series downloaded and recomputed. Portfolio rules (terciles, capped value weights, size breakpoints) per the JKP documentation **[ASSUMP]**, not re-derived |
| Pontiff & Woodgate (2008), as catalogued in JKP `Factor Details.xlsx` | US, 1970–2003 | Net stock issues | n/a | n/a | Original t-statistic −6.72 as recorded by JKP | n/a | **[DATA]**, catalogue row only; the paper itself was not read |

**Evidence for the mechanism:**
- a pre-2013 India spread in value-weighted portfolios;
- the US original;
- the Sehgal–Pandey abstract's direction.

**Evidence against:**
- the 2013–2025 India spread is negative and centred near zero in every weighting;
- the equal-weighted spread was weak even before 2013;
- Sehgal and Pandey note that **large and low-P/B firms issue more**, so the signal is entangled with size and value;
- in this sample the largest issuance events are strategic transactions. RBL Bank's preferential allotment to an acquirer came with an open offer, so issuance and control premium coincide.

**Units:** a portfolio spread, a regression slope, a standalone rank IC and an IC increment over STACK are different quantities. **None was converted to another.**

## 2. Exact origin reconciliation **[OBS]**

**Output:** one row per exposed origin is in `private-data/research/issuance-decision-20261125/origins.csv` (`fc70f0d9…`; 407 rows). It holds eligible and usable counts, the source for each end, the as-of ranges, the fresh share, and the unresolved and conflict counts. Per-stock rows are in `rows.csv.gz` (`dc4c21c5…`).

**Availability rules:**
- **DAILY:** the exchange PR zip's MCAP table.
  - Posting times: Last-Modified 2026-07-31 11:19:04 UTC, 2026-08-19 11:06:04 UTC and 2026-11-20 11:05:04 UTC, i.e. 16:35–16:49 IST the same day.
  - An origin uses the file of the latest session **strictly before** it. Historical posting times are an **[ASSUMP]** of the same schedule.
- **QTR:** the exchange shareholding XBRL total (raw kept for 7,515 filings).
  - Available from the exchange `broadcastDate` of the latest broadcast for that period that falls before the cutoff; never the quarter end.
  - For 2021 periods the broadcastDate is a **January 2022 batch re-broadcast** (e.g. RBLBANK Sep-2021: submitted 12 Oct 2021, broadcast 06 Jan 2022 21:06:51). That is later than the original, so conservative.
- **Old end:** the count as of the date 365 days before the current end's as-of date: a daily file at or before it, else the quarter-end filing within ±46 days that was broadcast by the cutoff.
- **Source priority:** DAILY whenever a daily file exists for that end.

| Regime | Origins | Window | Usable stocks (mean share of roster) | Fresh observation (share of usable) | Origins with ≥ 40 usable |
|---|---|---|---|---|---|
| NONE: no usable count | 176 | 2019-01-07 to 2022-06-06 | 0 | n/a | 0 |
| QTR_QTR | 89 | 2022-01-10 to 2024-01-29 | 69.1% | 9.4% | **67** (from 2022-10-24) |
| BRIDGE (daily now, quarterly a year earlier) | 52 | 2024-02-05 to 2025-01-27 | 94.9% | 5.4% | **52** |
| DAILY_DAILY | 90 | 2025-02-03 to 2026-10-19 | 96.1% | 3.4% | **90** |
| **Total** | **407** | | 46,518 usable of 95,927 issued rows | | **209** |

**Boundary rows:**

| Origin | Usable / eligible | Current end | Old end |
|---|---|---|---|
| 2022-01-10 | 3 / 236 | Quarterly, as of 2021-09-30 to 2021-12-31 | Absent for 214 stocks |
| 2022-10-17 | 30 / 232 | n/a | n/a |
| 2022-10-24 | 184 / 232 | n/a | Quarterly, as of 2021-06-30 to 2021-09-30 |
| 2024-02-05 | 233 / 243 | Daily, file 2024-02-02 | Quarterly, as of 2022-12-31 |
| 2025-02-03 | 226 / 230 | Daily, file 2025-01-31 | Daily, file 2024-02-01 |

**Reconciliation with the earlier figures:**
- **"89 daily origins"** (probe, 252-session look-back, first 2025-02-10) becomes **90** under the 365-day look-back (first 2025-02-03).
- **"74 quarterly origins"** counted every origin from 2022-09 to 2024-01 at 82.6% mean coverage, using the master `date` field. The exact rule gives 89 QTR_QTR origins, **67 of them with ≥ 40 usable stocks**.
- **The bridge (52 origins)** was implicit before.
- **"≈ 215"** becomes **209 origins with ≥ 40 usable stocks** (231 with at least one).

**How the first daily year is bridged:** for origins from 2024-02 to 2025-01, the current count is daily and the old count is the quarter-end filing about a year earlier, broadcast by the cutoff. Daily-to-daily starts only on 2025-02-03, once a daily file exists a year back.

**Staleness:** some quarterly current ends are old; the current as-of date can trail the origin by up to about 10 months where later filings lack a parsed total.

## 3. Older official history **[OBS]**

**Sample** (preselected across sectors, including an identity change and a roster exit):
- RBLBANK (bank);
- ANGELONE (broker; formerly ANGELBRKG);
- HDFC (housing finance; merged into HDFCBANK in 2023, left the roster);
- TATASTEEL (metals);
- INFY (IT).

| Source | Total shares outstanding | Permanent identity | Original timestamp / first-seen | Recoverable vintage | Coverage |
|---|---|---|---|---|---|
| Exchange quarterly shareholding XBRL (`corporate-share-holdings-master`) | Yes (`NumberOfFullyPaidUpEquityShares`, total context) | Symbol + ISIN in the master record | `broadcastDate` (2021 periods: batch re-broadcast, conservative) | The XBRL fetched now; revisions flagged | **Quarterly from the Sep-2021 period only.** A dated request for 2016–2020 (RBLBANK) returns `[]`. Across the store, master `date` years 2015–2020 hold 9–37 filings a year, all broadcast 2022 or later. |
| Exchange-hosted annual reports (`annual-reports` API) | Yes, once a year (fiscal year end) | Symbol in the listing | `disseminationDateTime` for only some years | The archived file; server Last-Modified can be a re-upload | RBLBANK 11 reports (2015-16 to 2025-26), **5** with a dissemination time; HDFC 13 (8); TATASTEEL 17 (9); INFY 17 (8); ANGELONE 6 (3, listed from 2020) |

**Annual vs quarterly:**
- **Annual:** coverage reaches 2009–2012 for the older issuers, but counts are fiscal-year-end only and appear about 4–5 months later. Timestamps exist for roughly half the years.
- **Quarterly:** only from late 2021.
- **Bulk build:** not worth doing. The annual route cannot supply a 12-month change that is both current and dated for most pre-2021 origins.

## 4. Does the feature measure issuance? **[OBS]**

**Quarterly vs daily on overlapping dates:** 2,332 pairs (quarter-end XBRL total vs the exchange issue size on the last daily file at or before the quarter end; periods 2024-03-31 to 2025-03-31; `overlap_reconciliation.csv` `25f824cc…`):

| Agreement | Share of pairs |
|---|---|
| Exact | 80.1% |
| Within 0.1% | 93.0% |
| Within 1% | 94.4% |
| Quarterly above daily | 3.0% |
| Quarterly below daily | 5.3% (allotted shares not yet in the exchange count, or the reverse) |
| Beyond 5% | 56 pairs (2.4%) |

**The 56 pairs beyond 5%:**
- **PERSISTENT 2024-03-31:** quarterly 77,025,000 vs daily 154,050,000, ratio 0.5. A split at the quarter boundary is reported pre-split in the filing.
- **HINDPETRO 2024-06-30:** ratio 0.667, a bonus at the boundary.
- **PAISALO:** ratio about 0.70 in five consecutive quarters, a persistent difference **not explained here** (for example, a share class or the total context the parser selects).
- **BSE 2024-09-30:** ratio 0.77.

**The 58 previously flagged conflict rows = 2 distinct corporate actions.** In both, the observed re-basing is right and the Bc parse under-counts:
- **BAJFINANCE, June 2025** (53 rows): a combined split and bonus. Bc parsed ×5; the observed re-basing on 2025-06-16 is ×10.
- **NAZARA, September 2025** (5 rows): Bc ×2; the re-basing on 2025-09-26 is ×4.

**RBLBANK** (exchange announcements, held store):

| Date | Event |
|---|---|
| 2 Jul 2025 and 14 Oct 2025 | Exchange news-verification queries on Emirates NBD reports. The 2 Jul report (a minority stake) was denied. These are the earliest records in the store. |
| 2 Apr 2026 20:15 | RBI approval |
| 15 May 2026 19:29 | All approvals, press release |
| 22 Apr – 5 Jun 2026 | Open-offer documents |
| **18 Jun 2026 11:09** | **Allotment** of preferential shares |
| **31 Jul 2026 PR file** | **First change in the exchange count:** 619,423,213 → 1,548,558,033, price ₹378.05 → ₹375.50. That is **6 weeks after allotment and about 9 months after the first public report.** |

**ANGELONE:**

| Date | Event |
|---|---|
| 15 Jan 2026 18:34 | Board approves a 10-for-1 sub-division |
| 18 Feb 2026 21:38 | Record date announced: 26 Feb 2026 |
| **26 Feb 2026 file** | **Re-based:** 90,839,339 → 908,393,390, price ₹2,489.90 → ₹246.50 |

The exchange Bc file has **no** row for this split. The continuity test catches it.

**Other corporate-action notes:**
- **Delayed notices:** the exchange count lags allotment by weeks. Quarterly totals can straddle a split.
- **Mergers:** these enter as issuance, by design.
- **Rights issues:** these enter as issuance, by design.
- **Fiscal-year denominators:** they matter only for the annual-report route, which is not used.

**Frozen treatment of unresolved events:** a row is **missing** in either of two cases. Together they cost **366 rows (0.8% of otherwise usable rows)**.
- **(a)** A quarterly span whose raw ratio is within 3% of a standard split or bonus ratio, with no Bc or re-basing signal: 309 rows.
- **(b)** A same-day Bc/re-basing disagreement: 57 rows, a conservative choice even though both events resolve correctly.

**Overlap with actual market capitalisation:** mean within-origin Spearman **−0.072** against log market cap from the same daily file (142 origins). The earlier "size" comparison of +0.024 used log traded value, a measure of trading activity.

**Distribution:**

| Share of usable rows | Value |
|---|---|
| Non-zero (\|x\| > 0.1%) | 34.9% |
| Tied in the zero band | **65.1%** |
| Negative (buybacks) | 2.7% |
| Share of total \|x\| held by the top 5% of rows | **68.7%** (concentrated events) |

## 5. Provenance traces **[OBS]**

**Success: RBLBANK, daily, 2026.**
- **Source:** exchange `PR310726.zip` → `MCAP31072026.csv` row `RBLBANK,EQ,1548558033,375.5`. Archive Last-Modified 2026-07-31 11:19:04 UTC (16:49 IST). The held copy is `nse-fo-pr-raw/pr/2026-07-31.zip`.
- **Previous file:** `RBLBANK,EQ,619423213,378.05`, no re-basing.
- **Identity:** RBLBANK → identity 3463.
- **First eligible origin:** 2026-08-03.
- **Old end:** the daily file of 2025-07-31 (609,009,791).
- **Feature:** x = log(1,548,558,033 / 609,009,791) = 0.933.
- **Dated primary documents:** the allotment notice of 18 Jun 2026 11:09 IST precedes the count change.
- **Every element** has a dated official record and a recoverable file.

**Failure: RBLBANK before the September 2021 quarter.**
- The exchange shareholding endpoint returns `[]` for 2016–2020, so there is no quarterly count.
- The annual report for FY2016-17 holds the content: 375,203,136 shares at 31 Mar 2017 (p. 50 distribution table). Its listing dissemination time is 05-AUG-2017 17:05:01.
- **But the archived file's Last-Modified is 21 Jan 2019 10:41 UTC, a re-upload**, so the 2017 vintage cannot be proven byte-for-byte.
- FY2017-18 states paid-up capital ₹4,196,675,470 (419,667,547 shares), disseminated 07-AUG-2018 17:00:26.
- An annual 12-month change for mid-2018 would be log(419.67 / 375.20) = 0.112. It would be usable only from about 13 Aug 2018, more than four months after the fiscal year end, and could not be refreshed for another year.

## 6. What a test would have to show; power **[ASSUMP: comparator diagnostics only]**

**Target:** the within-origin Spearman IC of (baseline + issuance) minus the baseline, from the next regular open to the 20th regular close, on the as-of liquid-250 roster.

**How the margin enters the v11 rule** (`preregistration-long-v11-earnings.json`, `decision_rule`), quoted:
> PROMISING_UNCONFIRMED only if (1) mean paired IC difference ≥ +0.010; (2) conservative stack p < 0.025 AND the size gate passes; (3) share of matched origins with a positive difference > 0.55; (4) positive in ≥ 60% of calendar years. FUTILE if the one-sided 95% upper block-bootstrap bound of the mean difference is below +0.010.

**So the margin enters twice:**
- as a **point-estimate threshold** for PROMISING;
- as the **futility bound**.

It is not a required lower bound. A lower bound above +0.010 is a stricter, separate standard, tabulated for reference.

**Scenarios** (`power.csv` `6e8f5b70…`; normal approximation, one-sided 2.5%):
- **σ_eff:** from OPT_A1's gain interval (SE 0.00296 at 407 origins) or SHP_A1's (SE 0.00459 at 251).
- **Conservative-p inflation k:** 1.0 or 1.35 (A1's IC p implies 1.35; OPT_A1's top-20 p implies 1.21).
- **Quarterly-repeat design effect:** 1.5 on the 67 quarterly origins.
- **The v11 power is an upper bound:** conditions (3) and (4) are ignored.
- **Ties and concentration:** these (65% at zero; the top 5% of rows carry 69% of |x|) are inside the σ range only as an assumption.

| Origins (effective) | σ source, k | SE | MDE₈₀ reject 0 | MDE₈₀ v11 PROMISING | MDE₈₀ lower bound > 0.010 | P(v11) at δ = 0.004 / 0.010 / 0.015 | P(FUTILE) at δ = 0.004 |
|---|---|---|---|---|---|---|---|
| 90 daily only (90) | OPT, 1.0 | 0.0063 | 0.018 | 0.018 | 0.028 | 0.09 / 0.36 / 0.66 | 0.25 |
| 90 daily only (90) | SHP, 1.35 | 0.0077 | 0.027 | 0.027 | 0.037 | 0.02 / 0.09 / 0.25 | 0.19 |
| **209 actual mixed (187)** | **OPT, 1.0** | **0.0044** | **0.012** | **0.014** | **0.022** | **0.09 / 0.50 / 0.87** | **0.39** |
| **209 actual mixed (187)** | **SHP, 1.35** | **0.0053** | **0.019** | **0.019** | **0.029** | **0.03 / 0.22 / 0.57** | **0.30** |
| 407, if the history existed | OPT, 1.0 | 0.0030 | 0.008 | 0.013 | 0.018 | 0.02 / 0.50 / 0.95 | 0.65 |
| 407, if the history existed | SHP, 1.35 | 0.0036 | 0.013 | 0.013 | 0.023 | 0.05 / 0.50 / 0.92 | 0.51 |

**Reading:**
- Even with full history, an increment equal to the margin is called PROMISING only half the time.
- At the actual 209 origins, an increment of 0.004 is most likely to end NOT_SUPPORTED (neither promising nor futile).
- The prior families' +0.004 is **not** used as a ceiling here. The scenarios span δ from 0 to 0.030.

## 7. Decision

**STOP: no preregistration draft.**

**The gate that failed: plausible precision versus external evidence.**
- At the actual 209 origins, the v11 rule detects only true increments of **0.014–0.019 IC** (80% power).
- The only India evidence in the test era (GFD 2013–2025) does not show a positive issuance premium: −0.17% a month, CI [−0.85, +0.52].
- The pre-2013 positive evidence is outside the test window and weak under equal weighting.
- **The history gate is part of the failure:** 176 of 407 origins have no usable exchange count. The exchange exposes no pre-2021 quarterly filings, and the annual route is stale and partly undated.

**Gates that passed:**
- **Vintages:** daily and quarterly are timestamped.
- **Coverage:** 69–96% inside the covered regimes.
- **Corporate actions:** two independent signals; 0.8% of rows frozen to missing.

**Smallest obtainable observations that would change the decision:**
1. **An India estimate in the test era** with a 95% lower bound above zero for the low-minus-high issuance spread, among liquid or large stocks. A future GFD release or a full-text replication covering 2013 onward would do. This is the decisive one: without it, more history only buys precision for an effect the evidence does not support.
2. **An official, timestamped pre-2021 quarterly share-count series.** Exchange XBRL broadcast before 2022, if retrievable by record ID, or the BSE filing archive, which is outside current permissions, would add about 150–170 origins. The v11 MDE would fall to about 0.012–0.014. This is necessary for a decisive historical test, but not sufficient without (1).
3. **Otherwise:** only a forward-only record (fresh origins) could test it. At about 50 origins a year, that means 5 or more years.

## 8. Registry wording corrected (25 Nov 2026)

**Point-forecasting limits:**
- `AGG_ALL_SIGNALS_A1_20261125.md`: "out of reach whichever way" and "retired as unattainable on held data" are now scoped to that design.
- The CLAUDE.md A1 entry ("broad point target unattainable") is scoped the same way.
- `DATA_GAPS_AND_SOURCES_20261125.md` ("Point MAE is closed") is scoped.
- The A1 row of the `NEXT_SOURCE_MF_AND_ISSUANCE_20261125.md` evidence map is scoped.
- In the memory note, "unattainable" became "not reached with that design".

The C1 bound remains a bound on its stated class only.

**The +0.004 ceiling:** four sentences in `NEXT_SOURCE_MF_AND_ISSUANCE_20261125.md` and the CLAUDE.md next-source entry now say that prior families' increments (≤ 0.004) are context, not a ceiling for an untested signal.

## 9. Artifacts

**Output folder:** `private-data/research/issuance-decision-20261125/`, with `MANIFEST.sha256`:

| File | sha256 (16 hex) |
|---|---|
| `origins.csv` | `fc70f0d9b764b641` |
| `rows.csv.gz` | `dc4c21c574c75c7e` |
| `summary.json` | `85445535ebe3e09b` |
| `overlap_reconciliation.csv` | `25f824cce779c82a` |
| `power.csv` | `6e8f5b70d9820123` |
| `external/` GFD India files: vw_cap | `9331a2dd…` |
| `external/` GFD India files: vw | `4f6f1c1e…` |
| `external/` GFD India files: ew | `d31f0c93…` |
| `external/` GFD India files: portfolios | `32b72eba…` |
| `external/` manifest | `3a5647ad…` |
| `external/` `market_chars.sas` | `0399109c…` |
| `external/` `Factor Details.xlsx` | `4c579e4d…` |
| `annual-reports/` RBL FY2016-17 | `059890e7…` |
| `annual-reports/` RBL FY2017-18 | `f75b6f75…` |
| `annual-reports/` listings for 5 issuers | n/a |

**Tools:**
- `tools/personal/issuance_decision_20261125.py` (`bd3c2d28…`; it reuses `issuance_probe_20261125.py`'s loaders);
- `tools/personal/issuance_power_20261125.py` (`e5a17bdb…`).

**Network use:**
- the GFD manifest and five series;
- JKP code and catalogue files (GitHub);
- RePEc pages, and SAGE (refused);
- NSE: one annual-report listing per issuer for 5 issuers, one dated shareholding query, two annual-report downloads, and three PR HEAD requests (paced, honest user agent, no 401/403/429).

**Unchanged:** the website, models, the frozen benchmark, both prospective journals and the Friday scheduler. Contract `52674dd5…`, RANGE_IV_v1 registration `dbd0e44a…`, plist `c1ba374d…`.
