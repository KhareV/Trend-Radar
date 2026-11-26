"""P11 financial facts: taxonomy, exact units and periods, deterministic statement extraction, revisions and point-in-time reconstruction.

Expected numbers are worked out by hand in the comments, independently of the code under test."""
from __future__ import annotations

import json
import socket
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.context import knowledge as K
from app.context.documents import PeriodType as DocPeriodType, Scope, StatementContext, UnitScale
from app.finance import ratios
from app.finance.evidence import SpanError, digest, make_span, validate_span
from app.finance.facts import fact_id
from app.finance.periods import Period, PeriodError, PeriodType
from app.finance.restatements import as_known_rows, history
from app.finance.statements import CELL_LEVEL, extract_statement
from app.finance.taxonomy import CONCEPTS, SectorClass, map_label, normalise_label
from app.finance.units import Scale, UnitError, canonical, parse_amount, to_base
from app.context.store import iso
from tests.p10_fixture import NOW, UTC
from app.data.rights import Operation
from tests.p11_fixture import INDUSTRIAL_ROWS, make_env11, rights11, stmt, statement_text

FIN = "synthetic_financial_reports"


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


# ===================================================================================================================
# taxonomy, units, periods and ratios (independent hand calculations)
# ===================================================================================================================
def test_label_mapping_is_per_sector_and_never_crosses_banks_and_industrials():
    assert map_label("Revenue from operations", SectorClass.INDUSTRIAL) == "revenue"
    assert map_label("  TOTAL revenue FROM operations (net) ", SectorClass.INDUSTRIAL) == "revenue"            # case, spacing and parenthetical notes are not meaning
    assert map_label("Revenue from operations", SectorClass.BANK) is None                                       # a bank has no industrial revenue concept
    assert map_label("EBITDA", SectorClass.BANK) is None
    assert map_label("Advances", SectorClass.BANK) == "advances" and map_label("Advances", SectorClass.INDUSTRIAL) is None
    assert map_label("Net interest income", SectorClass.BANK) == "net_interest_income"
    assert map_label("Net profit attributable to owners", SectorClass.BANK) == "net_profit_attributable" == map_label("Net profit attributable to owners", SectorClass.INDUSTRIAL)
    assert map_label("Revenue from operations", SectorClass.UNKNOWN) is None                                    # an unclassified issuer maps nothing
    assert map_label("Other income", SectorClass.INDUSTRIAL) is None
    assert normalise_label("Net Sales (₹ cr)") == "net sales"
    assert not CONCEPTS["ebitda"].applicable(SectorClass.BANK) and CONCEPTS["net_profit_attributable"].applicable(SectorClass.BANK)


@pytest.mark.parametrize("token,expected", [("1,250.50", "1250.50"), ("(12.5)", "-12.5"), ("-3", "-3"), ("0", "0"), ("0.00", "0.00"), ("12,34,567.89", "1234567.89"), ("100", "100")])
def test_amounts_parse_exactly(token, expected):
    assert parse_amount(token) == Decimal(expected)


@pytest.mark.parametrize("token", ["", "abc", "1,2,3", "12..5", "1e5", "--5", "5%", "₹5", "NaN", "Infinity", "(5", "1 000"])
def test_unreadable_amounts_are_errors_not_guesses(token):
    with pytest.raises(UnitError):
        parse_amount(token)


def test_crores_and_rupees_scale_exactly():
    # 1,250.50 crore = 1250.50 x 10,000,000 = 12,505,000,000 rupees; 88.25 lakh = 88.25 x 100,000 = 8,825,000
    assert canonical(to_base(Decimal("1250.50"), Scale.CRORES)) == "12505000000"
    assert canonical(to_base(Decimal("12505000000"), Scale.UNITS)) == "12505000000"
    assert canonical(to_base(Decimal("88.25"), Scale.LAKHS)) == "8825000"
    assert canonical(to_base(Decimal("3.2"), Scale.MILLIONS)) == "3200000" and canonical(to_base(Decimal("0.1"), Scale.THOUSANDS)) == "100"
    assert canonical(Decimal("-0")) == "0" and canonical(Decimal("1250.50")) == "1250.5"                          # one canonical text per value
    assert Decimal("0.1") * 3 == Decimal("0.3")                                                                   # Decimal arithmetic, no binary float error


