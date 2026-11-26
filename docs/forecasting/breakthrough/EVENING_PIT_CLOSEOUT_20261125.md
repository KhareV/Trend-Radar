# Evening PIT closeout · 25 Nov 2026 (STACK_FWD_v1 pre-issue correctness)

**Scope:** no outcome was read, and no model was fitted or tuned. STACK_FWD_v1 and amendment 1 are unchanged, and the live journals are preserved.

**Pre-work state receipt (write-once, read-only file):** `receipts/STATE_RECEIPT_20261125T2016-pre-pit.json`.

## A1. State recorded

| Item | Value |
|---|---|
| Git | HEAD `3978dbb`; 45 modified, 336 untracked, 0 deleted (nothing committed) |
| Disk | 28.2 GiB free of 460.4 (94% used); 26 GiB after the GDELT sample |
| Checkpoints | `20261125T1653` 5/5 verified (git bundle, worktree, opaque journals, plist); `20261125T1925` 4/4 (worktree 2,340 files + research since 16:53); `20261125T1956` 4/4 (worktree 2,347 + evening research). All preserved; none overwritten |
| Journals (chain OK, count, head) | DIST/shadow `predictions` 80 `56b93d0c…`; `distribution-forecasts` 4 `915cf815…`; `risk-predictions` 8 `6d4527ab…`; RANGE_IV `predictions` 215 `e5b254b3…`; STACK_FWD `predictions` 241 `a6488d42…`; no outcomes files for RANGE_IV or STACK_FWD |
| Registrations: file vs canonical hash | STACK_FWD v1: file `df8078d7…`, canonical `c1a82fae…`. **Amendment 1: file `8e54b107…`, canonical `09caca8f…`** (both are the same document: the first hashes the file bytes, the second the JSON body without its `sha256` field, which is stored inside the file). RANGE_IV v1: file `dbd0e44a…`, canonical `9c5a1080…` (body excludes `sha256` and `registered_utc`). DIST confirm contract: file `52674dd5…`, no embedded field (verified by `distconfirm.CONTRACT_SHA256`). Of the 36 preregistration files, 3 carry an embedded hash and all 3 match their recomputed canonical hash; the other 33 have no embedded field and are recorded by file hash only |
| Scheduler | plist `c1ba374d…` |
| Baselines | A1 features/rows/predictions, OPT predictions, frozen issuance (npz + json), labels-v2, STACK_FWD model `1ba5b2d9…` (bytes match index) and work files: all hashed in the receipt |

## A2. PIT discrepancies, exactly attributed

**Method:**
- For each cutoff origin, the full sector-peer inputs were dumped from the full build (real store, read-only) and from the truncated mirror (`tools/personal/pit_peer_diag_20261125.py`).
- Rows were matched by ISIN and symbol evidence, never by the integer id.
- Gap-split streams sharing an ISIN were resolved by eligibility and roster flags.
- Recomputing the sector median from the dumps reproduces the stored features exactly in both builds (1.0 / 1.0).

**Discrepancy table:**

