"""Explicit disposable operator commands; never a production migration or scan.

Run from backend: .venv312/bin/python -m app.ops.cli --help
Capability contents are never printed. Backup/restore require an independently
retained authority head; restore stages an inactive epoch, not live activation.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from app.ops.config import initialize_fixture, configured_fixture, OpsError


def _manager(args):
    from app.ops.recovery import RecoveryManager
    cfg = configured_fixture()
    return cfg, RecoveryManager(cfg.root, Path(args.backup_root), Path(args.authority_root))


def execute(args):
    if args.command == "init-fixture":
        cfg = initialize_fixture(Path(args.workspace))
        return {"status":"INITIALIZED", "fixture_id":cfg.fixture_id, "production_authorization":"BLOCKED", "capability_printed":False}
    if args.command == "health":
        from app.ops.service import health
        return health().model_dump(mode="json")
    if args.command == "enqueue-verify":
        from app.ops.runtime import enqueue
        job = enqueue(args.key)
        return {"job_id":job.job_id, "state":job.state, "real_scan":False}
    if args.command == "run-one":
        from app.ops.runtime import run_one
        result = run_one()
        return {"processed":bool(result), "state":result.state if result else "IDLE", "real_scan":False}
    if args.command == "recover-jobs":
        from app.ops.runtime import coordinator
        _, jobs = coordinator()
        return {"recovered_expired":jobs.recover_expired(), "real_scan":False}
    cfg, manager = _manager(args)
    if args.command == "attest":
        return {"authority_head":manager.attest_current_governance(allow_rights_regression=getattr(args, "allow_rights_regression", False), allow_inventory_change=getattr(args, "allow_inventory_change", False)), "retain_head_independently":True}
    if args.command == "backup":
        result = manager.create_backup(quiesced=args.quiesced)
        # Metadata is private. It is not restore permission and health re-verifies.
        metadata = {"backup_id":result["backup_id"], "backup_root":args.backup_root, "authority_root":args.authority_root, "checked_at":datetime.now(timezone.utc).isoformat()}
        from app.ops.config import _new_private
        target = cfg.control_root / "backup-health.json"
        if target.exists():
            if target.is_symlink():raise OpsError("SYMLINK_REFUSED")
            target.unlink()
        _new_private(target, json.dumps(metadata,sort_keys=True).encode())
        return {**result,"production_authorization":"BLOCKED"}
    if args.command == "verify-backup":
        return manager.verify_backup(args.backup_id)
    if args.command == "verify-epoch":
        return manager.verify_epoch(Path(args.backup_root) / args.epoch)
    if args.command == "restore":
        result = manager.restore_to_epoch(args.backup_id, expected_authority_head=args.authority_head, quiesced=args.quiesced)
        # Do not expose a generated filesystem path as public health metadata.
        return {"status":"INACTIVE_EPOCH_STAGED", "runtime_activated":False, "operator_inspection_required":True, "preserved_current_components":result.get("preserved_current_components", []), "restore_staging_ms":result.get("restore_staging_ms")}
    if args.command == "reconcile":
        return manager.reconcile()
    raise OpsError("UNKNOWN_COMMAND")


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    init=sub.add_parser("init-fixture");init.add_argument("--workspace",required=True)
    sub.add_parser("health");sub.add_parser("run-one");sub.add_parser("recover-jobs")
    job=sub.add_parser("enqueue-verify");job.add_argument("--key",required=True)
    for name in ("attest","backup","restore","verify-backup","verify-epoch","reconcile"):
        cmd=sub.add_parser(name)
        cmd.add_argument("--backup-root",required=True);cmd.add_argument("--authority-root",required=True)
        if name in ("restore","verify-backup"):cmd.add_argument("--backup-id",required=True)
        if name=="verify-epoch":cmd.add_argument("--epoch",required=True,help="restore-<id> directory name inside the backup root")
        if name=="attest":
            cmd.add_argument("--allow-rights-regression",action="store_true",help="knowingly lift an attested P03 denial")
            cmd.add_argument("--allow-inventory-change",action="store_true",help="knowingly attest a smaller configured store inventory")
        if name=="restore":cmd.add_argument("--authority-head",required=True)
        if name in ("backup","restore"):cmd.add_argument("--quiesced",action="store_true")
    try:
        print(json.dumps(execute(parser.parse_args(argv)),sort_keys=True,default=str))
        return 0
    except Exception as exc:
        code=exc.code if isinstance(exc,OpsError) else type(exc).__name__
        print(json.dumps({"status":"BLOCKED","code":code,"production_authorization":"BLOCKED"},sort_keys=True))
        return 2


if __name__=="__main__":
    raise SystemExit(main())