def test_period_boundaries_and_fiscal_year_ends():
    quarter = Period(date(2026, 7, 1), date(2026, 9, 30), PeriodType.QUARTER)
    assert quarter.fiscal_year_end_month is None                                                                  # a quarter says nothing about the fiscal year end
    assert Period(date(2025, 4, 1), date(2026, 3, 31), PeriodType.ANNUAL).fiscal_year_end_month == 3              # April-March
    assert Period(date(2026, 1, 1), date(2026, 12, 31), PeriodType.ANNUAL).fiscal_year_end_month == 12            # calendar year
    assert Period(date(2025, 10, 1), date(2026, 9, 30), PeriodType.ANNUAL).fiscal_year_end_month == 9             # October-September
    assert Period(date(2026, 3, 31), date(2026, 3, 31), PeriodType.POINT).key().endswith(":POINT")
    for start, end, kind in ((date(2026, 7, 1), date(2026, 9, 29), PeriodType.QUARTER), (date(2026, 7, 2), date(2026, 9, 30), PeriodType.QUARTER), (date(2026, 7, 1), date(2026, 10, 31), PeriodType.QUARTER),
                             (date(2026, 9, 30), date(2026, 7, 1), PeriodType.QUARTER), (date(2026, 3, 30), date(2026, 3, 31), PeriodType.POINT), (date(2026, 4, 1), date(2027, 2, 28), PeriodType.ANNUAL)):
        with pytest.raises(PeriodError):
            Period(start, end, kind)
    assert Period(date(2026, 2, 1), date(2026, 4, 30), PeriodType.QUARTER).end == date(2026, 4, 30)               # month ends are exact, including February


def test_derived_metrics_match_hand_calculations_and_are_unavailable_when_not_meaningful():
    d = Decimal
    assert ratios.debt_to_equity(d(500), d(250), SectorClass.INDUSTRIAL).value == d(2)                           # 500 / 250
    assert ratios.debt_to_equity(d(500), d(0), SectorClass.INDUSTRIAL).reason == "ZERO_DENOMINATOR"
    assert ratios.debt_to_equity(d(500), d(-100), SectorClass.INDUSTRIAL).reason == "NEGATIVE_DENOMINATOR_NOT_MEANINGFUL"
    assert ratios.debt_to_equity(d(500), None, SectorClass.INDUSTRIAL).reason == "MISSING_INPUT"
    assert ratios.debt_to_equity(d(500), d(250), SectorClass.BANK).reason == "CONCEPT_NOT_APPLICABLE_TO_SECTOR"    # banks never get an industrial leverage ratio
    assert ratios.roe(d(-50), d(500), SectorClass.INDUSTRIAL, annual=True).value == d("-0.1")                      # a loss over positive equity is a real negative return
    assert ratios.roe(d(50), d(500), SectorClass.INDUSTRIAL, annual=False).reason == "NOT_AN_ANNUAL_PERIOD"
    assert ratios.roe(d(50), d(0), SectorClass.BANK, annual=True).reason == "ZERO_DENOMINATOR"
    # capital employed = 1000 - 300 = 700; ROCE = 200 / 700
    assert ratios.roce(d(200), d(1000), d(300), SectorClass.INDUSTRIAL, annual=True).value == d(200) / d(700)
    assert ratios.roce(d(200), d(300), d(300), SectorClass.INDUSTRIAL, annual=True).reason == "ZERO_DENOMINATOR"
    assert ratios.roce(d(200), None, d(300), SectorClass.INDUSTRIAL, annual=True).reason == "MISSING_INPUT"
    assert ratios.free_cash_flow(d(300), d(120), SectorClass.INDUSTRIAL).value == d(180)
    assert ratios.free_cash_flow(d(300), None, SectorClass.INDUSTRIAL).reason == "MISSING_INPUT"
    assert ratios.free_cash_flow(d(300), d(120), SectorClass.BANK).reason == "CONCEPT_NOT_APPLICABLE_TO_SECTOR"
    assert ratios.valuation_ratio(d(1000), d(-5)).reason == "NEGATIVE_DENOMINATOR_NOT_MEANINGFUL"                  # price over a loss: not a P/E
    assert ratios.valuation_ratio(d(1000), d(0)).reason == "ZERO_DENOMINATOR"
    assert ratios.valuation_ratio(d(1000), d(40)).value == d(25)
    with pytest.raises(ValueError):
        ratios.Measure(d(1), "both")
    with pytest.raises(ValueError):
        ratios.Measure(None, None)


def test_the_balance_identity_is_checked_only_when_every_component_is_reported():
    d = Decimal
    assert ratios.balance_identity(d(1000), d(600), d(400)) == "HOLDS"
    assert ratios.balance_identity(d("1000.3"), d(600), d(400)) == "HOLDS"                                       # within the 0.5 rounding tolerance
    assert ratios.balance_identity(d(1000), d(600), d(300)) == "VIOLATED"
    assert ratios.balance_identity(d(1000), None, d(400)) == "UNSUPPORTED"                                         # an unverifiable identity is not 'OK'
    assert ratios.balance_identity(None, None, None) == "UNSUPPORTED"


