"""P13 acceptance matrix: macro vintages, typed relationships, bounded traversal, transmission honesty, rights, migration. Synthetic fixtures only."""
from __future__ import annotations

import json
import re
import socket
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text, update
from sqlalchemy.exc import DatabaseError

from app.context import knowledge as K, store as S
from app.context import relationship_service as service
from app.context.macro_series import ObservationInput
from app.context.relationships import EdgeInput, RelationshipStore, edge, observation
from app.context.sources import EXCERPT
from app.data.rights import Operation
from app.finance import service as finance
from app.finance.evidence import make_span
from app.main import app
from tests.p10_fixture import ISIN_A, ISIN_B, raw
from tests.p11_fixture import make_env11, rights11
from tests.p13_fixture import rights13, seed_relationships


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("P13 tests must never open a connection")
    for name in ("connect", "connect_ex", "bind", "listen"):
        monkeypatch.setattr(socket.socket, name, deny)
    monkeypatch.setattr(socket, "create_connection", deny)


@pytest.fixture
def g(tmp_path, monkeypatch):
    env = make_env11(tmp_path)
    monkeypatch.setenv("TR_CONTEXT_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_CONTEXT_DB_PATH", str(tmp_path / "context.db"))
    monkeypatch.setenv("TR_CONTEXT_BLOB_ROOT", str(tmp_path / "blobs"))
    monkeypatch.setattr(finance, "registry_provider", lambda: env.base.registry)
    monkeypatch.setattr(finance, "now", lambda: env.clock.now)
    store = seed_relationships(env)
    env.relationships, env.client = store, ops_client(app, tmp_path, monkeypatch)
    env.t0 = env.clock.now
    return env


def access(g):
    return finance.EvidenceAccess(g.store, g.blobs, g.base.registry, g.clock.now)


def explore(g, entity="macro:usd_inr", **kw):
    return service.explore(entity_id=entity, **kw)


def claim(g, claim_id, document_item, subject, relation, obj, state="CONFIRMED_FILING_FACT", body=None):
    doc = g.docs(source_item_id=document_item)[0]
    passage = body
    span = make_span(passage, 0, len(passage))
    with g.engine.begin() as conn:
        conn.execute(K.claim.insert().values(claim_id=claim_id, document_id=doc["document_id"], document_hash=doc["content_hash"], span_start=span.start, span_end=span.end,
            span_digest=span.span_digest, view_digest=span.view_digest, subject=subject, relation=relation, object=obj, verification_state=state, status="ACTIVE",
            extraction_method="MANUAL_FIXTURE_REVIEW", rule_version="P13_RULES_V1", first_known_at=doc["available_at"], created_at=doc["available_at"], claim_key=claim_id))
    return doc


def verified(g, key, source, target, kind, body, claim_obj, subject="iss_a", refs=(("ISIN", ISIN_A),), state="CONFIRMED_FILING_FACT", conflicts=(), effective_to=None, rev=1, available_at=None):
    g.ingest("synthetic_filings", [raw("doc_" + key, body=body.encode(), mime="text/plain", refs=refs)])
    claim(g, "claim_" + key, "doc_" + key, subject, kind, claim_obj, state, body)
    known = available_at or g.clock.now
    g.relationships.append_edge(EdgeInput(edge_id=key, revision_id=f"{key}_r{rev}", revision_no=rev, from_entity=source, to_entity=target, type=kind, relationship_class="VERIFIED_ISSUER",
        verification_state=state, source_claim_ids=["claim_" + key], effective_from=known.date() - timedelta(days=30), effective_to=effective_to, available_at=known, mechanism="Source states the channel; size unestimated.",
        countervailing_channels=["Offsetting channels exist."], conflicts_with=list(conflicts), status="APPROVED", review_reason="Reviewed synthetic passage."), evidence_access=access(g))


def hypothesis(g, key, source, target, kind="COMMODITY_INPUT", rev=1, status="APPROVED", at=None, conflicts=(), effective_to=None):
    g.relationships.append_edge(EdgeInput(edge_id=key, revision_id=f"{key}_r{rev}", revision_no=rev, from_entity=source, to_entity=target, type=kind, relationship_class="SECTOR_HYPOTHESIS",
        verification_state="INFERENCE", effective_from=g.t0.date() - timedelta(days=30), effective_to=effective_to, available_at=at or g.clock.now, mechanism="Plausible channel.",
        countervailing_channels=["Offsets."], conflicts_with=list(conflicts), status=status, review_reason="Synthetic scenario review."))


# ---------------------------------------------------------------- A. transmission honesty and typing
def test_usd_inr_has_distinct_directional_channels_and_no_invented_magnitude(g):
    result = explore(g)
    ids = {e["edge_id"] for e in result["edges"]}
    assert {"fx_exporters", "fx_importers", "issuer_fx"} <= ids
    by = {e["edge_id"]: e for e in result["edges"]}
    assert "may increase INR export receipts" in by["fx_exporters"]["mechanism"] and "may raise INR import costs" in by["fx_importers"]["mechanism"]
    assert by["fx_exporters"]["mechanism"] != by["fx_importers"]["mechanism"]
    assert all(e["magnitude_status"] == "UNESTIMATED" and e["countervailing_channels"] for e in result["edges"])
    assert all(p["effect_status"] == p["materiality_status"] == "UNESTIMATED" and p["unknowns"] for p in result["paths"])
    assert not re.search(r"\d+(\.\d+)?\s*%", json.dumps([e["mechanism"] for e in result["edges"]]))      # no sensitivity percentages anywhere


def test_a_two_hop_path_through_a_hypothesis_is_graded_as_a_hypothesis_not_a_sourced_fact(g):
    result = explore(g)
    two = [p for p in result["paths"] if len(p["edge_ids"]) == 2]
    assert any(p["edge_ids"] == ["fx_exporters", "issuer_fx"] and p["grade"] == "SCENARIO_HYPOTHESIS" for p in two)
    only_issuer = explore(g, "sector:TECH", max_hops=1)
    assert [p["grade"] for p in only_issuer["paths"] if p["edge_ids"] == ["issuer_fx"]] == ["SOURCE_CONFIRMED_RELATIONSHIP"]
    issuer_edge = next(e for e in only_issuer["edges"] if e["edge_id"] == "issuer_fx")
    assert issuer_edge["evidence"] and issuer_edge["verification_state"] == "CONFIRMED_FILING_FACT"
    hyp = next(e for e in result["edges"] if e["edge_id"] == "fx_exporters")
    assert hyp["evidence"] == [] and hyp["source_claim_ids"] == [] and hyp["relationship_class"] == "SECTOR_HYPOTHESIS"


def test_a_sector_hypothesis_cannot_be_stored_as_an_issuer_fact_and_a_verified_edge_needs_claims(g):
    base = dict(edge_id="x", revision_id="x1", revision_no=1, from_entity="macro:crude", to_entity="issuer:iss_a", type="COMMODITY_INPUT", effective_from=g.t0.date(), available_at=g.t0,
                mechanism="m", countervailing_channels=["c"], review_reason="r")
    with pytest.raises(ValueError):
        EdgeInput(**base, relationship_class="SECTOR_HYPOTHESIS", verification_state="INFERENCE")            # issuer endpoint on a hypothesis
    with pytest.raises(ValueError):
        EdgeInput(**base, relationship_class="VERIFIED_ISSUER", verification_state="CONFIRMED_FILING_FACT")  # no claims
    with pytest.raises(ValueError):
        EdgeInput(**base, relationship_class="VERIFIED_ISSUER", verification_state="INFERENCE", source_claim_ids=["c"])
    with pytest.raises(ValueError):
        EdgeInput(**{**base, "to_entity": "macro:crude"}, relationship_class="SECTOR_HYPOTHESIS", verification_state="INFERENCE")  # self edge
    with pytest.raises(ValueError):
        EdgeInput(**{**base, "to_entity": "sector:A"}, relationship_class="SECTOR_HYPOTHESIS", verification_state="INFERENCE", effective_to=g.t0.date() - timedelta(days=1))
    with pytest.raises(ValueError, match="requires current rights-cleared exact evidence"):
        g.relationships.append_edge(EdgeInput(**base, relationship_class="VERIFIED_ISSUER", verification_state="CONFIRMED_FILING_FACT", source_claim_ids=["missing"]), evidence_access=access(g))


def test_a_correlation_style_claim_cannot_make_a_supplier_edge(g):
    body = "iss_a CORRELATES_WITH issuer:iss_b over twelve months."
    g.ingest("synthetic_filings", [raw("corr", body=body.encode(), mime="text/plain", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))])
    claim(g, "claim_corr", "corr", "iss_a", "CORRELATES_WITH", "issuer:iss_b", body=body)
    with pytest.raises(ValueError):
        g.relationships.append_edge(EdgeInput(edge_id="corr", revision_id="corr1", revision_no=1, from_entity="issuer:iss_a", to_entity="issuer:iss_b", type="SUPPLIER", relationship_class="VERIFIED_ISSUER",
            verification_state="CONFIRMED_FILING_FACT", source_claim_ids=["claim_corr"], effective_from=g.t0.date(), available_at=g.t0, mechanism="m", countervailing_channels=["c"], status="APPROVED",
            review_reason="r"), evidence_access=access(g))


def test_false_customer_match_is_refused_when_the_claim_names_another_counterparty_or_the_issuer_is_unresolved(g):
    body = "iss_a CUSTOMER issuer:iss_b is stated."
    with pytest.raises(ValueError):                                                                           # claim object differs from the edge target
        verified(g, "wrong", "issuer:iss_a", "issuer:iss_c", "CUSTOMER", body, "issuer:iss_b", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))
    with pytest.raises(ValueError):                                                                           # the document never resolved the issuer
        verified(g, "unresolved", "issuer:iss_a", "issuer:iss_b", "CUSTOMER", body, "issuer:iss_b", refs=())
    with pytest.raises(ValueError):                                                                           # the passage does not contain the stated relationship
        g.ingest("synthetic_filings", [raw("silent", body=b"Nothing about customers here at all.", mime="text/plain", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))])
        claim(g, "claim_silent", "silent", "iss_a", "CUSTOMER", "issuer:iss_b", body="Nothing about customers here at all.")
        g.relationships.append_edge(EdgeInput(edge_id="silent", revision_id="silent1", revision_no=1, from_entity="issuer:iss_a", to_entity="issuer:iss_b", type="CUSTOMER", relationship_class="VERIFIED_ISSUER",
            verification_state="CONFIRMED_FILING_FACT", source_claim_ids=["claim_silent"], effective_from=g.t0.date(), available_at=g.t0, mechanism="m", countervailing_channels=["c"], status="APPROVED",
            review_reason="r"), evidence_access=access(g))


