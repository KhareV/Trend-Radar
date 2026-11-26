"""Links documents to P01 identities from EXPLICIT identifiers only.

The registry is P01's: this module reads it and never creates, merges or edits an identity. A company name never
resolves anything, an ambiguous match is recorded as ambiguous (never picked), and one document may reference many
issuers. A PROVISIONAL identity yields a PROVISIONAL link; a CONFLICTED one yields no identity at all. Every
identity record must be valid on the document's exchange-local date AND already known to this system.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from app.context.documents import IssuerLink, RefKind, Resolution
from app.data.identity import IdentityRegistry, IdentityState, require_utc

_ALIAS_PROVIDER = {RefKind.NSE_SYMBOL: "NSE", RefKind.BSE_CODE: "BSE"}


def _state(*states: IdentityState) -> Resolution | None:
    if any(state is IdentityState.CONFLICTED for state in states):
        return None
    return Resolution.RESOLVED if all(state is IdentityState.VERIFIED for state in states) else Resolution.PROVISIONAL


def _link(kind: RefKind, value: str, resolution: Resolution, **fields: str | None) -> IssuerLink:
    return IssuerLink(kind, value, resolution, **fields)


def _valid(record, on: date, known_at: datetime) -> bool:
    """Validity interval and knowledge time, for any P01 record that carries them (issuers' interval is optional)."""
    start, end = getattr(record, "valid_from", None), getattr(record, "valid_to", None)
    known = getattr(record, "known_at", None)
    return (start is None or start <= on) and (end is None or on < end) and (known is None or known <= known_at)


def resolve_ref(registry: IdentityRegistry | None, kind: RefKind, value: str, *, on: date, known_at: datetime) -> IssuerLink:
    require_utc(known_at)
    if kind is RefKind.COMPANY_NAME:
        return _link(kind, value, Resolution.UNRESOLVED, note="NAME_ONLY_NEVER_RESOLVES")
    if registry is None:
        return _link(kind, value, Resolution.UNRESOLVED, note="NO_IDENTITY_REGISTRY")

    if kind is RefKind.ISIN:
        matches = [i for i in registry.instruments.values() if i.isin == value and _valid(i, on, known_at)]
        if len(matches) > 1:
            return _link(kind, value, Resolution.AMBIGUOUS, note="MULTIPLE_INSTRUMENTS")
        if not matches:
            return _link(kind, value, Resolution.UNRESOLVED, note="NO_MATCH")
        instrument = matches[0]
        issuer = registry.issuers.get(instrument.issuer_id)
        if issuer is None or not _valid(issuer, on, known_at):
            return _link(kind, value, Resolution.UNRESOLVED, note="IDENTITY_NOT_VALID_ON_DATE")
        resolution = _state(instrument.identity_state, issuer.identity_state)
        if resolution is None:
            return _link(kind, value, Resolution.UNRESOLVED, note="IDENTITY_CONFLICTED_OR_MISSING")
        return _link(kind, value, resolution, issuer_id=instrument.issuer_id, instrument_id=instrument.instrument_id)

    if kind in _ALIAS_PROVIDER:
        listing_ids = {a.listing_id for a in registry.aliases if a.provider == _ALIAS_PROVIDER[kind] and a.code == value
                       and a.valid_from <= on and (a.valid_to is None or on < a.valid_to) and a.known_at <= known_at}
        if len(listing_ids) > 1:
            return _link(kind, value, Resolution.AMBIGUOUS, note="MULTIPLE_LISTINGS")
        if not listing_ids:
            return _link(kind, value, Resolution.UNRESOLVED, note="NO_MATCH")
        listing = registry.listings[next(iter(listing_ids))]
        instrument = registry.instruments.get(listing.instrument_id)
        issuer = registry.issuers.get(instrument.issuer_id) if instrument else None
        if instrument is None or issuer is None or not (_valid(listing, on, known_at) and _valid(instrument, on, known_at) and _valid(issuer, on, known_at)):
            return _link(kind, value, Resolution.UNRESOLVED, note="IDENTITY_NOT_VALID_ON_DATE")
        resolution = _state(instrument.identity_state, issuer.identity_state)
        if resolution is None:
            return _link(kind, value, Resolution.UNRESOLVED, note="IDENTITY_CONFLICTED_OR_MISSING")
        return _link(kind, value, resolution, issuer_id=issuer.issuer_id, instrument_id=instrument.instrument_id, listing_id=listing.listing_id)

    # CIN: matched only against explicit evidence recorded on the issuer
    issuers = [i for i in registry.issuers.values() if f"CIN:{value}" in i.source_refs and _valid(i, on, known_at)]
    if len(issuers) > 1:
        return _link(kind, value, Resolution.AMBIGUOUS, note="MULTIPLE_ISSUERS")
    if not issuers:
        return _link(kind, value, Resolution.UNRESOLVED, note="NO_MATCH")
    resolution = _state(issuers[0].identity_state)
    if resolution is None:
        return _link(kind, value, Resolution.UNRESOLVED, note="IDENTITY_CONFLICTED_OR_MISSING")
    return _link(kind, value, resolution, issuer_id=issuers[0].issuer_id)


def _succession_note(registry: IdentityRegistry, issuer_id: str | None, known_at: datetime) -> str | None:
    """A renamed or merged issuer keeps the identity valid when the document was written; a successor that is already effective today and was known to us is noted (informational; the link itself stays on the issuer valid at document time)."""
    later = sorted(link.successor_id for link in registry.successions if link.predecessor_id == issuer_id and link.known_at <= known_at and link.effective_from <= known_at.date())
    return f"ISSUER_SUCCEEDED_BY:{','.join(later)}" if later else None


def resolve_refs(registry: IdentityRegistry | None, refs: tuple[tuple[RefKind, str], ...], *, on: date, known_at: datetime) -> tuple[IssuerLink, ...]:
    out: list[IssuerLink] = []
    seen: set[tuple[RefKind, str]] = set()
    for kind, value in refs:
        if (kind, value) in seen:
            continue
        seen.add((kind, value))
        link = resolve_ref(registry, kind, value, on=on, known_at=known_at)
        note = _succession_note(registry, link.issuer_id, known_at) if registry is not None and link.issuer_id else None
        out.append(replace(link, note=note) if note else link)
    return tuple(out)


def link_flags(links: tuple[IssuerLink, ...]) -> list[str]:
    """Document flags that summarise how completely its references were matched."""
    identified = [link for link in links if link.resolution in (Resolution.RESOLVED, Resolution.PROVISIONAL)]
    flags: list[str] = []
    if not identified:
        flags.append("ISSUER_UNRESOLVED")
    elif any(link.resolution in (Resolution.UNRESOLVED, Resolution.AMBIGUOUS) and link.ref_kind is not RefKind.COMPANY_NAME for link in links):
        flags.append("ISSUER_PARTIALLY_RESOLVED")             # some explicit identifiers matched and others did not
    if len({link.issuer_id for link in identified}) > 1:
        flags.append("MULTI_ISSUER")
    return flags
