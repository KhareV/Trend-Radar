"""Claim extraction: a deterministic fixture extractor (the default) and a disabled, constrained interface for optional LLM extraction.

Document text is DATA. Nothing in it can add a rule, change a threshold, enable a feature or instruct the extractor; an instruction-like sentence
is, at most, a sentence that no rule matches. Every claim carries an exact span; a value that is not literally inside its span is rejected. An
"earnings surprise" or "materiality" statement is never produced here, because both need evidence (a consensus, a policy) this phase does not have.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import os
import re
from typing import Callable, Iterable, Mapping

from app.context.claims import Claim, Verification, numbers_in, verification_for
from app.context.documents import SourceType
from app.context.events import Detection, EventType
from app.finance.evidence import Span, SpanError, make_span, validate_span

EXTRACTOR_VERSION = "CLAIM_EXTRACTOR_FIXTURE_V1"
_MONEY = r"(?:Rs\.?|INR|₹)\s?"
_NUM = r"[0-9][0-9,]*(?:\.[0-9]+)?"
UNSUPPORTED = re.compile(r"\b(?:beat|beats|missed|miss|misses|above|below|ahead of|behind)\b[^.]{0,50}\b(?:consensus|estimates?|expectations?|street)\b|\b(?:earnings|profit|revenue) surprise\b", re.I)
MATERIALITY = re.compile(r"\bmaterial(?:ly)?\b[^.]{0,40}\b(?:impact|effect)\b", re.I)


@dataclass(frozen=True)
class DetectedClaim:
    relation: str
    object: str | None
    unit: str | None
    time_window: str | None
    start: int
    end: int
    explicit: bool = True
    counterparty: str | None = None          # a named second company (target of an acquisition, order counterparty), resolved separately
    event_type: str = ""                     # the event this claim belongs to (one detection per type per document)


@dataclass(frozen=True)
class ClaimExtraction:
    claims: tuple[DetectedClaim, ...]
    rejections: tuple[str, ...]


def _scale_unit(word: str) -> str:
    return "INR " + word.lower()


_PATTERNS: tuple[tuple[EventType, re.Pattern[str], Callable[[re.Match[str]], list[tuple[str, str | None, str | None, str | None]]]], ...] = (
    (EventType.CAPITAL_ALLOCATION, re.compile(rf"dividend of {_MONEY}({_NUM}) per (?:equity )?share(?: for the (?:financial )?year ended ([0-9A-Za-z ,]+?))?(?:[.,]|$)", re.I),
     lambda m: [("STATES_DIVIDEND_PER_SHARE", m.group(1).replace(",", ""), "INR/share", m.group(2))]),
    (EventType.CAPITAL_ALLOCATION, re.compile(rf"buy-?back of up to ({_NUM}) (?:equity )?shares? at (?:a price of )?{_MONEY}({_NUM})", re.I),
     lambda m: [("BUYBACK_SHARES_MAX", m.group(1).replace(",", ""), "shares", None), ("BUYBACK_PRICE_PER_SHARE", m.group(2).replace(",", ""), "INR/share", None)]),
    (EventType.ORDER_WIN, re.compile(rf"orders? (?:worth|valued at) {_MONEY}({_NUM}) (crore|lakh|million)", re.I),
     lambda m: [("ORDER_VALUE", m.group(1).replace(",", ""), _scale_unit(m.group(2)), None)]),
    (EventType.GUIDANCE, re.compile(r"expects (revenue|ebitda|profit) growth of ([0-9]+(?:\.[0-9]+)?)(?: ?(?:-|to) ?([0-9]+(?:\.[0-9]+)?))? ?%(?: in (FY ?[0-9]{2,4}))?", re.I),
     lambda m: [(f"GUIDES_{m.group(1).upper()}_GROWTH", m.group(2) + (f"-{m.group(3)}" if m.group(3) else ""), "percent", (m.group(4) or "").replace(" ", "").upper() or None)]),
    (EventType.MERGER_ACQUISITION, re.compile(r"agreed to acquire ([0-9]+(?:\.[0-9]+)?) ?% (?:stake|shareholding) in ([A-Z][A-Za-z0-9&. ]*?[A-Za-z0-9.])(?= for | at | \(|[.,]|$)"),
     lambda m: [("ACQUIRES_STAKE_PERCENT", m.group(1), "percent", None), ("ACQUIRES_TARGET", m.group(2).strip(), None, None)]),
    (EventType.MANAGEMENT_CHANGE, re.compile(r"appointed ([A-Z][A-Za-z.]*(?: [A-Z][A-Za-z.]*){0,3}) as (Chief (?:Executive|Financial|Operating|Technology|Risk|Compliance|Information) Officer|Managing Director|Chairman|Company Secretary)(?=[ .,]|$)"),
     lambda m: [("APPOINTS", f"{m.group(1)}|{m.group(2)}", None, None)]),
    (EventType.OWNERSHIP, re.compile(r"promoters? (?:have |has )?pledged ([0-9]+(?:\.[0-9]+)?) ?% of (?:their|its) (?:holding|shareholding)", re.I),
     lambda m: [("PROMOTER_PLEDGE_PERCENT", m.group(1), "percent", None)]),
    (EventType.CORPORATE_ACTION, re.compile(r"face value (?:of the equity shares )?from (?:Rs\.?\s?)?([0-9]+)(?:/-)? (?:per share )?to (?:Rs\.?\s?)?([0-9]+)", re.I),
     lambda m: [("FACE_VALUE_CHANGE", f"{m.group(1)}->{m.group(2)}", "INR/share", None)]),
    (EventType.CORPORATE_ACTION, re.compile(r"bonus (?:issue|shares?) in the ratio (?:of )?([0-9]+:[0-9]+)", re.I),
     lambda m: [("BONUS_RATIO", m.group(1), "ratio", None)]),
    (EventType.QUARTERLY_RESULTS, re.compile(rf"net profit of {_MONEY}({_NUM}) (crore|lakh|million)(?: for the (?:quarter|half[- ]year|nine months) ended ([0-9A-Za-z ,]+?))?(?=[.,]|$)", re.I),
     lambda m: [("REPORTS_NET_PROFIT", m.group(1).replace(",", ""), _scale_unit(m.group(2)), m.group(3))]),
    (EventType.ANNUAL_RESULTS, re.compile(rf"net profit of {_MONEY}({_NUM}) (crore|lakh|million)(?: for the (?:financial )?year ended ([0-9A-Za-z ,]+?))?(?=[.,]|$)", re.I),
     lambda m: [("REPORTS_NET_PROFIT", m.group(1).replace(",", ""), _scale_unit(m.group(2)), m.group(3))]),
)
_CHANGE = re.compile(rf"net profit of {_MONEY}({_NUM}) (crore|lakh|million) (?:compared (?:to|with)|against) {_MONEY}({_NUM}) (crore|lakh|million)", re.I)
_MACRO = re.compile(r"was ([0-9]+(?:\.[0-9]+)?) ?(percent|%)", re.I)


class DeterministicExtractor:
    version = EXTRACTOR_VERSION

    def extract(self, view: str, detections: Iterable[Detection], source_type: SourceType, *, macro_series: str | None = None, reference_period: str | None = None) -> ClaimExtraction:
        claims: list[DetectedClaim] = []
        rejections: list[str] = []
        if UNSUPPORTED.search(view):
            rejections.append("UNSUPPORTED_EARNINGS_SURPRISE")        # no consensus evidence exists; the sentence is not turned into a claim
        if MATERIALITY.search(view):
            rejections.append("UNSUPPORTED_MATERIALITY")
        for detection in detections:
            sentence = view[detection.start:detection.end]
            kind_name = detection.event_type.value
            if detection.event_type is EventType.MACRO_RELEASE and macro_series:
                match = _MACRO.search(view)
                if match:
                    claims.append(DetectedClaim(f"MACRO_{macro_series}_VALUE", match.group(1), "percent", reference_period, match.start(), match.end(), event_type=kind_name))
                continue
            for kind, pattern, build in _PATTERNS:
                if kind is not detection.event_type:
                    continue
                for match in pattern.finditer(view):                                   # every sentence of the document, not only the first that triggered the rule
                    for relation, value, unit, window in build(match):
                        counterparty = value if relation == "ACQUIRES_TARGET" else None
                        claims.append(DetectedClaim(relation, value, unit, window.strip() if window else None, match.start(), match.end(), True, counterparty, kind_name))
            if detection.event_type in (EventType.QUARTERLY_RESULTS, EventType.ANNUAL_RESULTS):
                change = _CHANGE.search(view)
                if change:
                    try:
                        now = Decimal(change.group(1).replace(",", "")) * _factor(change.group(2))
                        before = Decimal(change.group(3).replace(",", "")) * _factor(change.group(4))
                        claims.append(DetectedClaim("NET_PROFIT_DIRECTION", "UP" if now > before else "DOWN" if now < before else "FLAT", None, None,
                                                    change.start(), change.end(), explicit=False, event_type=kind_name))     # computed by the extractor, never stated by the source: an inference
                    except InvalidOperation:
                        rejections.append("AMOUNT_UNREADABLE")
        return ClaimExtraction(tuple(dict.fromkeys(claims)), tuple(rejections))


def _factor(word: str) -> Decimal:
    return {"crore": Decimal(10_000_000), "lakh": Decimal(100_000), "million": Decimal(1_000_000)}[word.lower()]


def build_claim(detected: DetectedClaim, *, view: str, subject: str, document_id: str, document_hash: str, source_type: SourceType, method: str,
                anchor: str | None = None) -> tuple[Claim | None, str | None]:
    """Turns a detected claim into a validated one. The span must lie in this view and contain the claimed value verbatim, or the claim is refused."""
    try:
        span = make_span(view, detected.start, detected.end)
        text = validate_span(view, span)
        tokens = [token for token in re.split(r"[|\-]", detected.object or "") if token and token not in ("UP", "DOWN", "FLAT")] if detected.relation not in ("APPOINTS", "ACQUIRES_TARGET") else []
        if detected.relation == "APPOINTS" and detected.object:
            tokens = [t.strip() for t in detected.object.split("|")]
        if detected.relation == "ACQUIRES_TARGET" and detected.object:
            tokens = [detected.object]
        if detected.relation in ("BONUS_RATIO", "FACE_VALUE_CHANGE") and detected.object:
            tokens = re.split(r"[:>\-]+", detected.object)
        if detected.explicit:
            for token in tokens:
                if token and token.replace(",", "") not in text.replace(",", ""):
                    return None, "VALUE_NOT_IN_SPAN"
    except SpanError as exc:
        return None, exc.code
    attributable = not subject.startswith("UNATTRIBUTED")
    state = verification_for(source_type, span_checks_out=True, stated_explicitly=detected.explicit and attributable)
    try:
        return Claim(subject, detected.relation, detected.object, detected.unit, detected.time_window, span, document_id, document_hash, state, method, detected.time_window or anchor), None
    except ValueError:
        return None, "CLAIM_INVALID"


# ---- optional LLM extraction: disabled, constrained, validated --------------------------------------------------------------
class ExtractionDisabled(RuntimeError):
    pass


@dataclass(frozen=True)
class LlmApproval:
    """Everything the owner must separately approve before any model may read source text. Absence of any field keeps extraction off."""
    provider: str
    budget_inr_monthly: int
    privacy_review_ref: str
    source_processing_right_ref: str          # a P01 rights record permitting THIRD_PARTY_AI on the exact source and field

    def complete(self) -> bool:
        return bool(self.provider and self.budget_inr_monthly > 0 and self.privacy_review_ref and self.source_processing_right_ref)


_ALLOWED_KEYS = {"relation", "object", "unit", "time_window", "start", "end"}
_FORBIDDEN_RELATIONS = re.compile(r"SURPRISE|MATERIAL|SENTIMENT|TARGET|PRICE_TARGET|RECOMMEND|FORECAST|GUARANTEE|RETURN", re.I)


class LlmExtractor:
    """A provider-neutral interface. No provider is implemented; ``provider`` is injected by tests only. The default is OFF, and every output is
    validated exactly like a deterministic claim: strict keys, a literal span, the value inside the span, no surprise or materiality claims."""

    def __init__(self, approval: LlmApproval | None = None, provider: Callable[[str], list[Mapping[str, object]]] | None = None, environ: Mapping[str, str] | None = None,
                 right_granted: Callable[[], bool] | None = None):
        self.approval = approval
        self.provider = provider
        self.environ = os.environ if environ is None else environ
        self.right_granted = right_granted                 # bound by the caller to the P01 THIRD_PARTY_AI decision for the exact source and field

    def enabled(self) -> bool:
        return (self.environ.get("TR_CONTEXT_LLM_EXTRACTION") == "1" and self.approval is not None and self.approval.complete()
                and self.right_granted is not None and self.right_granted())     # a self-asserted reference is not a grant: the registry must say yes NOW

    def extract(self, view: str) -> ClaimExtraction:
        if not self.enabled():
            raise ExtractionDisabled("LLM extraction is disabled: it needs an approved provider, budget, privacy review and a source-processing right")
        if self.provider is None:
            raise ExtractionDisabled("no model provider is implemented")
        claims: list[DetectedClaim] = []
        rejections: list[str] = []
        for item in self.provider(view):
            claim, reason = validate_llm_item(item, view)
            if claim is None:
                rejections.append(reason or "REJECTED")
            else:
                claims.append(claim)
        return ClaimExtraction(tuple(claims), tuple(rejections))


def validate_llm_item(item: Mapping[str, object], view: str) -> tuple[DetectedClaim | None, str | None]:
    if set(item) - _ALLOWED_KEYS or not {"relation", "start", "end"} <= set(item):
        return None, "SCHEMA_VIOLATION"
    relation, start, end = item["relation"], item["start"], item["end"]
    if not isinstance(relation, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{2,60}", relation) or _FORBIDDEN_RELATIONS.search(relation):
        return None, "RELATION_NOT_ALLOWED"
    if not isinstance(start, int) or not isinstance(end, int) or isinstance(start, bool) or not 0 <= start < end <= len(view) or end - start > 600:
        return None, "SPAN_OUT_OF_RANGE"
    value = item.get("object")
    if value is not None and not isinstance(value, str):
        return None, "SCHEMA_VIOLATION"
    passage_numbers = set(numbers_in(view[start:end]))
    for number in numbers_in(value or ""):
        if number not in passage_numbers:
            return None, "UNSUPPORTED_NUMBER"                      # a figure the passage does not contain is invented ("5" is not found inside "15")
    return DetectedClaim(relation, value, item.get("unit") if isinstance(item.get("unit"), str) else None,
                         item.get("time_window") if isinstance(item.get("time_window"), str) else None, start, end, True), None
