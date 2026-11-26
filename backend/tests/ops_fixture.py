"""Explicit operator setup for disposable actual-main tests, never an auth bypass.

Positive fixture clients carry the same capability checked by production code.
P20 unauthorized/security tests deliberately use the base TestClient instead.
"""
from pathlib import Path
import os
from fastapi.testclient import TestClient
from app.ops.config import initialize_fixture, fixture_headers


def activate_fixture(root, mp=None):
    root = Path(root).resolve()
    cfg = initialize_fixture(root)
    from app import database
    cached = database._engine
    if cached is not None:
        actual = cached.url.database
        if actual and Path(actual).resolve().is_relative_to(root):
            if mp is None: os.environ["SQLITE_DB_PATH"] = str(Path(actual).resolve())
            else: mp.setenv("SQLITE_DB_PATH", str(Path(actual).resolve()))
        elif mp is None:
            database._engine = None
        else:
            mp.setattr(database, "_engine", None)
    values = {"TR_OPS_ROOT": str(root), "TR_OPS_AUTH_MODE": "DISPOSABLE_FIXTURE", "TR_OPS_FIXTURE_MODE": "1",
              "TR_OPS_FIXTURE_CAPABILITY": cfg.capability, "TR_OPS_ALLOW_TESTCLIENT": "1", "TR_OPS_REQUESTS_PER_MINUTE": "10000"}
    for key, value in values.items():
        if mp is None:
            os.environ[key] = value
        else:
            mp.setenv(key, value)
    # The legacy engine is separate; tests that explicitly bind an engine retain it.
    path = os.getenv("SQLITE_DB_PATH", "")
    if not path or not Path(path).is_absolute() or not Path(path).resolve().is_relative_to(root):
        if mp is None:
            os.environ["SQLITE_DB_PATH"] = str(root / "legacy.sqlite")
        else:
            mp.setenv("SQLITE_DB_PATH", str(root / "legacy.sqlite"))
    return cfg


def ops_client(app, root, mp=None, **kwargs):
    cfg = activate_fixture(root, mp)
    headers = {**fixture_headers(cfg), **kwargs.pop("headers", {})}
    return TestClient(app, headers=headers, **kwargs)
