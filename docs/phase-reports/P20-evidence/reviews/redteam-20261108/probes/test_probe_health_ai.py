from tests.p20_world import make_world

def test_H1(tmp_path, monkeypatch):
    world = make_world(tmp_path / "w", monkeypatch)
    monkeypatch.setenv("AI_ENABLED", " true")
    h = world.client.get("/api/v2/ops/health").json()
    a = [c for c in h["components"] if c["component"] == "assistant"][0]
    cap = world.client.get("/api/v2/assistant/capabilities")
    print("PROBE H1 health assistant:", a["status"], a["reason"], "| actual assistant capabilities:", cap.status_code, cap.json().get("state"))
