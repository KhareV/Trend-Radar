"""Opus red-team boundary probes (scratch only)."""
import asyncio, os
import httpx
import pytest
from tests.p20_world import make_world


def _send(app, method, path, *, client=("203.0.113.9", 4444), headers=None, json=None):
    async def go():
        transport = httpx.ASGITransport(app=app, client=client)
        async with httpx.AsyncClient(transport=transport, base_url="http://evil.example:8000") as c:
            return await c.request(method, path, headers=headers or {}, json=json)
    return asyncio.run(go())


def test_B1_ai_enabled_whitespace_bypasses_boundary(tmp_path, monkeypatch):
    world = make_world(tmp_path / "w", monkeypatch)
    app = world.app
    hdr = {"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"}
    # Baseline: canonical value -> boundary enforces checks on a public peer.
    monkeypatch.setenv("AI_ENABLED", "true")
    r0 = _send(app, "GET", "/api/v2/assistant/capabilities", headers=hdr)
    print("PROBE B1 baseline AI_ENABLED='true' public peer:", r0.status_code, r0.text[:120])
    for v in (" true", "true ", "TRUE\t", "1 "):
        monkeypatch.setenv("AI_ENABLED", v)
        r = _send(app, "GET", "/api/v2/assistant/capabilities", headers=hdr)
        print(f"PROBE B1 AI_ENABLED={v!r} public peer, no capability, evil Host/Origin:", r.status_code, r.text[:160])
    monkeypatch.setenv("AI_ENABLED", " true")
    r = _send(app, "GET", "/api/v2/assistant/usage", headers=hdr)
    print("PROBE B1 usage:", r.status_code, r.text[:200])
    r = _send(app, "POST", "/api/v2/assistant/plan", headers={**hdr}, json={"question": "x"})
    print("PROBE B1 plan POST:", r.status_code, r.text[:200])


def test_B2_misc_paths(tmp_path, monkeypatch):
    world = make_world(tmp_path / "w", monkeypatch)
    app = world.app
    cap = world.cfg.capability
    loc = ("127.0.0.1", 5555)
    good = {"X-TR-Ops-Fixture": cap, "Host": "127.0.0.1:8000"}
    cases = [
        ("GET", "/api/v2/ops/health", ("::ffff:127.0.0.1", 1), good),
        ("GET", "/api/v2/ops/health", ("0.0.0.0", 1), good),
        ("GET", "/api/v2/ops/health", loc, {**good, "Host": "localhost.:8000"}),
        ("GET", "/api/v2/ops/health", loc, {**good, "X-Forwarded-Host": "evil.example"}),
        ("GET", "/api/v2/ops/health", loc, {**good, "X-HTTP-Method-Override": "DELETE"}),
        ("GET", "/api/v2/%2561ssistant/capabilities", loc, {"Host": "127.0.0.1:8000"}),
        ("GET", "/api/v2/ops/%ff", loc, good),
        ("GET", "/api/v2/ops/health", None, good),
    ]
    for m, p, c, h in cases:
        try:
            r = _send(app, m, p, client=c, headers=h)
            print("PROBE B2", m, p, c, {k: v for k, v in h.items() if k != "X-TR-Ops-Fixture"}, "->", r.status_code, r.text[:100])
        except Exception as e:
            print("PROBE B2", m, p, c, "EXC", type(e).__name__, e)
