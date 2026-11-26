"""The requirements matrix may not over-claim: statuses are from the fixed vocabulary, ids are unique, every REAL_INTEGRATED_AND_VERIFIED row names evidence files that exist, and no fixture-only
or blocked row is described as verified."""
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
M = json.loads((REPO / "docs" / "requirements-matrix.json").read_text())


def test_matrix_is_well_formed_and_every_verified_row_has_existing_evidence():
    ids = [r["id"] for r in M["requirements"]]
    assert len(ids) == len(set(ids)) and len(ids) >= 30
    for r in M["requirements"]:
        assert r["status"] in M["statuses"], r["id"]
        assert r["requirement"] and r["gap"] and r["next_action"]
        if r["status"] == "REAL_INTEGRATED_AND_VERIFIED":
            assert r["evidence"], f"{r['id']} is marked verified without evidence"
        for e in r["evidence"]:
            assert (REPO / e).exists(), f"{r['id']}: evidence path missing: {e}"


def test_nothing_fixture_only_or_blocked_is_marked_verified():
    for r in M["requirements"]:
        if r["status"] == "REAL_INTEGRATED_AND_VERIFIED":
            assert "fixture" not in r["gap"].lower() or "not" in r["gap"].lower(), r["id"]
    blocked = {r["id"] for r in M["requirements"] if r["status"].startswith("BLOCKED")}
    assert {"P10", "P11", "P12", "P17", "P19-news"} <= blocked, "news, financials, macro and events must stay visibly blocked until real inputs exist"
    live = next(r for r in M["requirements"] if r["id"] == "P19-live")
    assert live["status"] == "PARTIALLY_FUNCTIONAL" and "Live-verified" in live["gap"] and "not measured" in live["gap"].lower() and "not re-run" in live["gap"].lower(), "the live copilot is claimed only as far as it was actually exercised"
