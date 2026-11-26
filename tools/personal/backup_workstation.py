#!/usr/bin/env python3
"""Personal backup / restore REHEARSAL for the TrendRadar workstation, built on the accepted P20 RecoveryManager (no new recovery logic).

    backup_workstation.py create   --home DIR --profile P      (workstation must be STOPPED)
    backup_workstation.py list     --home DIR
    backup_workstation.py verify   --home DIR --backup-id ID
    backup_workstation.py rehearse --home DIR --profile P --backup-id ID

* `create` attests the live governance into the independent AUTHORITY ledger (kept outside the workspace and outside every backup) and writes a checksummed backup.
  The ledger keeps high-water marks, so a backup taken BEFORE a rights denial, a consent withdrawal, a consumed test window or a model kill can never be restored over
  the later state: the restore is refused.
* `rehearse` stages the backup into a NEW epoch directory and verifies it. It NEVER touches the live workspace and never activates anything. Switching the
  workstation over to a verified epoch is a deliberate manual step with exact commands in docs/PERSONAL_USE_GUIDE.md.
* Offline, loopback-free, no provider. It refuses to run while the workstation is running."""
import argparse
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import serve_workstation as SW                                       # noqa: E402


def store_environment(home: Path, profile: str) -> Path:
    """Point the recovery manager at this workspace's stores (the manager reads the same environment names the application uses). Returns the ops root."""
    SW._check_profile_and_home(home, profile)
    ws = SW.workspace_path(home, profile)
    state = SW.read_state(ws)
    if state is None:
        raise SystemExit(f"no complete {profile} workspace at {ws}")
    screen, env = ws / "screen", SW.resolve_env(ws, state)
    SW.register_root(ws)
    from app.ops.config import PATH_KEYS
    for name in PATH_KEYS:
        os.environ.pop(name, None)
    os.environ.update({
        "SQLITE_DB_PATH": str(screen / "legacy.sqlite"), "TR_SERVING_DB_PATH": str(screen / "serving.sqlite"), "TR_SERVING_PRIVATE_ROOT": str(screen / "private"),
        "TR_OPS_SNAPSHOT_ROOT": str(screen / "snapshot"), "TR_CONTEXT_DB_PATH": str(screen / "context.db"), "TR_CONTEXT_BLOB_ROOT": str(screen / "blobs"),
        "TR_MONITOR_DB_PATH": str(screen / "monitor.db")})
    for key, name in (("TR_ARCHIVE_DB_PATH", "archive_db"), ("TR_ARCHIVE_ROOT", "archive_root"), ("TR_LAB_DB_PATH", "lab_db")):      # the `stocks` workspace has no research archive or lab
        if name in env:
            os.environ[key] = env[name]
    if profile == SW.STOCKS:
        from app.scans import rights as R                              # the saved-scan generation is only readable (and so only verifiable) with the owner's verified grant
        try:
            R.register_owner_grant(ws / R.GRANT_FILE)
        except R.GrantError as exc:
            raise SystemExit(f"owner grant missing or altered ({exc}); nothing was backed up")
    if (screen / "assistant.sqlite").is_file():                      # the assistant's governance records are part of what a backup must hold
        os.environ["TR_ASSISTANT_DB_PATH"] = str(screen / "assistant.sqlite")
    if "candidate_ops_db" in env:
        os.environ["TR_CANDIDATE_OPS_DB_PATH"] = env["candidate_ops_db"]
    return screen


def copy_workspace_records(home: Path, profile: str, backups: Path, backup_id: str) -> dict:
    """The owner grant and the workspace state sit beside the stores, outside the tree the recovery manager covers; a restored epoch cannot be reopened without them, so they are kept with the backup."""
    import hashlib
    import shutil
    ws = home / "workspaces" / profile
    dest = Path(backups) / f"{backup_id}-workspace-records"
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    out = {}
    for name in ("owner-grant.json", "world-state.json", ".trendradar-workspace.json"):
        src = ws / name
        if src.is_file() and not src.is_symlink():
            shutil.copy2(src, dest / name)
            os.chmod(dest / name, 0o600)
            out[name] = hashlib.sha256(src.read_bytes()).hexdigest()
    return out


def manager(home: Path, profile: str):
    from app.ops.recovery import RecoveryManager
    screen = store_environment(home, profile)
    backups, authority = home / "backups" / profile, home / "authority" / profile
    for d in (backups, authority):
        d.mkdir(parents=True, mode=0o700, exist_ok=True)
    return RecoveryManager(screen, backups, authority), backups


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("create", "list", "verify", "rehearse"))
    ap.add_argument("--home", type=Path, required=True)
    ap.add_argument("--profile", default="lab", choices=SW.PROFILES + (SW.STOCKS,))
    ap.add_argument("--backup-id")
    a = ap.parse_args()
    a.home = a.home.resolve()
    if a.action == "list":
        root = a.home / "backups" / a.profile
        entries = sorted(p.name for p in root.glob("*") if p.is_dir() and not p.name.startswith(".")) if root.is_dir() else []
        print(json.dumps({"profile": a.profile, "backups": [e for e in entries if not e.startswith("restore-")], "staged_restore_epochs": [e for e in entries if e.startswith("restore-")]}, indent=1))
        return
    mgr, backups = manager(a.home, a.profile)
    if a.action == "create":
        head = mgr.attest_current_governance()
        made = mgr.create_backup(quiesced=True)
        check = mgr.verify_backup(made["backup_id"])
        records = copy_workspace_records(a.home, a.profile, backups, made["backup_id"])
        print(json.dumps({"backup_id": made["backup_id"], "bytes": made["bytes"], "integrity": check["integrity"], "authority_head": head, "location": str(backups), "workspace_records": records}, indent=1))
        sys.exit(0 if check["integrity"] == "PASS" else 1)
    if not a.backup_id:
        raise SystemExit("--backup-id is required")
    if a.action == "verify":
        result = mgr.verify_backup(a.backup_id)
        print(json.dumps(result, indent=1, default=str))
        sys.exit(0 if result["integrity"] == "PASS" else 1)
    head = mgr.attest_current_governance()                           # the live state must itself be covered by the ledger before a restore can be judged against it
    staged = mgr.restore_to_epoch(a.backup_id, expected_authority_head=head, quiesced=True)
    verified = mgr.verify_epoch(staged["epoch_path"])
    print(json.dumps({"staged_epoch": staged["epoch_path"], "verification": verified, "live_workspace_modified": False,
                      "next": "inspect the epoch; activation is a manual step (docs/PERSONAL_USE_GUIDE.md)"}, indent=1, default=str))


if __name__ == "__main__":
    main()
