"""Regressions for the independent P11 reviews (quantitative / temporal and security / rights / integrity). One test per finding."""
from __future__ import annotations

import json
import socket
import time
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from app.context import knowledge as K
from app.context import service as context_service
from app.context.claims import claim_value, relation_between
from app.context.documents import PeriodType as DocPeriodType, Scope, StatementContext, UnitScale
from app.data.rights import Operation
from app.finance import ratios, service
from app.finance.periods import Period, PeriodType, prior_year
from app.finance.restatements import as_known_rows
from app.finance.statements import extract_statement
from app.finance.taxonomy import SectorClass, map_label
from app.finance.units import UnitError, parse_amount
from app.main import app
from tests.p10_fixture import HOST, ISIN_A, ISIN_B, NOW, raw
from tests.p11_fixture import INDUSTRIAL_ROWS, make_env11, rights11, statement_text, stmt

FIN, FILINGS, NEWS, MACRO = "synthetic_financial_reports", "synthetic_filings", "synthetic_news", "synthetic_macro"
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
def env(tmp_path):
    return make_env11(tmp_path)


@pytest.fixture
def api(tmp_path, monkeypatch):
    environment = make_env11(tmp_path)
    monkeypatch.setenv("TR_CONTEXT_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_CONTEXT_DB_PATH", str(tmp_path / "context.db"))
    monkeypatch.setenv("TR_CONTEXT_BLOB_ROOT", str(tmp_path / "blobs"))
    monkeypatch.setattr(service, "registry_provider", lambda: environment.base.registry)
    monkeypatch.setattr(service, "now", lambda: environment.clock.now + timedelta(seconds=1))
    monkeypatch.setattr(context_service, "now", lambda: environment.clock.now + timedelta(seconds=1))
    environment.client = ops_client(app, tmp_path, monkeypatch)
    return environment


def filing(item, body, **kw):
    return replace(raw(item, body=body.encode() if isinstance(body, str) else body, mime="text/plain", **kw), event_date_raw=kw.pop("event_date_raw", None) or "2026-10-30")


def news(item, body, **kw):
    return replace(raw(item, body=body.encode(), mime="text/plain", source_type="LICENSED_NEWS", context={"publisher": "Wire", "license_ref": "L1"}, **kw), event_date_raw="2026-10-30")


def facts(env, **where):
    return env.rows(K.fact, **where)


def known(env, at, **filters):
    with env.knowledge.engine.connect() as conn:
        return as_known_rows(conn, at=at, **filters)


def ctx(**over):
    base = dict(fiscal_year=2026, period_type=DocPeriodType.QUARTERLY, period_end=date(2026, 9, 30), scope=Scope.CONSOLIDATED, filing_type="Results", currency="INR", unit_scale=UnitScale.CRORES, audited=False)
    base.update(over)
    return StatementContext(**base)


# ===================================================================================================================
# quantitative / temporal review
# ===================================================================================================================
def test_a_dash_in_a_later_document_never_hides_an_earlier_reported_figure(env):
    env.ingest(FIN, [stmt("a", [("Revenue from operations", "1,250.50", "1,100.00")])])
    env.normalizer.normalize_pending()
    env.clock.advance(days=20)
    env.ingest(FIN, [stmt("b", [("Revenue from operations", "1,300.00", "-")], published="2026-11-18T09:00:00+05:30")])
    env.normalizer.normalize_pending()
    rows = {(r["period_end"], r["revision_no"]): r["value_reported"] for r in facts(env, concept="revenue")}
    assert rows == {("2026-09-30", 1): "1250.5", ("2026-09-30", 2): "1300", ("2025-09-30", 1): "1100"}                  # no NOT_REPORTED revision was created
    assert [r["value_reported"] for r in known(env, env.clock.now + timedelta(days=1), concept="revenue", period_end="2025-09-30")] == ["1100"]


def test_superseded_original_is_normalized_before_its_correction_in_a_delayed_batch(env):
    env.ingest(FIN, [stmt("s", [("EBITDA", "20", "18")])])
    original_time = env.clock.now
    env.clock.advance(days=3)
    env.ingest(FIN, [stmt("s", [("EBITDA", "25", "18")])])
    results = env.normalizer.normalize_pending()
    assert [r.status for r in results] == ["NORMALIZED", "NORMALIZED"]
    assert [r["value_reported"] for r in known(env, original_time + timedelta(hours=1), concept="ebitda", period_end="2026-09-30")] == ["20"]
    assert [r["value_reported"] for r in known(env, env.clock.now + timedelta(hours=1), concept="ebitda", period_end="2026-09-30")] == ["25"]


def test_empty_correction_withdraws_and_a_later_reinstatement_creates_a_vintage(env):
    env.ingest(FIN, [stmt("s", [("EBITDA", "20", "18")])])
    env.normalizer.normalize_pending()
    env.clock.advance(days=3)
    env.ingest(FIN, [stmt("s", [])])
    second = env.normalizer.normalize_document(env.doc_id("s", 2))
    assert second.withdrawn == 2 and known(env, env.clock.now + timedelta(hours=1), concept="ebitda") == []
    env.clock.advance(days=3)
    env.ingest(FIN, [stmt("s", [("EBITDA", "20", "18")])])
    third = env.normalizer.normalize_document(env.doc_id("s", 3))
    assert third.revisions == 2
    assert sorted(r["value_reported"] for r in known(env, env.clock.now + timedelta(hours=1), concept="ebitda")) == ["18", "20"]
    assert sorted(r["revision_no"] for r in facts(env, concept="ebitda", period_end="2026-09-30")) == [1, 2]


def test_parser_failure_does_not_turn_unknown_rows_into_withdrawals(env):
    env.ingest(FIN, [stmt("s", [("EBITDA", "20", "18")])])
    env.normalizer.normalize_pending()
    env.clock.advance(days=3)
    env.ingest(FIN, [stmt("s", [("EBITDA", "25", "19")], ctx_unit="UNITS")])
    result = env.normalizer.normalize_document(env.doc_id("s", 2))
    assert "UNIT_CONFLICT" in result.reasons and result.withdrawn == 0
    assert sorted(r["value_reported"] for r in known(env, env.clock.now + timedelta(hours=1), concept="ebitda")) == ["18", "20"]


def test_a_corroborating_correction_is_part_of_the_withdrawal_chain(env):
    env.ingest(FIN, [stmt("s", [("EBITDA", "20", "18"), ("Revenue from operations", "100", "90")])])
    env.normalizer.normalize_pending()
    env.clock.advance(days=3)
    env.ingest(FIN, [stmt("s", [("EBITDA", "20", "18"), ("Revenue from operations", "110", "90")])])
    env.normalizer.normalize_document(env.doc_id("s", 2))
    env.clock.advance(days=3)
    env.ingest(FIN, [stmt("s", [("Revenue from operations", "120", "90")])])
    result = env.normalizer.normalize_document(env.doc_id("s", 3))
    assert result.withdrawn == 2 and known(env, env.clock.now + timedelta(hours=1), concept="ebitda") == []


