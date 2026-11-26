# TrendRadar P20: Opus adversarial review (read-only)

Reviewer: Claude Opus 5.5 (claude-opus-5-5). Repo: HEAD 3978dbb plus the uncommitted tree, which was frozen for this review. No repo file was edited.
All probes are throwaway pytest files under `opus-review/probes/`. They ran with `PYTHONDONTWRITEBYTECODE=1 AUTO_SCAN_ON_STARTUP=false DISABLE_SCHEDULER=1 backend/.venv312/bin/python -m pytest <probe> -q -s -p no:cacheprovider --basetemp=<scratch> --rootdir=<scratch>/probes`, run from `backend/`. They used disposable temp fixtures only, with no network and no servers.

## Verdict: FAIL (scoped)
- 1 HIGH finding, reproduced: a parser mismatch lets requests skip the boundary entirely.
- 2 MEDIUM recovery-integrity findings, reproduced.
- 3 LOW findings, reproduced.

## Findings

### F-01 HIGH: whitespace in AI_ENABLED skips the whole OpsBoundary for /api/v2/assistant (EXECUTED)
- **Where:** `backend/app/ops/security.py:75-76` checks the flag with `os.getenv("AI_ENABLED","false").lower() not in ("true","1","yes")`, with no strip. The app checks it with `backend/app/ai/policy.py:40`, which does `.strip().lower()`.
- **Mechanism:** For a value like `"true "`, `" true"`, `"TRUE\t"` or `"1 "`:
  - The boundary decides the feature is "disabled". Lines 209-212 then hand the request straight to the app, before the peer, Host, Forwarded, capability, Origin, CSRF, rate, body-limit and fence checks.
  - `monitor_gate`/`GatedRoute` decide the feature is enabled and serve the request.
- **Probe:** `probes/test_probe_boundary.py::test_B1`, `probes/test_probe_b1full.py`. The request came from a public peer 203.0.113.9, with `Host: rebind.evil.example:8000`, a foreign Origin, `Sec-Fetch-Site: cross-site` and no `X-TR-Ops-Fixture`.
- **Observed:**
  - Control with `AI_ENABLED=true`: 403 `PUBLIC_ACCESS_BLOCKED`.
  - With `AI_ENABLED='true '`: `GET /capabilities` 200 `ENABLED_FIXTURE`, `GET /usage` 200, `POST /plan` 200, `POST /answer` 200, `DELETE /sessions/{id}` 200.
  - The same happened with `TR_OPS_AUTH_MODE=PRODUCTION` and with it unset. The controls there returned 403 `PRODUCTION_AUTH_UNAVAILABLE`, but the bypass still returned 200.
  - So the "production auth fails closed" guarantee does not hold here, and a DNS-rebinding page could read the responses.
- **Second symptom:** `/api/v2/ops/health` reports the assistant as `DISABLED/ASSISTANT_DISABLED` while it is actually serving (`probes/test_probe_health_ai.py`). The cause is `service.py:117,123`, which uses the same unstripped parsing.
- **Expected:** 403 from the boundary for every variant, and health matching what actually runs.
- **Fix:**
  1. Never delegate "disabled" requests to the app without the boundary's checks. Either return the refusal from the boundary itself, or run the full peer/host/capability checks before the disabled-feature shortcut.
  2. Use one shared predicate (`app.ai.policy.feature_enabled()`) in the boundary and in health.
  3. Reject non-canonical flag values at startup.
- **Test:** parametrize `AI_ENABLED` over the variants above × {DISABLED_FIXTURE/PRODUCTION/unset auth mode} × public peer with no capability, and assert 403 plus consistent health.

### F-02 MEDIUM: restored epoch is not tied to the verified backup content; backup files swapped after verification reach the epoch (EXECUTED)
- **Where:** `backend/app/ops/recovery.py`.
  - `_verified_backup` hashes each file (l.598-664).
  - `restore_to_epoch` re-reads the same payload paths later (l.715-739). In between it computes the authority and several SQLite digests, which can take seconds.
  - For governed stores, nothing checks that the staged copy's digest equals `current[name]` / `manifest.governance`.
  - The final recheck (l.747) looks only at live state.
  - The epoch is published inside the backup root (l.711), and `restore-receipt.json` holds no member digests.
