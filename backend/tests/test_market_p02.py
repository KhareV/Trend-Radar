"""P02 synthetic market contracts, action vintage, quality and rollback."""
from datetime import date, datetime, timedelta, timezone
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.data.corporate_actions import CorporateAction, ex_post_total_return, reconstruct_as_known
from app.data.market_adapter import BoundedAdapter
from app.data.market_calendar import MarketSession, SessionCalendar, parse_provider_instant
from app.data.market_contract import PriceBar, PriceBasis, QualityState, UNKNOWN_VINTAGE, validate_bar
from app.data.market_store import (active, downgrade_market_schema, insert_bar,
                                   legacy_adjusted_preview, quality_summary, read_as_known,
                                   record_action, record_session, record_fetch_failure,
                                   upgrade_market_schema)

UTC = timezone.utc
T0 = datetime(2024, 1, 2, 10, tzinfo=UTC)


def bar(day=date(2024, 1, 2), close=100.0, volume=100.0, *, revision="v1"):
    return PriceBar("synthetic_listing", "NSE", day, close, close, close, close,
                    volume, "INR", PriceBasis.RAW, "raw-v1", "fixture", "fixture-source",
                    "fixture-rights", T0, T0, T0, T0, T0, "fixture-run", revision)


def action(kind, terms, available_at, *, effective=date(2024, 1, 3), revision="a1"):
    return CorporateAction("synthetic_instrument", kind, T0, effective, effective,
                           T0, available_at, terms, revision, "fixture-source")


def session(day, opening, closing, kind="REGULAR"):
    return MarketSession("NSE", day, opening, closing, kind, "synthetic-v1")


def test_split_announced_after_cutoff_never_leaks_and_replay_is_reproducible():
    first = bar(close=100)
    later = replace(action("SPLIT", "2", T0 + timedelta(days=1)),
                    declared_at=T0 + timedelta(days=1), provider_observed_at=T0 + timedelta(days=1))
    before = reconstruct_as_known((first,), (later,), instrument_id="synthetic_instrument", listing_ids=("synthetic_listing",), cutoff=T0)
    after = reconstruct_as_known((first,), (later,), instrument_id="synthetic_instrument", listing_ids=("synthetic_listing",), cutoff=T0 + timedelta(days=2))
    assert before.bars[0].close == 100
    assert after.bars[0].close == 50
    assert after.bars[0].volume == 200
    assert before.action_set_digest != after.action_set_digest
    assert after.output_digest == reconstruct_as_known((first,), (later,), instrument_id="synthetic_instrument", listing_ids=("synthetic_listing",),
                                                    cutoff=T0 + timedelta(days=2)).output_digest
    assert before.price_basis == PriceBasis.RECONSTRUCTED_AS_KNOWN
    with pytest.raises(ValueError, match="RAW"):
        reconstruct_as_known((replace(first, basis=PriceBasis.VENDOR_ADJUSTED),), (),
                             instrument_id="synthetic_instrument", listing_ids=("synthetic_listing",), cutoff=T0)


def test_dividend_ex_post_label_is_separate_from_as_known_feature():
    dividend = action("DIVIDEND", "5", T0 + timedelta(days=2))
    assert reconstruct_as_known((bar(close=100),), (dividend,), instrument_id="synthetic_instrument", listing_ids=("synthetic_listing",),
                                cutoff=T0).bars[0].close == 100
    with pytest.raises(ValueError, match="unavailable"):
        ex_post_total_return(bar(close=100), bar(date(2024, 1, 3), 97), dividend, outcome_cutoff=T0)
    post = replace(bar(date(2024, 1, 3), 97), available_at=T0 + timedelta(days=1))
    outcome = ex_post_total_return(bar(close=100), post, dividend, outcome_cutoff=T0 + timedelta(days=3))
    assert outcome.value == pytest.approx(.02)
    assert outcome.label == "EX_POST_TOTAL_RETURN_WITH_LATER_ACTION"
    assert outcome.action_revisions == ("a1",)


def test_revisions_unknown_actions_and_ambiguous_terms():
    first = bar()
    unknown = action("RIGHTS", "unknown", T0)
    assert reconstruct_as_known((first,), (unknown,), instrument_id="synthetic_instrument", listing_ids=("synthetic_listing",), cutoff=T0).bars[0].close == 100
    with pytest.raises(ValueError, match="ambiguous"):
        reconstruct_as_known((first,), (action("SPLIT", "2", T0, revision="a1"),
                                           action("SPLIT", "3", T0, revision="a2")),
                             instrument_id="synthetic_instrument", listing_ids=("synthetic_listing",), cutoff=T0 + timedelta(days=2))
    with pytest.raises(ValueError, match="positive"):
        action("SPLIT", "0", T0)
    with pytest.raises(ValueError, match="unsupported action"):
        reconstruct_as_known((first,), (action("RIGHTS", "unknown", T0),),
                             instrument_id="synthetic_instrument", listing_ids=("synthetic_listing",),
                             cutoff=T0 + timedelta(days=2))
    future_declared = replace(action("SPLIT", "2", T0 + timedelta(days=7)),
                              declared_at=T0 + timedelta(days=7), provider_observed_at=T0 + timedelta(days=7))
    assert reconstruct_as_known((first,), (future_declared,), instrument_id="synthetic_instrument",
                                listing_ids=("synthetic_listing",), cutoff=T0 + timedelta(days=2)).bars[0].close == 100
    with pytest.raises(ValueError, match="mapping"):
        reconstruct_as_known((first,), (), instrument_id="synthetic_instrument",
                             listing_ids=("other_listing",), cutoff=T0)