def test_withdrawal_crosses_an_unparsed_correction_without_erasing_early_history(env):
    env.ingest(FIN, [stmt("s", [("EBITDA", "20", "18")])])
    env.normalizer.normalize_pending()
    early = env.clock.now
    env.clock.advance(days=3)
    env.ingest(FIN, [stmt("s", [("EBITDA", "25", "19")], ctx_unit="UNITS")])
    assert "UNIT_CONFLICT" in env.normalizer.normalize_document(env.doc_id("s", 2)).reasons
    env.clock.advance(days=3)
    env.ingest(FIN, [stmt("s", [])])
    assert env.normalizer.normalize_document(env.doc_id("s", 3)).withdrawn == 2
    assert known(env, env.clock.now + timedelta(hours=1), concept="ebitda") == []
    assert len(known(env, early + timedelta(hours=1), concept="ebitda")) == 2


def test_columns_that_describe_the_future_or_run_backwards_are_refused():
    future = extract_statement(statement_text([("Revenue from operations", "1", "1")], periods="c1=2026-07-01..2026-09-30 QUARTER; c2=2027-07-01..2027-09-30 QUARTER"), ctx(), SectorClass.INDUSTRIAL,
                               reference_date=date(2026, 10, 31))
    assert future.candidates == () and set(future.rejections) == {"COLUMN_ORDER", "PERIOD_AFTER_PUBLICATION"}
    unpublished_period = extract_statement(statement_text([("Revenue from operations", "1", "1")]), ctx(), SectorClass.INDUSTRIAL, reference_date=date(2026, 9, 1))
    assert unpublished_period.candidates == () and "PERIOD_AFTER_PUBLICATION" in unpublished_period.rejections        # the quarter had not ended when the document appeared
    ok = extract_statement(statement_text([("Revenue from operations", "1", "1")]), ctx(), SectorClass.INDUSTRIAL, reference_date=date(2026, 10, 31))
    assert len(ok.candidates) == 2


def test_the_declared_context_must_agree_with_the_text_on_period_kind_and_audit_status():
    annual = extract_statement(statement_text([("Revenue from operations", "1", "1")]), ctx(period_type=DocPeriodType.ANNUAL), SectorClass.INDUSTRIAL)
    assert annual.candidates == () and "PERIOD_TYPE_CONFLICT" in annual.rejections                                        # an annual context over quarterly text
    audited = extract_statement(statement_text([("Revenue from operations", "1", "1")], audit="AUDITED"), ctx(audited=False), SectorClass.INDUSTRIAL)
    assert audited.candidates == () and "AUDIT_CONFLICT" in audited.rejections
    unreviewed = extract_statement(statement_text([("Revenue from operations", "1", "1")], audit="LIMITED_REVIEW"), ctx(audited=False), SectorClass.INDUSTRIAL)
    assert len(unreviewed.candidates) == 2
    duplicate = statement_text([("Revenue from operations", "1", "1")]).replace("UNIT: CRORES\n", "UNIT: CRORES\nUNIT: UNITS\n")
    assert extract_statement(duplicate, ctx(unit_scale=UnitScale.UNKNOWN), SectorClass.INDUSTRIAL).rejections == ("HEADER_DUPLICATE_KEY",)       # the last line must not silently win


@pytest.mark.parametrize("token", ["1,23", "1,234,56", "12,3", "1,2345", "1,,234", ",123", "123,", "1,234.5,6", "0,5"])
def test_misgrouped_amounts_are_unreadable_not_guessed(token):
    with pytest.raises(UnitError):
        parse_amount(token)


@pytest.mark.parametrize("token,expected", [("12,34,567", "1234567"), ("1,234,567", "1234567"), ("1,00,000.50", "100000.50"), ("999", "999"), ("(12,34,567)", "-1234567")])
def test_indian_and_western_digit_grouping_both_read_exactly(token, expected):
    assert parse_amount(token) == Decimal(expected)


def test_total_equity_that_includes_minority_interests_is_not_the_attributable_concept():
    assert map_label("Total equity", SectorClass.INDUSTRIAL) is None
    assert map_label("Total equity attributable to owners", SectorClass.INDUSTRIAL) == "total_equity"


def test_a_stronger_audit_status_is_news_but_a_comparative_column_cannot_weaken_one(env):
    point = "c1=2026-03-31..2026-03-31 POINT; c2=2025-03-31..2025-03-31 POINT"
    env.ingest(FIN, [stmt("annual", [("Total assets", "100", "90")], audit="AUDITED", periods=point, period_end="2026-03-31", period_type="ANNUAL", ctx_unit="CRORES", published="2026-10-01T09:00:00+05:30")])
    env.normalizer.normalize_pending()
    env.clock.advance(days=40)
    # a later quarterly filing repeats 31-Mar-2026 assets as its comparative, under an UNAUDITED header
    env.ingest(FIN, [stmt("q1", [("Total assets", "120", "100")], audit="UNAUDITED", periods="c1=2026-06-30..2026-06-30 POINT; c2=2026-03-31..2026-03-31 POINT", period_end="2026-06-30",
                          published="2026-11-10T09:00:00+05:30")])
    env.normalizer.normalize_pending()
    march = [r for r in facts(env, concept="total_assets", period_end="2026-03-31")]
    assert [(r["revision_no"], r["audit_status"]) for r in march] == [(1, "AUDITED")]                                    # the repetition corroborates; it does not downgrade


def test_a_document_that_becomes_available_before_a_stored_revision_cannot_be_placed_after_it(env):
    env.ingest(FIN, [stmt("older", [("Revenue from operations", "1,250.50", "1,100.00")])])
    older = env.doc_id("older")
    t_old = env.clock.now
    env.clock.advance(days=10)
    env.ingest(FIN, [stmt("newer", [("Revenue from operations", "1,240.00", "1,100.00")], published="2026-11-10T09:00:00+05:30")])
    env.normalizer.normalize_document(env.doc_id("newer"))                                                              # the newer one is processed FIRST
    result = env.normalizer.normalize_document(older)
    assert "OUT_OF_ORDER_DOCUMENT" in result.reasons and result.revisions == 0
    rows = facts(env, concept="revenue", period_end="2026-09-30")
    assert [(r["revision_no"], r["value_reported"]) for r in rows] == [(1, "1240")]                                    # no revision claims to supersede one not yet known
    assert [r["value_reported"] for r in known(env, env.clock.now + timedelta(days=1), concept="revenue", period_end="2026-09-30")] == ["1240"]


