# P20 disposable operations runbook

This runbook authorizes no production operation. Public authentication, source licensing, provider activation, legal/privacy review and P21 release authorization remain blocked. Fixture capabilities prove possession of disposable local state; they are not user identities. Keep backend and frontend listeners on loopback. Do not use real credentials or data.

## Fixture setup and safe startup

Use Python `backend/.venv312/bin/python` (3.12.14), Node26.5.0/npm11.17.0 and installed locked dependencies. Create a new private temporary directory with `mktemp -d`; never point a fixture at a repository, production database or public snapshot. From `backend`, run `.venv312/bin/python -m app.ops.cli init-fixture --workspace "$TR_OPS_ROOT"` after setting `TR_OPS_ROOT` to that directory. The private capability is written to `.ops/fixture.cap`; do not print, log, paste into browser code or commit it.

Set `TR_OPS_AUTH_MODE=DISPOSABLE_FIXTURE`, `TR_OPS_FIXTURE_MODE=1`, explicit absolute store paths below that root, `AUTO_SCAN_ON_STARTUP=false`, `DISABLE_SCHEDULER=1`. Supply the capability to trusted local server processes through their private environment; never use a `NEXT_PUBLIC_` variable. Backend tests use `tests.ops_fixture`; the full-stack disposable builder is `tests.p20_world.build_live`. It composes accepted synthetic services and never fetches a provider.

Start FastAPI with `uvicorn app.main:app --host 127.0.0.1` inside the prepared fixture environment. Startup does not open/migrate a default DB or scan. The supported frontend commands `npm run dev` and `npm run start` use `local-server.mjs`, which binds127.0.0.1, checks the actual socket peer and stamps a private per-process proof before Next handles a request. Direct `next start/dev` cannot activate fixture proxy authority without that proof. Backend configuration must be an HTTP loopback URL. Do not reverse-proxy this fixture listener publicly.

For shutdown, stop accepting work, finish or cancel fixture clients, terminate the frontend/backend gracefully, then inspect durable job states. No scheduler executor is installed by ordinary startup. Never repair a running legacy scan row solely because another process restarted.

## Jobs, interruption and scheduler recovery

Only the explicit `fixture_verify` handler is wired to the P20 operator API/CLI. It verifies an existing generation and cannot scan, publish, notify or trade. `enqueue-verify --key <bounded-idempotency-key>` and `run-one` are explicit commands. Reuse the key after a lost response; do not generate duplicates. `recover-jobs` reclaims expired leases within retry/queue limits. A stale owner/token/fence cannot settle a replacement lease. Inspect `health` and durable counts; PENDING/RUNNING/EXHAUSTED are not successful verification. Retry at most within the recorded attempt limit. A full ledger requires operator inspection; no automatic unbounded deletion/retry.

The generic scheduler accepts only a trusted injected fixture callback; flags alone never activate a real scanner. Do not inject a provider-backed scanner. Drain callbacks before shutdown or maintenance. A callback that ignores cancellation can retain a bounded worker slot until it exits; never terminate its thread and assume completion.

## Provider outages and degraded service

Real providers remain disabled. Synthetic ingestion uses bounded total deadlines, retries, circuit breakers and bulkheads. Late results are discarded; noncooperative timed-out workers retain their slots until exit. Observe class-only failure counters, quarantine and source coverage. Wait for the bounded cooldown or stop the fixture process; do not bypass a circuit by changing source identity. Optional replay/research/model/AI import failures must leave core startup usable. Missing evidence is UNAVAILABLE/BLOCKED, never a predictive PASS.

## Backup and verified recovery

Create private backup and independent authority directories outside the workspace; each must already exist. Keep the authority signing material and latest attested head independently from backup media. Stop/drain writers and clients before asserting `--quiesced`. A boolean and advisory lock alone cannot stop an uncooperative process; verify all participating processes have stopped. The maintenance fence blocks cooperating API serving routes and every `/api/v2/ops` write (health stays readable) during recovery.

From `backend`, use `python -m app.ops.cli` with the installed Python: `attest --backup-root <dir> --authority-root <dir>`, retain the returned authority head separately, then `backup --backup-root <dir> --authority-root <dir> --quiesced`. `verify-backup` additionally requires `--backup-id`. Verify checksums, manifest/schema compatibility and the P03 database/private-artifact/P05 snapshot pin as a coupled group. A verified checksum does not establish current permission.

After any revocation, withdrawal, session deletion, locked-test exposure, model kill or job settlement, keep current governance stores and re-attest the current head. Never restore a stale authority directory/head as present-day authority. Missing or rolled-back authority fails closed. Newer governed components are retained whole or restoration is rejected. Never reset test-window exposure, consent withdrawal, source revocation or model kills.

