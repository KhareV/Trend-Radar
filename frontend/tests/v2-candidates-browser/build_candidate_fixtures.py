"""Capture P18 candidate-model UI fixtures exclusively through the REAL API (FastAPI TestClient) over a disposable synthetic world. Argument 1: output directory.
Run with cwd=backend-compatible PYTHONPATH (../backend). No network (sockets are blocked), no provider, scan or scheduler."""
import json
import os
import shutil
import socket
import sys
from pathlib import Path

out_dir = Path(sys.argv[1])
out_dir.mkdir(parents=True, exist_ok=True)


def blocked(*args, **kwargs):
    raise AssertionError("P18 fixture capture cannot reach a network")


socket.socket.connect = blocked
socket.create_connection = blocked
root = out_dir / "world"
shutil.rmtree(root, ignore_errors=True)                       # a stale world (older calendar, published P03 runs) must never be reused
os.environ.update(AUTO_SCAN_ON_STARTUP="false", DISABLE_SCHEDULER="1", SQLITE_DB_PATH=str(root / "legacy.sqlite"))
root.mkdir(parents=True, exist_ok=True)

from pytest import MonkeyPatch                                # noqa: E402
from sqlalchemy import create_engine                          # noqa: E402
from sqlalchemy.pool import NullPool                          # noqa: E402
from tests.ops_fixture import ops_client
from fastapi.testclient import TestClient                     # noqa: E402
from tests import p18_world as PW, p16_world as L              # noqa: E402

w = PW.candidate_world(root / "w", sessions=720, signal=0.0, reversal=0.8, saved_every=5, saved_from=250)
mp = MonkeyPatch()
os.environ.update(TR_REPLAY_FIXTURE_MODE="1", TR_ARCHIVE_DB_PATH=str(w.root.parent / "archive.sqlite"), TR_ARCHIVE_ROOT=str(w.root), TR_LAB_FIXTURE_MODE="1",
                  TR_CANDIDATE_MODELS_FIXTURE_MODE="1")
import app.research.archive as archive_module                 # noqa: E402
from app.research.lab import registry as lab_registry, service as LS   # noqa: E402
from app.research.candidates import monitor as OPS            # noqa: E402
original = archive_module.ArchiveStore.__init__
mp.setattr(archive_module.ArchiveStore, "__init__", lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: w.clock.now), fault))
lab_original = lab_registry.LabStore.__init__
mp.setattr(lab_registry.LabStore, "__init__", lambda self, e, clock=None: lab_original(self, e, clock or (lambda: w.clock.now)))
from app.main import app                                      # noqa: E402

client = ops_client(app, root)
B = "/api/v2/candidates"


def use_lab(name):
    store = L.lab_store(root / name, w.clock)
    os.environ["TR_LAB_DB_PATH"] = str(store.database)


def use_ops(name):
    path = root / f"{name}.sqlite"
    store = OPS.OpsStore(create_engine(f"sqlite:///{path}", poolclass=NullPool), w.clock, path.with_suffix(".checkpoint.json"))
    store.upgrade()
    os.environ["TR_CANDIDATE_OPS_DB_PATH"] = str(path)


def call(method, path, expect=200, **kw):
    r = getattr(client, method)(B + path, **kw)
    assert r.status_code == expect, (path, r.status_code, r.text[:2000])
    return r.json()


def err(method, path, status, **kw):
    r = getattr(client, method)(B + path, **kw)
    assert r.status_code == status, (path, r.status_code, r.text[:500])
    return {"status": r.status_code, "body": r.json()}


def lifecycle(spec, steps=("lock", "search", "test")):
    v = call("post", "/studies", json=spec)
    sid = v["study_id"]
    views = {"registered": v}
    for step in steps:
        views[step] = call("post", f"/studies/{sid}/{step}", json={"confirm_single_use": True} if step == "test" else {})
    return sid, views


