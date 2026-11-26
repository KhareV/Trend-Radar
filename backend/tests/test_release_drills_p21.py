"""P21 release drills that are specific to the release layer. Store-level recovery (corrupt backup, interrupted restore, rights/consent/test-window preservation,
model kill) is the accepted P20 suite and is executed unchanged by tools/run_p21_drills.py; these cover what only the release layer can break."""
import json
import os
import subprocess
import socket
import sys
from datetime import timedelta
from pathlib import Path
import pytest
from app.release.evaluator import evaluate
from tests.release_world import NOW, approve_all, make

REPO = Path(__file__).resolve().parents[2]
PY = sys.executable


def run_python(code: str, env_extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TR_", "NEXT_PUBLIC_TR_"))}
    env.update(PYTHONPATH=str(REPO / "backend"), AUTO_SCAN_ON_STARTUP="false", DISABLE_SCHEDULER="1", PYTHONDONTWRITEBYTECODE="1", **(env_extra or {}))
    return subprocess.run([PY, "-c", code], cwd=REPO / "backend", env=env, capture_output=True, text=True, timeout=120)


def test_an_optional_capability_that_fails_to_import_never_takes_core_down():
    r = run_python("""
import sys
for mod in ('app.api.lab_routes', 'app.api.replay_routes', 'app.api.candidate_routes'):
    sys.modules[mod] = None                      # ImportError on import: the module is 'broken'
from fastapi.testclient import TestClient
from app.main import app, OPTIONAL_COMPONENTS
paths = set(app.openapi()['paths'])
print(sorted(k for k, v in OPTIONAL_COMPONENTS.items() if v == 'UNAVAILABLE'))
print(sorted(p for p in paths if p.startswith('/api/v2/research') or p.startswith('/api/v2/replay') or p.startswith('/api/v2/candidates')))
print('/api/v2/serving/leaderboard' in paths, '/api/leaderboard' in paths, '/health' in paths)
print(TestClient(app).get('/health').json())
""")
    assert r.returncode == 0, r.stderr[-800:]
    unavailable, mounted, core, health = r.stdout.strip().splitlines()[-4:]
    assert set(json.loads(unavailable.replace("'", '"'))) == {"lab", "replay", "candidates"}
    assert mounted == "[]", "no route of a failed optional component is served"
    assert core == "True True True" and health == "{'status': 'ok'}"


def test_historical_v1_routes_are_all_still_served():
    r = run_python("from app.main import app; print(sorted(p for p in app.openapi()['paths'] if not p.startswith('/api/v2')))")
    assert r.returncode == 0, r.stderr[-500:]
    assert json.loads(r.stdout.strip().splitlines()[-1].replace("'", '"')) == ['/api/backtest/{ticker}', '/api/config', '/api/leaderboard', '/api/scan', '/api/scan/status', '/api/sectors',
                                                                                 '/api/stock/{ticker}', '/api/stock/{ticker}/chart', '/health'], "pinned v1 surface"


def test_a_legacy_scan_cannot_be_started_by_default():
    r = run_python("""
from fastapi.testclient import TestClient
from app.main import app
r = TestClient(app, base_url='http://127.0.0.1').post('/api/scan')
print(r.status_code, r.json())
""")
    assert r.returncode == 0, r.stderr[-500:]
    last = r.stdout.strip().splitlines()[-1]
    assert not last.startswith("200"), last
    assert last.startswith(("403", "404", "405", "503")) , last


def test_release_evaluation_makes_no_network_connection_and_writes_nothing(tmp_path, monkeypatch):
    w = make(tmp_path / "w")
    def denied(*a, **k): raise AssertionError("NETWORK_FORBIDDEN")
    monkeypatch.setattr(socket, "create_connection", denied)
    monkeypatch.setattr(socket.socket, "connect", denied)
    before = sorted(str(p) for p in (tmp_path / "w").rglob("*"))
    e = evaluate(root=w.root, manifest=w.manifest, gates=w.gates, approvals=approve_all(w), trust_root=w.trust, keyring=w.keyring, trust_root_pin=w.pin, now=NOW)
    assert e.tiers["CORE"].eligible
    assert sorted(str(p) for p in (tmp_path / "w").rglob("*")) == before, "evaluation is read-only"


def test_corrupt_release_manifest_files_fail_closed_through_the_cli(tmp_path):
    good = make(tmp_path / "w").manifest
    cases = {"garbage": "{{{ not json", "truncated": good.model_dump_json()[:200], "empty": "",
             "extra_field": json.dumps({**json.loads(good.model_dump_json()), "approved": True}),
             "forged_tier": good.model_copy(update={"declared_tier": "AI_ENABLED"}).model_dump_json()}
    for name, text in cases.items():
        f = tmp_path / f"{name}.json"; f.write_text(text)
        r = subprocess.run([PY, str(REPO / "tools/release_gate.py"), "evaluate", "--manifest", str(f)], cwd=REPO / "backend", capture_output=True, text=True, timeout=300,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        if name == "forged_tier":
            assert r.returncode == 0 and '"eligible": false' in r.stdout.lower() and "MANIFEST_TAMPERED" in r.stdout, r.stdout + r.stderr[-300:]
        else:
            assert r.returncode != 0, f"{name}: a corrupt manifest must not evaluate"
            assert '"eligible": true' not in r.stdout.lower()


def test_cli_preflight_refuses_when_there_is_no_manifest(tmp_path):
    r = subprocess.run([PY, str(REPO / "tools/release_gate.py"), "preflight", "--tier", "CORE", "--public", "--manifest", str(tmp_path / "missing.json")], cwd=REPO / "backend",
                       capture_output=True, text=True, timeout=120, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert r.returncode != 0 and "PREFLIGHT_CLEAR" not in r.stdout


def test_real_checkout_has_no_approvals_and_no_trust_root_so_nothing_can_be_approved_by_default():
    approvals = REPO / "release/approvals"
    assert not approvals.exists() or not list(approvals.glob("*.json"))
    tr = REPO / "release/trust_root.json"
    assert not tr.exists() or json.loads(tr.read_text())["approvers"] == []
