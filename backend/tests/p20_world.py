"""Accepted P01–P14 synthetic composition on the ACTUAL P20 application."""
from pathlib import Path
from types import SimpleNamespace
import os

from tests import p19_world as W
from tests.ops_fixture import ops_client, activate_fixture
from app.serving.snapshot import build_snapshot


def make_world(root, monkeypatch, *, population=None):
    root = Path(root)
    # The reused builder sets process environment directly. Register even
    # initially absent keys before building so pytest restores them afterwards.
    for key in (*W.ASSISTANT_ENV, *W.FIXTURE_ENV):
        monkeypatch.setenv(key, os.environ.get(key, ""))
    world = W.make_world(root, monkeypatch)
    if population is not None:
        from tests.test_serving_p05 import publish
        publish(world.env.gens, population, "p20-performance-population")
    snapshot = root / "snapshot"
    build_snapshot(world.env.gens, snapshot)
    monkeypatch.setenv("TR_OPS_SNAPSHOT_ROOT", str(snapshot))
    from app.main import app
    assert "/api/v2/ops/health" in app.openapi()["paths"], "Use actual primary route, never a fallback mount"
    cfg = activate_fixture(root, monkeypatch)
    client = ops_client(app, root, monkeypatch)
    return SimpleNamespace(client=client, cfg=cfg, world=world, generations=world.env.gens, snapshot=snapshot, app=app)


def build_live(root, *, population=None):
    root = Path(root)
    env = W.build_context(root)
    W.finance.registry_provider = lambda: env.ctx.base.registry
    W.context_service.registry_provider = lambda: env.ctx.base.registry
    W.seed(env)
    W.configure_assistant(root)
    if population is not None:
        from tests.test_serving_p05 import publish
        publish(env.gens, population, "p20-performance-population")
    snapshot = root / "snapshot"
    build_snapshot(env.gens, snapshot)
    os.environ["TR_OPS_SNAPSHOT_ROOT"] = str(snapshot)
    activate_fixture(root)
    from app.main import app
    assert "/api/v2/ops/health" in app.openapi()["paths"]
    return app
