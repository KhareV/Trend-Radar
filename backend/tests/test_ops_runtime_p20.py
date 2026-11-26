"""Actual operator integration, admission, telemetry and recovery command drills."""
import fcntl
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ops import cli, runtime
from app.ops.jobs import JobCoordinator, JobRunner
from app.ops.telemetry import Telemetry
from tests.p19_fixtures import no_network  # noqa: F401
from tests.p20_world import make_world


@pytest.fixture
def world(tmp_path, monkeypatch):
    return make_world(tmp_path / "workspace", monkeypatch)


def test_actual_verification_job_is_idempotent_read_only_and_reports_durable_outcome(world):
    before = world.generations.pin()
    response = world.client.post("/api/v2/ops/jobs/verify", json={"idempotency_key":"fixture-verification-idempotent"})
    assert response.status_code == 200, response.text
    again = world.client.post("/api/v2/ops/jobs/verify", json={"idempotency_key":"fixture-verification-idempotent"})
    assert again.json()["job_id"] == response.json()["job_id"]
    done = runtime.run_one()
    assert done.state == "SUCCEEDED" and runtime.run_one() is None
    assert world.generations.pin() == before
    assert runtime.coordinator()[1].counts()["succeeded"] == 1


def test_maintenance_fences_actual_api_and_jobs(world):
    with os.fdopen(os.open(world.cfg.control_root / "workspace.lock", os.O_CREAT | os.O_RDWR, 0o600), "a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        denied = world.client.get("/api/v2/serving/leaderboard")
        assert denied.status_code == 503 and denied.json()["detail"]["code"] == "MAINTENANCE_ACTIVE"
        runtime.enqueue("maintenance-verification")
        result = runtime.run_one()
        assert result.state == "PENDING"  # failed verification is never PASS
    assert world.client.get("/api/v2/serving/leaderboard").status_code == 200


def test_worker_expiry_during_callback_never_reports_success(tmp_path):
    now = [0.0]
    jobs = JobCoordinator(tmp_path / "jobs.sqlite", clock=lambda: now[0], lease_seconds=1)
    jobs.enqueue("fixture_scan", "expires")
    runner = JobRunner(jobs, {"fixture_scan":lambda job: now.__setitem__(0, 2.0)})
    assert runner.run_once("worker").state == "RUNNING"
    assert jobs.counts()["succeeded"] == 0
    assert jobs.recover_expired() == 1


def test_optional_invalid_store_does_not_block_core_but_is_unavailable_in_health(world, monkeypatch):
    monkeypatch.setenv("TR_ASSISTANT_DB_PATH", "/private/untrusted/assistant.sqlite")
    monkeypatch.setenv("TR_LAB_DB_PATH", "/private/untrusted/lab.sqlite")
    assert world.client.get("/api/v2/serving/leaderboard").status_code == 200
    health = world.client.get("/api/v2/ops/health")
    assert health.status_code == 200
    assert next(x for x in health.json()["components"] if x["component"] == "assistant")["status"] == "UNAVAILABLE"
    assert world.client.post("/api/v2/assistant/plan", json={}).status_code == 503


def test_bounded_metrics_have_no_arbitrary_labels_and_expire(monkeypatch):
    from app.ops import telemetry
    now = [0.0]
    monkeypatch.setattr(telemetry.time, "monotonic", lambda: now[0])
    metrics = Telemetry(capacity=3, retention_seconds=2)
    for _ in range(10):
        metrics.record("private-secret-label", 500, 5)
        metrics.event("quarantine")
    snapshot = metrics.snapshot()
    assert snapshot["requests"] == 3 and snapshot["events"]["quarantine"] == 3
    assert "private-secret-label" not in json.dumps(snapshot)
    now[0] = 3.0
    assert metrics.snapshot()["requests"] == 0


def test_same_run_different_source_manifest_is_not_healthy(world):
    from hashlib import sha256
    active = world.snapshot / "active.json"
    pointer = json.loads(active.read_bytes())
    manifest = world.snapshot / pointer["scan_run_id"] / "manifest.json"
    data = json.loads(manifest.read_bytes())
    data["manifest_sha256"] = "0" * 64
    manifest.write_text(json.dumps(data, sort_keys=True, separators=(",", ":")))
    pointer["manifest_sha256"] = sha256(manifest.read_bytes()).hexdigest()
    active.write_text(json.dumps(pointer))
    result = world.client.get("/api/v2/ops/health")
    assert result.status_code == 200
    assert next(x for x in result.json()["components"] if x["component"] == "snapshot")["status"] == "UNAVAILABLE"


def test_actual_cli_backup_health_and_inactive_restore(world, tmp_path):
    (tmp_path / "backups").mkdir(mode=0o700)
    (tmp_path / "authority").mkdir(mode=0o700)
    shared = {"backup_root":str(tmp_path / "backups"), "authority_root":str(tmp_path / "authority")}
    def command(name, **kw):
        return cli.execute(SimpleNamespace(command=name, **shared, **kw))
    head = command("attest")["authority_head"]
    backup = command("backup", quiesced=True)
    assert command("verify-backup", backup_id=backup["backup_id"])["integrity"] == "PASS"
    health = world.client.get("/api/v2/ops/health")
    assert health.status_code == 200, health.text
    assert next(x for x in health.json()["components"] if x["component"] == "backup")["status"] == "AVAILABLE"
    result = command("restore", backup_id=backup["backup_id"], authority_head=head, quiesced=True)
    assert result["status"] == "INACTIVE_EPOCH_STAGED" and result["runtime_activated"] is False
    assert world.client.get("/api/v2/serving/leaderboard").status_code == 200
