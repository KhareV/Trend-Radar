"""P15 replay API: default-deny before parsing, no-store, typed errors, read-only, bounded, and wired to the same engine the unit tests prove."""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.research import replay as engine
from app.research.archive_cli import main as cli_main
from tests.p15_world import D, DAYS, lid, standard_world, t_main
from tests.test_archive_p15 import licensed_registry
from tests.test_replay_p15 import U, publish_generation, B, after_close


@pytest.fixture
def api(tmp_path, monkeypatch):
    w = standard_world(tmp_path)
    monkeypatch.setenv("TR_REPLAY_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_ARCHIVE_DB_PATH", str(tmp_path / "archive.sqlite"))
    monkeypatch.setenv("TR_ARCHIVE_ROOT", str(w.root))
    monkeypatch.setattr("app.research.archive.utc_now", lambda: w.clock.now)
    # the API opens its own store; give it the world's clock so 'now' is after the fixture's data
    import app.research.archive as archive_module
    original = archive_module.ArchiveStore.__init__
    def patched(self, engine_, root, clock=None, fault=None):
        original(self, engine_, root, clock or (lambda: w.clock.now), fault)
    monkeypatch.setattr(archive_module.ArchiveStore, "__init__", patched)
    client = ops_client(app, tmp_path, monkeypatch)
    client.world = w
    return client


def body(**kw):
    return {"as_of_utc": t_main().isoformat().replace("+00:00", "Z"), "universe_id": U, **kw}


def test_every_route_is_default_denied_before_the_body_is_parsed(tmp_path, monkeypatch):
    monkeypatch.delenv("TR_REPLAY_FIXTURE_MODE", raising=False)
    client = ops_client(app, tmp_path, monkeypatch)
    for method, url in (("GET", "/api/v2/replay/capabilities"), ("GET", "/api/v2/replay/datasets"), ("GET", "/api/v2/replay/datasets/ds_000000000000000000000000/verify"),
                        ("POST", "/api/v2/replay/universe"), ("POST", "/api/v2/replay/replay")):
        r = client.request(method, url, content=b"{not json" if method == "POST" else None, headers={"content-type": "application/json"})
        assert r.status_code == 403 and r.json()["detail"] == {"schema_version": "P15_V1", "code": "REPLAY_DISABLED"} and r.headers["cache-control"] == "no-store", url


def test_capabilities_state_the_synthetic_scope_and_refuse_every_empirical_claim(api):
    r = api.get("/api/v2/replay/capabilities")
    data = r.json()
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert data["mode"] == "FIXTURE_SYNTHETIC_ONLY" and data["empirical_use"] == "BLOCKED_NO_LICENSED_HISTORICAL_SOURCE" and data["state"] == "ACTIVE"
    assert data["claims"] == {"survivorship_bias_free": False, "empirically_validated": False, "forecasting_validated": False}
    assert {d["kind"] for d in data["datasets"]} >= {"SESSIONS", "PRICE_BARS", "UNIVERSE_MEMBERSHIP", "SECURITY_MASTER", "BENCHMARK_BARS"}
    assert any("survivorship" in x.lower() for x in data["limitations"])


def test_datasets_verify_and_unknown_ids(api):
    listing = api.get("/api/v2/replay/datasets").json()["datasets"]
    assert listing and all(len(d["content_hash"]) == 64 for d in listing)
    ok = api.get(f"/api/v2/replay/datasets/{listing[0]['dataset_id']}/verify").json()
    assert ok["ok"] is True and ok["problems"] == []
    assert api.get("/api/v2/replay/datasets/ds_000000000000000000000000/verify").status_code == 404
    assert api.get("/api/v2/replay/datasets/not-an-id/verify").status_code == 422
    early = api.get("/api/v2/replay/datasets", params={"archive_as_of": "2020-01-01T00:00:00Z"}).json()
    assert early["datasets"] == []


