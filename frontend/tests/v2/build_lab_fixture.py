"""Cross-language P16 fixtures: REAL research-laboratory API responses from a disposable synthetic world. No provider, scan or scheduler; the network is blocked."""
import json
import os
import socket
import sys
from pathlib import Path

root = Path(sys.argv[1])
def blocked(*args, **kwargs):
    raise AssertionError("P16 fixtures cannot reach a network")
socket.socket.connect = blocked
socket.create_connection = blocked

from tests.ops_fixture import ops_client
from fastapi.testclient import TestClient            # noqa: E402
import app.research.archive as archive_module        # noqa: E402
from app.main import app                             # noqa: E402
from app.research.lab import registry as lab_registry   # noqa: E402
from tests import p16_world as P                     # noqa: E402

w = P.lab_world(root)
lab = P.lab_store(root / "lab", w.clock)
os.environ.update({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1", "SQLITE_DB_PATH": str(root / "legacy.sqlite")})
os.environ.update({"TR_REPLAY_FIXTURE_MODE": "1", "TR_ARCHIVE_DB_PATH": str(w.root.parent / "archive.sqlite"), "TR_ARCHIVE_ROOT": str(w.root),
                   "TR_LAB_FIXTURE_MODE": "1", "TR_LAB_DB_PATH": str(root / "lab" / "lab.sqlite")})
original = archive_module.ArchiveStore.__init__
archive_module.ArchiveStore.__init__ = lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: w.clock.now), fault)
lab_original = lab_registry.LabStore.__init__
lab_registry.LabStore.__init__ = lambda self, e, clock=None: lab_original(self, e, clock or (lambda: w.clock.now))
client = ops_client(app, root)
B = "/api/v2/research"
out = {"capabilities": client.get(f"{B}/capabilities").json()}
spec = P.lab_spec()
full = client.post(f"{B}/experiments", json=spec).json()
eid = full["experiment_id"]
out["registered"] = full
out["locked"] = client.post(f"{B}/experiments/{eid}/lock", json={}).json()
out["searched"] = client.post(f"{B}/experiments/{eid}/search", json={}).json()
out["tested"] = client.post(f"{B}/experiments/{eid}/test", json={"confirm_single_use": True}).json()
out["trials"] = client.get(f"{B}/experiments/{eid}/trials").json()
out["reproduce_test"] = client.post(f"{B}/experiments/{eid}/reproduce", json={"target": "TEST"}).json()
out["export_json"] = client.get(f"{B}/experiments/{eid}/export", params={"format": "json"}).json()
out["export_csv"] = client.get(f"{B}/experiments/{eid}/export", params={"format": "csv"}).text
out["spec"] = spec
# a factor-research experiment with a wider grid, carried only to the locked stage
factor = P.lab_spec(title="Momentum rank and forward returns (factor research)", mode="FACTOR_RESEARCH", primary_metric="MEAN_IC", target="FORWARD_SPLIT_ADJUSTED_PRICE_RETURN", research_family="fixture_momentum",
                    parameter_grid={"top_n": [2, 3], "w": [0.5, 1.0]}, signal={"op": "add", "args": [{"op": "zscore", "arg": {"op": "factor", "name": "momentum_12_1"}}, {"op": "mul", "args": [{"op": "param", "name": "w"}, {"op": "zscore", "arg": {"op": "factor", "name": "rs_raw"}}]}]})
f = client.post(f"{B}/experiments", json=factor).json()
out["factor_registered"] = f
fid = f["experiment_id"]
client.post(f"{B}/experiments/{fid}/lock", json={})
out["factor_searched"] = client.post(f"{B}/experiments/{fid}/search", json={}).json()
out["factor_tested"] = client.post(f"{B}/experiments/{fid}/test", json={"confirm_single_use": True}).json()
out["compare"] = client.post(f"{B}/compare", json={"experiment_ids": [eid, fid]}).json()
# a blocked study: the benchmark is not in the archive
blocked_spec = P.lab_spec(title="Study against a benchmark that is not archived", benchmark_id="BENCH:NOT_ARCHIVED", research_family="fixture_blocked")
out["blocked"] = client.post(f"{B}/experiments", json=blocked_spec).json()
out["signal_valid"] = client.post(f"{B}/signals/validate", json={"signal": factor["signal"], "parameter_names": ["w"]}).json()
out["signal_invalid"] = client.post(f"{B}/signals/validate", json={"signal": {"op": "exec", "code": "1"}, "parameter_names": []}).json()
out["error_not_locked"] = client.post(f"{B}/experiments/{out['blocked']['experiment_id']}/search", json={}).json()
out["error_invalid_body"] = client.post(f"{B}/experiments", json={"title": "x"}).json()
from app.research.lab.stats import gap_batch_inference
out["inference_example"] = gap_batch_inference({i: float(i // 32 + 1) for i in range(256)}, batch_length=16, domain="SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS")
(root / "p16.json").write_text(json.dumps(out))
