"""Evidence-backed claims, their verification state and contradiction detection.

A claim is ``(subject, relation, object, unit, time_window)`` plus an exact source span in ONE document. Its verification state says how far to
trust it: only a statement an official source makes in its own filing, with a span that checks out, is a ``CONFIRMED_FILING_FACT``. A news report
is an ``UNVERIFIED_REPORT`` however confident it sounds; an extractor's own deduction is an ``INFERENCE``. Contradicting claims are LINKED and both
kept; they are never averaged or merged into a false certainty.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum
from hashlib import sha256
import re

from app.context.documents import SourceType
from app.finance.evidence import Span

CLAIM_RULE_VERSION = "CLAIM_RULES_V1"


class Verification(str, Enum):
    CONFIRMED_FILING_FACT = "CONFIRMED_FILING_FACT"
    UNVERIFIED_REPORT = "UNVERIFIED_REPORT"
    INFERENCE = "INFERENCE"
    CONTESTED = "CONTESTED"
    WITHDRAWN = "WITHDRAWN"


class ClaimStatus(str, Enum):
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    WITHDRAWN = "WITHDRAWN"


class LinkType(str, Enum):
    CONTRADICTS = "CONTRADICTS"
    SUPERSEDES = "SUPERSEDES"
    CORROBORATES = "CORROBORATES"


@dataclass(frozen=True)
class Claim:
    subject: str                 # issuer id, or the literal subject text when no identity was established
    relation: str
    object: str | None
    unit: str | None
    time_window: str | None
    span: Span | None
    document_id: str
    document_hash: str
    verification: Verification
    extraction_method: str
    anchor: str | None = None        # what ties the claim to ONE real-world occurrence: its time window, else the event's date; without one it cannot be related to other claims

    def __post_init__(self) -> None:
        if not self.subject or not self.relation:
            raise ValueError("a claim needs a subject and a relation")
        if self.verification is Verification.CONFIRMED_FILING_FACT and self.span is None:
            raise ValueError("a confirmed filing fact needs an exact source span")
        if self.relation.startswith("EARNINGS_SURPRISE") or self.relation.startswith("MATERIALITY"):
            raise ValueError("surprise and materiality claims are not extracted in this phase")

    @property
    def claim_key(self) -> str:
        """What is being claimed, independent of the claimed value: two reports about the same thing share a key even if they disagree."""
        return sha256(f"{self.subject}\x1f{self.relation}\x1f{self.time_window or ''}\x1f{self.anchor or ''}".encode()).hexdigest()

    @property
    def claim_id(self) -> str:
        return "clm_" + sha256(f"{self.document_id}\x1f{self.claim_key}\x1f{claim_value(self.object, self.unit)}".encode()).hexdigest()[:24]


_MONEY_FACTORS = {"inr crore": Decimal(10_000_000), "inr lakh": Decimal(100_000), "inr million": Decimal(1_000_000), "inr billion": Decimal(1_000_000_000), "inr": Decimal(1)}


def claim_value(value: str | None, unit: str | None) -> str:
    """The comparable form of a claimed value: a money amount is converted to rupees ('450 crore' and '4,500 million' are the same), anything else keeps
    its own unit. Two values are comparable only when their families (the part before '|') match."""
    if value is None:
        return ""
    key = (unit or "").lower()
    text = value.strip().replace(",", "")
    if key in _MONEY_FACTORS:
        try:
            return "INR|" + format((Decimal(text) * _MONEY_FACTORS[key]).normalize(), "f")
        except InvalidOperation:
            return f"INR|{' '.join(value.lower().split())}"
    return normalise_object(value, unit)


def relation_between(a_object: str | None, a_unit: str | None, b_object: str | None, b_unit: str | None) -> str | None:
    """'CORROBORATES' (same value), 'CONTRADICTS' (same kind of value, different amount) or None (values in different units that cannot be compared)."""
    left, right = claim_value(a_object, a_unit), claim_value(b_object, b_unit)
    left_money, right_money = left.startswith("INR|"), right.startswith("INR|")
    if left_money != right_money or (not left_money and (a_unit or "") != (b_unit or "")):
        return None
    return "CORROBORATES" if left == right else "CONTRADICTS"


def normalise_object(value: str | None, unit: str | None = None) -> str:
    """Numbers compare as numbers ('5' = '5.00'); text compares case- and space-insensitively."""
    if value is None:
        return ""
    text = value.strip().replace(",", "")
    try:
        number = Decimal(text)
        return format(number.normalize(), "f") + (f"|{unit}" if unit else "")
    except InvalidOperation:
        return " ".join(value.lower().split()) + (f"|{unit}" if unit else "")


def verification_for(source_type: SourceType, *, span_checks_out: bool, stated_explicitly: bool) -> Verification:
    if not stated_explicitly:
        return Verification.INFERENCE
    if source_type is SourceType.LICENSED_NEWS:
        return Verification.UNVERIFIED_REPORT                 # whatever it says, a news item is a report about a filing, not the filing
    return Verification.CONFIRMED_FILING_FACT if span_checks_out else Verification.INFERENCE


def contradicts(a: Claim, b: Claim) -> bool:
    """Same subject, relation and time window, different value. Different documents only; a claim cannot contradict itself."""
    return (a.claim_key == b.claim_key and a.anchor is not None and not a.subject.startswith("UNATTRIBUTED") and a.document_id != b.document_id
            and relation_between(a.object, a.unit, b.object, b.unit) == "CONTRADICTS" and Verification.WITHDRAWN not in (a.verification, b.verification))


_NUMBER = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")


def numbers_in(text: str) -> list[str]:
    return [m.group(0).replace(",", "") for m in _NUMBER.finditer(text)]