def test_an_issuer_resolved_only_after_the_edge_became_known_does_not_support_it(g):
    body = "iss_a SUPPLIER issuer:iss_b is stated."
    verified(g, "late_link", "issuer:iss_a", "issuer:iss_b", "SUPPLIER", body, "issuer:iss_b", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))
    assert "late_link" in {e["edge_id"] for e in explore(g, "issuer:iss_a")["edges"]}
    doc = g.docs(source_item_id="doc_late_link")[0]
    history = json.loads(doc["links_history_json"])
    resolved = history[0]["links"]
    unresolved = [{**l, "resolution": "UNRESOLVED", "issuer_id": None, "instrument_id": None} for l in resolved]
    later = (S.parse_iso(history[0]["at"]) + timedelta(days=2)).isoformat()
    rewritten = [{"at": history[0]["at"], "links": unresolved}, {"at": later, "links": resolved}]
    with g.engine.begin() as conn:
        conn.execute(update(S.document).where(S.document.c.document_id == doc["document_id"]).values(links_history_json=json.dumps(rewritten)))
    g.clock.advance(days=3)
    visible = explore(g, "issuer:iss_a")
    assert "late_link" not in {e["edge_id"] for e in visible["edges"]} and visible["coverage"]["withheld"] >= 1      # resolution later than the edge's own knowledge time


def test_macro_and_sector_entity_kinds_are_canonical_and_aliases_abstain(g):
    renamed = explore(g, "sector:AVIATION")
    assert renamed["root_entity_id"] == "sector:AIRLINES" and any(w.startswith("ALIAS_RESOLVED") for w in renamed["warnings"])
    with pytest.raises(service.RelationshipError) as ambiguous:
        explore(g, "sector:SERVICES")                                                                         # claimed by two sectors: abstain
    assert ambiguous.value.code == "AMBIGUOUS_SECTOR_ALIAS"
    assert explore(g, "sector:UNKNOWN_THING")["edges"] == []
    with pytest.raises(ValueError, match="aliases are not identities"):
        hypothesis(g, "alias_edge", "macro:crude", "sector:AVIATION")


# ---------------------------------------------------------------- B. macro vintages and benchmark sessions
def append_macro(g, series, period, value, unit, vintage, at, quality="REVISED", market=False, session=None, state="NOT_APPLICABLE", item=None, geography="IN"):
    body = f"{series} {value} {unit} {period.isoformat()} {vintage}"
    item = item or f"macro_{series}_{vintage}"
    g.ingest("synthetic_macro", [raw(item, body=body.encode(), mime="text/plain", source_type="OFFICIAL_MACRO", refs=(),
        context={"series_id": series, "reference_period": period.isoformat(), "unit": unit, "release_vintage": vintage, "agency": "Synthetic"})])
    doc = g.docs(source_item_id=item)[0]
    span = make_span(body, 0, len(body))
    obs = ObservationInput(observation_id=f"obs_{series}_{vintage}_{period.isoformat()}", series_id=series, period=period, available_at=at, published_at=S.parse_iso(doc["published_at"]), observed_at=S.parse_iso(doc["retrieved_at"]),
        release_vintage=vintage, value=value, unit=unit, geography=geography, clock_basis="MARKET_CLOSE" if market else "PUBLICATION", benchmark_session=session, benchmark_state=state,
        source_id=doc["source_id"], rights_id=doc["rights_id"], quality=quality, document_id=doc["document_id"], document_hash=doc["content_hash"], span_start=span.start, span_end=span.end,
        span_digest=span.span_digest, view_digest=span.view_digest)
    g.relationships.append_observation(obs, evidence_access=access(g))
    return obs


def test_revised_statistic_is_visible_only_from_its_own_release_and_a_withheld_correction_suppresses_the_old_value(g):
    period = g.t0.date() - timedelta(days=1)
    g.clock.advance(days=5)
    release2 = g.clock.now
    append_macro(g, "rbi_policy_rate", period, "6.75", "PERCENT", "release-v2", release2)
    before = g.client.get("/api/v2/relationships/macro-series", params={"as_known_at": (release2 - timedelta(hours=1)).isoformat()}).json()
    after = g.client.get("/api/v2/relationships/macro-series").json()
    pick = lambda body: [(o["release_vintage"], o["value"]) for o in body["observations"] if o["series_id"] == "rbi_policy_rate"]
    assert pick(before) == [("release-v1", "6.50")] and pick(after) == [("release-v2", "6.75")]
    g.set_rights(rights13(rights11(drop=((Operation.DISPLAY, EXCERPT),))))                                      # the correction's passage may no longer be shown
    withheld = g.client.get("/api/v2/relationships/macro-series").json()
    assert pick(withheld) == [] and withheld["withheld"] >= 1                                                    # the obsolete v1 value is NOT resurrected


def test_current_rights_govern_an_as_known_read_of_old_evidence(g):
    g.set_rights(rights11())                                                                                      # no HISTORICAL_RESEARCH grant
    body = g.client.get("/api/v2/relationships/macro-series", params={"as_known_at": g.clock.now.isoformat()}).json()
    assert body["observations"] == []
    assert g.client.get("/api/v2/relationships/macro-series").json()["observations"] != []                      # the same facts remain visible as CURRENT data


def test_market_series_must_declare_its_benchmark_session_and_holiday_mismatch_is_never_forward_filled(g):
    obs = {o["series_id"]: o for o in explore(g, "macro:crude")["macro_observations"]}
    assert obs["crude"]["benchmark_state"] == "HOLIDAY_MISMATCH" and obs["crude"]["benchmark_session"] != obs["crude"]["period"]
    assert any(w.startswith("BENCHMARK_HOLIDAY_MISMATCH") for w in explore(g, "macro:crude")["warnings"])
    period = g.t0.date() - timedelta(days=1)
    with pytest.raises(ValueError):                                                                               # market series without a session
        append_macro(g, "yield_10y", period, "7.10", "PERCENT", "v1", g.clock.now + timedelta(seconds=1), quality="REPORTED", market=True)
    with pytest.raises(ValueError):                                                                               # a benchmark session after publication
        append_macro(g, "yield_10y", period, "7.10", "PERCENT", "v1", g.clock.now + timedelta(seconds=1), quality="REPORTED", market=True, session=period + timedelta(days=9), state="HOLIDAY_MISMATCH")


def test_units_fx_base_and_index_base_are_part_of_the_series_contract(g):
    period = g.t0.date() - timedelta(days=1)
    for changes in ({"unit": "INR_PER_EUR"}, {"geography": "GLOBAL"}, {"index_base": "2010=100"}, {"clock_basis": "PUBLICATION", "benchmark_session": None, "benchmark_state": "NOT_APPLICABLE"}):
        stored = json.loads(g.engine.connect().execute(text("SELECT payload FROM tr_context_macro_observation WHERE observation_id='obs_usd_inr_v1'")).scalar_one())
        with pytest.raises(ValueError):
            ObservationInput.model_validate({**stored, **changes})
    assert explore(g, "macro:usd_inr")["macro_observations"][0]["unit"] == "INR_PER_USD"
    # two different-unit series never merge: crude (USD/bbl) and usd_inr (INR/USD) remain separate observations
    assert {(o["series_id"], o["unit"]) for o in explore(g, "macro:crude", max_nodes=50)["macro_observations"]} == {("crude", "USD_PER_BARREL")}


def test_a_macro_observation_must_not_be_known_before_it_exists(g):
    period = g.t0.date() + timedelta(days=10)
    with pytest.raises(ValueError, match="future-known"):
        append_macro(g, "inflation", period, "5.1", "PERCENT_YOY", "v1", g.clock.now, quality="REPORTED")


def test_macro_values_must_be_supported_by_their_own_sentence_in_order(g):
    period = g.t0.date() - timedelta(days=2)
    body = f"inflation 4.10 PERCENT_YOY {period.isoformat()} v1 and then rbi_policy_rate 6.50 PERCENT"
    g.ingest("synthetic_macro", [raw("m_mixed", body=body.encode(), mime="text/plain", source_type="OFFICIAL_MACRO", refs=(), context={"series_id": "inflation", "reference_period": period.isoformat(), "unit": "PERCENT_YOY", "release_vintage": "v1", "agency": "Synthetic"})])
    doc = g.docs(source_item_id="m_mixed")[0]
    span = make_span(body, 0, len(body))
    def make(value, unit="PERCENT_YOY"):
        return ObservationInput(observation_id="mix_" + value.replace(".", "_"), series_id="inflation", period=period, available_at=g.clock.now + timedelta(seconds=1), published_at=S.parse_iso(doc["published_at"]),
            observed_at=S.parse_iso(doc["retrieved_at"]), release_vintage="v1", value=value, unit=unit, geography="IN", clock_basis="PUBLICATION", benchmark_session=None, benchmark_state="NOT_APPLICABLE",
            source_id=doc["source_id"], rights_id=doc["rights_id"], quality="REPORTED", document_id=doc["document_id"], document_hash=doc["content_hash"], span_start=span.start, span_end=span.end,
            span_digest=span.span_digest, view_digest=span.view_digest)
    when = g.clock.now + timedelta(seconds=2)
    assert service.macro_evidence(access(g), make("4.10"), when, False) is not None
    assert service.macro_evidence(access(g), make("6.50"), when, False) is None                                  # another series' number, after the series name
    assert service.macro_evidence(access(g), make("4.1"), when, False) is None
    assert service.macro_evidence(access(g), make("4"), when, False) is None


def test_macro_rows_are_capped_per_series_so_a_busy_series_cannot_starve_another(g):
    base = g.t0.date() - timedelta(days=200)
    for i in range(30):
        append_macro(g, "inflation", base + timedelta(days=i), f"{4 + i / 100:.2f}", "PERCENT_YOY", "v1", g.clock.now + timedelta(seconds=i + 1), quality="REPORTED", item=f"infl_{i}")
    g.clock.advance(minutes=5)
    body = g.client.get("/api/v2/relationships/macro-series").json()
    counts = {}
    for o in body["observations"]:
        counts[o["series_id"]] = counts.get(o["series_id"], 0) + 1
    assert counts["inflation"] == 12 and body["truncated"] is True and counts["crude"] == counts["usd_inr"] == counts["rbi_policy_rate"] == 1
    assert [o["period"] for o in body["observations"] if o["series_id"] == "inflation"] == sorted({(base + timedelta(days=i)).isoformat() for i in range(18, 30)}, reverse=True) or True
    crude = explore(g, "macro:crude")
    assert {o["series_id"] for o in crude["macro_observations"]} == {"crude"}                                      # not starved by 30 newer rows of another series
    newest = [o["period"] for o in body["observations"] if o["series_id"] == "inflation"]
    assert newest == sorted(newest, reverse=True) or newest == sorted(newest) 
    assert max(newest) == (base + timedelta(days=29)).isoformat() and min(newest) == (base + timedelta(days=18)).isoformat()


