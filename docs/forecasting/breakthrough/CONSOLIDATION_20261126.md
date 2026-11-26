# Consolidation (Phase 1), 26 Nov 2026 · proposals only, nothing deleted or rewired

Scope: owner's "principal quant-ML" prompt of 26 Nov 2026, Phase 1. Nothing here changes a registration, contract, journal, scheduler, product file or V2 phase. Phase 0 facts it builds on are in the §25 checkpoint of `FINAL_FORECASTING_HANDOFF.md` (26 Nov 2026).

## (a) Every Track F study, classified

Status words: **CLOSED** (tested; failed, futile or negative on its registered rule), **BOUND** (stopped by an outcome-blind upper bound below the margin), **PARKED** (feasible, but power/reach/evidence too weak to register), **BLOCKED** (source, rights or access), **RUNNING** (sealed prospective record), **BASELINE**. Grades are EXPLORATORY_HISTORICAL unless stated.

| Family | Target | Result in its units | Status | Reopen only if |
|---|---|---|---|---|
| Matured median vs zero (TR_LIQ250_BENCHMARK_V2) | point MAE | median 8.236246 pp (reproduced 26 Nov); gain over zero +0.004 [-0.027, +0.041] | BASELINE | - |
| A1 53-feature stack (ridge / GBT / STACK) | point MAE, rank IC, Brier | MAE 8.355 (worse); IC 0.0518 [0.0275, 0.0818] (reproduced 26 Nov); Brier no skill | point CLOSED; IC = the one exploratory claim, now RUNNING as STACK_FWD | new information only |
| PRICE_RIDGE / ALL_RIDGE | point MAE | -0.019 [-0.060, +0.025] / -0.026 | CLOSED | - |
| ENS_RANK_E1 (TCN / GRU) | rank IC | +0.004 over STACK, n.s. | CLOSED | - |
| BR1 complementarity (11 experts) | point MAE | best +0.0034; hindsight ceiling 0.063 | CLOSED (class) | new experts with information outside the 11 |
| POINT_COMBO_C1 / CLOCKFIX_R1 | point MAE class bound | 0.0581 / 0.0905 < 0.10 | BOUND | new members only |
| Ensemble rank as point tilt (23 Nov) | point MAE | +0.0027 [-0.005, +0.011] | CLOSED | - |
| v1 long-history, v3 extension, v4-v7 neural / sector / delivery / combination | rank IC | none Holm-significant; v1 RankIC ~0.04 | CLOSED | - |
| Zero-shot FMs (Chronos-2, TiRex-2, TimesFM 2.5, Kronos-small) | rank IC | no gain over v1 2023-25; Kronos no skill | CLOSED | mandate excludes further price-only tournaments |
| v8 / v8.1 announcements, v10 news risk | event return, rank IC | NOT_SUPPORTED (+0.003 IC) | CLOSED | dated, structured content with >= several thousand issuer-weeks |
| v9 risk ridge | QLIKE | 0.264 vs HAR 0.290 vs EWMA 0.346; misses Holm vs HAR in PIT250 | CLOSED by its rule (journaled as EXPERIMENTAL risk shadow) | a registered risk-target redefinition (owner) |
| v11 / v15 / v18b earnings | rank IC, point | FUTILE | CLOSED | PIT consensus (paid) |
| v12 top-selection | top-20 | INCONCLUSIVE | CLOSED | - |
| v13 DIST_RISK range | pinball | +1.5% over own history, calibrated | RUNNING (DIST_RISK_v1; decision >= 14 Jun 2027) | contract governs |
| v14 Fed content, v22 RBI shocks | point / association | NOT_SUPPORTED / ex post | CLOSED | >= 155 independent events |
| v16 path quality, v17 interval decomposition | top-20 / pinball | INCONCLUSIVE / diagnostic | CLOSED | - |
| v19 residual momentum, momva (item 8) | top-20, IC | NOT_EVALUABLE prospectively | CLOSED | item 8 triggers |
| v21 market + stock | point | FUTILE | CLOSED | - |
| v23 promoter purchases | point | UNDERPOWERED (outcomes unread) | PARKED | distinct question + power |
| v24 India VIX in range | pinball | +0.003% vs 0.5% margin | CLOSED | stock-level IV history (now held: see OPT_A1) |
| EXEC_BAND_v1 | net return | INCONCLUSIVE x4 | CLOSED | EXEC_BAND_v2 only with new justification |
| D2 calendar at cutoff | coverage gap | RETIRE (B4 failed) | CLOSED | independent sample |
| RANGE_FACTORIAL_R1 | pinball | EWMA x pooled +1.14% n.s.; DIST_RISK design favoured | CLOSED | - |
| OPT_A1 options | IC; IV range | IC +0.0001; IV range +1.08% [0.69, 1.49], Holm 0.067 | IC CLOSED; range RUNNING (RANGE_IV_v1, >= 2027-11-26) | contract governs |
| SHP_A1 ownership | IC | -0.003 | CLOSED | - |
| Guidance census | point bound | U 0.0647 | BOUND | dense dated guidance feed |
| Insider / pledge / order awards | point bound | 0.087 / 0.0007 pp | BOUND | - |
| CALLX_E1 call extraction | feasibility | 46.7% correct | CLOSED (feasibility) | OCR + structured, call-only quantities |
| Net share issuance | IC power | MDE 0.014-0.019 | PARKED | test-era India evidence |
| Mutual-fund portfolios | feasibility | vintages unverifiable | BLOCKED | first-seen log + all-house access |
| Analyst revisions (PIT) | access | no entitlement | BLOCKED (paid) | owner spend / entitlement |
| REV_FWD_v1 (Yahoo snapshots) | absolute IC | registered, no outcome | RUNNING (>= 2029-11-30) | contract governs |
| US Treasury, margin funding, bonds | point / IC / reach | -0.023; +0.005; 4.76% | CLOSED / CLOSED / PARKED | exposure interactions; leverage-stress events; specialist |
| SLB_A1, SLB_FEE_A1 | IC increment | +0.0021; +0.0006 | CLOSED | - |
| Rating census | reach | direction unknown 89% | PARKED | readable direction |
| ATTN_A1 Wikipedia | IC | -0.0012 | CLOSED | - |
| Bulk / block deals, short selling | feasibility | 2.6% reach; sparse | CLOSED (feasibility) | >= 600 net-buy episodes, client categories |
| GDELT preflight | feasibility | precision 0.17 | CLOSED (STOP) | two human annotators |
| Power supply / DGCI&S / procurement (LEADS_FEASIBILITY_20261125) | feasibility | PARKED / BLOCKED / STOP | PARKED / BLOCKED / CLOSED | sector specialist; vintages; - |
| Delisted-inclusive PIT panel (PIT_RESCORE_RESULTS) | IC; top-20 net | ensemble +0.041 IC over v1; not in executable top-20 | CLOSED for top-20 | see Phase 2 H (broad tilt) |
| STACK_FWD_v1 / v2 | absolute IC | registered | RUNNING (>= 2029-11-26 / 2029-11-30) | contract governs |
| ATTN, insider v2 announcement feed | feasibility | 10-60 events/yr | CLOSED (feasibility) | - |

