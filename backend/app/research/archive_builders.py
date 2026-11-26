"""Converters from the accepted P01/P02/P03 objects to P15 archive records. They add no semantics: every time field is carried over, nothing is inferred."""
from __future__ import annotations

from datetime import datetime
from typing import Iterable

from app.data.corporate_actions import CorporateAction
from app.data.identity import IdentityRegistry
from app.data.market_calendar import MarketSession
from app.data.market_contract import PriceBar
from app.data.membership import MembershipInterval
from app.research.archive_contracts import digest_json, iso_instant, parse_instant


def _i(value: datetime | None) -> str | None:
    return None if value is None else iso_instant(value)


def bar_records(bars: Iterable[PriceBar]) -> list[dict]:
    return [{"record_key": f"{b.listing_id}|{b.session_date.isoformat()}|{b.revision_id}", "listing_id": b.listing_id, "exchange": b.exchange, "session_date": b.session_date.isoformat(), "open": b.open,
             "high": b.high, "low": b.low, "close": b.close, "volume": b.volume, "currency": b.currency, "basis": b.basis.value, "adjustment_vintage": b.adjustment_vintage, "provider": b.provider,
             "source_id": b.source_id, "rights_id": b.rights_id, "observed_at": _i(b.observed_at), "source_published_at": _i(b.source_published_at), "retrieved_at": _i(b.retrieved_at),
             "first_seen_at": _i(b.first_seen_at), "available_at": _i(b.available_at), "ingestion_run": b.ingestion_run, "revision_id": b.revision_id, "quality_state": b.quality_state.value,
             "quality_reasons": list(b.quality_reasons)} for b in bars]


def action_records(actions: Iterable[CorporateAction]) -> list[dict]:
    return [{"record_key": f"{a.instrument_id}|{a.revision_id}", "instrument_id": a.instrument_id, "action_type": a.action_type, "declared_at": _i(a.declared_at), "ex_date": a.ex_date.isoformat(),
             "effective_date": a.effective_date.isoformat(), "provider_observed_at": _i(a.provider_observed_at), "available_at": _i(a.available_at), "terms": a.terms, "revision_id": a.revision_id,
             "source_id": a.source_id, "correction_of": a.correction_of} for a in actions]


def session_records(sessions: Iterable[MarketSession], *, calendar_basis: str, available_at: datetime) -> list[dict]:
    return [{"record_key": f"{s.exchange}|{s.session_date.isoformat()}|{s.calendar_version}", "exchange": s.exchange, "session_date": s.session_date.isoformat(), "kind": s.kind,
             "open_at_utc": _i(s.open_at_utc), "close_at_utc": _i(s.close_at_utc), "calendar_version": s.calendar_version, "calendar_basis": calendar_basis, "available_at": iso_instant(available_at)}
            for s in sessions]


def membership_records(intervals: Iterable[MembershipInterval], *, universe_id: str, supersedes: dict[str, str] | None = None) -> list[dict]:
    """One assertion per interval (a revision is a NEW assertion that ``supersedes`` the older one). ``supersedes`` maps a listing_id to the assertion key it corrects (a later-known correction)."""
    out = []
    for m in intervals:
        key = f"{universe_id}|{m.revision_id}|{m.listing_id}|{m.valid_from.isoformat()}|{m.known_at.isoformat()}"
        out.append({"record_key": key, "universe_id": universe_id, "revision_id": m.revision_id, "listing_id": m.listing_id, "issuer_id": m.issuer_id, "instrument_id": m.instrument_id,
                    "valid_from": m.valid_from.isoformat(), "valid_to": None if m.valid_to is None else m.valid_to.isoformat(), "known_at": iso_instant(m.known_at), "identity_state": m.identity_state,
                    "supersedes": (supersedes or {}).get(m.listing_id)})
    return out


