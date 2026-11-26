from __future__ import annotations

from threading import Event, Thread
import time

import pytest

from app.context.adapters import (FetchFailed, Page, PageRequest, ProviderHttpError,
                                  RateLimited, ResilientFetcher)
from app.ops.resilience import ProviderGuard
from app import scheduler


REQUEST = PageRequest(None, None, None, 10, 1.0)


def test_actual_ingestion_rechecks_rights_before_retry_after_503(tmp_path):
    from tests.p10_fixture import make_env, rights
    from app.data.rights import Operation
    env = make_env(tmp_path, max_attempts=3)
    calls = []
    class RevokingAdapter:
        source_id = "synthetic_filings"
        def fetch_page(self, request):
            calls.append(True)
            env.set_rights(rights(revoke=((Operation.INGEST, "document_metadata"),)))
            raise ProviderHttpError(503)
    result = env.runner.run("synthetic_filings", RevokingAdapter())
    assert result.status == "RIGHTS_REVOKED" and result.error_class == "INGEST_DENIED"
    assert calls == [True] and result.ingested == 0


class Adapter:
    source_id = "fixture"

    def __init__(self, call):
        self.call = call
        self.calls = 0

    def fetch_page(self, request):
        self.calls += 1
        return self.call(request)


def test_circuit_opens_after_bounded_retry_exhaustion_then_half_open_recovers():
    now = [0.0]
    bad = Adapter(lambda request: (_ for _ in ()).throw(ProviderHttpError(500)))
    guard = ProviderGuard(failure_threshold=2, cooldown_seconds=5, clock=lambda: now[0])
    fetch = ResilientFetcher(bad, max_attempts=1, guard=guard, clock=lambda: now[0])
    for _ in range(2):
        with pytest.raises(FetchFailed, match="HTTP_500"):
            fetch.fetch(REQUEST)
    with pytest.raises(FetchFailed) as rejected:
        fetch.fetch(REQUEST)
    assert rejected.value.error_class == "CIRCUIT_OPEN" and bad.calls == 2
    assert guard.status()["state"] == "OPEN"
    now[0] = 6.0
    bad.call = lambda request: Page((), None)
    assert fetch.fetch(REQUEST).items == ()
    assert guard.status()["state"] == "CLOSED"
    assert guard.status()["counters"]["quarantined"] == 1


def test_rate_limit_and_late_answer_never_escape_retry_budget():
    now = [0.0]
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    rate = Adapter(lambda request: (_ for _ in ()).throw(RateLimited(1000)))
    guarded = ResilientFetcher(rate, max_attempts=3, max_backoff_seconds=2,
                               sleep=sleep, clock=lambda: now[0], guard=ProviderGuard())
    with pytest.raises(FetchFailed) as raised:
        guarded.fetch(REQUEST)
    assert raised.value.error_class == "RATE_LIMITED" and rate.calls == 3 and slept == [2, 2]
    late = Adapter(lambda request: (now.__setitem__(0, now[0] + 10), Page((), None))[1])
    with pytest.raises(FetchFailed) as timed:
        ResilientFetcher(late, max_attempts=1, clock=lambda: now[0]).fetch(REQUEST)
    assert timed.value.error_class == "TIMEOUT" and late.calls == 1


def test_bulkhead_rejects_concurrent_excess_without_queuing():
    entered, release = Event(), Event()
    guard = ProviderGuard(max_inflight=1)
    adapter = Adapter(lambda request: (entered.set(), release.wait(2), Page((), None))[2])
    fetch = ResilientFetcher(adapter, max_attempts=1, guard=guard)
    thread = Thread(target=lambda: fetch.fetch(REQUEST), daemon=True)
    thread.start()
    assert entered.wait(1)
    with pytest.raises(FetchFailed) as raised:
        fetch.fetch(REQUEST)
    assert raised.value.error_class == "BULKHEAD_FULL" and adapter.calls == 1
    release.set()
    thread.join(2)
    assert not thread.is_alive() and guard.status()["inflight"] == 0


def test_noncooperative_adapter_returns_typed_deadline_and_retains_worker_slot(caplog):
    entered, release = Event(), Event()
    now = [0.0]
    guard = ProviderGuard(max_inflight=1, failure_threshold=1,
                          cooldown_seconds=1, clock=lambda: now[0])
    calls = []

    def ignore_timeout(request):
        calls.append(request.timeout_seconds)
        if len(calls) == 1:
            entered.set()
            release.wait(2)
        return Page((), None)

    fetch = ResilientFetcher(Adapter(ignore_timeout), max_attempts=1,
                             timeout_seconds=0.05, guard=guard)
    started = time.monotonic()
    with pytest.raises(FetchFailed) as timed:
        fetch.fetch(REQUEST)
    assert entered.is_set() and time.monotonic() - started < 0.5
    assert timed.value.error_class == "TIMEOUT" and guard.status()["inflight"] == 1
    assert timed.value.attempts == 1
    assert guard.status()["counters"]["timed_out"] == 1
    now[0] = 2.0
    with pytest.raises(FetchFailed) as refused:
        fetch.fetch(REQUEST)
    assert refused.value.error_class == "BULKHEAD_FULL" and len(calls) == 1
    assert refused.value.attempts == 0
    release.set()
    deadline = time.monotonic() + 1
    while guard.status()["inflight"] and time.monotonic() < deadline:
        time.sleep(0.005)
    assert guard.status()["inflight"] == 0
    assert guard.status()["counters"]["completed"] == 0  # late page discarded
    assert fetch.fetch(REQUEST).items == ()
    assert guard.status()["state"] == "CLOSED" and len(calls) == 2
    assert "secret" not in caplog.text.lower()


