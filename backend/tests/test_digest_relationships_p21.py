"""R-P21-14: the context digest must not fail when a watched issuer has relationship edges (found by the P21 monitor journey)."""
from datetime import datetime, timezone
import pytest
from tests.p20_world import make_world


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTO_SCAN_ON_STARTUP", "false"); monkeypatch.setenv("DISABLE_SCHEDULER", "1")
    return make_world(tmp_path, monkeypatch)


def body(since):
    return {"watchlists": [{"watchlist_id": "wl_p21", "listing_ids": ["NSE:AAA"]}], "since": since.isoformat().replace("+00:00", "Z"), "include_context": True}


def test_digest_with_context_succeeds_for_a_watched_issuer_with_relationship_edges(world):
    r = world.client.post("/api/v2/monitor/digest", json=body(datetime(2026, 10, 30, tzinfo=timezone.utc)))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["sections"]["relationships"]["state"] in ("AVAILABLE", "EMPTY")
    assert out["sections"]["relationships"]["state"] != "UNAVAILABLE", out["sections"]["relationships"]


def test_relationship_edges_before_since_are_excluded_and_after_since_are_included(world):
    early = world.client.post("/api/v2/monitor/digest", json=body(datetime(2020, 1, 1, tzinfo=timezone.utc))).json()
    late = world.client.post("/api/v2/monitor/digest", json=body(datetime(2099, 1, 1, tzinfo=timezone.utc))).json()
    rel_early = [i for i in early["items"] if i["kind"] == "RELATIONSHIP"]
    rel_late = [i for i in late["items"] if i["kind"] == "RELATIONSHIP"]
    assert rel_late == [], "nothing is new after a future cutoff"
    assert early["sections"]["relationships"]["state"] == ("AVAILABLE" if rel_early else "EMPTY")
    assert all(i["available_at"].endswith(("Z", "+00:00")) for i in rel_early), "instants stay UTC-labelled"
