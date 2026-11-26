"""Opus red-team probes (scratch only)."""
import os, shutil, sqlite3, json
from pathlib import Path
import pytest
import app.ops.recovery as R
from app.ops.recovery import RecoveryManager
from app.ops.recovery_contracts import RecoveryError
from tests.p20_world import make_world


def _mgr(tmp_path, monkeypatch):
    root = tmp_path / "actual"
    world = make_world(root, monkeypatch)
    b, a = tmp_path / "backups", tmp_path / "authority"
    b.mkdir(mode=0o700); a.mkdir(mode=0o700)
    return world, RecoveryManager(root, b, a)


def test_P1_rolled_back_serving_db_reattested_resurrects_grant(tmp_path, monkeypatch):
    world, mgr = _mgr(tmp_path, monkeypatch)
    h1 = mgr.attest_current_governance()
    backup = mgr.create_backup(quiesced=True)
    db = Path(os.environ["TR_SERVING_DB_PATH"])
    with sqlite3.connect(db) as c:
        c.execute("UPDATE tr_scan_artifact SET rights_class='UNKNOWN'")
    assert world.client.get("/api/v2/serving/leaderboard").status_code == 403
    h2 = mgr.attest_current_governance()          # denial attested, head retained
    denied_rights = mgr._authority_record()["serving_rights"]
    # Out-of-band rollback of the live serving DB file (e.g. FS snapshot / manual copy)
    db.unlink()
    shutil.copyfile(mgr.backups / backup["backup_id"] / "payload" / "TR_SERVING_DB_PATH", db)
    # Operator follows runbook: re-attest current state. Expected: refuse a silent re-grant.
    h3 = mgr.attest_current_governance()
    rec = mgr._authority_record()
    print("PROBE P1 re-attest accepted:", h3 != h2, "rights now differ from denied:", rec["serving_rights"] != denied_rights,
          "previous_head==h2:", rec["previous_head"] == h2)
    out = mgr.restore_to_epoch(backup["backup_id"], expected_authority_head=h3, quiesced=True)
    epoch = Path(out["epoch_path"])
    with sqlite3.connect(epoch / "TR_SERVING_DB_PATH") as c:
        print("PROBE P1 epoch rights:", c.execute("SELECT DISTINCT rights_class FROM tr_scan_artifact").fetchall())
    print("PROBE P1 live API:", world.client.get("/api/v2/serving/leaderboard").status_code)


def test_P2_monitor_consent_rollback_reattest(tmp_path, monkeypatch):
    world, mgr = _mgr(tmp_path, monkeypatch)
    mon = os.environ.get("TR_MONITOR_DB_PATH")
    print("PROBE P2 monitor db:", mon, Path(mon).exists() if mon else None)
    if not mon or not Path(mon).exists():
        pytest.skip("no monitor db")
    with sqlite3.connect(mon) as c:
        print("PROBE P2 tables:", [r[0] for r in c.execute("select name from sqlite_master where type='table'")])
