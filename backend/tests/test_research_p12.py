"""Independent exact-value P12 oracles and generation-bound private integration fixtures."""
from datetime import timedelta
from decimal import Decimal
import socket
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.finance import service as finance
from app.context import service as context
from app.research.contracts import ResearchEnvelope
from app.research.metrics import derive, quotient, valuation
from tests.p11_fixture import make_env11, stmt, rights11
from tests.p09_fixture import publish
from tests.test_serving_p05 import fixture_store  # noqa: F401

@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*a, **k):
        raise AssertionError("P12 cannot call providers")
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)

@pytest.fixture
def api(tmp_path, monkeypatch, fixture_store):
    env = make_env11(tmp_path)
    env.clock.now -= timedelta(days=1)
    monkeypatch.setenv("TR_CONTEXT_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_CONTEXT_DB_PATH", str(tmp_path / "context.db"))
    monkeypatch.setenv("TR_CONTEXT_BLOB_ROOT", str(tmp_path / "blobs"))
    monkeypatch.setattr(finance, "registry_provider", lambda: env.base.registry)
    monkeypatch.setattr(finance, "now", lambda: env.clock.now + timedelta(days=2))
    monkeypatch.setattr(context, "now", lambda: env.clock.now + timedelta(days=2))
    # The fixture clock is a FIXED instant (2026-11-01T12:00Z) but a P03 generation is stamped with the real wall clock; from 2026-11-02T12:00Z onward every generation
    # looked "published in the future" (and later than the restatements these tests add). Pin the publication stamp to the fixture's own clock.
    fixture_store.clock = lambda: env.clock.now + timedelta(days=1)  # authoritative P03 publication clock
    env.ingest_and_normalize("synthetic_financial_reports", [stmt("annual", [
        ("Revenue from operations", "120", "100"), ("EBIT", "24", "20"), ("EBITDA", "30", "25"),
        ("Net profit attributable to owners", "12", "10")],
        periods="c1=2025-04-01..2026-03-31 ANNUAL; c2=2024-04-01..2025-03-31 ANNUAL", period_end="2026-03-31", period_type="ANNUAL")])
    env.ingest_and_normalize("synthetic_financial_reports", [stmt("balance", [
        ("Total assets", "200"), ("Total equity attributable to owners", "80"), ("Current liabilities", "40"), ("Borrowings", "20")],
        periods="c1=2026-03-31..2026-03-31 POINT", period_end="2026-03-31", period_type="ANNUAL")])
    def identity(value):
        value["identity"] = {"NSE:AAA": {"issuer_id": "iss_a", "instrument_id": "ins_iss_a"}, "NSE:BBB": {"issuer_id": "iss_a", "instrument_id": "ins_iss_a"}}
    pin = publish(fixture_store, "p12", p09_transform=identity)
    env.client, env.pin = ops_client(app, tmp_path, monkeypatch), pin
    return env

def request(api, **kw):
    args = {"listing_id": "NSE:AAA", "scan_run_id": api.pin.scan_run_id, "manifest_sha256": api.pin.manifest_digest, **kw}
    return api.client.get("/api/v2/issuers/iss_a/research", params=args)

def test_independent_decimal_oracles():
    # Oracle A: 100 rupees/share * 1m shares / 5m rupees earnings = 20x.
    assert valuation(Decimal("100"), Decimal("1000000"), Decimal("5000000")) == ("AVAILABLE", "20", None)
    # Oracle B: (100m equity + 20m debt - 10m cash) / 10m EBITDA = 11x.
    assert valuation(Decimal("100"), Decimal("1000000"), Decimal("10000000"), debt=Decimal("20000000"), cash=Decimal("10000000"), enterprise=True) == ("AVAILABLE", "11", None)
    assert valuation(Decimal("100"), None, Decimal("10"))[0] == "UNAVAILABLE"
    for denominator in (Decimal("-5"), Decimal("0")):
        assert quotient(Decimal("100"), denominator)[0] == "NOT_MEANINGFUL"
    assert quotient(None, Decimal("5"))[1] is None
    assert quotient(Decimal("NaN"), Decimal("5"))[0] == "UNAVAILABLE"

def test_typed_research_binding_and_exact_oracles(api):
    response = request(api)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    data = ResearchEnvelope.model_validate(response.json())
    assert data.technical.scan_run_id == api.pin.scan_run_id
    assert data.as_known_at == data.technical.published_at
    ratios = {m.metric_id: m for m in data.derived_metrics if str(m.period_end) == "2026-03-31" and m.period_type == "ANNUAL"}
    # Independent arithmetic: 12/80=.15; 24/(200-40)=.15; (120-100)/100=.2; 20/80=.25.
    assert ratios["roe"].value == "0.15"
    assert ratios["roce"].value == "0.15"
    assert ratios["revenue_growth"].value == "0.2"
    assert ratios["profit_growth"].value == "0.2"
    assert ratios["debt_to_equity"].value == "0.25"
    assert ratios["debt_to_assets"].value == "0.1"
    assert ratios["pe"].value is None and "SHARES" in ratios["pe"].reason
    assert ratios["operating_margin"].value is None and "OPERATING_PROFIT" in ratios["operating_margin"].reason
    assert data.coverage["governance"].state == "NOT_CONNECTED"
    assert all(m.input_revision_ids for m in data.derived_metrics if m.state == "AVAILABLE")
    other = request(api, listing_id="NSE:BBB")
    assert other.status_code == 200 and other.json()["facts"] == response.json()["facts"]