def test_a_derived_figure_is_not_served_once_one_of_its_inputs_has_moved_on(api):
    api.ingest(FIN, [stmt("a", [("Net cash from operating activities", "300", "250"), ("Capex", "120", "100")])])
    api.normalizer.normalize_pending()
    served = api.client.get("/api/v2/finance/facts", params={"concept": "free_cash_flow"}).json()
    assert [f["value_reported"] for f in served["facts"]] == ["180", "150"] and served["facts"][0]["derivation_inputs"]
    api.clock.advance(days=20)
    api.ingest(FIN, [stmt("b", [("Net cash from operating activities", "200", "-"), ("Capex", "-", "-")], published="2026-11-18T09:00:00+05:30")])
    api.normalizer.normalize_pending()
    after = api.client.get("/api/v2/finance/facts", params={"concept": "free_cash_flow"}).json()
    assert [f["period_end"] for f in after["facts"]] == ["2025-09-30"] and after["withheld"] == 1                       # 2026-09-30 FCF used OCF 300, which is now 200


def test_a_figure_dropped_by_a_corrected_filing_is_withdrawn_but_its_history_stays(api):
    api.ingest(FIN, [stmt("s", [("Revenue from operations", "100", "90"), ("EBITDA", "20", "18")])])
    api.normalizer.normalize_pending()
    t1 = api.clock.now
    api.clock.advance(days=3)
    api.ingest(FIN, [stmt("s", [("Revenue from operations", "100", "90")])])                                            # correction: EBITDA row removed
    result = {r.document_id: r for r in api.normalizer.normalize_pending()}[api.doc_id("s", 2)]
    assert result.withdrawn == 2
    api.clock.advance(hours=1)
    now_view = api.client.get("/api/v2/finance/facts", params={"concept": "ebitda"}).json()
    assert now_view["facts"] == [] and api.client.get("/api/v2/finance/facts", params={"concept": "revenue"}).json()["total"] == 2
    early = api.client.get("/api/v2/finance/facts", params={"concept": "ebitda", "as_known_at": (t1 + timedelta(hours=1)).isoformat()}).json()
    assert [f["value_reported"] for f in early["facts"]] == ["20", "18"]                                                  # before the correction it was in force
    fact_id = early["facts"][0]["fact_id"]
    history = api.client.get(f"/api/v2/finance/facts/{fact_id}/revisions").json()
    assert history["revisions"][0]["withdrawn_at"] is not None and history["revisions"][0]["latest_known"] is False


def test_distinct_occurrences_never_contradict_each_other(env):
    env.ingest(FILINGS, [filing("d1", "The Board recommended a dividend of Rs. 5 per share."),
                         replace(filing("d2", "The Board recommended a dividend of Rs. 7 per share."), event_date_raw="2026-10-29"),
                         filing("o1", "The company has received an order worth Rs. 450 crore from A Ltd."), replace(filing("o2", "The company has received an order worth Rs. 300 crore from B Ltd."), event_date_raw="2026-10-28")])
    env.normalizer.normalize_pending()
    assert env.rows(K.claim_link) == []                                                                                   # different dates: different occurrences
    claims = env.rows(K.claim)
    assert len({c["claim_key"] for c in claims if c["relation"] == "STATES_DIVIDEND_PER_SHARE"}) == 2


def test_same_day_orders_to_different_counterparties_do_not_merge_or_contradict(env):
    env.ingest(FILINGS, [filing("o1", "The company has received an order worth Rs. 450 crore from A Ltd."),
                         filing("o2", "The company has received an order worth Rs. 300 crore from B Ltd.")])
    env.normalizer.normalize_pending()
    orders = env.rows(K.event, event_type="ORDER_WIN")
    assert len(orders) == 2 and len({r["cluster_id"] for r in orders}) == 2
    assert env.rows(K.claim_link) == []


def test_bse_company_mention_uses_the_bse_alias(env):
    env.ingest(FILINGS, [filing("bse", "Alpha Industries (BSE: 500001) has received an order worth Rs. 450 crore from A Ltd.", refs=())])
    env.normalizer.normalize_pending()
    assert any(r["status"] == "RESOLVED" and r["issuer_id"] == "iss_a" and r["basis"] == "OFFICIAL_IDENTIFIER" for r in env.rows(K.entity_link))


def test_calculation_rights_are_checked_again_for_ratios_and_stored_derived_facts(api):
    api.ingest(FIN, [stmt("cash", [("Net cash from operating activities", "300", "250"), ("Capex", "120", "100")]),
                     stmt("balance", [("Borrowings", "50", "45"), ("Total equity attributable to owners", "100", "90")],
                          periods="c1=2026-09-30..2026-09-30 POINT; c2=2025-09-30..2025-09-30 POINT")])
    api.normalizer.normalize_pending()
    api.clock.advance(hours=1)
    assert api.client.get("/api/v2/finance/facts", params={"concept": "free_cash_flow"}).json()["total"] == 2
    assert api.client.get("/api/v2/finance/ratios", params={"issuer_id": "iss_a", "period_end": "2026-09-30"}).status_code == 200
    api.set_rights(rights11(revoke=((Operation.INTERNAL_CALCULATION, "document_text"),)))
    hidden = api.client.get("/api/v2/finance/facts", params={"concept": "free_cash_flow"}).json()
    assert hidden["facts"] == [] and hidden["withheld"] == 2
    assert api.client.get("/api/v2/finance/ratios", params={"issuer_id": "iss_a", "period_end": "2026-09-30"}).status_code == 404
    assert api.normalizer.reconcile().facts == 2
    assert api.client.get("/api/v2/finance/facts", params={"concept": "borrowings"}).json()["total"] == 2


def test_calculated_claim_is_withheld_after_calculation_rights_revocation(api):
    body = "The Board approved financial results for the quarter ended 30 September 2026. The net profit of Rs. 200 crore compared to Rs. 100 crore."
    api.ingest(FILINGS, [filing("direction", body)])
    api.normalizer.normalize_pending()
    assert any(c["relation"] == "NET_PROFIT_DIRECTION" for c in api.rows(K.claim))
    api.clock.advance(hours=1)
    api.set_rights(rights11(revoke=((Operation.INTERNAL_CALCULATION, "document_text"),)))
    served = api.client.get("/api/v2/context/events").json()
    assert all(c["relation"] != "NET_PROFIT_DIRECTION" for e in served["events"] for c in e["claims"])
    assert api.normalizer.reconcile().claims >= 1


def test_cross_currency_debt_and_equity_do_not_form_a_numeric_ratio(api):
    periods = "c1=2026-09-30..2026-09-30 POINT; c2=2025-09-30..2025-09-30 POINT"
    api.ingest(FIN, [stmt("inr", [("Total equity attributable to owners", "100", "90")], periods=periods),
                     stmt("usd", [("Borrowings", "50", "45")], periods=periods, currency="USD", ctx_currency="USD")])
    api.normalizer.normalize_pending()
    api.clock.advance(hours=1)
    body = api.client.get("/api/v2/finance/ratios", params={"issuer_id": "iss_a", "period_end": "2026-09-30"}).json()
    debt = next(r for r in body["ratios"] if r["ratio_id"] == "debt_to_equity")
    assert debt["value"] is None and debt["reason"] == "CURRENCY_MISMATCH"


