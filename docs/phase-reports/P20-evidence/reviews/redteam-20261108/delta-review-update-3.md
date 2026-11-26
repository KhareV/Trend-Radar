# P20 delta review, round 3 (final)

Read-only. Probes: `probes/test_delta_probes.py` (round-3 probes at the end). Scratch `--basetemp`, no network, no servers.

## Verdict: PASS_WITH_RESIDUALS (six original findings plus all follow-ups, scoped to what was examined)

## (a) Reruns (EXECUTED)
- `test_R2_swap_stage_sqlite_after_its_copy_check`: `refused: staged component differs from verified backup`. R-2c is fixed.
- `test_R2_old_list_format_denial_anchor`: `RecoveryError authority history anchor incompatible`. The probe calls `_history_regressions` directly, so it exercises the new typed refusal. R-2d is fixed.
- Repo tests `tests/test_ops_redteam_repairs_p20.py` plus `tests/test_ops_recovery_p20.py`: see the pass line in the returned message.

## (b) What the lock exemption and prefix rule let through (EXECUTED, all with a stage-root write hook placed before the `staged_files` snapshot)

| Planted stage file | Result |
|---|---|
| `TR_MONITOR_DB_PATH.lock`, `TR_LAB_DB_PATH.checkpoint.lock`, `SQLITE_DB_PATH.lock`, `TR_ARCHIVE_ROOT.lock` (106,519 bytes: a copy of the monitor DB plus a marker) | ACCEPTED; `verify_epoch` PASS; the bytes are in the published epoch |
| `TR_ARCHIVE_ROOT.x`, `TR_ARCHIVE_DB_PATH.checkpoint.json`, `evil.lock`, `TR_MONITOR_DB_PATH.lock.x` | refused (`staged component differs from verified backup`) |
| extra file inside `TR_SERVING_PRIVATE_ROOT/` (non-governed tree) | refused (`staged serving generation does not share verified pin`) |
| tampered staged copy of a preserved governed component (`TR_MONITOR_DB_PATH`, consent WITHDRAWN to GRANTED) | **ACCEPTED**; `verify_epoch` PASS; `preserved=['TR_MONITOR_DB_PATH']`; epoch consent state `GRANTED` |

- **Component prefix rule.** `TR_ARCHIVE_DB_PATH` and `TR_ARCHIVE_ROOT` do not prefix each other under the `top == n or top.startswith(n + ".")` rule, and unknown names fall back to themselves. So the non-preserved cases above are refused.
- **R-3a (LOW, EXECUTED): lock exemption is content-blind.**
  - It accepts any bytes at stage-root `<any STORE_PATHS key>.lock` or `.checkpoint.lock`, including keys that never create locks. The exemption does not check size or the component.
  - These are inert as locks, but they are an unsigned-by-manifest channel for arbitrary data into a signed epoch. Receipt and `verify_epoch` then bless it.
  - Fix: exempt only the two real names (`TR_LAB_DB_PATH.lock`, `TR_CANDIDATE_OPS_DB_PATH.checkpoint.lock`) and require size 0.
- **R-3b (LOW-MEDIUM, EXECUTED, pre-existing, not introduced by the latest edit): preserved components are never verified in the stage.**
  - The manifest check skips any component in `preserved`, and for governed live-sourced stores nothing compares the staged copy with `current[name]`. The final governance recheck only looks at the live files.
  - With backup-root write access during restore, a withdrawn consent can therefore be re-granted in the epoch.
  - The prefix rule makes this wider: any file named `<preserved>.<anything>` at the stage root is also unchecked.
  - Fix: for each preserved governed component, require the staged logical or tree digest to equal `current[name]`, the staged top-level file set to match the expected names exactly, and the checkpoint digest to equal `current[name + ":checkpoint"]`.
  - Test: the hook above must raise and publish no epoch.
- Non-preserved trees that gain an extra file are caught twice: by the `found != wanted` loop and by `members.get(rel)` returning None.

## (c) Final status of the original findings and follow-ups
- **F-01** VERIFIED_FIXED. Executed: route enumeration, 54 flag-spelling cases, 12 path-variant cases, legacy scan, and the policy-import failure case. The health overstatement is also fixed (static plus repo test).
- **F-02** FIXED_WITH_RESIDUAL. R-2a, R-2b and R-2c are fixed (executed). The residuals are R-3a and R-3b. They need write access to the backup root during restore.
- **F-03** FIXED_WITH_RESIDUAL. Executed: P03 denial, lab and candidate regression refused; inventory shrink refused and the override accepted; N-1 fixed (176 KB); R-2d fixed. Documented residuals remain: monitor consent and other non-registry stores are only whole-store protected, and old records without `history` are grandfathered.
- **F-04** VERIFIED_FIXED (executed).
- **F-05** VERIFIED_FIXED (executed).
- **F-06** VERIFIED_FIXED (executed).
- **CLI.** `verify-epoch` path handling is executed; the getattr-default change for the overrides is static plus the repo test.

## Not examined
- No live servers or browser. Multi-process races were only simulated with hooks.
