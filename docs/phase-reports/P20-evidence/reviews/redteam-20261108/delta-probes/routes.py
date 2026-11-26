import os, sys
sys.dont_write_bytecode=True
os.environ["AUTO_SCAN_ON_STARTUP"]="false"; os.environ["DISABLE_SCHEDULER"]="1"
sys.path.insert(0,"/Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/backend")
from app.main import app
from app.ops.security import _feature_disabled
def walk(rs):
    for r in rs:
        if hasattr(r,"original_router"):
            yield from walk(r.original_router.routes)
        elif getattr(r,"path",None): yield r
for r in sorted(walk(app.routes), key=lambda r:r.path):
    p=r.path
    print(p, sorted(r.methods or []), "BOUNDARY_DISABLED_PASS" if _feature_disabled(p.casefold()) else "-")