# ===================================================================================================================
# evidence spans
# ===================================================================================================================
def test_spans_are_exact_and_cannot_point_at_text_that_is_not_there():
    view = "Revenue from operations | 1,250.50 | 1,100.00\nEBITDA | - | 210.00\n"
    span = make_span(view, 0, 41)
    assert validate_span(view, span, must_contain=["1,250.50"]) == view[0:41]
    with pytest.raises(SpanError, match="VALUE_NOT_IN_SPAN"):
        validate_span(view, span, must_contain=["9,999"])
    with pytest.raises(SpanError, match="VIEW_CHANGED"):
        validate_span(view + "tampered", span)                                                                    # a changed document cannot keep old evidence
    with pytest.raises(SpanError, match="SPAN_OUT_OF_RANGE"):
        validate_span(view[:20], span)
    forged = replace(span, span_digest=digest("something else entirely"))
    with pytest.raises(SpanError, match="SPAN_DIGEST_MISMATCH"):
        validate_span(view, forged)
    for start, end in ((-1, 5), (5, 5), (5, 4), (0, len(view) + 1)):
        with pytest.raises(SpanError):
            make_span(view, start, end)
    with pytest.raises(SpanError):
        make_span(view * 20, 0, 601)                                                                              # a span is a passage, not a document


# ===================================================================================================================
# deterministic statement extraction
# ===================================================================================================================
def ctx(**over):
    base = dict(fiscal_year=2026, period_type=DocPeriodType.QUARTERLY, period_end=date(2026, 9, 30), scope=Scope.CONSOLIDATED, filing_type="Results", currency="INR", unit_scale=UnitScale.CRORES)
    base.update(over)
    return StatementContext(**base)


def extract(rows, sector=SectorClass.INDUSTRIAL, context=None, **header):
    return extract_statement(statement_text(rows, **header), context or ctx(), sector)


def by_key(result):
    return {(c.concept, c.column): c for c in result.candidates}


def test_golden_statement_extraction_with_independent_expected_values():
    result = extract([("Revenue from operations", "1,250.50", "1,100.00"), ("EBITDA", "210.00", "190.00"), ("Net profit attributable to owners", "(12.25)", "75.00"),
                      ("Net cash from operating activities", "300", "250"), ("Capex", "120", "100")],
                     periods="c1=2026-07-01..2026-09-30 QUARTER; c2=2025-07-01..2025-09-30 QUARTER")
    assert result.rejections == () and result.unmapped_labels == ()
    got = by_key(result)
    # base rupees = reported crore x 10,000,000
    assert (got["revenue", "c1"].value_reported, got["revenue", "c1"].value_base) == ("1250.5", "12505000000")
    assert got["revenue", "c2"].value_base == "11000000000"
    assert got["net_profit_attributable", "c1"].value_base == "-122500000" and got["net_profit_attributable", "c1"].value_state == "REPORTED"      # (12.25) crore = -12.25 x 10^7
    assert got["free_cash_flow", "c1"].value_base == "1800000000" and got["free_cash_flow", "c1"].derivation == "DERIVED" and got["free_cash_flow", "c1"].value_state == "DERIVED"
    assert got["free_cash_flow", "c2"].value_base == "1500000000" and dict(got["free_cash_flow", "c1"].derivation_inputs) == {"operating_cash_flow": "3000000000", "capex": "1200000000"}
    assert all(c.currency == "INR" and c.scale is Scale.CRORES and c.consolidation == "CONSOLIDATED" for c in result.candidates)
    assert {c.audit_status for c in result.candidates if c.column == "c1"} == {"UNAUDITED"} and {c.audit_status for c in result.candidates if c.column == "c2"} == {"NOT_STATED"}   # a comparative inherits no audit claim
    assert got["revenue", "c1"].period.key() == "2026-07-01..2026-09-30:QUARTER" and got["revenue", "c2"].period.key() == "2025-07-01..2025-09-30:QUARTER"


def test_every_candidate_span_is_in_the_document_and_contains_its_value():
    rows = [("Revenue from operations", "1,250.50", "1,100.00"), ("EBITDA", "-", "210.00")]
    text = statement_text(rows)
    for candidate in extract_statement(text, ctx(), SectorClass.INDUSTRIAL).candidates:
        passage = validate_span(text, candidate.span)
        assert candidate.raw_label in passage
        if candidate.derivation == "REPORTED" and candidate.value_state == "REPORTED":
            assert candidate.value_reported.replace(".", "") .lstrip("-") in passage.replace(",", "").replace(".", "") or candidate.value_reported in passage.replace(",", "")


def test_zero_missing_and_not_applicable_are_three_different_states():
    result = extract([("EBITDA", "0", "-"), ("EBIT", "n.a.", "0.00"), ("Depreciation and amortisation", "", "5")])
    got = by_key(result)
    assert (got["ebitda", "c1"].value_state, got["ebitda", "c1"].value_base) == ("REPORTED", "0")                  # a stated zero is a value
    assert (got["ebitda", "c2"].value_state, got["ebitda", "c2"].value_base) == ("NOT_REPORTED", None)            # a dash is NOT zero
    assert (got["ebit", "c1"].value_state, got["ebit", "c1"].value_base) == ("NOT_APPLICABLE", None)
    assert got["ebit", "c2"].value_state == "REPORTED" and got["ebit", "c2"].value_base == "0"
    assert got["depreciation_amortisation", "c1"].value_state == "NOT_REPORTED"                                   # blank is missing too


