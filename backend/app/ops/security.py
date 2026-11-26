"""P20_V1 ASGI request boundary. Public identity/mutations remain fail closed.

A private temporary-fixture capability permits synthetic local workflows only.
It is never interpreted as a production account or tenant principal.
"""
from collections import OrderedDict
from contextlib import nullcontext
import asyncio
import hmac
import ipaddress
import json
import logging
import os
import re
import threading
import time
from urllib.parse import unquote, urlsplit

from app.ops.config import OpsError, ai_switch_on, configured_fixture, PATH_KEYS
from app.ops.fence import shared_workspace
from app.ops.telemetry import METRICS

MAX_BODY = 262144
MAX_QUERY = 4096
# Global bound on simultaneously served local-fixture requests. The product's own pages issue up to 4 parallel reads in a production build
# and 8 under React Strict Mode in development (/sources, /compare), so 4 refused its own first load (R-P21-01). 16 admits two such pages and
# still bounds worker use well below the default 40-thread pool.
MAX_IN_FLIGHT = 16
MAX_PEERS = 256
BODY_DEADLINE_SECONDS = 10.0
MAX_CHUNKS = 1024
_LOG = logging.getLogger(__name__)
_OPTIONAL = (("/api/v2/assistant", "AI_ENABLED"), ("/api/v2/candidates", "TR_CANDIDATE_MODELS_FIXTURE_MODE"),
             ("/api/v2/event-studies", "TR_EVENT_STUDIES_FIXTURE_MODE"), ("/api/v2/research", "TR_LAB_FIXTURE_MODE"),
             ("/api/v2/replay", "TR_REPLAY_FIXTURE_MODE"), ("/api/v2/monitor", "TR_MONITOR_FIXTURE_MODE"),
             ("/api/v2/context", "TR_CONTEXT_FIXTURE_MODE"), ("/api/v2/finance", "TR_CONTEXT_FIXTURE_MODE"))


def _loopback_host(value):
    value = value.strip("[]").lower()
    if value == "localhost":
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def _local_authority(value, *, testclient=False):
    if testclient and value == "testserver":
        return True
    try:
        parsed = urlsplit("http://" + value)
        return bool(parsed.hostname and not parsed.username and not parsed.password and not parsed.path and
                    not parsed.query and not parsed.fragment and _loopback_host(parsed.hostname) and
                    (parsed.port is None or 1 <= parsed.port <= 65535))
    except ValueError:
        return False


def _path(path):
    value = path
    for _ in range(8):
        try:
            decoded = unquote(value, errors="strict")
        except UnicodeDecodeError as exc:
            raise OpsError("AMBIGUOUS_PATH", 400) from exc
        if decoded == value:
            break
        value = decoded
    else:
        raise OpsError("AMBIGUOUS_PATH", 400)
    if any(x in value for x in ("\\", "\x00", "//")) or any(p in (".", "..") for p in value.split("/")):
        raise OpsError("AMBIGUOUS_PATH", 400)
    return value.casefold()


def _feature_disabled(path):
    for prefix, flag in _OPTIONAL:
        if path == prefix or path.startswith(prefix + "/"):
            if flag == "AI_ENABLED":
                off = not ai_switch_on() or os.getenv("TR_ASSISTANT_FIXTURE_MODE") != "1"
                if off:
                    # Defense in depth: if the application's own policy would serve
                    # the assistant, the full boundary must apply. A disabled
                    # pass-through is only safe when both parsers agree it is off.
                    try:
                        from app.ai import policy
                        if policy.feature_enabled():
                            off = False
                    except Exception:
                        pass
                return off
            return os.getenv(flag) != "1"
    if path.startswith("/api/v2/serving/") or path.startswith("/api/v2/stocks/") or path == "/api/v2/compare":
        return os.getenv("TR_SERVING_FIXTURE_MODE") != "1"
    if path == "/api/v2/scans/status":
        return os.getenv("TR_SCAN_FIXTURE_MODE") != "1"
    return False


def _category(path):
    if path.startswith("/api/v2/ops"):
        return "ops"
    if path.startswith("/api/v2/assistant"):
        return "assistant"
    if path.startswith("/api/v2/monitor"):
        return "monitor"
    if path.startswith(("/api/v2/research", "/api/v2/replay", "/api/v2/event-studies", "/api/v2/candidates")):
        return "research"
    if path.startswith(("/api/v2/context", "/api/v2/finance", "/api/v2/issuers", "/api/v2/relationships")):
        return "context"
    if path.startswith(("/api/v2/serving", "/api/v2/stocks", "/api/v2/compare", "/api/v2/screening")):
        return "serving"
    return "core"


