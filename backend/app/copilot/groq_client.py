"""A small, bounded client for GroqCloud's OpenAI-compatible API. Stdlib + httpx only (httpx is already a dependency); no SDK.

* One fixed host (api.groq.com), HTTPS, redirects disabled: a response cannot send a request anywhere else.
* The key goes only into the Authorization header; no error message, log line or return value contains it.
* Free-tier aware: a client-side window keeps requests/minute and an estimated tokens/minute under the published limits, a 429 honours Retry-After (bounded), and nothing retries forever.
* Model-agnostic: the model id is configuration; `choose_model` picks from what the ACCOUNT reports, and never selects a model Groq has shut down."""
from __future__ import annotations

import json
import math
import threading
import time
import zlib
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

BASE = "https://api.groq.com/openai/v1"
DEFAULT_TIMEOUT_S = 30.0
MAX_RETRY_WAIT_S = 20            # a longer Retry-After is reported to the user instead of blocking a request
FREE_RPM = 30
FREE_TPM = 8000
TPM_HEADROOM = 0.8               # stay under the published tokens-per-minute limit: the estimate is rough
# Shut down / unsuitable for chat with tools. Groq retired both Llama text models for free and developer tiers on 16 Aug 2026 and the Compound models on 21 Sep 2026
# (console.groq.com/docs/deprecations); the models page can lag behind, so the list is enforced here and the account's own /models answer decides the rest.
DEPRECATED = {"llama-3.3-70b-versatile", "llama-3.1-8b-instant", "groq/compound", "groq/compound-mini"}
NOT_CHAT = ("whisper", "orpheus", "prompt-guard", "guard", "safeguard", "tts", "embed", "distil-whisper")
PREFERENCE = ("llama", "openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen")      # Llama first (the owner's preference), then models Groq recommends as replacements


class GroqError(Exception):
    code = "AI_PROVIDER_ERROR"


class GroqAuthError(GroqError):
    code = "AI_KEY_REJECTED"


class GroqRateLimited(GroqError):
    code = "AI_RATE_LIMITED"

    def __init__(self, retry_after: int | None = None, scope: str = "provider"):
        super().__init__(f"rate limited ({scope})")
        self.retry_after, self.scope = retry_after, scope


class GroqRevoked(GroqError):
    code = "AI_DATA_NOT_AUTHORIZED"


class GroqPaymentRequired(GroqError):
    """HTTP 402 or an explicit billing demand. Never retried, never worked around: the provider is switched off for the day (ZERO_COST_POLICY)."""
    code = "AI_PAYMENT_REQUIRED"


class ZeroCostBlocked(GroqError):
    """The model or request failed the zero-cost policy BEFORE anything was sent."""
    code = "AI_ZERO_COST_BLOCKED"


class GroqUnavailable(GroqError):
    code = "AI_UNAVAILABLE"


class GroqBadToolCall(GroqError):
    code = "AI_TOOL_CALL_INVALID"


@dataclass(frozen=True)
class ChatResult:
    message: dict
    finish_reason: str | None
    input_tokens: int
    output_tokens: int
    rate: dict = field(default_factory=dict)       # remaining requests/tokens as reported by the provider (observability only)


def estimate_tokens(payload: Any) -> int:
    return int(len(json.dumps(payload, separators=(",", ":"), default=str)) / 3.5) + 1


def choose_model(available: list[str], configured: str | None = None) -> dict:
    """Pick a model from what the account reports. Returns {model, llama, reason}; model None when nothing suitable exists."""
    usable = [m for m in available if m not in DEPRECATED and not any(n in m.lower() for n in NOT_CHAT)]
    if configured:
        if configured in DEPRECATED:
            return {"model": None, "llama": False, "reason": f"{configured} was shut down by Groq for free and developer accounts"}
        if configured in usable:
            return {"model": configured, "llama": "llama" in configured.lower(), "reason": "configured model is available on this account"}
        return {"model": None, "llama": False, "reason": f"configured model {configured} is not offered to this account"}
    for pref in PREFERENCE:
        for m in usable:
            if m == pref or (pref in ("llama", "qwen/qwen") and pref in m.lower()):
                return {"model": m, "llama": "llama" in m.lower(), "reason": "first available model in the preference order (Llama, gpt-oss, Qwen)" if "llama" in m.lower() else
                        "no Llama text model is offered to this account (Groq retired them for free accounts); using the preferred available alternative"}
    return {"model": None, "llama": False, "reason": "the account offers no suitable text model"}


