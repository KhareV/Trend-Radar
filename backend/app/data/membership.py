"""Effective-dated universe revisions and exhaustive, accountable CSV imports.

Legacy CSV rows are evidence of local input, not verified index membership.
Provisional row identities never acquire public-display rights by importing.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re

from app.data.identity import stable_id, require_utc, valid_interval, valid_isin


@dataclass(frozen=True)
class UniverseRevision:
    universe_id: str
    revision_id: str
    source_id: str
    effective_session_date: date
    available_at: datetime
    membership_digest: str
    rights_id: str | None

    def __post_init__(self) -> None:
        require_utc(self.available_at)
        if not self.universe_id or not self.source_id or not self.revision_id:
            raise ValueError("universe/revision/source ID required")
        if not re.fullmatch(r"[0-9a-f]{64}", self.membership_digest):
            raise ValueError("SHA256 digest required")


@dataclass(frozen=True)
class MembershipInterval:
    revision_id: str
    listing_id: str
    issuer_id: str
    instrument_id: str
    legacy_ticker: str | None
    valid_from: date
    valid_to: date | None
    known_at: datetime
    identity_state: str
    source_row: int

    def __post_init__(self) -> None:
        valid_interval(self.valid_from, self.valid_to)
        require_utc(self.known_at)
        if self.identity_state not in {"VERIFIED", "PROVISIONAL"}:
            raise ValueError("membership cannot link conflicted identity")


@dataclass(frozen=True)
class RowDisposition:
    row_number: int
    symbol: str | None
    disposition: str
    reason: str
    listing_id: str | None
    source_name: str | None = None
    source_isin: str | None = None
    exchange: str | None = None
    series: str | None = None


@dataclass(frozen=True)
class UniverseImport:
    revision: UniverseRevision
    memberships: tuple[MembershipInterval, ...]
    dispositions: tuple[RowDisposition, ...]

    @property
    def counts(self) -> dict[str, int]:
        values = [d.disposition for d in self.dispositions]
        return {"input": len(values), "included": len(self.memberships),
                "verified": values.count("VERIFIED"),
                "provisional": values.count("PROVISIONAL"),
                "conflicted": values.count("CONFLICTED"),
                "excluded": values.count("EXCLUDED")}

    def query(self, *, session_date: date, as_known_at: datetime,
              offset: int = 0, limit: int | None = None) -> dict:
        require_utc(as_known_at)
        if offset < 0 or (limit is not None and limit < 0):
            raise ValueError("nonnegative offset and limit required")
        if self.revision.available_at > as_known_at or self.revision.effective_session_date > session_date:
            return {"status": "UNAVAILABLE_AT_AS_OF", "total": 0, "items": [],
                    "counts": self.counts, "revision_id": self.revision.revision_id}
        rows = [m for m in self.memberships if m.valid_from <= session_date
                and (m.valid_to is None or session_date < m.valid_to) and m.known_at <= as_known_at]
        rows.sort(key=lambda m: (m.legacy_ticker or "", m.listing_id, m.source_row))
        sliced = rows[offset:] if limit is None else rows[offset:offset + limit]
        return {"status": "PROVISIONAL_INPUT", "total": len(rows),
                "items": [{"listing_id": m.listing_id, "issuer_id": m.issuer_id,
                           "instrument_id": m.instrument_id, "legacy_ticker": m.legacy_ticker,
                           "identity_state": m.identity_state, "source_row": m.source_row}
                          for m in sliced], "counts": self.counts,
                "revision_id": self.revision.revision_id}

    def legacy_tickers(self, *, session_date: date, as_known_at: datetime) -> list[str]:
        """Compatibility translation; old /api routes remain unchanged."""
        return [item["legacy_ticker"] for item in self.query(
            session_date=session_date, as_known_at=as_known_at)["items"]
            if item["legacy_ticker"] is not None]


class UniverseCatalog:
    """Select the latest revision that was actually knowable at the research instant."""

    def __init__(self, revisions: tuple[UniverseImport, ...] = ()) -> None:
        self.revisions = revisions
        identifiers = [u.revision.revision_id for u in revisions]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("duplicate universe revision")

    def query(self, *, session_date: date, as_known_at: datetime,
              offset: int = 0, limit: int | None = None) -> dict:
        require_utc(as_known_at)
        eligible = [u for u in self.revisions if u.revision.effective_session_date <= session_date
                    and u.revision.available_at <= as_known_at]
        if not eligible:
            return {"status": "UNAVAILABLE_AT_AS_OF", "total": 0, "items": [],
                    "revision_id": None}
        eligible.sort(key=lambda u: (u.revision.effective_session_date,
                                     u.revision.available_at, u.revision.revision_id), reverse=True)
        winner = eligible[0]
        if len(eligible) > 1 and (eligible[1].revision.effective_session_date,
                                  eligible[1].revision.available_at) == (
                                  winner.revision.effective_session_date,
                                  winner.revision.available_at) and (
                                  eligible[1].revision.membership_digest != winner.revision.membership_digest):
            return {"status": "CONFLICTED_REVISION", "total": 0, "items": [],
                    "revision_id": None}
        return winner.query(session_date=session_date, as_known_at=as_known_at,
                            offset=offset, limit=limit)


_SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9&._-]{0,39}")


def import_legacy_csv(text: str, *, source_id: str, universe_id: str,
                      effective_session_date: date, available_at: datetime,
                      rights_id: str | None = None,
                      expected_isin_country: str = "IN") -> UniverseImport:
    """Quarantine uncertainty and account for every input data row.

    Limits protect against accidental massive/corrupt input. Conflicting rows
    remain in dispositions and never enter active membership.
    """
    require_utc(available_at)
    if not re.fullmatch(r"[A-Z]{2}", expected_isin_country):
        raise ValueError("two-letter expected ISIN country required")
    if len(text.encode("utf-8")) > 5_000_000:
        raise ValueError("CSV exceeds 5 MB import limit")
    reader = csv.DictReader(StringIO(text))
    if reader.fieldnames is None or not {"Symbol", "Company Name"}.issubset(reader.fieldnames):
        raise ValueError("Symbol and Company Name CSV columns required")
    rows = list(reader)
    if len(rows) > 20_000:
        raise ValueError("CSV exceeds 20,000 row limit")
    canonical = json.dumps(rows, sort_keys=True, separators=(",", ":"))
    digest = sha256(canonical.encode()).hexdigest()
    revision_key = f"{universe_id}:{effective_session_date.isoformat()}:{available_at.isoformat()}:{digest}"
    revision = UniverseRevision(universe_id, stable_id("rev", source_id, revision_key), source_id,
                                effective_session_date, available_at, digest, rights_id)
    memberships: list[MembershipInterval] = []
    dispositions: list[RowDisposition] = []
    seen_symbols: set[tuple[str, str, str]] = set()
    seen_isins: dict[str, tuple[str, str, str]] = {}
    for number, row in enumerate(rows, 2):
        symbol = (row.get("Symbol") or "").strip().upper()
        name = (row.get("Company Name") or "").strip()
        isin = (row.get("ISIN Code") or "").strip().upper()
        exchange = (row.get("Exchange") or "NSE").strip().upper()
        series = (row.get("Series") or "EQ").strip().upper()
        reason = ""
        if None in row:
            reason = "EXTRA_CSV_FIELDS"
        elif not symbol or not name:
            reason = "MISSING_SYMBOL_OR_NAME"
        elif not _SYMBOL.fullmatch(symbol):
            reason = "INVALID_SYMBOL"
        elif exchange not in {"NSE", "BSE"} or not re.fullmatch(r"[A-Z0-9]{1,4}", series):
            reason = "INVALID_EXCHANGE_OR_SERIES"
        elif isin and not isin.startswith(expected_isin_country):
            reason = "ISIN_COUNTRY_MISMATCH"
        elif isin and not valid_isin(isin):
            reason = "INVALID_ISIN"
        elif (symbol, exchange, series) in seen_symbols:
            reason = "DUPLICATE_SYMBOL_EXCHANGE_SERIES"
        elif isin and isin in seen_isins and seen_isins[isin] != (symbol, exchange, series):
            reason = "AMBIGUOUS_ISIN_REQUIRES_VERIFIED_MAPPING"
        if reason:
            dispositions.append(RowDisposition(number, symbol or None, "CONFLICTED", reason, None,
                                                name or None, isin or None, exchange, series))
            continue
        seen_symbols.add((symbol, exchange, series))
        if isin:
            seen_isins[isin] = (symbol, exchange, series)
        # The CSV does not prove issuer equivalence; IDs are per source listing.
        key = f"{exchange}:{series}:{symbol}"
        issuer_id = stable_id("iss", source_id, key)
        instrument_id = stable_id("ins", source_id, key)
        listing_id = stable_id("lst", source_id, key)
        memberships.append(MembershipInterval(revision.revision_id, listing_id,
                           issuer_id, instrument_id,
                           f"{symbol}.NS" if exchange == "NSE" else None,
                           effective_session_date, None, available_at, "PROVISIONAL", number))
        dispositions.append(RowDisposition(number, symbol, "PROVISIONAL",
                                            "LOCAL_CSV_UNVERIFIED_MEMBERSHIP", listing_id,
                                            name, isin or None, exchange, series))
    return UniverseImport(revision, tuple(memberships), tuple(dispositions))


def import_legacy_file(path: Path, **kwargs) -> UniverseImport:
    return import_legacy_csv(path.read_text(encoding="utf-8-sig"), **kwargs)
