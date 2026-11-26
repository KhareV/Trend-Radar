# P20 delta security review of the F-01..F-06 repairs (read-only)

Reviewer: Claude Sonnet 5.5. No repo file was edited. All probes are throwaway files in `/private/tmp/claude-501/-Users-Home-Downloads-trendradar-milestone-1-Trend-Radar/8c7ace59-c0a0-43b0-b216-3391e386eaa0/scratchpad/delta-review/probes/` (`test_delta_probes.py`, `routes.py`). Each pytest run used disposable `--basetemp` dirs under the delta-review scratch dir, with no network and no servers.

Run from `backend/`:
`PYTHONDONTWRITEBYTECODE=1 AUTO_SCAN_ON_STARTUP=false DISABLE_SCHEDULER=1 .venv312/bin/python -m pytest <node> -q -s -p no:cacheprovider --basetemp=<scratch>/btN --rootdir=<scratch>/probes`

## Verdict: PASS_WITH_RESIDUALS (scoped to F-01..F-06 and the code they touched)
- The six findings are fixed.
- F-01, F-04, F-05 and F-06 are VERIFIED_FIXED.
- F-02 and F-03 are FIXED_WITH_RESIDUAL.
- The repair introduced one new defect, N-1 (LOW-MEDIUM, availability): the authority record can grow past the reader's size limit.
- Fix N-1 before calling the delta clean.
- None of the findings below is a new route to serve revoked or denied data to an unauthenticated peer.

Baseline: `tests/test_ops_redteam_repairs_p20.py` runs 44 passed (executed).

## F-01 (HIGH) VERIFIED_FIXED

### Executed
- **Boundary vs app flag gates.**
  - I enumerated every route of the real FastAPI app (`probes/routes.py`).
  - Each route the boundary treats as "disabled, pass through" belongs to one of these gates:
    - assistant, via `monitor_gate` in `main.py` using `policy.feature_enabled()`;
    - candidates, event-studies, monitor, replay and research, via `main.py` `monitor_gate`, where `os.getenv(flag) != "1"` gives a 403;
    - context and finance, via the `default_deny` router dependency using `fixture_mode()`, which is `== "1"`;
    - serving, compare and stocks evidence, via `configured_store()`, which requires `== "1"`;
    - `/api/v2/scans/status`, via `!= "1"`, which returns UNCONFIGURED;
    - `/api/scan`, via `!= "1"`, which returns 503.
  - Every one of these tests the same literal `"1"` as the boundary, so `!= "1"` agrees with `!= "1"`.
- **Flag spellings other than `"1"`.**
  - I set `"1 "`, `" 1"`, `true`, `TRUE`, `yes` and `01` against 9 gated paths from a public peer (`test_other_flag_spellings`, 54 cases).
  - All were refused by the application: 403 `*_DISABLED` for candidates, event-studies, research, replay, monitor, context and finance.
  - `/api/v2/serving/status` returned 200 `RIGHTS_BLOCKED`, and `/api/v2/scans/status` returned 200 `UNCONFIGURED`, both inert refusals.
- **Path variants with `AI_ENABLED="true "` and `TR_ASSISTANT_FIXTURE_MODE=1`** (`test_path_variants_with_ai_on`, 12 cases, public peer, no capability).
  - Trailing slash, `/API/V2/...`, `%63apabilities`, `%2563apabilities`, `%2F`, `;x=1` and a `?x=%ff` query all gave 403 `PUBLIC_ACCESS_BLOCKED` from the boundary.
  - `//` and `%00` gave 400 `AMBIGUOUS_PATH`.
  - None returned 200.
- **`/api/scan`.** With `TR_LEGACY_SCAN_ENABLED="1 "`: `/api/scan` returned 503 `SCAN_DISABLED`, `/api/scan/` returned 403 from the boundary, and `/API/scan` returned 404.
- **Policy import cannot raise.** With `app.ai.*` imports forced to raise, `_feature_disabled("/api/v2/assistant/x")` returned True and did not raise.
  - The `except Exception: pass` keeps the result at "off".
  - The application's own `monitor_gate` then returns 503, since it imports the same module.

