"""OWNER_PERSONAL_LOCAL: the owner's own saved scan as a v2 generation. Default-deny unless the personal workstation switch is on; never mixed with synthetic data."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from app.scans.generations import GenerationError, GenerationStore
from app.scans.rights import rights_allowed
from app.serving.service import ServingError, leaderboard, status
from app.serving.snapshot import build_snapshot, read_snapshot

PERSONAL, SYNTH = "OWNER_PERSONAL_LOCAL", "SYNTHETIC_ONLY"


@pytest.fixture(autouse=True)
def _grant_state(tmp_path_factory):
    """The owner grant is a verified registry entry, not an environment variable: every test starts without one and registers it explicitly."""
    from app.scans import rights as R
    R.revoke_owner_grant()
    yield
    R.revoke_owner_grant()


def grant_on(tmp_path):
    from app.scans import rights as R
    path = tmp_path / "owner-grant.json"
    path.write_text(json.dumps(R.grant_body("test grant")))
    R.register_owner_grant(path)


def grant_off():
    from app.scans import rights as R
    R.revoke_owner_grant()


def make_store(tmp_path, mode, name="s"):
    engine = create_engine(f"sqlite:///{tmp_path / (name + '.sqlite')}", connect_args={"timeout": 10})
    store = GenerationStore(engine, tmp_path / f"private-{name}", rights_mode=mode)
    store.upgrade()
    return store


def publish(store, mode, listings=("NSE:AAA.NS", "NSE:BBB.NS", "NSE:CCC.NS")):
    run = store.create_run(idempotency_key="k", owner_id="o", universe_revision_id="u", session_date=date(2026, 10, 19), expected_listings=tuple(listings), provider_vintages={})
    store.transition(run, "o", "INGESTING")
    store.transition(run, "o", "CALCULATING")
    for l in listings:
        store.record_member(run, "o", l, "VALID", "OWNER_SAVED_SCAN")
        store.record_factor(run, "o", l, "momentum", "VALID")
    store.transition(run, "o", "STAGING")
    for i, l in enumerate(listings):
        store.stage_payload(run, "o", l, {"listing_id": l, "ticker": l[4:], "name": f"Name {i}", "sector": "Telecommunication", "composite_score": None if i == 2 else 80.0 - i, "last_price": 100.0 + i,
                                          "rs_rank": 99.0 - i, "trend_template_pass": True, "vcp_detected": False, "chart": [{"session_date": "2026-10-19", "close": 100.0 + i}], "rights_mode": mode})
    store.stage_artifact(run, "o", "snapshot.json", b"{}")
    store.validate(run, "o")
    return store.publish(run, "o", expected_pointer_version=store.pin().pointer_version)


def test_the_personal_mode_needs_a_verified_owner_grant(tmp_path):
    grant_off()
    assert rights_allowed(SYNTH) and not rights_allowed(PERSONAL) and not rights_allowed("UNKNOWN") and not rights_allowed(None)
    grant_on(tmp_path)
    assert rights_allowed(PERSONAL) and rights_allowed(SYNTH) and not rights_allowed("UNKNOWN")
    grant_off()
    assert not rights_allowed(PERSONAL)


def test_a_personal_store_cannot_even_be_created_without_the_switch(tmp_path, monkeypatch):
    grant_off()
    with pytest.raises(ValueError):
        make_store(tmp_path, PERSONAL)
    with pytest.raises(ValueError):
        make_store(tmp_path, "UNKNOWN", "u")


def test_a_published_personal_generation_is_served_with_its_own_rights_label_and_blocked_when_the_switch_is_off(tmp_path, monkeypatch):
    grant_on(tmp_path)
    store = make_store(tmp_path, PERSONAL)
    publish(store, PERSONAL)
    reader = GenerationStore(store.engine, store.private_root)          # a default (synthetic-mode) reader: reads must honour what the generation itself says
    page = leaderboard(reader, __import__("app.serving.query", fromlist=["Query"]).Query())
    assert page["rights_mode"] == PERSONAL and page["data"]["total_count"] == 3 and {i["rights_mode"] for i in page["data"]["items"]} == {PERSONAL}
    assert status(reader)["rights_mode"] == PERSONAL and status(reader)["mode"] == "LIVE"
    unscored = [i for i in page["data"]["items"] if i["composite_score"] is None]
    assert len(unscored) == 1, "a stock without a score stays listed with the value missing, nothing is filled in"
    grant_off()
    with pytest.raises(ServingError) as blocked:
        leaderboard(reader, __import__("app.serving.query", fromlist=["Query"]).Query())
    assert blocked.value.code == "RIGHTS_BLOCKED" and blocked.value.status == 403, "without the grant switch the same data is default-denied"
    assert status(reader)["mode"] == "PARTIAL" and status(reader)["reason"] == "RIGHTS_BLOCKED"


def test_payload_rights_must_match_the_store_so_modes_never_mix(tmp_path, monkeypatch):
    grant_on(tmp_path)
    for store_mode, payload_mode, name in ((SYNTH, PERSONAL, "a"), (PERSONAL, SYNTH, "b")):
        store = make_store(tmp_path, store_mode, name)
        with pytest.raises(GenerationError):
            publish(store, payload_mode)


def test_the_private_snapshot_carries_and_verifies_the_personal_rights_mode(tmp_path, monkeypatch):
    grant_on(tmp_path)
    store = make_store(tmp_path, PERSONAL)
    publish(store, PERSONAL)
    build_snapshot(store, tmp_path / "snap")
    manifest, items = read_snapshot(tmp_path / "snap")
    assert manifest["rights_mode"] == PERSONAL and {v for v in manifest["fields"].values()} == {PERSONAL} and len(items) == 3
    grant_off()
    with pytest.raises(Exception):
        read_snapshot(tmp_path / "snap")                                  # default-deny on the snapshot too


def test_the_synthetic_default_is_unchanged(tmp_path, monkeypatch):
    grant_off()
    store = make_store(tmp_path, SYNTH)
    publish(store, SYNTH)
    assert store.status()["rights_mode"] == SYNTH
    assert leaderboard(store, __import__("app.serving.query", fromlist=["Query"]).Query())["rights_mode"] == SYNTH


def test_only_the_serving_surface_may_read_personal_data_every_other_consumer_fails_closed(tmp_path, monkeypatch):
    """Independent-review finding: the rights check used to be process-wide, so any module calling verified() received personal rows while the switch was on."""
    from app.scans.rights import SERVING_MODES, SYNTHETIC_ONLY_MODES
    from app.serving.service import verified
    grant_on(tmp_path)
    store = make_store(tmp_path, PERSONAL)
    pin = publish(store, PERSONAL)
    with pytest.raises(ServingError) as blocked:
        verified(store, pin)                                          # the default: what AI tools, analytics, screening, monitoring, ops and the archive get
    assert blocked.value.code == "RIGHTS_BLOCKED"
    with pytest.raises(ServingError):
        verified(store, pin, modes=SYNTHETIC_ONLY_MODES)
    manifest, items, _ = verified(store, pin, modes=SERVING_MODES)
    assert manifest["rights_mode"] == PERSONAL and len(items) == 3


def test_a_generation_cannot_mix_rights_modes_even_through_two_store_objects(tmp_path, monkeypatch):
    """Independent-review finding: a synthetic store could publish a run into which a personal store had staged a row (and the reverse)."""
    grant_on(tmp_path)
    synth = make_store(tmp_path, SYNTH, "m")
    personal = GenerationStore(synth.engine, tmp_path / "private-m", rights_mode=PERSONAL)
    listings = ("NSE:A", "NSE:B")
    run = synth.create_run(idempotency_key="mix", owner_id="o", universe_revision_id="u", session_date=date(2026, 10, 19), expected_listings=listings, provider_vintages={})
    synth.transition(run, "o", "INGESTING")
    synth.transition(run, "o", "CALCULATING")
    for l in listings:
        synth.record_member(run, "o", l, "VALID", "X")
        synth.record_factor(run, "o", l, "momentum", "VALID")
    synth.transition(run, "o", "STAGING")
    row = {"ticker": "T", "name": None, "sector": None, "composite_score": 1.0, "last_price": 1.0, "rs_rank": 1.0, "trend_template_pass": True, "vcp_detected": False, "chart": []}
    synth.stage_payload(run, "o", "NSE:A", {"listing_id": "NSE:A", "rights_mode": SYNTH, **row})
    personal.stage_payload(run, "o", "NSE:B", {"listing_id": "NSE:B", "rights_mode": PERSONAL, **row})
    synth.stage_artifact(run, "o", "snapshot.json", b"{}")
    with pytest.raises(GenerationError):
        synth.validate(run, "o")




def _scan(tmp_path, rows, index=None, status=None):
    """An exporter folder: leaderboard.json (v1 rows), stocks/<T>.json ({stock, chart}), status.json."""
    src = tmp_path / "scan"
    (src / "stocks").mkdir(parents=True)
    board = []
    for name, d in rows:
        if isinstance(d, dict) and isinstance(d.get("stock"), dict) and isinstance(d["stock"].get("ticker"), str):
            board.append({"ticker": d["stock"]["ticker"], "name": d["stock"].get("name"), "sector": d["stock"].get("sector")})
        (src / "stocks" / f"{name}.json").write_text(d if isinstance(d, str) else json.dumps(d))
    (src / "leaderboard.json").write_text(json.dumps(board))
    (src / "stocks" / "index.json").write_text(json.dumps(index if index is not None else [n for n, _ in rows]))
    (src / "status.json").write_text(json.dumps(status or {"tickers_scanned": len(rows), "last_completed_at": "2026-10-19 10:15:07.903920"}))
    return src


def _stock(ticker, date_="2026-10-19", **kw):
    row = {"ticker": ticker, "name": "N", "sector": "S", "scan_date": date_, "composite_score": 10.0, "last_price": 5.0, "rs_rank": 50.0, "trend_template_pass": 1, "vcp_detected": 0, **kw}
    return {"stock": row, "chart": {"candles": [{"time": date_, "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10}], "ma50": [], "ma150": [], "ma200": [], "bb_upper": [], "bb_lower": [], "bb_mid": []}}


def _loader():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "personal"))
    import stocks_workspace as SWK
    return SWK


def test_the_loader_reads_every_saved_stock_and_never_changes_the_source(tmp_path):
    SWK = _loader()
    src = _scan(tmp_path, [("A", _stock("A.NS")), ("B", _stock("B.NS", composite_score=None)), ("C", _stock("C.NS"))])
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in src.rglob("*.json")}
    bundles, scan_date, completed, members, report = SWK.bundles_from_export(src)
    assert sorted(bundles) == ["A.NS", "B.NS", "C.NS"] and str(scan_date) == "2026-10-19" and completed.tzinfo is not None and report["skipped"] == []
    assert bundles["B.NS"].stock["composite_score"] is None, "a missing score stays missing"
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in src.rglob("*.json")} == before, "the source is read-only"


def test_the_loader_skips_and_reports_what_it_cannot_trust_instead_of_merging_it(tmp_path):
    SWK = _loader()
    src = _scan(tmp_path, [("A", _stock("A.NS")), ("B", _stock("B.NS", "2026-10-12")), ("E", "{not json"), ("F", {"stock": {"ticker": 5, "scan_date": "2026-10-19"}}), ("G", [1, 2])])
    bundles, scan_date, completed, members, report = SWK.bundles_from_export(src)
    assert sorted(bundles) == ["A.NS"] and str(scan_date) == "2026-10-19"
    assert {n for n, _ in report["skipped"]} >= {"B.NS", "E.json", "F.json", "G.json"}, "another scan date and malformed files are reported, never merged"


def test_the_loader_refuses_a_folder_without_stock_files(tmp_path):
    SWK = _loader()
    empty = tmp_path / "empty"
    (empty / "stocks").mkdir(parents=True)
    (empty / "leaderboard.json").write_text("[]")
    (empty / "status.json").write_text("{}")
    with pytest.raises(SystemExit):
        SWK.bundles_from_export(empty)
