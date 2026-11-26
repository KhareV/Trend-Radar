"""P01 isolated contract, rights and disposable migration checks."""
from datetime import date, datetime, timezone, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect, text

from app.data.identity import (IdentityConflict, IdentityRegistry, IdentityState,
    Instrument, Issuer, IssuerSuccession, Listing, MarketStatus, SymbolAlias)
from app.data.identity_schema import (upgrade_identity_schema, downgrade_identity_schema,
                                      identity_schema_active, persist_universe_import)
from app.data.membership import UniverseCatalog, import_legacy_csv
from app.data.provider_contract import fixture_universe
from app.data.rights import Decision, Operation, RightsRecord, RightsRegistry
from app.api.identity_routes import router as identity_router

app = FastAPI()
app.include_router(identity_router)


DAY = date(2024, 1, 1)
KNOWN = datetime(2024, 1, 2, tzinfo=timezone.utc)


def issuer(identifier):
    return Issuer(identifier, f"Synthetic {identifier}", ("fixture",), IdentityState.VERIFIED)


def instrument(identifier, owner, isin=None):
    return Instrument(identifier, owner, isin, "ordinary", "INR", DAY,
                      identity_state=IdentityState.VERIFIED, source_refs=("fixture",))


def listing(identifier, instrument_id, exchange="NSE"):
    return Listing(identifier, instrument_id, exchange, "EQ", MarketStatus.ACTIVE, DAY)


def test_two_classes_and_same_isin_two_venues():
    registry = IdentityRegistry()
    registry.add_issuer(issuer("a"))
    registry.add_instrument(instrument("i1", "a", "INABCDE12343"))
    registry.add_instrument(instrument("i2", "a"))
    registry.add_listing(listing("nse", "i1"))
    registry.add_listing(listing("bse", "i1", "BSE"))
    registry.add_listing(listing("other", "i2"))
    assert len(registry.instruments) == 2 and len(registry.listings) == 3
    registry.add_issuer(issuer("b"))
    with pytest.raises(IdentityConflict, match="ISIN"):
        registry.add_instrument(instrument("i3", "b", "INABCDE12343"))


def test_rename_ticker_reuse_overlap_and_successor():
    registry = IdentityRegistry()
    for x in ("old", "new"):
        registry.add_issuer(issuer(x))
        registry.add_instrument(instrument(x, x))
        registry.add_listing(listing(x, x))
    registry.add_succession(IssuerSuccession("old", "new", date(2025, 1, 1), KNOWN, "fixture"))
    assert registry.issuers["old"] != registry.issuers["new"]
    registry.add_alias(SymbolAlias("yfinance", "OLD.NS", "old", DAY, date(2025, 1, 1), KNOWN, "fixture"))
    registry.add_alias(SymbolAlias("yfinance", "RENAMED.NS", "old", date(2025, 1, 1), None, KNOWN, "fixture"))
    registry.add_alias(SymbolAlias("yfinance", "OLD.NS", "new", date(2025, 1, 1), None, KNOWN, "fixture"))
    assert registry.resolve_legacy_ticker("OLD.NS", DAY, KNOWN) == "old"
    assert registry.resolve_legacy_ticker("OLD.NS", date(2025, 1, 1), KNOWN) == "new"
    with pytest.raises(IdentityConflict, match="overlapping"):
        registry.add_alias(SymbolAlias("yfinance", "OLD.NS", "old", DAY, None, KNOWN, "fixture"))


@pytest.mark.parametrize("count", [0, 1, 499, 500, 504, 601])
def test_full_population_and_deterministic_order(count):
    universe = fixture_universe(count=count, effective_session_date=DAY, available_at=KNOWN)
    result = universe.query(session_date=DAY, as_known_at=KNOWN)
    assert result["total"] == count
    assert result["counts"] == {"input": count, "included": count, "verified": 0,
                                "provisional": count, "conflicted": 0, "excluded": 0}
    assert len(result["items"]) == count
    assert [x["legacy_ticker"] for x in result["items"]] == universe.legacy_tickers(
        session_date=DAY, as_known_at=KNOWN)
    assert universe.query(session_date=DAY, as_known_at=KNOWN, offset=500, limit=50)["total"] == count


