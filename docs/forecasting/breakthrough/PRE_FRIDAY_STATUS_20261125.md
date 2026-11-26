# Pre-Friday status · 25 Nov 2026 (late evening, Wednesday)

**State check:** one check against `receipts/STATE_RECEIPT_20261125T2102-post-acceptance.json`. Nothing has changed: journals (heads and counts), registration file hashes, plist and frozen artifacts all match.

| Item | Status | Evidence |
|---|---|---|
| Encrypted off-device backup | **BLOCKED** | No destination selected. Plan unchanged (`PRESERVATION_PLAN_20261125.md`); the 988 MB of GDELT raw files must be explicitly included or excluded. No further local checkpoints were made (the latest is `20261125T2102`) |
| Commit | **NOT RUN** | Not authorised |
| Sector-table provenance (narrow) | **PASS after a fix** | `load_universe` prefers `data/nifty500.csv` relative to the working directory. From the repository root, `backend/` and a neutral directory it reads `backend/data/nifty500.csv` (`cb16be94…`), the recorded file. A different file in the working directory would have made the build read one file and record another. `stack_fwd.emit` now refuses (`SECTOR_TABLE_MISMATCH`, nothing written). The v1 method is unchanged. Tests: `test_stack_fwd.py` **42/42**; focused regression below |
| Friday 27 Nov DIST, RANGE_IV and STACK runs | **PENDING (calendar)** | Not eligible before Fri 18:30 IST; order in `POST_NIGHT_ACCEPTANCE_20261125.md` |
| Causal peer-group v2 (optional research) | **NOT JUSTIFIED (not registered)** | See below |
| GDELT successor | **STOPPED** | Needs independent two-reader annotation and a new protocol |
| Analyst data | **BLOCKED** | Existing entitlement or authorised sample only |

## Why the causal peer-group study is not justified now

**1. Sector peers do move the frozen model** (outcome-blind ablation over 407 exposed origins, `research/stack-v2-design-20261125/sector_ablation.json`):

| Features removed | Median rank correlation | p10 | Min | Top-20 overlap (median) | Min overlap |
|---|---|---|---|---|---|
| The five label-dependent sector features | 0.950 | 0.905 | 0.780 | 15 | 8 |
| The whole sector family | 0.933 | — | — | 14 | — |

**2. The mechanism is not new.** Peer-relative momentum has been tested several times:
- the sector-relative features (preregistration long-v5, 19 Nov: lift not surviving correction);
- the StockMixer-style and MASTER-style relation models (19 Nov: none validated);
- A1's SECTOR family inside STACK, whose increment over price-only was not established.

**3. The change is small.** A changed peer definition would refine an unconfirmed family. Label-rule changes of this kind moved rankings by rank correlation ≈ 0.99. Overlays with comparable rank changes (SLB_A1, SLB_FEE_A1) gave paired IC changes within ±0.002, far below the +0.010 margin and below what 156 prospective origins could detect.

**4. Revisit only with all of the following:**
- a materially different peer mechanism (not a re-labelling);
- verified fund/ineligible exclusion by identity;
- peers fitted only on trailing data, with a sector-free control;
- an outcome-blind estimate of rank change large enough to be detectable.

The study would then be registered as a new exploratory historical study, separate from v1, with no mixed cohorts.

**No dated-classification claim is made either way.** A lawful archive with effective dates and publication vintages may exist; this session found none (13 archive captures, none for 2021–23).

## Owner decisions (unchanged)

1. Backup destination and passphrase custody, and a GDELT raw-file include/exclude decision.
2. Commit authorization.
3. A dated classification source, if wanted for v2.
4. Annotators for a GDELT successor.
5. Analyst-data entitlement.