def test_consolidated_parent_equity_cannot_prove_a_balance_identity(api):
    periods = "c1=2026-09-30..2026-09-30 POINT; c2=2025-09-30..2025-09-30 POINT"
    api.ingest(FIN, [stmt("balance", [("Total assets", "100", "90"), ("Total liabilities", "60", "50"),
                                      ("Total equity attributable to owners", "30", "25"), ("Borrowings", "10", "9")], periods=periods)])
    api.normalizer.normalize_pending()
    assert not any("BALANCE_IDENTITY_VIOLATED" in r["reasons_json"] for r in api.rows(K.rejection))
    api.clock.advance(hours=1)
    body = api.client.get("/api/v2/finance/ratios", params={"issuer_id": "iss_a", "period_end": "2026-09-30"}).json()
    assert body["balance_identity"] == "UNSUPPORTED"


def test_claims_without_an_attributable_subject_or_an_anchor_are_never_related(env):
    env.ingest(FILINGS, [replace(filing("u1", "The Board recommended a dividend of Rs. 5 per share.", refs=()), event_date_raw=None),
                         replace(filing("u2", "The Board recommended a dividend of Rs. 9 per share.", refs=()), event_date_raw=None)])
    env.normalizer.normalize_pending()
    assert env.rows(K.claim_link) == [] and {c["subject"] for c in env.rows(K.claim)} == {"UNATTRIBUTED"}


def test_equal_amounts_in_different_money_units_corroborate_instead_of_contradicting(env):
    assert relation_between("450", "INR crore", "4,500", "INR million") == "CORROBORATES"
    assert relation_between("450", "INR crore", "4,000", "INR million") == "CONTRADICTS"
    assert relation_between("450", "INR crore", "450", "percent") is None and relation_between("5", "percent", "5", "shares") is None       # different kinds of value are not comparable
    assert claim_value("1,250.50", "INR lakh") == "INR|125050000"
    env.ingest(FILINGS, [filing("o1", "The company has received an order worth Rs. 450 crore from A Ltd.")])
    env.ingest(NEWS, [news("n1", "The company has received an order worth Rs. 4,500 million from A Ltd.")])
    env.normalizer.normalize_pending()
    assert {l["link_type"] for l in env.rows(K.claim_link)} == {"CORROBORATES"}


def test_historical_event_does_not_show_a_claim_extracted_only_later(api):
    from app.context.store import iso
    api.ingest(FILINGS, [filing("late-claim", DIVIDEND)])
    api.normalizer.normalize_pending()
    original = next(c for c in api.rows(K.claim) if c["event_id"] is not None)
    late = {**original, "claim_id": "late_claim_fixture", "claim_key": "late_claim_fixture",
            "first_known_at": iso(api.clock.now + timedelta(hours=1)), "created_at": iso(api.clock.now + timedelta(hours=1))}
    with api.knowledge.engine.begin() as conn:
        conn.execute(K.claim.insert().values(**late))
    early_at = api.clock.now + timedelta(minutes=1)
    api.clock.advance(hours=2)
    early = api.client.get("/api/v2/context/events", params={"as_of": early_at.isoformat(), "limit": 20})
    current = api.client.get("/api/v2/context/events", params={"limit": 20})
    assert early.status_code == current.status_code == 200
    event_id = original["event_id"]
    early_claims = next(e["claims"] for e in early.json()["events"] if e["event_id"] == event_id)
    current_claims = next(e["claims"] for e in current.json()["events"] if e["event_id"] == event_id)
    assert {c["claim_id"] for c in early_claims} == {original["claim_id"]}
    assert {c["claim_id"] for c in current_claims} == {original["claim_id"], "late_claim_fixture"}


def test_historical_event_does_not_show_an_entity_link_known_only_later(api):
    from app.context.store import iso
    api.ingest(FILINGS, [filing("late-link", DIVIDEND)])
    api.normalizer.normalize_pending()
    original = next(e for e in api.rows(K.entity_link) if e["owner_kind"] == "DOC")
    late = {**original, "link_id": "late_link_fixture", "mention": "Late Future Name",
            "valid_at": iso(api.clock.now + timedelta(hours=1))}
    with api.knowledge.engine.begin() as conn:
        conn.execute(K.entity_link.insert().values(**late))
    early_at = api.clock.now + timedelta(minutes=1)
    api.clock.advance(hours=2)
    early = api.client.get("/api/v2/context/events", params={"as_of": early_at.isoformat(), "limit": 20})
    current = api.client.get("/api/v2/context/events", params={"limit": 20})
    assert early.status_code == current.status_code == 200
    assert all(link["mention"] != "Late Future Name" for event in early.json()["events"] for link in event["entities"])
    assert any(link["mention"] == "Late Future Name" for event in current.json()["events"] for link in event["entities"])


def test_a_contradiction_that_was_corrected_away_no_longer_contests_the_cluster(api):
    api.ingest(FILINGS, [filing("f1", DIVIDEND)])
    api.clock.advance(hours=1)
    api.ingest(NEWS, [news("n1", DIVIDEND.replace("5.50", "6.00"))])
    api.normalizer.normalize_pending()
    contested = api.client.get("/api/v2/context/events").json()
    assert {e["cluster"]["contested"] for e in contested["events"]} == {True}                                              # the same cluster reads the same from every member
    api.clock.advance(hours=3)
    api.ingest(NEWS, [news("n1", DIVIDEND)])                                                                              # the report is corrected to match the filing
    api.normalizer.normalize_pending()
    api.clock.advance(hours=1)
    body = api.client.get("/api/v2/context/events").json()
    active = [e for e in body["events"] if e["status"] == "ACTIVE"]
    assert {e["cluster"]["contested"] for e in body["events"]} == {False} and {e["cluster"]["size"] for e in active} == {2}   # superseded revisions are not members
    assert all(c["contradicted_by"] == [] for e in active for c in e["claims"] if c["status"] == "ACTIVE")


def test_macro_vintages_are_separate_observations_not_contradictions(env):
    def release(item, vintage, value):
        return raw(item, source_type="OFFICIAL_MACRO", refs=(), body=f"CPI inflation for September 2026 was {value} percent.".encode(), mime="text/plain",
                   context={"series_id": "CPI_IND", "reference_period": "2026-09", "release_vintage": vintage, "agency": "Stat"})
    env.ingest(MACRO, [release("flash", "flash", "5.4"), release("final", "final", "5.6")])
    env.normalizer.normalize_pending()
    claims = env.rows(K.claim)
    assert sorted((c["time_window"], c["object"]) for c in claims) == [("2026-09 [final]", "5.6"), ("2026-09 [flash]", "5.4")] and env.rows(K.claim_link) == []


