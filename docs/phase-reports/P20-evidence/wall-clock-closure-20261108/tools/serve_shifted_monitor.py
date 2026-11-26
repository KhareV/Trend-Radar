import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, "/Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/backend")
from tests.p14_world import build_world, seed_rich
root = Path(tempfile.mkdtemp(prefix="tr-p14-live-shifted-"))
from datetime import datetime, timedelta, timezone
OFF = float(os.environ.get('TR_SIM_OFFSET_S', '0'))
env = build_world(root, controlled_clock=False)
present = datetime.now(timezone.utc) + timedelta(seconds=OFF)        # the run happens at the later date
env.ctx.clock.now = present - timedelta(minutes=30)
today = present.date()
seed_rich(env, earn_date=(today + timedelta(days=9)).isoformat(), div_date=(today - timedelta(days=2)).isoformat(), rumour_date=(today - timedelta(days=3)).isoformat())
import uvicorn
from tests.ops_fixture import activate_fixture
activate_fixture(root)
from app.main import app
import tr_shift
tr_shift._install()                    # shift the application clocks AFTER the world was built on the real clock
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