def _store_keys(path):
    # Optional stores cannot prevent core startup/reads. Validate every store
    # that this route can actually reach, including a copilot's optional tools.
    optional = {"TR_ARCHIVE_DB_PATH", "TR_ARCHIVE_ROOT", "TR_LAB_DB_PATH", "TR_CANDIDATE_OPS_DB_PATH", "TR_ASSISTANT_DB_PATH"}
    keys = {"SQLITE_DB_PATH"}
    serving = {"TR_SERVING_DB_PATH", "TR_SERVING_PRIVATE_ROOT"}
    context = {"TR_CONTEXT_DB_PATH", "TR_CONTEXT_BLOB_ROOT"}
    if path.startswith("/api/v2/ops"):
        return ()  # Health checks each component independently and read-only.
    if path.startswith("/api/v2/assistant"):
        return PATH_KEYS
    if path.startswith(("/api/v2/serving", "/api/v2/stocks", "/api/v2/compare", "/api/v2/screening", "/api/v2/market")):
        keys.update(serving)
    if path.startswith(("/api/v2/context", "/api/v2/finance", "/api/v2/issuers", "/api/v2/relationships")):
        keys.update(context)
    if path.startswith(("/api/v2/issuers", "/api/v2/relationships")):
        keys.update(serving)
    if path.startswith("/api/v2/monitor"):
        keys.update(serving | context | {"TR_MONITOR_DB_PATH"})
    if path.startswith("/api/v2/scans"):
        keys.update(serving | {"TR_SCAN_PRIVATE_ROOT"})
    if path.startswith("/api/v2/replay"):
        keys.update(("TR_ARCHIVE_DB_PATH", "TR_ARCHIVE_ROOT"))
    if path.startswith(("/api/v2/research", "/api/v2/event-studies", "/api/v2/candidates")):
        keys.update({"TR_LAB_DB_PATH", "TR_ARCHIVE_DB_PATH", "TR_ARCHIVE_ROOT"})
    if path.startswith("/api/v2/candidates"):
        keys.add("TR_CANDIDATE_OPS_DB_PATH")
    return tuple(keys)


class Admission:
    def __init__(self):
        self.lock = threading.Lock()
        self.peers = OrderedDict()
        self.in_flight = 0

    def enter(self, peer, limit):
        now = time.monotonic()
        with self.lock:
            for key in list(self.peers):
                if now - self.peers[key][0] >= 60:
                    del self.peers[key]
            if peer not in self.peers and len(self.peers) >= MAX_PEERS:
                raise OpsError("RATE_LIMITED", 429)
            start, count = self.peers.get(peer, (now, 0))
            if count >= limit:
                raise OpsError("RATE_LIMITED", 429)
            self.peers[peer] = (start, count + 1)
            if self.in_flight >= MAX_IN_FLIGHT:
                raise OpsError("CONCURRENCY_LIMITED", 429)
            self.in_flight += 1

    def leave(self):
        with self.lock:
            self.in_flight -= 1


