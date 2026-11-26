#!/usr/bin/env python3
"""Measured disposable P03/P05 recovery activation; never production state.

Run with backend Python from repository root. Emits measurements/identities only;
all stores and authority material live in a new private temporary directory.
"""
from pathlib import Path
import json
import os
import shutil
import socket
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

def blocked(*args, **kwargs):
    raise RuntimeError("RECOVERY_DRILL_NETWORK_DISABLED")
socket.create_connection = blocked
socket.socket.connect = blocked


def main():
    from pytest import MonkeyPatch
    from tests.p20_world import make_world
    from app.ops.recovery import RecoveryManager, STORE_PATHS
    from app.ops.config import PATH_KEYS
    from tests.ops_fixture import ops_client
    from app import database
    with tempfile.TemporaryDirectory(prefix="tr-p20-recovery-drill-") as raw, MonkeyPatch.context() as mp:
        root = Path(raw).resolve()
        for name in PATH_KEYS:
            mp.delenv(name, raising=False)
        world = make_world(root / "workspace", mp)
        backups, authority = root / "backups", root / "authority"
        backups.mkdir(mode=0o700); authority.mkdir(mode=0o700)
        manager = RecoveryManager(world.cfg.root, backups, authority)
        head = manager.attest_current_governance()
        before = world.client.get("/api/v2/serving/leaderboard").json()
        backup = manager.create_backup(quiesced=True)
        assert manager.verify_backup(backup["backup_id"])["integrity"] == "PASS"
        original = {key:Path(os.environ[key]) for key in STORE_PATHS if key in os.environ}
        world.generations.engine.dispose()
        started = time.monotonic()
        # Simulated loss is restricted to three explicitly owned fixture paths.
        for key in ("TR_SERVING_DB_PATH", "TR_SERVING_PRIVATE_ROOT", "TR_OPS_SNAPSHOT_ROOT"):
            path = original[key]
            assert path.is_relative_to(world.cfg.root)
            if path.is_dir(): shutil.rmtree(path)
            else: path.unlink()
        outage = world.client.get("/api/v2/serving/leaderboard")
        assert outage.status_code == 503
        restored = manager.restore_to_epoch(backup["backup_id"], expected_authority_head=head, quiesced=True)
        epoch = Path(restored["epoch_path"])
        # Activation rehearsal is disposable, in-process and explicitly scoped.
        # No CLI operation automatically activates an epoch in a real process.
        activated = root / "activated-workspace"
        activated.mkdir(mode=0o700)
        active_data = activated / "data"
        shutil.copytree(epoch,active_data)
        for key in PATH_KEYS:
            mp.delenv(key,raising=False)
        for key in original:
            if (active_data / key).exists(): mp.setenv(key,str(active_data/key))
        mp.setattr(database,"_engine",None)
        recovered_client = ops_client(world.app,activated,mp)
        recovered = recovered_client.get("/api/v2/serving/leaderboard")
        assert recovered.status_code == 200, recovered.text
        after = recovered.json()
        assert (before["scan_run_id"],before["manifest_sha256"],before["data"]) == (after["scan_run_id"],after["manifest_sha256"],after["data"])
        result = {"schema":"P20_RECOVERY_DRILL_V1", "scope":"DISPOSABLE_SYNTHETIC_ONLY", "backup_ms":backup["duration_ms"],
                  "backup_bytes":backup["bytes"], "restore_staging_ms":restored["restore_staging_ms"],
                  "simulated_loss_to_verified_api_ms":round((time.monotonic()-started)*1000,3),
                  "verified_scan_run_id":after["scan_run_id"], "verified_manifest_sha256":after["manifest_sha256"],
                  "active_generation_lost_in_this_quiesced_fixture":0,
                  "verified_recovery_scope":"P03_P05_ACTIVE_SERVING_API_ONLY",
                  "all_store_runtime_activation":"NOT_TESTED_BY_THIS_DRILL",
                  "production_rto_rpo":"NOT_MEASURED", "runtime_activation":"DISPOSABLE_REBIND_REHEARSED_ONLY",
                  "backup_integrity":"PASS", "outage_status":outage.status_code, "recovered_status":recovered.status_code}
        print(json.dumps(result,indent=2))

if __name__ == "__main__": main()
