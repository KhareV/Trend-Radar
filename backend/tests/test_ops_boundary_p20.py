"""Actual-main P20 security and optional-startup regressions, disposable only."""
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient
from tests.p19_fixtures import no_network  # noqa: F401
from tests.p20_world import make_world
from app.ops.config import fixture_headers


@pytest.fixture
def world(tmp_path, monkeypatch):
    return make_world(tmp_path, monkeypatch)


@pytest.mark.parametrize("method,path", [
    ("POST", "/api/scan"), ("POST", "/api/v2/monitor/evaluate"),
    ("POST", "/api/v2/research/experiments"), ("POST", "/api/v2/event-studies/studies"),
    ("POST", "/api/v2/candidates/studies"), ("POST", "/api/v2/assistant/plan"),
    ("DELETE", "/api/v2/assistant/sessions/forged"), ("GET", "/api/v2/ops/health")])
def test_no_fixture_flag_or_environment_token_is_production_auth(world, monkeypatch, method, path):
    for flag in ("TR_MONITOR_FIXTURE_MODE", "TR_LAB_FIXTURE_MODE", "TR_EVENT_STUDIES_FIXTURE_MODE", "TR_CANDIDATE_MODELS_FIXTURE_MODE", "TR_LEGACY_SCAN_ENABLED"):
        monkeypatch.setenv(flag, "1")
    monkeypatch.setenv("TR_OPS_AUTH_MODE", "PRODUCTION")
    # Even the correct fixture capability cannot become a production principal.
    r = world.client.request(method, path, json={"question":"DROP TABLE secret", "workspace":"another"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "PRODUCTION_AUTH_UNAVAILABLE"
    assert "DROP TABLE" not in r.text
    assert world.client.get("/health").status_code == 200


@pytest.mark.parametrize("headers,code", [
    ({"X-TR-Ops-Fixture":"forged"}, "FIXTURE_CAPABILITY_REQUIRED"),
    ({"Host":"evil.example"}, "HOST_DENIED"),
    ({"Origin":"https://evil.example"}, "ORIGIN_DENIED"),
    ({"Origin":"null"}, "ORIGIN_DENIED"),
    ({"Sec-Fetch-Site":"cross-site"}, "CSRF_DENIED"),
    ({"X-Forwarded-Host":"public.example"}, "UNTRUSTED_PROXY"),
    ({"Forwarded":"for=127.0.0.1;host=localhost"}, "UNTRUSTED_PROXY")])
def test_actual_api_host_origin_csrf_and_forged_capability_denied(world, headers, code):
    r = world.client.get("/api/v2/ops/health", headers=headers)
    assert r.status_code == 403 and r.json()["detail"]["code"] == code


def test_public_peer_cannot_use_local_fixture_capability(world):
    client = TestClient(world.app, client=("198.51.100.5", 1234), headers={**fixture_headers(world.cfg), "host":"127.0.0.1:8000"})
    r = client.get("/api/v2/ops/health")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "PUBLIC_ACCESS_BLOCKED"


def test_rate_limit_cannot_be_bypassed_by_forwarded_identity(world, monkeypatch):
    monkeypatch.setenv("TR_OPS_REQUESTS_PER_MINUTE", "2")
    assert world.client.get("/api/v2/ops/health").status_code == 200
    assert world.client.get("/api/v2/ops/health").status_code == 200
    r = world.client.get("/api/v2/ops/health", headers={"X-Forwarded-For":"203.0.113.42", "X-Real-IP":"203.0.113.99"})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "RATE_LIMITED"


def test_concurrent_actual_health_requests_respect_global_worker_limit(world, monkeypatch):
    from app.ops import service, security
    n = security.MAX_IN_FLIGHT
    original = service.health
    ready = threading.Barrier(n + 1)
    release = threading.Event()
    def held(*args, **kwargs):
        ready.wait(timeout=30)
        assert release.wait(30)
        return original(*args, **kwargs)
    monkeypatch.setattr(service, "health", held)
    monkeypatch.setenv("TR_OPS_REQUESTS_PER_MINUTE", "10000")
    with ThreadPoolExecutor(max_workers=n) as pool:
        futures = [pool.submit(world.client.get, "/api/v2/ops/health") for _ in range(n)]
        try:
            ready.wait(timeout=30)
            r = world.client.get("/api/v2/ops/health")
            assert r.status_code == 429 and r.json()["detail"]["code"] == "CONCURRENCY_LIMITED"
        finally:
            release.set()
        assert [f.result(timeout=30).status_code for f in futures] == [200]*n


def test_the_in_flight_limit_is_the_reviewed_value_and_stays_bounded():
    """R-P21-01: raised from 4 to 16 on evidence; raising it further (or lowering it back) is a decision, not a drive-by edit."""
    from app.ops import security
    assert security.MAX_IN_FLIGHT == 16


def test_the_products_own_page_bursts_are_admitted_together(world, monkeypatch):
    """R-P21-01: /sources and /compare issue 4 parallel reads (8 under Strict Mode in development) on first load. All of them must be in flight at once, not refused."""
    from app.ops import service
    original = service.health
    lock, inside, release = threading.Lock(), [0], threading.Event()
    def held(*args, **kwargs):
        with lock:
            inside[0] += 1
        assert release.wait(30)
        return original(*args, **kwargs)
    monkeypatch.setattr(service, "health", held)
    monkeypatch.setenv("TR_OPS_REQUESTS_PER_MINUTE", "10000")
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(world.client.get, "/api/v2/ops/health") for _ in range(8)]
        try:
            deadline = time.monotonic() + 20
            while inside[0] < 8 and time.monotonic() < deadline:
                time.sleep(0.02)
            reached = inside[0]
        finally:
            release.set()
        statuses = [f.result(timeout=30).status_code for f in futures]
    assert reached == 8, f"only {reached} of 8 page-shaped requests were admitted together"
    assert statuses == [200] * 8


def test_actual_request_stream_size_is_enforced_before_parser(world):
    r = world.client.post("/api/v2/screening/evaluate", content=b"x"*262145,
                          headers={"Content-Type":"application/json", "Content-Length":"1"})
    assert r.status_code == 413 and r.json()["detail"]["code"] == "BODY_TOO_LARGE"


def test_errors_and_http_logs_never_echo_paths_secrets_or_private_query(world, caplog):
    sentinel = "private_fixture_marker_DO_NOT_ECHO"
    with caplog.at_level(logging.INFO):
        r = world.client.get("/api/stock/"+sentinel)
        invalid = world.client.get("/api/leaderboard", params={"limit":sentinel})
    assert r.status_code == 404 and invalid.status_code == 422
    assert sentinel not in r.text and sentinel not in invalid.text and sentinel not in caplog.text
    assert world.cfg.capability not in caplog.text


def test_health_view_does_not_expose_capability_filesystem_or_private_source(world):
    response = world.client.get("/api/v2/ops/health")
    assert response.status_code == 200
    body = response.json()
    assert body["production_authorization"] == "BLOCKED" and body["infrastructure_not_predictive_validation"]
    assert len(body["components"]) == 11
    assert world.cfg.capability not in response.text and str(world.cfg.root) not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_legacy_chart_is_cache_only_and_real_scan_never_activated(world, monkeypatch):
    import sys
    from types import ModuleType
    fetcher = ModuleType("app.data.fetcher")
    attempts = []
    fetcher.get_price_df = lambda *a, **k: attempts.append(True)
    monkeypatch.setitem(sys.modules, "app.data.fetcher", fetcher)
    r = world.client.get("/api/stock/ABSENT/chart")
    assert r.status_code == 404 and attempts == []
    monkeypatch.setenv("TR_LEGACY_SCAN_ENABLED", "1")
    monkeypatch.setenv("TR_LEGACY_SCAN_OPERATOR_TOKEN", "fixture-operator-only")
    r = world.client.post("/api/scan", headers={"X-Scan-Operator-Token":"fixture-operator-only", "Idempotency-Key":"fixture-idempotency-12345"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "PRODUCTION_SCAN_BLOCKED"
    assert attempts == []


def test_bad_optional_scheduler_settings_are_visible_not_core_crash(world, monkeypatch):
    monkeypatch.setenv("SCHEDULER_HOUR_UTC", "private-invalid-value")
    body = world.client.get("/api/v2/ops/health").json()
    cfg = next(c for c in body["components"] if c["component"] == "configuration")
    assert cfg["status"] == "BLOCKED" and "private-invalid-value" not in json.dumps(body)


def test_optional_research_ai_import_failures_and_broken_config_do_not_break_core(tmp_path):
    script = '''import importlib
original=importlib.import_module
blocked={'app.api.replay_routes','app.api.lab_routes','app.api.event_study_routes','app.api.candidate_routes','app.api.assistant_routes'}
def controlled(name,*a,**k):
 if name in blocked:raise ImportError('fixture unavailable')
 return original(name,*a,**k)
importlib.import_module=controlled
from app.main import app,OPTIONAL_COMPONENTS
from fastapi.testclient import TestClient
assert TestClient(app).get('/health').status_code==200
assert all(v=='UNAVAILABLE' for v in OPTIONAL_COMPONENTS.values())
from app.quant.methods import verify_legacy_source
verify_legacy_source()
print('CORE_STARTUP_PASS_OPTIONALS_UNAVAILABLE')
'''
    result = subprocess.run([sys.executable,"-c",script], cwd=Path(__file__).resolve().parents[1], env={**os.environ,"PYTHONPATH":str(Path(__file__).resolve().parents[1]),"SQLITE_DB_PATH":str(tmp_path/"legacy.sqlite"),"SCHEDULER_HOUR_UTC":"bad","AUTO_SCAN_ON_STARTUP":"false","DISABLE_SCHEDULER":"1"}, capture_output=True,text=True,timeout=30)
    assert result.returncode == 0, result.stderr[-2000:]
    assert "CORE_STARTUP_PASS_OPTIONALS_UNAVAILABLE" in result.stdout
