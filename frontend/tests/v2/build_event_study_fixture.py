"""Capture P17 UI fixtures exclusively through the real API and disposable synthetic world."""
import json
import os
import socket
import sys
from pathlib import Path
from pytest import MonkeyPatch

root = Path(sys.argv[1])
def blocked(*args, **kwargs):
    raise AssertionError("P17 fixture cannot reach a network")
socket.socket.connect = blocked
socket.create_connection = blocked
os.environ.update(AUTO_SCAN_ON_STARTUP="false", DISABLE_SCHEDULER="1", SQLITE_DB_PATH=str(root / "legacy.sqlite"))
from tests.ops_fixture import ops_client
from fastapi.testclient import TestClient
from tests import p17_world as P
from app.main import app

w = P.study_world(root)
# Explicit disposable synthetic-only TEXT/META redistribution grants for local export tests.
from dataclasses import replace
from app.data.rights import RightsRegistry, Operation
from app.context.sources import source_by_id, TEXT, META
records = list(w.sourceenv.registry.records)
for source_id in {r['source_id'] for r in w.current_evidence()}:
    source = source_by_id(source_id)
    assert source is not None and source_id.startswith('synthetic_')
    for field in (TEXT, META):
        records = [r for r in records if not (r.provider == source.provider and r.operation is Operation.REDISTRIBUTE and r.asset_field == field)]
        template = next(r for r in records if r.provider == source.provider and r.operation is Operation.RETAIN and r.asset_field == field and r.permitted)
        records.append(replace(template, rights_id=f'p17_browser_export_{source_id}_{field}', operation=Operation.REDISTRIBUTE))
w.sourceenv.set_rights(RightsRegistry(tuple(records)))
mp = MonkeyPatch()
from tests import p16_world as L
os.environ.update(TR_REPLAY_FIXTURE_MODE="1", TR_ARCHIVE_DB_PATH=str(w.root.parent / "archive.sqlite"), TR_ARCHIVE_ROOT=str(w.root), TR_LAB_FIXTURE_MODE="1", TR_LAB_DB_PATH=str(root / "p17-lab" / "lab.sqlite"), TR_EVENT_STUDIES_FIXTURE_MODE="1")
import app.research.archive as archive_module
from app.research.lab import registry as lab_registry
original = archive_module.ArchiveStore.__init__
mp.setattr(archive_module.ArchiveStore, "__init__", lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: w.clock.now), fault))
from app.research.event_study import service as event_service
mp.setattr(event_service, "current_evidence_provider", lambda archive: w.current_evidence())
from app.finance.service import EvidenceAccess
mp.setattr(event_service, "source_export_provider", lambda archive, expected_digest: event_service.evidence_export_allowed(EvidenceAccess(w.sourceenv.store, w.sourceenv.blobs, w.sourceenv.registry, w.clock()), w.current_evidence(), expected_digest))
lab_original = lab_registry.LabStore.__init__
mp.setattr(lab_registry.LabStore, "__init__", lambda self, e, clock=None: lab_original(self, e, clock or (lambda: w.clock.now)))
client = ops_client(app, root)
B = "/api/v2/event-studies"
def request(method, path, **kwargs):
    r = getattr(client, method)(B + path, **kwargs)
    assert r.status_code == 200, (path, r.status_code, r.text[:2000])
    return r.json()
out = {"capabilities": request("get", "/capabilities"), "spec": P.base_spec()}
out["registered"] = request("post", "/studies", json=P.base_spec())
assert out["registered"]["validity"]["status"] == "VALID", out["registered"]["validity"]
sid = out["registered"]["study_id"]
for state, step, payload in [("locked", "lock", {}), ("searched", "search", {}), ("tested", "test", {"confirm_single_use": True})]:
    out[state] = request("post", f"/studies/{sid}/{step}", json=payload)
    assert out[state]["validity"]["status"] == "VALID", out[state]["validity"]
out["list"] = request("get", "/studies")
out["reproduce_test"] = request("post", f"/studies/{sid}/reproduce", json={"target": "TEST"})
out["reproduce_trial"] = request("post", f"/studies/{sid}/reproduce", json={"target": out["tested"]["trials"][0]["trial_id"]})
out["export_json"] = request("get", f"/studies/{sid}/export?format=json")
r = client.get(B + f"/studies/{sid}/export?format=csv")
assert r.status_code == 200
out["export_csv"] = r.text
# Additional states are captured from real lifecycle transitions, not authored financial JSON.
prior = request("post", "/studies", json=P.base_spec(title="Previously exposed variant"))
prior_id = prior["study_id"]
request("post", f"/studies/{prior_id}/lock", json={})
out["prior_exposed"] = request("post", f"/studies/{prior_id}/search", json={})
assert out["prior_exposed"]["test_status"] == "PREVIOUSLY_EXPOSED_WINDOW"
assert client.post(B + f"/studies/{prior_id}/test", json={"confirm_single_use": True}).status_code == 409
# A separate disposable registry exercises a first-attempt computation failure.
main_db = os.environ["TR_LAB_DB_PATH"]
failed_lab = L.lab_store(root / "failed-lab", w.clock)
os.environ["TR_LAB_DB_PATH"] = str(failed_lab.database)
failed = request("post", "/studies", json=P.base_spec(title="Interrupted synthetic evaluation"))
failed_id = failed["study_id"]
request("post", f"/studies/{failed_id}/lock", json={})
request("post", f"/studies/{failed_id}/search", json={})
original_report = event_service._report
def failed_report(*args, **kwargs):
    raise ValueError("deliberate synthetic evaluation failure")
mp.setattr(event_service, "_report", failed_report)
out["failed"] = request("post", f"/studies/{failed_id}/test", json={"confirm_single_use": True})
assert out["failed"]["test"]["state"] == "FAILED"
mp.setattr(event_service, "_report", original_report)
os.environ["TR_LAB_DB_PATH"] = main_db
out["empty"] = request("post", "/studies", json=P.base_spec(title="No matching governance event fixture", research_family="fixture_empty", event_types=["GOVERNANCE"]))
from app.data.rights import RightsRegistry
w.sourceenv.set_rights(RightsRegistry(()))
out["invalidated"] = request("get", f"/studies/{sid}")
assert out["invalidated"]["validity"]["results_visible"] is False
(root / "p17.json").write_text(json.dumps(out))
mp.undo()
