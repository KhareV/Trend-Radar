"""Member accounting for a scan: every configured security ends in exactly one terminal disposition, and the totals must reconcile.

This replaces the v1 behaviour in which a security that produced no scored output was still counted as "scanned" (a scan of 504 securities logged "504 scanned, 0 errors" while only 499 had
scores). Nothing here changes a score: it only decides what to call a member that has none, and refuses a total that does not add up."""
from __future__ import annotations

import re
from collections import Counter
from typing import Iterable, Mapping

SCORED = "SCORED"
INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"          # fewer valid closes than the frozen legacy_v1 method needs
INVALID_PRICE_DATA = "INVALID_PRICE_DATA"              # the source returned rows but none carries a usable close
SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"              # the source returned nothing at all for this security
NOT_ELIGIBLE = "NOT_ELIGIBLE"                          # reserved: a policy excluded it
EXCLUDED_PLACEHOLDER = "EXCLUDED_PLACEHOLDER"          # a non-security row in the configured list (invalid ISIN and a placeholder name)
FAILED = "FAILED"                                      # an exception while computing: counted as an error
DISPOSITIONS = (SCORED, INSUFFICIENT_HISTORY, INVALID_PRICE_DATA, SOURCE_UNAVAILABLE, NOT_ELIGIBLE, EXCLUDED_PLACEHOLDER, FAILED)
MIN_CLOSES = 22                                        # the legacy_v1 minimum (unchanged from the original scanner)

_ISIN = re.compile(r"^IN[A-Z0-9]{9}[0-9]$")            # an Indian ISIN: country IN, nine alphanumerics, one check digit


def is_placeholder(name: str | None, isin: str | None) -> bool:
    """A placeholder is BOTH: not a valid Indian ISIN and named like one (e.g. 'Dummy Vedanta Ltd. 1' / DU1205A01025). Absence of price data alone never makes a security a placeholder."""
    return bool(name) and name.strip().lower().startswith("dummy") and not _ISIN.match((isin or "").strip().upper())


def classify_member(name: str | None, isin: str | None, valid_closes: int, rows: int) -> tuple[str, str] | None:
    """The terminal disposition of a member that CANNOT be scored, with a stated reason, or None when it has enough valid closes to be scored."""
    if is_placeholder(name, isin):
        return EXCLUDED_PLACEHOLDER, "placeholder row in the configured list (invalid ISIN, dummy name); not a listed security"
    if rows == 0:
        return SOURCE_UNAVAILABLE, "the data source returned no price rows"
    if valid_closes == 0:
        return INVALID_PRICE_DATA, f"the data source returned {rows} price rows but none has a usable close"
    if valid_closes < MIN_CLOSES:
        return INSUFFICIENT_HISTORY, f"{valid_closes} valid closes; the frozen method needs at least {MIN_CLOSES}"
    return None


class AccountingError(ValueError):
    pass


def reconcile(universe: Iterable[str], members: Mapping[str, tuple[str, str]]) -> dict:
    """Every configured member has exactly one known disposition and the counts add up. Raises AccountingError otherwise; returns the summary used by status/manifest."""
    universe = list(universe)
    if len(set(universe)) != len(universe):
        raise AccountingError("duplicate members in the configured universe")
    unknown = set(members) - set(universe)
    missing = set(universe) - set(members)
    if unknown or missing:
        raise AccountingError(f"members and universe differ: {len(missing)} without a disposition, {len(unknown)} not configured")
    bad = {d for d, _ in members.values()} - set(DISPOSITIONS)
    if bad:
        raise AccountingError(f"unknown dispositions: {sorted(bad)}")
    counts = Counter(d for d, _ in members.values())
    if sum(counts.values()) != len(universe):
        raise AccountingError("disposition counts do not add up to the configured universe")
    return {"universe": len(universe), "scored": counts[SCORED], "excluded": counts[EXCLUDED_PLACEHOLDER] + counts[NOT_ELIGIBLE],
            "unavailable": counts[SOURCE_UNAVAILABLE] + counts[INVALID_PRICE_DATA] + counts[INSUFFICIENT_HISTORY], "failed": counts[FAILED],
            "dispositions": {d: counts[d] for d in DISPOSITIONS if counts[d]}}
