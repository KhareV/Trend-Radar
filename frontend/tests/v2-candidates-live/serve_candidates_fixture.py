"""Disposable loopback P18 full-stack server: the real FastAPI app over a synthetic archive with saved generations, an EMPTY candidate registry and an empty model-operations log.
No provider, scan or scheduler. Argument 1: port. Building the synthetic world takes about a minute."""
import os
import sys
import tempfile
from pathlib import Path

from pytest import MonkeyPatch
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

root = Path(tempfile.mkdtemp(prefix="tr-p18-live-"))
os.environ.update(AUTO_SCAN_ON_STARTUP="false", DISABLE_SCHEDULER="1", SQLITE_DB_PATH=str(root / "legacy.sqlite"))     # never start a scan or a scheduler, whatever the caller's shell says
from tests import p16_world as L, p18_world as PW      # noqa: E402

w = PW.candidate_world(root / "w", sessions=720, signal=0.0, reversal=0.8, saved_every=5, saved_from=250)
lab = L.lab_store(root / "lab", w.clock)
from app.research.candidates import monitor as OPS      # noqa: E402
ops_path = root / "ops.sqlite"
OPS.OpsStore(create_engine(f"sqlite:///{ops_path}", poolclass=NullPool), w.clock, ops_path.with_suffix(".checkpoint.json")).upgrade()
os.environ.update(TR_REPLAY_FIXTURE_MODE="1", TR_ARCHIVE_DB_PATH=str(w.root.parent / "archive.sqlite"), TR_ARCHIVE_ROOT=str(w.root), TR_LAB_FIXTURE_MODE="1", TR_LAB_DB_PATH=str(lab.database),
                  TR_CANDIDATE_MODELS_FIXTURE_MODE="1", TR_CANDIDATE_OPS_DB_PATH=str(ops_path))
mp = MonkeyPatch()
import app.research.archive as archive_module               # noqa: E402
from app.research.lab import registry as lab_registry       # noqa: E402
original = archive_module.ArchiveStore.__init__
mp.setattr(archive_module.ArchiveStore, "__init__", lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: w.clock.now), fault))
lab_original = lab_registry.LabStore.__init__
mp.setattr(lab_registry.LabStore, "__init__", lambda self, e, clock=None: lab_original(self, e, clock or (lambda: w.clock.now)))
import uvicorn                                              # noqa: E402
from tests.ops_fixture import activate_fixture
activate_fixture(root)
from app.main import app                                    # noqa: E402

uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
