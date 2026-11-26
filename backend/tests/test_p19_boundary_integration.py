"""Primary-owned P19 application-boundary regressions (no startup or source IO)."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTO_SCAN_ON_STARTUP", "false")
    monkeypatch.setenv("DISABLE_SCHEDULER", "1")
    monkeypatch.delenv("AI_ENABLED", raising=False)
    monkeypatch.delenv("TR_ASSISTANT_FIXTURE_MODE", raising=False)
    # No lifespan: these middleware checks must not open any source database.
    return ops_client(app, tmp_path, monkeypatch)


@pytest.mark.parametrize("path", ["/api/v2/assistant", "/api/v2/assistant/plan", "/api/v2/assistant/answer", "/api/v2/assistant/sessions/unknown"])
@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
def test_disabled_before_parsing_any_input(client, path, method):
    response = client.request(method, path, content=b'{"question":"token=private-fixture-marker"', headers={"Content-Type":"application/json"})
    assert response.status_code == 403
    assert response.json() == {"detail":{"schema_version":"P19_V1", "code":"ASSISTANT_DISABLED"}}
    assert response.headers["cache-control"] == "no-store"
    assert "private-fixture-marker" not in response.text


@pytest.mark.parametrize("ai,fixture", [("true", None), (None,"1"), ("false","1"), ("true","0")])
def test_either_switch_alone_cannot_activate(client, monkeypatch, ai, fixture):
    for name, value in (("AI_ENABLED",ai),("TR_ASSISTANT_FIXTURE_MODE",fixture)):
        if value is not None:
            monkeypatch.setenv(name,value)
    assert client.post("/api/v2/assistant/plan", content=b"{").status_code == 403


@pytest.mark.parametrize("headers,body,status,code", [
    ({"content-type":"application/json", "content-length":"nonsense"}, b"{}",400,"BAD_CONTENT_LENGTH"),
    ({"content-type":"application/json", "transfer-encoding":"chunked"}, b"{}",411,"LENGTH_REQUIRED"),
    ({"content-type":"application/json"}, b" "*16385,413,"BODY_TOO_LARGE"),
    ({"content-type":"text/plain"}, b"{}",415,"JSON_REQUIRED"),
])
def test_enabled_transport_bounds_precede_routing(client,monkeypatch,headers,body,status,code):
    monkeypatch.setenv("AI_ENABLED","true")
    monkeypatch.setenv("TR_ASSISTANT_FIXTURE_MODE","1")
    response=client.post("/api/v2/assistant/plan",content=body,headers=headers)
    assert response.status_code == status
    assert response.json()["detail"] == {"schema_version":"P19_V1","code":code}
    assert response.headers["cache-control"] == "no-store"


def test_actual_stream_cap_cannot_be_bypassed_by_a_false_length(client, monkeypatch):
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("TR_ASSISTANT_FIXTURE_MODE", "1")
    response = client.post("/api/v2/assistant/plan", content=b" "*20000,
                           headers={"content-type":"application/json", "content-length":"1"})
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "BODY_TOO_LARGE"


@pytest.mark.parametrize("path,body", [
    ("plan", {"question":{"token":"private-boundary-fixture-marker"}, "mode":"DISCOVER"}),
    ("answer", {"session_id":"private-boundary-fixture-marker", "plan_id":"invalid"}),
    ("plan", {"question":"Investigate AAA", "mode":"INVESTIGATE", "workspace_key":"private-boundary-fixture-marker"}),
])
def test_main_validation_never_reflects_private_input(client, monkeypatch, path, body):
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("TR_ASSISTANT_FIXTURE_MODE", "1")
    response = client.post("/api/v2/assistant/"+path,json=body)
    assert response.status_code == 422
    assert response.json()["detail"]["schema_version"] == "P19_V1"
    assert "private-boundary-fixture-marker" not in response.text
    assert response.headers["cache-control"] == "no-store"


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
