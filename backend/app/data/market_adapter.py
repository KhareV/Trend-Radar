"""Bounded, injected transport for fixture providers; no live provider is configured."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class FetchFailure:
    run_id: str
    provider: str
    reason: str
    attempts: int


class BoundedAdapter:
    def __init__(self, transport: Callable[[str, float], T], *, max_attempts: int = 2,
                 timeout_seconds: float = 3.0, queue_limit: int = 100,
                 min_interval_seconds: float = 0.0,
                 sleep: Callable[[float], None] | None = None):
        if not 1 <= max_attempts <= 3 or timeout_seconds <= 0 or not 1 <= queue_limit <= 1000 or min_interval_seconds < 0:
            raise ValueError("bounded transport configuration required")
        self.transport = transport
        self.max_attempts = max_attempts
        self.timeout_seconds = timeout_seconds
        self.queue_limit = queue_limit
        self.min_interval_seconds = min_interval_seconds
        self.sleep = sleep or (lambda seconds: None)

    def fetch(self, keys: tuple[str, ...], *, provider: str, run_id: str) -> tuple[dict[str, T], tuple[FetchFailure, ...]]:
        if len(keys) > self.queue_limit or len(keys) != len(set(keys)):
            raise ValueError("queue bound or duplicate key")
        output: dict[str, T] = {}
        failures = []
        for index, key in enumerate(keys):
            if index and self.min_interval_seconds:
                self.sleep(self.min_interval_seconds)
            for attempt in range(1, self.max_attempts + 1):
                try:
                    output[key] = self.transport(key, self.timeout_seconds)
                    break
                except (TimeoutError, ConnectionError) as exc:
                    if attempt == self.max_attempts:
                        failures.append(FetchFailure(run_id, provider, type(exc).__name__, attempt))
                    else:
                        # Deterministic key-derived jitter makes tests reproducible.
                        jitter = sum(key.encode()) % 10 / 100
                        self.sleep(min(1.0, 0.1 * 2 ** (attempt - 1) + jitter))
        return output, tuple(failures)