- **Probe:** `probes/test_probe_toctou.py::test_P3`.
  - Live `source_rights.granted=0`, attested and backed up.
  - Right after verification (hooked at the first `_authority_record` call), payload `SQLITE_DB_PATH` was replaced with a copy where `granted=1`.
  - Observed: restore succeeded with live granted=0, epoch granted=1, preserved=[]. The same backup then fails `verify_backup` ("member checksum mismatch"), which shows the epoch held unverified bytes.
  - `test_P4`: the published epoch's monitor consent can be edited after publication. The receipt keys are only `authority_head, backup_id, created_unix_ns, fixture_id, inactive, preserved_current_components, schema_version`, and there is no epoch-verify API.
- **Precondition:** write access to the private backup root (backup media) during or after restore. Signatures exist precisely to defend against this actor.
- **Fix:**
  1. Copy each member from the file descriptor that was hashed, or re-hash every staged member against the manifest digest.
  2. After staging, assert `_sqlite_logical_digest`/`_tree_digest` (and checkpoint digests) of every governed staged store equals `current`.
  3. Write per-member digests into a signed (HMAC) epoch receipt, and add `verify_epoch()`.
  4. Consider staging epochs outside the backup-media root.
- **Test:** the swap-after-verify hook above must raise and publish no epoch, and an epoch edited after publication must fail `verify_epoch`.

### F-03 MEDIUM: attestation accepts any state, so a rolled-back store re-attests over a recorded denial or consumed test window (EXECUTED)
- **Where:** `recovery.py:490-516`. `attest_current_governance` records the current digests without checking them against the previous authority record. The only regression guards are "missing serving DB" and the native-checkpoint consistency check.
- **Probe 1:** `probes/test_probe_recovery.py::test_P1` (P03 serving rights).
  - Sequence: attest, backup, `rights_class='UNKNOWN'` (API returns 403), attest H2. Then the live serving DB is replaced out-of-band with the older granted bytes, and the operator re-attests as the runbook says.
  - Observed: attest accepted, `previous_head==H2` (the chain knew about the denial), restore staged `SYNTHETIC_ONLY`, live API 200.
- **Probe 2:** `probes/test_probe_lab_rollback.py::test_P5` (P16).
  - Sequence: consumed `TEST_STARTED`/`TEST`, attested. Then the lab DB and its sibling checkpoint are rolled back together, as a consistent pair, with mode 0600.
  - Observed: re-attest accepted, the epoch has 0 `TEST_STARTED` records, and `reserve_test` returns True again.
- **Contradicts:**
  - The `_serving_rights` docstring: "retained in independent authority even if the entire serving group is lost".
  - The runbook: "Never reset test-window exposure ... source revocation".
- **Fix:** keep append-only high-water state in the authority and refuse attestations that regress it, unless there is a separately signed explicit re-grant or reset operation:
  - for P03, a ledger of (scan_run_id, path) rows ever attested non-SYNTHETIC_ONLY;
  - for lab, candidate and monitor-consent/event tables, a history-prefix digest per table, checked with `_assert_extension` against the authority anchor;
  - refuse a governed store going from present to ABSENT.
- **Test:** the two sequences above must raise at `attest_current_governance`.

### F-04 LOW: /api/v2/ops/* is outside the maintenance fence and changes governed state (EXECUTED)
- **Where:** `security.py:290` (`category != "ops"`). `P20_JOB_LEDGER` is governed (`recovery.py:47`).
- **Probe:** `probes/test_probe_fence.py`. While `RecoveryManager._locked()` was held, serving returned 503 `MAINTENANCE_ACTIVE`, but `POST /api/v2/ops/jobs/verify` returned 200 PENDING. The next `create_backup` failed with "current governance differs from authority".
- **Impact:** this fails closed (availability only). It does make the runbook line 27 claim, "maintenance fence blocks cooperating API reads/jobs", inaccurate.
- **Fix:** fence ops mutations, or take the job ledger out of governance, and fix the docs.