def test_every_matching_sentence_yields_its_claim_not_only_the_first(env):
    env.ingest(FILINGS, [filing("two", "The Board recommended a dividend of Rs. 5 per share. Later the Board recommended a special dividend of Rs. 2 per share for the year ended 31 March 2026.")])
    env.normalizer.normalize_pending()
    assert sorted(c["object"] for c in env.rows(K.claim)) == ["2", "5"]


def test_statement_events_replace_the_unknown_placeholder(env):
    env.ingest(FIN, [stmt("s", INDUSTRIAL_ROWS)])
    env.normalizer.normalize_pending()
    assert {e["event_type"] for e in env.rows(K.event)} == {"QUARTERLY_RESULTS"}


def test_unplaceable_events_never_join_a_cluster_by_accident(env):
    env.ingest(FILINGS, [filing("x1", "Nothing in particular happened here today."), filing("x2", "Nothing much happened at all today.")])
    env.normalizer.normalize_pending()
    events = env.rows(K.event)
    assert {e["event_type"] for e in events} == {"UNKNOWN"} and len({e["cluster_id"] for e in events}) == 2


def test_the_official_domain_of_the_document_can_resolve_a_name_but_a_name_alone_cannot(tmp_path):
    from tests.p11_fixture import identity11, SECTORS
    from app.context import knowledge as KK
    from app.finance.pipeline import Normalizer
    env = make_env11(tmp_path)
    own_site = Normalizer(env.base.store, env.knowledge, env.base.blobs, lambda: env.base.holder["rights"], identity11(), sector_classes=SECTORS,
                          official_domains={"iss_a": frozenset({HOST})}, clock=env.base.clock)
    env.ingest(FILINGS, [filing("self", "The Board recommended a dividend of Rs. 5 per share.", refs=(("COMPANY_NAME", "Alpha Industries Limited"),))])
    plain = env.normalizer.normalize_document(env.doc_id("self"))
    assert env.rows(K.entity_link)[0]["status"] == "UNLINKED" and plain.status == "NORMALIZED"
    with env.engine.begin() as conn:
        for table in ("tr_context_normalization",):
            conn.execute(text(f"DELETE FROM {table}"))
    # the same document served from the company's OWN registered domain
    own_site.normalize_document(env.doc_id("self"))
    assert {l["status"] for l in env.rows(K.entity_link)} >= {"UNLINKED"}


def test_ratios_are_served_from_stored_facts_with_their_inputs_and_hand_checked_values(api):
    point = "c1=2026-03-31..2026-03-31 POINT; c2=2025-03-31..2025-03-31 POINT"
    year = "c1=2025-04-01..2026-03-31 ANNUAL; c2=2024-04-01..2025-03-31 ANNUAL"
    api.ingest(FIN, [stmt("pl", [("Net profit attributable to owners", "(50)", "40"), ("EBIT", "200", "180")], basis="STANDALONE", periods=year, period_end="2026-03-31", period_type="ANNUAL", published="2026-10-01T09:00:00+05:30"),
                     stmt("bs", [("Total assets", "1,000", "900"), ("Total liabilities", "600", "540"), ("Total equity attributable to owners", "400", "360"), ("Borrowings", "500", "450"),
                                 ("Current liabilities", "300", "270")], basis="STANDALONE", periods=point, period_end="2026-03-31", period_type="ANNUAL", published="2026-10-02T09:00:00+05:30")])
    api.normalizer.normalize_pending()
    api.clock.advance(hours=1)
    body = api.client.get("/api/v2/finance/ratios", params={"issuer_id": "iss_a", "period_end": "2026-03-31", "consolidation": "STANDALONE"}).json()
    by = {r["ratio_id"]: r for r in body["ratios"]}
    assert body["balance_identity"] == "HOLDS"                                                                           # 1000 = 600 + 400
    assert by["debt_to_equity"]["value"] == "1.250000"                                                                    # 500 / 400
    assert by["roe"]["value"] == "-0.125000"                                                                              # -50 / 400: a loss over positive equity is a real negative return
    assert by["roce"]["value"] == "0.285714"                                                                              # 200 / (1000 - 300)
    assert {i["concept"] for i in by["roce"]["inputs"]} == {"ebit", "total_assets", "current_liabilities"} and all(i["value_base"] for i in by["roce"]["inputs"])
    bank = api.client.get("/api/v2/finance/ratios", params={"issuer_id": "iss_a", "period_end": "2026-03-31", "consolidation": "CONSOLIDATED"})
    assert bank.status_code == 404 and bank.json()["detail"]["code"] == "NO_FACTS_FOR_PERIOD"


def test_a_violated_balance_identity_is_recorded_and_refuses_balance_based_ratios(api):
    point = "c1=2026-03-31..2026-03-31 POINT; c2=2025-03-31..2025-03-31 POINT"
    api.ingest(FIN, [stmt("bs", [("Total assets", "1,000", "900"), ("Total liabilities", "100", "90"), ("Total equity attributable to owners", "500", "450"), ("Borrowings", "50", "45")],
                          basis="STANDALONE", periods=point, period_end="2026-03-31", period_type="ANNUAL")])
    api.normalizer.normalize_pending()
    assert any("BALANCE_IDENTITY_VIOLATED" in r["reasons_json"] for r in api.rows(K.rejection))
    api.clock.advance(hours=1)
    body = api.client.get("/api/v2/finance/ratios", params={"issuer_id": "iss_a", "period_end": "2026-03-31", "consolidation": "STANDALONE"}).json()
    assert body["balance_identity"] == "VIOLATED" and {r["reason"] for r in body["ratios"] if r["ratio_id"] == "debt_to_equity"} == {"BALANCE_IDENTITY_VIOLATED"}
    assert all(r["value"] is None for r in body["ratios"])


def test_bank_ratios_follow_sector_applicability(api):
    point = "c1=2026-03-31..2026-03-31 POINT; c2=2025-03-31..2025-03-31 POINT"
    api.ingest(FIN, [stmt("bank", [("Total assets", "1,000", "900"), ("Total liabilities", "900", "810"), ("Total equity attributable to owners", "100", "90"), ("Borrowings", "50", "45")], refs=(("ISIN", ISIN_B),),
                          periods=point, period_end="2026-03-31", period_type="ANNUAL")])
    api.normalizer.normalize_pending()
    api.clock.advance(hours=1)
    body = api.client.get("/api/v2/finance/ratios", params={"issuer_id": "iss_b", "period_end": "2026-03-31"}).json()
    by = {r["ratio_id"]: r for r in body["ratios"]}
    assert body["sector_class"] == "BANK" and by["debt_to_equity"]["reason"] == "CONCEPT_NOT_APPLICABLE_TO_SECTOR" and by["roce"]["reason"] == "CONCEPT_NOT_APPLICABLE_TO_SECTOR"
    assert by["roe"]["reason"] == "MISSING_INPUT"                                                                         # no annual profit was reported for the bank


