"""Bounded wall-clock deadline, circuit breaker and bulkhead for injected adapters.

An adapter should enforce its socket timeout too. A noncooperative callback can
remain blocked after the caller's deadline, so it retains its worker slot until
it exits. No late return value can be published to the timed-out caller.
"""

from __future__ import annotations

from threading import BoundedSemaphore, Event, Lock, Thread
import time
from typing import Callable, TypeVar


T = TypeVar("T")
_GLOBAL_WORKER_SLOTS = BoundedSemaphore(64)


class GuardRejected(Exception):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


class ProviderGuard:
    def __init__(self, *, max_inflight: int = 2, failure_threshold: int = 3,
                 cooldown_seconds: float = 30.0, clock: Callable[[], float] | None = None):
        if not 1 <= max_inflight <= 64 or not 1 <= failure_threshold <= 20 or not 1 <= cooldown_seconds <= 3600:
            raise ValueError("bounded provider guard configuration required")
        self.max_inflight = max_inflight
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.clock = clock or time.monotonic
        self._slots = BoundedSemaphore(max_inflight)
        self._lock = Lock()
        self._state = "CLOSED"
        self._failures = 0
        self._opened_at = 0.0
        self._inflight = 0
        self._probe = False
        self._counters = {"completed": 0, "failed": 0, "timed_out": 0,
                          "circuit_rejected": 0, "bulkhead_rejected": 0, "quarantined": 0}

    def _increment(self, key: str) -> None:
        self._counters[key] = min(1_000_000_000, self._counters[key] + 1)

    def _failure(self, probe: bool) -> None:
        self._increment("failed")
        self._failures = min(self.failure_threshold, self._failures + 1)
        if probe or self._failures >= self.failure_threshold:
            self._state = "OPEN"
            self._opened_at = self.clock()
            self._increment("quarantined")

    def _release(self, probe: bool) -> None:
        self._inflight -= 1
        if probe:
            self._probe = False
        self._slots.release()
        _GLOBAL_WORKER_SLOTS.release()

    def execute(self, callback: Callable[[], T], *, timeout_seconds: float = 5.0,
                cancel_event: Event | None = None) -> T:
        """Return within one total wall-clock budget, including retries and pacing.

        One daemon worker is created only after both bounded slots are admitted.
        A timeout returns promptly and leaves that slot occupied until the
        callback exits; cancellation is cooperative and no thread is killed.
        """
        if not 0 < timeout_seconds <= 60:
            raise ValueError("bounded wall-clock deadline required")
        with self._lock:
            now = self.clock()
            if self._state == "OPEN" and now - self._opened_at >= self.cooldown_seconds:
                self._state = "HALF_OPEN"
            if self._state == "OPEN" or (self._state == "HALF_OPEN" and self._probe):
                self._increment("circuit_rejected")
                raise GuardRejected("CIRCUIT_OPEN")
            if not self._slots.acquire(blocking=False):
                self._increment("bulkhead_rejected")
                raise GuardRejected("BULKHEAD_FULL")
            if not _GLOBAL_WORKER_SLOTS.acquire(blocking=False):
                self._slots.release()
                self._increment("bulkhead_rejected")
                raise GuardRejected("BULKHEAD_FULL")
            self._inflight += 1
            probe = self._state == "HALF_OPEN"
            if probe:
                self._probe = True

        deadline = time.monotonic() + timeout_seconds
        done = Event()
        ticket: dict[str, object] = {"finished": False, "finished_at": None,
                                     "abandoned": False, "result": None, "error": None}

        def run() -> None:
            result = None
            error = None
            with self._lock:
                # The OS may schedule an admitted thread only after its caller
                # has timed out. Never begin retrieval in that case.
                run_callback = not ticket["abandoned"] and time.monotonic() < deadline
            try:
                if run_callback:
                    result = callback()
            except BaseException as exc:
                error = exc
            with self._lock:
                # An abandoned caller cannot consume the value. Do not retain
                # potentially sensitive late data or an exception traceback.
                if not ticket["abandoned"]:
                    ticket["result"] = result
                    ticket["error"] = error
                ticket["finished"] = True
                ticket["finished_at"] = time.monotonic()
                if ticket["abandoned"]:
                    # The caller already recorded the timeout. Ignore a late
                    # result/error and release exactly once, only now.
                    self._release(probe)
            done.set()

        try:
            Thread(target=run, name="tr-provider-guard", daemon=True).start()
        except RuntimeError:
            with self._lock:
                self._failure(probe)
                self._release(probe)
            raise GuardRejected("UNAVAILABLE") from None

        done.wait(max(0.0, deadline - time.monotonic()))
        with self._lock:
            if not ticket["finished"] or ticket["finished_at"] > deadline:
                ticket["abandoned"] = True
                if cancel_event is not None:
                    cancel_event.set()
                self._increment("timed_out")
                self._failure(probe)
                if ticket["finished"]:
                    self._release(probe)
                raise GuardRejected("TIMEOUT")
            error = ticket["error"]
            result = ticket["result"]
            if error is None:
                self._increment("completed")
                self._failures = 0
                if probe:
                    self._state = "CLOSED"
            else:
                self._failure(probe)
            self._release(probe)
        if error is not None:
            raise error
        return result  # type: ignore[return-value]

    def status(self) -> dict[str, object]:
        with self._lock:
            return {"state": self._state, "inflight": self._inflight,
                    "max_inflight": self.max_inflight, "consecutive_failures": self._failures,
                    "counters": dict(self._counters)}
