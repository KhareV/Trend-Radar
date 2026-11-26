import json, sqlite3, shutil
from pathlib import Path
import pytest
from app.ops.recovery import RecoveryManager
from app.ops.recovery_contracts import RecoveryError
import app.ops.recovery as R
from tests.test_ops_recovery_p20 import setup  # noqa: F401  (reuse accepted fixture)


def _read(db, sql):
    with sqlite3.connect(db) as c:
        return c.execute(sql).fetchone()[0]


def test_P3_payload_swap_after_verification(setup, monkeypatch, tmp_path):
    mgr, paths, _ = setup
    with sqlite3.connect(paths["SQLITE_DB_PATH"]) as c:
        c.execute("UPDATE source_rights SET granted=0")      # current denial
    head = mgr.attest_current_governance()
    bid = mgr.create_backup(quiesced=True)["backup_id"]
    member = mgr.backups / bid / "payload" / "SQLITE_DB_PATH"
    forged = tmp_path / "forged.sqlite"
    shutil.copyfile(member, forged)
    with sqlite3.connect(forged) as c:
        c.execute("UPDATE source_rights SET granted=1")
    original = RecoveryManager._authority_record
    state = {"n": 0}
    def swapping(self):
        state["n"] += 1
        if state["n"] == 1:   # first call in restore happens right after _verified_backup
            member.unlink(); shutil.copyfile(forged, member)
        return original(self)
    monkeypatch.setattr(RecoveryManager, "_authority_record", swapping)
    out = mgr.restore_to_epoch(bid, expected_authority_head=head, quiesced=True)
    epoch = Path(out["epoch_path"])
    print("PROBE P3 live granted:", _read(paths["SQLITE_DB_PATH"], "SELECT granted FROM source_rights"),
          "epoch granted:", _read(epoch / "SQLITE_DB_PATH", "SELECT granted FROM source_rights"),
          "preserved:", out["preserved_current_components"])
    rec = json.loads((epoch / "restore-receipt.json").read_text())
    print("PROBE P3 receipt keys:", sorted(rec))
    monkeypatch.setattr(RecoveryManager, "_authority_record", original)
    try:
        mgr.verify_backup(bid); print("PROBE P3 post verify: PASS")
    except RecoveryError as e:
        print("PROBE P3 post verify_backup now fails:", e)


def test_P4_epoch_mutable_after_publish(setup):
    mgr, paths, head = setup
    bid = mgr.create_backup(quiesced=True)["backup_id"]
    out = mgr.restore_to_epoch(bid, expected_authority_head=head, quiesced=True)
    epoch = Path(out["epoch_path"])
    with sqlite3.connect(epoch / "TR_MONITOR_DB_PATH") as c:
        c.execute("UPDATE tr_monitor_consent SET state='GRANTED'")
        c.execute("INSERT INTO tr_monitor_consent VALUES ('fixture2','EMAIL','GRANTED',NULL,'v1',NULL,'2026-11-05T00:00:00Z')")
    rec = json.loads((epoch / "restore-receipt.json").read_text())
    print("PROBE P4 epoch inside backup root:", mgr.backups in epoch.parents, "receipt has member digests:", any("sha" in k or "digest" in k or "members" in k for k in rec))
    # Is there any API that verifies a published epoch?
    print("PROBE P4 manager methods:", [m for m in dir(mgr) if not m.startswith("__")])
