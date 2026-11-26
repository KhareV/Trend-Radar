"""P11 read API: point-in-time facts, events and claims, with evidence, rights, retention and failure behaviour checked per request."""
from __future__ import annotations

import json
import socket
from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.context import knowledge as K
from app.context import service as context_service
from app.data.rights import Operation
from app.finance import service
from app.finance.contracts import EventDetailEnvelope, EventsEnvelope, FactsEnvelope, HistoryEnvelope
from app.main import app
from tests.p10_fixture import ISIN_A, ISIN_B, NOW, raw
from tests.p11_fixture import INDUSTRIAL_ROWS, make_env11, rights11, stmt

FIN, FILINGS = "synthetic_financial_reports", "synthetic_filings"
DIVIDEND = "The Board of Directors recommended a dividend of Rs. 5.50 per equity share for the financial year ended 31 March 2026."


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    attempts = []

    def blocked(*args, **kwargs):
        attempts.append(1)
        raise AssertionError("P11 tests must never open a network connection")

    for name in ("connect", "connect_ex", "bind", "listen"):
        monkeypatch.setattr(socket.socket, name, blocked, raising=True)
    for name in ("getaddrinfo", "gethostbyname", "create_connection"):
        monkeypatch.setattr(socket, name, blocked)
    yield attempts
    assert attempts == []


@pytest.fixture
def api(tmp_path, monkeypatch):
    env = make_env11(tmp_path)
    monkeypatch.setenv("TR_CONTEXT_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_CONTEXT_DB_PATH", str(tmp_path / "context.db"))
    monkeypatch.setenv("TR_CONTEXT_BLOB_ROOT", str(tmp_path / "blobs"))
    monkeypatch.setattr(service, "registry_provider", lambda: env.base.registry)
    monkeypatch.setattr(service, "now", lambda: env.clock.now + timedelta(seconds=1))
    monkeypatch.setattr(context_service, "now", lambda: env.clock.now + timedelta(seconds=1))
    env.client = ops_client(app, tmp_path, monkeypatch)
    return env


def filing(item_id, text, **kw):
    return replace(raw(item_id, body=text.encode(), mime="text/plain", **kw), event_date_raw="2026-10-30")


def seed_facts(api):
    api.ingest(FIN, [stmt("q2fy26", [("Revenue from operations", "1,250.50", "1,100.00"), ("EBITDA", "0", "-")])])
    api.normalizer.normalize_pending()


def get(api, path, **params):
    return api.client.get(path, params=params)


def test_default_deny_precedes_validation_and_misconfiguration_fails_closed(tmp_path, monkeypatch):
    client = ops_client(app, tmp_path, monkeypatch)
    monkeypatch.delenv("TR_CONTEXT_FIXTURE_MODE", raising=False)
    for url in ("/api/v2/finance/facts", "/api/v2/finance/facts?limit=abc&as_known_at=zzz", "/api/v2/finance/facts/fct_x/revisions", "/api/v2/context/events?event_type=%00",
                "/api/v2/context/events/evt_x"):
        response = client.get(url)
        assert response.status_code == 403 and response.json() == {"detail": {"schema_version": "P11_V1", "code": "CONTEXT_DISABLED"}}, url
    monkeypatch.setenv("TR_CONTEXT_FIXTURE_MODE", "1")
    monkeypatch.delenv("TR_CONTEXT_DB_PATH", raising=False)
    assert client.get("/api/v2/finance/facts").json()["detail"]["code"] == "CONTEXT_STORE_UNCONFIGURED"


def test_without_a_blob_root_or_an_active_p11_schema_the_endpoints_are_unavailable_and_p10_still_works(tmp_path, monkeypatch):
    env = make_env11(tmp_path)
    monkeypatch.setenv("TR_CONTEXT_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_CONTEXT_DB_PATH", str(tmp_path / "context.db"))
    monkeypatch.setattr(context_service, "now", lambda: NOW + timedelta(minutes=1))
    monkeypatch.setattr(service, "now", lambda: NOW + timedelta(minutes=1))
    monkeypatch.delenv("TR_CONTEXT_BLOB_ROOT", raising=False)
    client = ops_client(app, tmp_path, monkeypatch)
    assert client.get("/api/v2/finance/facts").json()["detail"] == {"schema_version": "P11_V1", "code": "BLOBS_UNCONFIGURED"}
    monkeypatch.setenv("TR_CONTEXT_BLOB_ROOT", str(tmp_path / "blobs"))
    env.knowledge.downgrade()                                                                    # logical rollback of P11 only
    for url in ("/api/v2/finance/facts", "/api/v2/context/events"):
        response = client.get(url)
        assert response.status_code == 503 and response.json()["detail"]["code"] == "KNOWLEDGE_NOT_ACTIVE"
    assert client.get("/api/v2/context/documents").status_code == 200 and client.get("/api/v2/context/sources").status_code == 200    # the P10 reader is unaffected
    env.knowledge.upgrade()
    assert client.get("/api/v2/finance/facts").status_code == 200


