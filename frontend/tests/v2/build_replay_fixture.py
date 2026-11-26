"""Cross-language P15 fixtures: REAL replay API responses from a disposable synthetic world. No provider, scan or scheduler; the network is blocked."""
import gzip
import json
import socket
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

root = Path(sys.argv[1])
def blocked(*args, **kwargs):
    raise AssertionError("P15 fixtures cannot reach a network")
socket.socket.connect = blocked
socket.create_connection = blocked

import os                                                          # noqa: E402
from tests.ops_fixture import ops_client
from fastapi.testclient import TestClient                         # noqa: E402
import app.research.archive as archive_module                     # noqa: E402
import app.research.replay as engine                              # noqa: E402
from app.main import app                                          # noqa: E402
from app.research.archive_contracts import decompress             # noqa: E402
from tests.p15_world import D, DAYS, N, after_close, rich_world, standard_world, t_main   # noqa: E402
from tests.test_archive_p15 import licensed_registry              # noqa: E402

w = rich_world(root / "rich")
w.clock.now = datetime(2026, 3, 1, tzinfo=timezone.utc)
os.environ.update({"TR_REPLAY_FIXTURE_MODE": "1", "TR_ARCHIVE_DB_PATH": str(root / "rich" / "w" / "archive.sqlite"), "TR_ARCHIVE_ROOT": str(w.root)})
original = archive_module.ArchiveStore.__init__
archive_module.ArchiveStore.__init__ = lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: w.clock.now), fault)
client = ops_client(app, root)
iso = lambda t: t.isoformat().replace("+00:00", "Z")
body = {"as_of_utc": iso(t_main()), "universe_id": "U_FIXTURE"}
out = {"dates": {"decision_date": DAYS[D].isoformat(), "decision_time_ist": "16:30", "decision_utc": iso(t_main()), "first": DAYS[0].isoformat(), "last": DAYS[N - 1].isoformat(), "early_date": DAYS[100].isoformat()}}
out["capabilities"] = client.get("/api/v2/replay/capabilities").json()
out["datasets"] = client.get("/api/v2/replay/datasets").json()
out["verify_ok"] = client.get(f"/api/v2/replay/datasets/{out['capabilities']['datasets'][0]['dataset_id']}/verify").json()
out["replay_recompute"] = client.post("/api/v2/replay/replay", json={**body, "outcome_horizon": 5, "include_financials": True}).json()
out["replay_recompute_plain"] = client.post("/api/v2/replay/replay", json=body).json()
out["replay_saved"] = client.post("/api/v2/replay/replay", json={**body, "method_id": "legacy_v1"}).json()
out["replay_saved_missing"] = client.post("/api/v2/replay/replay", json={**body, "as_of_utc": iso(after_close(D - 20)), "method_id": "legacy_v1"}).json()
out["replay_early"] = client.post("/api/v2/replay/replay", json={**body, "as_of_utc": iso(after_close(100))}).json()
out["replay_unreproducible"] = client.post("/api/v2/replay/replay", json={**body, "archive_as_of": "2025-12-31T00:00:00Z"}).json()
out["replay_horizon_far"] = client.post("/api/v2/replay/replay", json={**body, "as_of_utc": iso(after_close(N - 3)), "outcome_horizon": 10}).json()
out["error_naive"] = client.post("/api/v2/replay/replay", json={"as_of_utc": "2025-01-01T00:00:00", "universe_id": "U_FIXTURE"}).json()
# rights: a licensed STAND-IN world whose right is then revoked (the vendor is a test double, not a real source)
registry = licensed_registry()
lw = standard_world(root / "lic", calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
engine.registry_provider = lambda: licensed_registry(revoked=True)
os.environ.update({"TR_ARCHIVE_DB_PATH": str(root / "lic" / "archive.sqlite"), "TR_ARCHIVE_ROOT": str(lw.root)})
archive_module.ArchiveStore.__init__ = lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: lw.clock.now), fault)
out["replay_rights_blocked"] = client.post("/api/v2/replay/replay", json=body).json()
engine.registry_provider = lambda: registry
out["replay_licensed_valid"] = client.post("/api/v2/replay/replay", json=body).json()
# corruption: alter one partition of a fresh synthetic world
cw = standard_world(root / "cor")
ds = cw.store.datasets(kind="PRICE_BARS")[0]
part = sorted((cw.root / "partitions" / ds["dataset_id"]).glob("*.ndjson.gz"))[0]
part.write_bytes(gzip.compress(decompress(part.read_bytes()).replace(b"1000.0", b"2000.0", 1)))
os.environ.update({"TR_ARCHIVE_DB_PATH": str(root / "cor" / "archive.sqlite"), "TR_ARCHIVE_ROOT": str(cw.root)})
archive_module.ArchiveStore.__init__ = lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: cw.clock.now), fault)
out["replay_corrupt"] = client.post("/api/v2/replay/replay", json=body).json()
out["verify_corrupt"] = client.get(f"/api/v2/replay/datasets/{ds['dataset_id']}/verify").json()
(root / "p15.json").write_text(json.dumps(out))