def test_nothing_is_invented_for_labels_or_concepts_the_document_does_not_state():
    result = extract([("Revenue from operations", "100", "90")])
    assert {c.concept for c in result.candidates} == {"revenue"}                                                 # no EBITDA, margin, FCF or ratio appears
    result = extract([("Net cash from operating activities", "300", "250")])
    assert "free_cash_flow" not in {c.concept for c in result.candidates}                                         # one input missing: no derived figure
    result = extract([("Net cash from operating activities", "-", "250"), ("Capex", "120", "100")])
    assert {c.column for c in result.candidates if c.concept == "free_cash_flow"} == {"c2"}                       # c1 has a not-reported operand and cannot be subtracted; c2 has both
    result = extract([("Net cash from operating activities", "300", "250"), ("Capex", "120", "100"), ("Free cash flow", "999", "888")])
    fcf = [c for c in result.candidates if c.concept == "free_cash_flow"]
    assert [c.derivation for c in fcf] == ["DERIVED", "DERIVED"] and [c.value_reported for c in fcf] == ["180", "150"]      # computed from the two reported inputs; the text's own 999/888 'free cash flow' row is ignored
    assert "Free cash flow" in result.unmapped_labels


def test_bank_and_industrial_concepts_are_not_mixed():
    bank = extract([("Net interest income", "900", "800"), ("Advances", "50,000", "45,000"), ("EBITDA", "500", "400"), ("Revenue from operations", "10", "9"),
                    ("Net profit attributable to owners", "300", "250")], sector=SectorClass.BANK, periods="c1=2026-07-01..2026-09-30 QUARTER; c2=2025-07-01..2025-09-30 QUARTER")
    kinds = {c.concept for c in bank.candidates}
    assert "net_interest_income" in kinds and "net_profit_attributable" in kinds and "ebitda" not in kinds and "revenue" not in kinds
    assert set(bank.unmapped_labels) == {"EBITDA", "Revenue from operations"}                                    # reported as unmapped, never forced into a bank concept
    assert "free_cash_flow" not in kinds


@pytest.mark.parametrize("override,header,reason", [
    (dict(scope=Scope.STANDALONE), {}, "SCOPE_CONFLICT"),                         # standalone declared, consolidated in the text
    (dict(), dict(basis="STANDALONE"), "SCOPE_CONFLICT"),
    (dict(currency="USD"), {}, "CURRENCY_CONFLICT"),
    (dict(unit_scale=UnitScale.LAKHS), {}, "UNIT_CONFLICT"),                      # declared lakhs, text says crores: rupees-vs-crores confusion is refused
    (dict(period_end=date(2026, 12, 31)), {}, "PERIOD_CONFLICT"),
])
def test_declared_context_and_text_must_agree_and_a_conflict_yields_no_facts(override, header, reason):
    result = extract(INDUSTRIAL_ROWS, context=ctx(**override), **header)
    assert result.candidates == () and reason in result.rejections


@pytest.mark.parametrize("header,reason", [
    ({"periods": "c1=2026-07-01..2026-10-30 QUARTER"}, "PERIOD_INVALID"), ({"periods": "garbage"}, "PERIODS_MALFORMED"), ({"audit": "MAYBE"}, "HEADER_INVALID"),
    ({"currency": "rupees"}, "HEADER_INVALID"), ({"basis": "GROUP"}, "HEADER_INVALID"),
])
def test_malformed_headers_produce_a_named_rejection(header, reason):
    result = extract(INDUSTRIAL_ROWS[:1] + [], **{"periods": "c1=2026-07-01..2026-09-30 QUARTER", **header})
    assert result.candidates == () and reason in result.rejections


def test_unknown_sector_class_extracts_nothing():
    result = extract(INDUSTRIAL_ROWS, sector=SectorClass.UNKNOWN)
    assert result.candidates == () and result.rejections == ("SECTOR_CLASS_UNKNOWN",)


def test_negative_magnitudes_unreadable_amounts_and_conflicting_duplicates_are_handled_cell_by_cell():
    outflow = extract([("Capex", "(120)", "100")])
    assert by_key(outflow)["capex", "c1"].value_base == "1200000000" and outflow.rejections == ()                   # capex is shown as an outflow in brackets; the fact is the magnitude
    balance = extract([("Borrowings", "(5)", "5")], periods="c1=2026-09-30..2026-09-30 POINT; c2=2026-03-31..2026-03-31 POINT")
    got = by_key(balance)
    assert ("borrowings", "c1") not in got and ("borrowings", "c2") in got and balance.rejections == ("NEGATIVE_MAGNITUDE",)       # a negative borrowing is refused, its readable column survives
    flow = extract([("Revenue from operations", "12x", "90"), ("EBITDA", "210", "190"), ("EBITDA", "211", "190")])
    flows = by_key(flow)
    assert ("revenue", "c1") not in flows and ("revenue", "c2") in flows
    assert ("ebitda", "c1") not in flows and ("ebitda", "c2") in flows                                              # the conflicting duplicate pair is dropped, the agreeing one kept
    assert {"AMOUNT_UNREADABLE", "DUPLICATE_ROW_CONFLICT"} <= set(flow.rejections) <= CELL_LEVEL


