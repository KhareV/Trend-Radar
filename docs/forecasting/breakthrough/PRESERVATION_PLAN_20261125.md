# Preservation plan · 25 Nov 2026 (planned, NOT executed: needs an owner-selected destination)

**Current protection is local only.** Two restore-tested checkpoints exist on the Mac's own disk:

| Checkpoint | Hashes |
|---|---|
| `backups/source-checkpoints/20261125T1653` | 5/5 OK on 25 Nov |
| `backups/source-checkpoints/20261125T1925` | 4/4 OK on 25 Nov |

They protect against accidental edits and deletions. They do **not** protect against disk failure, loss, theft or a damaged user account: they share the disk with the data they protect, and no copy exists off this Mac.

**Disk:** 28 GiB free of 460 (94% used).

## What a complete, consistent backup must contain

| Part | Source | Size (approx.) | Why |
|---|---|---|---|
| Code history | `git bundle create --all` of the repository | 30 MB | HEAD `3978dbb` and all refs |
| Uncommitted code | Tarball of `git ls-files -m -o --exclude-standard` (2,340+ files) | 25 MB | P00–P21 and all forecasting work are uncommitted |
| Private state | `~/Library/Application Support/TrendRadar/private-data` | 8.1 GB | Research stores, frozen benchmark, all journals (DIST_RISK_v1, RANGE_IV_v1, STACK_FWD_v1, EARN, risk), inputs, receipts |
| Workspace and app state | `…/TrendRadar/workspaces`, `logs`, `backups` | 0.6 GB | Running app's workspace, operations history, local checkpoints |
| Scheduler | `~/Library/LaunchAgents/com.trendradar.weekly-refresh.plist` | 1 KB | Friday job |
| Secrets | `…/TrendRadar/secrets` (0600 files) | 12 KB | **Separate encrypted container**, never inside the general archive, never printed |
| Sibling material | `~/Downloads/trendradar-milestone-1/` excluding `node_modules`, `.next` and venvs; the canonical phase pack; the findings folder | <1 GB | Prompts, preserved P21 candidate, findings |
| Rebuild recipe | `pip freeze` of the backend and tool venvs, `package-lock.json`, `.python-version`, `.node-version` | KB | The 3.1 GB of venvs are rebuilt, not copied |

**Consistency rules:**
- Run outside the weekly issuing window (Fri 16:00 → Mon 09:15 IST) and with no `emit`, `score` or refresh running.
- Record before and after: the head hash and count of every ledger (`app.forecast.hindcast.verify_ledger`), the registration hashes and the plist hash. If anything changed during the copy, discard the copy and repeat.

## Encryption

**Recommended primary:** an owner-chosen external drive holding an encrypted APFS sparse bundle:
- created with `hdiutil create -type SPARSEBUNDLE -fs APFS -encryption AES-256 -size 40g …`;
- the passphrase is chosen and kept by the owner, never stored in the repository, workspace or `secrets`, and never given to the assistant.

**Optional second copy (off site):** only with client-side encryption before upload, e.g. the same sparse bundle or an `age`-encrypted archive. Copying to a cloud folder unencrypted is not acceptable: private market data and journals would leave the Mac in clear text.

## Verified restore (a backup does not count as one until this passes)

1. Mount the image read-only and extract into a fresh temporary directory.
2. Check every file against the SHA-256 manifest written at backup time.
3. Run `git bundle verify`. Clone the bundle, apply the worktree tarball, and compare file hashes against the live tree.
4. Verify every journal chain with `verify_ledger`. Check the registration hashes and the plist hash.
5. Run the focused tests against the restored copy with `HOME` pointing at the restore root (the disposable-root pattern of `test_disposable_roots.py`).
6. Record a receipt (date, destination label without a path, sizes, counts, the head hashes and the test result) in `docs/forecasting/breakthrough/`.

## Owner decisions needed

1. **Destination:** an external drive, and optionally an encrypted cloud copy.
2. **Passphrase custody:** the owner's own password manager.
3. **Schedule:** the recommendation is after each Monday 09:15, once the week's issues are written.

No commit or push is made; that also needs separate authorization.