def test_facts_are_typed_complete_and_resolve_to_visible_evidence(api):
    seed_facts(api)
    response = get(api, "/api/v2/finance/facts", issuer_id="iss_a")
    assert response.status_code == 200
    body = FactsEnvelope.model_validate(response.json())
    assert body.rights_mode == "SYNTHETIC_ONLY" and body.taxonomy_version == "FIN_TAXONOMY_V1" and body.total == 4 and body.withheld == 0
    revenue = next(f for f in body.facts if f.concept == "revenue" and str(f.period_end) == "2026-09-30")
    assert (revenue.value_reported, revenue.value_base, revenue.scale, revenue.currency, revenue.consolidation, revenue.period_type) == ("1250.5", "12505000000", "CRORES", "INR", "CONSOLIDATED", "QUARTER")
    assert revenue.evidence.passage.startswith("Revenue from operations") and "1,250.50" in revenue.evidence.passage and revenue.evidence.document_hash
    assert revenue.first_known_at > revenue.filing_published_at and revenue.pit_eligible and revenue.latest_known
    assert not {"body", "content", "text"} & set(response.json()["facts"][0])
    zero = next(f for f in body.facts if f.concept == "ebitda" and str(f.period_end) == "2026-09-30")
    missing = next(f for f in body.facts if f.concept == "ebitda" and str(f.period_end) == "2025-09-30")
    assert (zero.value_state, zero.value_base) == ("REPORTED", "0") and (missing.value_state, missing.value_base) == ("NOT_REPORTED", None)         # distinct on the wire too


def test_filters_pagination_and_typed_errors(api):
    seed_facts(api)
    seen, cursor = [], None
    while True:
        params = {"limit": 1, **({"cursor": cursor} if cursor else {})}
        body = get(api, "/api/v2/finance/facts", **params).json()
        seen += [f["revision_id"] for f in body["facts"]]
        cursor = body["next_cursor"]
        if not cursor:
            break
    assert len(seen) == len(set(seen)) == 4                                                          # stable, no gaps or repeats
    assert get(api, "/api/v2/finance/facts", concept="ebitda").json()["total"] == 2
    assert get(api, "/api/v2/finance/facts", period_end="2025-09-30").json()["total"] == 2
    assert get(api, "/api/v2/finance/facts", consolidation="STANDALONE").json()["total"] == 0
    assert get(api, "/api/v2/finance/facts", issuer_id="iss_b").json()["facts"] == []
    for params, code in (({"limit": 0}, "INVALID_LIMIT"), ({"limit": 101}, "INVALID_LIMIT"), ({"concept": "mystery"}, "UNKNOWN_CONCEPT"), ({"consolidation": "GROUP"}, "INVALID_CONSOLIDATION"),
                         ({"cursor": "%%%"}, "INVALID_CURSOR"), ({"cursor": "WyJhIl0"}, "INVALID_CURSOR"), ({"as_known_at": "2026-11-01T10:00:00"}, "INVALID_AS_KNOWN_AT"),
                         ({"as_known_at": "2999-01-01T00:00:00Z"}, "IN_FUTURE_AS_KNOWN_AT")):
        response = get(api, "/api/v2/finance/facts", **params)
        assert response.status_code == 422 and response.json() == {"detail": {"schema_version": "P11_V1", "code": code}}, params
    for params in ({"limit": "abc"}, {"issuer_id": "a'; drop table x;--"}, {"period_end": "not-a-date"}, {"issuer_id": "x" * 65}):
        response = get(api, "/api/v2/finance/facts", **params)
        assert response.status_code == 422 and response.json()["detail"] == {"schema_version": "P11_V1", "code": "INVALID_QUERY"}, params


def restated(api):
    api.ingest(FIN, [stmt("q2fy26", [("Revenue from operations", "1,250.50", "1,100.00")])])
    api.normalizer.normalize_pending()
    t1 = api.clock.now
    api.clock.advance(days=20)
    api.ingest(FIN, [stmt("q2fy26r", [("Revenue from operations", "1,240.00", "1,100.00")], published="2026-11-18T09:00:00+05:30")])
    api.normalizer.normalize_pending()
    return t1