| Cutoff | Rows affected | Exact cause | Reproduced by | Classification |
|---|---|---|---|---|
| 2026-10-19 | 44 live rows, all Financial Services, sector-relative features only (max 0.0036) | **One peer:** ICICI Prudential Life (ISIN INE726G01019), renamed `ICICIPRULI`→`ICICILIFE` after the cutoff. The static sector table lists the old symbol. Full build labels the row by its newest symbol → **Unknown**, so it leaves the peer median. Truncated build → Financial Services. Eligibility, roster rank (317), close and momentum are identical | Swapping only the sector labels makes all matched rows equal (0 left) | Later symbol + current-static sector table. Not data look-ahead |
| 2023-06-12 | 199 rows with sector-relative differences; 13 renamed rows also differ in delivery, earnings, announcement, insider and order features | **22 renamed issuers.** 20 are found by their new symbol only in the full build (e.g. ZOMATO→ETERNAL, TATAMOTORS→TMPV, L&TFH→LTF, LTIM→LTM); 2 go the other way (HEG→HEGAM, ICICIPRULI→ICICILIFE). Store-keyed families differ **only** on the 13 renamed live rows (their store history is keyed by today's symbol) | Label swap: sector features 100% equal after the swap. Store families: 13/13, 9/9, 10/10 differing rows are renamed rows | Later symbol mapping. **Neither build is a true 2023 vintage**: no dated sector table or dated store-symbol map is held, a gap that is labelled, not reconstructed |
| Earlier "1 unexplained of 182" (2023) | — | One of the two issuers whose own label became Unknown in the full build | Same | Same |
| Top-700-ever vs as-of mask | Full-only panel rows: 12 (2026 cut), 373 (2023 cut) | Panel rows are kept if they were top-700 on *any* date (whole sample). But peer statistics use the as-of roster mask, and full-only rows that are peers at the origin are either in both builds (FORCEMOT, a gap-split same-ISIN pair) or have no sector (COFFEEDAY, BCG) | Peer membership identical apart from the label effect | Membership rule causes **no** feature difference at these origins |
| Calendar or source revisions | None found | Price, volatility and market-context features are identical in both builds | — | — |

**Perturbation invariance:**
- **Test:** with the full panel, every exchange price, volume, benchmark and traded-value cell after the origin was replaced with random noise, and the features were rebuilt for that origin.
- **Result:** 225/225 (2026-10-19) and 244/244 (2023-06-12) rows are **bit-identical** to A1.
- **Meaning:** A1's computation uses nothing after the origin, given its panel and label tables.
- **Not covered:** event stores (announcements, insider, earnings) were not perturbed; they rely on explicit time cutoffs in code. Provider price-adjustment vintages stay **unverified**: no archived vintage is held.

**Frozen-model impact** (model `1ba5b2d9…` on A1 vs truncated features for the same issuers; no outcome read):

| Cutoff | Rows identical | Mean / max change in STACK (pp) | Rank correlation | Top-20 overlap |
|---|---|---|---|---|
| 2026-10-19 | 181/225 | 0.0005 / 0.057 | 0.99996 | 20/20 |
| 2023-06-12 | 42/244 | 0.249 / 3.26 | 0.865 | 14/20 |

**Reading:**
- For a live issue the difference is immaterial: the live build *is* the cut build, and labels use today's symbols.
- For three-year-old history, A1's features embed **today's** symbol-to-sector/store mapping. A real-time 2023 builder would have had 2023 tables, which no one can reconstruct here.
- The historical STACK claim (IC 0.0518) therefore rests on features with non-PIT static labels. This was already disclosed for the sector table (`panelfeat_sector` docstring) and is now quantified for symbol renames.
- **Observation (no change made):** 21 of the 2026-10-19 liquid-250 names have no sector label. Most are outside the 499-name sector table, and 7 are ETFs (NIFTYBEES, GOLDBEES, LIQUIDBEES and others) that qualify for the exchange-wide liquidity roster.

## A3. Frozen-id map and label re-key hardening

`tools/personal/stack_fwd.py` now fails closed on each of the following:
- origins without tags;
- non-panel origins;
- unequal tag and id counts (`zip` would have silently truncated);
- duplicate frozen ids;
- two frozen issuers mapping to one current id.

`rekey_labels` now refuses:
- duplicate keys;
- a many-to-one map;
- a frozen-origin row without a frozen id;
- any dropped or added row;
- any label on a live-origin row.

**Durable suite:** `backend/tests/test_stack_fwd.py`, **39/39** (30 earlier + 9 new). The new cases cover the mismatches above, gap-split same-symbol streams resolved by the stream trading at each origin, and a post-freeze rename.

**Real files:** all 182,245 frozen pairs resolve with 0 moved, and re-keyed labels equal A1's labels exactly.

**Contract:** unchanged. No leakage requiring a model or feature change was found.

**Proposal for the owner, not applied:** a dated **STACK_FWD v2**, decided before any v2 issue, could use an alias-aware sector table and store lookups (current symbol plus the dated symbol-change file) and exclude ETFs from sector peers. It would change features, so it cannot apply to v1. v1 stays as registered, including its known label limitation.

## Status

- **Correctness risk before the first eligible issue:** closed. No unresolved integrity failure remains for Fri 27 Nov.
- **What this is not:** operational readiness is not scientific confirmation, and actual matured scoring is calendar-dependent.
