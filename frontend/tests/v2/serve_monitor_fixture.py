"""Live full-stack server for the P14 browser test: a disposable synthetic world behind the real FastAPI app on loopback. No provider, scan or scheduler.

The generations are published BEFORE the user creates any rule, so the first evaluation sees a genuine 40 -> 60 crossing for NSE:AAA; a dated catalyst and an
official event for its issuer exist, as does an unverified report about another issuer. Argument 1: port.
"""
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.p14_world import build_world, seed_rich

root = Path(tempfile.mkdtemp(prefix="tr-p14-live-"))
env = build_world(root, controlled_clock=False)
# The live server's present is the real present: the fixture default (2026-11-01) would make every ingested document "known" at a fixed past instant that
# leaves the page's default 7-day digest window one week later, so the test would expire.  Same offset the controlled P14 world uses (now - 30 minutes).
present = datetime.now(timezone.utc)
env.ctx.clock.now = present - timedelta(minutes=30)
today = present.date()
# the same offsets the fixture timeline has (catalyst +9 days, official event -2, report -3), relative to this world's present
seed_rich(env, earn_date=(today + timedelta(days=9)).isoformat(), div_date=(today - timedelta(days=2)).isoformat(), rumour_date=(today - timedelta(days=3)).isoformat())

import uvicorn                     # noqa: E402
from tests.ops_fixture import activate_fixture
activate_fixture(root)
from app.main import app           # noqa: E402

uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
