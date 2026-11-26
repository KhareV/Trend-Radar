# P20 delta review, round 4 (final)

Read-only. Probes at the end of `probes/test_delta_probes.py` (R3 and R4 groups). Scratch `--basetemp`, no network, no servers.

## Verdict: PASS_WITH_RESIDUALS (six original findings plus all follow-ups, scoped to what I examined)

## (1) Reruns against `_assert_staged_epoch` (EXECUTED)
- Planted stage-root files `TR_MONITOR_DB_PATH.lock`, `TR_LAB_DB_PATH.checkpoint.lock`, `SQLITE_DB_PATH.lock`, `TR_ARCHIVE_ROOT.lock`, `TR_ARCHIVE_ROOT.x`, `TR_ARCHIVE_DB_PATH.checkpoint.json`, `evil.lock`, `TR_MONITOR_DB_PATH.lock.x`: all refused (`unexpected staged member`).
- Preserved-consent regrant (WITHDRAWN to GRANTED in the staged preserved monitor DB): refused (`staged component differs from live governance`).
- Extra file in the serving root (non-preserved and preserved cases): refused (`staged serving generation does not share verified pin`).
- Repo tests (`test_ops_redteam_repairs_p20.py` + `test_ops_recovery_p20.py`): see the pass line in the returned message.

## (2) Still unverified in a published epoch
Executed probes against a preserved governed component, using the same pre-snapshot hook:

| Tamper on a preserved governed component | Result |
|---|---|
| SQLite: regrant a row, new trigger, new index | refused |
| SQLite: `PRAGMA user_version=77` | ACCEPTED (epoch user_version 77) |
| SQLite: `PRAGMA application_id=1234` | ACCEPTED (epoch application_id 1234) |
| SQLite: insert-then-delete a row (free-page residue, logical content identical) | ACCEPTED |
| Tree: edit a file, add a file, add a checkpoint-named file inside the tree, add a symlink | refused |
| Tree: add an empty directory | ACCEPTED (`TR_CONTEXT_BLOB_ROOT/emptydir`) |
| Tree: `chmod 0666` on a file | ACCEPTED (epoch file mode 0o666) |
| Stage-root `TR_CONTEXT_BLOB_ROOT.checkpoint.lock` / `.checkpoint.json` beside a preserved tree | refused (`unexpected staged member`) |

- **R-4a (LOW, EXECUTED): the logical digest is blind to SQLite header state.**
  - `PRAGMA user_version`, `PRAGMA application_id` and free-page residue are not part of `iterdump` output. No code under `backend/app` reads `user_version` or `application_id` (grep found none), so there is no semantic impact today.
  - Free pages could retain deleted bytes.
  - Fix: for preserved sqlite, also compare those two pragmas to the live values, or byte-compare the staged copy against a second `_sqlite_copy` of live.
- **R-4b (LOW, EXECUTED): tree digests ignore directories and modes.**
  - Empty directories and file modes are neither in `_tree_digest`, nor in the staged-file map, nor in the receipt.
  - A 0666 file or an empty directory is published, and `verify_epoch` cannot detect a later mode change.
  - There is no data-content impact. It matters only if an epoch is later copied into a shared location.
  - Fix: include mode and directory entries in the receipt, or normalize and assert 0600/0700.
- Preserved non-governed components are limited to the serving group (`preserve_serving` requires names in the DB, private root and optional snapshot root). They are covered by the staged fingerprint equal to `live_serving`, and extra files are caught. This is executed for the extra-file case; the rest is static.
- **R-4c (static, theoretical):** for a preserved serving group, the staged fingerprint is taken before the `staged_files` snapshot. Nothing runs between them in the current code, so the window is negligible, but it is the one remaining place where the check and the receipt snapshot are not the same read. Not demonstrated.

## (3) Final status
- **F-01** VERIFIED_FIXED. Executed: route sweep, 54 flag-spelling cases, 12 path variants, legacy scan, policy-import failure. Health overstatement closed (static plus repo test).
- **F-02** FIXED_WITH_RESIDUAL. R-2a, R-2b, R-2c, R-3a and R-3b are fixed (executed). Residuals are R-4a, R-4b and R-4c. All require write access to the backup root during restore and carry no rights-bearing content.
- **F-03** FIXED_WITH_RESIDUAL. Executed fixed: P03 denial, lab and candidate regression refused; inventory shrink refused with an explicit override; N-1 fixed; R-2d fixed. Documented residuals remain: monitor consent and other non-registry stores are only whole-store protected, and old authority records without `history` are grandfathered.
- **F-04**, **F-05**, **F-06**: VERIFIED_FIXED (executed).
- **CLI**: `verify-epoch` path handling executed; the getattr defaults are static plus the repo test.

## Not examined
- No live servers or browser. Multi-process races were only simulated with hooks.