def test_rows_with_the_wrong_shape_or_a_balance_in_a_period_column_are_refused():
    result = extract([("Revenue from operations", "100"), ("Total assets", "5,000", "4,800")])
    assert {"ROW_SHAPE_INVALID", "PERIOD_KIND_MISMATCH"} <= set(result.rejections) and result.candidates == ()   # an asset balance needs a balance-sheet date, not a quarter


def test_balance_sheet_facts_use_point_in_time_columns():
    text = statement_text([("Total assets", "5,000", "4,800"), ("Borrowings", "1,000", "900")], periods="c1=2026-09-30..2026-09-30 POINT; c2=2026-03-31..2026-03-31 POINT")
    result = extract_statement(text, ctx(), SectorClass.INDUSTRIAL)
    got = by_key(result)
    assert got["total_assets", "c1"].period.key() == "2026-09-30..2026-09-30:POINT" and got["borrowings", "c2"].value_base == "9000000000"


# ===================================================================================================================
# end to end: P10 document -> normalization -> revisioned facts -> point-in-time reconstruction
# ===================================================================================================================
from app.context.knowledge import fact as FACT, rejection as REJECTION, marker as MARKER, fact_source as FACT_SOURCE  # noqa: E402
from tests.p10_fixture import HOST, ISIN_A, ISIN_B  # noqa: E402
from tests.p11_fixture import stmt as make_stmt  # noqa: E402


def facts_of(env, **where):
    return env.rows(FACT, **where)


def one_fact(env, concept, period_end="2026-09-30", consolidation="CONSOLIDATED", issuer="iss_a"):
    rows = [r for r in facts_of(env, concept=concept, period_end=period_end, consolidation=consolidation, issuer_id=issuer)]
    return sorted(rows, key=lambda r: r["revision_no"])


def normalise_all(env):
    return {r.document_id: r for r in env.normalizer.normalize_pending()}


def test_a_filing_becomes_facts_with_clocks_scope_unit_and_verifiable_evidence(env):
    env.ingest(FIN, [make_stmt("q2fy26", INDUSTRIAL_ROWS)])
    result = env.normalizer.normalize_document(env.doc_id("q2fy26"))
    assert result.status == "NORMALIZED" and result.facts == 6 and result.revisions == 6
    revenue = one_fact(env, "revenue")[0]
    doc = env.docs()[0]
    assert (revenue["value_reported"], revenue["value_base"], revenue["scale"], revenue["currency"], revenue["consolidation"]) == ("1250.5", "12505000000", "CRORES", "INR", "CONSOLIDATED")
    assert (revenue["period_start"], revenue["period_end"], revenue["period_type"], revenue["audit_status"]) == ("2026-07-01", "2026-09-30", "QUARTER", "UNAUDITED")
    assert revenue["first_known_at"] == doc["available_at"] and revenue["filing_published_at"] == doc["published_at"] and revenue["first_known_at"] != revenue["filing_published_at"]
    assert revenue["raw_label"] == "Revenue from operations" and revenue["taxonomy_version"] == "FIN_TAXONOMY_V1" and revenue["label_map_version"] == "LABEL_MAP_V1" and revenue["pit_eligible"] == 1
    # the evidence resolves in the stored document
    from app.finance.evidence import Span, evidence_view
    view = evidence_view(env.blobs.get(doc["content_hash"]), doc["mime"])
    passage = validate_span(view, Span(revenue["span_start"], revenue["span_end"], revenue["span_digest"], revenue["view_digest"]), must_contain=["1,250.50"])
    assert passage.startswith("Revenue from operations")
    # the prior-year column is a fact of ANOTHER period, known now
    prior = one_fact(env, "revenue", period_end="2025-09-30")[0]
    assert prior["value_base"] == "11000000000" and prior["first_known_at"] == revenue["first_known_at"]


def test_renormalizing_is_idempotent_and_a_failure_midway_leaves_nothing(env, monkeypatch):
    env.ingest(FIN, [make_stmt("q2fy26", INDUSTRIAL_ROWS)])
    import app.finance.pipeline as pipeline
    real = pipeline.record_revision
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 4:
            raise RuntimeError("injected failure on the fourth fact")
        return real(*args, **kwargs)

    monkeypatch.setattr(pipeline, "record_revision", flaky)
    with pytest.raises(RuntimeError):
        env.normalizer.normalize_document(env.doc_id("q2fy26"))
    assert facts_of(env) == [] and env.rows(MARKER) == [] and env.rows(K.event) == [] and env.rows(K.claim) == []        # one transaction: all or nothing
    monkeypatch.setattr(pipeline, "record_revision", real)
    first = env.normalizer.normalize_document(env.doc_id("q2fy26"))
    again = env.normalizer.normalize_document(env.doc_id("q2fy26"))
    assert first.status == "NORMALIZED" and again.status == "UNCHANGED" and len(facts_of(env)) == 6


