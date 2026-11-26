# P20 — Operational hardening and cross-system verification

**IN_PROGRESS — local technical/synthetic scope. NOT OWNER_ACCEPTED. STOP BEFORE P21.**

P19 was owner accepted after fresh verification, two citation trust repairs,325backend cases,214frontend units,58Chrome/live1/proxy1,lint/types/default/all13flags builds and an independent gpt-6-sol High re-review. Receipt: [P19 acceptance](P19-evidence/owner-acceptance-20261105.json). P20 canonical mandatory P03/P05/P06/P14 are owner accepted for qualified fixture scopes; P15–P19 remain optional for core startup. HEAD3978dbb79118e08760a55ebfcd6629fb3af69bbb/main; initial37modified/765untracked/0staged, preserved.

## Authorized implementation plan

A: central fail-closed ASGI host/origin/body/rate/concurrency/mutation protection, disposable fixture capability only, production authentication explicitly blocked; legacy cache reads must not trigger providers. B: deterministic accepted-service journey and concurrent publication/API/static/offline generation consistency. C: durable bounded job coordination around existing lifecycle stores, leases/idempotency/retry/circuit/bulkhead/recovery and safe scheduler shutdown. D: versioned OpsHealth and private read-only operator UI, bounded content-free telemetry, truthful optional/unavailable/rights/backup states. E: reproducible pinned fixture CI and equivalent local verification, no remote providers/scans/deployment. F: checksummed versioned backup/restore over existing stores/files, current governance authority and maintenance fence, corruption/interruption/rollback drills, measured cold/warm/offline performance.

Proposed new backend `app/ops/` and `/api/v2/ops`, flagged `/ops`, CI workflow/local runner, operational runbooks and actual fixture tests. Existing identity/rights/generation/context/archive/monitor/research/model registries stay authoritative. No replacement financial registries, scoring changes or production migrations. SQLite remains. The independent recovery authority is checksum/fence metadata, not a second rights evaluator.

Primary owns shared ops contracts/config/security/telemetry/main/API/CI/integration/governance. Bounded workers own recovery and resilience files with explicit nonoverlapping assignments; primary integrates and executes final gates. Every executable matrix result remains PENDING until observed on final source. Static reviews and interrupted attempts remain separate from executed tests.

## Verification plan

Installed Python3.12 full pytest, P20 focused adversarial/integration/concurrency/recovery suites, P01–P19 and frozen mathematical/accounting oracles, main/OpenAPI, all frontend units/lint/types/default/allflags builds/every installed browser config/private snapshots, P20 actual FastAPI/browser, keyboard/axe390/768/1024/1440, cold/warm performance and outage measurements, local-equivalent CI, dependencies/audits/diff/source hashes. Use disposable DBs, blocked external runtime network, no startup scans/scheduler. Hosted CI is NOT_RUN unless actually executed remotely (not authorized by this task).

## External gates

No public authentication/tenancy completion, real-provider/source licensing, legal/privacy approval, production deployment/migration, external AI activation, real scan/notification/trade or human validation is authorized. A disposable fixture token, local host or feature flag is not production authentication. Stale backup bytes cannot prove current permission. Missing current governance authority must block restore rather than resurrect rights, consent or test availability. The historical16moderate npm development-tool item remains open unless actually repaired; current diagnostics may differ and never imply full inventory clean.


## Implemented six-package coverage (final verification still running)

| Package | Actual implementation and evidence |
| --- | --- |
| A — Security/authorization | `backend/app/ops/config.py`, `security.py`, `fence.py`, `logging.py`; `main.py`, `database.py`, `api/routes.py`; frontend `local-server.mjs`, `proxy.ts`, `lib/opsBoundary.ts`, `next.config.js`. Marked private temporary workspace, server capability, actual peer/host/origin checks, bounded stream deadline/chunks/size/rate/concurrency, no default startup DB/scan, cache-only legacy chart. Public identity/mutations remain blocked. |
| B — Cross-system consistency | `tests/test_ops_integration_p20.py`, `tests/p20_world.py`, `tools/verify_p20_chain.py`. Actual P05/P08/P09/P12/P14 journeys, concurrent publication/pinned/static reads, old pin retention, source revocation, corrupt snapshot and outage. Independent upstream synthetic P02 bars drive frozen factors and direct P03 publication, with P01-derived identity artifacts and checksummed lineage. Synthetic identity remains FIXTURE_LINK. |
| C — Jobs/providers | `ops/jobs.py`, `runtime.py`, `resilience.py`, `cli.py`; `context/adapters.py`, `context/ingest.py`, `scheduler.py`; jobs/provider/runtime tests and `tools/rehearse_p20_job_crash.py`. Bounded durable idempotency/queue/attempts/leases/fences, expired recovery, safe injected verification-only handler, total provider deadline, bounded worker slots/circuit/retries/current per-attempt rights. Real scanner/provider activation absent. Circuit state is per retained runner, not durable across CLI invocations. |
| D — Telemetry | `ops/contracts.py`, `telemetry.py`, `service.py`, `api/ops_routes.py`; `frontend/app/ops`, `components/ops`, `lib/ops`. Canonical OpsHealth with finite latency ms/null, UTC instants, bounded content-free aggregates, current pin/digest/rights/snapshot checks, optional disabled/unavailable status, private local read-only UI. Explicit verification job POST is fixture-only and not exposed as an autonomous UI action. |
| E — CI | `.github/workflows/ci.yml`, Python/Node pins, `backend/requirements-ci.lock`, `tools/verify_ci.py`, `validate_ci.py`, complete backend/frontend runners and CI policy regressions. Immutable action refs; dependencies/audits separated from Linux loopback-only runtime; all fourteen feature flags. Remote hosted CI NOT_RUN. Local macOS browser tests do not supply an OS egress namespace. |
| F — Recovery/performance | `ops/recovery.py`, `recovery_contracts.py`, recovery/runtime tests; `tools/rehearse_p20_recovery.py`; four Ops Playwright configs/performance harness and core loading geometry. Native checkpoints, independent current authority, checksums, coupled P03/private/P05 pin, whole-component newer governance preservation, deadline/lock/corruption/interruption/compatibility drills. See OPERATIONS_RUNBOOK.md. |