def test_as_known_at_never_leaks_a_later_vintage_but_the_latest_is_served_by_default(api):
    t1 = restated(api)
    now_view = get(api, "/api/v2/finance/facts", concept="revenue", period_end="2026-09-30").json()
    assert [f["value_reported"] for f in now_view["facts"]] == ["1240"] and now_view["facts"][0]["revision_no"] == 2
    past = get(api, "/api/v2/finance/facts", concept="revenue", period_end="2026-09-30", as_known_at=(t1 + timedelta(hours=1)).isoformat()).json()
    assert [f["value_reported"] for f in past["facts"]] == ["1250.5"] and past["facts"][0]["revision_no"] == 1
    assert get(api, "/api/v2/finance/facts", concept="revenue", as_known_at=(t1 - timedelta(days=1)).isoformat()).json()["facts"] == []
    fact_id = now_view["facts"][0]["fact_id"]
    history = HistoryEnvelope.model_validate(get(api, f"/api/v2/finance/facts/{fact_id}/revisions").json())
    assert [(r.revision_no, r.value_reported) for r in history.revisions] == [(1, "1250.5"), (2, "1240")] and history.revisions[1].supersedes_revision_id == history.revisions[0].revision_id
    early = HistoryEnvelope.model_validate(get(api, f"/api/v2/finance/facts/{fact_id}/revisions", as_known_at=(t1 + timedelta(hours=1)).isoformat()).json())
    assert [r.revision_no for r in early.revisions] == [1] and early.revisions[0].latest_known
    assert get(api, "/api/v2/finance/facts/fct_unknown/revisions").json()["detail"]["code"] == "FACT_NOT_FOUND"


def test_L3_current_rights_and_retention_govern_even_the_as_known_reconstruction(api):
    t1 = restated(api)
    then = (t1 + timedelta(hours=1)).isoformat()
    assert get(api, "/api/v2/finance/facts", concept="revenue", as_known_at=then).json()["total"] == 2
    for revoke, expect in (((Operation.DISPLAY, "document_excerpt"), 0), ((Operation.DISPLAY, "document_metadata"), 0), ((Operation.RETAIN, "document_text"), 0), ((Operation.RETAIN, "document_metadata"), 0)):
        api.set_rights(rights11(revoke=(revoke,)))
        body = get(api, "/api/v2/finance/facts", concept="revenue", as_known_at=then).json()
        assert body["total"] == expect and body["facts"] == [] and body["withheld"] >= 1, revoke                        # nothing is shown; the count is of what was held back
    api.set_rights(rights11(revoke_derived_at=api.clock.now - timedelta(minutes=1)))
    assert get(api, "/api/v2/finance/facts", as_known_at=then).json()["facts"] == []                                  # derived-data right withdrawn: a historical view cannot bypass it
    api.set_rights(rights11())
    assert get(api, "/api/v2/finance/facts", as_known_at=then).json()["total"] >= 2
    api.clock.advance(days=40)                                                                                          # text retention has ended
    expired = get(api, "/api/v2/finance/facts", as_known_at=then).json()
    assert expired["facts"] == [] and expired["withheld"] >= 2                                                         # the evidence is no longer accessible, so the fact is not published


def test_a_fact_whose_evidence_cannot_be_verified_is_withheld(api):
    seed_facts(api)
    doc = api.docs()[0]
    path = next(p for p in api.blobs.root.rglob("*") if p.is_file() and p.name == doc["content_hash"])
    path.write_bytes(b"tampered")
    body = get(api, "/api/v2/finance/facts").json()
    assert body["facts"] == [] and body["withheld"] == 4                                                               # a corrupted blob cannot back any figure


def test_a_revoked_source_is_removed_from_every_read(api):
    seed_facts(api)
    api.ingest(FILINGS, [filing("f1", DIVIDEND)])
    api.normalizer.normalize_pending()
    assert get(api, "/api/v2/context/events").json()["total"] >= 1
    api.set_rights(rights11(revoke=((Operation.RETAIN, "document_metadata"),)))
    api.runner.reconcile(); api.normalizer.reconcile()
    assert get(api, "/api/v2/finance/facts").json()["facts"] == []
    events = get(api, "/api/v2/context/events").json()
    assert events["events"] == [] and events["withheld"] >= 1
    assert get(api, "/api/v2/context/events/evt_" + "0" * 24).json()["detail"]["code"] == "EVENT_NOT_FOUND"


def seed_events(api):
    api.ingest(FILINGS, [filing("f1", DIVIDEND)])
    api.clock.advance(hours=2)
    api.ingest("synthetic_news", [replace(raw("n1", body=("Alpha declares dividend. " + DIVIDEND.replace("5.50", "6.00")).encode(), mime="text/plain", source_type="LICENSED_NEWS",
                                               context={"publisher": "Wire", "license_ref": "L1"}), event_date_raw="2026-10-30")])
    api.normalizer.normalize_pending()