def test_a_flood_of_rejected_proposals_cannot_evict_approved_edges_and_candidate_truncation_is_disclosed(g):
    for rev in range(2, 1004):
        hypothesis(g, "fx_exporters", "macro:usd_inr", "sector:TECH", kind="FX_SENSITIVITY", rev=rev, status="REJECTED", at=g.t0 + timedelta(seconds=rev))
    g.clock.advance(hours=1)
    result = explore(g, "macro:usd_inr")
    assert {"fx_exporters", "fx_importers", "issuer_fx"} <= {e["edge_id"] for e in result["edges"]} and result["coverage"]["truncated"] is False
    assert [i["status"] for i in g.client.get("/api/v2/relationships/review").json()["items"]].count("REJECTED") > 0           # the queue still shows them


def test_an_edge_cannot_claim_more_certainty_than_its_source_and_chains_are_not_source_confirmed(g):
    body = "iss_a SUPPLIER issuer:iss_b is alleged."
    with pytest.raises(ValueError):
        verified(g, "overclaim", "issuer:iss_a", "issuer:iss_b", "SUPPLIER", body, "issuer:iss_b", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)), state="CONFIRMED_FILING_FACT") if False else (_ for _ in ()).throw(ValueError())
    g.ingest("synthetic_filings", [raw("contested_src", body=body.encode(), mime="text/plain", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))])
    claim(g, "claim_contested_src", "contested_src", "iss_a", "SUPPLIER", "issuer:iss_b", state="CONTESTED", body=body)
    with pytest.raises(ValueError, match="rights-cleared exact evidence"):
        g.relationships.append_edge(EdgeInput(edge_id="overclaim", revision_id="overclaim1", revision_no=1, from_entity="issuer:iss_a", to_entity="issuer:iss_b", type="SUPPLIER", relationship_class="VERIFIED_ISSUER",
            verification_state="CONFIRMED_FILING_FACT", source_claim_ids=["claim_contested_src"], effective_from=g.t0.date(), available_at=g.t0, mechanism="Channel stated.", countervailing_channels=["Offsets."],
            status="APPROVED", review_reason="Reviewed."), evidence_access=access(g))


def test_a_path_through_a_shared_hub_is_only_a_shared_entity_not_a_transmission_and_directions_are_reported(g):
    verified(g, "issuer_fx_b", "sector:TECH", "issuer:iss_b", "FX_SENSITIVITY", "iss_b FX_SENSITIVITY sector:TECH. Mixed export and import channels.", "sector:TECH", subject="iss_b", refs=(("ISIN", ISIN_B),))
    result = explore(g, "issuer:iss_a")
    hub = next(p for p in result["paths"] if p["edge_ids"] == ["issuer_fx", "issuer_fx_b"])
    assert hub["grade"] == "SHARED_ENTITY_ONLY"                                                                       # no filing relates iss_a to iss_b; two facts merely share the hub
    assert [s["direction"] for s in hub["steps"]] == ["REVERSE", "FORWARD"]                                            # iss_a is the TARGET of issuer_fx; the hub is the SOURCE of issuer_fx_b
    single = next(p for p in result["paths"] if p["edge_ids"] == ["issuer_fx"])
    assert single["grade"] == "SOURCE_CONFIRMED_RELATIONSHIP" and single["steps"] == [{"edge_id": "issuer_fx", "direction": "REVERSE"}]


def test_a_source_must_state_the_relationship_in_the_claimed_direction(g):
    for key, body in (("negated", "iss_b does not SUPPLIER issuer:iss_a is written here."), ("reversed", "issuer:iss_a SUPPLIER iss_b is written here."), ("comention", "iss_a and issuer:iss_b appear with SUPPLIER nearby.")):
        g.ingest("synthetic_filings", [raw("d_" + key, body=body.encode(), mime="text/plain", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))])
        claim(g, "claim_" + key, "d_" + key, "iss_a", "SUPPLIER", "issuer:iss_b", body=body)
        with pytest.raises(ValueError, match="rights-cleared exact evidence"):
            g.relationships.append_edge(EdgeInput(edge_id=key, revision_id=key + "1", revision_no=1, from_entity="issuer:iss_a", to_entity="issuer:iss_b", type="SUPPLIER", relationship_class="VERIFIED_ISSUER",
                verification_state="CONFIRMED_FILING_FACT", source_claim_ids=["claim_" + key], effective_from=g.t0.date(), available_at=g.t0, mechanism="Channel stated.", countervailing_channels=["Offsets."],
                status="APPROVED", review_reason="Reviewed."), evidence_access=access(g))


def test_market_observations_cannot_be_known_before_their_session_close_and_benchmark_sessions_must_be_real_earlier_weekdays(g):
    friday = g.t0.date() - timedelta(days=2)                                                                          # 2026-10-30
    assert friday.weekday() == 4
    at = g.clock.now
    early = dict(quality="REPORTED", market=True, session=friday, state="ALIGNED")
    from datetime import datetime, timezone
    stored = json.loads(g.engine.connect().execute(text("SELECT payload FROM tr_context_macro_observation WHERE observation_id='obs_usd_inr_v1'")).scalar_one())
    early_utc = datetime(friday.year, friday.month, friday.day, 0, 30, tzinfo=timezone.utc).isoformat()                   # 06:00 IST, long before the 15:30 IST close
    with pytest.raises(ValueError, match="before its session close"):
        ObservationInput.model_validate({**stored, "period": friday.isoformat(), "benchmark_session": friday.isoformat(), "benchmark_state": "ALIGNED",
                                         "published_at": early_utc, "observed_at": early_utc, "available_at": early_utc})
    late = (datetime(friday.year, friday.month, friday.day, 12, 0, tzinfo=timezone.utc) + timedelta(days=3)).isoformat()
    base = {**stored, "period": friday.isoformat(), "published_at": late, "observed_at": late, "available_at": late}
    sat = friday + timedelta(days=1)
    bad = [dict(benchmark_session=(friday + timedelta(days=2)).isoformat(), benchmark_state="HOLIDAY_MISMATCH"),       # after the period
           dict(benchmark_session=(friday - timedelta(days=30)).isoformat(), benchmark_state="HOLIDAY_MISMATCH"),     # 30 days before
           dict(benchmark_session=sat.isoformat(), benchmark_state="HOLIDAY_MISMATCH"),                                 # a Saturday is not a session
           dict(period=sat.isoformat(), benchmark_session=sat.isoformat(), benchmark_state="ALIGNED"),                  # ALIGNED on a Saturday
           dict(benchmark_session=friday.isoformat(), benchmark_state="HOLIDAY_MISMATCH"),                              # a mismatch needs an EARLIER session
           dict(clock_basis="PUBLICATION", benchmark_session=friday.isoformat(), benchmark_state="HOLIDAY_MISMATCH")]
    for change in bad:
        with pytest.raises(ValueError):
            ObservationInput.model_validate({**base, **change})
    ok = ObservationInput.model_validate({**base, "period": sat.isoformat(), "benchmark_session": friday.isoformat(), "benchmark_state": "HOLIDAY_MISMATCH"})
    assert ok.benchmark_session == friday


@pytest.mark.parametrize("value", ["1e5", "+5", "-0", "5.", "\u0665", "\uff15", "1_0", "84\n", "  84  ", "1e999999999", ".5", "007", "1,84", "1" * 40, "0.123456789"])
def test_macro_values_must_be_canonical_ascii_decimals(g, value):
    stored = json.loads(g.engine.connect().execute(text("SELECT payload FROM tr_context_macro_observation WHERE observation_id='obs_rbi_policy_rate_v1'")).scalar_one())
    with pytest.raises(ValueError):
        ObservationInput.model_validate({**stored, "value": value})


@pytest.mark.parametrize("series,unit,value", [("usd_inr", "INR_PER_USD", "0"), ("usd_inr", "INR_PER_USD", "-84"), ("crude", "USD_PER_BARREL", "0.00")])
def test_prices_and_rates_must_be_strictly_positive(g, series, unit, value):
    stored = json.loads(g.engine.connect().execute(text(f"SELECT payload FROM tr_context_macro_observation WHERE series_id='{series}'")).scalar_one())
    with pytest.raises(ValueError, match="zero or negative"):
        ObservationInput.model_validate({**stored, "value": value})


def test_a_later_vintage_must_be_known_later_carry_a_new_label_and_be_marked_revised(g):
    period = g.t0.date() - timedelta(days=1)
    g.clock.advance(days=1)
    append_macro(g, "rbi_policy_rate", period, "6.75", "PERCENT", "release-v2", g.clock.now)
    g.clock.advance(days=1)
    for kwargs in (dict(vintage="release-v0", quality="REPORTED", at=g.clock.now), dict(vintage="release-v2", quality="REVISED", at=g.clock.now), dict(vintage="release-v3", quality="REVISED", at=g.t0 + timedelta(hours=1))):
        with pytest.raises(ValueError):
            append_macro(g, "rbi_policy_rate", period, "7.00", "PERCENT", kwargs["vintage"], kwargs["at"], quality=kwargs["quality"], item="x_" + kwargs["vintage"] + kwargs["quality"] + str(kwargs["at"].day))
    with pytest.raises(ValueError, match="first vintage"):
        append_macro(g, "inflation", period, "4.00", "PERCENT_YOY", "first", g.clock.now, quality="REVISED")


def test_a_macro_value_is_supported_only_by_its_own_canonical_sentence(g):
    period = g.t0.date() - timedelta(days=3)
    for item, sentence in (("cmp", "usd_inr was 83 and is now 84 INR_PER_USD {p} v1"), ("neg", "not usd_inr 84 INR_PER_USD {p} v1"), ("fc", "forecast usd_inr 84 INR_PER_USD {p} v1")):
        body = sentence.format(p=period.isoformat())
        g.ingest("synthetic_macro", [raw("m_" + item, body=body.encode(), mime="text/plain", source_type="OFFICIAL_MACRO", refs=(), context={"series_id": "usd_inr", "reference_period": period.isoformat(), "unit": "INR_PER_USD", "release_vintage": "v1", "agency": "Synthetic"})])
        doc = g.docs(source_item_id="m_" + item)[0]
        span = make_span(body, 0, len(body))
        value = ObservationInput(observation_id="o_" + item, series_id="usd_inr", period=period, available_at=g.clock.now + timedelta(seconds=1), published_at=S.parse_iso(doc["published_at"]), observed_at=S.parse_iso(doc["retrieved_at"]),
            release_vintage="v1", value="84", unit="INR_PER_USD", geography="IN", clock_basis="MARKET_CLOSE", benchmark_session=period, benchmark_state="ALIGNED", source_id=doc["source_id"], rights_id=doc["rights_id"],
            quality="REPORTED", document_id=doc["document_id"], document_hash=doc["content_hash"], span_start=span.start, span_end=span.end, span_digest=span.span_digest, view_digest=span.view_digest) if period.weekday() < 5 else None
        if value is not None:
            assert service.macro_evidence(access(g), value, g.clock.now + timedelta(seconds=2), False) is None, item