def test_a_restatement_adds_a_vintage_and_as_known_queries_exclude_the_future(env):
    env.ingest(FIN, [make_stmt("q2fy26", [("Revenue from operations", "1,250.50", "1,100.00")])])
    t1 = env.clock.now
    env.normalizer.normalize_document(env.doc_id("q2fy26"))
    env.clock.advance(days=365)
    # a year later the Q2 FY27 filing restates the prior-year comparative from 1,250.50 to 1,240.00
    env.ingest(FIN, [make_stmt("q2fy27", [("Revenue from operations", "1,400.00", "1,240.00")], periods="c1=2027-07-01..2027-09-30 QUARTER; c2=2026-07-01..2026-09-30 QUARTER",
                              period_end="2027-09-30", published="2027-10-31T09:00:00+05:30", fiscal_year=2027)])
    t2 = env.clock.now
    result = env.normalizer.normalize_document(env.doc_id("q2fy27"))
    assert result.revisions == 2 and result.status == "NORMALIZED"                              # the FY27 quarter (new) and the FY26 restatement
    revisions = one_fact(env, "revenue")
    assert [(r["revision_no"], r["value_reported"], r["document_id"] == env.doc_id("q2fy26")) for r in revisions] == [(1, "1250.5", True), (2, "1240", False)]
    assert revisions[1]["supersedes_revision_id"] == revisions[0]["revision_id"] and revisions[0]["supersedes_revision_id"] is None
    assert revisions[0]["period_end"] == revisions[1]["period_end"] == "2026-09-30"             # same period, two vintages
    assert revisions[0]["first_known_at"] < revisions[1]["first_known_at"]
    with env.knowledge.engine.connect() as conn:
        def known(at):
            return [r for r in as_known_rows(conn, at=at, issuer_id="iss_a", concept="revenue", period_end="2026-09-30")]
        assert [r["value_reported"] for r in known(t1 + timedelta(hours=1))] == ["1250.5"]       # before the restatement was known: the original figure
        assert [r["value_reported"] for r in known(t2 + timedelta(hours=1))] == ["1240"]         # after: the restated one
        assert known(t1 - timedelta(days=1)) == []                                               # before anything was known there is nothing
        assert [r["revision_no"] for r in history(conn, revisions[0]["fact_id"])] == [1, 2]      # nothing was overwritten
    original = revisions[0]
    assert original["value_reported"] == "1250.5" and original["value_base"] == "12505000000"    # revision 1 is byte-for-byte what was first stated


def test_a_repeated_figure_corroborates_but_does_not_create_a_revision_and_crores_equal_rupees(env):
    env.ingest(FIN, [make_stmt("a", [("Revenue from operations", "1,250.50", "1,100.00")])])
    env.normalizer.normalize_document(env.doc_id("a"))
    env.clock.advance(days=30)
    # the same quarter's figure restated in plain rupees: 12,505,000,000 = 1,250.50 crore exactly
    env.ingest(FIN, [make_stmt("b", [("Revenue from operations", "12,505,000,000", "-")], unit="UNITS", ctx_unit="UNITS", published="2026-11-30T09:00:00+05:30")])
    result = env.normalizer.normalize_document(env.doc_id("b"))
    assert result.corroborations == 2 and result.revisions == 0 and result.facts == 2             # c1 matches exactly; c2 is 'not presented' by this document: neither is a revision
    revisions = one_fact(env, "revenue")
    assert len(revisions) == 1 and revisions[0]["scale"] == "CRORES"                              # the first statement of the figure keeps its own unit
    with env.knowledge.engine.connect() as conn:
        sources = conn.execute(FACT_SOURCE.select()).mappings().all()
    assert [s["document_id"] for s in sources] == [env.doc_id("b")] * 2                           # corroborating provenance is recorded, separately (one row per statement)
    # a dash in a comparative column says "not presented here", not "retracted": the earlier figure stays the answer
    prior = one_fact(env, "revenue", period_end="2025-09-30")
    assert [(r["value_state"], r["value_base"]) for r in prior] == [("REPORTED", "11000000000")]
    with env.knowledge.engine.connect() as conn:
        assert [r["value_base"] for r in as_known_rows(conn, at=env.clock.now + timedelta(days=1), issuer_id="iss_a", concept="revenue", period_end="2025-09-30")] == ["11000000000"]
    assert len(env.rows(FACT_SOURCE)) == 2                                                                       # both statements of document b are recorded as sources