### F-05 LOW: paths are put raw into SQLAlchemy URLs (`f"sqlite:///{path}"`) in recovery (EXECUTED, parsing only)
- **Where:** `recovery.py:337` (`_verify_native_checkpoint`). The same pattern is in pre-existing `serving/service.py:41` and `context/service.py:52`.
- **Probe:** for a path `.../q?x/lab.sqlite`, SQLAlchemy gives `url.database=.../q` and creates an empty file `q`.
- **Impact:** the result fails closed (path mismatch or schema error), but it touches a different file. The earlier repair of URI escaping only covered `_sqlite_copy`.
- **Fix:** use `URL.create("sqlite", database=str(path))` or a `creator` with `as_uri()+"?mode=ro"`. Also reject `?`, `#` and `%` in `_inventory`.

### F-06 LOW: a double-encoded non-UTF-8 path gives 503 plus an ERROR log before any authentication (EXECUTED)
- **Where:** `security.py:61`: `unquote(errors="strict")` raises `UnicodeDecodeError`, which is not an `OpsError`.
- **Probe:** `probes/test_probe_path.py`: `GET /api/v2/ops/%25ff` returned 503 `OPERATION_UNAVAILABLE` and logged `operational request failed class=UnicodeDecodeError`.
- **Impact:** any peer can generate ERROR log entries and error telemetry. The log content is free of request data.
- **Fix:** catch `UnicodeDecodeError` and return 400 `AMBIGUOUS_PATH`.

## Attempted without finding a defect
- **Backup/authority:**
  - V1 or altered schema, a re-signed unsafe member path, oversized manifest (read by static review).
  - A key cannot come from the backup (it is not in the payload).
  - Missing `latest.json` with the key present refuses re-bootstrap.
  - Missing serving DB cannot be re-attested.
  - Placeholder empty serving DB (static reasoning): it is preserved as live or fails P05 validation, so no grant is resurrected.
  - Partial trio rejected; mixed pin rejected; inventory/env changes rejected.
- **Boundary:**
  - Mapped IPv4 `::ffff:127.0.0.1` is accepted as loopback, which is correct.
  - `0.0.0.0` peer, missing client, `localhost.` Host, `X-Forwarded-Host` pointing to evil, and `%2561ssistant` double-encoding are all refused.
  - `X-HTTP-Method-Override` is ignored.
  - Disabled-route passthrough for serving, context, finance, scan and legacy: each route checks the same flag as the boundary, so only AI_ENABLED differs.
  - No websocket or mounted apps.
- **Next proxy:** read only. It strips the browser-supplied capability, checks listener proof plus Host, Origin and Sec-Fetch-Site, and requires a loopback backend. Residual: any local process, or a GET with no Origin from the same site (e.g. localhost on another port), can use the proxied capability. This is documented in the local trust model.
- **Jobs and resilience (read only):**
  - Fenced token/fence/lease checks on complete, fail and heartbeat.
  - Retry is bounded by the pending limit.
  - Rights are authorized before each fetch attempt and after the fetch.
  - Guard release happens exactly once on the timeout and late-finish paths.
  - Residuals: wall-clock `time.time()` leases; 64 global slots can be pinned permanently by callbacks that never exit (documented).
- **Honest claims:** P20.md, OPERATIONS_RUNBOOK.md and the /ops UI make no claim of production readiness or production auth, no field INP, no P00 improvement, and no clean npm inventory. The only inaccuracy is the runbook fence wording (F-04). There is also a small gap: the runbook says "inspect the staged manifest", but the epoch has no manifest (F-02).

## Not examined / limitations
- No live uvicorn/Next servers, so the real HTTP parser (h11/httptools) was not tested against the boundary.
- No browser or CSRF execution.
- Multi-process SQLite contention for jobs: static review only.
- Context ingest was read, not fuzzed.
- `frontend/local-server.mjs` and `proxy.ts`: static only.
- Health's per-request full `verify_backup` cost (up to 2 GiB) was not measured.
- Static export/snapshot builder and P05 static pages were not re-audited.
- Scope does not cover P15–P19 internals beyond the boundary paths above.