out = {}
# ---- empty registry -----------------------------------------------------------------------------------------------------------------------
use_lab("lab-empty")
use_ops("ops-empty")
out["capabilities"] = call("get", "/capabilities")
out["list_empty"] = call("get", "/studies")
out["models_empty"] = call("get", "/models")
# ---- main adopted study ----------------------------------------------------------------------------------------------------------------------
use_lab("lab-main")
use_ops("ops-main")
MAIN_LAB = os.environ["TR_LAB_DB_PATH"]
spec = w.spec_dict()
out["spec"] = spec
sid, v = lifecycle(spec)
out["registered"], out["locked"], out["searched"], out["tested"] = v["registered"], v["lock"], v["search"], v["test"]
assert out["tested"]["adoption_state"] == "UNVERIFIED_SHADOW_ONLY", out["tested"]["test"]["adoption"]
mid = out["tested"]["model_id"]
out["list"] = call("get", "/studies")
out["reproduce_test"] = call("post", f"/studies/{sid}/reproduce", json={"target": "TEST"})
out["reproduce_trial"] = call("post", f"/studies/{sid}/reproduce", json={"target": out["tested"]["trials"][0]["trial_id"]})
out["export_json"] = call("get", f"/studies/{sid}/export?format=json")
r = client.get(B + f"/studies/{sid}/export?format=csv")
assert r.status_code == 200
out["export_csv"] = r.text
out["models"] = call("get", "/models")
out["model_active"] = call("get", f"/models/{mid}")
out["infer"] = call("post", f"/models/{mid}/infer", json={})
out["errors"] = {"restore_not_killed": err("post", f"/models/{mid}/restore", 409, json={"reason": "not killed"})}
out["shadow"] = call("post", f"/models/{mid}/shadow", json={"confirm_single_use": True})
out["model_shadowed"] = call("get", f"/models/{mid}")
out["killed"] = call("post", f"/models/{mid}/kill", json={"reason": "operator drill"})
out["errors"]["infer_killed"] = err("post", f"/models/{mid}/infer", 409, json={})
out["errors"]["shadow_killed"] = err("post", f"/models/{mid}/shadow", 409, json={"confirm_single_use": True})
out["models_killed"] = call("get", "/models")
out["restored"] = call("post", f"/models/{mid}/restore", json={"reason": "drill over"})
os.environ["TR_CANDIDATE_MODELS_KILL"] = "1"
out["killed_global"] = call("get", f"/models/{mid}")
del os.environ["TR_CANDIDATE_MODELS_KILL"]
# rights / method change invalidate without touching history
real_release = LS.current_release_allowed
mp.setattr(LS, "current_release_allowed", lambda *a, **k: False)
out["invalidated"] = call("get", f"/studies/{sid}")
out["disabled_rights"] = call("get", f"/models/{mid}")
out["errors"]["export_refused"] = err("get", f"/studies/{sid}/export?format=json", 403)
mp.setattr(LS, "current_release_allowed", real_release)
mp.setattr(LS, "code_hash", lambda: "0" * 64)
out["method_changed_study"] = call("get", f"/studies/{sid}")
out["method_changed"] = call("get", f"/models/{mid}")
mp.undo()
mp = MonkeyPatch()
mp.setattr(archive_module.ArchiveStore, "__init__", lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: w.clock.now), fault))
mp.setattr(lab_registry.LabStore, "__init__", lambda self, e, clock=None: lab_original(self, e, clock or (lambda: w.clock.now)))
# ---- drift-disabled model (scripted breach on the first shadow run, same real code path as the backend test) ---------------------------
use_ops("ops-drift")
os.environ["TR_LAB_DB_PATH"] = MAIN_LAB
real = OPS.drift_metrics


def scripted(*a, **k):
    res = real(*a, **k)
    res["breaches"] = ["FACTOR_DISTRIBUTION_DRIFT"]            # every shadow run breaches: the real state machine disables the model
    return res


mp.setattr(OPS, "drift_metrics", scripted)
out["shadow_drift"] = call("post", f"/models/{mid}/shadow", json={"confirm_single_use": True})
out["drift_disabled"] = call("get", f"/models/{mid}")
assert out["drift_disabled"]["state"] == "DISABLED_DRIFT", out["drift_disabled"]["state"]
mp.undo()
# ---- rejected at selection (an unreachable preregistered IC margin), separate registry so the out-of-sample ledger is independent --------------
use_lab("lab-rejected")
sid_r, v = lifecycle(w.spec_dict(title="Synthetic candidates with an unreachable adoption margin", research_family="p18_rejected", adoption={"min_ic_margin": 0.5}), steps=("lock", "search"))
out["rejected"] = v["search"]
assert out["rejected"]["adoption_state"] == "REJECTED", out["rejected"]["adoption_state"]
out["errors"]["test_no_candidate"] = err("post", f"/studies/{sid_r}/test", 409, json={"confirm_single_use": True})
# ---- blocked at the locked test (insufficient dates) ---------------------------------------------------------------------------------------------
use_lab("lab-blocked")
sid_b, v = lifecycle(w.spec_dict(title="Synthetic candidates with an unmet sample requirement", research_family="p18_blocked", adoption={"min_test_dates": 500}))
out["blocked"] = v["test"]
# ---- registered only / locked only ---------------------------------------------------------------------------------------------------------------
use_lab("lab-early")
sid_e, v = lifecycle(w.spec_dict(title="Registered only", research_family="p18_registered"), steps=())
out["registered_only"] = v["registered"]
sid_l, v = lifecycle(w.spec_dict(title="Locked only", research_family="p18_locked", rebalance={"every_n_sessions": 5}), steps=("lock",))
out["locked_only"] = v["lock"]
out["list_early"] = call("get", "/studies")
# ---- error codes straight from the API ---------------------------------------------------------------------------------------------------------
os.environ["TR_CANDIDATE_MODELS_FIXTURE_MODE"] = "0"
out["errors"]["disabled"] = err("get", "/capabilities", 403)
os.environ["TR_CANDIDATE_MODELS_FIXTURE_MODE"] = "1"
out["errors"]["not_found"] = err("get", "/studies/exp_" + "0" * 24, 404)
(out_dir / "p18.json").write_text(json.dumps(out))
mp.undo()
print("OK")