`restore --backup-id <id> --authority-head <independently-retained-current-head> --backup-root <dir> --authority-root <dir> --quiesced` stages an **inactive epoch**. It does not change live environment paths or activate data. Inspect the staged manifest and every preserved component, recheck current rights/consent/test-lock/kill state, and verify pin integrity before any separately authorized activation. Do not copy individual SQLite files out of a coupled epoch. No production activation is authorized here.

On interruption, preserve the last-good live workspace and completed backup. Run `reconcile` with the two private roots to remove incomplete staging, then verify the prior complete backup. Corrupt checksums, unsafe paths, mixed pins, incompatible schemas and authority mismatches require a new valid backup/current authority; do not edit manifests to force acceptance. Staging duration is not end-to-end recovery time, and backup age is not measured data-loss RPO.

## Rights revocation and snapshot invalidation

Apply withdrawal through the existing authoritative rights/consent store, stop restricted processing and recheck current authorization. Purge/reconcile retained context under existing phase contracts. Regenerate only disposable authorized snapshots. Offline bytes are not proof of current authorization; do not relabel an old generation as current. Quarantine malformed/partial snapshots and retain a verified last-good generation with its original pin and age. If live/static pins differ, operator health must show the mismatch.

## Security incidents

Stop the local listeners and optional features; preserve bounded content-free audit metadata and immutable receipts. Rotate the fixture capability by creating a fresh disposable workspace, never by editing a marker into acceptance. Do not retain private request bodies, passages, URLs, account tokens or exception traceback content as telemetry. Investigate unauthorized requests against host/origin/socket/capability controls. Public authentication and cross-user production tenancy require separate design/approval; do not expose a fixture to compensate.

## Storage, schema and rollback

Use disposable copies for migration/rollback drills. P20 adds an isolated `.ops/control.sqlite` job ledger and versioned recovery manifests; it does not replace accepted identity/rights/experiment registries or frozen legacy mathematics. Disable optional frontend flags and stop listeners to roll back P20 activation. Keep current governance and test exposure; never downgrade by restoring stale permissions. Preserve all user working-tree changes. Do not run Git reset/clean/revert or overwrite databases as a rollback shortcut.

## Feature kill switches and CI troubleshooting

Unset optional `NEXT_PUBLIC_TR_V2_*` flags to remove views; backend feature gates remain independently enforced. `AI_ENABLED=false` and disabled external adapters leave the workstation usable. A model key cannot activate inference. Existing P18 kill/operations authority remains authoritative and candidates never enter production scoring.

Run `backend/.venv312/bin/python tools/verify_ci.py --stage all --output <private-evidence-dir>` only after implementation freezes. `--plan` executes nothing. Inspect each command, exit, JUnit inventory, source hash and log; a changed tree invalidates an aggregate final verdict. Fix failures and rerun affected gates, then obtain independent re-review. Hosted CI is NOT_RUN until actually executed. Linux hosted runtime uses an isolated network namespace; local macOS browser tests use synthetic fixtures/mocks and do not provide an OS-level egress sandbox. Do not describe those controls as equivalent network isolation. Network-enabled dependency installation/audits are separate from runtime tests.

The full npm inventory retains the historical16moderate development-tool issue unless dependencies are actually repaired. A later smaller advisory feed is not evidence of a dependency fix. Production audits must pass separately. If a new advisory appears, stop the CI exception path and review it explicitly; never ignore the audit exit without a recorded policy disposition.


## P03 mutable rights and the V2 recovery authority

P20_BACKUP_V2 and P20_AUTHORITY_V2 include a signed projection of every P03 artifact rights row. Re-attest after publication adds rights rows and immediately after any revocation, under drained maintenance, retaining the latest head independently before resuming. If the serving DB is lost, an older backup whose projection differs from current authority is rejected; a missing DB cannot be re-attested into fresh permission. Pre-V2 recovery manifests are incompatible and fail closed. This projection records current native policy metadata; it is not a duplicate rights evaluator or a grant. Loss of an un-attested out-of-band rights mutation cannot be reconstructed from stale media; protected operational writes must retain their authority before acknowledging completion. Production revocation/authority integration remains a release gate.