### Static
- `ai_switch_on()` and `policy.ai_enabled()` use the same strip/lower and the same set `{"true","1","yes"}`.
- The policy consultation can only turn `off` into False, so it can only add checks, never remove any.
- Casefolding or percent-decoding in `_path` can make the boundary see a different path than the app only in the stricter direction. Application routes are case-sensitive ASCII literals, and decoded `..` and `//` are refused.

### Residual (LOW, not a bypass)
- `ops/service.py` health reports the assistant as AVAILABLE or UNAVAILABLE from `ai_switch_on()` alone.
- Executed: `AI_ENABLED=true` with `TR_ASSISTANT_FIXTURE_MODE` unset gave health `AVAILABLE/LOCAL_USAGE_ONLY_EXTERNAL_OFF`, while `/api/v2/assistant/capabilities` returned 403.
- This overstates availability. Use `policy.feature_enabled()` in health as well.

## F-02 (MEDIUM) FIXED_WITH_RESIDUAL

### Verified (executed, repo tests plus static reading)
- Trees are compared per file to the manifest.
- Governed SQLite stores are compared by logical digest to `manifest.governance`.
- Checkpoints are compared to the manifest.
- The repo's swap-after-verify test passes.
- `verify_epoch` is correct on the paths I read:
  - the HMAC is checked first;
  - the check is read-only, the epoch must be a `restore-*` directory directly under the backups root, and symlinks are refused through `_safe_tree`;
  - the file set is compared exactly and a top-level `restore-receipt.json` is excluded.
- The receipt schema change is additive. No caller parses the old receipt: `cli.py`, `tools/rehearse_p20_recovery.py` and the tests only use the `restore_to_epoch` return value. `tools/rehearse_p20_recovery.py` does `copytree` of the epoch, which still works.

### Residual R-2a (LOW-MEDIUM, EXECUTED): staged files can change between verification and receipt signing
- **Where:** `recovery.py` around l.841-880. The receipt `files` map is computed with `_file_digest` over the stage after the manifest comparison and after several multi-second rechecks (`_serving_rights`, `_authority_record`, `_governance`, `_serving_fingerprint`). It is not derived from the verified digests.
- **Executed:** `test_F02_swap_staged_between_verify_and_receipt` hooked the first `_serving_rights(stage/...)` call, which runs right after the verification loop, and inserted a forged consent row into `stage/TR_MONITOR_DB_PATH`. Output:
  - `restore OK; verify_epoch: {... 'integrity': 'PASS'}`
  - `forged rows in epoch: (1,)`
  - So the tampered bytes end up in a signed epoch that `verify_epoch` blesses.
- **Precondition:** write access to the backup root during restore. The stage name is random but listable.
- **Fix:**
  1. Build the receipt `files` map from the digests computed during verification.
  2. Immediately before `os.replace`, re-hash the stage once and require it to equal that verified map.
  3. Ideally stage under a 0700 directory outside the backup root and rename.
- **Test:** the hook above must raise and publish no epoch.

### Residual R-2b (LOW, EXECUTED): a non-governed SQLite store is staged from a payload that is only re-hashed afterwards
- **Where:** `recovery.py` `elif _file_digest(base / "payload" / name)[0] != members.get(name)`. This hashes the payload again. It does not hash the staged copy, which was produced earlier by `_sqlite_copy(payload)`.
- **Executed:** `test_F02_unpaired_serving_db_swap_during_copy` removed `TR_SERVING_PRIVATE_ROOT` from the inventory. It swapped a forged payload in only for the duration of the `_sqlite_copy` call, then restored the original bytes.
  - `epoch serving label: ('FORGED',)`
  - `verify_epoch: PASS | verify_backup: PASS`
