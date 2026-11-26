"""Entity resolution for events and claims against the P01 registry, with four explicit outcomes.

RESOLVED, AMBIGUOUS, UNLINKED and CONFLICTED are all first-class results. An official identifier is evaluated at the event's own availability
instant (effective-dated aliases, knowledge time); a company name alone is never enough, and homonyms are reported as ambiguous rather than
resolved to the most popular ticker. The unit of resolution is the ISSUER: two exchange listings of one equity make one participant, not two.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
import re
from typing import Mapping

from app.context.documents import RefKind, Resolution, local_date
from app.context.identity_link import resolve_ref
from app.data.identity import IdentityRegistry, IdentityState, require_utc


class LinkStatus(str, Enum):
    RESOLVED = "RESOLVED"
    AMBIGUOUS = "AMBIGUOUS"
    UNLINKED = "UNLINKED"
    CONFLICTED = "CONFLICTED"


@dataclass(frozen=True)
class Mention:
    """One company as named in a document. Identifiers bound to the SAME mention are expected to agree; a mismatch is a conflict."""
    name: str | None = None
    identifiers: tuple[tuple[RefKind, str], ...] = ()
    source_domain: str | None = None
    role: str = "MENTIONED"                       # SUBJECT | COUNTERPARTY | MENTIONED

    @property
    def display(self) -> str:
        return (self.name or ", ".join(f"{k.value}:{v}" for k, v in self.identifiers) or "unnamed")[:200]


@dataclass(frozen=True)
class EntityLink:
    mention: str
    status: LinkStatus
    issuer_id: str | None
    instrument_ids: tuple[str, ...]
    listing_ids: tuple[str, ...]
    basis: str
    valid_at: datetime
    candidates: tuple[str, ...] = ()
    role: str = "MENTIONED"
    provisional: bool = False

    def __post_init__(self) -> None:
        require_utc(self.valid_at)
        if (self.status is LinkStatus.RESOLVED) != (self.issuer_id is not None):
            raise ValueError("only a resolved link carries an issuer")
        if self.status in (LinkStatus.UNLINKED, LinkStatus.CONFLICTED, LinkStatus.AMBIGUOUS) and (self.instrument_ids or self.listing_ids):
            raise ValueError("an unresolved link carries no instruments or listings")


def _name_key(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", name.lower()).replace(" limited", "").replace(" ltd", "").split())


class EntityResolver:
    def __init__(self, registry: IdentityRegistry, official_domains: Mapping[str, frozenset[str]] | None = None):
        self.registry = registry
        self.official_domains = dict(official_domains or {})

    def resolve(self, mention: Mention, *, available_at: datetime, reference: date | None = None) -> EntityLink:
        """Identifiers are judged on ``reference`` (the exchange-local date the event refers to, else the availability date) and only against what this
        system already knew at ``available_at``. Judging a re-ingested historical filing at today's date would mis-resolve a symbol that has since changed."""
        at = require_utc(available_at)
        on = reference or local_date(at)
        identified: dict[str, list] = {}
        saw_ambiguous = False
        provisional = False
        for kind, value in mention.identifiers:
            link = resolve_ref(self.registry, kind, value, on=on, known_at=at)
            if link.resolution in (Resolution.RESOLVED, Resolution.PROVISIONAL):
                identified.setdefault(link.issuer_id, []).append(link)
                provisional = provisional or link.resolution is Resolution.PROVISIONAL
            elif link.resolution is Resolution.AMBIGUOUS:
                saw_ambiguous = True
        if len(identified) > 1:
            return EntityLink(mention.display, LinkStatus.CONFLICTED, None, (), (), "IDENTIFIER_DISAGREEMENT", at, tuple(sorted(identified)), mention.role)
        if identified:
            issuer_id, links = next(iter(identified.items()))
            registered = self.registry.issuers.get(issuer_id)
            if mention.name and registered is not None and _name_key(mention.name) != _name_key(registered.legal_name):
                # a name that disagrees with the identifier it is printed beside ("Zeta Holdings (NSE: ALPHA)") is a conflict, not a match
                return EntityLink(mention.display, LinkStatus.CONFLICTED, None, (), (), "NAME_IDENTIFIER_DISAGREEMENT", at, (issuer_id,), mention.role)
            instruments, listings = self._instruments_and_listings(issuer_id, links, on, at)
            return EntityLink(mention.display, LinkStatus.RESOLVED, issuer_id, instruments, listings, "OFFICIAL_IDENTIFIER" + ("_PROVISIONAL_IDENTITY" if provisional else ""),
                              at, (), mention.role, provisional)
        if saw_ambiguous:
            return EntityLink(mention.display, LinkStatus.AMBIGUOUS, None, (), (), "IDENTIFIER_AMBIGUOUS", at, (), mention.role)
        return self._by_name(mention, on, at)

    def _instruments_and_listings(self, issuer_id: str, links: list, on: date, at: datetime) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """The instruments the identifiers named (or all of the issuer's valid ones) and every listing of them valid on the event date."""
        named = {link.instrument_id for link in links if link.instrument_id}
        instruments = sorted(named or {i.instrument_id for i in self.registry.instruments.values() if i.issuer_id == issuer_id
                                       and i.valid_from <= on and (i.valid_to is None or on < i.valid_to) and (i.known_at is None or i.known_at <= at)})
        listings = sorted(l.listing_id for l in self.registry.listings.values() if l.instrument_id in instruments and l.valid_from <= on
                          and (l.valid_to is None or on < l.valid_to) and (l.known_at is None or l.known_at <= at))
        return tuple(instruments), tuple(listings)

    def _by_name(self, mention: Mention, on: date, at: datetime) -> EntityLink:
        if not mention.name or not _name_key(mention.name):
            return EntityLink(mention.display, LinkStatus.UNLINKED, None, (), (), "NO_IDENTIFIER", at, (), mention.role)
        key = _name_key(mention.name)
        candidates = sorted(i.issuer_id for i in self.registry.issuers.values() if _name_key(i.legal_name) == key and i.identity_state is not IdentityState.CONFLICTED
                            and (i.valid_from is None or i.valid_from <= on) and (i.valid_to is None or on < i.valid_to) and (i.known_at is None or i.known_at <= at))
        if len(candidates) >= 2:
            return EntityLink(mention.display, LinkStatus.AMBIGUOUS, None, (), (), "HOMONYMOUS_NAME", at, tuple(candidates), mention.role)
        if len(candidates) == 1 and mention.source_domain and mention.source_domain.lower() in self.official_domains.get(candidates[0], frozenset()):
            instruments, listings = self._instruments_and_listings(candidates[0], [], on, at)
            return EntityLink(mention.display, LinkStatus.RESOLVED, candidates[0], instruments, listings, "NAME_AND_OFFICIAL_DOMAIN", at, (), mention.role)
        return EntityLink(mention.display, LinkStatus.UNLINKED, None, (), (), "NAME_ONLY_NOT_ACCEPTED", at, tuple(candidates), mention.role)   # a lone name match is a suggestion, never a link


def issuer_participants(links: list[EntityLink]) -> tuple[str, ...]:
    """The distinct issuers of an event. An equity listed on two exchanges, or named by two identifiers, is ONE participant."""
    return tuple(sorted({link.issuer_id for link in links if link.status is LinkStatus.RESOLVED and link.issuer_id}))
