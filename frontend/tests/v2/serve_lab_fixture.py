"""Live full-stack server for the P16 browser test: a disposable synthetic archive and an empty experiment registry behind the real FastAPI app on loopback. No provider, scan or scheduler. Argument 1: port."""
import os
import sys
import tempfile
from pathlib import Path

from tests import p16_world as P

root = Path(tempfile.mkdtemp(prefix="tr-p16-live-"))
w = P.lab_world(root)
P.lab_store(root / "lab", w.clock)
os.environ.update({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1", "SQLITE_DB_PATH": str(root / "legacy.sqlite")})      # never start a scan or a scheduler, whatever the caller's shell says
os.environ.update({"TR_REPLAY_FIXTURE_MODE": "1", "TR_ARCHIVE_DB_PATH": str(w.root.parent / "archive.sqlite"), "TR_ARCHIVE_ROOT": str(w.root),
                   "TR_LAB_FIXTURE_MODE": "1", "TR_LAB_DB_PATH": str(root / "lab" / "lab.sqlite")}) 

import app.research.archive as archive_module        # noqa: E402
from app.research.lab import registry as lab_registry   # noqa: E402
original = archive_module.ArchiveStore.__init__
archive_module.ArchiveStore.__init__ = lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: w.clock.now), fault)
lab_original = lab_registry.LabStore.__init__
lab_registry.LabStore.__init__ = lambda self, e, clock=None: lab_original(self, e, clock or (lambda: w.clock.now))

import uvicorn                     # noqa: E402
from tests.ops_fixture import activate_fixture
activate_fixture(root)
from app.main import app           # noqa: E402

uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