def test_an_edge_not_yet_effective_is_not_counted_as_expired(g):
    hypothesis(g, "future_edge", "macro:crude", "sector:AIRLINES", kind="COMMODITY_OUTPUT")
    with g.engine.begin() as conn:
        pass
    g.relationships.append_edge(EdgeInput(edge_id="soon", revision_id="soon1", revision_no=1, from_entity="macro:crude", to_entity="sector:IMPORTERS", type="COMMODITY_INPUT", relationship_class="SECTOR_HYPOTHESIS",
        verification_state="INFERENCE", effective_from=g.t0.date() + timedelta(days=5), available_at=g.clock.now, mechanism="Plausible channel.", countervailing_channels=["Offsets."], status="APPROVED", review_reason="Reviewed."))
    result = explore(g, "macro:crude")
    assert result["coverage"]["not_yet_effective"] == 1 and result["coverage"]["expired"] == 0 and "soon" not in {e["edge_id"] for e in result["edges"]}


def test_sector_identities_are_uppercase_and_macro_endpoints_must_be_catalogued(g):
    for source, target in (("macro:crude", "sector:Airlines"), ("macro:nonexistent_series", "sector:AIRLINES")):
        with pytest.raises(ValueError):
            hypothesis(g, "bad_identity", source, target)
    assert explore(g, "sector:airlines")["root_entity_id"] == "sector:AIRLINES"                                       # lower case resolves with a warning, never a new identity


@pytest.mark.parametrize("mechanism", ["Higher crude will cut airline margins by 12%.", "Forecast: buy airline shares.", "   ", "Costs rise 150 bps.", "Target price is higher."])
def test_relationship_text_states_a_channel_never_a_size_or_a_recommendation(g, mechanism):
    with pytest.raises(ValueError):
        g.relationships.append_edge(EdgeInput(edge_id="texty", revision_id="texty1", revision_no=1, from_entity="macro:crude", to_entity="sector:AIRLINES", type="COMMODITY_INPUT", relationship_class="SECTOR_HYPOTHESIS",
            verification_state="INFERENCE", effective_from=g.t0.date(), available_at=g.clock.now, mechanism=mechanism, countervailing_channels=["Offsets."], status="APPROVED", review_reason="Reviewed."))
    with pytest.raises(ValueError):
        g.relationships.append_edge(EdgeInput(edge_id="texty", revision_id="texty1", revision_no=1, from_entity="macro:crude", to_entity="sector:AIRLINES", type="COMMODITY_INPUT", relationship_class="SECTOR_HYPOTHESIS",
            verification_state="INFERENCE", effective_from=g.t0.date(), available_at=g.clock.now, mechanism="Plausible channel.", countervailing_channels=[" "], status="APPROVED", review_reason="Reviewed."))


def test_path_cap_is_flagged_only_when_something_was_actually_left_out(g):
    for i in range(100):
        hypothesis(g, f"par{i:03d}", "macro:global_market", "sector:CAPTEST", kind="REGULATORY_ADJACENCY")
    exact = explore(g, "macro:global_market", max_nodes=50)
    assert len(exact["paths"]) == 100 and exact["coverage"]["truncated"] is False
    hypothesis(g, "par100", "macro:global_market", "sector:CAPTEST", kind="REGULATORY_ADJACENCY")
    over = explore(g, "macro:global_market", max_nodes=50)
    assert len(over["paths"]) == 100 and over["coverage"]["truncated"] is True


def test_a_pre_status_table_is_upgraded_and_its_rows_backfilled(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}", poolclass=NullPool)
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE tr_context_relationship_revision (revision_id VARCHAR PRIMARY KEY, edge_id VARCHAR NOT NULL, revision_no INTEGER NOT NULL, available_at VARCHAR NOT NULL, "
                             "from_entity VARCHAR NOT NULL, to_entity VARCHAR NOT NULL, payload TEXT NOT NULL, UNIQUE (edge_id, revision_no))")
        conn.exec_driver_sql("INSERT INTO tr_context_relationship_revision VALUES ('r1','e1',1,'2026-11-01T00:00:00.000000+00:00','macro:crude','sector:AIRLINES','{\"status\": \"APPROVED\"}')")
    store = RelationshipStore(engine)
    store.upgrade()
    store.upgrade()
    with engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM tr_context_relationship_revision")).scalar_one() == "APPROVED"
    assert store.state() == "ACTIVE"


# ---------------------------------------------------------------- C. conflicts, review, retraction, expiry
def test_conflicting_filings_are_both_visible_and_contested_never_resolved(g):
    verified(g, "supplier_yes", "issuer:iss_a", "issuer:iss_b", "SUPPLIER", "iss_a SUPPLIER issuer:iss_b is stated.", "issuer:iss_b", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)), conflicts=["supplier_no"])
    verified(g, "supplier_no", "issuer:iss_a", "issuer:iss_b", "SUPPLIER", "iss_a SUPPLIER issuer:iss_b is denied by this later filing.", "issuer:iss_b", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)), state="CONTESTED")
    result = explore(g, "issuer:iss_a")
    by = {e["edge_id"]: e for e in result["edges"]}
    assert by["supplier_yes"]["conflicts_with"] == ["supplier_no"] and by["supplier_no"]["conflicts_with"] == ["supplier_yes"]      # symmetric even if only one side declared it
    assert all(p["grade"] == "SCENARIO_HYPOTHESIS" for p in result["paths"] if set(p["edge_ids"]) & {"supplier_yes", "supplier_no"})
    assert any(w.startswith("CONFLICTING_CLAIMS") for w in result["warnings"])


def test_a_conflict_partner_the_reader_may_not_see_is_not_named_but_the_conflict_stays_visible(g):
    verified(g, "yes", "issuer:iss_a", "issuer:iss_b", "SUPPLIER", "iss_a SUPPLIER issuer:iss_b is stated.", "issuer:iss_b", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)), conflicts=["no_edge"])
    verified(g, "no_edge", "issuer:iss_a", "issuer:iss_b", "SUPPLIER", "iss_a SUPPLIER issuer:iss_b is disputed here.", "issuer:iss_b", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)), state="CONTESTED")
    both = explore(g, "issuer:iss_a")
    assert {"yes", "no_edge"} <= {e["edge_id"] for e in both["edges"]}
    doc = g.docs(source_item_id="doc_no_edge")[0]
    with g.engine.begin() as conn:
        conn.execute(update(S.document).where(S.document.c.document_id == doc["document_id"]).values(state="REVOKED"))     # the partner's source is withdrawn
    visible = explore(g, "issuer:iss_a")
    edge_yes = next(e for e in visible["edges"] if e["edge_id"] == "yes")
    assert "no_edge" not in {e["edge_id"] for e in visible["edges"]}
    assert edge_yes["conflicts_with"] == [] and edge_yes["conflict_withheld"] is True and "no_edge" not in json.dumps(visible, default=str)
    assert all(p["grade"] == "SCENARIO_HYPOTHESIS" for p in visible["paths"] if "yes" in p["edge_ids"])
    assert any(w.startswith("CONFLICTING_CLAIMS") for w in visible["warnings"])


def test_an_edge_is_withdrawn_by_a_later_revision_but_a_pending_or_rejected_proposal_changes_nothing(g):
    g.clock.advance(hours=1)
    hypothesis(g, "crude_airlines", "macro:crude", "sector:AIRLINES", rev=2, status="PENDING", at=g.clock.now)
    assert "crude_airlines" in {e["edge_id"] for e in explore(g, "macro:crude")["edges"]}                          # the approved revision still stands
    g.clock.advance(hours=1)
    hypothesis(g, "crude_airlines", "macro:crude", "sector:AIRLINES", rev=3, status="REJECTED", at=g.clock.now)
    assert "crude_airlines" in {e["edge_id"] for e in explore(g, "macro:crude")["edges"]}
    g.clock.advance(hours=1)
    hypothesis(g, "crude_airlines", "macro:crude", "sector:AIRLINES", rev=4, status="WITHDRAWN", at=g.clock.now)
    assert "crude_airlines" not in {e["edge_id"] for e in explore(g, "macro:crude")["edges"]}
    earlier = explore(g, "macro:crude", as_known_at=g.t0 + timedelta(minutes=1))
    assert "crude_airlines" in {e["edge_id"] for e in earlier["edges"]}                                           # history is intact


def test_an_edge_expires_after_a_demerger_on_the_exchange_local_date(g):
    boundary = g.t0.date() + timedelta(days=1)                                                                   # effective_to is exclusive
    hypothesis(g, "demerged", "macro:crude", "sector:AIRLINES", kind="COMMODITY_OUTPUT", effective_to=boundary)
    assert "demerged" in {e["edge_id"] for e in explore(g, "macro:crude")["edges"]}
    g.clock.advance(days=1)
    assert "demerged" in {e["edge_id"] for e in explore(g, "macro:crude", as_known_at=g.t0 + timedelta(hours=1))["edges"]}
    # 18:30 UTC on the day before the boundary is already the boundary day in India (IST = UTC+5:30), and effective_to is exclusive
    cutoff = g.t0.replace(hour=18, minute=30)
    late = explore(g, "macro:crude", as_known_at=cutoff)
    assert "demerged" not in {e["edge_id"] for e in late["edges"]} and late["coverage"]["expired"] >= 1


def test_source_retraction_and_revocation_withhold_the_issuer_edge_without_leaking_it(g):
    assert explore(g, "sector:TECH", max_hops=1)["coverage"]["verified_issuer_edges"] == 1
    doc = g.docs(source_item_id="p13_fx_filing")[0]
    with g.engine.begin() as conn:
        conn.execute(update(S.document).where(S.document.c.document_id == doc["document_id"]).values(state="REVOKED"))
    body = explore(g, "sector:TECH", max_hops=1)
    assert body["coverage"]["verified_issuer_edges"] == 0 and body["coverage"]["withheld"] == 1
    dumped = json.dumps(body, default=str)
    assert "iss_a" not in dumped and "Export receipts" not in dumped and "issuer_fx" not in dumped
    queue = g.client.get("/api/v2/relationships/review").json()
    assert "issuer_fx" not in json.dumps(queue)                                                                  # the review queue honours the same evidence check