def test_standalone_and_consolidated_are_different_facts_and_a_conflicting_document_yields_none(env):
    env.ingest(FIN, [make_stmt("cons", [("Revenue from operations", "1,250.50", "1,100.00")]), make_stmt("stand", [("Revenue from operations", "900.00", "800.00")], basis="STANDALONE")])
    env.normalizer.normalize_pending()
    consolidated, standalone = one_fact(env, "revenue"), one_fact(env, "revenue", consolidation="STANDALONE")
    assert [r["value_reported"] for r in consolidated] == ["1250.5"] and [r["value_reported"] for r in standalone] == ["900"]
    assert consolidated[0]["fact_id"] != standalone[0]["fact_id"]
    env.clock.advance(days=20)
    env.ingest(FIN, [make_stmt("clash", [("Revenue from operations", "5.00", "5.00")], basis="CONSOLIDATED", ctx_scope="STANDALONE", periods="c1=2026-07-01..2026-09-30 QUARTER; c2=2025-07-01..2025-09-30 QUARTER", published="2026-11-15T09:00:00+05:30")])
    result = env.normalizer.normalize_document(env.doc_id("clash"))
    assert result.facts == 0 and "SCOPE_CONFLICT" in result.reasons
    assert [r["value_reported"] for r in one_fact(env, "revenue")] == ["1250.5"]                   # the contradictory document changed nothing
    assert any("SCOPE_CONFLICT" in r["reasons_json"] for r in env.rows(REJECTION))


def test_zero_and_missing_stay_different_through_storage(env):
    env.ingest(FIN, [make_stmt("z", [("EBITDA", "0", "-")])])
    env.normalizer.normalize_document(env.doc_id("z"))
    now, before = one_fact(env, "ebitda")[0], one_fact(env, "ebitda", period_end="2025-09-30")[0]
    assert (now["value_state"], now["value_reported"], now["value_base"]) == ("REPORTED", "0", "0")
    assert (before["value_state"], before["value_reported"], before["value_base"]) == ("NOT_REPORTED", None, None)


def test_banks_get_bank_concepts_only_and_fiscal_year_ends_are_kept_as_stated(env):
    env.ingest(FIN, [make_stmt("bank", [("Net interest income", "900", "800"), ("EBITDA", "500", "400"), ("Net profit attributable to owners", "300", "250")], refs=(("ISIN", ISIN_B),))])
    env.normalizer.normalize_document(env.doc_id("bank"))
    concepts = {r["concept"] for r in facts_of(env, issuer_id="iss_b")}
    assert concepts == {"net_interest_income", "net_profit_attributable"} and {r["sector_class"] for r in facts_of(env, issuer_id="iss_b")} == {"BANK"}
    # annual periods with different fiscal year ends
    env.clock.advance(days=60)
    env.ingest(FIN, [make_stmt("fy-mar", [("Revenue from operations", "100", "90")], periods="c1=2025-04-01..2026-03-31 ANNUAL; c2=2024-04-01..2025-03-31 ANNUAL", period_end="2026-03-31", period_type="ANNUAL"),
                     make_stmt("fy-dec", [("Revenue from operations", "200", "190")], refs=(("NSE_SYMBOL", "NEWCO"),), periods="c1=2026-01-01..2026-12-31 ANNUAL; c2=2025-01-01..2025-12-31 ANNUAL",
                               period_end="2026-12-31", period_type="ANNUAL", published="2026-12-31T09:00:00+05:30")])
    env.normalizer.normalize_pending()
    march = one_fact(env, "revenue", period_end="2026-03-31")[0]
    december = [r for r in facts_of(env, issuer_id="iss_c", concept="revenue", period_end="2026-12-31")][0]
    assert (march["period_start"], march["period_type"]) == ("2025-04-01", "ANNUAL") and (december["period_start"], december["period_type"]) == ("2026-01-01", "ANNUAL")
    assert Period(date.fromisoformat(march["period_start"]), date.fromisoformat(march["period_end"]), PeriodType.ANNUAL).fiscal_year_end_month == 3
    assert Period(date.fromisoformat(december["period_start"]), date.fromisoformat(december["period_end"]), PeriodType.ANNUAL).fiscal_year_end_month == 12
    assert march["fact_id"] != december["fact_id"]


def test_unclassified_ambiguous_provisional_and_unresolved_issuers_yield_no_facts(env):
    env.ingest(FIN, [make_stmt("g1", [("Revenue from operations", "1", "1")], refs=(("ISIN", "INE001A01036"),)),                       # resolves, but nobody classified the sector
                     make_stmt("nobody", [("Revenue from operations", "2", "2")], refs=(("COMPANY_NAME", "Gamma Industries Limited"),)),   # a homonym: never resolved by name
                     make_stmt("two", [("Revenue from operations", "3", "3")], refs=(("ISIN", ISIN_A), ("ISIN", ISIN_B)))])    # two issuers in one statement
    results = normalise_all(env)
    assert facts_of(env) == []
    reasons = {doc_id: r.reasons for doc_id, r in results.items()}
    assert any("SECTOR_CLASS_UNKNOWN" in v for v in reasons.values()) and sum("ISSUER_NOT_UNIQUELY_RESOLVED" in v for v in reasons.values()) == 2
    from app.data.identity import IdentityState
    env.normalizer.identity.issuers["iss_a"] = replace(env.normalizer.identity.issuers["iss_a"], identity_state=IdentityState.PROVISIONAL)
    env.ingest(FIN, [make_stmt("prov", [("Revenue from operations", "4", "4")])])
    assert env.normalizer.normalize_document(env.doc_id("prov")).facts == 0 and not facts_of(env, issuer_id="iss_a")