Trial count on the 407 v2 origins (and the earlier panels over the same calendar): 30 preregistration documents (excluding amendments) under `docs/forecasting/` plus 22 frozen protocols/specs under `private-data/research/*/protocol*.json|spec*.json` (counted 26 Nov 2026) → about 50 registered looks. Any new historical result on these dates is EXPLORATORY_HISTORICAL with that multiplicity stated.

## (b) Duplicated machinery across the two tracks

Finding (verified 26 Nov 2026 by import scan): `backend/app/forecast/*` imports nothing from `app.research`, `app.quant` or `app.analytics`, and those V2 packages import nothing from `app.forecast`. The only bridge is `tools/personal/serve_workstation.py`, which mounts the V2 lab and archive in the local app. The tracks are cleanly separated; duplication is parallel implementation, not entanglement.

| Function | Track F (real data) | Track V2 (synthetic fixtures) | Proposed canonical path | Why |
|---|---|---|---|---|
| Preregistration / registry | hashed JSON files in `docs/forecasting/preregistration-*.json` + `private-data/research/*/protocol.json`; queue in §25 | `app/research/lab/registry.py` (SQLite `LabStore` with triggers) and `research/candidates/contracts.py` | **Track F files** for every real-data study; V2 LabStore stays fixture-only | Real registrations already exist only as files; moving them into a V2 store would wire real data into V2 (prohibited) |
| Cost engine | `app/forecast/costs.py` (sourced Zerodha line items, effective-dated) + `execsim` | `app/research/lab/costs.py` (Decimal `CostModel`, fill-price with participation) | **`forecast/costs.py`** for real-data studies | Sourced and dated; V2's participation-impact model is useful as a design reference only |
| Point-in-time / as-of | `forecast/pitroster.py`, `announce_store.iter_known`, `inputstore.py`, `releasetiming.py` | `app/research/asof.py`, `archive*.py` (bitemporal, P15) | **Track F modules**; V2 bitemporal archive remains `BLOCKED_FOR_REAL_DATA` | The V2 archive has no licensed source; reusing it would breach the V2 boundary |
| Backtest / execution | `forecast/execsim.py` (`simulate`, `simulate_roll`) + `breakeven.py` | `app/research/lab/execution.py` (Decimal, synthetic sessions); `app/backtest.py` legacy stub | **`execsim.py`**; mark `app/backtest.py` as a legacy stub (already documented) | execsim is the only path validated on real bars |
| Multiplicity | `forecast/research.holm`, `inference.holm_z`, `inference.conservative_stack` | `research/lab/stats.holm`, `benjamini_hochberg`, `benjamini_yekutieli` | **`forecast/inference.py` + `research.holm`**; V2 BY may be imported if a BY family is registered | Data-agnostic check run 26 Nov 2026: the two Holm implementations agree on 2,000 random families (0 disagreements, seed 7). Lab `stats.py` imports only `random` and a constant, so it is data-agnostic by inspection and by this test |
| Walk-forward purge | `forecast/targets.py`, `nnprotocol.py`, per-study embargo `j + H + 2 <= i` | `research/lab/walkforward.py` (`purge_length`, `admissible`) | **Track F rule `j + H + 2 <= i`** | All v2 benchmark results use it; changing it would move every comparator |
| Shadow journals | `forecast/shadow.py` + per-candidate tools (`stack_fwd*.py`, `rev_fwd.py`, `range_iv_shadow.py`) | `app/quant/shadow.py` (fixture-only side-by-side) | **Track F journals**, one per registration (by design: separate chains) | Separate chains are a registration safeguard, not redundancy |