def test_universe_and_replay_return_the_engine_results(api):
    uni = api.post("/api/v2/replay/universe", json=body())
    assert uni.status_code == 200 and uni.headers["cache-control"] == "no-store"
    ids = {m["listing_id"] for m in uni.json()["universe"]["listings"]}
    assert lid("DEL") in ids and lid("EARLY") not in ids and lid("LATE") not in ids
    res = api.post("/api/v2/replay/replay", json=body(outcome_horizon=5, include_financials=True))
    data = res.json()
    assert res.status_code == 200 and data["validity"] == "SYNTHETIC_FIXTURE_ONLY" and data["outcome"]["label"] == "REALIZED_AFTER_DECISION"
    direct = engine.replay(api.world.store, as_of_utc=t_main(), universe_id=U, outcome_horizon=5, include_financials=True)
    assert data["provenance"] == direct["provenance"] and data["records"] == direct["records"]


def test_rights_are_enforced_through_the_api_and_revocation_is_immediate(tmp_path, monkeypatch):
    registry = licensed_registry()
    w = standard_world(tmp_path, calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
    monkeypatch.setenv("TR_REPLAY_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_ARCHIVE_DB_PATH", str(tmp_path / "archive.sqlite"))
    monkeypatch.setenv("TR_ARCHIVE_ROOT", str(w.root))
    import app.research.archive as archive_module
    original = archive_module.ArchiveStore.__init__
    monkeypatch.setattr(archive_module.ArchiveStore, "__init__", lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: w.clock.now), fault))
    client = ops_client(app, tmp_path, monkeypatch)
    monkeypatch.setattr(engine, "registry_provider", lambda: registry)
    assert client.post("/api/v2/replay/replay", json=body()).json()["validity"] == "VALID_PIT_REPLAY"
    monkeypatch.setattr(engine, "registry_provider", lambda: licensed_registry(revoked=True))
    blocked = client.post("/api/v2/replay/replay", json=body()).json()
    assert blocked["validity"] == "RIGHTS_BLOCKED" and blocked["records"] == [] and blocked["universe"] is None
    monkeypatch.setattr(engine, "registry_provider", lambda: engine.RightsRegistry(()))
    assert client.post("/api/v2/replay/universe", json=body()).json()["validity"] == "RIGHTS_BLOCKED"


@pytest.mark.parametrize("payload", [{}, {"universe_id": "U"}, {"as_of_utc": "not a date", "universe_id": U}, {"as_of_utc": "2025-01-01T00:00:00Z", "universe_id": "../etc"},
                                     {"as_of_utc": "2025-01-01T00:00:00Z", "universe_id": U, "extra": 1}, {"as_of_utc": "2025-01-01T00:00:00Z", "universe_id": U, "outcome_horizon": 9999},
                                     {"as_of_utc": "2025-01-01T00:00:00Z", "universe_id": U, "price_basis": "MAGIC"}])
def test_malformed_requests_get_one_typed_422_and_are_never_cached(api, payload):
    r = api.post("/api/v2/replay/replay", json=payload)
    assert r.status_code == 422 and r.json()["detail"] == {"schema_version": "P15_V1", "code": "INVALID_QUERY"} and r.headers["cache-control"] == "no-store"


def test_semantic_errors_are_typed_and_naive_instants_are_refused(api):
    naive = api.post("/api/v2/replay/replay", json={"as_of_utc": "2025-01-01T00:00:00", "universe_id": U})
    assert naive.status_code == 422 and naive.json()["detail"]["code"] == "NAIVE_INSTANT"
    future = api.post("/api/v2/replay/replay", json=body(as_of_utc="2099-01-01T00:00:00Z"))
    assert future.status_code == 422 and future.json()["detail"]["code"] == "AS_OF_AFTER_ARCHIVE_TIME"
    vendor = api.post("/api/v2/replay/replay", json=body(price_basis="VENDOR_ADJUSTED"))
    assert vendor.status_code == 422 and vendor.json()["detail"]["code"] == "PRICE_BASIS_NOT_POINT_IN_TIME"
    screen = api.post("/api/v2/replay/replay", json=body(method_id="legacy_v1", screen={"nonsense": True}))
    assert screen.status_code == 200 and screen.json()["validity"] == "UNREPRODUCIBLE" and screen.json()["saved"]["state"] == "NO_SAVED_GENERATION_AT_AS_OF"      # nothing saved: nothing to screen


