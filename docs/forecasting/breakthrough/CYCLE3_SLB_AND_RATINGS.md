# Cycle 3: securities lending and credit ratings · 25 Nov 2026

**Neither source changes the forecast as tested.** *(Corrected in the closure audit of 25 Nov 2026: this line first said "checked end to end". Only one SLB feature was tested, and the rating census measured unknown direction, not the absence of adverse actions. See below and `CLOSURE_AUDIT_20261125.md`.)*
- **Securities lending:** dense and genuinely new. The one feature tested (the open-position ratio) is redundant with the options-informed ranking: **FUTILE** under the frozen v11 rule. Fee-based features are **untested**.
- **Credit-rating disclosures:** for 89% of disclosures the direction is not readable from metadata, so the number of adverse actions is **unknown**. Only 6 are identified.

## Securities lending (SLB)

**Source:** NSE public SLBS archives, resolved through the reports API `/api/daily-reports?key=SLBS`:
- `archives/slbs/bhavcopy/SLBM_BC_ddmmyyyy.DAT`: lending trades with a **per-share lending price (fee)**, open/high/low/close, quantity and value;
- `archives/slbs/open_pos/slb_openpos_ddmmyyyy.csv`: outstanding lent quantity by series.

The fee field exists back to 2016 or earlier. The lending-price file for borrowing participants is not public (NSE Clearing circular CMPT38684).

**Census (outcome-blind):** files for the session before each of the 407 benchmark origins (814/814 retrieved, sha256 in `nse-slb/manifest.json` d17ef60d…, 10 MB).

| Measure | Coverage of issued rows |
|---|---|
| Open position | **70.8%** (2019: 63% → 2026: 77%) |
| Traded fee | **20.4%** (17–27% by year) |

**SLB_A1 pilot** (protocol `859d3925c26c8d8e…`, frozen before outcomes; mirrors the margin-funding pilot):
- **Overlay:** short interest (outstanding lent quantity ÷ median 20-session traded quantity), with a fixed negative sign and 0.20 weight, on the OPT_A1 rank comparator.

| Measure | Value |
|---|---|
| Comparator IC | 0.0546 |
| Candidate IC | 0.0567 |
| Gain | **+0.0021** [−0.0009, +0.0056], p 0.113 |
| One-sided 95% upper bound | 0.0050 < 0.010, so **FUTILE** |
| Positive origins | 56.5% |
| Positive years | 50% (−0.002 in 2019–22; +0.002 to +0.007 in 2023–26) |
| Univariate −SI IC on covered rows | **+0.020** [0.002, 0.041], p 0.032: the hypothesis direction holds |
| Top-20 change | +0.086 pp [−0.032, +0.210] |

**Scope of the test:** only the short-interest ratio (outstanding lent quantity ÷ median traded quantity) was tested. The lending fee (level, change, spikes), lending volume and recall/foreclosure data were **not** tested. The fee is present on only 20.4% of rows.

**Reading:** heavily borrowed stocks do underperform, but the options-informed ranking already carries most of that information. The recent-years improvement is a hypothesis for fresh data, not a result. Under the protocol, no sign, weight or window is retuned.

## Credit-rating disclosures (SEBI LODR Reg 30, held NSE announcements)

**What the held store contains (2020–2026, store issuers):** 4,392 rating disclosures from 390 issuers.

| Class | Count |
|---|---|
| Unclassified (bare "intimation of credit rating"; the action is only in the attached PDF) | **3,907 (89%)** |
| Upgrades | 153 |
| Reaffirmations | 281 |
| Downgrades, negative watches and negative outlooks combined | **6** |
| Withdrawals | 44 |
| Positive-outlook revisions | 1 |
| **Total** | **4,392** |

**Reach on the benchmark rows (28 days before the cutoff):**
- **Adverse actions:** 0.0125% of rows, so the 2 pp-cap point bound is **0.00025 pp**.
- **All non-reaffirmation disclosures:** 7.2% of rows (bound 0.14 pp). These are mostly bare intimations of unknown direction.

**Reading the counts:** 3,907 disclosures (89%) have unknown direction, so "6 adverse" is a lower bound on identified adverse actions, not a count. The 0.00025 pp bound applies only to the identified 6. If every unknown-direction disclosure were adverse, the 2 pp-cap bound would be the 0.14 pp "any non-reaffirmation" figure. The keyword classifier was not validated by hand reading.

**Decision: PARKED.** Direction requires reading attachment PDFs (the CALLX_E1 extraction problem), and liquid-250 issuers rarely face adverse actions. Reopen only as a specialist downside study for lower-rated issuers, with a verified attachment-reading method.

## Artifacts

- **Tools:** `tools/personal/slb_census_20261125.py`, `tools/personal/slb_a1.py`, `tools/personal/rating_census_20261125.py`
- **Outputs:** `research/nse-slb/` (raw files, manifest, reach.csv), `research/slb-a1/` (protocol, results), `research/rating-census-20261125/`

## Reopen conditions (closure audit, 25 Nov 2026)

Neither pilot reopens automatically. A new study needs all three of the following, recorded before any outcome is read:
1. a **specific new input or mechanism**;
2. **outcome-blind** coverage and provenance (first-publication timestamps);
3. **power** for the stated margin.

What would qualify:
- **SLB:** a fee-based mechanism, e.g. fee spikes or recalls as borrowing-stress events, measured first for its timing and reach on the liquid-250. Rerunning the open-position ratio with a different weight or sign does not qualify.
- **Ratings:** a verified attachment-reading method (accuracy measured on a hand-read sample) that recovers direction for the 89% unknown, followed by a count of adverse actions on liquid-250 rows.
