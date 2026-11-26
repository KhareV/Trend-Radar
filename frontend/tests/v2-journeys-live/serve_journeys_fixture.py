"""P21 cross-product journey server: ONE real FastAPI app on loopback over disposable synthetic worlds.

* the accepted P01-P14 composition (market, screens, evidence, context, relationships, monitor) with the assistant OFF, plus the P20 operations surface
* the P15 synthetic archive and P16 research laboratory, with one experiment already registered, locked, searched and evaluated once

No provider, scan, scheduler, notification or network call. The research archive is its own synthetic world: its listing ids are not the screen world's
(cross-world identity continuity is therefore NOT exercised here; see docs/phase-reports/P21.md). Argument 1: disposable root. Argument 2: port."""
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])
os.environ.update(AUTO_SCAN_ON_STARTUP="false", DISABLE_SCHEDULER="1")
for k in ("AI_ENABLED", "TR_ASSISTANT_FIXTURE_MODE"):
    os.environ.pop(k, None)

from tests import p16_world as P                                    # noqa: E402
from tests import p15_world as PW                                   # noqa: E402

workspace = root / "screen"          # every store must live inside the fixture workspace or the boundary refuses it (FIXTURE_STORE_OUTSIDE_WORKSPACE)
w = P.lab_world(workspace / "research")
lab = P.lab_store(workspace / "research" / "lab", w.clock)
os.environ.update({"TR_REPLAY_FIXTURE_MODE": "1", "TR_ARCHIVE_DB_PATH": str(w.root.parent / "archive.sqlite"), "TR_ARCHIVE_ROOT": str(w.root),
                   "TR_LAB_FIXTURE_MODE": "1", "TR_LAB_DB_PATH": str(lab.database)})
import app.research.archive as archive_module                      # noqa: E402
from app.research.lab import registry as lab_registry              # noqa: E402
from app.research.lab import service as S                          # noqa: E402
from app.research.lab.contracts import ExperimentSpec              # noqa: E402
original = archive_module.ArchiveStore.__init__
archive_module.ArchiveStore.__init__ = lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: w.clock.now), fault)
lab_original = lab_registry.LabStore.__init__
lab_registry.LabStore.__init__ = lambda self, e, clock=None: lab_original(self, e, clock or (lambda: w.clock.now))

eid = S.register(lab, w.store, ExperimentSpec(**P.lab_spec()))["experiment_id"]
S.lock(lab, w.store, eid)
S.search(lab, w.store, eid)
S.run_test(lab, w.store, eid)
(root / "experiment_id.txt").write_text(eid)      # outside the workspace: a test aid, never served

from tests.p20_world import build_live                              # noqa: E402
app = build_live(workspace)

import uvicorn                                                      # noqa: E402
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[2]), log_level="warning", access_log=False)