def test_facts_are_immutable_in_the_database_itself(env):
    from sqlalchemy import text
    from sqlalchemy.exc import DatabaseError
    env.ingest(FIN, [make_stmt("a", [("Revenue from operations", "1,250.50", "1,100.00")])])
    env.normalizer.normalize_document(env.doc_id("a"))
    before = facts_of(env)
    for statement in ("UPDATE tr_context_fact SET value_base = '1'", "UPDATE tr_context_fact SET first_known_at = '2000-01-01T00:00:00.000000+00:00'",
                      "UPDATE tr_context_fact SET supersedes_revision_id = 'x'", "UPDATE tr_context_fact SET document_id = 'doc_other'", "DELETE FROM tr_context_fact",
                      "UPDATE tr_context_fact SET value_base = NULL"):                                       # clearing a value WITHOUT withholding it is also a rewrite
        with pytest.raises(DatabaseError, match="immutable|cannot be deleted"):
            with env.engine.begin() as conn:
                conn.execute(text(statement))
    assert facts_of(env) == before
    with env.engine.begin() as conn:                                                                          # the one permitted change: withholding, once
        conn.execute(text("UPDATE tr_context_fact SET withheld_at = '2026-11-02T00:00:00.000000+00:00', withheld_reason = 'X', value_base = NULL, value_reported = NULL"))
    with pytest.raises(DatabaseError, match="immutable"):
        with env.engine.begin() as conn:
            conn.execute(text("UPDATE tr_context_fact SET withheld_at = NULL"))                              # and it cannot be undone


def test_revoking_the_source_withholds_values_but_keeps_audit_metadata(env):
    env.ingest(FIN, [make_stmt("a", [("Revenue from operations", "1,250.50", "1,100.00")])])
    env.normalizer.normalize_document(env.doc_id("a"))
    env.set_rights(rights11(revoke=((Operation.RETAIN, "document_metadata"),)))
    env.runner.reconcile()
    result = env.normalizer.reconcile()
    assert result.facts == 2 and result.events >= 1
    for row in facts_of(env):
        assert row["withheld_at"] and row["value_reported"] is None and row["value_base"] is None and row["raw_label"] is None and row["span_digest"] is None
        assert row["concept"] == "revenue" and row["first_known_at"] and row["period_end"] and row["document_id"]                  # lawful audit metadata remains
    assert env.normalizer.reconcile().facts == 0                                                                                   # idempotent
    env.set_rights(rights11())
    assert env.normalizer.normalize_document(env.doc_id("a")).status in ("SKIPPED", "UNCHANGED", "REJECTED")                         # a tombstoned document is never re-derived


def test_derived_data_rights_are_separate_from_retention_and_display(env):
    from app.data.rights import Operation
    env.set_rights(rights11(drop_derived=True))
    env.ingest(FIN, [make_stmt("a", [("Revenue from operations", "1,250.50", "1,100.00")])])
    result = env.normalizer.normalize_document(env.doc_id("a"))
    assert result.status == "REJECTED" and "RIGHTS_DERIVED_DATA" in result.reasons[0] and facts_of(env) == []                       # UNKNOWN is denied
    env.set_rights(rights11(revoke_derived_at=NOW - timedelta(days=1)))
    assert env.normalizer.normalize_document(env.doc_id("a")).status == "REJECTED"
    env.set_rights(rights11())
    assert env.normalizer.normalize_document(env.doc_id("a")).status == "NORMALIZED"


def test_a_tampered_blob_yields_nothing(env):
    env.ingest(FIN, [make_stmt("a", [("Revenue from operations", "1,250.50", "1,100.00")])])
    doc = env.docs()[0]
    path = next(p for p in env.blobs.root.rglob("*") if p.is_file() and p.name == doc["content_hash"])
    path.write_bytes(b"tampered")
    result = env.normalizer.normalize_document(doc["document_id"])
    assert result.status == "REJECTED" and result.reasons == ["TEXT_INTEGRITY_FAILED"] and facts_of(env) == []


def test_normalization_is_additive_and_leaves_p10_untouched(env):
    env.ingest(FIN, [make_stmt("a", [("Revenue from operations", "1,250.50", "1,100.00")])])
    before = env.docs()
    env.normalizer.normalize_pending()
    assert env.docs() == before                                                                                                  # no P10 row changed
    from sqlalchemy import inspect
    tables = set(inspect(env.engine).get_table_names())
    assert {t for t in tables if t.startswith("tr_context_")} >= {"tr_context_fact", "tr_context_event", "tr_context_claim", "tr_context_cluster", "tr_context_entity_link"}
    assert all(t.startswith("tr_context_") for t in tables)