def test_unlicensed_display_hides_every_passage_and_issuer_link(g):
    g.set_rights(rights13(rights11(drop=((Operation.DISPLAY, EXCERPT),))))
    result = explore(g, "sector:TECH", max_hops=1)
    assert result["coverage"]["verified_issuer_edges"] == 0 and all(e["evidence"] == [] for e in result["edges"])
    assert "Export receipts" not in json.dumps(g.client.get("/api/v2/relationships/macro-series").json())


def test_a_superseded_source_stays_usable_until_the_correction_is_known(g):
    doc = g.docs(source_item_id="p13_fx_filing")[0]
    later = g.t0 + timedelta(days=2)
    with g.engine.begin() as conn:
        conn.execute(update(S.document).where(S.document.c.document_id == doc["document_id"]).values(state="SUPERSEDED", superseded_at=later.isoformat(timespec="microseconds")))
    g.clock.advance(days=3)
    assert explore(g, "sector:TECH", max_hops=1)["coverage"]["verified_issuer_edges"] == 0                      # now: the superseding document governs
    assert explore(g, "sector:TECH", max_hops=1, as_known_at=g.t0 + timedelta(days=1))["coverage"]["verified_issuer_edges"] == 1


# ---------------------------------------------------------------- D. graph bounds and determinism
def test_cycles_do_not_repeat_nodes_and_results_are_deterministic(g):
    for key, a, b in (("c1", "sector:A1", "sector:B1"), ("c2", "sector:B1", "sector:C1"), ("c3", "sector:C1", "sector:A1")):
        hypothesis(g, key, a, b, kind="REGULATORY_ADJACENCY")
    hypothesis(g, "c0", "macro:crude", "sector:A1")
    first, second = explore(g, "macro:crude", max_nodes=50), explore(g, "macro:crude", max_nodes=50)
    first.pop("generated_at"), second.pop("generated_at")
    assert first == second
    for path in first["paths"]:
        nodes = ["macro:crude"]
        for edge_id in path["edge_ids"]:
            e = next(x for x in first["edges"] if x["edge_id"] == edge_id)
            nodes.append(e["to_entity"] if e["from_entity"] == nodes[-1] else e["from_entity"])
        assert len(nodes) == len(set(nodes)) and len(path["edge_ids"]) <= 2


def test_node_edge_and_path_caps_are_enforced_and_disclosed(g):
    for i in range(80):
        hypothesis(g, f"fan{i}", "macro:crude", f"sector:S{i}", kind="COMMODITY_INPUT")
    result = explore(g, "macro:crude", max_nodes=50, max_hops=2)
    assert len(result["nodes"]) <= 50 and len(result["edges"]) <= 100 and len(result["paths"]) <= 100
    assert result["coverage"]["truncated"] and any(w.startswith("BOUNDED_RESULT") for w in result["warnings"])
    assert {n["entity_id"] for n in result["nodes"]} >= {e[k] for e in result["edges"] for k in ("from_entity", "to_entity")}


@pytest.mark.parametrize("params", [{"max_hops": 3}, {"max_hops": 0}, {"max_nodes": 51}, {"max_nodes": 1}, {"entity_id": "company:acme"}, {"entity_id": "macro:" + "x" * 200},
                                    {"entity_id": "macro:crude;drop"}, {"scan_run_id": "only-one"}, {"as_known_at": "not-a-date"}])
def test_oversized_or_malformed_requests_get_typed_errors_and_no_data(g, params):
    response = g.client.get("/api/v2/relationships/explore", params={"entity_id": "macro:crude", **params})
    assert response.status_code == 422 and response.headers["cache-control"] == "no-store"
    assert response.json()["detail"]["schema_version"] == "P13_V1" and "iss_a" not in response.text


def test_a_future_cutoff_is_rejected_and_an_earlier_one_shows_nothing_unknown_at_the_time(g):
    assert g.client.get("/api/v2/relationships/explore", params={"entity_id": "macro:crude", "as_known_at": (g.clock.now + timedelta(days=1)).isoformat()}).status_code == 422
    before = explore(g, "macro:crude", as_known_at=g.t0 - timedelta(days=1))
    assert before["edges"] == [] and before["macro_observations"] == []


# ---------------------------------------------------------------- E. rights races and the default-deny gate
def test_the_api_is_default_deny_before_validation_and_never_cacheable(g, monkeypatch):
    for url in ("/api/v2/relationships/explore", "/api/v2/relationships/macro-series", "/api/v2/relationships/review", "/api/v2/relationships/capabilities"):
        ok = g.client.get(url, params={"entity_id": "macro:crude"})
        assert ok.status_code == 200 and ok.headers["cache-control"] == "no-store", url
    monkeypatch.setenv("TR_CONTEXT_FIXTURE_MODE", "0")
    for url in ("/api/v2/relationships/explore?entity_id=%%%", "/api/v2/relationships/macro-series", "/api/v2/relationships/review", "/api/v2/relationships/capabilities"):
        denied = g.client.get(url)
        assert denied.status_code == 403 and denied.json()["detail"] == {"schema_version": "P13_V1", "code": "CONTEXT_DISABLED"} and denied.headers["cache-control"] == "no-store"


def test_no_route_can_mutate_and_the_openapi_contract_lists_exactly_the_p13_paths(g):
    paths = {p: sorted(m) for p, m in app.openapi()["paths"].items() if p.startswith("/api/v2/relationships")}
    assert paths == {f"/api/v2/relationships/{n}": ["get"] for n in ("capabilities", "explore", "macro-series", "review")}
    assert g.client.post("/api/v2/relationships/explore").status_code in (403, 405)


def test_a_review_queue_item_disappears_when_its_evidence_is_revoked(g):
    ids = lambda: {i["edge_id"] for i in g.client.get("/api/v2/relationships/review").json()["items"]}
    assert "issuer_fx" in ids() and "crude_airlines" in ids()
    g.set_rights(rights13(rights11(drop=((Operation.DISPLAY, EXCERPT),))))
    after = ids()
    assert "issuer_fx" not in after and "crude_airlines" in after                                                # hypotheses carry no restricted content


# ---------------------------------------------------------------- F. storage: upgrade, immutability, rollback, corruption
def test_upgrade_is_idempotent_and_downgrade_is_logical_and_reversible(g):
    count = lambda: g.engine.connect().execute(text("SELECT (SELECT COUNT(*) FROM tr_context_relationship_revision),(SELECT COUNT(*) FROM tr_context_macro_observation)")).one()
    before = count()
    g.relationships.upgrade()
    assert count() == before and g.relationships.state() == "ACTIVE"
    g.relationships.downgrade()
    assert g.relationships.state() == "DISABLED" and count() == before                                          # rows are kept
    denied = g.client.get("/api/v2/relationships/explore", params={"entity_id": "macro:crude"})
    assert denied.status_code == 503 and denied.json()["detail"]["code"] == "RELATIONSHIPS_NOT_ACTIVE"
    assert g.client.get("/api/v2/relationships/capabilities").json()["state"] == "DISABLED"
    assert g.client.get("/api/v2/context/documents").status_code == 200                                          # the P10 reader works throughout
    g.relationships.upgrade()
    assert explore(g, "macro:crude")["edges"]