def test_default_deny_before_validation(monkeypatch, tmp_path):
    monkeypatch.delenv("TR_CONTEXT_FIXTURE_MODE", raising=False)
    response = ops_client(app, tmp_path, monkeypatch).get("/api/v2/issuers/iss_a/research?as_known_at=garbage")
    assert response.status_code == 403 and response.json()["detail"]["schema_version"] == "P12_V1"
    assert response.headers["cache-control"] == "no-store"

def test_bad_identity_generation_and_historical_cutoff(api):
    mismatch = api.client.get("/api/v2/issuers/iss_b/research", params={"listing_id":"NSE:AAA", "scan_run_id":api.pin.scan_run_id,"manifest_sha256":api.pin.manifest_digest})
    assert mismatch.status_code == 422 and mismatch.json()["detail"]["code"] == "ISSUER_LISTING_IDENTITY_MISMATCH"
    assert request(api, manifest_sha256="0" * 64).status_code in (404, 422, 503)
    assert request(api, as_known_at="2020-01-01T00:00:00Z").json()["detail"]["code"] == "GENERATION_NOT_KNOWN_AT_CUTOFF"
    assert request(api, as_known_at="2026-01-01T00:00:00").status_code == 422

def test_current_revocation_withholds_historical_inputs(api):
    assert request(api).json()["facts"]
    api.set_rights(rights11(drop_derived=True))
    response = request(api)
    assert response.status_code == 200, response.text
    assert response.json()["facts"] == [] and response.json()["derived_metrics"] == []

def test_no_quarter_annual_scope_or_currency_substitution(api):
    facts = request(api).json()["facts"]
    docs = {f["evidence"]["document_id"] for f in facts}
    annual = next(f for f in facts if f["concept"] == "net_profit_attributable" and f["period_end"] == "2026-03-31")
    quarter = {**annual, "period_type": "QUARTER", "period_start": "2026-01-01", "revision_id": "quarter"}
    metrics = derive([quarter] + [f for f in facts if f["period_type"] == "POINT"], docs)
    assert next(m for m in metrics if m["metric_id"] == "roe")["reason"] == "ANNUAL_PERIOD_REQUIRED"
    mixed = [{**f, "currency": "USD"} if f["concept"] == "total_equity" else f for f in facts]
    assert next(m for m in derive(mixed, docs) if m["metric_id"] == "roe" and m["period_type"] == "ANNUAL")["reason"] == "CURRENCY_MISMATCH"
    standalone = [{**f, "consolidation": "STANDALONE"} if f["period_type"] == "POINT" else f for f in facts]
    assert next(m for m in derive(standalone, docs) if m["metric_id"] == "roe")["value"] is None
    duplicate = [{**annual, "revision_id": "conflicting-source"}] + facts
    assert next(m for m in derive(duplicate, docs) if m["metric_id"] == "roe" and m["period_type"] == "ANNUAL")["reason"] == "CONFLICTING_INPUTS"

def test_restatement_vintage_negative_earnings_and_calculation_rights(api):
    old = request(api).json()
    api.clock.advance(days=2)
    api.ingest_and_normalize("synthetic_financial_reports", [stmt("annual-restated", [
        ("Revenue from operations", "130", "100"), ("Net profit attributable to owners", "-10", "10")],
        periods="c1=2025-04-01..2026-03-31 ANNUAL; c2=2024-04-01..2025-03-31 ANNUAL", period_end="2026-03-31", period_type="ANNUAL",
        published="2026-11-02T09:00:00+05:30")])
    historical = request(api).json()
    assert historical["facts"] == old["facts"]
    latest = request(api, as_known_at=(api.clock.now + timedelta(hours=1)).isoformat()).json()
    pe = next(m for m in latest["derived_metrics"] if m["metric_id"] == "pe" and m["period_end"] == "2026-03-31" and m["period_type"] == "ANNUAL")
    assert pe["state"] == "NOT_MEANINGFUL" and pe["value"] is None
    assert any(f["supersedes_revision_id"] for f in latest["facts"])
    rights_blocked = derive(latest["facts"], set())
    assert all(m["value"] is None for m in rights_blocked)
    assert next(m for m in rights_blocked if m["metric_id"] == "pe" and m["period_type"] == "ANNUAL" and m["period_end"] == "2026-03-31")["reason"] == "CALCULATION_RIGHTS_BLOCKED"

