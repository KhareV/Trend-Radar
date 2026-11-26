# Coverage and recoverability audit · 25 November 2026

**Status:** outcome-blind. The audit reads bar presence, identifiers, traded value and the replay's own eligibility rule. It computes or reads no return, outcome or forecast value. Saved forecast files are opened only for their row lists.

**Not touched:**
- the live confirmation stream;
- the retired four-arm family;
- the saved replay-v18b forecasts (read only; no prediction was rebuilt).

| Item | Value |
|---|---|
| Script | `tools/personal/coverage_audit_20261125.py` (sha256 `2d6ebc57…`) |
| Command | `backend/.venv312/bin/python tools/personal/coverage_audit_20261125.py` |
| Output | `private-data/research/coverage-audit-20261125/coverage-audit.json` (sha256 `6c1c744d…`) |
| Inputs | the digests in `RESEARCH_RECEIPT_BASELINE_RECON_20261125.md` |

The inputs are the bhavcopy archive (4,703 usable daily files), the NSE masters and the saved generation manifests. The bhavcopy files give 4,134 exchange identities; 2,260 of them are kept in the exchange-adjusted archive panel.

## Method

**Origins:** the 407 exposed weekly origins, 2019-01-07 to 2026-10-19.

**Rosters:** the strict roster used by the baseline reconciliation (`pitroster` on the exchange archive, at least 120 observed sessions):
- BROAD: the top 700 by as-of traded value;
- LIQUID: the top 250.