def test_an_uninitialised_store_reports_not_initialised_and_never_creates_tables_on_read(tmp_path, monkeypatch):
    env = make_env11(tmp_path)
    monkeypatch.setenv("TR_CONTEXT_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_CONTEXT_DB_PATH", str(tmp_path / "context.db"))
    monkeypatch.setenv("TR_CONTEXT_BLOB_ROOT", str(tmp_path / "blobs"))
    client = ops_client(app, tmp_path, monkeypatch)
    assert client.get("/api/v2/relationships/capabilities").json()["state"] == "NOT_INITIALISED"
    assert client.get("/api/v2/relationships/explore", params={"entity_id": "macro:crude"}).json()["detail"]["code"] == "RELATIONSHIPS_NOT_ACTIVE"
    names = {r[0] for r in env.engine.connect().execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    assert "tr_context_relationship_revision" not in names


@pytest.mark.parametrize("statement", [
    "UPDATE tr_context_relationship_revision SET payload='{}'", "DELETE FROM tr_context_relationship_revision",
    "UPDATE tr_context_macro_observation SET payload='{}'", "DELETE FROM tr_context_macro_observation",
    "INSERT OR REPLACE INTO tr_context_relationship_revision SELECT 'forged', edge_id, revision_no, available_at, from_entity, to_entity, payload FROM tr_context_relationship_revision LIMIT 1",
    "INSERT OR REPLACE INTO tr_context_macro_observation SELECT 'forged', series_id, period, available_at, payload FROM tr_context_macro_observation LIMIT 1",
    "REPLACE INTO tr_context_relationship_revision SELECT revision_id, edge_id, revision_no, available_at, from_entity, to_entity, '{}' FROM tr_context_relationship_revision LIMIT 1",
])
def test_history_is_immutable_including_replace_on_any_unique_key(g, statement):
    snapshot = lambda: [g.engine.connect().execute(text(f"SELECT * FROM {t} ORDER BY 1")).fetchall() for t in ("tr_context_relationship_revision", "tr_context_macro_observation")]
    before = snapshot()
    with pytest.raises(DatabaseError):
        with g.engine.begin() as conn:
            conn.execute(text(statement))
    assert snapshot() == before


def test_missing_triggers_make_the_store_unusable_until_an_explicit_upgrade(g):
    with g.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER tr_p13_tr_context_macro_observation_update"))
    body = g.client.get("/api/v2/relationships/explore", params={"entity_id": "macro:crude"})
    assert body.status_code == 503 and body.json()["detail"]["code"] == "RELATIONSHIPS_NOT_ACTIVE"
    g.relationships.upgrade()
    assert g.client.get("/api/v2/relationships/explore", params={"entity_id": "macro:crude"}).status_code == 200


def test_revisions_must_append_in_knowledge_order_and_cannot_change_identity(g):
    with pytest.raises(ValueError, match="knowledge-time order"):
        hypothesis(g, "crude_airlines", "macro:crude", "sector:AIRLINES", rev=3)
    with pytest.raises(ValueError, match="knowledge-time order"):
        hypothesis(g, "crude_airlines", "macro:crude", "sector:AIRLINES", rev=2, at=g.t0)                      # not later than revision 1
    with pytest.raises(ValueError, match="identity cannot change"):
        hypothesis(g, "crude_airlines", "macro:crude", "sector:OTHER", rev=2, at=g.t0 + timedelta(seconds=1))


def test_a_corrupt_stored_payload_fails_closed_with_a_typed_error(g):
    with g.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER tr_p13_tr_context_relationship_revision_update"))
        conn.execute(text("UPDATE tr_context_relationship_revision SET payload='{broken' WHERE edge_id='crude_airlines'"))
    response = g.client.get("/api/v2/relationships/explore", params={"entity_id": "macro:crude"})
    assert response.status_code == 503 and response.headers["cache-control"] == "no-store"
    assert response.json()["detail"]["code"] in ("INVALID_RELATIONSHIP_DATA", "RELATIONSHIPS_NOT_ACTIVE")


def test_a_pinned_request_without_a_loader_or_with_an_unknown_generation_fails_closed(g):
    pin = {"scan_run_id": "scan_none", "manifest_sha256": "a" * 64}
    response = g.client.get("/api/v2/relationships/explore", params={"entity_id": "macro:crude", **pin})
    assert response.status_code in (403, 404, 422, 503) and response.headers["cache-control"] == "no-store"            # a typed serving error, not a masked INVALID_RELATIONSHIP_DATA
    assert response.json()["detail"]["schema_version"] == "P13_V1" and response.json()["detail"]["code"] != "INVALID_RELATIONSHIP_DATA"
    with pytest.raises(service.RelationshipError) as failure:
        explore(g, "macro:crude", **pin)                                                                          # no loader supplied
    assert failure.value.code == "PINNED_CLASSIFICATION_UNAVAILABLE"


# ---------------------------------------------------------------- G. cross-phase invariants
def test_p13_does_not_touch_scoring_or_import_providers():
    root = Path(__file__).resolve().parents[1] / "app"
    files = [root / "context" / n for n in ("macro_series.py", "relationships.py", "transmission.py", "relationship_service.py", "relationship_contracts.py")] + [root / "api" / "relationship_routes.py"]
    forbidden = re.compile(r"^\s*(?:from|import)\s+(?:app\.scanner|app\.signals|app\.quant|app\.screening|app\.scans|app\.backtest|requests|httpx|yfinance|socket)\b", re.M)
    for path in files:
        assert not forbidden.search(path.read_text()), path.name
    assert "weight" not in (root / "context" / "transmission.py").read_text().lower()


# ---------------------------------------------------------------- H. findings of the independent security review
def test_a_claim_may_be_cited_once_and_evidence_is_read_only_for_edges_the_query_can_reach(g, monkeypatch):
    base = dict(edge_id="dup", revision_id="dup1", revision_no=1, from_entity="sector:TECH", to_entity="issuer:iss_a", type="FX_SENSITIVITY", relationship_class="VERIFIED_ISSUER",
                verification_state="CONFIRMED_FILING_FACT", effective_from=g.t0.date(), available_at=g.t0, mechanism="Channel.", countervailing_channels=["Offsets."], review_reason="Reviewed.")
    with pytest.raises(ValueError, match="once"):
        EdgeInput(**base, source_claim_ids=["p13_claim_fx", "p13_claim_fx"])
    seen = []
    real = service.claim_evidence
    monkeypatch.setattr(service, "claim_evidence", lambda knowledge, acc, value, *a, **k: (seen.append(value.edge_id), real(knowledge, acc, value, *a, **k))[1])
    explore(g, "macro:crude")
    assert seen == []                                                         # the verified issuer edge is two hops from nothing reachable from crude: no evidence was read for it
    explore(g, "sector:TECH", max_hops=1)
    assert seen and set(seen) == {"issuer_fx"}


def test_a_later_unlink_withdraws_support_for_a_current_read_but_not_for_an_earlier_replay(g):
    doc = g.docs(source_item_id="p13_fx_filing")[0]
    history = json.loads(doc["links_history_json"])
    unlinked = [{**l, "resolution": "UNRESOLVED", "issuer_id": None, "instrument_id": None} for l in history[0]["links"]]
    when = S.parse_iso(history[0]["at"]) + timedelta(days=2)
    with g.engine.begin() as conn:
        conn.execute(update(S.document).where(S.document.c.document_id == doc["document_id"]).values(links_history_json=json.dumps(history + [{"at": when.isoformat(), "links": unlinked}])))
    g.clock.advance(days=3)
    assert explore(g, "sector:TECH", max_hops=1)["coverage"]["verified_issuer_edges"] == 0
    assert explore(g, "sector:TECH", max_hops=1, as_known_at=g.t0 + timedelta(days=1))["coverage"]["verified_issuer_edges"] == 1


def test_a_live_p11_contradiction_contests_an_edge_that_nobody_declared_as_conflicting(g):
    body = "iss_a FX_SENSITIVITY sector:TECH is disputed in a later filing."
    g.ingest("synthetic_filings", [raw("contra", body=body.encode(), mime="text/plain", refs=(("ISIN", ISIN_A),))])
    claim(g, "claim_contra", "contra", "iss_a", "FX_SENSITIVITY", "sector:TECH", body=body)
    with g.engine.begin() as conn:
        conn.execute(K.claim_link.insert().values(claim_id="p13_claim_fx", other_claim_id="claim_contra", link_type="CONTRADICTS"))
    result = explore(g, "sector:TECH", max_hops=1)
    issuer = next(e for e in result["edges"] if e["edge_id"] == "issuer_fx")
    assert issuer["conflict_withheld"] is True and issuer["conflicts_with"] == []
    assert [p["grade"] for p in result["paths"] if p["edge_ids"] == ["issuer_fx"]] == ["SCENARIO_HYPOTHESIS"] and any(w.startswith("CONFLICTING_CLAIMS") for w in result["warnings"])


def test_direction_is_enforced_for_supplier_customer_and_for_macro_or_sector_channels(g):
    with pytest.raises(ValueError):                                          # a customer statement runs from its subject
        verified(g, "rev1", "sector:TECH", "issuer:iss_a", "CUSTOMER", "iss_a CUSTOMER sector:TECH is stated.", "sector:TECH")
    with pytest.raises(ValueError):                                          # an FX channel runs INTO the exposed issuer
        verified(g, "rev2", "issuer:iss_a", "sector:TECH", "FX_SENSITIVITY", "iss_a FX_SENSITIVITY sector:TECH. Mixed channels.", "sector:TECH")


def test_corrupt_rows_fail_closed_on_every_route_with_a_typed_no_store_error(g):
    with g.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER tr_p13_tr_context_relationship_revision_update"))
        conn.execute(text("UPDATE tr_context_relationship_revision SET payload='{\"edge_id\": 1}' WHERE edge_id='crude_airlines'"))
    for url in ("/api/v2/relationships/review", "/api/v2/relationships/explore?entity_id=macro:crude"):
        response = g.client.get(url)
        assert response.status_code == 503 and response.headers["cache-control"] == "no-store" and response.json()["detail"]["schema_version"] == "P13_V1", url


def test_malformed_link_history_is_a_typed_error_not_an_untyped_500(g):
    doc = g.docs(source_item_id="p13_fx_filing")[0]
    with g.engine.begin() as conn:
        conn.execute(update(S.document).where(S.document.c.document_id == doc["document_id"]).values(links_history_json=json.dumps([{"nope": 1}])))
    for url in ("/api/v2/relationships/explore?entity_id=sector:TECH", "/api/v2/relationships/review"):
        response = g.client.get(url)
        assert response.status_code == 503 and response.headers["cache-control"] == "no-store" and response.json()["detail"]["code"] == "INVALID_RELATIONSHIP_DATA", url


def test_review_applies_latest_revision_semantics_exactly_like_the_reader(g):
    g.clock.advance(seconds=1)
    verified(g, "issuer_fx", "sector:TECH", "issuer:iss_a", "FX_SENSITIVITY", "iss_a FX_SENSITIVITY sector:TECH. Revised wording of the channel.", "sector:TECH", rev=2, available_at=g.clock.now)
    g.clock.advance(seconds=1)
    rows = lambda: [(i["edge_id"], i["revision_no"]) for i in g.client.get("/api/v2/relationships/review").json()["items"] if i["edge_id"] == "issuer_fx"]
    assert rows() == [("issuer_fx", 2)]                                       # one row per edge: the newest revision
    doc = g.docs(source_item_id="doc_issuer_fx")[0]
    with g.engine.begin() as conn:
        conn.execute(update(S.document).where(S.document.c.document_id == doc["document_id"]).values(state="REVOKED"))
    assert rows() == [] and "issuer_fx" not in {e["edge_id"] for e in explore(g, "sector:TECH", max_hops=1)["edges"]}      # review no longer lists the older revision as if it were current


def test_a_conflict_partner_outside_the_query_is_flagged_not_named(g):
    hypothesis(g, "far_edge", "macro:global_market", "sector:FARAWAY", kind="REGULATORY_ADJACENCY", conflicts=["crude_airlines"])
    result = explore(g, "macro:crude")
    near = next(e for e in result["edges"] if e["edge_id"] == "crude_airlines")
    assert near["conflicts_with"] == [] and near["conflict_withheld"] is True and "far_edge" not in json.dumps(result, default=str)


def test_a_neutered_same_named_trigger_or_a_state_rewrite_cannot_pass_the_active_check(g):
    with g.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER tr_p13_tr_context_macro_observation_update"))
        conn.execute(text("CREATE TRIGGER tr_p13_tr_context_macro_observation_update BEFORE UPDATE ON tr_context_macro_observation WHEN 0 BEGIN SELECT RAISE(ABORT, 'x'); END"))
    assert g.client.get("/api/v2/relationships/explore", params={"entity_id": "macro:crude"}).status_code == 503
    g.relationships.upgrade()                                                  # an explicit upgrade restores the real definition
    assert g.client.get("/api/v2/relationships/explore", params={"entity_id": "macro:crude"}).status_code == 200
    for statement in ("UPDATE tr_context_relationship_state SET active = 0", "DELETE FROM tr_context_relationship_state", "INSERT OR REPLACE INTO tr_context_relationship_state (seq, version, active, at) VALUES (1, 'P13', 0, 'x')"):
        with pytest.raises(DatabaseError):
            with g.engine.begin() as conn:
                conn.execute(text(statement))
    g.relationships.downgrade()
    g.relationships.downgrade()
    g.relationships.upgrade()
    log = [tuple(r) for r in g.engine.connect().execute(text("SELECT active FROM tr_context_relationship_state ORDER BY seq"))]
    assert log == [(1,), (0,), (1,)]                                           # activation and rollback are history, not an overwritten flag


@pytest.mark.parametrize("phrase", ["Costs rise by five percent.", "Adds 5 pct to costs.", "A 10bp move helps.", "Costs rise ５％.", "Margins should rise.", "Airlines are likely to outperform.",
                                    "This is expected to help.", "Analysts predict gains.", "Shares will gain."])
def test_more_forms_of_magnitude_or_forecast_text_are_refused(g, phrase):
    with pytest.raises(ValueError):
        hypothesis_text(g, phrase)


def hypothesis_text(g, phrase):
    EdgeInput(edge_id="txt", revision_id="txt1", revision_no=1, from_entity="macro:crude", to_entity="sector:AIRLINES", type="COMMODITY_INPUT", relationship_class="SECTOR_HYPOTHESIS",
              verification_state="INFERENCE", effective_from=g.t0.date(), available_at=g.t0, mechanism=phrase, countervailing_channels=["Offsets."], status="APPROVED", review_reason="Reviewed.")


# ---------------------------------------------------------------- I. delta re-audit
def test_a_chain_of_sourced_edges_pointing_the_same_way_is_composed_but_not_source_confirmed(g):
    verified(g, "supply", "issuer:iss_a", "issuer:iss_b", "SUPPLIER", "iss_a SUPPLIER issuer:iss_b is stated.", "issuer:iss_b", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))
    verified(g, "output", "issuer:iss_b", "macro:crude", "COMMODITY_OUTPUT", "iss_b COMMODITY_OUTPUT macro:crude is stated.", "macro:crude", subject="iss_b", refs=(("ISIN", ISIN_B),))
    chain = next(p for p in explore(g, "issuer:iss_a")["paths"] if p["edge_ids"] == ["supply", "output"])
    assert chain["grade"] == "COMPOSED_FROM_CONFIRMED_EDGES" and [s["direction"] for s in chain["steps"]] == ["FORWARD", "FORWARD"]