def master_records(reg: IdentityRegistry, *, default_known_at: datetime) -> list[dict]:
    """``default_known_at`` stamps only entities that carry no knowledge instant of their own, and never one that has an END date: when an end (a delisting, an alias end)
    was learned must be stated, or a current registry could be back-dated into the past."""
    for entity in (*reg.issuers.values(), *reg.instruments.values(), *reg.listings.values()):
        if entity.known_at is None and getattr(entity, "valid_to", None) is not None:
            raise ValueError("an entity with an end date needs an explicit known_at")
    out = []
    for i in reg.issuers.values():
        out.append({"record_key": f"ISSUER|{i.issuer_id}|{iso_instant(i.known_at or default_known_at)}", "record_type": "ISSUER", "issuer_id": i.issuer_id, "legal_name": i.legal_name, "identity_state": i.identity_state.value, "source_refs": list(i.source_refs),
                    "valid_from": None if i.valid_from is None else i.valid_from.isoformat(), "valid_to": None if i.valid_to is None else i.valid_to.isoformat(), "known_at": iso_instant(i.known_at or default_known_at)})
    for i in reg.instruments.values():
        out.append({"record_key": f"INSTRUMENT|{i.instrument_id}|{iso_instant(i.known_at or default_known_at)}", "record_type": "INSTRUMENT", "instrument_id": i.instrument_id, "issuer_id": i.issuer_id, "isin": i.isin, "class_name": i.class_name,
                    "currency": i.currency, "valid_from": i.valid_from.isoformat(), "valid_to": None if i.valid_to is None else i.valid_to.isoformat(), "identity_state": i.identity_state.value,
                    "source_refs": list(i.source_refs), "known_at": iso_instant(i.known_at or default_known_at)})
    for l in reg.listings.values():
        out.append({"record_key": f"LISTING|{l.listing_id}|{iso_instant(l.known_at or default_known_at)}", "record_type": "LISTING", "listing_id": l.listing_id, "instrument_id": l.instrument_id, "exchange": l.exchange, "series": l.series,
                    "market_status": l.market_status.value, "valid_from": l.valid_from.isoformat(), "valid_to": None if l.valid_to is None else l.valid_to.isoformat(), "source_refs": list(l.source_refs),
                    "known_at": iso_instant(l.known_at or default_known_at)})
    for a in reg.aliases:
        out.append({"record_key": f"ALIAS|{a.provider}|{a.code}|{a.valid_from.isoformat()}|{a.listing_id}|{iso_instant(a.known_at)}", "record_type": "ALIAS", "provider": a.provider, "code": a.code, "listing_id": a.listing_id,
                    "valid_from": a.valid_from.isoformat(), "valid_to": None if a.valid_to is None else a.valid_to.isoformat(), "source_id": a.source_id, "known_at": iso_instant(a.known_at)})
    for s in reg.successions:
        out.append({"record_key": f"SUCCESSION|{s.predecessor_id}|{s.successor_id}|{iso_instant(s.known_at)}", "record_type": "SUCCESSION", "predecessor_id": s.predecessor_id, "successor_id": s.successor_id,
                    "effective_from": s.effective_from.isoformat(), "source_id": s.source_id, "known_at": iso_instant(s.known_at)})
    return out


def generation_records(store, pin, *, method_id: str, price_basis: str) -> list[dict]:
    """Archive one published P03 generation, as stored: a header plus one observation per eligible listing. Goes through the P05 verified reader, so a
    generation that fails its own integrity or rights checks cannot be archived."""
    from app.serving.service import verified
    from app.scans.generations import GenerationError
    manifest, items, published = verified(store, pin)
    evidence = store.publication_evidence(pin)
    published = iso_instant(parse_instant(evidence["published_at"]))
    if method_id != manifest["method_version"]:
        raise GenerationError("archive method differs from original P03 method")
    if method_id == "legacy_v1" and price_basis != "VENDOR_ADJUSTED/UNKNOWN_VINTAGE":
        raise GenerationError("legacy_v1 has no verified point-in-time price basis")
    publication = {k: evidence[k] for k in ("scan_run_id", "pointer_version", "manifest_digest", "published_at", "receipt_sha256")}
    header = {"record_key": f"GEN|{pin.scan_run_id}", "record_type": "GENERATION", "scan_run_id": pin.scan_run_id, "manifest_sha256": pin.manifest_digest, "method_id": method_id,
              "session_date": manifest["session_date"], "published_at": published, "universe_revision_id": manifest["universe_revision_id"], "price_basis": price_basis,
              "rights_mode": manifest.get("rights_mode"), "item_count": len(items), "items_digest": digest_json(sorted((i for i in items), key=lambda x: x["listing_id"])),
              "publication": publication, "source_manifest": manifest}
    return [header] + [{"record_key": f"OBS|{pin.scan_run_id}|{item['listing_id']}", "record_type": "OBSERVATION", "scan_run_id": pin.scan_run_id, "listing_id": item["listing_id"], "payload": item} for item in items]


def financial_record(*, issuer_id: str, concept: str, period_end: str, value: float, unit: str, revision_no: int, published_at: datetime, available_at: datetime, source_id: str) -> dict:
    return {"record_key": f"{issuer_id}|{concept}|{period_end}|{revision_no}", "issuer_id": issuer_id, "concept": concept, "period_end": period_end, "value": value, "unit": unit,
            "revision_no": revision_no, "published_at": iso_instant(published_at), "available_at": iso_instant(available_at), "source_id": source_id}
