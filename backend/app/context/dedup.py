"""Event clustering: one real-world event reported many times is one cluster; contradictory facts inside it stay distinct.

A cluster is identified by (issuer set, event type, event date). A news item and the exchange filing it reports, or two syndications of one story,
fall into one cluster, and the cluster's PRIMARY member is the most authoritative then earliest. Counting is by cluster and by issuer, never by
listing or by report. Claims that disagree remain as separate claims linked CONTRADICTS: the cluster is marked contested, not averaged.
"""
from __future__ import annotations

from datetime import date
from hashlib import sha256
from typing import Iterable, Sequence


def cluster_id(event_type: str, issuer_ids: Sequence[str], event_date: date | None, fallback_date: date | None) -> str:
    """Deterministic. An event with no stated occurrence date falls back to the publication date so unrelated days never merge by accident."""
    day = event_date or fallback_date
    key = f"{event_type}\x1f{','.join(sorted(set(issuer_ids)))}\x1f{day.isoformat() if day else 'undated'}"
    return "cl_" + sha256(key.encode()).hexdigest()[:24]


def primary_member(members: Iterable[dict]) -> dict | None:
    """A live member first, then highest authority, then earliest availability, then id: stable under re-ordering."""
    ranked = sorted(members, key=lambda m: (m.get("status", "ACTIVE") != "ACTIVE", -m["source_authority"], m["available_at"], m["event_id"]))
    return ranked[0] if ranked else None


def count_clusters(events: Iterable[dict]) -> int:
    return len({e["cluster_id"] for e in events})


def count_by_issuer(events: Iterable[dict]) -> dict[str, int]:
    """Events per issuer, one count per cluster: a story naming two issuers counts once for each, a story reported twice counts once."""
    import json
    seen: set[tuple[str, str]] = set()
    counts: dict[str, int] = {}
    for e in events:
        for issuer in json.loads(e["issuer_ids_json"]):
            if (e["cluster_id"], issuer) not in seen:
                seen.add((e["cluster_id"], issuer))
                counts[issuer] = counts.get(issuer, 0) + 1
    return counts