- **Scope:** the only non-governed SQLite store is `TR_SERVING_DB_PATH`.
  - When it is paired with `TR_SERVING_PRIVATE_ROOT`, the staged logical fingerprint is compared with the earlier payload fingerprint, so this is covered.
  - It is reachable only for an unpaired serving DB.
  - The rights table is still checked against the authority, so only non-rights content can change.
- **Fix:**
  - Record a logical digest for every SQLite member in the manifest and compare the staged copy, or
  - copy each payload member once through the hashed descriptor into a private temp file, verify it against the manifest, and derive everything from that file.

## F-03 (MEDIUM) FIXED_WITH_RESIDUAL

### Executed
- The repo tests pass: P03 denial lift refused, lab pair rollback refused, store-drop refused, legitimate extension accepted. The `allow_rights_regression=True` override works and produces a new head.
- **Lab env-var repointing and unsetting.** Pointing `TR_LAB_DB_PATH` at a fresh empty lab DB is refused. Unsetting it is also refused. Both fail with `attestation would regress anchored history: P16 registry tr_lab_experiment, ...`. Anchors are keyed by component name, not path, so an inventory change cannot hide a regression.
- **P03 denial replaced by a renamed row.** Statically verified: the check requires each previously denied `(scan_run_id, path)` to still be non-`SYNTHETIC_ONLY`. A deleted, renamed or re-granted row is therefore flagged. A new scan run does not cancel an old denial.
- **Lab prefix design.** Per-table digests are over `LabStore._snapshot()` row digests, the same structure the lab's own checkpoint uses. A legitimate append passes (repo test).
- **Candidates.** The per-model anchor is `n` plus the chain hash at position `n-1`. This is sound if `chain_hash` chains previous events. `_verify_native_checkpoint` runs the snapshot first, so the chain is verified.
- **Backup and restore.** They compare `governance`, `inventory` and `serving_rights`, not `history`. This is consistent, because any history change also changes the whole-store digest or `serving_rights`.

### Residuals

1. **Unanchored stores (LOW-MEDIUM, EXECUTED; documented by the coordinator in runbook l.62).**
   - Only P03 denied rows, P16 lab tables and P18 model heads are anchored.
   - `test_F03_monitor_consent_rollback_reattest` printed `monitor consent rollback accepted: True`: after revoking consent and attesting, swapping the old monitor DB back and re-attesting was accepted.
   - Any other store (SQLITE_DB_PATH rights, context, archive, assistant) is protected only by whole-store digests, so a rollback plus re-attest succeeds.
   - Monitor consent events are legitimately erasable, so prefix-anchoring needs a design change.
   - Honest wording: "attest cannot be used to launder a rollback of P03/P16/P18 history only".

2. **Inventory shrink is accepted (LOW, EXECUTED; documented).**
   - Unsetting `TR_MONITOR_DB_PATH` and attesting was accepted (`inventory shrink (monitor) accepted: True`).
   - The "drop a governed store" check applies only to names still in the inventory.
   - Fix: require `previous["inventory"]` to be a subset of the new inventory unless an explicit flag is given.

3. **Old authority records without `history` (LOW, static).**
   - `previous.get("history", {})` means a pre-repair signed record imposes no regression check on the first re-attest.
   - Replacing `latest.json` with an older signed record is an authority-root rollback, which is out of this repair's scope.
   - `AUTHORITY_SCHEMA` was not bumped.
   - Suggest bumping the schema, or refusing records without `history` once, so the grandfathering is explicit.

4. **Usability (LOW).** Lab and candidate regressions have no sanctioned override. P03 can be lifted only via the library argument `allow_rights_regression=True`, and the CLI `attest` has no flag for it. The runbook calls it an "operator argument".

5. **No `verify-epoch` CLI subcommand.** `verify_epoch` exists only as a method. The runbook (l.64) names the method; add a CLI wrapper.

