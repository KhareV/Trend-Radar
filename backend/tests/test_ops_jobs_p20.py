from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from multiprocessing import get_context
import sqlite3

import pytest

from app.ops.jobs import JobBusy, JobCoordinator, JobLimit, JobRunner


def coordinator(tmp_path, now, **options):
    return JobCoordinator(tmp_path / ".ops" / "control.sqlite", clock=lambda: now[0], **options)


def _enqueue_child(path, output):
    job = JobCoordinator(path).enqueue("fixture_scan", "same-across-processes")
    output.put(job.job_id)


def test_idempotency_queue_bounds_and_no_payload_or_key_storage(tmp_path):
    now = [100.0]
    jobs = coordinator(tmp_path, now, max_pending=1, max_running=1, max_records=2)
    first = jobs.enqueue("fixture_scan", "sensitive-request-key")
    assert jobs.enqueue("fixture_scan", "sensitive-request-key").job_id == first.job_id
    with pytest.raises(JobLimit):
        jobs.enqueue("fixture_scan", "second")
    assert jobs.counts() == {"pending": 1, "running": 0, "succeeded": 0, "exhausted": 0}
    assert "sensitive-request-key" not in jobs.db_path.read_bytes().decode("latin1")
    with pytest.raises(ValueError):
        jobs.enqueue("arbitrary_import", "key")


def test_claim_is_atomic_across_two_instances_and_fenced_after_expiry(tmp_path):
    now = [100.0]
    first = coordinator(tmp_path, now, max_pending=2, max_running=1, lease_seconds=2)
    second = coordinator(tmp_path, now, max_pending=2, max_running=1, lease_seconds=2)
    expected = first.enqueue("fixture_scan", "once")
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(lambda pair: pair[0].claim(pair[1]), [(first, "worker-a"), (second, "worker-b")]))
    held = [claim for claim in claims if claim is not None]
    assert len(held) == 1 and held[0].job_id == expected.job_id
    old = held[0]
    now[0] = 103.0
    assert second.recover_expired() == 1
    now[0] = 104.0
    new = second.claim("worker-new")
    assert new is not None and new.fence == old.fence + 1 and new.lease_token != old.lease_token
    assert not first.heartbeat(old.job_id, "worker-a", old.lease_token, old.fence)
    assert not first.complete(old.job_id, "worker-a", old.lease_token, old.fence)
    assert second.complete(new.job_id, "worker-new", new.lease_token, new.fence)
    assert first.counts()["succeeded"] == 1


def test_bounded_retries_exhaustion_and_drain(tmp_path):
    now = [0.0]
    jobs = coordinator(tmp_path, now, max_attempts=2)
    jobs.enqueue("fixture_scan", "retry")
    first = jobs.claim("worker")
    assert first is not None
    assert jobs.fail(first.job_id, "worker", first.lease_token, first.fence, "a secret error")
    assert jobs.claim("worker") is None
    now[0] = 1.0
    second = jobs.claim("worker")
    assert second and second.attempts == 2
    assert jobs.fail(second.job_id, "worker", second.lease_token, second.fence, "TIMEOUT")
    assert jobs.counts()["exhausted"] == 1
    with sqlite3.connect(jobs.db_path) as conn:
        assert conn.execute("SELECT error_class FROM tr_ops_job").fetchone()[0] == "TIMEOUT"
    jobs.drain()
    assert jobs.claim("worker") is None
    with pytest.raises(JobLimit):
        jobs.enqueue("fixture_scan", "after-stop")


def test_runner_uses_injected_handler_only_and_sanitizes_failure(tmp_path):
    now = [0.0]
    jobs = coordinator(tmp_path, now)
    calls = []
    runner = JobRunner(jobs, {"fixture_scan": lambda job: calls.append(job.job_id)})
    accepted = jobs.enqueue("fixture_scan", "run")
    assert runner.run_once("worker").job_id == accepted.job_id
    assert calls == [accepted.job_id] and jobs.counts()["succeeded"] == 1
    failed = JobRunner(jobs, {"fixture_scan": lambda job: (_ for _ in ()).throw(RuntimeError("secret"))})
    jobs.enqueue("fixture_scan", "fail")
    failed.run_once("worker")
    assert jobs.counts()["pending"] == 1
    assert "secret" not in jobs.db_path.read_bytes().decode("latin1")


def test_idempotency_survives_process_restart(tmp_path):
    path = tmp_path / ".ops" / "control.sqlite"
    ctx = get_context("spawn")
    output = ctx.Queue()
    first = ctx.Process(target=_enqueue_child, args=(path, output))
    first.start()
    first.join(10)
    assert first.exitcode == 0
    first_id = output.get(timeout=2)
    second = ctx.Process(target=_enqueue_child, args=(path, output))
    second.start()
    second.join(10)
    assert second.exitcode == 0
    assert output.get(timeout=2) == first_id


def test_sqlite_busy_is_typed_and_does_not_accept_job(tmp_path):
    now = [0.0]
    jobs = coordinator(tmp_path, now)
    with sqlite3.connect(jobs.db_path) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        with pytest.raises(JobBusy):
            jobs.enqueue("fixture_scan", "locked")
        lock.rollback()
    assert jobs.counts()["pending"] == 0


def test_expired_recovery_preserves_pending_limit(tmp_path):
    now = [0.0]
    jobs = coordinator(tmp_path, now, max_pending=1, max_running=1, lease_seconds=1)
    jobs.enqueue("fixture_scan", "running")
    held = jobs.claim("worker")
    jobs.enqueue("fixture_scan", "pending")
    now[0] = 2.0
    assert jobs.recover_expired() == 1
    assert jobs.counts()["pending"] == 1
    assert jobs.counts()["exhausted"] == 1
    assert not jobs.complete(held.job_id, "worker", held.lease_token, held.fence)


def test_heartbeat_retains_lease_and_wrong_fence_cannot_extend(tmp_path):
    now = [0.0]
    jobs = coordinator(tmp_path, now, lease_seconds=2)
    jobs.enqueue("fixture_scan", "heartbeat")
    held = jobs.claim("worker")
    now[0] = 1.0
    assert not jobs.heartbeat(held.job_id, "worker", held.lease_token, held.fence + 1)
    assert jobs.heartbeat(held.job_id, "worker", held.lease_token, held.fence)
    now[0] = 2.5
    assert jobs.recover_expired() == 0
    assert jobs.complete(held.job_id, "worker", held.lease_token, held.fence)


def test_failure_cannot_overfill_queue_while_another_job_is_pending(tmp_path):
    jobs = coordinator(tmp_path, [0.0], max_pending=1, max_running=1, max_records=2)
    jobs.enqueue("fixture_scan", "running")
    held = jobs.claim("worker")
    jobs.enqueue("fixture_scan", "fills-pending-slot")
    assert jobs.fail(held.job_id, "worker", held.lease_token, held.fence)
    assert jobs.counts()["pending"] == 1 and jobs.get(held.job_id).state == "EXHAUSTED"
