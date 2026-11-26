"""Actual P20 FastAPI on a disposable 601-listing synthetic world, loopback only."""
import sys
from pathlib import Path

import uvicorn
from tests.p20_world import build_live

root = Path(sys.argv[1])
app = build_live(root, population=601)
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[2]), log_level="warning", access_log=False)
