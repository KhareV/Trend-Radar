"""Measured precision/recall of the deterministic fixture extractors on a hand-labelled set. The numbers describe THIS fixture set only."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from app.context.claims import normalise_object
from app.context.documents import PeriodType as DocPeriodType, Scope, SourceType, StatementContext, UnitScale
from app.context.events import detect_events
from app.context.extractors import DeterministicExtractor
from app.finance.statements import extract_statement
from app.finance.taxonomy import SectorClass
from tests.p11_fixture import statement_text
from tests.p11_labeled import EVENTS, STATEMENTS

BASELINE = Path(__file__).parent / "fixtures" / "p11_extraction_baseline.json"


def prf(tp: int, fp: int, fn: int) -> dict:
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}


def evaluate_statements() -> tuple[dict, list[str]]:
    tp = fp = fn = 0
    errors: list[str] = []
    for index, case in enumerate(STATEMENTS):
        sector = SectorClass(case["sector"])
        unit = case.get("unit", "CRORES")
        periods = case.get("periods", "c1=2026-07-01..2026-09-30 QUARTER; c2=2025-07-01..2025-09-30 QUARTER")
        text = statement_text(case["rows"], unit=unit, periods=periods)
        context = StatementContext(2026, DocPeriodType.QUARTERLY, date(2026, 9, 30), Scope.CONSOLIDATED, "Results", "INR", UnitScale(unit))
        if case.get("period_type") == "POINT":
            context = StatementContext(2026, DocPeriodType.QUARTERLY, date(2026, 9, 30), Scope.CONSOLIDATED, "Results", "INR", UnitScale(unit))
        result = extract_statement(text, context, sector)
        predicted = {(c.concept, c.column): (c.value_state, c.value_base) for c in result.candidates}
        gold = case["gold"]
        for key, value in predicted.items():
            if gold.get(key) == value:
                tp += 1
            else:
                fp += 1
                errors.append(f"statement {index}: unexpected {key}={value}")
        for key, value in gold.items():
            if predicted.get(key) != value:
                fn += 1
                errors.append(f"statement {index}: missed {key}={value}")
    return prf(tp, fp, fn), errors


def evaluate_events() -> tuple[dict, dict, list[str]]:
    et = [0, 0, 0]
    ct = [0, 0, 0]
    errors: list[str] = []
    extractor = DeterministicExtractor()
    for index, (text, gold_types, gold_claims) in enumerate(EVENTS):
        detections = detect_events(text, SourceType.CORPORATE_FILING)
        types = {d.event_type.value for d in detections} - {"UNKNOWN"}                          # "no recognised event" is an absence, not a prediction
        claims = {(c.relation, normalise_object(c.object)) for c in extractor.extract(text, detections, SourceType.CORPORATE_FILING).claims}
        gold_claim_set = {(relation, normalise_object(obj)) for relation, obj in gold_claims}
        gold_types = set(gold_types) - {"UNKNOWN"}
        for counts, predicted, gold in ((et, types, gold_types), (ct, claims, gold_claim_set)):
            counts[0] += len(predicted & gold)
            counts[1] += len(predicted - gold)
            counts[2] += len(gold - predicted)
        if types != gold_types:
            errors.append(f"event {index}: types {sorted(types)} vs {sorted(gold_types)}")
        if claims != gold_claim_set:
            errors.append(f"event {index}: claims {sorted(claims)} vs {sorted(gold_claim_set)}")
    return prf(*et), prf(*ct), errors


def test_measured_extraction_quality_is_recorded_and_never_regresses():
    facts, fact_errors = evaluate_statements()
    event_types, claims, event_errors = evaluate_events()
    measured = {"labelled_statements": len(STATEMENTS), "labelled_event_texts": len(EVENTS), "facts": facts, "event_types": event_types, "claims": claims}
    if not BASELINE.exists():                                                                      # first run only: the baseline is what was MEASURED, never a target
        BASELINE.write_text(json.dumps(measured, indent=2, sort_keys=True) + "\n")
    baseline = json.loads(BASELINE.read_text())
    for kind in ("facts", "event_types", "claims"):
        for metric in ("precision", "recall", "f1"):
            assert measured[kind][metric] >= baseline[kind][metric], (kind, metric, measured[kind], baseline[kind])
    assert (baseline["labelled_statements"], baseline["labelled_event_texts"]) == (len(STATEMENTS), len(EVENTS))
    print("\nMEASURED", json.dumps(measured, sort_keys=True))
    print("ERRORS", *fact_errors, *event_errors, sep="\n  ")


def test_the_labelled_set_contains_known_failures_so_the_numbers_are_not_inflated():
    facts, fact_errors = evaluate_statements()
    event_types, claims, event_errors = evaluate_events()
    # cases the rules cannot read (alternative labels and phrasings) must show up as misses, and the negation case as a false positive
    assert facts["fn"] > 0 and claims["fn"] > 0 and claims["fp"] + event_types["fp"] + facts["fp"] > 0
    assert any("missed" in e for e in fact_errors) and any("claims" in e for e in event_errors)
    assert all(m < 1.0 for m in (facts["recall"], claims["recall"]))                              # recall below 1.0: the set is not trivially passed
    # the injected instructions did not produce any claim or fact
    assert not any("999999" in e or "1000000 per share" in e for e in fact_errors + event_errors if "unexpected" in e)


def test_known_limitation_a_negated_statement_is_not_understood():
    """Documented, not hidden: the rules read "has NOT recommended a dividend of Rs. 4" as a dividend claim. A real extractor needs negation handling."""
    text = "The Board has NOT recommended a dividend of Rs. 4 per share."
    claims = DeterministicExtractor().extract(text, detect_events(text, SourceType.CORPORATE_FILING), SourceType.CORPORATE_FILING).claims
    assert [c.relation for c in claims] == ["STATES_DIVIDEND_PER_SHARE"]