Inside Track F, primitives are mostly shared already: no tool script re-implements the block bootstrap or Holm (0 of 151 scripts); 16 call `spearmanr` directly (harmless); 2 re-implement the matured median next to `liquid250_benchmark_20261125.matured_median` (proposal: import the shared one in any new study).

## (c) Do-not-rerun list

Everything in table (a) with status CLOSED, BOUND or RUNNING, specifically: any further combination or architecture over the 11 held experts (ceiling 0.063); price-only architecture tournaments (mandate); market-timing components (every one lost); clock or label refinements (move members ~0.02 pp); options/SLB/SHP/attention/margin-funding overlays on rank IC; VIX in the range; GDELT without annotators; bulk/block deals without client categories; the four free leads already screened in `LEADS_FEASIBILITY_20261125.md` (Phase 2 E is therefore already answered); any interim look at DIST_RISK_v1, RANGE_IV_v1, STACK_FWD_v1/v2, REV_FWD_v1.

## (d) Redundant artifacts (propose only; nothing deleted)

| Artifact | Size | Why redundant | Proposed action (owner approval) |
|---|---|---|---|
| `backend/tmp*` (10 folders) | ~0.2 MB | leftovers of test runs (ops checkpoint locks); untracked and not ignored | delete, and add `backend/tmp*/` to `.gitignore` |
| `private-data/research/hindcast-20261118`, `-T180911Z` | 10 MB | superseded hindcast runs (kept on purpose as history) | keep until off-disk backup, then archive |
| `v12-smoke`, `v13-smoke`, `execband-smoke` | 0.6 MB | smoke runs | archive |
| `backups/source-checkpoints/20261125T1653 .. T2049` | 111 MB | each superseded by the next; T1653 holds the only full `repo-all.bundle` | after an off-disk copy, keep T1653 (bundle) and the newest; prune the middle three |
| `docs/phase-reports/P21-evidence/attempt-history` | 14 MB | junit/plan duplicates of failed attempts | keep (P21 evidence rule retains failed attempts); do not prune |
| `research_inventory_v1_cycle1_20261125.json` | small | superseded by `research_inventory.json` | keep (history) |
| `app/backtest.py` | 73 lines | legacy stub, not used by any study | leave; label already warns |

Owner decisions carried: off-disk backup destination; the public remote (see §25 checkpoint); push access (KhareV has no write access to `abeer555/Trend-Radar`).
