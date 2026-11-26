"""Live full-stack server for the P15 browser test: a disposable synthetic archive behind the real FastAPI app on loopback. No provider, scan or scheduler. Argument 1: port."""
import os
import sys
import tempfile
from pathlib import Path

from tests.p15_world import rich_world

root = Path(tempfile.mkdtemp(prefix="tr-p15-live-"))
w = rich_world(root)
os.environ.update({"TR_REPLAY_FIXTURE_MODE": "1", "TR_ARCHIVE_DB_PATH": str(w.root.parent / "archive.sqlite"), "TR_ARCHIVE_ROOT": str(w.root)})

import uvicorn                     # noqa: E402
from tests.ops_fixture import activate_fixture
activate_fixture(root)
from app.main import app           # noqa: E402

uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
