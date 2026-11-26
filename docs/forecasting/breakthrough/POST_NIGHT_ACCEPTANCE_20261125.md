# Post-night acceptance · 25 Nov 2026 (21:00–21:40 IST)

**Scope:** operational acceptance and one outcome-blind v2 design study.
- No model sweep, no outcome read, no registration, no issue.
- No GDELT, CALLX or SLB rerun.
- No push, no payment and no external transfer of private data.
- BR1 remains negative (best +0.0034 pp against the +0.10 pp threshold, on exposed history).

## Evidence table

| # | Item | Status | Evidence (actual outputs) |
|---|---|---|---|
| A1 | State vs post-night receipt `STATE_RECEIPT_20261125T2049-post-night.json` | **PASS** | Re-check at 21:0x IST: **no change** in journal heads and counts, registration file hashes, plist, frozen artifacts, or the four checkpoints (1653 5/5, 1925 4/4, 1956 4/4, 2049 4/4). Disk 27 GiB free. No full regression rerun (no product change) |
| A1 | Off-device backup | **BLOCKED** | Owner destination and passphrase needed. Local checkpoints are on the same disk: **not disaster recovery**. The 988 MB of GDELT raw files are outside every checkpoint (hashes in `gdelt-preflight-20261125/manifest.json`) and need their own line in the backup scope |
| A2 | STACK_FWD durable tests | **PASS** | `backend/tests/test_stack_fwd.py` **40/40** (39 earlier + sector-table provenance) |
| A2 | Historical feature diagnosis | **QUALIFIED** | The ICICIPRULI→ICICILIFE peer loss (Oct 2026 cut) and the June 2023 metadata differences (rank 0.865, top-20 14/20) stand as recorded. Post-cutoff numerical perturbation passes at two dates. That is **not** proof of point-in-time sector, filing or price-adjustment vintages. Historical data are **not** declared clean |
| A3 | Implications for evidence and refit | **QUALIFIED** | See below |
| A3 | v1 eligibility for Fri 27 Nov | **PASS (operational)** | Exact frozen specification. No integrity failure is open, so no abstention is needed. Operational readiness is not scientific confirmation |
| A4 | Friday 27 Nov operations | **PENDING (calendar)** | Nothing issued now; order and gates below |
| B | STACK_FWD_v2 design study (outcome-blind) | **PASS (study), v2 NOT REGISTERED** | See below |
| B | Dated sector-classification source | **NOT FOUND** | Archived Nifty 500 constituent lists: 13 distinct captures over three URLs (2018: 1, 2019: 1, 2020: 2, none 2021–23, 2024: 1, 2025: 2, 2026: 6). Rights to reuse archived copies unverified. Git holds only the 2026-06-06/07 commits of `backend/data/nifty500.csv` |
| C | GDELT | **STOP preserved** | Protocol `52156c1d…`, amendment `405cbf7d…`, results and manifest unchanged. A successor needs independent hand annotation by two readers (agreement, precision/recall intervals): **NOT_RUN**. There is no human annotator here, and an assistant reading its own sample is not independent annotation |

## A3. What the diagnosis means for the evidence

**1. Historical STACK claim (A1 E2 IC 0.0518, exploratory).**
- The features use the **7 June 2026 snapshot** of the sector table (`backend/data/nifty500.csv`, sha `cb16be94…`), looked up by each issuer's latest symbol.
- Symbol-keyed stores (delivery, earnings, announcements, insider, orders) use today's symbols.
- So historical sector-relative features carry non-point-in-time labels, and renamed issuers' store history is joined through later symbols. The claim is **QUALIFIED**.
- How much the rankings depend on the label choice was measured without outcomes:
  - the alternative point-in-time symbol rule leaves the frozen model's rankings at median rank correlation 0.99 (min 0.93) across 407 origins;
  - the 2023 truncation comparison gave 0.865.
- The IC itself was **not** re-estimated: that would read exposed outcomes for a post-hoc variant.

**2. First registered refit** (after 13 counted origins):
- v1 trains on the same A1 history with the same mapping. Training and serving are consistent under v1's registered method, and the frozen-id map plus label re-key (fail-closed) keep identities correct.
- No silent alias or sector change is made.

**3. Live issues:**
- At a live origin the rule uses today's symbols, so the only gap is current symbols missing from the June snapshot (e.g. ICICILIFE → Unknown).
- Each issue now records the sector table's hash and a content-addressed copy, so a dated vintage accumulates from the first eligible issue.

## B. STACK_FWD_v2: design, measurement, decision