def test_known_later_membership_and_stale_revision():
    universe = fixture_universe(count=1, effective_session_date=DAY, available_at=KNOWN)
    assert universe.query(session_date=DAY, as_known_at=KNOWN - timedelta(seconds=1))["status"] == "UNAVAILABLE_AT_AS_OF"
    assert universe.query(session_date=DAY - timedelta(days=1), as_known_at=KNOWN)["total"] == 0
    assert universe.query(session_date=DAY, as_known_at=KNOWN)["total"] == 1
    newer = fixture_universe(count=2, effective_session_date=DAY + timedelta(days=1),
                             available_at=KNOWN + timedelta(days=2))
    catalog = UniverseCatalog((universe, newer))
    assert catalog.query(session_date=DAY + timedelta(days=2), as_known_at=KNOWN)["total"] == 1
    assert catalog.query(session_date=DAY + timedelta(days=2),
                         as_known_at=KNOWN + timedelta(days=2))["total"] == 2
    same_content_new_vintage = fixture_universe(
        count=1, effective_session_date=DAY + timedelta(days=3),
        available_at=KNOWN + timedelta(days=4))
    assert same_content_new_vintage.revision.revision_id != universe.revision.revision_id


def test_duplicate_csv_missing_isin_invalid_exchange_and_ambiguous_isin():
    content = ("Company Name,Symbol,Series,ISIN Code,Exchange\n"
               "One,AAA,EQ,,NSE\n"
               "One,AAA,EQ,,NSE\n"
               "Two,BBB,EQ,INABCDE12343,NSE\n"
               "Two,CCC,EQ,INABCDE12343,BSE\n"
               "Three,DDD,EQ,,INVALID\n")
    result = import_legacy_csv(content, source_id="fixture", universe_id="test",
                               effective_session_date=DAY, available_at=KNOWN)
    assert result.counts == {"input": 5, "included": 2, "verified": 0,
                             "provisional": 2, "conflicted": 3, "excluded": 0}
    assert len(result.dispositions) == 5
    assert [d.reason for d in result.dispositions if d.disposition == "CONFLICTED"] == [
        "DUPLICATE_SYMBOL_EXCHANGE_SERIES", "AMBIGUOUS_ISIN_REQUIRES_VERIFIED_MAPPING",
        "INVALID_EXCHANGE_OR_SERIES"]


def test_foreign_or_dummy_isin_is_quarantined_from_indian_csv():
    result = import_legacy_csv("Company Name,Symbol,ISIN Code\nDummy,DUMMY,DU3205A01025\n",
                               source_id="fixture", universe_id="test",
                               effective_session_date=DAY, available_at=KNOWN)
    assert result.counts["conflicted"] == 1
    assert result.dispositions[0].reason == "ISIN_COUNTRY_MISMATCH"


def test_unknown_public_and_ai_rights_deny_and_expiry_revocation():
    empty = RightsRegistry()
    for operation in (Operation.PUBLIC_SNAPSHOT, Operation.THIRD_PARTY_AI):
        assert empty.decide(provider="real", dataset="universe", jurisdiction="IN",
            operation=operation, asset_field="membership", at=KNOWN).reason == "UNKNOWN_RIGHTS"
    grant = RightsRecord("synthetic", "fixture", "universe", "TEST", Operation.PUBLIC_SNAPSHOT,
                         "membership", "synthetic-only", "1", True, KNOWN,
                         expires_at=KNOWN + timedelta(days=1))
    registry = RightsRegistry((grant,))
    args = dict(provider="fixture", dataset="universe", jurisdiction="TEST",
                operation=Operation.PUBLIC_SNAPSHOT, asset_field="membership")
    assert registry.decide(**args, at=KNOWN).decision == Decision.ALLOW
    assert registry.decide(**args, at=KNOWN + timedelta(days=1)).reason == "EXPIRED"
    revoked = RightsRecord("revoked", "fixture", "universe", "TEST", Operation.PUBLIC_SNAPSHOT,
                           "membership", "synthetic-only", "1", True, KNOWN,
                           revoked_at=KNOWN + timedelta(hours=1))
    assert RightsRegistry((revoked,)).decide(**args, at=KNOWN + timedelta(hours=1)).reason == "REVOKED"