def test_scheduler_requires_explicit_fixture_executor(monkeypatch):
    monkeypatch.setattr(scheduler, "_scheduler", None)
    monkeypatch.setattr(scheduler, "_fixture_executor", None)
    scheduler.start_scheduler()
    assert scheduler.scheduler_status() == "DISABLED"
    called = []
    scheduler._run_scan_job()
    assert called == []
    monkeypatch.setattr(scheduler, "_fixture_executor", lambda: called.append("fixture"))
    scheduler._run_scan_job()
    assert called == ["fixture"]
    scheduler.stop_scheduler()


def test_guard_default_deadline_is_backwards_compatible_and_finite():
    guard = ProviderGuard(max_inflight=1)
    assert guard.execute(lambda: "fixture-result") == "fixture-result"
    assert guard.status()["inflight"] == 0
    for invalid in (0, -1, 61, float("inf"), float("nan")):
        with pytest.raises(ValueError, match="bounded wall-clock"):
            guard.execute(lambda: pytest.fail("invalid deadline must not run"), timeout_seconds=invalid)
    assert guard.status()["counters"]["completed"] == 1


def test_process_worker_ceiling_applies_across_distinct_guard_instances(monkeypatch):
    from threading import BoundedSemaphore
    from app.ops import resilience
    monkeypatch.setattr(resilience, "_GLOBAL_WORKER_SLOTS", BoundedSemaphore(2))
    release = Event()
    guards = [ProviderGuard(max_inflight=1) for _ in range(3)]
    calls = []
    try:
        for index in range(2):
            def held(index=index):
                calls.append(index)
                release.wait(2)
                return "discarded-late-result"
            with pytest.raises(resilience.GuardRejected, match="TIMEOUT"):
                guards[index].execute(held, timeout_seconds=.02)
        assert calls == [0, 1]
        with pytest.raises(resilience.GuardRejected, match="BULKHEAD_FULL"):
            guards[2].execute(lambda: pytest.fail("no third worker may start"), timeout_seconds=.02)
        assert [g.status()["inflight"] for g in guards] == [1, 1, 0]
    finally:
        release.set()
        deadline = time.monotonic() + 1
        while any(g.status()["inflight"] for g in guards) and time.monotonic() < deadline:
            time.sleep(.005)
    assert all(g.status()["inflight"] == 0 for g in guards)
    assert guards[2].execute(lambda: "recovered", timeout_seconds=.1) == "recovered"
    assert all(g.status()["counters"]["completed"] == 0 for g in guards[:2])


def test_failed_worker_start_releases_both_admission_slots(monkeypatch):
    from app.ops import resilience
    guard = ProviderGuard(max_inflight=1, failure_threshold=2)
    original = resilience.Thread.start
    monkeypatch.setattr(resilience.Thread, "start", lambda self: (_ for _ in ()).throw(RuntimeError("private fixture marker")))
    with pytest.raises(resilience.GuardRejected, match="UNAVAILABLE"):
        guard.execute(lambda: None, timeout_seconds=.1)
    assert guard.status()["inflight"] == 0
    monkeypatch.setattr(resilience.Thread, "start", original)
    assert guard.execute(lambda: 7, timeout_seconds=.1) == 7


def test_worker_scheduled_only_after_deadline_does_not_begin_callback(monkeypatch):
    from app.ops import resilience
    original = resilience.Thread
    scheduled = Event()
    release_schedule = Event()
    calls = []

    class DelayedThread(original):
        def run(self):
            scheduled.set()
            release_schedule.wait(1)
            super().run()

    monkeypatch.setattr(resilience, "Thread", DelayedThread)
    guard = ProviderGuard(max_inflight=1)
    try:
        with pytest.raises(resilience.GuardRejected, match="TIMEOUT"):
            guard.execute(lambda: calls.append("must-not-start"), timeout_seconds=.02)
        assert scheduled.is_set() and guard.status()["inflight"] == 1
    finally:
        release_schedule.set()
        deadline = time.monotonic() + 1
        while guard.status()["inflight"] and time.monotonic() < deadline:
            time.sleep(.005)
    assert guard.status()["inflight"] == 0 and calls == []