**Attestation never lowers anchored history (8 Nov 2026 red-team repair).** The authority also retains compact high-water marks: a fixed-width key for every P03 artifact whose rights class is not the fixture grant, per-table count/prefix digests of the P16 lab registry and per-model chain heads of the P18 model log. `attest` refuses, with `attestation would regress anchored history`, `would drop a governed store` or `would shrink the configured inventory`, when a rolled-back live store or an unset store path would erase an attested denial, consumed test window, model kill or governed store; it also refuses to write an authority record that could not be read back (size limit). Deliberate overrides are explicit operator arguments, each recorded as a new head: `attest --allow-rights-regression` (lift a P03 denial) and `attest --allow-inventory-change`. There is deliberately no override for lab/candidate history. Residuals: monitor consent events, the market/rights database, context, archive and assistant stores are protected only by whole-store digests (a rollback followed by an operator re-attest is accepted; consent events are not prefix-anchored because workspace erasure legitimately deletes them); an authority record written before the `history` field existed imposes no anchor check on its first re-attest.

A published restore epoch is a signed inactive directory with a closed membership: every staged root name must be an expected store or checkpoint (the only tolerated extras are the two empty native lock siblings `TR_LAB_DB_PATH.lock` and `TR_CANDIDATE_OPS_DB_PATH.checkpoint.lock`); backup-sourced SQLite is copied byte-for-byte and digest-checked as staged, trees and checkpoints equal their manifest members, and a preserved governed store must equal the live governance digest it was copied under. The per-file digest map is taken once, rechecked immediately before publication and signed (HMAC) into `restore-receipt.json`. `python -m app.ops.cli verify-epoch --backup-root <dir> --authority-root <dir> --epoch restore-<id>` (or `RecoveryManager.verify_epoch`) rechecks it read-only. Known residuals (R-P20-07..09): the SQLite logical digest ignores `user_version`/`application_id`/free-page residue, and file modes and empty directories are not recorded. This detects later modification of the epoch; it still does not make the backup directory itself a trusted store against an actor who also holds the signing material.

The measured activation rehearsal covers the active P03/P05 serving API in a newly marked disposable workspace. Native registry/consent/kill preservation has separate store-level drills; the measured serving rehearsal does not claim complete multi-service process activation or production recovery time.


---

# P21 staged release runbook (documented and rehearsed on disposable state; NOT executed against any real environment)

**Nothing below may be run against production on the strength of this document.** Every step marked 🔒 needs a named human approval recorded as a signed gate approval (`docs/RELEASE_MANIFEST.md`). Activation blockers that exist today: no deployment target or account, no authentication/tenancy, no licensed data, no counsel determination, no operators/on-call roles, hosted CI never run.

## 0. Preconditions (all must be true; `tools/release_gate.py preflight --tier <T> --public` must exit 0 and still does not authorise anything)
1. 🔒 The tier's gates in `release/gates.json` all pass for the **exact candidate digest** (owner-held keyring, trust-root pin and sequence floors).
2. 🔒 `CORE.OPS.DEPLOYMENT_APPROVAL` approved by owner **and** operator for this target, region and rollback plan.
3. The fixture mode flags are **off**: `NEXT_PUBLIC_TR_V2_FIXTURE_MODE`, `TR_*_FIXTURE_MODE`, `TR_OPS_FIXTURE_MODE`. Note: the v2 API is currently loopback-plus-capability only (`PUBLIC_ACCESS_BLOCKED`); making it publicly reachable is **new engineering** (authentication, tenancy), not a configuration change.
4. `AUTO_SCAN_ON_STARTUP=false`, `DISABLE_SCHEDULER=1`, `AI_ENABLED` unset/false until the scheduler and AI gates are explicitly approved.

## 1. Candidate identity and verification
`release_gate.py candidate` → record digest D. `assemble --dest <empty dir>` and `verify-tree` must report `ok`. Install the locked environment in the assembled tree (`backend/requirements-ci.lock`, `backend/constraints-py312-verified.txt`, `frontend/package-lock.json`; Python 3.12.x per `.python-version`, Node per `.node-version`) and run the backend and frontend gates there. A candidate that does not reproduce byte-for-byte, or contains `secret_findings`, does not ship. Machine-specific paths in the tree (list in the evidence ledger) must be reviewed.

## 2. Tier selection and flags
Exactly one tier is declared in the manifest. Flags may not imply a higher tier (research flags ⇒ `FULL_RESEARCH`; assistant/AI flags ⇒ `AI_ENABLED`); the preflight refuses escalation and `FIXTURE_MODE_IN_PUBLIC_RELEASE`. Frontend flags are build-time (`NEXT_PUBLIC_TR_V2_*`): rebuild per tier; verify with the flag-off production tests (`tests/prod-flagoff`).