def test_api_is_blocked_by_default_and_fixture_is_labeled(monkeypatch, tmp_path):
    client = ops_client(app, tmp_path, monkeypatch)
    params = {"session_date": "2024-01-01", "as_known_at": "2024-01-02T00:00:00Z"}
    monkeypatch.delenv("TR_IDENTITY_FIXTURE_MODE", raising=False)
    blocked = client.get("/api/v2/identity/universe", params=params)
    assert blocked.status_code == 503 and blocked.json()["detail"]["code"] == "RIGHTS_BLOCKED"
    monkeypatch.setenv("TR_IDENTITY_FIXTURE_MODE", "1")
    response = client.get("/api/v2/identity/universe", params=params)
    assert response.status_code == 200
    data = response.json()
    assert data["rights_mode"] == "SYNTHETIC_ONLY" and data["total"] == 4
    assert len(data["membership_digest"]) == 64
    large = client.get("/api/v2/identity/universe", params={**params, "fixture_count": 601})
    assert large.status_code == 200 and large.json()["total"] == 601
    assert len(large.json()["items"]) == 601
    assert client.get("/api/v2/identity/universe", params={**params, "as_known_at": "2024-01-02T05:00:00+05:00"}).status_code == 422
    assert "/api/v2/identity/universe" in app.openapi()["paths"]


def test_disposable_upgrade_downgrade_preserves_v1_and_mapping_evidence():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE legacy_test (ticker TEXT PRIMARY KEY)"))
        connection.execute(text("INSERT INTO legacy_test VALUES ('AAA.NS')"))
    upgrade_identity_schema(engine)
    assert identity_schema_active(engine)
    assert {"tr_issuer", "tr_membership_interval", "tr_source_rights", "tr_identity_review"}.issubset(
        set(inspect(engine).get_table_names()))
    downgrade_identity_schema(engine)
    assert not identity_schema_active(engine)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT ticker FROM legacy_test")).scalar_one() == "AAA.NS"
    upgrade_identity_schema(engine)
    assert identity_schema_active(engine)


def test_atomic_import_stages_conflicts_and_rollback_keeps_evidence():
    engine = create_engine("sqlite:///:memory:")
    universe = import_legacy_csv(
        "Company Name,Symbol,Series,ISIN Code\nOne,AAA,EQ,\nOne,AAA,EQ,\n",
        source_id="fixture", universe_id="test", effective_session_date=DAY,
        available_at=KNOWN)
    with pytest.raises(RuntimeError, match="inactive"):
        persist_universe_import(engine, universe)
    upgrade_identity_schema(engine)
    persist_universe_import(engine, universe)
    persist_universe_import(engine, universe)  # idempotent
    with engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM tr_membership_interval")).scalar_one() == 1
        assert connection.execute(text("SELECT COUNT(*) FROM tr_identity_review")).scalar_one() == 1
        assert connection.execute(text("SELECT identity_state FROM tr_issuer")).scalar_one() == "PROVISIONAL"
    downgrade_identity_schema(engine)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM tr_identity_review")).scalar_one() == 1


def test_import_failure_rolls_back_entire_new_revision():
    engine = create_engine("sqlite:///:memory:")
    upgrade_identity_schema(engine)
    first = import_legacy_csv("Company Name,Symbol\nOld Name,AAA\n", source_id="fixture",
                              universe_id="test", effective_session_date=DAY, available_at=KNOWN)
    second = import_legacy_csv("Company Name,Symbol\nNew Name,AAA\n", source_id="fixture",
                               universe_id="test", effective_session_date=DAY + timedelta(days=1),
                               available_at=KNOWN + timedelta(days=1))
    persist_universe_import(engine, first)
    with pytest.raises(ValueError, match="transition review"):
        persist_universe_import(engine, second)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM tr_universe_revision")).scalar_one() == 1
        assert connection.execute(text("SELECT COUNT(*) FROM tr_membership_interval")).scalar_one() == 1


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
