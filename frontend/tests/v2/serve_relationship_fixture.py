"""Live full-stack fixture server for the P13 browser test: seeds a DISPOSABLE context store, then serves the real FastAPI app on loopback.

No provider, scan or scheduler runs; the data is the synthetic P13 fixture. Argument 1: port.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.update({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1"})
root = Path(tempfile.mkdtemp(prefix="tr-p13-live-"))
os.environ["TR_CONTEXT_FIXTURE_MODE"] = "1"
os.environ["TR_CONTEXT_DB_PATH"] = str(root / "context.db")
os.environ["TR_CONTEXT_BLOB_ROOT"] = str(root / "blobs")

from tests.p11_fixture import make_env11                      # noqa: E402
from tests.p13_fixture import seed_relationships              # noqa: E402

from tests.p19_world import fixture_retention                  # noqa: E402

env = make_env11(root)
# The synthetic sources retain documents for 30 days from ingest (fixture time 2026-11-01), so with the production default the sourced passage this live
# world exists to show would be withheld from 2026-12-01.  Documented fixture horizon, as in the shared P19/P20 worlds; the 30-day rule itself is
# asserted before / at / after its boundary in backend/tests/test_assistant_clock_independence_p19.py and test_context_p10.py.
with fixture_retention():
    seed_relationships(env)
env.engine.dispose()

import uvicorn                                                # noqa: E402
from tests.ops_fixture import activate_fixture
activate_fixture(root)
from app.main import app                                      # noqa: E402

uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