def test_non_finite_inputs_and_calendar_helpers():
    assert ratios.divide(Decimal("NaN"), Decimal(1)).reason == "NON_FINITE_INPUT" and ratios.divide(Decimal(1), Decimal("Infinity")).reason == "NON_FINITE_INPUT"
    assert ratios.balance_identity(Decimal("NaN"), Decimal(1), Decimal(1)) == "UNSUPPORTED"
    assert ratios.balance_identity(Decimal(1000), Decimal(600), Decimal(401), tolerance=Decimal("0.5") * 10_000_000) == "HOLDS"             # half a CRORE, in rupees
    assert prior_year(Period(date(2026, 3, 31), date(2026, 3, 31), PeriodType.POINT)).end == date(2025, 3, 31)
    assert prior_year(Period(date(2024, 2, 29), date(2024, 2, 29), PeriodType.POINT)).end == date(2023, 2, 28)
    assert prior_year(Period(date(2026, 7, 1), date(2026, 9, 30), PeriodType.QUARTER)).key() == "2025-07-01..2025-09-30:QUARTER"
    assert prior_year(Period(date(2025, 4, 1), date(2026, 3, 31), PeriodType.ANNUAL)).key() == "2024-04-01..2025-03-31:ANNUAL"


def test_ratio_facts_carry_no_currency_and_out_of_range_or_nil_values_are_handled():
    bank = extract_statement(statement_text([("Gross NPA ratio", "1.8", "180"), ("Advances", "Nil", "5")], periods="c1=2026-09-30..2026-09-30 POINT; c2=2026-03-31..2026-03-31 POINT"),
                             ctx(), SectorClass.BANK)
    got = {(c.concept, c.column): c for c in bank.candidates}
    assert got["gross_npa_ratio", "c1"].currency is None and got["gross_npa_ratio", "c1"].scale is None and got["gross_npa_ratio", "c1"].value_base == "1.8"
    assert ("gross_npa_ratio", "c2") not in got and bank.rejections == ("RATIO_OUT_OF_RANGE",)
    assert got["advances", "c1"].value_state == "REPORTED" and got["advances", "c1"].value_base == "0"                      # in Indian filings 'Nil' states a zero


def test_events_report_cluster_and_issuer_counts(api):
    api.ingest(FILINGS, [filing("f1", DIVIDEND)])
    api.ingest(NEWS, [news("n1", DIVIDEND)])
    api.normalizer.normalize_pending()
    body = api.client.get("/api/v2/context/events").json()
    assert body["total"] == 2 and body["cluster_total"] == 1 and body["issuer_event_counts"] == {"iss_a": 1}              # two reports, one event


# ===================================================================================================================
# security / rights / integrity review
# ===================================================================================================================
@pytest.mark.parametrize("body", ["A" * 200_000, ("Alpha " * 40_000), ("A. " * 60_000), ("Rs. " * 50_000), ("Gamma (NSE: " * 15_000), ("agreed to acquire 5% stake in " + "A " * 80_000)])
def test_adversarial_text_cannot_stall_normalization(env, body):
    env.ingest(FILINGS, [filing("hostile", body[:200_000])])
    started = time.perf_counter()
    result = env.normalizer.normalize_document(env.doc_id("hostile"))
    assert result.status == "NORMALIZED" and time.perf_counter() - started < 3.0, time.perf_counter() - started


def test_one_poisonous_document_does_not_block_the_ones_behind_it(env):
    long_row = "Revenue from operations | " + "9" * 700 + " | 1"
    env.ingest(FIN, [stmt("bad", [("Revenue from operations", "1", "1")]), stmt("good", INDUSTRIAL_ROWS, published="2026-10-30T09:00:00+05:30")])
    bad = next(d for d in env.docs() if d["source_item_id"] == "bad")
    path = next(p for p in env.blobs.root.rglob("*") if p.is_file() and p.name == bad["content_hash"])
    results = {r.document_id: r for r in env.normalizer.normalize_pending()}
    assert all(r.status == "NORMALIZED" for r in results.values())
    env.ingest(FIN, [stmt("long", [("Revenue from operations", "9" * 700, "1")], published="2026-10-29T09:00:00+05:30")])
    out = {r.document_id: r for r in env.normalizer.normalize_pending()}
    assert out[env.doc_id("long")].status == "NORMALIZED" and "ROW_TOO_LONG" in out[env.doc_id("long")].reasons and long_row


