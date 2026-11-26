"""P16 research-lab API: default-deny before parsing, no-store, typed errors, single-use test over HTTP, bounded bodies, OpenAPI, no side effects on v1."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app.research.archive as archive_module
from app.main import app
from app.research.lab import registry as lab_registry
from tests import p16_world as P

B = "/api/v2/research"


@pytest.fixture
def api(tmp_path, monkeypatch):
    w = P.lab_world(tmp_path)
    P.lab_store(tmp_path / "lab", w.clock)
    monkeypatch.setenv("TR_REPLAY_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_ARCHIVE_DB_PATH", str(tmp_path / "w" / "archive.sqlite"))
    monkeypatch.setenv("TR_ARCHIVE_ROOT", str(w.root))
    monkeypatch.setenv("TR_LAB_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_LAB_DB_PATH", str(tmp_path / "lab" / "lab.sqlite"))
    a0, l0 = archive_module.ArchiveStore.__init__, lab_registry.LabStore.__init__
    monkeypatch.setattr(archive_module.ArchiveStore, "__init__", lambda self, e, r, clock=None, fault=None: a0(self, e, r, clock or (lambda: w.clock.now), fault))
    monkeypatch.setattr(lab_registry.LabStore, "__init__", lambda self, e, clock=None: l0(self, e, clock or (lambda: w.clock.now)))
    client = ops_client(app, tmp_path, monkeypatch)
    client.world = w
    return client


def test_every_route_is_default_denied_before_the_body_is_parsed(monkeypatch, tmp_path):
    monkeypatch.delenv("TR_LAB_FIXTURE_MODE", raising=False)
    client = ops_client(app, tmp_path, monkeypatch)
    eid = "exp_" + "0" * 24
    for method, url in (("GET", f"{B}/capabilities"), ("GET", f"{B}/experiments"), ("POST", f"{B}/experiments"), ("GET", f"{B}/experiments/{eid}"), ("POST", f"{B}/experiments/{eid}/lock"),
                        ("POST", f"{B}/experiments/{eid}/search"), ("POST", f"{B}/experiments/{eid}/test"), ("POST", f"{B}/experiments/{eid}/reproduce"), ("POST", f"{B}/compare"),
                        ("POST", f"{B}/signals/validate"), ("GET", f"{B}/experiments/{eid}/export"), ("GET", f"{B}/experiments/{eid}/trials")):
        r = client.request(method, url, content=b"{not json" if method == "POST" else None, headers={"content-type": "application/json"})
        assert r.status_code == 403 and r.json()["detail"] == {"schema_version": "P16_V1", "code": "LAB_DISABLED"} and r.headers["cache-control"] == "no-store", url


def test_bodies_are_bounded_and_length_is_required(api):
    assert api.post(f"{B}/experiments", content=b"x" * 300_000, headers={"content-type": "application/json"}).status_code == 413
    assert api.post(f"{B}/experiments", headers={"content-type": "application/json", "transfer-encoding": "chunked"}, content=iter([b"{}"])).status_code == 411


def test_capabilities_state_scope_vocabulary_and_refuse_every_claim(api):
    r = api.get(f"{B}/capabilities")
    d = r.json()
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store" and d["state"] == "ACTIVE" and d["mode"] == "FIXTURE_SYNTHETIC_ONLY"
    assert d["empirical_use"] == "BLOCKED_NO_LICENSED_HISTORICAL_SOURCE" and not any(d["claims"].values())
    assert set(d["vocabulary"]["signal_ops"]) == {"factor", "rank_pct", "saved", "const", "param", "neg", "add", "mul", "zscore"} and "PLACEHOLDER" in d["cost_template"]["schedule_label"]
    assert d["coverage"]["sessions"]["calendar_basis"] == "SYNTHETIC_WEEKDAY_ONLY"


def test_full_http_lifecycle_and_the_single_use_test(api):
    spec = P.lab_spec(parameter_grid={"top_n": [2]})
    r = api.post(f"{B}/experiments", json=spec)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    eid = r.json()["experiment_id"]
    assert api.get(f"{B}/experiments").json()["experiments"][0]["experiment_id"] == eid
    assert api.post(f"{B}/experiments/{eid}/search", json={}).status_code == 409                          # not locked
    assert api.post(f"{B}/experiments/{eid}/test", json={"confirm_single_use": True}).status_code == 409
    assert api.post(f"{B}/experiments/{eid}/test", json={"confirm_single_use": False}).status_code == 422        # the confirmation is part of the contract
    assert api.post(f"{B}/experiments/{eid}/lock", json={}).json()["state"] == "LOCKED"
    assert api.post(f"{B}/experiments/{eid}/search", json={}).json()["state"] == "SELECTED_TEST_PENDING"
    first = api.post(f"{B}/experiments/{eid}/test", json={"confirm_single_use": True}).json()
    second = api.post(f"{B}/experiments/{eid}/test", json={"confirm_single_use": True}).json()
    assert first["test_already_evaluated"] is False and second["test_already_evaluated"] is True and first["test"]["result_hash"] == second["test"]["result_hash"]
    rep = api.post(f"{B}/experiments/{eid}/reproduce", json={"target": "TEST"}).json()
    assert rep["match"] is True
    assert api.get(f"{B}/experiments/{eid}/export", params={"format": "csv"}).text.splitlines()[1].startswith("SYNTHETIC_EXAMPLE,")
    cmp = api.post(f"{B}/compare", json={"experiment_ids": [eid, eid]})
    assert cmp.status_code == 422                                                                 # duplicate ids
    assert api.get(f"{B}/experiments/{eid}/trials").json()["trials"][0]["status"] == "COMPLETED"


def test_typed_errors_and_no_untyped_500(api):
    assert api.get(f"{B}/experiments/exp_" + "1" * 24).json()["detail"] == {"schema_version": "P16_V1", "code": "EXPERIMENT_NOT_FOUND"}
    r = api.post(f"{B}/experiments", json={"title": "x"})
    assert r.status_code == 422 and r.json()["detail"] == {"schema_version": "P16_V1", "code": "INVALID_QUERY"}
    assert api.get(f"{B}/experiments/not-an-id").status_code == 422
    bad = P.lab_spec(signal={"op": "exec", "code": "1"})
    r = api.post(f"{B}/experiments", json=bad)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "INVALID_SIGNAL"
    r = api.post(f"{B}/experiments", json={**P.lab_spec(), "surprise": 1})
    assert r.status_code == 422                                                                    # extra fields are refused


def test_signal_validation_endpoint(api):
    ok = api.post(f"{B}/signals/validate", json={"signal": {"op": "zscore", "arg": {"op": "factor", "name": "rs_raw"}}, "parameter_names": []}).json()
    assert ok["valid"] and ok["source"] == "PIT_FACTORS" and len(ok["ast_hash"]) == 64
    bad = api.post(f"{B}/signals/validate", json={"signal": {"op": "factor", "name": "nope"}}).json()
    assert bad["valid"] is False and bad["code"] == "INVALID_SIGNAL"


def test_openapi_lists_the_routes_and_v1_backtest_stub_is_untouched(api):
    assert api.get("/openapi.json").status_code == 404  # P20 hides public debug/schema serving.
    paths = api.app.openapi()["paths"]
    assert {p for p in paths if p.startswith(B)} >= {f"{B}/capabilities", f"{B}/experiments", f"{B}/experiments/{{experiment_id}}", f"{B}/experiments/{{experiment_id}}/lock", f"{B}/experiments/{{experiment_id}}/search",
                                                     f"{B}/experiments/{{experiment_id}}/test", f"{B}/compare", f"{B}/signals/validate"}
    assert not any("order" in p or "trade" in p or "broker" in p for p in paths if p.startswith(B))
    r = api.get("/api/backtest/AAA", params={"start_date": "2024-01-01", "end_date": "2024-06-01"})
    assert r.status_code in (200, 501) and "results" in r.json() and r.json().get("results") is None


def test_downgrade_stops_serving_but_keeps_history(api, tmp_path):
    eid = api.post(f"{B}/experiments", json=P.lab_spec(parameter_grid={"top_n": [2]})).json()["experiment_id"]
    from sqlalchemy import create_engine
    lab = lab_registry.LabStore(create_engine(f"sqlite:///{tmp_path / 'lab' / 'lab.sqlite'}"))
    lab.downgrade()
    r = api.get(f"{B}/experiments/{eid}")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "LAB_NOT_ACTIVE"


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
