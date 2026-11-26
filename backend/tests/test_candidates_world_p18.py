from datetime import datetime, timezone

import pytest

from app.research.lab.pit import LabData
from tests import p15_world as W
from tests.p18_world import candidate_world


def data(w, source="PIT_FACTORS"):
    return LabData(w.store, archive_as_of=w.archive_as_of, universe_id="U_P18", benchmark_id="BENCH:P18", signal_source=source, saved_method_id=None)


def hashes(w):
    return sorted((r["kind"], r["content_hash"]) for kind in ("SESSIONS", "SECURITY_MASTER", "UNIVERSE_MEMBERSHIP", "PRICE_BARS", "BENCHMARK_BARS", "CORPORATE_ACTIONS", "PIT_SECTOR_MEMBERSHIP")
                  for r in w.store.datasets(kind=kind, archive_as_of=w.archive_as_of))


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return candidate_world(tmp_path_factory.mktemp("p18"), missing_factor_sector="SEC3")


def test_world_loads_and_snapshot_ok(world):
    w = world
    assert len(w.names) == 48 and len(w.session_days) == 1000 and w.archive is w.store
    snap = data(w).snapshot(W.close_utc(w.session_days[400]) + __import__("datetime").timedelta(minutes=60))
    assert snap.state == "OK" and len(snap.members) == 48
    valid = [l for l, v in snap.leaves.items() if v.get("factor:momentum_12_1") is not None]
    assert len(valid) >= 30
    spec = w.spec_dict()
    assert spec["baseline"]["legacy"] == "NONE" and spec["split_plan"]["test_sessions"] == 300


def test_missing_factor_sector_has_missing_factors(world):
    w = world
    snap = data(w).snapshot(W.close_utc(w.session_days[350]) + __import__("datetime").timedelta(minutes=60))
    miss = [w.ids[n] for n in w.names if w.sector_of[n] == "SEC3"]
    assert miss and all(snap.leaves[l].get("factor:momentum_12_1") is None for l in miss)
    assert any(snap.leaves[w.ids[n]].get("factor:momentum_12_1") is not None for n in w.names if w.sector_of[n] != "SEC3")


def test_same_seed_same_hashes_and_signal_changes_only_drift(tmp_path):
    a = candidate_world(tmp_path / "a", listings=12, sessions=300)
    b = candidate_world(tmp_path / "b", listings=12, sessions=300)
    c = candidate_world(tmp_path / "c", listings=12, sessions=300, signal=2.0)
    assert hashes(a) == hashes(b)
    ha, hc = dict(hashes(a)), dict(hashes(c))
    assert ha["PRICE_BARS"] != hc["PRICE_BARS"]
    for kind in ("SESSIONS", "SECURITY_MASTER", "UNIVERSE_MEMBERSHIP", "PIT_SECTOR_MEMBERSHIP"):
        assert ha[kind] == hc[kind]


def test_saved_generations_present(tmp_path):
    w = candidate_world(tmp_path, listings=12, sessions=300, saved_every=50, saved_from=100)
    refs = [r for rows in data(w).view.refs.values() for r in rows if r["kind"] == "SAVED_OBSERVATIONS"]
    assert len(refs) == len(w.saved_sessions) == 4
    assert w.spec_dict()["adoption"]["require_legacy_comparison"] is True
    late = candidate_world(tmp_path / "late", listings=12, sessions=300, late_sector_listing=("L03", 200))
    assert late.spec_dict(title="x")["title"] == "x"