def test_event_after_price_generation_withdrawal_and_issuer_claim_filter(api, monkeypatch):
    from dataclasses import replace
    from sqlalchemy import update
    from app.context import knowledge as K
    from tests.p10_fixture import raw
    api.clock.advance(days=2, hours=2)
    text = "The Board of Directors recommended a dividend of Rs. 5.50 per equity share for the financial year ended 31 March 2026."
    event = replace(raw("after-hours", body=text.encode(), mime="text/plain", published="2026-11-02T18:00:00+05:30"), event_date_raw="2026-11-02")
    api.ingest_and_normalize("synthetic_filings", [event])
    # Default publication-pinned context never sees the later announcement.
    assert not request(api).json()["why_now"]
    cutoff = (api.clock.now + timedelta(hours=1)).isoformat()
    later = request(api, as_known_at=cutoff)
    assert later.status_code == 200, later.text
    assert later.json()["source_links"] and all(url and url.startswith("https://fixtures.trendradar.test/") for url in later.json()["source_links"].values())
    assert later.json()["why_now"] and all(i["kind"] == "VERIFIED_EVENT" for i in later.json()["why_now"])
    assert all(i["available_at"] > later.json()["technical"]["published_at"] for i in later.json()["why_now"])
    with api.knowledge.engine.begin() as conn:
        conn.execute(update(K.event).values(status="WITHDRAWN", status_at=api.clock.now.isoformat()))
    withdrawn = request(api, as_known_at=cutoff).json()
    assert not withdrawn["why_now"] and withdrawn["contradicting"]
    assert any(e["status"] == "WITHDRAWN" for e in withdrawn["events"])
    # Multi-company documents must never attribute another issuer's claim to this issuer.
    original_events = finance.events
    def multi_issuer_reader(**kwargs):
        page = original_events(**kwargs)
        for event in page["events"]:
            event["issuer_ids"] = ["iss_a", "iss_b"]
            for claim in event["claims"]:
                claim["subject"] = "iss_b"
        return page
    monkeypatch.setattr(finance, "events", multi_issuer_reader)
    unrelated = request(api, as_known_at=cutoff).json()
    assert all(not e["claims"] for e in unrelated["events"])
    assert not unrelated["why_now"] and not unrelated["supporting"] and not unrelated["contradicting"]

def test_validation_failure_is_typed_and_no_store(api):
    response = request(api, as_known_at="invalid")
    assert response.status_code == 422
    assert response.json()["detail"] == {"schema_version": "P12_V1", "code": "INVALID_QUERY"}
    assert response.headers["cache-control"] == "no-store"

def test_mid_request_revocation_fails_closed(api, monkeypatch):
    import app.research.service as research_service
    original = research_service.derive
    def revoke_after_derive(facts, docs):
        result = original(facts, docs)
        api.set_rights(rights11(drop_derived=True))
        return result
    monkeypatch.setattr(research_service, "derive", revoke_after_derive)
    response = request(api)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "RESEARCH_CHANGED_RETRY"
    assert response.headers["cache-control"] == "no-store"

def test_serving_flag_denied_and_unresolved_identity(api, monkeypatch, fixture_store):
    monkeypatch.setenv("TR_SERVING_FIXTURE_MODE", "0")
    assert request(api).status_code == 403
    monkeypatch.setenv("TR_SERVING_FIXTURE_MODE", "1")
    pin = publish(fixture_store, "p12-unresolved", p09_transform=lambda v: v.update(identity={}))
    response = request(api, scan_run_id=pin.scan_run_id, manifest_sha256=pin.manifest_digest)
    assert response.status_code == 422 and response.json()["detail"]["code"] == "ISSUER_LISTING_IDENTITY_MISMATCH"

def test_display_denial_bank_methodology_and_missing_balances(api):
    from app.data.rights import Operation
    from app.context.sources import EXCERPT
    facts = request(api).json()["facts"]
    docs = {f["evidence"]["document_id"] for f in facts}
    bank = [{**f, "sector_class": "BANK"} for f in facts]
    by = {m["metric_id"]: m for m in derive(bank, docs) if m["period_type"] == "ANNUAL" and m["period_end"] == "2026-03-31"}
    assert by["roce"]["state"] == "NOT_APPLICABLE"
    assert by["operating_margin"]["state"] == "NOT_APPLICABLE"
    assert by["ev_ebitda"]["state"] == "NOT_APPLICABLE"
    assert by["roe"]["value"] == "0.15"
    balance_only = [f for f in facts if f["period_type"] == "POINT"]
    assert next(m for m in derive(balance_only, docs) if m["metric_id"] == "debt_to_equity")["value"] == "0.25"
    api.set_rights(rights11(drop=((Operation.DISPLAY, EXCERPT),)))
    response = request(api)
    assert response.status_code == 200 and response.json()["facts"] == []
    assert not response.json()["derived_metrics"]


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
