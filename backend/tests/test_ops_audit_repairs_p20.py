"""Independent-review reproductions on actual application/boundary code."""
import asyncio
import importlib
import logging
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from tests.p19_fixtures import no_network  # noqa: F401
from tests.p20_world import make_world


@pytest.fixture
def world(tmp_path, monkeypatch):
    return make_world(tmp_path / "workspace", monkeypatch)


def scope(path, headers=(), peer="198.51.100.2", method="GET"):
    return {"type":"http", "asgi":{"version":"3.0"}, "http_version":"1.1", "method":method,
            "scheme":"http", "path":path, "raw_path":path.encode(), "query_string":b"", "root_path":"",
            "headers":list(headers), "client":(peer,1234), "server":("testserver",80)}


def test_public_metadata_stalled_bodies_cannot_starve_private_requests(world):
    async def run():
        blocked = asyncio.Event()
        reads = []
        async def receive():
            reads.append(True)
            await blocked.wait()
            return {"type":"http.request", "body":b""}
        async def request():
            messages = []
            async def send(message): messages.append(message)
            await world.app(scope("/api/v2/quant/methodologies", [(b"host",b"evil.example")]),receive,send)
            return messages
        tasks = [asyncio.create_task(request()) for _ in range(4)]
        try:
            await asyncio.wait_for(asyncio.gather(*tasks), 2)
            assert reads == []
            assert (await asyncio.to_thread(world.client.get,"/api/v2/ops/health")).status_code == 200
        finally:
            blocked.set()
            for task in tasks: task.cancel()
    asyncio.run(run())


def test_authenticated_body_deadline_releases_admission(world, monkeypatch):
    from app.ops import security
    monkeypatch.setattr(security,"BODY_DEADLINE_SECONDS",0.02)
    async def run():
        async def receive(): await asyncio.Event().wait()
        messages = []
        async def send(message): messages.append(message)
        headers=[(b"host",b"testserver"),(b"x-tr-ops-fixture",world.cfg.capability.encode())]
        await world.app(scope("/api/v2/ops/jobs/verify",headers,"testclient","POST"),receive,send)
        assert messages[0]["status"] == 408
    asyncio.run(run())
    assert world.client.get("/api/v2/ops/health").status_code == 200


@pytest.mark.parametrize("module", ["monitoring_routes", "replay_routes", "lab_routes"])
def test_api_guard_logs_class_only_never_private_exception(module, caplog):
    route = importlib.import_module("app.api."+module)
    sentinel = "private_research_token_DO_NOT_LOG"
    def failed(): raise RuntimeError(sentinel)
    with caplog.at_level(logging.ERROR), pytest.raises(Exception) as error:
        route.guard(failed)
    assert error.value.status_code == 503
    assert sentinel not in caplog.text and sentinel not in str(error.value.detail)
    assert "RuntimeError" in caplog.text


def test_missing_legacy_path_and_preexisting_outside_engine_are_blocked(world, tmp_path, monkeypatch):
    from app import database
    monkeypatch.delenv("SQLITE_DB_PATH")
    assert world.client.get("/api/leaderboard").status_code == 503
    outside = tmp_path / "outside.sqlite"
    engine = create_engine("sqlite:///"+str(outside))
    monkeypatch.setattr(database,"_engine",engine)
    monkeypatch.setenv("SQLITE_DB_PATH",str(world.cfg.root / "legacy.sqlite"))
    result = world.client.get("/api/leaderboard")
    assert result.status_code == 503 and not outside.exists()
    engine.dispose()
