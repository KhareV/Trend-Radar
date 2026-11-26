import os
from pathlib import Path
from app.ops.recovery import RecoveryManager
from tests.p20_world import make_world


def test_F1_ops_routes_not_fenced(tmp_path, monkeypatch):
    world = make_world(tmp_path / "w", monkeypatch)
    b, a = tmp_path / "b", tmp_path / "a"; b.mkdir(mode=0o700); a.mkdir(mode=0o700)
    mgr = RecoveryManager(Path(world.cfg.root), b, a)
    head = mgr.attest_current_governance()
    with mgr._locked():
        s = world.client.get("/api/v2/serving/leaderboard")
        j = world.client.post("/api/v2/ops/jobs/verify", json={"idempotency_key": "opus-probe-key-000001"})
        print("PROBE F1 under maintenance lock: serving", s.status_code, s.json()["detail"]["code"] if s.status_code >= 400 else "", "| ops enqueue", j.status_code, j.text[:90])
    try:
        mgr.create_backup(quiesced=True); print("PROBE F1 backup after unfenced enqueue: OK")
    except Exception as e:
        print("PROBE F1 backup after unfenced enqueue:", type(e).__name__, e)
