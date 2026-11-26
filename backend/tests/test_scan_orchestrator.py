"""Orchestrator + LEGACY_V1_VIEW on REAL v1 records (the saved scan under frontend/public/data): the v2 generation must hand back exactly what the original scanner produced."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from app.scans import rights as R
from app.scans.generations import GenerationStore
from app.scans.orchestrator import OrchestrationError, ScanBundle, publish_scan
from app.serving import legacy_view as LV
from app.serving.service import ServingError

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / "frontend" / "public" / "data"
CSV = (REPO / "backend" / "data" / "nifty500.csv").read_text(encoding="utf-8-sig")
pytestmark = pytest.mark.skipif(not (DATA / "stocks" / "HFCL_NS.json").is_file(), reason="the saved real scan is not present")
WHEN = datetime(2026, 10, 19, 10, 15, tzinfo=timezone.utc)


@pytest.fixture
def grant(tmp_path):
    path = tmp_path / "owner-grant.json"
    path.write_text(json.dumps(R.grant_body("test grant text")))
    R.register_owner_grant(path)
    yield path
    R.revoke_owner_grant()


def make_store(tmp_path, name="s"):
    engine = create_engine(f"sqlite:///{tmp_path / (name + '.sqlite')}", connect_args={"timeout": 10})
    store = GenerationStore(engine, tmp_path / f"private-{name}", rights_mode=R.PERSONAL)
    store.upgrade()
    return store


def real_bundles(tickers):
    out = {}
    for t in tickers:
        d = json.loads((DATA / "stocks" / f"{t.replace('.', '_')}.json").read_text())
        row = next(r for r in json.loads((DATA / "leaderboard.json").read_text()) if r["ticker"] == t)
        out[t] = ScanBundle(t, row, d["stock"], d["chart"])
    return out


TICKERS = ["HFCL.NS", "LAURUSLABS.NS", "ACUTAAS.NS"]


def csv_for(tickers, extra=()):
    lines = CSV.splitlines()
    keep = [lines[0]] + [l for l in lines[1:] if any(f",{t.removesuffix('.NS')}," in l for t in tickers) or any(e in l for e in extra)]
    return "\n".join(keep) + "\n"


def test_the_generation_returns_the_original_v1_records_unchanged(tmp_path, grant):
    store = make_store(tmp_path)
    bundles = real_bundles(TICKERS)
    res = publish_scan(store, csv_text=csv_for(TICKERS), bundles=bundles, scan_members=None, scan_date=date(2026, 10, 19), scan_completed_at=WHEN, source_label="test", min_scored_fraction=0.9)
    assert res.counts["SCORED"] == 3 and res.session_date == bundles["HFCL.NS"].chart["candles"][-1]["time"]
    board = LV.leaderboard(store)
    assert board["view"] == LV.VIEW_VERSION and board["rights_mode"] == R.PERSONAL
    rows = {r["ticker"]: r for r in board["data"]}
    for t, b in bundles.items():
        assert rows[t] == b.row, "the leaderboard row is exactly the original row"
        got = LV.stock(t, store)["data"]
        rest = lambda d: {k: v for k, v in d.items() if k != "trend_template_criteria"}          # noqa: E731
        assert rest(got["stock"]) == rest(b.stock) and got["chart"] == b.chart, "per-stock record (70 fields) and chart are exactly the original"
        crit, orig = got["stock"]["trend_template_criteria"], b.stock["trend_template_criteria"]
        assert {k: v for k, v in crit.items() if k != "200-day MA rising"} == {k: v for k, v in orig.items() if k != "200-day MA rising"}
        assert crit["200-day MA rising"] in (True, False) and bool(b.stock["trend_template_pass"]) == all(crit.values()), "the one completed item agrees with the recorded pass flag"
        assert len(got["stock"]) >= 60
    assert [r["ticker"] for r in board["data"]] == sorted(rows, key=lambda t: -rows[t]["composite_score"]), "highest composite first"
    assert LV.sectors(store)["data"] == sorted({r["sector"] for r in rows.values()})


def test_status_separates_the_scan_time_from_the_trading_session_and_carries_the_accounting(tmp_path, grant):
    store = make_store(tmp_path)
    extra = ("DUMMYVEDL1",)
    publish_scan(store, csv_text=csv_for(TICKERS, extra), bundles=real_bundles(TICKERS), scan_members=None, scan_date=date(2026, 10, 19), scan_completed_at=WHEN, source_label="saved scan", min_scored_fraction=0.9)
    st = LV.status(store)["data"]
    assert st["session_date"] == real_bundles(["HFCL.NS"])["HFCL.NS"].chart["candles"][-1]["time"]
    assert st["last_completed_at"].startswith("2026-10-19T10:15") and st["last_completed_at"] != st["session_date"]
    acc = st["accounting"]
    assert acc["universe_input"] == "4" and acc["excluded_rows"] == "1", "the DUMMY placeholder row is accounted for as excluded by P01 (invalid ISIN country)"
    assert st["tickers_scanned"] == 3 and acc["accounted"] == acc["expected"] == 3


def test_an_unscored_real_security_stays_a_member_with_its_reason(tmp_path, grant):
    store = make_store(tmp_path)
    csv = csv_for(TICKERS + ["JBCHEPHARM.NS"])
    members = {"JBCHEPHARM.NS": ("INVALID_PRICE_DATA", "the data source returned 263 price rows but none has a usable close")}
    res = publish_scan(store, csv_text=csv, bundles=real_bundles(TICKERS), scan_members=members, scan_date=date(2026, 10, 19), scan_completed_at=WHEN, source_label="t", min_scored_fraction=0.7)
    assert res.counts["INVALID_PRICE_DATA"] == 1 and res.counts["members"] == 4
    st = LV.status(store)["data"]
    assert st["accounting"]["expected"] == 4 and st["accounting"]["scored"] == 3 and st["accounting"]["dispositions"].get("INELIGIBLE") == 1
    with pytest.raises(ServingError):
        LV.stock("JBCHEPHARM.NS", store)                              # no invented record for a security that has no score


def test_a_failed_publication_leaves_the_last_good_generation_active(tmp_path, grant):
    store = make_store(tmp_path)
    good = publish_scan(store, csv_text=csv_for(TICKERS), bundles=real_bundles(TICKERS), scan_members=None, scan_date=date(2026, 10, 19), scan_completed_at=WHEN, source_label="t", min_scored_fraction=0.9)
    pin = store.pin()
    members = {t: ("FAILED", "RuntimeError: boom") for t in TICKERS}
    with pytest.raises(OrchestrationError):
        publish_scan(store, csv_text=csv_for(TICKERS), bundles={}, scan_members=members, scan_date=date(2026, 10, 20), scan_completed_at=WHEN, source_label="t", min_scored_fraction=0.0)
    assert store.pin() == pin and store.pin().scan_run_id == good.scan_run_id
    assert len(LV.leaderboard(store)["data"]) == 3


def test_a_scan_that_scored_too_little_is_refused_and_a_member_p01_rejected_cannot_be_scored(tmp_path, grant):
    store = make_store(tmp_path)
    with pytest.raises(OrchestrationError, match="scored"):
        publish_scan(store, csv_text=csv_for(TICKERS), bundles=real_bundles(TICKERS[:1]), scan_members={t: ("INVALID_PRICE_DATA", "x") for t in TICKERS[1:]}, scan_date=date(2026, 10, 19),
                     scan_completed_at=WHEN, source_label="t")
    stray = real_bundles(["HFCL.NS"])
    with pytest.raises(OrchestrationError, match="P01 did not accept"):
        publish_scan(store, csv_text=csv_for(["LAURUSLABS.NS"]), bundles=stray, scan_members=None, scan_date=date(2026, 10, 19), scan_completed_at=WHEN, source_label="t", min_scored_fraction=0)


def test_without_a_verified_owner_grant_the_generation_is_not_servable(tmp_path):
    R.revoke_owner_grant()
    with pytest.raises(ValueError):
        make_store(tmp_path)                                            # a personal-mode store cannot even be created
    path = tmp_path / "g.json"
    record = R.grant_body("x")
    path.write_text(json.dumps({**record, "text": "tampered"}))
    with pytest.raises(R.GrantError):
        R.register_owner_grant(path)                                    # the text no longer matches its hash
    path.write_text(json.dumps({**record, "scopes": ["INGEST", "RETAIN", "LOCAL_DISPLAY", "REDISTRIBUTE"]}))
    with pytest.raises(R.GrantError):
        R.register_owner_grant(path)                                    # a grant that includes a denied scope is not a local-viewing grant
    assert R.registered_grant() is None
    path.write_text(json.dumps(record))
    R.register_owner_grant(path)
    store = make_store(tmp_path)
    publish_scan(store, csv_text=csv_for(TICKERS), bundles=real_bundles(TICKERS), scan_members=None, scan_date=date(2026, 10, 19), scan_completed_at=WHEN, source_label="t", min_scored_fraction=0.9)
    assert len(LV.leaderboard(store)["data"]) == 3          # served (and cached)
    R.revoke_owner_grant()
    with pytest.raises(ServingError) as blocked:
        LV.leaderboard(store)                                  # a cached verification never outlives the grant
    assert blocked.value.code == "RIGHTS_BLOCKED"


def _publish(store, bundles=None, completed=WHEN, **kw):
    return publish_scan(store, csv_text=csv_for(TICKERS), bundles=bundles or real_bundles(TICKERS), scan_members=kw.pop("scan_members", None), scan_date=date(2026, 10, 19),
                        scan_completed_at=completed, source_label="test", min_scored_fraction=0.9, **kw)


def _states(store):
    from sqlalchemy import text
    with store.engine.connect() as c:
        return [r[0] for r in c.execute(text("select state from tr_scan_run order by created_at"))]


def test_a_failed_publication_is_marked_failed_and_the_same_scan_can_be_retried(tmp_path, grant, monkeypatch):
    store = make_store(tmp_path)
    original = store.validate
    monkeypatch.setattr(store, "validate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk error")))          # fails inside the run
    with pytest.raises(OrchestrationError, match="previously active generation is unchanged"):
        _publish(store)
    assert _states(store) == ["FAILED"], "the failed run is terminal, not stuck"
    assert store.pin().scan_run_id is None, "nothing was published by the failed attempt"
    monkeypatch.setattr(store, "validate", original)
    good = _publish(store)                                                      # the same scan publishes on retry
    assert _states(store) == ["FAILED", "PUBLISHED"] and store.pin().scan_run_id == good.scan_run_id


def test_an_interrupted_run_is_recovered_by_the_next_publication(tmp_path, grant, monkeypatch):
    store = make_store(tmp_path)
    original = store.validate
    monkeypatch.setattr(store, "validate", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        _publish(store)
    assert _states(store)[-1] not in ("FAILED", "PUBLISHED"), "the process died mid-run: the run is left non-terminal"
    monkeypatch.setattr(store, "validate", original)
    res = _publish(store)
    assert _states(store) == ["FAILED", "PUBLISHED"] and store.pin().scan_run_id == res.scan_run_id


def test_publishing_the_identical_scan_again_is_a_no_op(tmp_path, grant):
    store = make_store(tmp_path)
    first = _publish(store)
    again = _publish(store)
    assert again.scan_run_id == first.scan_run_id and again.manifest_sha256 == first.manifest_sha256 and again.session_date == first.session_date
    assert _states(store) == ["PUBLISHED"], "no second run was created"


def test_a_second_scan_on_the_same_day_publishes_a_new_generation_and_keeps_the_old_one(tmp_path, grant):
    store = make_store(tmp_path)
    first = _publish(store)
    later = _publish(store, completed=datetime(2026, 10, 19, 18, 0, tzinfo=timezone.utc))        # same day, later completion time
    assert later.scan_run_id != first.scan_run_id and store.pin().scan_run_id == later.scan_run_id
    changed = real_bundles(TICKERS)
    row = dict(changed["HFCL.NS"].row, composite_score=1.5)
    changed["HFCL.NS"] = ScanBundle("HFCL.NS", row, changed["HFCL.NS"].stock, changed["HFCL.NS"].chart)
    third = _publish(store, changed, completed=datetime(2026, 10, 19, 19, 0, tzinfo=timezone.utc))
    assert store.pin().scan_run_id == third.scan_run_id and _states(store) == ["PUBLISHED"] * 3
    assert {r["ticker"]: r for r in LV.leaderboard(store)["data"]}["HFCL.NS"]["composite_score"] == 1.5


def test_a_scored_member_whose_payload_is_missing_is_downgraded_not_fatal(tmp_path, grant):
    store = make_store(tmp_path)
    bundles = real_bundles(TICKERS)
    members = {t: ("SCORED", "scored") for t in TICKERS}
    del bundles["ACUTAAS.NS"]
    res = publish_scan(store, csv_text=csv_for(TICKERS), bundles=bundles, scan_members=members, scan_date=date(2026, 10, 19), scan_completed_at=WHEN, source_label="t", min_scored_fraction=0.5)
    assert res.counts["SCORED"] == 2 and res.counts["SOURCE_UNAVAILABLE"] == 1


def test_the_universe_revision_is_dated_at_the_trading_session_not_the_scan_day(tmp_path, grant):
    from app.data.membership import import_legacy_csv  # noqa: F401
    store = make_store(tmp_path)
    bundles = real_bundles(TICKERS)
    res = publish_scan(store, csv_text=csv_for(TICKERS), bundles=bundles, scan_members=None, scan_date=date(2026, 10, 25), scan_completed_at=datetime(2026, 10, 25, 9, 0, tzinfo=timezone.utc),
                       source_label="weekend scan", min_scored_fraction=0.9)
    assert res.session_date == "2026-10-19"
    assert store.pin().scan_run_id == res.scan_run_id


def test_holiday_bars_do_not_become_the_session_and_stale_securities_are_recorded(tmp_path, grant):
    store = make_store(tmp_path)
    bundles = real_bundles(TICKERS)
    last = bundles["HFCL.NS"].chart["candles"][-1]
    flat = {"time": "2026-10-20", "open": last["close"], "high": last["close"], "low": last["close"], "close": last["close"], "volume": 0}      # a holiday the provider filled in
    shifted = {}
    for t, b in bundles.items():
        c = b.chart["candles"]
        shifted[t] = ScanBundle(t, b.row, b.stock, {**b.chart, "candles": c + [dict(flat, close=c[-1]["close"], open=c[-1]["close"], high=c[-1]["close"], low=c[-1]["close"])]})
    old = [dict(c) for c in bundles["ACUTAAS.NS"].chart["candles"][:-60]]
    shifted["ACUTAAS.NS"] = ScanBundle("ACUTAAS.NS", bundles["ACUTAAS.NS"].row, bundles["ACUTAAS.NS"].stock, {**bundles["ACUTAAS.NS"].chart, "candles": old + [dict(flat, close=old[-1]["close"], open=old[-1]["close"], high=old[-1]["close"], low=old[-1]["close"])]})
    res = _publish(store, shifted)
    assert res.session_date == "2026-10-19", "the flat zero-volume bar is not a session"
    acc = json.loads(next((store.private_root / res_id / "universe_accounting.json").read_text() for res_id in [res.scan_run_id]))
    assert "ACUTAAS.NS" in acc["stale_last_bar"] and "HFCL.NS" not in acc["stale_last_bar"] and "2026-10-20" in acc["holiday_dates_ignored"] and "2026-01-15" in acc["holiday_dates_ignored"]


def test_deleting_or_altering_the_grant_revokes_access_in_a_running_process(tmp_path, grant):
    store = make_store(tmp_path)
    _publish(store)
    assert LV.leaderboard(store)["data"], "served while the grant is in place"
    altered = json.loads(grant.read_text()); altered["text"] = "something else"
    grant.write_text(json.dumps(altered))
    with pytest.raises(ServingError) as e:
        LV.leaderboard(store)
    assert e.value.status == 403, "an altered grant (hash mismatch) revokes on the very next call"
    grant.write_text(json.dumps(R.grant_body("test grant text")))
    with pytest.raises(ServingError):
        LV.leaderboard(store)                                                  # the registration was dropped; an altered-then-restored file needs a fresh registration, not a silent return
    R.register_owner_grant(grant)
    assert LV.leaderboard(store)["data"]
    grant.unlink()
    with pytest.raises(ServingError):
        LV.leaderboard(store)


def test_tampering_with_a_published_artifact_is_detected_even_when_the_view_is_cached(tmp_path, grant):
    store = make_store(tmp_path)
    res = _publish(store)
    assert LV.status(store)["data"]                                           # warms the cache
    art = store.private_root / res.scan_run_id / "universe_accounting.json"
    art.write_text(art.read_text() + " ")
    with pytest.raises(ServingError):
        LV.status(store)
    (store.private_root / res.scan_run_id / "manifest.json").unlink()
    with pytest.raises(ServingError):
        LV.leaderboard(store)
