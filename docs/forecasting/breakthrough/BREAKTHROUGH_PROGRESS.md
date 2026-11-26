# Breakthrough progress ledger

The machine-readable log is `private-data/research/breakthrough-20261125/breakthrough_experiments.jsonl`.

## Cycle 1 (25 Nov 2026, 16:50–18:30 IST): complete

| Step | Result |
|---|---|
| Preservation | Local restore-tested checkpoint |
| R0 | Crosswalk and inventory (19 families) |
| R1 | Diagnostics, 4 pilots, amendment-1 variants, injection test. **Result: futile** (best +0.0034 pp; hindsight ceiling 0.063) |
| R2 | Missing-information map, source census (21 sources) |
| Review | One independent quant review; all findings addressed |



## Cycle 2 (25 Nov 2026, 18:00–18:45 IST): complete

**STACK_FWD_v1, a forward-only ranking record.** This is the only route to fresh confirmation of the one exploratory ranking claim (A1 STACK, IC 0.0518).
- **Registration:** registered before any record (`docs/forecasting/preregistration-stack-fwd-v1.json`, sha `df8078d7…`). Single evaluation after **156 counted origins** (not before 2029-11-26), with power stated in advance: **0.61** if the true IC is 0.05, **0.27** if it is 0.03. No interim look.
- **Tool:** `tools/personal/stack_fwd.py` (`register` / `emit` / `score` / `status`). It reuses A1's feature code unchanged (output redirected) and A1's model specification, and RANGE_IV_v1's exchange scorer.
- **Journal:** own hash-chained journal at `private-data/research/stack-fwd/`.
- **Pipeline test on real data:** origin 2026-11-20 rebuilt (182,486 feature rows; models fit on 182,142 matured rows, alpha 1000; model `1ba5b2d9…`). **241 records graded LATE (not counted)**, because they were written after that origin's next open. Hash chain verifies (241 records). A1's frozen files are unchanged; the CLOCKFIX spec, which hashes them, still verifies.
- **Defect found in my own code and fixed:** emit refit every time, while the registration says every 13 counted origins. It now reuses the saved model and logs refits in `models/index.json`.

**SLB probe:**
- **Found:** public SLB archives exist (Bhavcopy, Transaction details, Positions, Daily open positions, Eligible securities, haircuts). The NSE reports API answers.
- **Not yet resolved:** the exact report key and the fields (2 attempts). A lending-price file exists but goes only to participants (circular CMPT38684).


## Cycle 3 (25 Nov 2026, 19:00–20:15 IST): complete

The full receipt is `CYCLE3_SLB_AND_RATINGS.md`.
- **SLB key resolved:** `/api/daily-reports?key=SLBS` gives `archives/slbs/bhavcopy/SLBM_BC_*.DAT` (with a lending fee) and `open_pos/slb_openpos_*.csv`.
- **SLB census:** 814/814 files retrieved; open positions on 70.8% of rows, fee on 20.4%.
- **SLB_A1 pilot** (protocol `859d3925…`): **FUTILE**, +0.0021 IC (upper bound 0.0050). The univariate signal is real (+0.020) but redundant with the options comparator.
- **Credit-rating census:** **PARKED**. 89% of disclosures carry no readable direction, and only 6 adverse events were found (2020–26).
- **Process defect fixed:** wait loops matched their own command lines (`pgrep -f` on a string the loop itself contains). Use file-based waits instead.

## State at the end of the session

- **No job is running.**
- **Autonomous research branches with ₹0 data:** every branch *tested so far* is closed, futile or parked for the broad point and ranking targets (see `NEXT_DECISIONS.md`). *(Narrowed in the closure audit, 25 Nov 2026: this first said "exhausted". Four free leads are untested: power generation, DGCI&S trade, government procurement and GDELT. SLB fee features are also untested.)*
- **What remains is owner actions or calendar time:**
  - an external backup destination;
  - a decision on paid PIT analyst data;
  - the weekly Friday steps (RANGE_IV_v1 and STACK_FWD_v1 emits; DIST_RISK_v1 is automatic);
  - the git commit decision;
  - the decision on the GitHub snapshot files.

## Closure audit (25 Nov 2026, 19:00–20:30 IST)

Receipt: `CLOSURE_AUDIT_20261125.md`.
- **Alignment and BR1 audit:** PASS.
- **STACK_FWD_v1:** two defects fixed (amendment 1, plus stale-input refusals); 19/19 isolated tests pass.
- **Records:** corrected (the 45 rating records reconciled; SLB scope; census and inventory versions; "exhausted" narrowed).
- **Friday operations:** verified read-only; 175/175 focused tests pass.
- **Still blocked:** external backup, commits, vendor entitlement.

