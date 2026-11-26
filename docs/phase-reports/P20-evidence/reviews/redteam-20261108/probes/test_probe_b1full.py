import asyncio
import httpx
from tests.p20_world import make_world


def _send(app, method, path, *, json=None, headers=None):
    async def go():
        t = httpx.ASGITransport(app=app, client=("203.0.113.9", 4444))
        async with httpx.AsyncClient(transport=t, base_url="http://rebind.evil.example:8000") as c:
            return await c.request(method, path, json=json, headers={"Origin": "http://rebind.evil.example:8000", **(headers or {})})
    return asyncio.run(go())


def test_B1_full_chain(tmp_path, monkeypatch):
    world = make_world(tmp_path / "w", monkeypatch)
    for mode in ("DISPOSABLE_FIXTURE", None, "PRODUCTION"):
        if mode is None:
            monkeypatch.delenv("TR_OPS_AUTH_MODE", raising=False)
        else:
            monkeypatch.setenv("TR_OPS_AUTH_MODE", mode)
        monkeypatch.setenv("AI_ENABLED", "true")
        ctl = _send(world.app, "POST", "/api/v2/assistant/plan", json={"question": "What changed for the leaders?", "mode": "INVESTIGATE", "consent_flags": {"ai_processing": True, "workspace_alerts": False, "retain_session": True}})
        monkeypatch.setenv("AI_ENABLED", "true ")
        p = _send(world.app, "POST", "/api/v2/assistant/plan", json={"question": "What changed for the leaders?", "mode": "INVESTIGATE", "consent_flags": {"ai_processing": True, "workspace_alerts": False, "retain_session": True}})
        print(f"PROBE B1F auth_mode={mode!r} control(AI_ENABLED='true')={ctl.status_code} {ctl.text[:80]} | bypass(AI_ENABLED='true ')={p.status_code}")
        if p.status_code == 200:
            plan = p.json()
            a = _send(world.app, "POST", "/api/v2/assistant/answer", json={"session_id": plan["session_id"], "plan_id": plan["plan_id"]})
            print("   answer:", a.status_code, a.text[:220].replace("\n", " "))
            d = _send(world.app, "DELETE", f"/api/v2/assistant/sessions/{plan['session_id']}")
            print("   delete session:", d.status_code, d.text[:100])
