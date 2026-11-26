"""Bounded, constant-cardinality in-memory operational measurements; no payloads.

Snapshots expose aggregates only, not peer/IPs, paths, query strings, exceptions,
workspace identifiers or analyst context. Collection never opens a database.
"""
from collections import deque
from datetime import datetime, timezone
import threading
import time

CATEGORIES = ("core", "serving", "context", "monitor", "research", "assistant", "ops", "other")
EVENTS = ("rights_denied", "revocation", "publication_failed", "snapshot_failed", "quarantine", "provider_failed", "backup_failed", "restore_failed", "job_failed")


class Telemetry:
    def __init__(self, capacity=512, retention_seconds=3600):
        if not 1 <= capacity <= 4096 or not 1 <= retention_seconds <= 86400:
            raise ValueError("bounded telemetry policy required")
        self._rows = deque(maxlen=capacity)
        self._events = deque(maxlen=capacity)
        self._lock = threading.Lock()
        self.retention_seconds = retention_seconds

    def record(self, category, status, milliseconds):
        category = category if category in CATEGORIES else "other"
        value = max(0.0, min(float(milliseconds), 3600000.0))
        with self._lock:
            self._rows.append((time.monotonic(), category, int(status), value, datetime.now(timezone.utc)))

    def event(self, name):
        if name not in EVENTS:
            return
        with self._lock:
            self._events.append((time.monotonic(), name))

    def snapshot(self):
        cutoff = time.monotonic() - self.retention_seconds
        with self._lock:
            while self._rows and self._rows[0][0] < cutoff:
                self._rows.popleft()
            while self._events and self._events[0][0] < cutoff:
                self._events.popleft()
            rows, events = list(self._rows), list(self._events)
        latencies = sorted(r[3] for r in rows)
        return {"requests": len(rows), "errors": sum(r[2] >= 400 for r in rows),
                "p50_ms": latencies[(len(latencies) - 1) // 2] if latencies else None,
                "p95_ms": latencies[min(len(latencies) - 1, int(len(latencies) * .95))] if latencies else None,
                "last_success": max((r[4] for r in rows if r[2] < 400), default=None),
                "events": {n: sum(e[1] == n for e in events) for n in EVENTS},
                "sample_capacity": self._rows.maxlen, "retention_seconds": self.retention_seconds}


METRICS = Telemetry()