**Candidate rule (outcome-blind; `tools/personal/stack_v2_sensitivity_20261125.py`; results in `research/stack-v2-design-20261125/`):**
- at date t, the symbol in force at t (dated by the exchange symbol-change list), falling back to the issuer's *earlier* symbols only;
- ETFs (ISIN prefix `INF`, 74 panel identities) excluded from sector peers;
- the sector table is still the June 2026 snapshot (stated gap);
- 19 symbol steps lack a dated change and are never used before proven.

**Control:** recomputing with the v1 rule reproduces A1's sector columns exactly (0 differing cells).

| Window | Rows with a label change (per origin) | Unknown labels v1 → v2 (per origin) | Frozen-model rank corr (median) | Worst top-20 overlap |
|---|---|---|---|---|
| 2019 | 18.8 | 50.5 → 65.4 | 0.988 | 13 |
| 2021 | 15.3 | 29.1 → 41.0 | 0.990 | 14 |
| 2023 | 10.2 | 19.8 → 27.7 | 0.992 | 11 |
| 2025 | 3.6 | 11.7 → 15.3 | 0.997 | 17 |
| 2026 | 0.4 | 17.9 → 18.0 | 0.999 | 18 |
| Live-like 2026-11-20 (241 rows) | 1 | 26 → 27 (6 ETF rows) | 0.998 | 19 |
| All 408 origins | — | — | median 0.993, min 0.927 | 11 |

**Reading:**
- **Live effect:** a point-in-time-valid symbol rule barely changes live rankings.
- **Historical effect:** it makes history *worse*. Without a dated sector table, honest timing loses the labels of issuers whose old symbols the June 2026 snapshot doesn't know.
- **What would fix it:** a dated classification source, and none was found.

**Decision: do not register v2 now.** v1 continues unchanged, and nothing invalidates it retrospectively.

**Revisit only if one of these is in hand:**
- **(a)** A lawful dated sector or industry classification with at least yearly vintages for 2019–2026 and verified rights. Then v2 would be a separately registered study, with its own exposure statement, comparison estimand (absolute IC vs zero, as v1) and power. Same horizon: power ≈ 0.61 at IC 0.05 after 156 counted origins.
- **(b)** Peer groups derived from data available at each origin (e.g. trailing return correlations). That is a new feature design, so a new model, with fresh registration and no v1/v2 cohort mixing.

**Operational maintenance done now** (not a contract change): sector-table provenance per STACK issue.

## Friday 27 Nov (pending; nothing to do before Friday evening)

1. **DIST_RISK_v1 (automatic, 18:30 IST):**
   - Check the run with `backend/.venv312/bin/python tools/personal/schedule_install.py status` and `backend/.venv312/bin/python tools/personal/shadow_run.py ops`. Expect origin 2026-11-27, inputs fresh for that session, the scheduler log receipt and the four-model support.
   - Latest start Mon 06:30 IST; issue deadline Mon 08:30 IST.
2. **RANGE_IV_v1**, after both exchange files (equity and F&O) for 27 Nov are published:
   - `backend/.venv312/bin/python tools/personal/range_iv_shadow.py emit`, then `… score`, then `… status`. The score step scores only matured records, and status shows counts only.
3. **STACK_FWD_v1**, only after steps 1 and 2 are complete and before Mon 30 Nov 09:15 IST:
   - `backend/.venv312/bin/python tools/personal/stack_fwd.py emit`, then `… status`.
   - A `STALE_INPUTS` refusal means a prerequisite is unfinished: finish it, then rerun. Never backdate.
   - STACK tests only absolute IC vs zero after 156 counted origins; there is no claim of beating momentum.

## Remaining owner decisions

1. **Off-device encrypted backup:** choose the destination and keep the passphrase yourself. Include the 988 MB of GDELT raw files or explicitly exclude them.
2. **Commit authorization:** about 380 files are uncommitted.
3. **STACK_FWD_v2:** only if you can supply or authorise a dated sector-classification source. Otherwise v1 stands alone.
4. **GDELT successor:** only with human annotators (two readers) for a fresh hand-labelled sample. Otherwise it stays stopped.
5. **Analyst data:** only an existing entitlement or an authorised sample.

**Addendum, 26 Nov 2026: Friday step 4 (new).** After step 3, and before Mon 30 Nov 09:15 IST, run `backend/.venv312/bin/python tools/personal/rev_fwd.py emit`, then `… status` (REV_FWD_v1; see `FREE_DATA_RUN_20261126.md`).

**Addendum, 26 Nov 2026: Friday step 5 (new).** After `stack_fwd.py emit` (step 3) and the REV step (step 4), run `backend/.venv312/bin/python tools/personal/stack_fwd_v2.py emit`, then `… status`, before Mon 30 Nov 09:15 IST (STACK_FWD_v2, see `STACK_FWD_V2_20261126.md`).

