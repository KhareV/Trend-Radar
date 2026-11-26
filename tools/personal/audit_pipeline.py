#!/usr/bin/env python3
"""Runs the leakage audit (backend/app/forecast/leakage_audit.py) on the REAL research panel and the production feature code: future data after a cut is poisoned and every feature at or before the cut must be unchanged;
placebo and planted-leak checks use the real 20-session labels. Writes private-data/research/v9/audit-pipeline.json. Local files only."""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import leakage_audit as LA     # noqa: E402
from app.forecast import panelfeat as PF         # noqa: E402
from app.forecast import riskfeat as RF          # noqa: E402
from long_run import BASE, load_all              # noqa: E402

p, _ = load_all(BASE / "history-max")
D = len(p.dates)
cut = D - 400


def risk_features(q):
    r = RF.daily_log_returns(q.close)
    f = RF.features(q, r)
    return {k: f[k] for k in (*RF.FEATURES, "l1")}


def rank_features(q):
    f = PF.compute(q)
    return {k: v for k, v in f["X"].items()} if isinstance(f, dict) and "X" in f else {}


H = 20
y = np.full(p.close.shape, np.nan)
y[:, : D - H - 1] = p.close[:, H + 1: D] / p.close[:, 1: D - H] - 1.0          # close(t+1) -> close(t+1+H)
mask = np.isfinite(p.close)
origins = list(range(300, D - H - 2, 5))
mom = np.full(p.close.shape, np.nan)
mom[:, 63:] = p.close[:, 63:] / p.close[:, :-63] - 1.0
train = [s for s in origins if s + H + 2 <= cut]
out = {"cut_session": p.dates[cut], "sessions": D}
out["risk_features"] = LA.run_audit(risk_features, p, cut, train, cut, H, mom, y, mask, origins)
f = PF.compute(p)
out["rank_features_available"] = list(f.keys()) if isinstance(f, dict) else str(type(f))
rf = LA.check_causality(lambda q: {k: np.asarray(v) for k, v in PF.compute(q)["X"].items()} if "X" in PF.compute(q) else {}, p, cut) if isinstance(f, dict) and "X" in f else {"check": "causality", "status": "NOT_RUN", "why": "feature container has no 'X'"}
out["rank_features_causality"] = rf
Path(BASE / "v9/audit-pipeline.json").write_text(json.dumps(out, indent=1, default=str))
print(json.dumps({k: (v["status"] if isinstance(v, dict) and "status" in v else v) for k, v in out.items()}, indent=1)[:900])
print("risk audit failed:", out["risk_features"]["failed"], "not_run:", out["risk_features"]["not_run"])
for r in out["risk_features"]["results"]:
    print(r["check"], r["status"], {k: v for k, v in r.items() if k not in ("check", "status", "why")})