def test_nse_ist_clock_holidays_special_sessions_and_stale_friday():
    friday = session(date(2024, 1, 5), datetime(2024, 1, 5, 3, 45, tzinfo=UTC),
                     datetime(2024, 1, 5, 10, tzinfo=UTC))
    weekend = session(date(2024, 1, 6), None, None, "CLOSED")
    holiday = session(date(2024, 1, 8), None, None, "CLOSED")
    special = session(date(2024, 1, 7), datetime(2024, 1, 7, 5, tzinfo=UTC),
                      datetime(2024, 1, 7, 6, tzinfo=UTC), "SPECIAL")
    calendar = SessionCalendar((friday, weekend, holiday, special))
    assert calendar.latest_closed("NSE", datetime(2024, 1, 6, 20, tzinfo=UTC)) == friday
    assert calendar.latest_closed("NSE", datetime(2024, 1, 8, 18, tzinfo=UTC)) == special
    assert calendar.missing_bars("NSE", friday.session_date, holiday.session_date, {friday.session_date}) == (special.session_date,)
    assert calendar.get("NSE", date(2024, 1, 9)) is None  # unknown != closed
    # 10:00 UTC is 15:30 IST, and late-night UTC ingestion does not change the session date.
    assert friday.close_at_utc.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Kolkata")).hour == 15
    assert parse_provider_instant(datetime(2024, 1, 2, 15, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))) == T0
    with pytest.raises(ValueError, match="naive"):
        parse_provider_instant(datetime(2024, 1, 2, 15, 30))
    with pytest.raises(ValueError, match="local session"):
        session(date(2024, 1, 3), friday.open_at_utc, friday.close_at_utc)


@pytest.mark.parametrize("change,reason", [
    ({"low": 110.0}, "OHLC_BOUNDS"),
    ({"high": 90.0}, "OHLC_BOUNDS"),
    ({"close": float("inf")}, "NONFINITE_OR_NONPOSITIVE_PRICE"),
    ({"close": -1.0}, "NONFINITE_OR_NONPOSITIVE_PRICE"),
    ({"volume": None}, "MISSING_VOLUME"),
    ({"volume": -1.0}, "INVALID_VOLUME"),
])
def test_malformed_bars_quarantined(change, reason):
    checked = validate_bar(replace(bar(), **change))
    assert checked.quality_state == QualityState.QUARANTINED
    assert reason in checked.quality_reasons


def test_true_zero_volume_and_unexplained_gap():
    assert validate_bar(bar(volume=0)).quality_state == QualityState.VALID
    later = bar(date(2024, 1, 3), 1000)
    assert "IMPOSSIBLE_GAP_OR_ACTION_UNVERIFIED" in validate_bar(later, previous=bar()).quality_reasons


def test_ex_post_rejects_future_ex_date_and_wrong_listing():
    dividend = action("DIVIDEND", "5", T0)
    with pytest.raises(ValueError, match="bracket"):
        ex_post_total_return(bar(), bar(date(2024, 1, 2), 97), dividend, outcome_cutoff=T0)
    with pytest.raises(ValueError, match="bracket"):
        ex_post_total_return(bar(), replace(bar(date(2024, 1, 3), 97), listing_id="another"),
                             dividend, outcome_cutoff=T0)


