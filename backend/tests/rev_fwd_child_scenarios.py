"""Child-process scenarios for test_rev_fwd.py: HOME is a temporary directory, the roster/panel, the Yahoo snapshot and the calendar are fakes."""
import datetime as dt, json, sys, types
from pathlib import Path
import numpy as np, pandas as pd
ROOT, T = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(ROOT / "backend")); sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome
assert str(trhome.research()).startswith(str(T))
import analyst_snapshot as AS, liquid250_benchmark_20261125 as L, range_iv_shadow as RV, rev_fwd as RF
import app.forecast.hindcast as H
from app.forecast import pitroster as PR
RF.REG = T / "prereg.json"; RF.EXCH.mkdir(parents=True, exist_ok=True)
res = {}
def check(n, ok, d=""): res[n] = [bool(ok), str(d)]
N = 6; state = {"dates": None}
INFO = [{"ident": 10 + a, "symbols": [f"S{a}"]} for a in range(N)]
L.ctx = lambda: {"bp": types.SimpleNamespace(dates=tuple(state["dates"]), close=np.ones((N, len(state["dates"])))), "V": np.ones((N, len(state["dates"]))), "row_of": np.arange(N), "info": INFO}
PR.roster_at = lambda V, i, liquid_top=250, min_observed=120: {"members": np.arange(N)}
def fake_snapshot(origin, symbols_from=None):
    d = AS.OUT / origin; d.mkdir(parents=True, exist_ok=True); man = {}
    for k, s in enumerate(json.loads(Path(symbols_from).read_text())):
        n = 0 if s == "S5" else 5                                     # S5: no analysts -> UNSCORED, never zero
        rec = {"symbol": s, "eps_trend": [{"period": "0y", "current": 10 + k, "30daysAgo": 10}], "eps_revisions": [{"period": "0y", "upLast30days": k, "downLast30days": 1}],
               "earnings_estimate": [{"period": "0y", "numberOfAnalysts": n}], "recommendations": [{"period": "0m", "strongBuy": k, "buy": 1, "hold": 1, "sell": 0, "strongSell": 0},
               {"period": "-1m", "strongBuy": 0, "buy": 1, "hold": 1, "sell": 0, "strongSell": 0}]}
        (d / f"{s}.json").write_text(json.dumps(rec)); man[s] = {"state": "ok", "sha256": "x", "fetched_utc": FakeDT.NOW.isoformat()}
    (d / "manifest.json").write_text(json.dumps(man))
AS.snapshot = fake_snapshot
class FakeDT(dt.datetime):
    NOW = dt.datetime(2026, 11, 25, 12, tzinfo=dt.timezone.utc)
    @classmethod
    def now(cls, tz=None): return cls.NOW
RF.dt = types.SimpleNamespace(datetime=FakeDT, date=dt.date, timezone=dt.timezone, timedelta=dt.timedelta)
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
def emit_for(o, now, file=True):
    state["dates"] = [d.isoformat() for d in pd.bdate_range("2026-11-02", o).date]
    if file: (RF.EXCH / f"{o}.zip").write_bytes(b"x")
    FakeDT.NOW = dt.datetime.fromisoformat(now).replace(tzinfo=IST).astimezone(dt.timezone.utc)
    return RF.emit()
def bodies(n="predictions.ndjson"):
    p = RF.OUT / n
    return [json.loads(x)["body"] for x in p.read_text().splitlines() if x.strip()] if p.exists() else []
RF.register(); check("registration hash verifies", RF.registration()["sha256"])
r = emit_for("2026-11-27", "2026-11-28T10:00:00"); check("Friday before the next open -> PROSPECTIVE", r.get("grade") == "PROSPECTIVE", r)
b = [x for x in bodies() if x.get("kind") == "FORECAST"]
check("name without analysts recorded UNSCORED with no score (never zero)", any(x["symbol"] == "S5" and x["state"] == "UNSCORED" and x["rev"] is None for x in b))
sc = [x for x in b if x["state"] == "SCORED"]
check("scores are within-origin percentile means in (0, 1]; higher revision -> higher score", len(sc) == 5 and sc[-1]["rev"] > sc[0]["rev"] and all(0 < x["rev"] <= 1 for x in sc))
check("same origin refused", emit_for("2026-11-27", "2026-11-29T10:00:00").get("records_written") == 0)
check("midweek -> PILOT", emit_for("2026-12-02", "2026-12-02T20:00:00").get("grade") == "PILOT")
check("written after Monday 09:15 -> LATE", emit_for("2026-12-04", "2026-12-07T10:00:00").get("grade") == "LATE")
check("stale panel refused", "STALE" in emit_for("2026-12-11", "2026-12-19T10:00:00").get("reason", ""))
check("missing exchange file refused", "not held" in emit_for("2026-12-18", "2026-12-19T10:00:00", file=False).get("reason", ""))
with RF.run_lock() as g:
    check("concurrent run refused", g and emit_for("2026-12-18", "2026-12-19T10:00:00").get("reason") == "LOCKED")
RV.cm_frame = lambda s: pd.DataFrame({"open": [100.0] * N, "close": [101.0] * N}, index=[f"S{a}" for a in range(N)])
RV.share_effect = lambda sym, e, x: (1.0, False)
c0 = RF.score()
check("nothing scored before the exit file is held", not any(x["origin"] == "2026-11-27" for x in bodies("outcomes.ndjson")), c0)
pr = [x for x in bodies() if x.get("origin") == "2026-11-27" and x.get("kind") == "FORECAST"][0]
(RF.EXCH / f"{pr['entry_session']}.zip").write_bytes(b"x"); (RF.EXCH / f"{pr['exit_session']}.zip").write_bytes(b"x")
RF.score(); outs = [x for x in bodies("outcomes.ndjson") if x["origin"] == "2026-11-27"]
check("matured scoring covers SCORED names only (UNSCORED never scored)", len(outs) == 5 and all(x["symbol"] != "S5" for x in outs))
check("status counts only", set(RF.status()) == {"complete_issues", "counted_origins", "needed", "outcomes_recorded", "evaluation"})
ok1 = H.verify_ledger(RF.OUT / "predictions.ndjson")[0]; ok2 = H.verify_ledger(RF.OUT / "outcomes.ndjson")[0]
check("hash chains verify", ok1 and ok2)
print(json.dumps(res))