class _Window:
    """Sliding 60-second window over (time, tokens). Thread-safe; ONE shared instance covers every question, so the free-tier budget holds across turns, not only within one."""
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock, self.items, self._lock = clock, [], threading.Lock()
        self.provider: tuple[int, float, int] | None = None      # (tokens the PROVIDER says remain, when it said so, its per-minute limit): authoritative whenever it is fresh

    def prune(self) -> None:
        cutoff = self.clock() - 60
        self.items = [(t, n) for t, n in self.items if t > cutoff]

    def observe(self, remaining: int, limit: int) -> None:
        """Record the provider's own token accounting (x-ratelimit-remaining-tokens), sent on every response including errors. The local estimate cannot know what a request that failed cost."""
        with self._lock:
            self.provider = (remaining, self.clock(), limit)

    def wait_needed(self, tokens: int, rpm: int, tpm: int) -> float:
        with self._lock:
            self.prune()
            if len(self.items) >= rpm:
                return self.items[0][0] + 60 - self.clock()
            if self.provider is not None and self.clock() - self.provider[1] < 60:
                remaining, at, limit = self.provider
                rate = limit / 60.0                                      # the bucket refills continuously
                available = min(limit, remaining + (self.clock() - at) * rate)
                return 0.0 if tokens <= available else (tokens - available) / rate
            total = sum(n for _, n in self.items)
            if total + tokens > tpm and self.items:
                return self.items[0][0] + 60 - self.clock()
            return 0.0

    def add(self, tokens: int) -> list:
        with self._lock:
            entry = [self.clock(), tokens]
            self.items.append(entry)
            return entry

    def settle(self, entry: list, actual: int) -> None:
        """Replace the pre-flight estimate with what the provider really charged (prompt + completion): the estimate is deliberately cautious and was seen live to be 2-3x too high."""
        with self._lock:
            entry[1] = max(0, actual)


SHARED_WINDOW = _Window()
MAX_BODY_BYTES = 1_000_000