class OpsBoundary:
    def __init__(self, app):
        self.app = app
        self.admission = Admission()
        self.public_admission = Admission()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        raw_path = scope.get("path", "")
        if not raw_path.casefold().startswith(("/api", "/%")):
            return await self.app(scope, receive, send)
        started, entered, status = time.monotonic(), False, 500
        category = "other"
        response_started = False
        admission = self.admission
        async def emit(message):
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                status, response_started = message["status"], True
                message = {**message, "headers": [(k,v) for k,v in message.get("headers", []) if k.lower() != b"cache-control"] + [(b"cache-control", b"no-store")]}
            if message["type"] == "http.response.body" and status >= 400 and len(message.get("body", b"")) <= 4096:
                try:
                    code = json.loads(message.get("body", b""))["detail"].get("code", "")
                    if code in ("RIGHTS_BLOCKED", "REVOKED", "REVOKED_DURING_GENERATION"):
                        METRICS.event("rights_denied")
                    if code in ("REVOKED", "REVOKED_DURING_GENERATION"):
                        METRICS.event("revocation")
                except (ValueError, TypeError, KeyError, AttributeError):
                    pass
            await send(message)
        async def refusal(code, code_status):
            version = "P19_V1" if category == "assistant" and code in ("BAD_CONTENT_LENGTH", "BODY_TOO_LARGE", "CONTENT_LENGTH_MISMATCH") else "P20_V1"
            body = json.dumps({"detail": {"schema_version": version, "code": code}}, separators=(",", ":")).encode()
            await emit({"type": "http.response.start", "status": code_status, "headers": [(b"content-type", b"application/json"), (b"cache-control", b"no-store"), (b"content-length", str(len(body)).encode())]})
            await emit({"type": "http.response.body", "body": body})
        try:
            path = _path(raw_path)
            category = _category(path)
            headers = {}
            for k, v in scope.get("headers", []):
                key = k.decode("latin1").lower()
                if key in headers and key in ("host", "origin", "content-length", "x-tr-ops-fixture"):
                    raise OpsError("DUPLICATE_SECURITY_HEADER", 400)
                headers[key] = v.decode("latin1")
            if len(scope.get("query_string", b"")) > MAX_QUERY or len(raw_path) > 4096:
                raise OpsError("REQUEST_TOO_LARGE", 413)
            method = scope.get("method", "GET").upper()
            private = path.startswith("/api/v2/") and path != "/api/v2/quant/methodologies"
            mutation = method not in ("GET", "HEAD", "OPTIONS")
            disabled = _feature_disabled(path) or (path == "/api/scan" and os.getenv("TR_LEGACY_SCAN_ENABLED") != "1")
            if disabled:
                # Accepted feature gates refuse before reading/parsing any body.
                await self.app(scope, receive, emit)
                return
            protected = path != "/api/v2/quant/methodologies"
            cfg = None
            if protected:
                cfg = configured_fixture(path_keys=_store_keys(path))
                peer = (scope.get("client") or ("", 0))[0]
                testing = os.getenv("TR_OPS_ALLOW_TESTCLIENT") == "1" and peer in ("testclient", "testserver")
                if not (testing or _loopback_host(peer)):
                    raise OpsError("PUBLIC_ACCESS_BLOCKED", 403)
                if not _local_authority(headers.get("host", ""), testclient=testing):
                    raise OpsError("HOST_DENIED", 403)
                # Forwarded identity/host is never authority. Refuse public proxy destinations.
                for name in ("x-forwarded-host", "forwarded"):
                    if name in headers and (name == "forwarded" or not _local_authority(headers[name], testclient=testing)):
                        raise OpsError("UNTRUSTED_PROXY", 403)
                if not hmac.compare_digest(headers.get("x-tr-ops-fixture", ""), cfg.capability):
                    raise OpsError("FIXTURE_CAPABILITY_REQUIRED", 403)
                origin = headers.get("origin")
                if origin:
                    try:
                        parsed = urlsplit(origin)
                        valid = parsed.scheme == "http" and not parsed.username and not parsed.password and parsed.path in ("", "/") and not parsed.query and not parsed.fragment and _local_authority(parsed.netloc, testclient=testing)
                    except ValueError:
                        valid = False
                    if not valid:
                        raise OpsError("ORIGIN_DENIED", 403)
                if headers.get("sec-fetch-site") == "cross-site":
                    raise OpsError("CSRF_DENIED", 403)
            limit = 60
            if cfg:
                raw = os.getenv("TR_OPS_REQUESTS_PER_MINUTE", "600")
                if not re.fullmatch(r"[0-9]{1,5}", raw) or not 1 <= int(raw) <= 10000:
                    raise OpsError("INVALID_OPERATIONAL_CONFIG")
                limit = int(raw)
            peer_key = ((scope.get("client") or ("unknown", 0))[0], cfg.fixture_id if cfg else "public")
            admission = self.admission if cfg else self.public_admission
            admission.enter(peer_key, limit)
            entered = True
            if not protected:
                if method not in ("GET", "HEAD", "OPTIONS"):
                    raise OpsError("METHOD_DENIED", 405)
                # Public static metadata has no request body. Never wait for a
                # caller-controlled stream or consume private worker admission.
                await self.app(scope, receive, emit)
                return
            raw_length = headers.get("content-length")
            if raw_length is not None and (not re.fullmatch(r"[0-9]{1,9}", raw_length) or int(raw_length) > MAX_BODY):
                raise OpsError("BODY_TOO_LARGE" if re.fullmatch(r"[0-9]{1,9}", raw_length or "") else "BAD_CONTENT_LENGTH", 413 if re.fullmatch(r"[0-9]{1,9}", raw_length or "") else 400)
            # Actual streaming length is bounded before FastAPI's JSON parser runs.
            body_limit = 16384 if category == "assistant" else MAX_BODY
            chunks, size = [], 0
            deadline = time.monotonic() + BODY_DEADLINE_SECONDS
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise OpsError("BODY_TIMEOUT", 408)
                try:
                    part = await asyncio.wait_for(receive(), remaining)
                except asyncio.TimeoutError:
                    raise OpsError("BODY_TIMEOUT", 408) from None
                if part["type"] == "http.disconnect":
                    return
                size += len(part.get("body", b""))
                if size > body_limit:
                    raise OpsError("BODY_TOO_LARGE", 413)
                chunks.append(part)
                if len(chunks) > MAX_CHUNKS:
                    raise OpsError("BODY_CHUNK_LIMIT", 413)
                if not part.get("more_body", False):
                    break
            if raw_length is not None and int(raw_length) != size:
                raise OpsError("CONTENT_LENGTH_MISMATCH", 400)
            iterator = iter(chunks)
            async def replay():
                try:
                    return next(iterator)
                except StopIteration:
                    return await receive()
            # Health stays readable during maintenance; every ops write is fenced.
            fence = shared_workspace(cfg) if cfg and (category != "ops" or mutation) else nullcontext()
            with fence:
                await self.app(scope, replay, emit)
        except OpsError as exc:
            if not response_started:
                await refusal(exc.code, exc.status)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _LOG.error("operational request failed class=%s", type(exc).__name__)
            if not response_started:
                await refusal("OPERATION_UNAVAILABLE", 503)
        finally:
            if entered:
                admission.leave()
            METRICS.record(category, status, (time.monotonic() - started) * 1000)