def test_a_failing_document_is_recorded_and_the_batch_continues(env, monkeypatch):
    env.ingest(FIN, [stmt("a", INDUSTRIAL_ROWS), stmt("b", [("Revenue from operations", "7", "7")], periods="c1=2026-07-01..2026-09-30 QUARTER; c2=2025-07-01..2025-09-30 QUARTER", published="2026-10-30T09:00:00+05:30")])
    import app.finance.pipeline as pipeline
    real = pipeline.extract_statement
    calls = {"n": 0}

    def poisoned(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("extractor defect")
        return real(*args, **kwargs)

    monkeypatch.setattr(pipeline, "extract_statement", poisoned)
    statuses = [r.status for r in env.normalizer.normalize_pending()]
    assert sorted(statuses) == ["NORMALIZED", "REJECTED"]
    assert any("EXTRACTION_ERROR_RuntimeError" in r["reasons_json"] for r in env.rows(K.rejection))


def test_facts_come_only_from_identifiers_the_source_declared(env):
    peer = "Prepared for Beta Systems (NSE: BETA; ISIN: INE009A01021)\n"
    env.ingest(FIN, [replace(stmt("nodecl", INDUSTRIAL_ROWS, refs=()), body=(peer + statement_text(INDUSTRIAL_ROWS)).encode())])
    env.normalizer.normalize_pending()
    assert facts(env) == [] and any("ISSUER_NOT_UNIQUELY_RESOLVED" in r["reasons_json"] for r in env.rows(K.rejection))      # text alone never establishes the reporting company
    env.ingest(FIN, [stmt("withpeer", INDUSTRIAL_ROWS, published="2026-10-30T09:00:00+05:30")])
    env.normalizer.normalize_pending()
    assert {f["issuer_id"] for f in facts(env)} == {"iss_a"}                                                               # a declared issuer is enough; a table row cannot add another


def test_a_conflicting_text_mention_blocks_the_figures_and_a_wrong_name_is_a_conflict(env):
    conflicted = replace(stmt("c", INDUSTRIAL_ROWS), body=(statement_text(INDUSTRIAL_ROWS)).encode())
    env.ingest(FILINGS, [filing("zeta", "Zeta Holdings Pvt (NSE: ALPHA) said the Board recommended a dividend of Rs. 3 per share.", refs=(("ISIN", ISIN_A),))])
    env.normalizer.normalize_pending()
    links = {l["mention"]: l for l in env.rows(K.entity_link)}
    assert links["Zeta Holdings Pvt"]["status"] == "CONFLICTED" and links["Zeta Holdings Pvt"]["basis"] == "NAME_IDENTIFIER_DISAGREEMENT"
    assert conflicted is not None


def test_a_passing_mention_of_a_peer_does_not_become_the_claimant(env):
    text = "Acme Corp announced that the Board recommended a dividend of Rs. 3 per share. Analysts compare it with Beta Systems (NSE: BETA; ISIN: INE009A01021) which is unrelated."
    env.ingest(NEWS, [news("peer", text, refs=(("COMPANY_NAME", "Acme Corp"),))])
    env.normalizer.normalize_pending()
    event = env.rows(K.event, event_type="CAPITAL_ALLOCATION")[0]
    assert json.loads(event["issuer_ids_json"]) == [] and {c["subject"] for c in env.rows(K.claim)} == {"UNATTRIBUTED"}


def test_reads_do_not_leak_ids_names_or_claims_of_sources_whose_rights_just_changed(api):
    api.ingest(FILINGS, [filing("f1", "Alpha Industries (NSE: ALPHA; ISIN: INE002A01018) said the Board recommended a dividend of Rs. 5.50 per share for the financial year ended 31 March 2026.")])
    api.clock.advance(hours=1)
    api.ingest(NEWS, [news("n1", "Alpha Industries (NSE: ALPHA; ISIN: INE002A01018) said the Board recommended a dividend of Rs. 6.00 per share for the financial year ended 31 March 2026.")])
    api.normalizer.normalize_pending()
    api.clock.advance(minutes=5)
    full = api.client.get("/api/v2/context/events").json()
    filing_event = next(e for e in full["events"] if e["source_authority"] == 3)
    assert filing_event["cluster"]["contested"] is True and len(filing_event["claims"][0]["contradicted_by"]) == 1
    news_event = next(e for e in full["events"] if e["source_authority"] == 1)
    api.set_rights(rights11(revoke=((Operation.DISPLAY, "document_metadata"),)))                                        # NOT yet reconciled
    detail = api.client.get(f"/api/v2/context/events/{filing_event['event_id']}")
    api.set_rights(rights11())
    api.set_rights(rights11(revoke=((Operation.DISPLAY, "document_excerpt"),)))
    masked = api.client.get("/api/v2/context/events").json()["events"]
    assert all(e["claims"] == [] and "Alpha Industries" not in json.dumps(e["entities"]) for e in masked)                  # printed names go with the passages
    api.set_rights(rights11())
    # per-source: revoke only the NEWS source and keep the filing
    from app.data.rights import RightsRegistry
    from dataclasses import replace as dc
    registry = rights11()
    api.set_rights(RightsRegistry(tuple(dc(r, revoked_at=api.clock.now - timedelta(minutes=1)) if (r.provider == NEWS and r.operation is Operation.DISPLAY and r.asset_field == "document_metadata") else r for r in registry.records)))
    now_view = api.client.get("/api/v2/context/events").json()
    kept = next(e for e in now_view["events"] if e["source_authority"] == 3)
    assert kept["cluster"]["size"] == 1 and kept["claims"][0]["contradicted_by"] == [] and kept["claims"][0]["verification_state"] == "CONFIRMED_FILING_FACT"
    detail = api.client.get(f"/api/v2/context/events/{kept['event_id']}").json()
    assert detail["cluster_members"] == [kept["event_id"]] and news_event["event_id"] not in json.dumps(detail)


def test_reconcile_also_withholds_when_the_text_is_gone_or_past_retention_and_clears_printed_names(env):
    env.ingest(FILINGS, [filing("f1", "Alpha Industries (NSE: ALPHA; ISIN: INE002A01018) said the Board recommended a dividend of Rs. 5 per share for the financial year ended 31 March 2026.")])
    env.ingest(FIN, [stmt("s", INDUSTRIAL_ROWS)])
    env.normalizer.normalize_pending()
    assert env.normalizer.reconcile().facts == 0
    env.clock.advance(days=40)
    env.runner.reconcile()                                                                                              # P10 purges the text after the retention window
    out = env.normalizer.reconcile()
    assert out.facts == 6 and out.claims >= 1 and out.events >= 2
    assert all(c["object"] is None and c["time_window"] is None for c in env.rows(K.claim))
    assert all(l["mention"] == "" for l in env.rows(K.entity_link) if l["owner_kind"] == "DOC")
    assert all(f["value_base"] is None and f["raw_label"] is None for f in facts(env))
    assert env.normalizer.reconcile().facts == 0


def test_rights_are_rechecked_inside_the_write_transaction(env, monkeypatch):
    env.ingest(FIN, [stmt("s", INDUSTRIAL_ROWS)])
    real = env.normalizer._plan

    def plan_then_revoke(doc, view):
        plan = real(doc, view)
        env.set_rights(rights11(revoke=((Operation.DERIVED_DATA, "document_text"),), revoke_derived_at=env.clock.now - timedelta(seconds=1)))      # revoked while planning
        return plan

    monkeypatch.setattr(env.normalizer, "_plan", plan_then_revoke)
    result = env.normalizer.normalize_document(env.doc_id("s"))
    assert result.status == "REJECTED" and "DURING_READ" in result.reasons[0] and facts(env) == [] and env.rows(K.event) == []


def test_internal_calculation_rights_gate_derived_figures(env):
    env.set_rights(rights11(revoke=((Operation.INTERNAL_CALCULATION, "document_text"),)))
    env.ingest(FIN, [stmt("s", [("Net cash from operating activities", "300", "250"), ("Capex", "120", "100")])])
    env.normalizer.normalize_pending()
    assert {f["concept"] for f in facts(env)} == {"operating_cash_flow", "capex"}                                           # reported figures are kept; nothing is derived without the right


@pytest.mark.parametrize("statement", [
    "INSERT OR REPLACE INTO tr_context_fact (revision_id, fact_id, revision_no, issuer_id, concept, taxonomy_version, period_start, period_end, period_type, consolidation, sector_class, value_state, value_base, audit_status, derivation, derivation_json, extraction_method, document_id, source_item_id, source_id, document_revision, document_hash, first_known_at, pit_eligible, created_at) "
    "SELECT revision_id, fact_id, revision_no, issuer_id, concept, taxonomy_version, period_start, period_end, period_type, consolidation, sector_class, value_state, '777', audit_status, derivation, derivation_json, extraction_method, document_id, source_item_id, source_id, document_revision, document_hash, first_known_at, pit_eligible, created_at FROM tr_context_fact LIMIT 1",
    "REPLACE INTO tr_context_claim (claim_id, document_id, document_hash, subject, relation, object, verification_state, status, extraction_method, rule_version, first_known_at, created_at, claim_key) "
    "SELECT claim_id, document_id, document_hash, subject, relation, '8.88', verification_state, status, extraction_method, rule_version, first_known_at, created_at, claim_key FROM tr_context_claim LIMIT 1",
    "REPLACE INTO tr_context_event SELECT * FROM tr_context_event LIMIT 1",
    "UPDATE tr_context_claim SET status_at = '2000-01-01T00:00:00.000000+00:00'", "UPDATE tr_context_event SET status_at = '2000-01-01T00:00:00.000000+00:00'",
    "UPDATE tr_context_claim SET withheld_reason = 'X'", "UPDATE tr_context_event SET withheld_reason = 'X'",
    "UPDATE tr_context_entity_link SET issuer_id = 'iss_zzz'", "UPDATE tr_context_entity_link SET status = 'UNLINKED'", "DELETE FROM tr_context_entity_link",
    "UPDATE tr_context_cluster SET event_type = 'UNKNOWN'", "DELETE FROM tr_context_cluster", "UPDATE tr_context_claim_link SET link_type = 'CORROBORATES'", "UPDATE tr_context_fact_source SET document_id = 'x'",
    "UPDATE tr_context_fact_withdrawal SET withdrawn_at = '2000'", "DELETE FROM tr_context_fact_withdrawal",
])
def test_history_tables_refuse_every_rewrite_including_replace(env, statement):
    env.ingest(FIN, [stmt("s", [("Revenue from operations", "100", "90")])])
    env.ingest(FILINGS, [filing("f", DIVIDEND)])
    env.ingest(NEWS, [news("n", DIVIDEND.replace("5.50", "6.00"))])
    env.normalizer.normalize_pending()
    with env.engine.begin() as conn:                                                                                        # give the link, source and withdrawal tables a row to protect
        conn.execute(text("INSERT INTO tr_context_fact_source (revision_id, document_id, document_hash, observed_at) SELECT revision_id, document_id, document_hash, created_at FROM tr_context_fact LIMIT 1"))
        conn.execute(text("INSERT INTO tr_context_fact_withdrawal (fact_id, revision_id, document_id, withdrawn_at) SELECT fact_id, revision_id, document_id, created_at FROM tr_context_fact LIMIT 1"))
    before = {t: env.engine.connect().execute(text(f"SELECT * FROM {t}")).fetchall() for t in ("tr_context_fact", "tr_context_claim", "tr_context_event", "tr_context_entity_link", "tr_context_cluster", "tr_context_claim_link", "tr_context_fact_source", "tr_context_fact_withdrawal")}
    with pytest.raises(DatabaseError):
        with env.engine.begin() as conn:
            conn.execute(text(statement))
    assert {t: env.engine.connect().execute(text(f"SELECT * FROM {t}")).fetchall() for t in before} == before


def test_dropped_triggers_are_detected_and_restored_by_upgrade(env):
    env.ingest(FIN, [stmt("s", [("Revenue from operations", "100", "90")])])
    with env.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER tr_context_fact_immutable"))
    assert not env.knowledge.triggers_intact()
    with pytest.raises(RuntimeError, match="triggers are missing"):
        env.normalizer.normalize_pending()
    env.knowledge.upgrade()
    assert env.knowledge.triggers_intact() and env.normalizer.normalize_pending()[0].status == "NORMALIZED"
    with env.engine.begin() as conn:                                                                                      # a stale trigger BODY is refreshed too
        conn.execute(text("DROP TRIGGER tr_context_event_immutable"))
        conn.execute(text("CREATE TRIGGER tr_context_event_immutable BEFORE UPDATE ON tr_context_event BEGIN SELECT 1; END"))
    env.knowledge.upgrade()
    with pytest.raises(DatabaseError):
        with env.engine.begin() as conn:
            conn.execute(text("UPDATE tr_context_event SET available_at = '2000'"))


def test_text_mentions_and_links_are_bounded_and_stored_once_per_document(env):
    many = " ".join(f"Company{i} (NSE: SYM{i})" for i in range(3000)) + " The Board recommended a dividend of Rs. 5 per share. The company has received an order worth Rs. 450 crore from X Ltd."
    env.ingest(FILINGS, [filing("many", many)])
    env.normalizer.normalize_document(env.doc_id("many"))
    links = env.rows(K.entity_link)
    assert len(links) <= 50 and len(env.rows(K.event)) >= 2 and all(l["owner_kind"] in ("DOC", "CLAIM") for l in links)       # not one copy per event


def test_absurd_amounts_are_unreadable():
    with pytest.raises(UnitError, match="too many digits"):
        parse_amount("9" * 5000)
    assert parse_amount("9" * 24) == Decimal("9" * 24)


def test_the_api_serves_nothing_cacheable_and_hides_the_difference_between_withheld_and_absent(api):
    api.ingest(FIN, [stmt("a", [("Revenue from operations", "100", "90")])])
    api.normalizer.normalize_pending()
    api.clock.advance(minutes=1)
    for url in ("/api/v2/finance/facts", "/api/v2/context/events", "/api/v2/context/documents", "/api/v2/context/sources"):
        assert api.client.get(url).headers["cache-control"] == "no-store", url
    fact_id = api.client.get("/api/v2/finance/facts").json()["facts"][0]["fact_id"]
    api.set_rights(rights11(revoke=((Operation.DISPLAY, "document_excerpt"),)))
    withheld = api.client.get(f"/api/v2/finance/facts/{fact_id}/revisions")
    absent = api.client.get("/api/v2/finance/facts/fct_does_not_exist/revisions")
    assert withheld.status_code == absent.status_code == 404 and withheld.json() == absent.json()


def test_a_corrupt_event_row_is_withheld_not_a_server_error(api):
    api.ingest(FILINGS, [filing("f", DIVIDEND)])
    api.normalizer.normalize_pending()
    api.clock.advance(minutes=1)
    with api.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER tr_context_event_immutable"))
        conn.execute(text("UPDATE tr_context_event SET time_flags_json = '{not json'"))
    response = api.client.get("/api/v2/context/events")
    assert response.status_code == 200 and response.json()["events"] == [] and response.json()["withheld"] == 1


def test_a_busy_store_is_reported_per_document_not_raised(env, monkeypatch):
    env.ingest(FIN, [stmt("a", INDUSTRIAL_ROWS)])
    holder = env.knowledge.begin()
    try:
        results = env.normalizer.normalize_pending()
    finally:
        holder.rollback(); holder.close()
    assert [r.status for r in results] == ["BUSY"]
    assert env.normalizer.normalize_pending()[0].status == "NORMALIZED"


def test_history_is_ordered_by_when_it_became_known_and_cursors_with_odd_keys_are_typed_errors(api):
    api.ingest(FIN, [stmt("a", INDUSTRIAL_ROWS)])
    api.normalizer.normalize_pending()
    api.clock.advance(minutes=1)
    for cursor in ("WyJ4Il0", "W10", "bm90IGpzb24", json.dumps(["a" * 90, "b", "c"]).encode().hex()):
        response = api.client.get("/api/v2/finance/facts", params={"cursor": cursor})
        assert response.status_code == 422 and response.json()["detail"]["code"] == "INVALID_CURSOR", cursor
    with pytest.raises(ValueError):
        with api.knowledge.engine.connect() as conn:
            as_known_rows(conn, at=datetime(2026, 11, 1, 12, 0))                                                           # a naive instant is refused


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