def test_the_api_is_read_only_and_bounded(api):
    for method in ("put", "delete", "patch"):
        assert getattr(api, method)("/api/v2/replay/replay").status_code == 405
    assert api.post("/api/v2/replay/replay", content=b"{}", headers={"content-type": "application/json", "content-length": "9" * 5000}).status_code == 400
    assert api.post("/api/v2/replay/replay", content=b" " * 300_000, headers={"content-type": "application/json"}).status_code == 413
    chunked = api.post("/api/v2/replay/replay", content=iter([b"{", b"}"]), headers={"content-type": "application/json"})
    assert chunked.status_code == 411
    with api.world.store.read() as conn:                                              # nothing was written by any of the above
        from sqlalchemy import text
        assert conn.execute(text("SELECT COUNT(*) FROM tr_archive_audit WHERE event NOT IN ('DATASET_COMMITTED')")).scalar() == 0


def test_an_inactive_or_corrupt_archive_answers_with_a_typed_state(api):
    api.world.store.downgrade()
    r = api.post("/api/v2/replay/replay", json=body())
    assert r.status_code == 503 and r.json()["detail"]["code"] == "ARCHIVE_NOT_ACTIVE" and r.headers["cache-control"] == "no-store"
    assert api.get("/api/v2/replay/capabilities").json()["state"] == "INACTIVE"
    api.world.store.upgrade()
    assert api.post("/api/v2/replay/replay", json=body()).status_code == 200


def test_the_openapi_contract_lists_exactly_the_read_only_routes(api):
    paths = {p: sorted(m) for p, m in app.openapi()["paths"].items() if p.startswith("/api/v2/replay")}
    assert paths == {"/api/v2/replay/capabilities": ["get"], "/api/v2/replay/datasets": ["get"], "/api/v2/replay/datasets/{dataset_id}/verify": ["get"],
                     "/api/v2/replay/universe": ["post"], "/api/v2/replay/replay": ["post"]}


def test_the_cli_upgrades_verifies_recovers_and_downgrades_without_network(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TR_ARCHIVE_DB_PATH", str(tmp_path / "cli.sqlite"))
    monkeypatch.setenv("TR_ARCHIVE_ROOT", str(tmp_path / "cli_root"))
    assert cli_main(["status"]) == 0 and json.loads(capsys.readouterr().out.strip().splitlines()[-1])["state"] == "NOT_INSTALLED"
    assert cli_main(["upgrade"]) == 0 and json.loads(capsys.readouterr().out.strip().splitlines()[-1]) == {"state": "ACTIVE", "network": "NONE", "providers": "NONE"}
    assert cli_main(["verify"]) == 0 and cli_main(["recover"]) == 0
    assert cli_main(["downgrade"]) == 0 and json.loads(capsys.readouterr().out.strip().splitlines()[-1])["state"] == "INACTIVE"
    monkeypatch.setenv("TR_ARCHIVE_ROOT", "relative/path")
    assert cli_main(["status"]) == 1


def test_capabilities_summarise_what_can_be_asked(api):
    cov = api.get("/api/v2/replay/capabilities").json()["coverage"]
    assert cov["universes"] == [U] and cov["sessions"]["first"] == DAYS[0].isoformat() and cov["sessions"]["last"] == DAYS[-1].isoformat()
    assert cov["sessions"]["count"] == 420 and cov["sessions"]["calendar_basis"] == "SYNTHETIC_WEEKDAY_ONLY"


def test_replays_beyond_the_concurrency_cap_are_refused_with_a_typed_429(api, monkeypatch):
    import app.api.replay_routes as routes
    held = [routes._SLOTS.acquire() for _ in range(4)]
    try:
        r = api.post("/api/v2/replay/replay", json=body())
        assert r.status_code == 429 and r.json()["detail"] == {"schema_version": "P15_V1", "code": "REPLAY_BUSY"} and r.headers["cache-control"] == "no-store"
        assert api.get("/api/v2/replay/capabilities").status_code == 200                       # cheap read routes are not queued behind replays
    finally:
        for _ in held:
            routes._SLOTS.release()
    assert api.post("/api/v2/replay/replay", json=body()).status_code == 200


def test_a_replay_that_asks_for_too_much_is_a_typed_422_not_a_truncation(api, monkeypatch):
    monkeypatch.setattr(engine, "MAX_LISTINGS", 3)
    r = api.post("/api/v2/replay/replay", json=body())
    assert r.status_code == 422 and r.json()["detail"]["code"] == "TOO_MANY_LISTINGS"


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