## N-1 (NEW, LOW-MEDIUM availability, EXECUTED): the P03 denial anchor can make the authority record unreadable, and the failure is permanent
- **Where:** `recovery.py` `_history_anchor` stores every denied `[scan_run_id, path]` verbatim (up to `MAX_DENIED_ROWS`=5000) in the signed authority record. `_read_json` caps metadata at `MAX_MANIFEST_BYTES` (2 MiB). `_atomic_json` has no size check on write.
- **Reproduction (`test_F03_denied_ledger_size_brick`):** insert 5000 `UNKNOWN` rows with 450-character artifact paths into `tr_scan_artifact` of a disposable serving DB, then attest. Output:
  - `inserted 5000 denied rows`
  - `attest OK; latest.json size = 2486078`
  - `AUTHORITY NOW UNREADABLE: unreadable metadata`
  - `re-attest -> unreadable metadata`
- **Effect:** after the over-limit write, every `_authority_record()` fails. Attest, backup, restore and health's backup check all fail closed, and attest cannot repair it because it re-raises when `latest.json` exists but is unreadable. Only manual authority reset recovers.
- **Trigger:** denied rows with paths longer than about 380 bytes on average, or similar growth. Path length is not bounded in `store_artifact`.
- **Fix:**
  1. Anchor the denial set by digest plus count, or store per-row sha256 hashes at about 70 bytes each (5000 rows is about 350 KB).
  2. Add a hard size check before `_atomic_json` writes the authority record.
  3. Raise or separate the reader limit for authority records.
- **Test:** the scenario above must not leave an unreadable authority record.

## F-04 (LOW) VERIFIED_FIXED
- `security.py` l.305: `fence = shared_workspace(cfg) if cfg and (category != "ops" or mutation) else nullcontext()`.
- Executed: the repo test `test_ops_job_enqueue_is_refused_while_maintenance_lock_is_held` passes (503 `MAINTENANCE_ACTIVE` on the POST, health still 200, and the following backup succeeds).
- Static: the fence is held across `await self.app(...)`, health GET stays unfenced, and the worker path in `runtime.py` takes the same lock.

## F-05 (LOW) VERIFIED_FIXED
- `_engine()` uses `URL.create("sqlite", database=str(path))`.
- `_inventory` refuses `?`, `#` and `%` in configured paths. This also covers the job-ledger path under the workspace.
- Executed: the repo tests (`q?x`, `a#b`, `c%41`) pass, and the native checkpoint check on a `q?x` directory creates no stray file.
- `grep` finds no other `sqlite:///` f-string in `app/ops/`. The two pre-existing uses in `serving/service.py` and `context/service.py` are unchanged and out of scope; they sit behind the boundary's workspace path validation.

## F-06 (LOW) VERIFIED_FIXED
- `_path` catches `UnicodeDecodeError` and raises `OpsError("AMBIGUOUS_PATH", 400)`.
- Executed (`test_F06_variants`):
  - `/api/v2/ops/%25ff` returned 400 `AMBIGUOUS_PATH`.
  - `/api/v2/ops/%2525ff` returned 400 `AMBIGUOUS_PATH`.
  - `/%25ff` returned 400 `AMBIGUOUS_PATH`.
- The repo test asserts no ERROR-level log records.
- Static: the other pre-header operations (`casefold`, `latin1` decode, `len`) cannot raise.

## Summary table
| Finding | Status |
|---|---|
| F-01 | VERIFIED_FIXED (health overstatement is a LOW residual) |
| F-02 | FIXED_WITH_RESIDUAL (R-2a LOW-MEDIUM, R-2b LOW) |
| F-03 | FIXED_WITH_RESIDUAL (documented scope limits) |
| F-04 | VERIFIED_FIXED |
| F-05 | VERIFIED_FIXED |
| F-06 | VERIFIED_FIXED |
| N-1 | NEW defect, LOW-MEDIUM |

## Not examined
- No live uvicorn or browser. The real HTTP server's path decoding was approximated by httpx `ASGITransport`.
- Multi-process timing races beyond the hook-simulated swaps.
- Anything outside `ops/`, plus the flag gates read in the app routes.
- The coordinator's full backend run, which was not touched.
