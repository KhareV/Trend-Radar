"""Canonical ``SourceDocument`` contract and the five distinct source-type contexts.

Clock semantics (all instants are aware UTC; dates are exchange-local calendar dates):

* ``event_date`` - the date of the underlying corporate or economic event, when the source says.
* ``published_at`` - when the *source* published it. ``None`` means unknown. It is never
  back-filled from a retrieval time: "we saw it on Tuesday" does not say when it was published.
* ``retrieved_at`` - this retrieval. ``first_seen_at`` - our first retrieval of the same item.
* ``available_at`` - when this system could first have used it. It can never precede
  ``first_seen_at``: a document we have not retrieved is not available to us.

Text is stored only where the rights decision permits; otherwise only authorised metadata
and a link are kept. Nothing here parses financial line items (that is P11) or draws
inferences from text (P12).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum
from hashlib import sha256
import re

from app.data.identity import require_utc

SCHEMA_VERSION = "P10_V1"
EXCHANGE_ZONE = "Asia/Kolkata"       # identity validity and calendar dates are exchange-local, not UTC
FUTURE_TOLERANCE = timedelta(minutes=5)
EARLIEST_PLAUSIBLE_PUBLICATION = datetime.fromisoformat("1990-01-01T00:00:00+00:00")


class SourceType(str, Enum):
    CORPORATE_FILING = "CORPORATE_FILING"
    FINANCIAL_STATEMENT = "FINANCIAL_STATEMENT"
    OWNERSHIP_GOVERNANCE = "OWNERSHIP_GOVERNANCE"
    OFFICIAL_MACRO = "OFFICIAL_MACRO"
    LICENSED_NEWS = "LICENSED_NEWS"


class DocumentState(str, Enum):
    RETAINED = "RETAINED"            # metadata and full text held (rights permit)
    METADATA_ONLY = "METADATA_ONLY"  # authorised metadata and link held; no text
    SUPERSEDED = "SUPERSEDED"        # an authorised newer revision exists; kept for audit
    DUPLICATE = "DUPLICATE"          # same bytes as an earlier document from the same source
    REVOKED = "REVOKED"              # rights withdrawn; tombstone only
    EXPIRED = "EXPIRED"              # retention ended; text purged


class TextState(str, Enum):
    HELD = "HELD"
    NOT_RETAINED_RIGHTS = "NOT_RETAINED_RIGHTS"
    PURGED_EXPIRED = "PURGED_EXPIRED"
    PURGED_REVOKED = "PURGED_REVOKED"


class Resolution(str, Enum):
    RESOLVED = "RESOLVED"          # explicit identifier matched a VERIFIED P01 identity
    PROVISIONAL = "PROVISIONAL"    # matched a PROVISIONAL P01 identity
    UNRESOLVED = "UNRESOLVED"      # no match; never guessed
    AMBIGUOUS = "AMBIGUOUS"        # more than one candidate; never guessed


class RefKind(str, Enum):
    ISIN = "ISIN"
    NSE_SYMBOL = "NSE_SYMBOL"
    BSE_CODE = "BSE_CODE"
    CIN = "CIN"
    COMPANY_NAME = "COMPANY_NAME"


_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-/]{0,127}$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_LANGUAGE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")


def document_id(source_id: str, source_item_id: str, revision_no: int) -> str:
    digest = sha256(f"doc\x1f{source_id}\x1f{source_item_id}\x1f{revision_no}".encode()).hexdigest()[:24]
    return f"doc_{digest}"


def safe_identifier(value: str) -> bool:
    """Source-supplied identifiers are opaque keys: no separators that could reach a path, no control characters."""
    return bool(_SAFE_ID.fullmatch(value)) and ".." not in value


# ---- type-specific context (retained as declared; never normalised here) --------------------
class Scope(str, Enum):
    CONSOLIDATED = "CONSOLIDATED"
    STANDALONE = "STANDALONE"
    UNKNOWN = "UNKNOWN"


class PeriodType(str, Enum):
    ANNUAL = "ANNUAL"
    HALF_YEAR = "HALF_YEAR"
    QUARTERLY = "QUARTERLY"
    OTHER = "OTHER"


class UnitScale(str, Enum):
    UNITS = "UNITS"
    THOUSANDS = "THOUSANDS"
    LAKHS = "LAKHS"
    MILLIONS = "MILLIONS"
    CRORES = "CRORES"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class FilingContext:
    filing_type: str                       # exchange category as declared, e.g. "Outcome of Board Meeting"
    announcement_category: str | None = None

    def __post_init__(self) -> None:
        if not self.filing_type.strip() or len(self.filing_type) > 200:
            raise ValueError("filing type required (<=200 characters)")


@dataclass(frozen=True)
class StatementContext:
    """What the reporting entity declared; P11 later parses line items. Unknown stays UNKNOWN, never defaulted."""
    fiscal_year: int
    period_type: PeriodType
    period_end: date
    scope: Scope
    filing_type: str
    currency: str | None
    unit_scale: UnitScale
    audited: bool | None = None
    original_tables_present: bool = False

    def __post_init__(self) -> None:
        if not 1990 <= self.fiscal_year <= 2100:
            raise ValueError("fiscal year out of range")
        if self.currency is not None and not _CURRENCY.fullmatch(self.currency):
            raise ValueError("ISO currency code required")
        if not self.filing_type.strip():
            raise ValueError("filing type required")

    @property
    def complete(self) -> bool:
        return self.scope is not Scope.UNKNOWN and self.currency is not None and self.unit_scale is not UnitScale.UNKNOWN


@dataclass(frozen=True)
class OwnershipContext:
    disclosure_type: str                   # e.g. SHAREHOLDING_PATTERN, PLEDGE, INSIDER_TRADE, BOARD_COMPOSITION
    as_of_date: date
    category: str | None = None

    def __post_init__(self) -> None:
        if not self.disclosure_type.strip() or len(self.disclosure_type) > 80:
            raise ValueError("ownership disclosure type required")


@dataclass(frozen=True)
class MacroContext:
    series_id: str
    reference_period: str                  # e.g. "2026-09", "2026-Q2" as the agency states it
    release_vintage: str                   # the release or revision label; a series can be revised
    agency: str
    unit: str | None = None
    frequency: str | None = None

    def __post_init__(self) -> None:
        if not safe_identifier(self.series_id) or not self.reference_period.strip() or not self.release_vintage.strip() or not self.agency.strip():
            raise ValueError("series, reference period, release vintage and agency required")


@dataclass(frozen=True)
class NewsContext:
    publisher: str
    license_ref: str                       # reference to the licence/agreement; a news item without one cannot be ingested

    def __post_init__(self) -> None:
        if not self.publisher.strip() or not self.license_ref.strip():
            raise ValueError("publisher and licence reference required")


Context = FilingContext | StatementContext | OwnershipContext | MacroContext | NewsContext
CONTEXT_FOR_TYPE: dict[SourceType, type] = {
    SourceType.CORPORATE_FILING: FilingContext, SourceType.FINANCIAL_STATEMENT: StatementContext,
    SourceType.OWNERSHIP_GOVERNANCE: OwnershipContext, SourceType.OFFICIAL_MACRO: MacroContext,
    SourceType.LICENSED_NEWS: NewsContext,
}


@dataclass(frozen=True)
class IssuerLink:
    ref_kind: RefKind
    ref_value: str
    resolution: Resolution
    issuer_id: str | None = None
    instrument_id: str | None = None
    listing_id: str | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        if not self.ref_value.strip() or len(self.ref_value) > 200:
            raise ValueError("reference value required")
        if self.resolution in (Resolution.RESOLVED, Resolution.PROVISIONAL) and not self.issuer_id:
            raise ValueError("a resolved link needs an issuer ID")
        if self.resolution in (Resolution.UNRESOLVED, Resolution.AMBIGUOUS) and (self.issuer_id or self.instrument_id or self.listing_id):
            raise ValueError("an unresolved or ambiguous link cannot carry identity")
        if self.ref_kind is RefKind.COMPANY_NAME and self.resolution is Resolution.RESOLVED:
            raise ValueError("a company name alone never resolves an identity")


@dataclass(frozen=True)
class SourceDocument:
    source_id: str
    source_item_id: str
    revision_no: int
    source_type: SourceType
    retrieved_at: datetime
    first_seen_at: datetime
    available_at: datetime
    rights_id: str
    state: DocumentState
    text_state: TextState
    context: Context
    source_url: str | None = None
    title: str | None = None
    content_hash: str | None = None
    size_bytes: int | None = None
    mime: str | None = None
    language: str | None = None
    issuer_links: tuple[IssuerLink, ...] = ()
    event_date: date | None = None
    published_at: datetime | None = None
    retention_until: datetime | None = None
    revoked_at: datetime | None = None
    revision_of: str | None = None
    duplicate_of: str | None = None
    excerpt: str | None = None
    flags: tuple[str, ...] = ()
    rights_mode: str = "SYNTHETIC_ONLY"

    def __post_init__(self) -> None:
        if not safe_identifier(self.source_id) or not safe_identifier(self.source_item_id) or self.revision_no < 1:
            raise ValueError("safe source and item identifiers and a revision number are required")
        if self.rights_mode != "SYNTHETIC_ONLY":
            raise ValueError("this phase holds fixture rights only")
        if not self.rights_id:
            raise ValueError("a governing rights decision is required")
        for value in (self.retrieved_at, self.first_seen_at, self.available_at, self.published_at, self.retention_until, self.revoked_at):
            if value is not None:
                require_utc(value)
        if not self.first_seen_at <= self.retrieved_at:
            raise ValueError("first_seen_at cannot follow this retrieval")
        if self.available_at < self.first_seen_at:
            raise ValueError("availability cannot precede first retrieval")
        if self.published_at is not None:
            if self.published_at > self.available_at + FUTURE_TOLERANCE:
                raise ValueError("publication cannot be later than availability")
            if self.published_at < EARLIEST_PLAUSIBLE_PUBLICATION:
                raise ValueError("implausible publication date")
        if not isinstance(self.context, CONTEXT_FOR_TYPE[self.source_type]):
            raise ValueError("context does not match the source type")
        if self.content_hash is not None and not _HASH.fullmatch(self.content_hash):
            raise ValueError("SHA-256 hex content hash required")
        if self.size_bytes is not None and self.size_bytes < 0:
            raise ValueError("size cannot be negative")
        if self.language is not None and not _LANGUAGE.fullmatch(self.language):
            raise ValueError("language tag required")
        if self.state is DocumentState.RETAINED and (self.text_state is not TextState.HELD or self.content_hash is None):
            raise ValueError("a retained document holds hashed text")
        if self.text_state is TextState.HELD and self.state not in (DocumentState.RETAINED, DocumentState.SUPERSEDED, DocumentState.DUPLICATE):
            raise ValueError("held text requires a live, superseded or duplicate document")
        if self.state is DocumentState.METADATA_ONLY and self.text_state is TextState.HELD:
            raise ValueError("metadata-only documents hold no text")
        if self.state is DocumentState.REVOKED and (self.revoked_at is None or self.text_state is not TextState.PURGED_REVOKED):
            raise ValueError("a revoked document needs a revocation time and purged text")
        if self.state is DocumentState.EXPIRED and self.text_state is not TextState.PURGED_EXPIRED:
            raise ValueError("an expired document has purged text")
        if self.state is DocumentState.DUPLICATE and not self.duplicate_of:
            raise ValueError("a duplicate references its canonical document")
        if self.excerpt is not None and (len(self.excerpt) > 400 or self.text_state is not TextState.HELD):
            raise ValueError("an excerpt is short and exists only while text is held")
        if self.source_type is SourceType.FINANCIAL_STATEMENT:
            statement = self.context
            assert isinstance(statement, StatementContext)
            if not statement.complete and "STATEMENT_CONTEXT_INCOMPLETE" not in self.flags:
                raise ValueError("an incomplete statement context must be flagged")

    @property
    def document_id(self) -> str:
        return document_id(self.source_id, self.source_item_id, self.revision_no)

    @property
    def live(self) -> bool:
        return self.state in (DocumentState.RETAINED, DocumentState.METADATA_ONLY)


def parse_instant(raw: str, *, declared_zone: str | None = None) -> datetime:
    """Parse a source timestamp. A naive value is accepted only with a declared source zone; nothing is assumed."""
    from zoneinfo import ZoneInfo
    if not isinstance(raw, str) or not 10 <= len(raw) <= 40:
        raise ValueError("MALFORMED_DATE")
    try:
        value = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except (ValueError, OverflowError) as exc:
        raise ValueError("MALFORMED_DATE") from exc
    if value.tzinfo is None:
        if declared_zone is None:
            raise ValueError("NAIVE_TIMESTAMP")
        try:
            zone = ZoneInfo(declared_zone)
        except Exception as exc:
            raise ValueError("MALFORMED_DATE") from exc
        early, late = value.replace(tzinfo=zone, fold=0), value.replace(tzinfo=zone, fold=1)
        utc = __import__("datetime").timezone.utc
        if early.utcoffset() != late.utcoffset() or early.astimezone(utc).astimezone(zone).replace(tzinfo=None) != value:
            raise ValueError("AMBIGUOUS_LOCAL_TIME")          # a repeated or skipped wall-clock time (DST transition): nothing is assumed
        value = early
    try:
        return value.astimezone(__import__("datetime").timezone.utc)
    except OverflowError as exc:                         # e.g. year 9999 with a negative offset
        raise ValueError("MALFORMED_DATE") from exc


def parse_event_date(raw: str) -> date:
    if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise ValueError("MALFORMED_DATE")
    try:
        value = date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError("MALFORMED_DATE") from exc
    if not 1990 <= value.year <= 2100:
        raise ValueError("IMPLAUSIBLE_PAST_DATE")
    return value


def local_date(instant: datetime) -> date:
    """The exchange-local calendar date of an aware instant (a filing at 00:30 IST on 1 April is dated 1 April, not 31 March)."""
    from zoneinfo import ZoneInfo
    return instant.astimezone(ZoneInfo(EXCHANGE_ZONE)).date()
