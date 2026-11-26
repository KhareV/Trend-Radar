"""The financial fact: one identity, many immutable revisions.

``fact_id`` identifies WHAT is measured (issuer, concept, period, reporting scope). Each revision says what a particular document stated about
it and when this system first knew that. ``valid_for_period`` (the period itself) and ``first_known_at`` (when the figure became available) are
different questions and are never merged.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256

from app.finance.periods import Period, PeriodType


def fact_id(issuer_id: str, concept: str, period: Period, consolidation: str) -> str:
    return "fct_" + sha256(f"{issuer_id}\x1f{concept}\x1f{period.key()}\x1f{consolidation}".encode()).hexdigest()[:24]


def revision_id(fact: str, revision_no: int) -> str:
    return "rev_" + sha256(f"{fact}\x1f{revision_no}".encode()).hexdigest()[:24]


@dataclass(frozen=True)
class FactView:
    """A fact revision as served: values are decimal strings in the unit the source used, plus the exact base-unit value."""
    revision_id: str
    fact_id: str
    revision_no: int
    issuer_id: str
    concept: str
    taxonomy_version: str
    period_start: date
    period_end: date
    period_type: PeriodType
    consolidation: str
    currency: str | None
    scale: str | None
    value_state: str
    value_reported: str | None
    value_base: str | None
    raw_label: str | None
    audit_status: str
    derivation: str
    first_known_at: datetime
    filing_published_at: datetime | None
    pit_eligible: bool
    supersedes_revision_id: str | None