**Chain:** every roster stock-date is walked down this chain:
1. roster;
2. identity matched (a symbol of the exchange identity is a store ticker);
3. present in the price store at the cutoff;
4. sufficient inputs at the cutoff (the replay's eligibility);
5. saved prediction.

**Demonstrably recoverable:** a stock-date counts only if both hold:
- **Cutoff:** the exchange-archive panel (`bhavpanel.build_panel`, exchange-adjusted, including later-delisted names) passes the replay's own as-of eligibility rule (`panelfeat.compute`: at least 250 of 253 bars, 63-day median traded value of at least ₹1 crore, no |daily simple return| above 35% in the window, all price features finite).
- **Path:** the entry bar (t+1) and the exit bar (t+20) exist in the archive. This is a presence check, not a value check.

**Rebuilt rows:** any forecast rebuilt for these rows is a **HISTORICAL REPLAY** on a different price basis:
- exchange close/prevclose chain, split-signature neutralised;
- sector label unknown, filled neutral as the replay already does for that column;
- delivery taken from the held MTO archive, which is keyed by symbol.

The saved forecasts stay immutable.

## Chain totals (stock-dates over 407 origins; mean per origin in brackets)

| Step | BROAD | LIQUID |
|---|---|---|
| Eligible roster | 278,851 (685.1) | 100,501 (246.9) |
| Identity matched to a store ticker | 159,441 (391.7) | 89,150 (219.0) |
| Present in the price store at the cutoff | 158,627 (389.7) | 88,661 (217.8) |
| Sufficient inputs at the cutoff | 152,058 (373.6) | 86,959 (213.7) |
| Saved prediction | 152,058 (373.6) | 86,958 (213.7) |

- The saved-prediction counts equal the baseline dataset's strict rows exactly (152,058 and 86,958).
- **Per-origin current share:** BROAD median 55.2% (range 41.3–65.2%); LIQUID median 87.4% (range 74.8–96.7%).
- **Direction of the other step:** saved rows outside the strict roster number 7,301 in BROAD:
  - 7,213 are store names below the exchange rank or with short exchange history;
  - 88 have no exchange identity trading at the origin, and the held records do not explain them.

  In LIQUID there are 14,792 such rows. All are names inside the store's own top-250 cut but ranked 250th or lower in the whole market: a population difference, not missing data.

## Losses by cause (stock-dates; unique issuers in brackets)

An issuer can fall in several causes on different dates.

| Cause | Evidence | BROAD | LIQUID |
|---|---|---|---|
| **True missing history in the store**, still listed | No symbol of the identity is a store ticker; identity trades to the end of the archive and is in the current EQ master | 101,702 (893) | 6,955 (159) |
| **True missing history in the store**, not in the current EQ master | Delisted, merged, or moved series | 17,708 (166) | 4,396 (55) |
| Store ticker is a former symbol | The store holds the identity under a symbol with no bars at the cutoff (e.g. ICICIPRULI.NS, now ICICILIFE) | 786 (2) | 489 (2) |
| Other symbol alias | An earlier symbol is the store ticker (e.g. HEG/HEGAM demerger, 2026) | 28 (2) | 0 |
| Unjoined rename (same ISIN as a store name, streams never joined) | ISIN links | 0 | 0 |
| Corporate-action break in the store series only | Store window has a >35% daily move the exchange series lacks (TMPV.NS, the provider's history for TATAMOTORS, Mar 2020) | 53 (1) | 53 (1) |
| Break in both series | A genuine large move excluded by the replay's rule (e.g. INDUSINDBK, Apr 2020) | 487 (11) | 422 (10) |
| Insufficient lookback | Fewer than 250 of 253 bars in the exchange archive too: recent listings (e.g. HDFCAMC 2019, IRCTC 2020) | 3,644 (147) | 1,206 (62) |
| Store short history, archive sufficient | Provider depth | 4 (3) | 0 |
| Below the replay's traded-value rule | Store 63-day median below ₹1 crore although in the exchange top 700 | 2,312 (77) | 0 |
| Feature input missing at a lookback boundary | e.g. SWIGGY, Nov 2025 | 69 (68) | 21 (21) |
| Eligible but outside the saved universe's own top-250 cut | VIJAYA | 0 | 1 (1) |
| Unexplained by the held records | Saved rows with no trading exchange identity (above) | 88 store rows | 0 |

**Not-in-master names, terminal evidence** (BROAD stock-dates):
- 9,491 stopped trading with **no record in the held masters**. Example: HDFC Ltd, last bar 2023-07-12, merged into HDFC Bank. The held `delisted.csv` lists delistings, not amalgamations.
- 7,367 still trade but are absent from the current EQ master (other series).
- 748 continue under another identity with the same ISIN.
- 102 have a delisting record.

**By liquidity band** (BROAD rank at the origin; current share of the roster):

| Band | Stock-dates | Current share | Outside the store |
|---|---|---|---|
| Rank 1–100 | 40,391 | 94.0% | 1,641 |
| Rank 101–250 | 60,110 | 81.5% | 9,710 |
| Rank 251–500 | 99,089 | 49.1% | 48,284 |
| Rank 501–700 | 79,261 | 20.7% | 59,775 |

**By listing age** (current share):

| Listing age | BROAD | LIQUID |
|---|---|---|
| Under 1 year | 0% | 0.2% (the 250-bar rule) |
| 1–3 years | 46% | 81% |
| 3–5 years | 49% | 85% |
| 5 years or more | 51% | 88% |
| Listed before the archive starts | 61% | 89% |

**By year** (current share):

| Year | BROAD | LIQUID |
|---|---|---|
| 2019 | 43% | 77% |
| 2020 | 46% | 80% |
| 2021 | 51% | 85% |
| 2022 | 54% | 86% |
| 2023 | 58% | 91% |
| 2024 | 60% | 93% |
| 2025 | 63% | 93% |
| 2026 | 63% | 89% |

The early-year shortfall is the signature of a store built from today's constituents (survivorship). Per-origin cause counts are in `per_origin[].categories`.

## Representative traces (identifiers, bars, basis, terminal evidence)

| Name | Origin | What the records show | Recovery |
|---|---|---|---|
| HDFC (INE001A01036) | 2019-01-07, rank 9 | Archive 2007-09-17 to 2023-07-12, 253/253 bars, no break; not in the store; no delisting record (merger) | Exchange replay; terminal proceeds unknown only for origins within 20 sessions of 2023-07-12 |
| REL / RELINFRA (INE036A01016) | 2019-01-07, rank 60 | Listed today; the symbol change is joined; never in the store | Exchange replay |
| ICICIPRULI / ICICILIFE (INE726G01019) | 2019-12-30, rank 60 | Store ticker ICICIPRULI.NS has 0 bars in the window; the archive has 253 | Exchange replay, or a store ticker-map repair |
| TATAMOTORS / TMPV (two ISINs) | 2020-03-09, rank 5 | Store's TMPV.NS history carries a >35% jump in the window; the exchange series does not | Exchange replay |
| INDUSINDBK | 2020-04-13, rank 4 | A >35% daily move in both series | Excluded by rule; unresolved |
| HDFCAMC, IRCTC | 2019, 2020 | 247 and 131 archive bars: recent listings | Unresolved (lookback) |

## The 399 / 397 scored-date counts, explained

The strict baseline builds its matured-history comparator only from the strict rows of the saved origins, beginning 2019-01-07. A date is scored only once at least 1,000 matured rows exist.
- **ALL:** about 375 rows per date, so the first 8 origins (2019-01-07 to 2019-02-25) lack 1,000 matured rows: 407 − 8 = **399**.
- **TOP250:** about 214 rows per date, so 10 origins (to 2019-03-11) are dropped: **397**.
- No date was dropped for having fewer than 40 strict rows.
- The published 407 used an expanding pool from 2012, so it had no such warm-up.

## Coverage now, demonstrably recoverable, and unresolved

| Universe | Roster stock-dates | Current (saved prediction) | Demonstrably recoverable from held data | Unresolved |
|---|---|---|---|---|
| **BROAD** (top 700) | 278,851 | **152,058 (54.5%)**, 482 issuers | **101,033 (36.2%)**, 955 issuers | **25,760 (9.2%)**, see below |
| **LIQUID** (top 250) | 100,501 | **86,958 (86.5%)**, 395 issuers | **10,923 (10.9%)**, 201 issuers | **2,620 (2.6%)**, see below |

**Recoverable** means historical-replay rows on the exchange-adjusted basis. No rows are recoverable by mapping: no saved forecast exists under another symbol.

**Unresolved, BROAD:**

| Reason | Stock-dates | Issuers |
|---|---|---|
| Below the traded-value rule | 11,866 | 503 |
| Insufficient lookback | 8,597 | 479 |
| Break or feature inputs | 4,877 | 345 |
| Terminal proceeds unknown | 420 | 270 |

**Unresolved, LIQUID:**

| Reason | Stock-dates | Issuers |
|---|---|---|
| Break or feature inputs | 1,039 | 62 |
| Insufficient lookback | 1,535 | 95 |
| Terminal proceeds unknown | 45 | 19 |
| Outside the saved universe's own cut | 1 | 1 |

Nearly all unresolved rows are excluded **by the replay's population rules** (lookback, traded value, single-day breaks), not by missing information. Only the terminal-unknown rows lack evidence the held data cannot supply: 420 in BROAD and 45 in LIQUID, mostly merger and delisting consideration.

## Decision: NARROW THE INTENDED FORECAST POPULATION

The intended forecast population is the **point-in-time liquid-250 roster**:
- current coverage is 86.5% (median 87.4% per origin; 94% of the top 100);
- held data could demonstrably add 10.9%;
- 2.6% is unresolved, almost all by rule.

**Broad-universe (top-700) claims are withdrawn**:
- 45.5% of broad stock-dates have no saved forecast;
- the shortfall is concentrated in ranks 251–700 and in 2019–2021;
- the only route to cover it is a historical replay on a different price basis.

**Not chosen:**
- **A new information source:** nothing unresolved is information that a new source would supply.
- **A data repair now:** the store ticker-map issues (ICICIPRULI, the TMPV break, HEG) total 867 BROAD stock-dates and 4 issuers. They are recorded as a minor store-maintenance item and block nothing.

Should a future candidate need the liquid-250 population completed, the recoverable 10.9% must come from a separately labelled historical replay on the exchange archive panel, never by editing saved forecasts.
