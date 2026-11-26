"""P01 issuer -> instrument -> exchange listing identity, independent of v1 ticker keys.

A name, symbol, or unverified ISIN is never enough to merge two issuers.
Intervals are [valid_from, valid_to); knowledge is an aware UTC instant.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from hashlib import sha256
import re


class IdentityConflict(ValueError):
    """An identity mapping needs human/source review."""


class IdentityState(str, Enum):
    VERIFIED = "VERIFIED"
    PROVISIONAL = "PROVISIONAL"
    CONFLICTED = "CONFLICTED"


class MarketStatus(str, Enum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    DELISTED = "DELISTED"
    UNKNOWN = "UNKNOWN"


def stable_id(kind: str, source_id: str, source_key: str) -> str:
    if kind not in {"iss", "ins", "lst", "rev"} or not source_id or not source_key:
        raise ValueError("kind, source_id and source_key are required")
    digest = sha256(f"{kind}\x1f{source_id}\x1f{source_key}".encode()).hexdigest()[:24]
    return f"{kind}_{digest}"


def require_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("aware UTC instant required")
    if value.utcoffset().total_seconds() != 0:
        raise ValueError("UTC offset required")
    return value.astimezone(timezone.utc)


def valid_interval(start: date, end: date | None) -> None:
    if end is not None and end <= start:
        raise ValueError("valid_to must follow valid_from")


def valid_isin(value: str) -> bool:
    """ISO 6166 shape and expanded-character Luhn check digit."""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", value):
        return False
    expanded = "".join(str(int(char, 36)) if char.isalpha() else char for char in value)
    digits = [int(char) for char in expanded[::-1]]
    return sum(digit if index % 2 == 0 else sum(divmod(digit * 2, 10))
               for index, digit in enumerate(digits)) % 10 == 0


@dataclass(frozen=True)
class Issuer:
    issuer_id: str
    legal_name: str
    source_refs: tuple[str, ...]
    identity_state: IdentityState
    valid_from: date | None = None
    valid_to: date | None = None
    known_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.issuer_id or not self.legal_name.strip():
            raise ValueError("issuer ID and legal name required")
        if self.identity_state == IdentityState.VERIFIED and not self.source_refs:
            raise ValueError("verified issuer requires source evidence")
        if self.valid_from is not None:
            valid_interval(self.valid_from, self.valid_to)
        elif self.valid_to is not None:
            raise ValueError("valid_to requires valid_from")
        if self.known_at is not None:
            require_utc(self.known_at)


@dataclass(frozen=True)
class Instrument:
    instrument_id: str
    issuer_id: str
    isin: str | None
    class_name: str
    currency: str
    valid_from: date
    valid_to: date | None = None
    identity_state: IdentityState = IdentityState.PROVISIONAL
    source_refs: tuple[str, ...] = ()
    known_at: datetime | None = None

    def __post_init__(self) -> None:
        valid_interval(self.valid_from, self.valid_to)
        if not self.instrument_id or not self.issuer_id or not self.class_name:
            raise ValueError("instrument ID, issuer ID and class required")
        if self.isin and not valid_isin(self.isin):
            raise ValueError("invalid ISIN")
        if not re.fullmatch(r"[A-Z]{3}", self.currency):
            raise ValueError("ISO currency code required")
        if self.identity_state == IdentityState.VERIFIED and not self.source_refs:
            raise ValueError("verified instrument requires source evidence")
        if self.known_at is not None:
            require_utc(self.known_at)


@dataclass(frozen=True)
class Listing:
    listing_id: str
    instrument_id: str
    exchange: str
    series: str
    market_status: MarketStatus
    valid_from: date
    valid_to: date | None = None
    source_refs: tuple[str, ...] = ()
    known_at: datetime | None = None

    def __post_init__(self) -> None:
        valid_interval(self.valid_from, self.valid_to)
        if not self.listing_id or not self.instrument_id:
            raise ValueError("listing and instrument IDs required")
        if self.exchange not in {"NSE", "BSE"} or not re.fullmatch(r"[A-Z0-9]{1,4}", self.series):
            raise ValueError("invalid exchange or series")
        if self.known_at is not None:
            require_utc(self.known_at)


@dataclass(frozen=True)
class SymbolAlias:
    provider: str
    code: str
    listing_id: str
    valid_from: date
    valid_to: date | None
    known_at: datetime
    source_id: str

    def __post_init__(self) -> None:
        valid_interval(self.valid_from, self.valid_to)
        require_utc(self.known_at)
        if not self.provider or not self.code or not self.listing_id or not self.source_id:
            raise ValueError("alias provenance and identity required")
        if not re.fullmatch(r"[A-Za-z0-9.^_-]{1,40}", self.code):
            raise ValueError("invalid alias code")


@dataclass(frozen=True)
class IssuerSuccession:
    predecessor_id: str
    successor_id: str
    effective_from: date
    known_at: datetime
    source_id: str

    def __post_init__(self) -> None:
        require_utc(self.known_at)
        if self.predecessor_id == self.successor_id or not self.source_id:
            raise ValueError("succession needs distinct issuers and source")


def _overlap(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    return (a_to is None or b_from < a_to) and (b_to is None or a_from < b_to)


class IdentityRegistry:
    """Explicit links only; ambiguous aliases and ISIN ownership fail closed."""

    def __init__(self) -> None:
        self.issuers: dict[str, Issuer] = {}
        self.instruments: dict[str, Instrument] = {}
        self.listings: dict[str, Listing] = {}
        self.aliases: list[SymbolAlias] = []
        self.successions: list[IssuerSuccession] = []

    def add_issuer(self, issuer: Issuer) -> None:
        if issuer.issuer_id in self.issuers:
            raise IdentityConflict("duplicate issuer ID")
        self.issuers[issuer.issuer_id] = issuer

    def add_instrument(self, instrument: Instrument) -> None:
        if instrument.issuer_id not in self.issuers or instrument.instrument_id in self.instruments:
            raise IdentityConflict("unknown issuer or duplicate instrument ID")
        if instrument.isin and any(i.isin == instrument.isin and i.instrument_id != instrument.instrument_id
                                   for i in self.instruments.values()):
            raise IdentityConflict("ambiguous ISIN ownership")
        self.instruments[instrument.instrument_id] = instrument

    def add_listing(self, listing: Listing) -> None:
        if listing.instrument_id not in self.instruments or listing.listing_id in self.listings:
            raise IdentityConflict("unknown instrument or duplicate listing ID")
        for current in self.listings.values():
            if (current.instrument_id == listing.instrument_id and current.exchange == listing.exchange
                    and current.series == listing.series and _overlap(current.valid_from, current.valid_to,
                                                                       listing.valid_from, listing.valid_to)):
                raise IdentityConflict("overlapping instrument/exchange/series listing")
        self.listings[listing.listing_id] = listing

    def add_alias(self, alias: SymbolAlias) -> None:
        if alias.listing_id not in self.listings:
            raise IdentityConflict("unknown listing")
        if any(a.provider == alias.provider and a.code == alias.code and
               _overlap(a.valid_from, a.valid_to, alias.valid_from, alias.valid_to) for a in self.aliases):
            raise IdentityConflict("overlapping provider/code alias")
        self.aliases.append(alias)

    def add_succession(self, link: IssuerSuccession) -> None:
        if link.predecessor_id not in self.issuers or link.successor_id not in self.issuers:
            raise IdentityConflict("unknown successor or predecessor")
        self.successions.append(link)

    def resolve_legacy_ticker(self, ticker: str, session_date: date, as_known_at: datetime) -> str | None:
        require_utc(as_known_at)
        matches = [a.listing_id for a in self.aliases if a.provider == "yfinance"
                   and a.code == ticker and a.valid_from <= session_date
                   and (a.valid_to is None or session_date < a.valid_to)
                   and a.known_at <= as_known_at]
        if len(matches) > 1:
            raise IdentityConflict("ambiguous legacy ticker")
        return matches[0] if matches else None
