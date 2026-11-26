"""Provider adapter contract, credential abstraction, resilient fetching and synthetic feeds.

No adapter in this module can open a network connection. The only adapter implementation is a
deterministic in-memory fixture; a real provider needs an owner-recorded rights agreement, a reviewed
URL/host policy and a separate implementation behind this same contract.

Credentials are read from the environment at request time by NAME, held in an object whose
representation is redacted, and never logged or placed in an exception message.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from hashlib import sha256
import os
from threading import Event, Lock
import time
from typing import Callable, Protocol, Sequence

from app.context.sources import SourceDefinition
from app.ops.resilience import GuardRejected, ProviderGuard


# ---- errors ----------------------------------------------------------------------------------------
class CredentialMissing(Exception):
    """A credential is required and absent. Raised before any request is issued."""


class ProviderHttpError(Exception):
    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.status = status


class Unauthorized(ProviderHttpError):
    pass


class RateLimited(Exception):
    def __init__(self, retry_after: float | None = None):
        super().__init__("rate limited")
        self.retry_after = retry_after


class FetchFailed(Exception):
    def __init__(self, error_class: str, attempts: int):
        super().__init__(f"{error_class} after {attempts} attempt(s)")
        self.error_class = error_class
        self.attempts = attempts


# ---- credentials -----------------------------------------------------------------------------------
@dataclass(frozen=True, repr=False)
class Credential:
    source_id: str
    _secret: str = field(repr=False, compare=False)

    def reveal(self) -> str:
        return self._secret

    def __repr__(self) -> str:
        return f"Credential(source_id={self.source_id!r}, secret=<redacted>)"

    __str__ = __repr__


class CredentialProvider(Protocol):
    def get(self, source: SourceDefinition) -> Credential | None: ...


class EnvCredentialProvider:
    """Reads the variable NAMED by the catalogue entry; an empty value is treated as absent."""

    def get(self, source: SourceDefinition) -> Credential | None:
        if not source.credential_env:
            return None
        value = os.environ.get(source.credential_env, "").strip()
        return Credential(source.source_id, value) if value else None


class NoCredentials:
    def get(self, source: SourceDefinition) -> Credential | None:
        return None


# ---- wire contract ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class RawItem:
    """What a provider returned, untrusted and unparsed. Validation happens in ``quarantine.inspect_item``."""
    source_item_id: str
    source_type: str
    mime: str
    body: bytes
    url: str | None = None
    title: str | None = None
    published_raw: str | None = None
    published_zone: str | None = None        # declared source zone, needed to read a naive timestamp
    event_date_raw: str | None = None
    language: str | None = None
    declared_charset: str | None = None
    issuer_refs: tuple[tuple[str, str], ...] = ()
    context: dict = field(default_factory=dict)
    revision_of_item_id: str | None = None
    redirect_chain: tuple[str, ...] = ()


@dataclass(frozen=True)
class PageRequest:
    cursor: str | None
    if_none_match: str | None
    if_modified_since: str | None
    page_size: int
    timeout_seconds: float
    credential: Credential | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Page:
    items: tuple[RawItem, ...]
    next_cursor: str | None
    etag: str | None = None
    last_modified: str | None = None
    not_modified: bool = False


class ProviderAdapter(Protocol):
    source_id: str

    def fetch_page(self, request: PageRequest) -> Page: ...


# ---- bounded, resilient fetching -------------------------------------------------------------------
class ResilientFetcher:
    """Timeouts, bounded retries, exponential backoff, a minimum request interval and Retry-After handling.

    ``Retry-After`` is provider-controlled input, so it is capped; attempts are bounded; a rejected credential
    is never retried and its value never appears in a message.
    """

    def __init__(self, adapter: ProviderAdapter, *, max_attempts: int = 3, timeout_seconds: float = 5.0,
                 min_interval_seconds: float = 0.0, max_backoff_seconds: float = 8.0,
                 sleep: Callable[[float], None] | None = None, clock: Callable[[], float] | None = None,
                 guard: ProviderGuard | None = None, authorize: Callable[[], bool] | None = None):
        if not 1 <= max_attempts <= 5 or not 0 < timeout_seconds <= 60 or min_interval_seconds < 0 or not 0 < max_backoff_seconds <= 60:
            raise ValueError("bounded fetch configuration required")
        self.adapter = adapter
        self.max_attempts = max_attempts
        self.timeout_seconds = timeout_seconds
        self.min_interval_seconds = min_interval_seconds
        self.max_backoff_seconds = max_backoff_seconds
        self.sleep = sleep or time.sleep
        self.clock = clock or time.monotonic
        self._last_request: float | None = None
        self._pace_lock = Lock()
        # A per-fetcher guard makes the wall-clock deadline mandatory even for
        # callers that do not inject the shared per-source circuit/bulkhead.
        # The guard module also caps all admitted workers process-wide.
        self.guard = guard or ProviderGuard()
        self.authorize = authorize

    def _pace(self) -> None:
        with self._pace_lock:
            if self.min_interval_seconds and self._last_request is not None:
                wait = self.min_interval_seconds - (self.clock() - self._last_request)
                if wait > 0:
                    self.sleep(wait)
            self._last_request = self.clock()

    def _backoff(self, attempt: int, key: str) -> float:
        jitter = sum(key.encode()) % 10 / 100            # deterministic, so tests are reproducible
        return min(self.max_backoff_seconds, 0.1 * 2 ** (attempt - 1) + jitter)

    def fetch(self, request: PageRequest) -> Page:
        cancelled = Event()
        progress, progress_lock = [0], Lock()
        try:
            return self.guard.execute(
                lambda: self._fetch_bounded(request, cancelled, progress, progress_lock),
                timeout_seconds=self.timeout_seconds, cancel_event=cancelled,
            )
        except GuardRejected as exc:
            # A deadline is not proof that no request ran. Admission refusals
            # remain zero; a noncooperative in-flight attempt is counted.
            with progress_lock:
                attempts = progress[0]
            raise FetchFailed(exc.reason, attempts) from None

    def _fetch_bounded(self, request: PageRequest, cancelled: Event,
                       progress: list[int], progress_lock) -> Page:
        request = replace(request, timeout_seconds=self.timeout_seconds)
        failure = "UNKNOWN"
        for attempt in range(1, self.max_attempts + 1):
            if cancelled.is_set():
                raise FetchFailed("TIMEOUT", attempt - 1)
            self._pace()
            if cancelled.is_set():
                raise FetchFailed("TIMEOUT", attempt - 1)
            if self.authorize is not None and not self.authorize():
                raise FetchFailed("INGEST_DENIED", attempt - 1)
            try:
                started = self.clock()
                with progress_lock:
                    progress[0] = attempt
                page = self.adapter.fetch_page(request)
                if cancelled.is_set():
                    raise FetchFailed("TIMEOUT", attempt)
                if self.clock() - started > self.timeout_seconds:
                    raise TimeoutError()               # a late answer is never accepted (adapters must also set their own socket timeouts)
                return page
            except CredentialMissing:
                raise FetchFailed("CREDENTIALS_MISSING", attempt) from None
            except Unauthorized:
                raise FetchFailed("AUTH_REJECTED", attempt) from None          # never retried; never echoes the credential
            except RateLimited as exc:
                failure = "RATE_LIMITED"
                if attempt < self.max_attempts:
                    delay = exc.retry_after if exc.retry_after is not None and exc.retry_after >= 0 else self._backoff(attempt, request.cursor or "")
                    self.sleep(min(delay, self.max_backoff_seconds))
            except TimeoutError:
                failure = "TIMEOUT"
                if attempt < self.max_attempts:
                    self.sleep(self._backoff(attempt, request.cursor or ""))
            except ConnectionError:
                failure = "CONNECTION"
                if attempt < self.max_attempts:
                    self.sleep(self._backoff(attempt, request.cursor or ""))
            except ProviderHttpError as exc:
                if exc.status >= 500:
                    failure = f"HTTP_{exc.status}"
                    if attempt < self.max_attempts:
                        self.sleep(self._backoff(attempt, request.cursor or ""))
                else:
                    raise FetchFailed("NOT_FOUND" if exc.status == 404 else f"HTTP_{exc.status}", attempt) from None
        raise FetchFailed(failure, self.max_attempts)


# ---- the only adapter in this phase: a deterministic in-memory fixture -------------------------------
class SyntheticFeedAdapter:
    """Pages of ``RawItem`` held in memory. Records every request so tests can prove what was (not) sent."""

    def __init__(self, source: SourceDefinition, pages: Sequence[Sequence[RawItem]], *, faults: dict[int, Exception] | None = None):
        if not source.synthetic:
            raise ValueError("the fixture adapter serves synthetic sources only")
        self.source = source
        self.source_id = source.source_id
        self.pages = [tuple(page) for page in pages]
        self.faults = dict(faults or {})
        self.calls: list[PageRequest] = []

    last_modified = "Sun, 01 Nov 2026 00:00:00 GMT"

    @property
    def etag(self) -> str:
        digest = sha256()
        for page in self.pages:
            for item in page:
                digest.update(repr(item).encode() + b"\0")             # every field: a change to context, time, title or references changes the validator
        return f'"{digest.hexdigest()[:16]}"'

    def fetch_page(self, request: PageRequest) -> Page:
        index = len(self.calls)
        self.calls.append(request)
        if self.source.credentials_required and request.credential is None:
            raise CredentialMissing()
        fault = self.faults.get(index)
        if fault is not None:
            raise fault
        if request.cursor is None and (request.if_none_match == self.etag if request.if_none_match else request.if_modified_since == self.last_modified):
            return Page((), None, etag=self.etag, last_modified=self.last_modified, not_modified=True)      # ETag wins when both are sent, as in HTTP
        position = 0
        if request.cursor is not None:
            if not request.cursor.startswith("p") or not request.cursor[1:].isdigit():
                raise ProviderHttpError(400)
            position = int(request.cursor[1:])
        if position >= len(self.pages):
            return Page((), None, etag=self.etag)
        following = f"p{position + 1}" if position + 1 < len(self.pages) else None
        return Page(self.pages[position][: request.page_size], following, etag=self.etag if position == 0 else None,
                    last_modified=self.last_modified if position == 0 else None)


def build_adapter(source: SourceDefinition, pages: Sequence[Sequence[RawItem]] | None = None) -> ProviderAdapter | None:
    """The catalogue has no live adapter, so a real source yields ``None`` (UNCONFIGURED)."""
    if source.adapter_kind != "SYNTHETIC":
        return None
    return SyntheticFeedAdapter(source, pages or [()])
