# Insider-trading feed: moved, not dead · data repair · 26 Nov 2026

**Grade:** MECHANICS_VERIFIED. This is a data repair; no outcome was read and no forecast claim is made.

**Owner decision (26 Nov 2026):** restore the store, and leave STACK_FWD_v1 unchanged.

## Finding

The 26 Nov data pull concluded that the exchange insider-disclosure feed was "NOT RECOVERABLE after ~1 May 2026". That was wrong: the feed had moved.

- **Evidence:** the exchange's page script (`/dist/js/sections/corporate-filings.js?v=20112026`) loads insider trading from `/api/corporates-pit-gg?index=equities`. The endpoint `nse_pit_sync.py` reads, `/api/corporates-pit`, is labelled "Insider Trading archive – older one moved as standalone page".
- **The handover is exact:** the new endpoint returns nothing for any window before the week of 29 Apr – 5 May 2026 (22 filings that week). The old feed's newest broadcast is 1 May 2026.
- **Volume, May–Nov 2026:** about 4,300 Reg 7(2) and 7(3) filings. Each carries a broadcast time to the second, an Original/Revision flag and an XBRL file (in-bse-co taxonomy) with the same fields as the old JSON.

## No-shift proof (the owner's condition: no new train/serve shift)

Every old record carries a link to its own XBRL file. Parsing those old files with the new parser and comparing against the old JSON tests the replacement directly. Tool: `tools/personal/nse_pit_gg.py equivalence`, seed 20261126. Raw XML is kept under `research/news/nse-pit-gg/equivalence-v2/raw/`.

| Run | Sample | Category | Mode | Txn type | Before % | After % | All fields |
|---|---|---|---|---|---|---|---|
| v1 (fixed ×100 rule) | 150 files 2019–2026, 1,635 records | 86% | 100% | 100% | 64% | 65% | 53% |
| **v2 (per-filing scale)** | 120 files 2024-02..2026-04, 1,011 records | **100%** | **99.8%** | **99.8%** | **98.3%** | **98.0%** | **97.5%** |

- **Why v1 failed:** filers enter holdings either as a percent (10.67) or as a fraction (0.1067).
- **V2 resolution rule, decided per filing:**
  1. A value above 1 is a percent.
  2. Otherwise, the scale whose implied holding matches post-trade shares ÷ the exchange issue size (MCAP files from 2024-02) within a factor of 1.5 is taken.
  3. Otherwise the field stays **missing**. This happened for 8 of 1,011 records; nothing was guessed.
- **Remaining disagreements:** 4 resolved records still differ, all inside filings with 80–102 rows where row matching is ambiguous.

**The four A1 INSIDER inputs:**
- **`ins_pledge_create63`, `ins_pledge_invoke126`, `ins_net_trades63`:** these depend only on category, mode and transaction type (100% / 99.8% agreement).
- **`ins_promo_netsell126`:** this is the only feature that uses percentages. It agrees on 20 of 20 promoter market trades in the v2 sample.

## Store and isolation

- **Where it writes:** `research/news/nse-pit-gg/` only.
  - `listings/`: 34 weekly windows, 1 Apr – 26 Nov 2026, with a manifest.
  - `raw/`: content-addressed XBRL plus `index.ndjson` (URL, sha256, appId, broadcast time, submission type, first-seen UTC).
  - `<SYMBOL>.json.gz`: old field names plus provenance (`source: corporates-pit-gg`, `parser_version: PIT_GG_XBRL_V2`, `pct_rule`).
- **Isolation:** every reader of the old store (A1, STACK_FWD v1 and v2 provenance, candidate screens, stock context) globs `news/nse-pit/*.json.gz` non-recursively. The new store is invisible to them. Test: `backend/tests/test_nse_pit_gg.py` (5 tests).
- **Unchanged:** STACK_FWD_v1, its registration and its sealed journal. The sealed journals were re-hashed and are identical (55 files).
- **Conduct:** ADR-FC-01 (c). Honest User-Agent, no cookies, ≥ 3.5 s between requests, stop on 401/403/429. Nothing redistributed.

## What it reopens (owner decisions; nothing done)

1. **STACK_FWD_v1 train/serve mismatch.** It can now be removed by letting v1's emits read the restored feed, for example by merging into `news/nse-pit` or by a dated NOTE. That changes the inputs of a sealed record mid-stream, and you chose not to do it now. v1's `ISSUE_COMPLETE` records `insider_feed`, so either policy can be stratified later.
2. **STACK_FWD_v2 dropped INSIDER because the feed looked dead.** That premise is now false. A v3 with INSIDER restored would be a new registration, a separate cohort and never pooled.
3. **The stock page's insider summary** still reads the old store, so it shows nothing after May. Changing it is a product change and needs a frozen release.
4. **Weekly upkeep:** `nse_pit_gg.py list <from> <to>` then `fetch` then `build`. This is not in the scheduler, which may not be touched.

## Build (26 Nov 2026, 16:35 IST)

- **Inputs:** listings for 34 weekly windows (0 rows before the week of 29 Apr). XBRL was fetched for filings of the 502 symbols held in the old store: 1,000 queued, 996 fetched, 4 transient failures (retriable).
- **`nse_pit_gg.py build`:** 996 files, 0 unparsed, **2,926 records, 130 symbols**, May 688 · Jun 633 · Jul 216 · Aug 404 · Sep 419 · Oct 263 · Nov (to the 26th) 303.
- **Percent scale:**
  - 1,375 resolved by shares ÷ issue size;
  - 1,391 recorded as 0% (filers enter 0.00);
  - 160 left missing.
- **Feature-relevant events:**
  - 95 promoter market trades (93 with a usable change in holding);
  - 102 pledge creations (13 by promoters);
  - 65 pledge invocations.
- **Upkeep each week:** `list <last-from> <today>` then `fetch` then `build`, all idempotent. `fetch` skips URLs already indexed.