class GroqClient:
    def __init__(self, api_key: str, *, transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 timeout_s: float = DEFAULT_TIMEOUT_S, rpm: int = FREE_RPM, tpm: int = FREE_TPM, window: "_Window | None" = None,
                 base_url: str = BASE, label: str = "Groq", model_guard: Callable[[str], None] | None = None, extra_headers: dict | None = None):
        if not base_url.startswith("https://"):
            raise ValueError("an AI provider is reached over HTTPS only")
        self._key = api_key
        self.label, self.base_url, self.model_guard, self.extra_headers = label, base_url.rstrip("/"), model_guard, dict(extra_headers or {})
        self._http = httpx.Client(base_url=self.base_url, transport=transport, timeout=timeout_s, follow_redirects=False, trust_env=False)       # no proxy / CA settings from the environment
        self._sleep, self._window = sleep, window or _Window(clock)
        self.rpm, self.tpm = rpm, int(tpm * TPM_HEADROOM)
        self.requests = self.input_tokens = self.output_tokens = 0
        self.http_attempts = 0
        self.tier_suspect = False
        self.response_guard: Callable[[dict, str], None] | None = None
        self.timeout_s = timeout_s
        self.deadline: float | None = None                  # absolute monotonic time after which no request may start or wait
        self.before_send: Callable[[], None] | None = None  # called before EVERY HTTP attempt, retries included (the owner's grant is re-checked there)
        self._clock = clock

    def close(self) -> None:
        self._http.close()

    def _scrub(self, text: str) -> str:
        return text.replace(self._key, "<redacted>")[:300]

    def _send(self, method: str, path: str, body: dict | None, tokens: int) -> httpx.Response:
        for _ in range(4):
            wait = self._window.wait_needed(tokens, self.rpm, self.tpm)
            if wait <= 0:
                break
            if wait > MAX_RETRY_WAIT_S or (self.deadline is not None and self._clock() + wait > self.deadline):
                raise GroqRateLimited(int(wait) + 1, "local free-tier window")
            self._sleep(wait)
        else:
            raise GroqRateLimited(None, "local free-tier window")
        self._entry = self._window.add(tokens)
        headers = {**self.extra_headers, "Authorization": f"Bearer {self._key}", "Content-Type": "application/json", "Accept": "application/json", "Accept-Encoding": "identity"}
        for attempt in (0, 1):
            if self.tier_suspect:
                raise ZeroCostBlocked(f"{self.label}'s rate limits are far above the free tier: the account may be on a paid plan, so it is not used")
            self.http_attempts += 1                       # every HTTP attempt counts against a provider's daily allowance, successful or not
            if self.before_send is not None:
                self.before_send()
            remaining = self.timeout_s if self.deadline is None else min(self.timeout_s, self.deadline - self._clock())
            if remaining <= 0:
                raise GroqUnavailable("the assistant took too long")
            try:
                resp = self._fetch(method, path, headers, body, remaining)
                self._observe(resp)
            except httpx.TimeoutException as exc:
                raise GroqUnavailable("the AI provider timed out") from exc
            except httpx.HTTPError as exc:
                raise GroqUnavailable(f"the AI provider could not be reached ({type(exc).__name__})") from exc
            if resp.status_code in (402, 403, 429) and self._billing_marker(resp):
                raise GroqPaymentRequired(f"{self.label} indicated that payment or an upgrade is required; it is switched off (zero-cost policy)")
            if resp.status_code == 429:
                retry = _retry_after(resp)
                if attempt == 0 and retry is not None and retry <= MAX_RETRY_WAIT_S:
                    self._sleep(retry)
                    continue
                raise GroqRateLimited(retry, "provider")
            if resp.status_code >= 500 and attempt == 0:
                self._sleep(1.0)
                continue
            return resp
        raise GroqUnavailable("the AI provider is unavailable")

    def _fetch(self, method: str, path: str, headers: dict, body: dict | None, timeout: float) -> httpx.Response:
        """One HTTP attempt. The body is read RAW (no automatic decoding) with a hard cap on the bytes on the wire and a wall-clock limit; the only encodings handled are none, gzip and deflate,
        each decoded here by a bounded decompressor that must end cleanly (no trailing data, no layered encodings). Anything else is refused. The rebuilt response carries plain bytes and
        headers that describe them (no content-encoding / content-length / transfer-encoding), so nothing is decoded twice."""
        started = self._clock()
        limit = started + timeout * 2 if self.deadline is None else min(started + timeout * 2, self.deadline)
        with self._http.stream(method, path, headers=headers, content=None if body is None else json.dumps(body), timeout=timeout) as r:
            encodings = [e.strip().lower() for e in r.headers.get("content-encoding", "identity").split(",") if e.strip()]
            if len(encodings) > 1 or (encodings and encodings[0] not in ("identity", "gzip", "x-gzip", "deflate")):
                raise GroqUnavailable("the AI provider used an unsupported content encoding")
            declared = r.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
                raise GroqUnavailable("the AI provider returned an unexpectedly large response")
            if r.is_stream_consumed:                         # an in-memory response (test transports hand over a body that is already read and decoded); a network response is always a fresh stream
                if len(r.content) > MAX_BODY_BYTES:
                    raise GroqUnavailable("the AI provider returned an unexpectedly large response")
                data = r.content
                plain = httpx.Headers([(k, v) for k, v in r.headers.raw if k.lower() not in (b"content-encoding", b"content-length", b"transfer-encoding")])
                return httpx.Response(r.status_code, headers=plain, content=data)
            raw_chunks, total = [], 0
            for chunk in r.iter_raw():
                total += len(chunk)
                if total > MAX_BODY_BYTES:
                    raise GroqUnavailable("the AI provider returned an unexpectedly large response")
                if self._clock() > limit:
                    raise GroqUnavailable("the AI provider answered too slowly")
                raw_chunks.append(chunk)
            data = _decode(encodings[0] if encodings else "identity", b"".join(raw_chunks))
            plain = httpx.Headers([(k, v) for k, v in r.headers.raw if k.lower() not in (b"content-encoding", b"content-length", b"transfer-encoding")])
            return httpx.Response(r.status_code, headers=plain, content=data)

    @staticmethod
    def _billing_marker(resp: httpx.Response) -> bool:
        try:
            blob = json.dumps(resp.json()).lower()
        except ValueError:
            blob = ""
        return any(m in blob for m in BILLING_MARKERS)

    def _observe(self, resp: httpx.Response) -> None:
        try:
            rem, lim = int(resp.headers.get("x-ratelimit-remaining-tokens", "")), int(resp.headers.get("x-ratelimit-limit-tokens", ""))
        except ValueError:
            return
        if 0 <= rem <= lim <= 10**7:
            self._window.observe(rem, lim)
            if self.label == "Groq" and lim > GROQ_FREE_TPM_CEILING:
                self.tier_suspect = True                                      # far above the free limits: possibly a paid tier, which this app must not spend on

    def _check(self, resp: httpx.Response) -> dict:
        if resp.status_code == 402:
            raise GroqPaymentRequired(f"{self.label} asked for payment; it is switched off (zero-cost policy)")
        if resp.status_code in (401, 403, 429) and self._billing_marker(resp):
            raise GroqPaymentRequired(f"{self.label} indicated that payment or an upgrade is required; it is switched off (zero-cost policy)")
        if resp.status_code in (401, 403):
            raise GroqAuthError(f"the {self.label} key was rejected")
        if resp.status_code == 400:
            err = _error_body(resp)
            if "failed_generation" in json.dumps(err) or err.get("code") == "tool_use_failed":
                raise GroqBadToolCall("the model produced an invalid tool call")
            raise GroqError(f"the request was rejected: {self._scrub(str(err.get('message', 'bad request')))}")
        if resp.status_code >= 400:
            raise GroqUnavailable(f"the AI provider answered {resp.status_code}")
        if len(resp.content) > MAX_BODY_BYTES:
            raise GroqUnavailable("the AI provider returned an unexpectedly large response")
        try:
            data = resp.json()
        except ValueError as exc:
            raise GroqUnavailable("the AI provider returned an unreadable response") from exc
        if not isinstance(data, dict):
            raise GroqUnavailable("the AI provider returned an unexpected response")
        return data

    def list_models_raw(self) -> list[dict]:
        data = self._check(self._send("GET", "/models", None, 50))
        listing = data.get("data")
        return [m for m in (listing if isinstance(listing, list) else []) if isinstance(m, dict) and isinstance(m.get("id"), str)]

    def list_models(self) -> list[str]:
        return sorted(m["id"] for m in self.list_models_raw())

    def get_json(self, url: str) -> dict:
        """A GET to a catalogue URL on the SAME host as this provider (never anywhere else)."""
        from urllib.parse import urlsplit
        if urlsplit(url).hostname != urlsplit(self.base_url).hostname or not url.startswith("https://"):
            raise ZeroCostBlocked("catalogue requests may only go to the provider's own host")
        return self._check(self._send("GET", url, None, 50))

    def chat(self, messages: list[dict], *, model: str, tools: list[dict] | None = None, temperature: float = 0.2, max_tokens: int = 900, tool_choice: str = "auto") -> ChatResult:
        if self.model_guard is not None:
            self.model_guard(model)                                           # ZERO_COST_POLICY: raises ZeroCostBlocked before anything is sent
        body: dict = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if tools:
            body.update(tools=tools, tool_choice=tool_choice)
        _check_request_body(body)                                              # fixed keys, function tools only: no routing, plugin, server-tool or fallback option can ever be sent
        resp = self._send("POST", "/chat/completions", body, estimate_tokens(body) + min(max_tokens, 600))
        data = self._check(resp)
        try:
            choice = data["choices"][0]
            message = _normalise_message(choice["message"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise GroqUnavailable("the AI provider returned an unexpected response") from exc
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        cost = usage.get("cost")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost > 0:
            self.tier_suspect = True                                              # the provider reported a charge: tripwire, nothing more is sent
            raise ZeroCostBlocked(f"{self.label} reported a non-zero cost for a request; the provider is switched off")
        if self.response_guard is not None:
            self.response_guard(data, model)
        tin, tout = _count(usage.get("prompt_tokens")), _count(usage.get("completion_tokens"))
        self.requests += 1
        self.input_tokens += tin
        self.output_tokens += tout
        if tin or tout:
            self._window.settle(self._entry, tin + tout)
        rate = {k.removeprefix("x-ratelimit-"): v for k, v in resp.headers.items() if k.lower().startswith("x-ratelimit-")}
        finish = choice.get("finish_reason")
        return ChatResult(message, finish if isinstance(finish, str) else None, tin, tout, rate)


def _decode(encoding: str, data: bytes) -> bytes:
    """Decode a gzip / deflate body with a hard output limit; a stream that does not end cleanly, or has anything after its end, is refused."""
    if encoding == "identity":
        return data
    attempts = (31,) if encoding in ("gzip", "x-gzip") else (15, -15)               # deflate is zlib-wrapped in practice, raw deflate in some servers
    for wbits in attempts:
        d = zlib.decompressobj(wbits)
        try:
            out = d.decompress(data, MAX_BODY_BYTES + 1)
        except zlib.error:
            continue
        if len(out) > MAX_BODY_BYTES or d.unconsumed_tail:
            raise GroqUnavailable("the AI provider returned an unexpectedly large response")
        if not d.eof or d.unused_data:
            raise GroqUnavailable("the AI provider returned an unreadable response")
        return out
    raise GroqUnavailable("the AI provider returned an unreadable response")


_ALLOWED_BODY_KEYS = {"model", "messages", "temperature", "max_tokens", "tools", "tool_choice"}
BILLING_MARKERS = ("payment", "billing", "upgrade", "workers paid", "insufficient credit", "credits", "4006", "quota exceeded for free")
GROQ_FREE_TPM_CEILING = 30_000                                                     # Groq's free limits seen here are 8K tokens/minute; a much higher limit means the account is on a paid tier


def _check_request_body(body: dict) -> None:
    extra = set(body) - _ALLOWED_BODY_KEYS
    if extra:
        raise ZeroCostBlocked(f"request options that could route to a priced model or add a billable feature are not allowed: {sorted(extra)}")
    for t in body.get("tools", []) or []:
        if not isinstance(t, dict) or t.get("type") != "function":
            raise ZeroCostBlocked("only plain function tools may be offered (provider-side tools can be billed)")
    if body.get("tool_choice", "auto") not in ("auto", "none"):
        raise ZeroCostBlocked("tool_choice must be auto or none")


def _count(v) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 10**9 else 0


def _normalise_message(m) -> dict:
    """Only the shapes the loop relies on get through: content is text or None; tool calls are dicts with a string id and a function object (anything else is dropped)."""
    if not isinstance(m, dict):
        raise ValueError("message is not an object")
    content = m.get("content")
    calls = []
    for c in (m.get("tool_calls") if isinstance(m.get("tool_calls"), list) else []):
        fn = c.get("function") if isinstance(c, dict) else None
        if isinstance(c, dict) and isinstance(c.get("id"), str) and isinstance(fn, dict):
            calls.append({"id": c["id"], "type": "function", "function": {"name": fn.get("name") if isinstance(fn.get("name"), str) else None,
                                                                          "arguments": fn.get("arguments") if isinstance(fn.get("arguments"), str) else "{}"}})
    return {"role": "assistant", "content": content if isinstance(content, str) else None, **({"tool_calls": calls} if calls else {})}


def _retry_after(resp: httpx.Response) -> int | None:
    try:
        v = float(resp.headers.get("retry-after", ""))
    except ValueError:
        return None
    return max(0, min(86_400, int(v))) if math.isfinite(v) else None


def _error_body(resp: httpx.Response) -> dict:
    try:
        body = resp.json()
        err = body.get("error") if isinstance(body, dict) else None
        return err if isinstance(err, dict) else {}
    except ValueError:
        return {}