## Contracts, migration and rights decisions

`P20_V1` health/job/error contracts live under `/api/v2/ops`. OpenAPI3.1.0 currently generates92paths. Additive `.ops/control.sqlite` job state is isolated from accepted financial registries. Backup/authority **V2** is required: V1 recovery evidence lacks the independently retained mutable P03 rights projection and is incompatible. No production migration was run. Current native P01/context/monitor/archive/lab/candidate/assistant stores remain authoritative; no second financial identity/rights/experiment registry was added.

A current authority head/key must be retained independently of backup media. V2 signs all native P03 artifact rights rows; captured/staged/live projections must match the applicable current authority. A post-backup denial followed by loss of the entire serving trio must reject an old granted backup. A missing serving DB cannot be re-attested into fresh permission. Re-attest immediately after rights mutation and after publication adds rows, under drained maintenance; a lost un-attested mutation cannot be reconstructed from stale bytes. This is a qualified operator trust boundary, not production revocation infrastructure.

A P03 pointer may briefly reference a committed publication intent before the conservative post-commit availability receipt. That interval fails closed with503; verified last-good static bytes keep their original pin. Stress verification requires forty successful read cycles and checks any transient refusal explicitly; it never counts rejected reads as zero-mixing proof.

## Reviews and repaired findings

Native SolHigh security review completed scopedPASS after repairing proxy Host spoofing, default/cached legacy DB escape, public slow-body private-worker starvation and exception traceback leakage. Native SolHigh integrity review found candidate full-history truncation, retry fetch after rights withdrawal, pending retry queue overflow, snapshot digest health omission and unbounded SQLite backup waits; it hit usage before its final verdict and is **INCOMPLETE, never PASS**.

Independent `gpt-6-sol` High fallback (spawn metadata; runtime backend identity not exposed) rechecked those repairs, found and verified SQLite URI escaping and control-secret tree exclusions, then reproduced the critical P03 rights rollback. Its final re-review passed the V2 rights projection and three actual preservation tests; it independently executed the rebuilt upstream chain and qualified active-serving recovery drill. Earlier fallback PASS evidence is explicitly superseded by that later critical finding and repaired final review.

Independent `gpt-6-sol` High UX fallback completed scopedPASS after repairing the false v1 market-data ribbon on `/ops`: unit4/browser4/live1/flag-off1/lint/types; keyboard/axe390/768/1024/1440. The full run additionally includes the explicit corrected ribbon assertion. Exact model requests and limitations are retained in `P20-evidence/reviews/`. Optional Astra review NOT_USED; no interrupted review is called PASS.

## Measurements and their limits

The representative browser fixture contains601 synthetic listings. Raw preliminary and corrected twelve-sample lab results are retained under `P20-evidence/performance/`; final-run output will be under the frontend verification directory. Preliminary CLS≈1.069 cold/warm and≈0.720 outage prompted reserved loading geometry; corrected candidate medians≈0.061 and≈0.001. These are observed local lab results, not a P00 improvement claim: no comparable measured P00 baseline was established. Warm LCP≈4.1s remains a limitation. Scripted EventTiming is an interaction-duration candidate, not field INP. Final-tree results supersede these candidate numbers.

`measured-recovery-drill.json` measures backup and loss-to-verified **active P03/P05 serving API** recovery in a newly marked disposable fixture. It does not activate every optional service or measure production RTO/RPO. Current candidate1.29MB backup≈173ms, staging≈169ms, active API recovery≈227ms; active pin/data recovered identically. Separate native store drills check consent withdrawal, session deletion, TEST_STARTED/TEST exposure, model kills and revocation. `job-crash-drill.json` records an actual abruptly exiting worker, durable lease recovery and exactly one successful restarted verification without generation changes.

## Test ledger and acceptance evaluation

**IN_PROGRESS.** Complete final source-bound backend inventory and frontend unit/lint/types/default/all14flags/browser/private/performance runs are active. Do not copy P19 counts into this ledger. Preliminary P20focused99PASS preceded two added recovery regressions; V2 recovery/runtime34PASS; independent critical3PASS and tool executions are recorded. Earlier interrupted full runs were invalidated by mandatory source repairs and are not final PASS. Final commands, counts, skips, source hashes and precise failure dispositions will be entered when complete.

Final required commands are the complete backend and frontend runners, `verify_ci.py --stage dependencies`, actual OpenAPI generation, CI policy validation, the two qualified integration/recovery scripts, actual job crash drill and `git diff --check`. Hosted CI, production identity/tenancy, real providers/licensing, external AI processing, legal/privacy/security approval, human validation and production deployment remain separately blocked or NOT_RUN. The historical16moderate npm development-tool item remains open; a smaller current advisory feed is not a dependency repair or a clean full inventory.

## Rollback and stopping contract

Stop local listeners and fixture executors; disable optional flags. Retain all current governance/head/checkpoints/test exposure/consent/kill state. Restore only verified compatible inactive epochs under the documented authority/fence policy; never replace current authority with stale media. V1 backup manifests cannot be upgraded by editing their version string. Preserve every tracked/untracked user change. No Git reset/clean/stash/revert/commit/push, deployment, production migration, provider activation, real scan/notification or trade is authorized.

**P20 remains IN_PROGRESS until final executable gates pass. Not owner accepted. STOP BEFORE P21.**
