"""Cross-language P14 fixtures: REAL backend responses from a disposable synthetic world. No provider, scan or scheduler; the network is blocked."""
import json
import socket
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

root = Path(sys.argv[1])
def blocked(*args, **kwargs):
    raise AssertionError("P14 fixtures cannot reach a network")
socket.socket.connect = blocked
socket.create_connection = blocked

from tests.ops_fixture import ops_client
from fastapi.testclient import TestClient                         # noqa: E402
from app.main import app                                          # noqa: E402
import app.api.monitoring_routes as routes                        # noqa: E402
import app.monitoring.service as service                          # noqa: E402
import app.monitoring.store as store_module                       # noqa: E402
from tests.p14_world import build_world, seed_rich                # noqa: E402
from tests.p14_fixture import KEY, rights_with                    # noqa: E402

env = build_world(root, controlled_clock=True)
real = store_module.configured_store
def configured():
    result = real()
    result.clock = env.clock
    return result
service.configured_store = configured
routes.configured_store = configured
env.client = ops_client(app, root)
H = {"X-TR-Workspace": KEY}
WATCH = [{"watchlist_id": "w1", "listing_ids": ["NSE:AAA", "NSE:BBB", "NSE:CCC"]}]
out = {}

env.publish("w0", 290, scores={"NSE:AAA": 40, "NSE:BBB": 52, "NSE:CCC": 50})
env.publish("w1", 291, scores={"NSE:AAA": 60, "NSE:BBB": 52, "NSE:CCC": 71})
rules = [env.rule("cross", {"kind": "LEVEL", "metric": "composite_score", "op": "GTE", "level": 50}, listings=("NSE:AAA", "NSE:BBB")),
         env.rule("catalyst", {"kind": "CATALYST_WITHIN", "days": 30}, listings=("NSE:AAA",)),
         env.rule("event", {"kind": "CONTEXT_EVENT"}, listings=("NSE:AAA",)),
         env.rule("tech-only", {"kind": "SCORE_CHANGE", "metric": "composite_score", "direction": "IMPROVE", "min_abs_change": 5}, listings=("NSE:CCC",))]
out["rules_put"] = env.client.put("/api/v2/monitor/rules", json={"rules": rules}, headers=H).json()
env.tick(hours=1)
env.schedule("earn", "2026-11-10")
env.schedule("div", "2026-10-30", body="The Board of Directors recommended a dividend of Rs. 5.50 per equity share for the financial year ended 31 March 2026.")
env.schedule("wire", "2026-10-30", authority="synthetic_news", body="The Board of Directors recommended a dividend of Rs. 5.50 per equity share for the financial year ended 31 March 2026.")
env.schedule("rumour", "2026-10-29", authority="synthetic_news", refs=(("ISIN", "INE009A01021"),), body="Sources say the company agreed to acquire a 26% stake in a supplier on 29 October 2026.")
env.tick(minutes=5)
out["capabilities"] = env.client.get("/api/v2/monitor/capabilities").json()
out["evaluate"] = env.client.post("/api/v2/monitor/evaluate", json={"watchlists": WATCH}, headers=H).json()
out["evaluate_again"] = env.client.post("/api/v2/monitor/evaluate", json={"watchlists": WATCH}, headers=H).json()
out["alerts"] = env.client.get("/api/v2/monitor/alerts", headers=H).json()
first = out["alerts"]["alerts"][0]["alert_id"]
out["alert_detail"] = env.client.get(f"/api/v2/monitor/alerts/{first}", headers=H).json()
out["catalysts"] = env.client.get("/api/v2/monitor/catalysts", params={"listing_ids": "NSE:AAA,NSE:CCC"}).json()
out["digest"] = env.client.post("/api/v2/monitor/digest", json={"watchlists": WATCH, "since": "2026-10-01T00:00:00Z"}).json()
out["digest_empty"] = env.client.post("/api/v2/monitor/digest", json={"watchlists": WATCH, "since": "2030-01-01T00:00:00Z"}).json()
out["consent_before"] = env.client.get("/api/v2/monitor/consent", headers=H).json()
out["consent_granted"] = env.client.put("/api/v2/monitor/consent", json={"channel": "EMAIL", "state": "GRANTED", "destination": "alice@example.invalid"}, headers=H).json()
out["consent_after"] = env.client.get("/api/v2/monitor/consent", headers=H).json()
env.tick(hours=1)
env.schedule("earn", "2026-11-14", body="The Board of Directors will meet on 14 November 2026 to consider the unaudited financial results for the quarter ended 30 September 2026.")
env.tick(minutes=5)
out["evaluate_reschedule"] = env.client.post("/api/v2/monitor/evaluate", json={"watchlists": WATCH}, headers=H).json()
out["alerts_after_reschedule"] = env.client.get("/api/v2/monitor/alerts", headers=H).json()
env.ctx.set_rights(rights_with(env.ctx.base.registry, drop_display=True))
out["alerts_rights_withheld"] = env.client.get("/api/v2/monitor/alerts", headers=H).json()
out["catalysts_rights_withheld"] = env.client.get("/api/v2/monitor/catalysts", params={"listing_ids": "NSE:AAA"}).json()
out["leaderboard"] = env.client.get("/api/v2/serving/leaderboard", params={"limit": 1000}).json()
(root / "p14.json").write_text(json.dumps(out))
print(json.dumps({"alerts": len(out["alerts"]["alerts"]), "catalysts": len(out["catalysts"]["catalysts"]), "digest": len(out["digest"]["items"])}))
