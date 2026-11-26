import asyncio, httpx, logging
from tests.p20_world import make_world

def test_PATH(tmp_path, monkeypatch, caplog):
    world = make_world(tmp_path / "w", monkeypatch)
    async def go(p):
        t = httpx.ASGITransport(app=world.app, client=("127.0.0.1", 1))
        async with httpx.AsyncClient(transport=t, base_url="http://127.0.0.1:8000") as c:
            return await c.get(p)
    with caplog.at_level(logging.ERROR):
        r = asyncio.run(go("/api/v2/ops/%25ff"))
    print("PROBE PATH %25ff ->", r.status_code, r.text, "| logged:", [m.getMessage() for m in caplog.records][-1:] )