## 3. Secrets and credentials
Secrets live in the platform secret manager, never in the repository, image, logs or manifest; the candidate scanner blocks key-shaped literals. The approval **keyring, trust-root pin and sequence floors are held by the owner outside the tree**. Provider keys are issued only after the provider gate; a chat subscription is not an API credential; no adapter activates from a credential alone (P19).

## 4. Backup and migration order (all stores are created by idempotent per-store `upgrade()`; **P21 adds no schema**)
1. Quiesce writers (scheduler off, no job running). 2. `python -m app.ops.cli attest` then `backup --quiesced` (P20 `RecoveryManager`; every verb takes `--backup-root` and `--authority-root`, both outside the workspace): private, checksummed, bounded; `verify-backup` must report PASS. 3. `restore` into a **new inactive epoch** on a separate path and `verify-epoch`; the live store is never edited in place. 4. Stage the upgrade of each store on the epoch copy in dependency order: identity/rights → market/scan generations (P03) → serving/snapshot (P05) → context/finance (P10/P11) → monitor (P14) → archive/lab (P15/P16) → event studies/candidates (P17/P18) → assistant (P19). 5. Verify: API contract, generation pinning, rights reconciliation, snapshot manifest. 6. 🔒 Activate the epoch only after the operator approval; keep the previous epoch untouched for rollback. Irreversible data changes: none introduced by P21; any future one needs its own rehearsal and approval.

## 5. Generation, snapshot, rights and consent reconciliation
Keep the **last-good scan generation** and its manifest-verified snapshot. Before and after activation, `reconcile` must confirm that current rights denials, consent withdrawals, session deletions, consumed research test windows and model kill switches are **not** reopened by the restored data (P20 fails closed otherwise). Static snapshot integrity: `read_snapshot` verifies the manifest; a corrupt snapshot must fall back to the last-good one or refuse (rehearsed). Cache/CDN: invalidate by generation id on publish and on rights revocation; offline copies must display "not current" (rehearsed in journey J10).

## 6. Scheduler activation (🔒 separate approval)
Not part of release. Prerequisites: approved sources and licences, a signed deployment approval, an owner-approved scan window, alerting for failed scans, and a tested pause. Scans are never started by the release tooling.

## 7. Health checks, smoke tests, monitoring and incident response
`/health` (liveness) and `/api/v2/ops/health` (component states, optional capabilities) after every activation; smoke: leaderboard pinned generation, one stock evidence, compare, a screen, snapshot read, rights denial of a blocked source, assistant disabled. Monitoring is **UNCONFIGURED** (no hosted monitoring exists): before launch define alerts for scan failure, stale generation (>18h), snapshot mismatch, 5xx rate, `RATE_LIMITED`/`CONCURRENCY_LIMITED` rates. Incident response: roles unassigned (decision D-10); CERT-In 6-hour reporting path and a designated point of contact are required by the Direction; kill-switches: `DISABLE_SCHEDULER=1`, `AI_ENABLED=false`, `TR_CANDIDATE_MODELS_KILL`, per-source rights revocation, the legacy-scan guard (`SCAN_DISABLED`).

## 8. Rollback
Triggers: failed smoke test, generation mismatch, rights regression, 5xx above threshold, integrity failure, any compliance finding. Steps: stop writers; re-point to the previous epoch/last-good generation; re-run `reconcile`; confirm denials still hold; confirm the previous manifest still verifies; record the event. **A rollback must never resurrect a withdrawn permission, consent or locked research window** — enforced by P20 for stores and by the owner-held sequence floors for release approvals. Release approvals expire and are revoked by a higher-sequence `REVOKE`.

## 9. Operator pause / kill
Pause: scheduler off and maintenance lock (jobs refuse while locked). Kill: revoke the source rights (public and model-provider use stop promptly), set the AI/model kill switches, withdraw the release approval (`REVOKE`), invalidate CDN/snapshot. Each is rehearsed in the tests listed in `docs/phase-reports/P21.md`.

## 10. Post-release verification
Re-run the smoke set; compare the live OpenAPI hash with the manifest `api_schema_hash`; confirm flags equal the manifest; confirm no fixture banner; confirm analytics/scripts match the approved vendor list; record the result against the candidate digest.

## 11. Rehearsals performed (disposable local state, no network)
Staged restore into an inactive epoch and measured activation; corrupt/tampered backup refused; swapped or forged staging refused; interrupted backup/restore keeps last-good; revocation during restore aborts publish; withdrawal/consent/test-window/model-kill preserved across stale restore; corrupt snapshot and provider/API outage; optional-capability failure leaves CORE serving; corrupt release manifest and forged approvals fail closed; approval-store rollback detected. Evidence: `docs/phase-reports/P21-evidence/drills/`.
