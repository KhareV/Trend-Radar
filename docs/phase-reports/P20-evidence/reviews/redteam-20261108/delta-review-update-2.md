# P20 delta review, round 2 (re-verification of the N-1 / R-2a / R-2b / inventory / health / CLI repairs)

Read-only. Probes are in `probes/test_delta_probes.py` (round-2 probes appended). Each run used a scratch `--basetemp`, no network and no servers.

## Verdict: PASS_WITH_RESIDUALS (scoped to what is listed here)

## 1. Re-run of my earlier probes against the current code (EXECUTED)

| Probe | Before | Now |
|---|---|---|
| `test_F03_denied_ledger_size_brick` (5000 denied rows, 450-char paths) | `latest.json` 2,486,078 B, authority unreadable, attest bricked | attest OK, `latest.json` 176,078 B, "authority record still readable". N-1 fixed. |
| `test_F02_swap_staged_between_verify_and_receipt` (insert forged consent row in the stage after the verification loop) | restore OK, `verify_epoch` PASS, forged row published | `RecoveryError: staged epoch changed during restore`; no epoch. The probe's own `pytest` result is "failed" only because it expects the success path; the refusal is the intended outcome. R-2a fixed for that window. |
| `test_F02_unpaired_serving_db_swap_during_copy` (swap during copy, revert after) | epoch label `FORGED`, `verify_epoch` PASS | epoch label `('old',)`; `verify_epoch` PASS and `verify_backup` PASS on honest content. R-2b fixed. Probe now uses `allow_inventory_change=True` to unset the serving root, which is itself the new guard working. |
| `test_F03_inventory_shrink_attest` | accepted | refused: `attestation would shrink the configured inventory`; `allow_inventory_change=True` is accepted. Fixed. |
| `test_F03_env_repoint_lab` | refused | repoint refused with `regress anchored history: P16 registry ...`; unsetting now refused earlier with the inventory-shrink error. |
| `test_F03_monitor_consent_rollback_reattest` | accepted | still accepted (`monitor consent rollback accepted: True`). This is the documented residual (monitor events are erasable, so not prefix-anchored). |

Repo tests: `tests/test_ops_redteam_repairs_p20.py` 50 passed, `tests/test_ops_recovery_p20.py` 27 passed.

## 2. New issues from the latest edits

### R-2c (LOW, EXECUTED): a staged SQLite file can still be swapped between its copy-time check and the `staged_files` snapshot
- **Where:** `recovery.py` ~l.862-895. A backup-sourced SQLite file is digest-checked against the manifest immediately after `_copy_regular`. `staged_files` is snapshotted only after the remaining components, the native checkpoint verifications and `_serving_fingerprint` have run. Trees and checkpoints are re-compared in the verification loop just before that snapshot, but SQLite members are not.
- **Executed:** `test_R2_swap_stage_sqlite_after_its_copy_check` hooked the first stage `_serving_fingerprint` call, which runs before the `staged_files` snapshot. It inserted a forged row into `stage/TR_MONITOR_DB_PATH`. Output: `restore OK; verify_epoch: PASS` and `forged rows in epoch: (1,)`.
- **Precondition:** write access to the backup root during restore. The window is narrower than the one fixed, but the receipt still blesses the tampered bytes.
- **Fix:** when building `staged_files`, require every backup-sourced file's digest to equal `members[...]` (SQLite and checkpoints included). Preserved live components are exempt.

### R-2d (LOW, EXECUTED): compat of the interim denial-anchor format
- `_history_regressions` now builds `{_denied_key(r) ...}` and tests `key not in now`. An authority record written by the immediately previous repair (a list of `[scan_run_id, path]` pairs) makes it raise `TypeError: unhashable type: 'list'` (`test_R2_old_list_format_denial_anchor`).
- Only records from the interim build are affected. Catch `TypeError`/validate the element type, or bump the authority schema, so the failure is a typed `RecoveryError` instead.

### Checked and fine
- **Byte-copying a SQLite payload (EXECUTED).** Payloads are standalone, DELETE-mode files, so opening them creates no sidecars. The published epoch contains only the expected files (no `-wal`/`-shm`/`-journal`). A payload flipped to WAL mode is refused by both `verify_backup` and `restore` with `member checksum mismatch`.
- **Stage files created by SQLite on open breaking the `staged_files` recheck.** None were created in the probe above, and the recheck compares equal in the normal path (`test_ops_recovery_p20.py` passes 27/27). Static: all opens of staged files are read-only or leave no persistent sidecars in DELETE mode.
- **Size-check false positives (static).** The limit is `MAX_MANIFEST_BYTES // 2` (1 MiB). A denial key is 32 hex characters, so 5000 denials is about 175 KB. The check refuses the write, so the previous readable record remains; there is no brick path. Lab anchors are a small constant per table. Candidate anchors are per model and would need on the order of 10k models to approach the limit.
- **Live-vs-backup copy branch for governed stores (static plus repo tests).** The logical-digest comparison of staged governed SQLite was replaced by a byte-digest comparison against the signed manifest member, taken right after the copy. A byte copy is a stricter check than the logical one. Live-preserved stores still use `_sqlite_copy`, and the final `_governance(inventory) != current` recheck still covers live drift.
- **Health.** Requires `ai_switch_on()` and `TR_ASSISTANT_FIXTURE_MODE == "1"` (static; matches `policy.feature_enabled()`). The earlier overstated-availability residual is closed.
- **CLI.** `attest --allow-rights-regression/--allow-inventory-change` and `verify-epoch --epoch` (EXECUTED for `verify_epoch` path handling): `../restore-...` and `restore-x/../restore-...` are refused with `epoch missing or unsafe`; the plain name, an absolute path and a trailing slash all resolve to the same directory and pass.

## 3. Remaining residuals (unchanged or documented)
- Monitor consent, SQLITE_DB_PATH rights, context, archive and assistant stores are only whole-store-digest protected against rollback-and-reattest (documented in the runbook).
- Old authority records without `history` are grandfathered on their first re-attest; `AUTHORITY_SCHEMA` is unchanged.
- The CLI has no override for lab or candidate regression, by design.
- Backup-root write access during restore is still the premise for R-2c.

## Not examined
- No live servers or browser. Multi-process races were only simulated with hooks.