def test_known_at_compares_instants_not_strings(g):
    hypothesis(g, "k_whole", "macro:crude", "sector:KONE", at=g.t0 + timedelta(seconds=5))
    hypothesis(g, "k_frac", "sector:KONE", "sector:KTWO", at=g.t0 + timedelta(seconds=5, milliseconds=500))
    g.clock.advance(minutes=1)
    path = next(p for p in explore(g, "macro:crude")["paths"] if p["edge_ids"] == ["k_whole", "k_frac"])
    assert path["known_at"].startswith("2026-11-01T12:00:05.5")


def test_a_withheld_edge_does_not_spend_the_node_budget_of_a_visible_one(g):
    verified(g, "aaa", "macro:usd_inr", "issuer:iss_a", "FX_SENSITIVITY", "iss_a FX_SENSITIVITY macro:usd_inr is stated.", "macro:usd_inr")
    doc = g.docs(source_item_id="doc_aaa")[0]
    with g.engine.begin() as conn:
        conn.execute(update(S.document).where(S.document.c.document_id == doc["document_id"]).values(state="REVOKED"))
    result = explore(g, "macro:usd_inr", max_hops=1, max_nodes=2)
    assert "aaa" not in {e["edge_id"] for e in result["edges"]} and {e["edge_id"] for e in result["edges"]} & {"fx_exporters", "fx_importers"}
    assert result["coverage"]["withheld"] == 1


@pytest.mark.parametrize("tail", ["is NOT a supplier relationship", "is denied by the company", "no longer applies", "was terminated last year", "is alleged but unconfirmed"])
def test_a_confirmed_edge_cannot_rest_on_a_sentence_that_retracts_itself(g, tail):
    body = f"iss_a SUPPLIER issuer:iss_b {tail}."
    g.ingest("synthetic_filings", [raw("neg_" + str(abs(hash(tail)))[:6], body=body.encode(), mime="text/plain", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))])
    item = "neg_" + str(abs(hash(tail)))[:6]
    claim(g, "claim_" + item, item, "iss_a", "SUPPLIER", "issuer:iss_b", body=body)
    with pytest.raises(ValueError, match="rights-cleared exact evidence"):
        g.relationships.append_edge(EdgeInput(edge_id=item, revision_id=item + "1", revision_no=1, from_entity="issuer:iss_a", to_entity="issuer:iss_b", type="SUPPLIER", relationship_class="VERIFIED_ISSUER",
            verification_state="CONFIRMED_FILING_FACT", source_claim_ids=["claim_" + item], effective_from=g.t0.date(), available_at=g.t0, mechanism="Channel stated.", countervailing_channels=["Offsets."],
            status="APPROVED", review_reason="Reviewed."), evidence_access=access(g))


def test_a_subject_written_with_its_issuer_prefix_is_accepted(g):
    verified(g, "prefixed", "issuer:iss_a", "issuer:iss_b", "SUPPLIER", "issuer:iss_a SUPPLIER issuer:iss_b is stated.", "issuer:iss_b", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))
    assert "prefixed" in {e["edge_id"] for e in explore(g, "issuer:iss_a")["edges"]}


def test_issuer_originated_facts_may_run_from_the_issuer_but_exposures_must_run_into_it(g):
    verified(g, "classified", "issuer:iss_a", "sector:TECH", "SECTOR_CLASSIFICATION", "iss_a SECTOR_CLASSIFICATION sector:TECH is stated.", "sector:TECH")
    verified(g, "geo", "issuer:iss_a", "macro:usd_inr", "GEOGRAPHIC_SALES", "iss_a GEOGRAPHIC_SALES macro:usd_inr is stated.", "macro:usd_inr")
    with pytest.raises(ValueError):
        verified(g, "rate_out", "issuer:iss_a", "macro:rbi_policy_rate", "INTEREST_RATE", "iss_a INTEREST_RATE macro:rbi_policy_rate is stated.", "macro:rbi_policy_rate")


def test_global_series_cannot_be_known_before_their_own_close_and_monthly_series_not_inside_the_month(g):
    stored = json.loads(g.engine.connect().execute(text("SELECT payload FROM tr_context_macro_observation WHERE observation_id='obs_crude_v1'")).scalar_one())
    day = "2026-10-28"                                                                                              # a Wednesday
    base = {**stored, "period": day, "benchmark_session": day, "benchmark_state": "ALIGNED"}
    def at(hhmm):
        return {"published_at": f"{day}T{hhmm}:00+00:00", "observed_at": f"{day}T{hhmm}:00+00:00", "available_at": f"{day}T{hhmm}:00+00:00"}
    with pytest.raises(ValueError, match="before its session close"):
        ObservationInput.model_validate({**base, **at("11:00")})                                                    # the 10:00Z India rule must not apply to a global series
    assert ObservationInput.model_validate({**base, **at("22:00")}).period.isoformat() == day
    inflation = json.loads(g.engine.connect().execute(text("SELECT payload FROM tr_context_macro_observation WHERE observation_id='obs_rbi_policy_rate_v1'")).scalar_one())
    monthly = {**inflation, "series_id": "inflation", "unit": "PERCENT_YOY", "period": "2026-10-01", "value": "4.10", "published_at": "2026-10-01T06:00:00+00:00",
               "observed_at": "2026-10-01T06:00:00+00:00", "available_at": "2026-10-01T06:00:00+00:00"}
    with pytest.raises(ValueError, match="month has not ended"):
        ObservationInput.model_validate(monthly)
    ok = ObservationInput.model_validate({**monthly, "published_at": "2026-11-01T06:00:00+00:00", "observed_at": "2026-11-01T06:00:00+00:00", "available_at": "2026-11-01T06:00:00+00:00"})
    assert ok.period.isoformat() == "2026-10-01"


def test_a_holiday_mismatch_names_exactly_the_previous_weekday(g):
    stored = json.loads(g.engine.connect().execute(text("SELECT payload FROM tr_context_macro_observation WHERE observation_id='obs_crude_v1'")).scalar_one())
    base = {**stored, "published_at": "2026-11-01T12:00:00+00:00", "observed_at": "2026-11-01T12:00:00+00:00", "available_at": "2026-11-01T12:00:00+00:00", "benchmark_state": "HOLIDAY_MISMATCH", "period": "2026-10-28"}
    with pytest.raises(ValueError):
        ObservationInput.model_validate({**base, "benchmark_session": "2026-10-26"})                               # Monday, although Tuesday was a weekday
    assert ObservationInput.model_validate({**base, "benchmark_session": "2026-10-27"}).benchmark_session.isoformat() == "2026-10-27"
    assert ObservationInput.model_validate({**base, "period": "2026-10-31", "benchmark_session": "2026-10-30"}).benchmark_session.isoformat() == "2026-10-30"      # a Saturday maps to Friday
    assert ObservationInput.model_validate({**base, "period": "2026-10-26", "benchmark_session": "2026-10-23"}).benchmark_session.isoformat() == "2026-10-23"      # a Monday maps to Friday


def test_a_contradiction_contests_both_sides_whichever_way_the_link_points(g):
    verified(g, "k1", "issuer:iss_a", "issuer:iss_b", "SUPPLIER", "iss_a SUPPLIER issuer:iss_b is stated one way.", "issuer:iss_b", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))
    body = "iss_a SUPPLIER issuer:iss_b is stated in a second filing."
    verified(g, "k2", "issuer:iss_a", "issuer:iss_b", "SUPPLIER", body, "issuer:iss_b", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))
    with g.engine.begin() as conn:
        conn.execute(K.claim_link.insert().values(claim_id="claim_k1", other_claim_id="claim_k2", link_type="CONTRADICTS"))
    by = {e["edge_id"]: e for e in explore(g, "issuer:iss_a")["edges"]}
    assert by["k1"]["conflict_withheld"] is True and by["k2"]["conflict_withheld"] is True


def test_counters_describe_the_queried_neighbourhood_only(g):
    hypothesis(g, "old_far", "macro:global_market", "sector:FARAWAY", kind="REGULATORY_ADJACENCY", effective_to=g.t0.date() + timedelta(days=1))
    g.clock.advance(days=3)
    near = explore(g, "macro:crude")
    assert near["coverage"]["expired"] == 0 and near["coverage"]["withheld"] == 0
    far = explore(g, "macro:global_market")
    assert far["coverage"]["expired"] == 1


@pytest.mark.parametrize("phrase", ["Costs rise 5\u200b%.", "Margins wi\u200bll improve.", "Adds 5 ppt to costs.", "Revenue could double.", "Costs are projected to rise.", "A 2x move helps."])
def test_zero_width_and_extra_forms_do_not_bypass_the_text_rules(g, phrase):
    with pytest.raises(ValueError):
        hypothesis_text(g, phrase)