def test_events_carry_clocks_clusters_entities_and_claims_with_honest_verification(api):
    seed_events(api)
    body = EventsEnvelope.model_validate(get(api, "/api/v2/context/events").json())
    assert body.total == 2 and body.taxonomy_version == "EVENT_TAXONOMY_V1"
    filing_event = next(e for e in body.events if e.source_authority == 3)
    news_event = next(e for e in body.events if e.source_authority == 1)
    assert filing_event.cluster.cluster_id == news_event.cluster.cluster_id and filing_event.cluster.size == 2 and filing_event.cluster.contested is True
    assert filing_event.cluster.primary_event_id == filing_event.event_id == news_event.cluster.primary_event_id
    assert filing_event.issuer_ids == ["iss_a"] and filing_event.entities[0].status == "RESOLVED" and set(filing_event.entities[0].listing_ids) == {"lst_iss_a", "lst_iss_a_bse"}
    assert filing_event.occurred_date.isoformat() == "2026-10-30" and filing_event.published_at < filing_event.available_at and filing_event.time_state == "CLEAR" and filing_event.pit_eligible
    f_claim, n_claim = filing_event.claims[0], news_event.claims[0]
    assert (f_claim.object, n_claim.object) == ("5.50", "6.00") and n_claim.contradicted_by == [f_claim.claim_id] and f_claim.contradicted_by == [n_claim.claim_id]
    assert f_claim.verification_state == "CONFIRMED_FILING_FACT"                                                      # a filing fact is not downgraded by an unverified report that disagrees
    assert n_claim.verification_state == "CONTESTED"                                                                  # the unverified report is
    assert "dividend of Rs. 5.50" in f_claim.evidence.passage and f_claim.evidence.document_id == filing_event.document_id
    only_primary = get(api, "/api/v2/context/events", primary_only=True).json()
    assert [e["event_id"] for e in only_primary["events"]] == [filing_event.event_id]
    detail = EventDetailEnvelope.model_validate(get(api, f"/api/v2/context/events/{news_event.event_id}").json())
    assert set(detail.cluster_members) == {filing_event.event_id, news_event.event_id}


def test_two_official_filings_that_disagree_are_both_contested(api):
    api.ingest(FILINGS, [filing("f1", DIVIDEND), filing("f2", DIVIDEND.replace("5.50", "7.00"))])
    api.normalizer.normalize_pending()
    states = {c["object"]: c["verification_state"] for e in get(api, "/api/v2/context/events").json()["events"] for c in e["claims"]}
    assert states == {"5.50": "CONTESTED", "7.00": "CONTESTED"}


def test_event_as_of_excludes_later_availability_and_filters_work(api):
    seed_events(api)
    t_mid = api.clock.now - timedelta(hours=1)
    early = get(api, "/api/v2/context/events", as_of=t_mid.isoformat()).json()
    assert [e["source_authority"] for e in early["events"]] == [3] and early["events"][0]["cluster"]["size"] == 1 and early["events"][0]["cluster"]["contested"] is False   # the later contradicting report did not exist yet
    assert get(api, "/api/v2/context/events", issuer_id="iss_b").json()["events"] == []
    assert get(api, "/api/v2/context/events", event_type="CAPITAL_ALLOCATION").json()["total"] == 2 and get(api, "/api/v2/context/events", event_type="LITIGATION").json()["total"] == 0
    seen, cursor = [], None
    while True:
        page = get(api, "/api/v2/context/events", limit=1, **({"cursor": cursor} if cursor else {})).json()
        seen += [e["event_id"] for e in page["events"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(seen) == len(set(seen)) == 2
    for params, code in (({"event_type": "NOPE"}, "INVALID_EVENT_TYPE"), ({"limit": 0}, "INVALID_LIMIT"), ({"cursor": "!!"}, "INVALID_CURSOR"), ({"as_of": "2026-11-01T10:00:00"}, "INVALID_AS_OF")):
        response = get(api, "/api/v2/context/events", **params)
        assert response.status_code == 422 and response.json()["detail"]["code"] == code, params


def test_claims_whose_evidence_is_no_longer_accessible_are_not_published(api):
    seed_events(api)
    api.set_rights(rights11(revoke=((Operation.DISPLAY, "document_excerpt"),)))
    events = get(api, "/api/v2/context/events").json()["events"]
    assert events and all(e["claims"] == [] for e in events)                                                          # events exist as metadata; claims need shown evidence
    api.set_rights(rights11())
    api.clock.advance(days=40)
    assert all(e["claims"] == [] for e in get(api, "/api/v2/context/events").json()["events"])                       # purged-by-retention text: no claim can be shown
    assert get(api, "/api/v2/context/events").json()["total"] == 2                                                    # the event metadata remains


def test_openapi_documents_the_new_endpoints_with_typed_errors():
    paths = app.openapi()["paths"]
    for path in ("/api/v2/finance/facts", "/api/v2/finance/facts/{fact_id}/revisions", "/api/v2/context/events", "/api/v2/context/events/{event_id}"):
        assert {"200", "403", "404", "422", "503"} <= paths[path]["get"]["responses"].keys(), path
        assert set(paths[path]) == {"get"}


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
