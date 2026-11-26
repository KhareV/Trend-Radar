import shutil
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from app.research.lab.registry import LabStore
from tests.test_ops_recovery_p20 import setup  # noqa: F401


def test_P5_lab_pair_rollback_reattest(setup):
    from tests.test_lab_registry_recovery_p16 import _selected
    mgr, paths, _ = setup
    db = paths["TR_LAB_DB_PATH"]; cp = Path(str(db) + ".checkpoint.json")
    lab = LabStore(create_engine(f"sqlite:///{db}", poolclass=NullPool)); lab.upgrade()
    exp = _selected(lab)
    mgr.attest_current_governance()
    bid = mgr.create_backup(quiesced=True)["backup_id"]
    assert lab.reserve_test(exp)
    lab.append(exp, "TEST", "test", {"status": "FAILED"})
    h_consumed = mgr.attest_current_governance()
    # out-of-band rollback of BOTH the DB and its native sibling checkpoint
    pay = mgr.backups / bid / "payload"
    print("PROBE P5 sidecars:", [p.name for p in db.parent.glob(db.name + "-*")])
    for side in db.parent.glob(db.name + "-*"): side.unlink()
    db.unlink(); shutil.copyfile(pay / "TR_LAB_DB_PATH", db)
    cp.unlink(); shutil.copyfile(pay / "TR_LAB_DB_PATH.checkpoint.json", cp); cp.chmod(0o600)
    try:
        h = mgr.attest_current_governance()
        print("PROBE P5 re-attest of rolled-back lab pair ACCEPTED; prior head", h_consumed[:12], "-> new", h[:12])
        out = mgr.restore_to_epoch(bid, expected_authority_head=h, quiesced=True)
        r = LabStore(create_engine(f"sqlite:///{Path(out['epoch_path']) / 'TR_LAB_DB_PATH'}", poolclass=NullPool))
        print("PROBE P5 epoch TEST_STARTED records:", len(r.records(exp, "TEST_STARTED")), "reserve again:", r.reserve_test(exp))
    except Exception as e:
        print("PROBE P5 refused:", type(e).__name__, e, "cause:", repr(e.__cause__)[:300])
