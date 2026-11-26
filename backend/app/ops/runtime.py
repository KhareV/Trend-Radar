"""Explicit fixture-only job integration. There is no production scan handler."""
from uuid import uuid4
from app.ops.config import configured_fixture, OpsError
from app.ops.fence import shared_workspace
from app.ops.jobs import JobCoordinator, JobRunner
from app.ops.telemetry import METRICS

KIND = "fixture_verify"


def coordinator():
    cfg = configured_fixture(path_keys=("TR_SERVING_DB_PATH", "TR_SERVING_PRIVATE_ROOT"))
    return cfg, JobCoordinator(cfg.database, allowed_kinds=(KIND,), max_pending=8, max_running=1, max_records=512, max_attempts=3, lease_seconds=30)


def verify_handler(cfg):
    def verify(job):
        with shared_workspace(cfg):
            from app.serving.service import configured_store, verified
            store = configured_store()
            pin = store.pin()
            verified(store, pin)
            if store.pin() != pin:
                raise OpsError("GENERATION_CHANGED")
        # This verifies existing immutable data; it never scans or publishes.
    return verify


def enqueue(key):
    cfg, jobs = coordinator()
    return jobs.enqueue(KIND, key)


def run_one():
    cfg, jobs = coordinator()
    runner = JobRunner(jobs, {KIND: verify_handler(cfg)})
    try:
        result = runner.run_once("fixture-worker-" + uuid4().hex)
        if result is not None and result.state != "SUCCEEDED":
            METRICS.event("job_failed")
        return result
    except Exception:
        METRICS.event("job_failed")
        raise
