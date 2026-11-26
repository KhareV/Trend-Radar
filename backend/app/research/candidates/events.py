"""OPTIONAL event feature for EVENT_CONDITIONED candidates. Imported lazily, only after capabilities.require() has passed (P17 OWNER_ACCEPTED + independent rights/data gate).

The flag is 1.0 only for an event that, AS KNOWN at the cutoff, is VERIFIED, not withdrawn/superseded, has a clear PIT-eligible timestamp, valid primary evidence and information time inside
the last ``lookback`` sessions. Corrections and withdrawals learned after the cutoff are invisible (the history snapshot must itself be known by the cutoff). Everything else is 0.0: an unverified,
contested or uncertain event is never a feature value, and nothing here infers a causal effect.
"""
from __future__ import annotations

from app.research.archive_contracts import parse_instant


def event_flags(view, issuer_by_listing: dict, cutoff, sessions, index: int, lookback: int) -> dict[str, float]:
    from app.research.event_study.alignment import live_at
    floor = sessions[max(0, index - lookback)].close_utc
    latest = {}
    for r in view.get("EVENT_EVIDENCE"):
        if parse_instant(r["history_known_at"]) > cutoff:
            continue
        k = (r["event_id"], r["issuer_id"], r["event_type"])
        if k not in latest or (r["history_known_at"], r["record_key"]) > (latest[k]["history_known_at"], latest[k]["record_key"]):
            latest[k] = r
    flagged = set()
    for r in latest.values():
        if r["issuer_id"] is None or r["withheld"] or not live_at(r, cutoff) or r["time_state"] != "CLEAR" or not r["pit_eligible"] or r["verification_state"] != "VERIFIED":
            continue
        claims = r["claims"]
        if not claims or any(not c["evidence_valid"] or not live_at(c, cutoff) for c in claims):
            continue
        clocks = [parse_instant(r[k]) for k in ("published_at", "disseminated_at", "retrieved_at", "first_seen_at", "available_at", "known_at") if r.get(k) is not None]
        clocks += [parse_instant(c["first_known_at"]) for c in claims]
        info = max(clocks)
        if info <= cutoff and info > floor:
            flagged.add(r["issuer_id"])
    return {lid: (1.0 if issuer in flagged else 0.0) for lid, issuer in issuer_by_listing.items()}
