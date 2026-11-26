"""Deterministic statement extraction from the fixture statement format, with strict validation.

The fixture format (``STATEMENT-FORMAT: v1``) is a header of ``KEY: value`` lines followed by pipe-separated rows. It exists so extraction can
be measured exactly; it is NOT a parser for real filings (those are PDF tables and need a separate, reviewed extractor and licensed data).
Document text is data: only lines that match the grammar are read, and a line that tries to give instructions is just an unmapped label.

    STATEMENT-FORMAT: v1
    BASIS: CONSOLIDATED            (or STANDALONE)
    CURRENCY: INR
    UNIT: CRORES                   (UNITS, THOUSANDS, LAKHS, MILLIONS, CRORES, BILLIONS)
    AUDIT: UNAUDITED               (AUDITED, UNAUDITED, LIMITED_REVIEW)
    PERIODS: c1=2026-07-01..2026-09-30 QUARTER; c2=2025-07-01..2025-09-30 QUARTER
    Revenue from operations | 1,250.50 | 1,100.00
    EBITDA | - | 210.00           ('-' not reported, 'n.a.' not applicable, '0' a real zero, '(12.5)' negative)
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import re
import unicodedata

from app.context.documents import Scope, StatementContext
from app.finance.evidence import Span, make_span
from app.finance.periods import Period, PeriodError, PeriodType
from app.finance.taxonomy import CONCEPTS, LABEL_MAP_VERSION, SectorClass, map_label
from app.finance.units import NOT_APPLICABLE_TOKENS, NOT_REPORTED_TOKENS, ZERO_TOKENS, Scale, UnitError, canonical, parse_amount, to_base

EXTRACTOR_VERSION = "STATEMENT_FIXTURE_PARSER_V1"
_HEADER = re.compile(r"^(STATEMENT-FORMAT|BASIS|CURRENCY|UNIT|AUDIT|PERIODS):[ \t]*(.*)$")
_PERIOD = re.compile(r"^(c\d+)=(\d{4}-\d\d-\d\d)\.\.(\d{4}-\d\d-\d\d) ([A-Z_]+)$")
AUDIT = {"AUDITED", "UNAUDITED", "LIMITED_REVIEW"}


class StatementFormatError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class FactCandidate:
    concept: str
    period: Period
    consolidation: str                 # CONSOLIDATED | STANDALONE
    currency: str | None               # None for a ratio, which is not an amount of money
    scale: Scale | None                # None for a ratio
    value_state: str                   # REPORTED | NOT_REPORTED | NOT_APPLICABLE | DERIVED
    value_reported: str | None
    value_base: str | None
    raw_label: str
    audit_status: str                  # AUDITED | UNAUDITED | LIMITED_REVIEW for the current period; NOT_STATED for a comparative column
    derivation: str                    # REPORTED | DERIVED
    derivation_inputs: tuple[tuple[str, str], ...]
    span: Span | None
    column: str


@dataclass(frozen=True)
class StatementResult:
    candidates: tuple[FactCandidate, ...]
    unmapped_labels: tuple[str, ...]
    rejections: tuple[str, ...]


# A rejection is FATAL (the document yields no facts at all) when the header, the declared context or the periods cannot be trusted; it is CELL-level when one
# row or column is unusable and the rest can still be read.
CELL_LEVEL = frozenset({"ROW_SHAPE_INVALID", "ROW_TOO_LONG", "AMOUNT_UNREADABLE", "NEGATIVE_MAGNITUDE", "PERIOD_KIND_MISMATCH", "DUPLICATE_ROW_CONFLICT", "RATIO_OUT_OF_RANGE"})
MAX_ROW = 560
DOC_PERIOD = {"QUARTERLY": "QUARTER", "HALF_YEAR": "HALF_YEAR", "ANNUAL": "ANNUAL"}


def _read_header(view: str) -> tuple[dict[str, str], int, bool]:
    header: dict[str, str] = {}
    offset = 0
    duplicate = False
    for line in view.splitlines(keepends=True):
        match = _HEADER.match(line.rstrip("\r\n"))
        if not match:
            break
        duplicate = duplicate or match.group(1) in header
        header[match.group(1)] = match.group(2).strip()
        offset += len(line)
    return header, offset, duplicate


def parse_columns(text: str) -> dict[str, Period]:
    columns: dict[str, Period] = {}
    for part in (chunk.strip() for chunk in text.split(";") if chunk.strip()):
        match = _PERIOD.match(part)
        if not match or match.group(1) in columns:
            raise StatementFormatError("PERIODS_MALFORMED")
        try:
            columns[match.group(1)] = Period(date.fromisoformat(match.group(2)), date.fromisoformat(match.group(3)), PeriodType(match.group(4)))
        except (ValueError, PeriodError):
            raise StatementFormatError("PERIOD_INVALID") from None
    if not columns:
        raise StatementFormatError("PERIODS_MALFORMED")
    return columns


def extract_statement(view: str, context: StatementContext, sector: SectorClass, *, reference_date: date | None = None, allow_derived: bool = True) -> StatementResult:
    """``reference_date`` is the exchange-local date the document was published (or retrieved); no column may end after it."""
    rejections: list[str] = []
    try:
        header, body_offset, duplicate = _read_header(view)
        if duplicate:
            return StatementResult((), (), ("HEADER_DUPLICATE_KEY",))                       # the last of two UNIT lines must not silently win
        if header.get("STATEMENT-FORMAT") != "v1" or not {"BASIS", "CURRENCY", "UNIT", "AUDIT", "PERIODS"} <= header.keys():
            return StatementResult((), (), ("FORMAT_NOT_RECOGNISED",))
        columns = parse_columns(header["PERIODS"])
        scale = Scale(header["UNIT"])
    except (StatementFormatError, ValueError) as exc:
        return StatementResult((), (), (getattr(exc, "code", "HEADER_INVALID"),))
    basis, currency, audit = header["BASIS"].upper(), header["CURRENCY"].upper(), header["AUDIT"].upper()
    if basis not in (Scope.CONSOLIDATED.value, Scope.STANDALONE.value) or audit not in AUDIT or not re.fullmatch(r"[A-Z]{3}", currency):
        return StatementResult((), (), ("HEADER_INVALID",))
    # The declared P10 context and the text must agree; a mismatch is reported, never resolved by choosing one.
    if context.scope is not Scope.UNKNOWN and context.scope.value != basis:
        rejections.append("SCOPE_CONFLICT")
    if context.currency is not None and context.currency != currency:
        rejections.append("CURRENCY_CONFLICT")
    if context.unit_scale.value not in ("UNKNOWN", scale.value):
        rejections.append("UNIT_CONFLICT")
    current = columns.get("c1")
    if current is None or current.end != context.period_end:
        rejections.append("PERIOD_CONFLICT")
    elif DOC_PERIOD.get(context.period_type.value) not in (None, current.period_type.value) and current.period_type is not PeriodType.POINT:
        rejections.append("PERIOD_TYPE_CONFLICT")                                         # a quarterly text under an annual context (or the reverse)
    if context.audited is not None and context.audited != (audit == "AUDITED"):
        rejections.append("AUDIT_CONFLICT")
    if sector is SectorClass.UNKNOWN:
        rejections.append("SECTOR_CLASS_UNKNOWN")
    for name, period in columns.items():
        if current is not None and period.end > current.end:
            rejections.append("COLUMN_ORDER")                                             # a comparative cannot be later than the current period
        if reference_date is not None and period.end > reference_date:
            rejections.append("PERIOD_AFTER_PUBLICATION")                                 # no column can describe a period that had not ended when the document appeared
    if rejections:
        return StatementResult((), (), tuple(dict.fromkeys(rejections)))

    candidates: list[FactCandidate] = []
    unmapped: list[str] = []
    seen: dict[tuple[str, str], FactCandidate] = {}
    conflicting: set[tuple[str, str]] = set()
    position = body_offset
    for line in view[body_offset:].splitlines(keepends=True):
        line_start, line_end = position, position + len(line.rstrip("\r\n"))
        position += len(line)
        if "|" not in line:
            continue
        if line_end - line_start > MAX_ROW:
            rejections.append("ROW_TOO_LONG")                                             # a span is a passage, not a document
            continue
        cells = [cell.strip() for cell in line.rstrip("\r\n").split("|")]
        label, values = clean_label(cells[0]), cells[1:]
        if len(values) != len(columns) or not label:
            rejections.append("ROW_SHAPE_INVALID")
            continue
        concept_id = map_label(label, sector)
        if concept_id is None:
            unmapped.append(label[:120])
            continue
        concept = CONCEPTS[concept_id]
        for (column, period), token in zip(columns.items(), values):
            lowered = token.lower()
            if lowered in NOT_REPORTED_TOKENS:
                state, reported, base = "NOT_REPORTED", None, None
            elif lowered in NOT_APPLICABLE_TOKENS:
                state, reported, base = "NOT_APPLICABLE", None, None
            else:
                try:
                    amount = Decimal("0") if lowered in ZERO_TOKENS else parse_amount(token)
                except UnitError:
                    rejections.append("AMOUNT_UNREADABLE")
                    continue
                if concept_id == "capex" and amount < 0:
                    amount = -amount                                                      # capital expenditure is shown as an outflow in brackets; the fact is the magnitude
                if concept.positive_only and amount < 0:
                    rejections.append("NEGATIVE_MAGNITUDE")
                    continue
                if concept.max_value is not None and amount > concept.max_value:
                    rejections.append("RATIO_OUT_OF_RANGE")
                    continue
                # A ratio is a pure number as reported (percent points); only money is scaled by the statement's unit.
                state, reported, base = "REPORTED", canonical(amount), canonical(amount if concept.kind.value == "RATIO" else to_base(amount, scale))
            if concept.kind.value != "RATIO" and (concept.kind.value == "STOCK") != (period.period_type is PeriodType.POINT):
                rejections.append("PERIOD_KIND_MISMATCH")      # a balance needs a balance-sheet date and a flow needs a period
                continue
            span = make_span(view, line_start, line_end)
            ratio = concept.kind.value == "RATIO"
            candidate = FactCandidate(concept_id, period, basis, None if ratio else currency, None if ratio else scale, state, reported, base, label, audit if column == "c1" else "NOT_STATED",
                                      "REPORTED", (), span, column)
            key = (concept_id, period.key())
            if key in seen:
                if (seen[key].value_state, seen[key].value_base) != (state, base):
                    conflicting.add(key)
                continue
            seen[key] = candidate
            candidates.append(candidate)
    candidates = [c for c in candidates if (c.concept, c.period.key()) not in conflicting]
    if conflicting:
        rejections.append("DUPLICATE_ROW_CONFLICT")
    if allow_derived:
        candidates.extend(_derive_free_cash_flow(candidates, sector))
    return StatementResult(tuple(candidates), tuple(unmapped), tuple(dict.fromkeys(rejections)))


def clean_label(raw: str) -> str:
    return "".join(ch for ch in raw if unicodedata.category(ch) != "Cf").strip()


def _derive_free_cash_flow(candidates: list[FactCandidate], sector: SectorClass) -> list[FactCandidate]:
    """FCF = operating cash flow - capex, only when both are REPORTED for the same period/scope and FCF itself was not reported. Both operands come from
    THIS document; the service re-checks them against the latest known operand values before serving the figure."""
    if not CONCEPTS["free_cash_flow"].applicable(sector):
        return []
    by_key = {(c.concept, c.period.key()): c for c in candidates}
    derived: list[FactCandidate] = []
    for (concept, period_key), ocf in list(by_key.items()):
        capex = by_key.get(("capex", period_key))
        if concept != "operating_cash_flow" or capex is None or ("free_cash_flow", period_key) in by_key:
            continue
        if ocf.value_state != "REPORTED" or capex.value_state != "REPORTED":
            continue
        reported = Decimal(ocf.value_reported) - Decimal(capex.value_reported)
        base = Decimal(ocf.value_base) - Decimal(capex.value_base)
        derived.append(FactCandidate("free_cash_flow", ocf.period, ocf.consolidation, ocf.currency, ocf.scale, "DERIVED", canonical(reported), canonical(base),
                                     "Free cash flow (derived)", ocf.audit_status, "DERIVED", (("operating_cash_flow", ocf.value_base), ("capex", capex.value_base)), ocf.span, ocf.column))
    return derived