def test_disposable_market_migration_revision_quarantine_and_legacy_reader(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'market.sqlite'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE daily_prices (ticker TEXT,date TEXT,open REAL,high REAL,low REAL,close REAL,volume REAL)"))
        conn.execute(text("INSERT INTO daily_prices VALUES ('SYN.NS','2024-01-02',100,101,99,100,0)"))
    assert not active(engine)
    upgrade_market_schema(engine)
    assert active(engine)
    record_session(engine, session(date(2024, 1, 2), datetime(2024, 1, 2, 3, 45, tzinfo=UTC), T0))
    record_action(engine, action("SPLIT", "2", T0))
    record_fetch_failure(engine, run_id="failed-run", provider="fixture", reason="TimeoutError", attempts=2)
    assert insert_bar(engine, bar()).quality_state == QualityState.VALID
    assert len(read_as_known(engine, "synthetic_listing", T0)) == 1
    assert read_as_known(engine, "synthetic_listing", T0 - timedelta(seconds=1)) == ()
    # Same session, new vendor revision cannot quietly replace earlier price.
    changed = insert_bar(engine, bar(close=101, revision="v2"))
    assert changed.quality_state == QualityState.QUARANTINED
    assert "CONTRADICTORY_REVISION" in changed.quality_reasons
    assert read_as_known(engine, "synthetic_listing", T0) == ()
    assert quality_summary(engine) == {"valid": 0, "quarantined": 2}
    with pytest.raises(ValueError, match="duplicate"):
        insert_bar(engine, bar(revision="v1"))
    legacy = legacy_adjusted_preview(engine, "SYN.NS", "synthetic_listing", observed_at=T0)
    assert len(legacy) == 1 and legacy[0].basis == PriceBasis.VENDOR_ADJUSTED
    assert legacy[0].adjustment_vintage == UNKNOWN_VINTAGE and legacy[0].available_at is None
    downgrade_market_schema(engine)
    assert not active(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT close FROM daily_prices WHERE ticker='SYN.NS'")).scalar() == 100
        assert conn.execute(text("SELECT COUNT(*) FROM tr_price_bar")).scalar() == 2
        assert conn.execute(text("SELECT COUNT(*) FROM tr_market_session")).scalar() == 1
        assert conn.execute(text("SELECT COUNT(*) FROM tr_corporate_action")).scalar() == 1
        assert conn.execute(text("SELECT reason FROM tr_provider_fetch_failure")).scalar() == "TimeoutError"


def test_later_revision_preserves_earlier_as_of_and_gap_quarantine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'revision.sqlite'}")
    upgrade_market_schema(engine)
    first = bar()
    insert_bar(engine, first)
    future = replace(bar(close=101, revision="v2"), observed_at=T0 + timedelta(days=10),
                     retrieved_at=T0 + timedelta(days=10), first_seen_at=T0 + timedelta(days=10),
                     available_at=T0 + timedelta(days=10))
    insert_bar(engine, future)
    assert read_as_known(engine, "synthetic_listing", T0) == (first,)
    assert read_as_known(engine, "synthetic_listing", T0 + timedelta(days=11)) == ()
    jump = insert_bar(engine, replace(bar(date(2024, 1, 3), 1000, revision="jump"),
                                     available_at=T0 + timedelta(days=1)))
    assert jump.quality_state == QualityState.QUARANTINED
    assert "IMPOSSIBLE_GAP_OR_ACTION_UNVERIFIED" in jump.quality_reasons
    nonfinite = insert_bar(engine, replace(bar(date(2024, 1, 4), float("nan"), revision="nan"),
                                          available_at=T0 + timedelta(days=2)))
    assert nonfinite.quality_state == QualityState.QUARANTINED
    assert "NONFINITE_OR_NONPOSITIVE_PRICE" in nonfinite.quality_reasons


def test_bounded_provider_timeout_is_not_a_missing_session():
    calls = []
    pauses = []
    def mock_transport(key, timeout):
        calls.append((key, timeout))
        if key == "slow":
            raise TimeoutError("fixture timeout")
        return {"value": 1}
    adapter = BoundedAdapter(mock_transport, max_attempts=2, timeout_seconds=1.0,
                             min_interval_seconds=.25, sleep=pauses.append)
    data, failures = adapter.fetch(("fast", "slow"), provider="fixture", run_id="r1")
    assert data == {"fast": {"value": 1}}
    assert len(failures) == 1 and failures[0].reason == "TimeoutError" and failures[0].attempts == 2
    assert len(calls) == 3
    assert .25 in pauses and len(pauses) == 2  # rate interval plus one retry backoff
    with pytest.raises(ValueError, match="queue"):
        adapter.fetch(tuple(str(i) for i in range(101)), provider="fixture", run_id="r2")


def test_synthetic_market_api_rights_and_validation(monkeypatch, tmp_path):
    from app.main import app
    client = ops_client(app, tmp_path, monkeypatch)
    monkeypatch.delenv("TR_MARKET_FIXTURE_MODE", raising=False)
    assert client.get("/api/v2/market/session-quality", params={"as_known_at": T0.isoformat()}).status_code == 503
    monkeypatch.setenv("TR_MARKET_FIXTURE_MODE", "1")
    response = client.get("/api/v2/market/session-quality", params={"as_known_at": T0.isoformat()})
    assert response.status_code == 200
    assert response.json()["rights_mode"] == "SYNTHETIC_ONLY"
    assert response.json()["quality_state"] == "NO_BARS"
    assert response.json()["last_completed_session"] == "2024-01-02"
    assert client.get("/api/v2/market/session-quality", params={"as_known_at": "2024-01-02T15:30:00+05:30"}).status_code == 422
    assert "/api/v2/market/session-quality" in app.openapi()["paths"]


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