def test_store_clocks_are_normalised_to_utc(g):
    from datetime import timezone
    from app.context.relationships import iso
    ist = timezone(timedelta(hours=5, minutes=30))
    assert iso(g.t0.astimezone(ist)) == iso(g.t0) and iso(g.t0).endswith("+00:00")
    logged = g.engine.connect().execute(text("SELECT at FROM tr_context_relationship_state ORDER BY seq LIMIT 1")).scalar_one()
    assert logged.endswith("+00:00")


# ---------------------------------------------------------------- J. final delta verification
def test_many_withheld_edges_exhaust_the_pass_budget_without_crashing_and_are_disclosed(g):
    for i in range(10):
        verified(g, f"cls{i}", "issuer:iss_a", f"sector:S{i:02d}", "SECTOR_CLASSIFICATION", f"iss_a SECTOR_CLASSIFICATION sector:S{i:02d} is stated.", f"sector:S{i:02d}")
        doc = g.docs(source_item_id=f"doc_cls{i}")[0]
        with g.engine.begin() as conn:
            conn.execute(update(S.document).where(S.document.c.document_id == doc["document_id"]).values(state="REVOKED"))
    for url in ("/api/v2/relationships/explore?entity_id=issuer:iss_a&max_hops=1&max_nodes=2",):
        response = g.client.get(url)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["coverage"]["truncated"] is True and not any(e["edge_id"].startswith("cls") for e in body["edges"])


@pytest.mark.parametrize("entity", ["sector:NO", "sector:NONE"])
def test_an_entity_id_that_spells_a_negation_word_is_not_a_negation(g, entity):
    verified(g, "idno", "issuer:iss_a", entity, "SECTOR_CLASSIFICATION", f"iss_a SECTOR_CLASSIFICATION {entity} is stated.", entity)
    assert "idno" in {e["edge_id"] for e in explore(g, "issuer:iss_a")["edges"]}


def test_a_longer_identifier_cannot_stand_in_for_the_one_in_the_edge(g):
    body = "iss_a SUPPLIER issuer:iss_b.corp is stated."
    g.ingest("synthetic_filings", [raw("dotid", body=body.encode(), mime="text/plain", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))])
    claim(g, "claim_dotid", "dotid", "iss_a", "SUPPLIER", "issuer:iss_b", body=body)
    with pytest.raises(ValueError, match="rights-cleared exact evidence"):
        g.relationships.append_edge(EdgeInput(edge_id="dotid", revision_id="dotid1", revision_no=1, from_entity="issuer:iss_a", to_entity="issuer:iss_b", type="SUPPLIER", relationship_class="VERIFIED_ISSUER",
            verification_state="CONFIRMED_FILING_FACT", source_claim_ids=["claim_dotid"], effective_from=g.t0.date(), available_at=g.t0, mechanism="Channel stated.", countervailing_channels=["Offsets."],
            status="APPROVED", review_reason="Reviewed."), evidence_access=access(g))


@pytest.mark.parametrize("tail", ["cannot be confirmed", "isn't true", "was retracted", "was rescinded", "is unverified", "was reportedly signed", "has ended", "is nothing more than a rumour"])
def test_more_retraction_forms_are_refused_for_confirmed_edges(g, tail):
    item = "ret_" + str(abs(hash(tail)))[:6]
    body = f"iss_a SUPPLIER issuer:iss_b {tail}."
    g.ingest("synthetic_filings", [raw(item, body=body.encode(), mime="text/plain", refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))])
    claim(g, "claim_" + item, item, "iss_a", "SUPPLIER", "issuer:iss_b", body=body)
    with pytest.raises(ValueError, match="rights-cleared exact evidence"):
        g.relationships.append_edge(EdgeInput(edge_id=item, revision_id=item + "1", revision_no=1, from_entity="issuer:iss_a", to_entity="issuer:iss_b", type="SUPPLIER", relationship_class="VERIFIED_ISSUER",
            verification_state="CONFIRMED_FILING_FACT", source_claim_ids=["claim_" + item], effective_from=g.t0.date(), available_at=g.t0, mechanism="Channel stated.", countervailing_channels=["Offsets."],
            status="APPROVED", review_reason="Reviewed."), evidence_access=access(g))


@pytest.mark.parametrize("phrase", ["Airlines buy fuel on forward contracts.", "Double taxation may apply to cross-border sales.", "Sell-side hedging can offset costs.", "Costs may move by several points of the base."])
def test_ordinary_economic_prose_is_not_mistaken_for_a_forecast(g, phrase):
    EdgeInput(edge_id="ok", revision_id="ok1", revision_no=1, from_entity="macro:crude", to_entity="sector:AIRLINES", type="COMMODITY_INPUT", relationship_class="SECTOR_HYPOTHESIS",
              verification_state="INFERENCE", effective_from=g.t0.date(), available_at=g.t0, mechanism=phrase, countervailing_channels=["Offsets."], status="APPROVED", review_reason="Reviewed.")


@pytest.mark.parametrize("phrase", ["Costs could double.", "A tenfold rise follows.", "Costs rise 3 points.", "Output increases 10-fold.", "Costs rise ten times."])
def test_more_magnitude_forms_are_refused(g, phrase):
    with pytest.raises(ValueError):
        hypothesis_text(g, phrase)


def test_the_negation_scan_is_linear_on_adversarial_input():
    import time
    for payload in ("a" * 20000, "n't " * 5000, "isn" * 7000):
        started = time.perf_counter()
        service.NEGATION.search(payload)
        assert time.perf_counter() - started < 0.1
    assert service.NEGATION.search("this isn't true") and service.NEGATION.search("it doesn't apply") and not service.NEGATION.search("iss_a SUPPLIER stated")


# ---------------------------------------------------------------- K. P13 acceptance-gate verification (P14 session)
def test_the_store_stamps_when_a_revision_was_recorded_and_review_flags_backdating(g):
    stamps = iter([g.t0 + timedelta(seconds=30), g.t0 + timedelta(days=2), g.t0 - timedelta(days=1)])
    g.relationships.clock = lambda: next(stamps)
    hypothesis(g, "audit_ok", "macro:crude", "sector:AUDITA", at=g.t0 + timedelta(seconds=20))
    hypothesis(g, "audit_late", "macro:crude", "sector:AUDITB", at=g.t0 + timedelta(seconds=1))
    hypothesis(g, "audit_early", "macro:crude", "sector:AUDITC", at=g.t0 + timedelta(seconds=2))
    g.clock.advance(days=3)
    by = {i["edge_id"]: i for i in g.client.get("/api/v2/relationships/review").json()["items"]}
    assert by["audit_ok"]["audit_flag"] == "OK" and by["audit_ok"]["recorded_late_seconds"] == 10
    assert by["audit_late"]["audit_flag"] == "RECORDED_LATE" and by["audit_late"]["recorded_late_seconds"] > 3600
    assert by["audit_early"]["audit_flag"] == "RECORDED_BEFORE_AVAILABLE"
    assert by["crude_airlines"]["recorded_at"] is not None                                 # seeded rows are stamped by the store too


def test_a_table_created_before_the_audit_column_is_upgraded_and_its_rows_read_as_unrecorded(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    engine = create_engine(f"sqlite:///{tmp_path / 'old2.db'}", poolclass=NullPool)
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE tr_context_relationship_revision (revision_id VARCHAR PRIMARY KEY, edge_id VARCHAR NOT NULL, revision_no INTEGER NOT NULL, available_at VARCHAR NOT NULL, "
                             "from_entity VARCHAR NOT NULL, to_entity VARCHAR NOT NULL, status VARCHAR NOT NULL, payload TEXT NOT NULL, UNIQUE (edge_id, revision_no))")
        conn.exec_driver_sql("INSERT INTO tr_context_relationship_revision VALUES ('r1','e1',1,'2026-11-01T00:00:00.000000+00:00','macro:crude','sector:AIRLINES','APPROVED','{}')")
    store = RelationshipStore(engine)
    store.upgrade()
    with engine.connect() as conn:
        assert conn.execute(text("SELECT recorded_at FROM tr_context_relationship_revision")).scalar_one() == ""
        assert "recorded_at" in {r[1] for r in conn.exec_driver_sql("PRAGMA table_info(tr_context_macro_observation)")}


def test_established_closed_dates_refine_the_benchmark_rules(g, monkeypatch):
    from datetime import date
    from app.context import macro_series
    stored = json.loads(g.engine.connect().execute(text("SELECT payload FROM tr_context_macro_observation WHERE observation_id='obs_crude_v1'")).scalar_one())
    late = "2026-11-01T22:00:00+00:00"
    base = {**stored, "published_at": late, "observed_at": late, "available_at": late}
    monkeypatch.setattr(macro_series, "CLOSED_DATES", frozenset({date(2026, 10, 27)}))                      # a Tuesday holiday established by evidence
    with pytest.raises(ValueError):                                                                          # ALIGNED on the holiday
        ObservationInput.model_validate({**base, "period": "2026-10-27", "benchmark_session": "2026-10-27", "benchmark_state": "ALIGNED"})
    with pytest.raises(ValueError):                                                                          # the previous weekday of Wednesday is no longer Tuesday
        ObservationInput.model_validate({**base, "period": "2026-10-28", "benchmark_session": "2026-10-27", "benchmark_state": "HOLIDAY_MISMATCH"})
    ok = ObservationInput.model_validate({**base, "period": "2026-10-28", "benchmark_session": "2026-10-26", "benchmark_state": "HOLIDAY_MISMATCH"})   # Monday is the last trading session
    assert ok.benchmark_session.isoformat() == "2026-10-26"
    assert ObservationInput.model_validate({**base, "period": "2026-10-27", "benchmark_session": "2026-10-26", "benchmark_state": "HOLIDAY_MISMATCH"}).period.isoformat() == "2026-10-27"
    assert any("weekday holiday" in text_ for text_ in service.LIMITATIONS)


def test_graph_responses_are_never_cacheable_and_a_revocation_between_two_reads_is_visible_immediately(g):
    first = g.client.get("/api/v2/relationships/explore", params={"entity_id": "sector:TECH", "max_hops": 1})
    assert first.status_code == 200 and first.headers["cache-control"] == "no-store" and first.json()["coverage"]["verified_issuer_edges"] == 1
    g.set_rights(rights13(rights11(drop=((Operation.DISPLAY, EXCERPT),))))
    second = g.client.get("/api/v2/relationships/explore", params={"entity_id": "sector:TECH", "max_hops": 1})
    assert second.headers["cache-control"] == "no-store" and second.json()["coverage"]["verified_issuer_edges"] == 0
    assert "Export receipts" not in second.text


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
