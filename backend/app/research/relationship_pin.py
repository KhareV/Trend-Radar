"""Pinned P07 sector identities for the P13 reader. Lives outside ``app.context`` because the context package may not depend on scans."""
from __future__ import annotations

from datetime import datetime

from app.analytics.service import load
from app.scans.generations import GenerationPin
from app.serving.service import ServingError, configured_store


def pinned_sector_ids(pin: tuple[str, str], at: datetime) -> frozenset[str]:
    """Canonical sector IDs of ONE verified generation published no later than ``at``; typed errors otherwise."""
    _, _, published, evidence = load(configured_store(), GenerationPin(0, *pin))
    if published > at:
        raise ServingError("GENERATION_NOT_KNOWN_AT_CUTOFF", 422)
    if evidence is None:
        raise ServingError("PINNED_CLASSIFICATION_UNAVAILABLE", 503)
    return frozenset(entry.sector_id for entry in evidence.classifications.values())
