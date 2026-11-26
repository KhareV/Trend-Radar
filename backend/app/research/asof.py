"""P15 as-of selection: what was knowable at research cutoff ``t``.

Everything here is a pure function over archived records. Selection rules:

* a record is *input evidence* only if ``available_at`` (or ``known_at``) <= t;
* every entity or fact that can be REVISED (calendar sessions, securities, listings, aliases, bars, actions, financial facts) is resolved to its LATEST revision
  known by t - never to the revision that happens to sort last, and never to a revision learned later;
* the decision session is the latest trading session that had CLOSED by t (from the archived calendar), never ``t.date()`` in UTC;
* universe membership is the set of still-standing ASSERTIONS known by t that cover the decision session, cross-checked against the security master as known by t;
* symbols are resolved through effective-dated, evidenced aliases at the decision session (a reused ticker belongs to whoever held it then);
* price bars are RAW bars only; the latest RAW revision available by t decides the session (if that revision is quarantined or impossible the session is blocked, not
  silently replaced by an older one); closes are adjusted for splits/bonuses known by t through the P02 ``reconstruct_as_known``, with action corrections resolved first.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.data.corporate_actions import CorporateAction, reconstruct_as_known
from app.data.identity import IdentityConflict, IdentityRegistry, IdentityState, Instrument, Issuer, Listing, MarketStatus, SymbolAlias
from app.data.market_contract import PriceBar, PriceBasis, QualityState
from app.research.archive_contracts import ArchiveError, parse_instant

EXCHANGE = "NSE"
IST = ZoneInfo("Asia/Kolkata")


def _d(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)


@dataclass
class ArchiveView:
    """Verified, merged records of the datasets that existed (and were COMMITTED, intact and permitted) at the requested archive time."""
    records: dict[str, list[dict]] = field(default_factory=dict)
    refs: dict[str, list[dict]] = field(default_factory=dict)
    unavailable: dict[str, str] = field(default_factory=dict)          # kind -> reason (RIGHTS_BLOCKED, ARCHIVE_CORRUPT, ARCHIVE_CONFLICT, PARTIAL_*)
    withheld: list[dict] = field(default_factory=list)
    withdrawn: list[dict] = field(default_factory=list)                # rolled-back datasets: never served, listed for audit
    calendar_basis: str | None = None
    synthetic_only: bool = True
    _index: dict = field(default_factory=dict)

    def get(self, kind: str) -> list[dict]:
        return self.records.get(kind, [])

    def grouped(self, kind: str, key: str) -> dict[str, list[dict]]:
        """Records of a kind grouped by one field, built once per view (per request): a listing's series is never found by scanning every row."""
        cache = self._index.get((kind, key))
        if cache is None:
            cache = {}
            for rec in self.get(kind):
                cache.setdefault(rec[key], []).append(rec)
            self._index[(kind, key)] = cache
        return cache


# ---------------------------------------------------------------- sessions
def resolved_sessions(view: ArchiveView, available_by: datetime) -> dict[str, dict]:
    """Per exchange-local date, the calendar record with the latest ``available_at`` <= ``available_by`` (a later CLOSED or changed-hours version wins)."""
    best: dict[str, dict] = {}
    for rec in view.get("SESSIONS"):
        if rec["exchange"] != EXCHANGE or parse_instant(rec["available_at"]) > available_by:
            continue
        current = best.get(rec["session_date"])
        if current is None or (rec["available_at"], rec["calendar_version"], rec["record_key"]) > (current["available_at"], current["calendar_version"], current["record_key"]):
            best[rec["session_date"]] = rec
    for rec in view.get("SESSIONS"):                                                                      # two different statements about one day made available at the same instant: no ordering exists
        top = best.get(rec["session_date"])
        if top is not None and rec is not top and rec["exchange"] == EXCHANGE and rec["available_at"] == top["available_at"] and (rec["kind"], rec["open_at_utc"], rec["close_at_utc"]) != (top["kind"], top["open_at_utc"], top["close_at_utc"]):
            best.pop(rec["session_date"], None)                                                           # the day is treated as unrecorded, which blocks the replay
    return best


def trading_sessions(view: ArchiveView, t: datetime, *, available_by: datetime | None = None) -> list[dict]:
    """Trading sessions (latest calendar version known by ``available_by``, default t) whose close is at or before t, oldest first."""
    best = resolved_sessions(view, available_by or t)
    return [best[d] for d in sorted(best) if best[d]["kind"] != "CLOSED" and parse_instant(best[d]["close_at_utc"]) <= t]


def calendar_state(view: ArchiveView, start: date, end: date, t: datetime) -> dict:
    """Which weekdays in [start, end] have NO session record at all (neither trading nor an explicit CLOSED day). Never assumed to be holidays."""
    known = set(resolved_sessions(view, t))
    unknown, day = [], start
    while day <= end:
        if day.weekday() < 5 and day.isoformat() not in known:
            unknown.append(day.isoformat())
        day = date.fromordinal(day.toordinal() + 1)
    return {"basis": view.calendar_basis, "weekdays_without_record": unknown, "holidays_verified": view.calendar_basis == "REAL_EXCHANGE_CALENDAR"}


# ---------------------------------------------------------------- identity
def _latest(rows: list[dict], key, t: datetime) -> list[dict]:
    """Latest revision (by known_at) of each entity among rows known by t."""
    groups: dict[Any, list[dict]] = {}
    for r in rows:
        if parse_instant(r["known_at"]) <= t:
            groups.setdefault(key(r), []).append(r)
    out = []
    for k in sorted(groups, key=str):
        top = max(x["known_at"] for x in groups[k])
        tied = [x for x in groups[k] if x["known_at"] == top]                                           # only the NEWEST word can be ambiguous; an older tie is superseded
        if len({json.dumps({a: b for a, b in x.items() if a != "record_key"}, sort_keys=True, default=str) for x in tied}) > 1:
            raise IdentityConflict("two different revisions known at the same instant")
        out.append(max(tied, key=lambda x: x["record_key"]))
    return out


def build_registry(view: ArchiveView, t: datetime) -> IdentityRegistry:
    """The P01 registry as known at t: every entity at its latest revision known by t. A delisting or an alias end learned after t is therefore not applied.
    Ambiguity raises IdentityConflict and is reported, never resolved by guessing."""
    reg = IdentityRegistry()
    rows = view.get("SECURITY_MASTER")
    by = {k: [r for r in rows if r["record_type"] == k] for k in ("ISSUER", "INSTRUMENT", "LISTING", "ALIAS", "SUCCESSION")}
    for r in _latest(by["ISSUER"], lambda r: r["issuer_id"], t):
        reg.add_issuer(Issuer(r["issuer_id"], r["legal_name"], tuple(r.get("source_refs") or ()), IdentityState(r["identity_state"]), _d(r.get("valid_from")), _d(r.get("valid_to")), parse_instant(r["known_at"])))
    for r in _latest(by["INSTRUMENT"], lambda r: r["instrument_id"], t):
        reg.add_instrument(Instrument(r["instrument_id"], r["issuer_id"], r.get("isin"), r["class_name"], r["currency"], _d(r["valid_from"]), _d(r.get("valid_to")),
                                      IdentityState(r.get("identity_state", "PROVISIONAL")), tuple(r.get("source_refs") or ()), parse_instant(r["known_at"])))
    for r in _latest(by["LISTING"], lambda r: r["listing_id"], t):
        reg.add_listing(Listing(r["listing_id"], r["instrument_id"], r["exchange"], r["series"], MarketStatus(r["market_status"]), _d(r["valid_from"]), _d(r.get("valid_to")),
                                tuple(r.get("source_refs") or ()), parse_instant(r["known_at"])))
    for r in _latest(by["ALIAS"], lambda r: (r["provider"], r["code"], r["valid_from"], r["listing_id"]), t):
        reg.add_alias(SymbolAlias(r["provider"], r["code"], r["listing_id"], _d(r["valid_from"]), _d(r.get("valid_to")), parse_instant(r["known_at"]), r["source_id"]))
    return reg


def symbol_at(reg: IdentityRegistry, listing_id: str, session: date, t: datetime, provider: str = "nse") -> dict:
    matches = [a for a in reg.aliases if a.listing_id == listing_id and a.provider == provider and a.valid_from <= session
               and (a.valid_to is None or session < a.valid_to) and a.known_at <= t]
    if len(matches) > 1:
        return {"symbol": None, "state": "AMBIGUOUS_ALIAS"}
    if not matches:
        return {"symbol": None, "state": "NO_SYMBOL_AT_SESSION"}
    return {"symbol": matches[0].code, "state": "RESOLVED", "alias_known_at": matches[0].known_at.isoformat().replace("+00:00", "Z")}


# ---------------------------------------------------------------- universe
def pit_universe(view: ArchiveView, universe_id: str, t: datetime, session: date, reg: IdentityRegistry | None) -> dict:
    """``PITUniverse{as_of_utc, revision_id, listings, known_at}`` plus the exclusions and their reasons."""
    rows = [r for r in view.get("UNIVERSE_MEMBERSHIP") if r["universe_id"] == universe_id and parse_instant(r["known_at"]) <= t]
    if not rows:
        return {"as_of_utc": t.isoformat().replace("+00:00", "Z"), "universe_id": universe_id, "revision_id": None, "known_at": None, "listings": [], "excluded": [], "state": "UNIVERSE_NOT_KNOWN_AT_AS_OF"}
    superseded = {r["supersedes"] for r in rows if r["supersedes"]}
    standing = [r for r in rows if r["record_key"] not in superseded]                                  # corrections known by t replace what they correct
    candidates, excluded = {}, []
    duplicates: set[str] = set()
    for r in sorted(standing, key=lambda x: (x["listing_id"], x["valid_from"], x["record_key"])):
        start, end = date.fromisoformat(r["valid_from"]), _d(r["valid_to"])
        if not (start <= session and (end is None or session < end)):
            excluded.append({"listing_id": r["listing_id"], "reason": "NOT_EFFECTIVE_AT_SESSION", "valid_from": r["valid_from"], "valid_to": r["valid_to"]})
            continue
        if r["listing_id"] in candidates:
            duplicates.add(r["listing_id"])                                                              # two (or more) standing assertions cover the session: ambiguous
            continue
        candidates[r["listing_id"]] = r
    for listing_id in sorted(duplicates):
        candidates.pop(listing_id, None)
        excluded.append({"listing_id": listing_id, "reason": "DUPLICATE_STANDING_ASSERTION"})
    members = {}
    for listing_id, r in candidates.items():
        if reg is not None:
            listing = reg.listings.get(listing_id)
            if listing is None:
                excluded.append({"listing_id": listing_id, "reason": "LISTING_NOT_IN_SECURITY_MASTER_AT_AS_OF"})
                continue
            instrument = reg.instruments.get(listing.instrument_id)
            if listing.instrument_id != r["instrument_id"] or instrument is None or instrument.issuer_id != r["issuer_id"]:
                excluded.append({"listing_id": listing_id, "reason": "IDENTITY_MISMATCH"})
                continue
            if not (listing.valid_from <= session and (listing.valid_to is None or session < listing.valid_to)):
                excluded.append({"listing_id": listing_id, "reason": "LISTING_NOT_ACTIVE_AT_SESSION"})
                continue
        members[listing_id] = r
    items = []
    for listing_id in sorted(members):
        r = members[listing_id]
        sym = symbol_at(reg, listing_id, session, t) if reg is not None else {"symbol": None, "state": "NO_SECURITY_MASTER"}
        items.append({"listing_id": listing_id, "issuer_id": r["issuer_id"], "instrument_id": r["instrument_id"], "symbol_at_session": sym["symbol"], "symbol_state": sym["state"],
                      "identity_state": r["identity_state"], "member_since": r["valid_from"], "assertion": r["record_key"], "known_at": r["known_at"]})
    latest = max((members[k] for k in members), key=lambda r: (r["known_at"], r["record_key"]), default=None)
    return {"as_of_utc": t.isoformat().replace("+00:00", "Z"), "universe_id": universe_id, "decision_session": session.isoformat(), "revision_id": latest["revision_id"] if latest else None,
            "known_at": latest["known_at"] if latest else None, "listings": items, "excluded": sorted(excluded, key=lambda e: (e["listing_id"], e["reason"])), "state": "AVAILABLE" if items else "COHORT_EMPTY"}


# ---------------------------------------------------------------- prices
def _bar(rec: dict) -> PriceBar:
    return PriceBar(listing_id=rec["listing_id"], exchange=rec["exchange"], session_date=date.fromisoformat(rec["session_date"]), open=rec["open"], high=rec["high"], low=rec["low"], close=rec["close"],
                    volume=rec["volume"], currency=rec["currency"], basis=PriceBasis(rec["basis"]), adjustment_vintage=rec["adjustment_vintage"], provider=rec["provider"], source_id=rec["source_id"],
                    rights_id=rec["rights_id"], observed_at=parse_instant(rec["observed_at"]), source_published_at=None if rec.get("source_published_at") is None else parse_instant(rec["source_published_at"]),
                    retrieved_at=parse_instant(rec["retrieved_at"]), first_seen_at=parse_instant(rec["first_seen_at"]), available_at=parse_instant(rec["available_at"]),
                    ingestion_run=rec["ingestion_run"], revision_id=rec["revision_id"], quality_state=QualityState(rec["quality_state"]), quality_reasons=tuple(rec["quality_reasons"]))


def _action(rec: dict) -> CorporateAction:
    return CorporateAction(instrument_id=rec["instrument_id"], action_type=rec["action_type"], declared_at=None if rec["declared_at"] is None else parse_instant(rec["declared_at"]),
                           ex_date=date.fromisoformat(rec["ex_date"]), effective_date=date.fromisoformat(rec["effective_date"]), provider_observed_at=parse_instant(rec["provider_observed_at"]),
                           available_at=None if rec["available_at"] is None else parse_instant(rec["available_at"]), terms=rec["terms"], revision_id=rec["revision_id"], source_id=rec["source_id"],
                           correction_of=rec.get("correction_of"))


def _refused(state: str, reason: str, missing, reasons, excluded) -> dict:
    return {"state": state, "closes": [], "dates": [], "missing_sessions": missing, "reasons": {**reasons, "*": reason}, "vintage": None, "actions_applied": [], "actions_known_not_yet_effective": [],
            "excluded_after_cutoff": excluded, "revisions": []}


def as_known_series(view: ArchiveView, kind: str, listing_id: str, instrument_id: str | None, t: datetime, sessions: list[dict], *, adjust: bool, currency: str | None = None, exchange: str | None = None) -> dict:
    """The as-known close series of one listing over ``sessions`` (the closed trading sessions up to the decision). RAW bars only; per session the LATEST RAW revision
    with ``available_at <= t`` decides (a quarantined or impossible latest revision blocks the session); split/bonus adjustment from actions known by t, corrections
    resolved first. Reports, per session, why a value is absent."""
    wanted = {s["session_date"]: s for s in sessions}
    last_wanted = sessions[-1]["session_date"] if sessions else ""
    pool: dict[str, list[dict]] = {}
    excluded_future = {"later_revisions": 0, "later_sessions": 0}
    reasons: dict[str, str] = {}
    for rec in view.grouped(kind, "listing_id").get(listing_id, ()):
        if parse_instant(rec["available_at"]) > t:
            excluded_future["later_revisions"] += 1
            continue
        if rec["session_date"] not in wanted:
            if rec["session_date"] > last_wanted:
                excluded_future["later_sessions"] += 1
            continue
        if rec["basis"] != "RAW":
            reasons.setdefault(rec["session_date"], "NON_RAW_BASIS_EXCLUDED")                          # a vendor-adjusted bar may embed actions unknown at t: a different series, never an input
            continue
        pool.setdefault(rec["session_date"], []).append(rec)
    chosen: dict[str, dict] = {}
    for day, revisions in pool.items():
        ranked = sorted(revisions, key=lambda r: (r["available_at"], r["revision_id"]), reverse=True)
        latest = ranked[0]
        problem = None
        if len(ranked) > 1 and ranked[1]["available_at"] == latest["available_at"] and ranked[1] != latest:
            problem = "AMBIGUOUS_REVISIONS"                                                              # equal availability is no ordering: a string order of revision ids must not decide
        elif (currency is not None and latest["currency"] != currency) or (exchange is not None and latest["exchange"] != exchange):
            problem = "CURRENCY_OR_EXCHANGE_MISMATCH"                                                    # a bar quoted in another currency or on another venue is not this listing's price
        elif latest["quality_state"] != "VALID":
            problem = "QUARANTINED_BAR"
        elif parse_instant(latest["available_at"]) < parse_instant(wanted[day]["close_at_utc"]):
            problem = "AVAILABLE_BEFORE_SESSION_CLOSE"                                                 # impossible clock: never accepted as a PIT observation
        elif not all(isinstance(latest[k], (int, float)) and math.isfinite(latest[k]) and latest[k] > 0 for k in ("open", "high", "low", "close")):
            problem = "NONPOSITIVE_OR_NONFINITE_PRICE"
        if problem:
            reasons[day] = problem                                                                      # the newest word on this session is bad: do not fall back to an older revision
        else:
            chosen[day] = latest
            reasons.pop(day, None)
    try:
        bars = [_bar(chosen[d]) for d in sorted(chosen)]
    except (ValueError, KeyError, TypeError) as exc:
        return _refused("INVALID_STORED_BAR", "INVALID_STORED_BAR", [s["session_date"] for s in sessions], reasons, excluded_future)
    missing = [s["session_date"] for s in sessions if s["session_date"] not in chosen]
    series, vintage = [(b.session_date.isoformat(), b.close) for b in bars], "RAW:NO_ADJUSTMENT"
    final_bars = list(bars)                                                                              # the selected bars themselves (P16 execution needs open and volume, not only closes)
    applied: list[str] = []
    pending: list[str] = []
    if adjust and bars:
        if instrument_id is None:
            return _refused("NO_INSTRUMENT_MAPPING", "NO_INSTRUMENT_MAPPING", missing, reasons, excluded_future)
        try:
            known_actions = [_action(r) for r in view.grouped("CORPORATE_ACTIONS", "instrument_id").get(instrument_id, ()) if r["available_at"] is not None and parse_instant(r["available_at"]) <= t]
        except (ValueError, TypeError, AttributeError, KeyError, ArithmeticError) as exc:
            return _refused("ADJUSTMENT_REFUSED", "MALFORMED_ACTION_RECORD", missing, reasons, excluded_future)
        corrected = {a.correction_of for a in known_actions if a.correction_of}                         # an action that a known later revision corrects is replaced, not stacked
        actions = tuple(a for a in known_actions if a.revision_id not in corrected)
        for a in actions:
            if a.action_type in ("SPLIT", "BONUS") and (a.declared_at is None or a.ex_date != a.effective_date):
                return _refused("ADJUSTMENT_REFUSED", "UNSUPPORTED_ACTION_TERMS:" + a.revision_id, missing, reasons, excluded_future)       # an action we cannot date safely must not be silently ignored
        last_bar = bars[-1].session_date
        usable = tuple(a for a in actions if a.effective_date <= last_bar)                                  # an action of ANY type effective after the last bar used changes no bar: pending, not applied or isolated
        try:
            transformed = reconstruct_as_known(tuple(bars), usable, instrument_id=instrument_id, listing_ids=(listing_id,), cutoff=t)
        except (ValueError, ArithmeticError) as exc:
            return _refused("ADJUSTMENT_REFUSED", str(exc)[:120] or type(exc).__name__, missing, reasons, excluded_future)
        series = [(b.session_date.isoformat(), b.close) for b in transformed.bars]
        final_bars = list(transformed.bars)
        vintage = f"split_only_v1:{transformed.action_set_digest[:16]}"
        known = [a for a in actions if a.action_type in ("SPLIT", "BONUS") and a.declared_at is not None and a.declared_at <= t]
        applied = sorted(a.revision_id for a in known if a.effective_date <= last_bar)
        pending = sorted(a.revision_id for a in known if a.effective_date > last_bar)
    return {"state": "AVAILABLE" if series else "NO_BARS", "closes": [c for _, c in series], "dates": [d for d, _ in series], "missing_sessions": missing, "reasons": reasons,
            "vintage": vintage, "actions_applied": applied, "actions_known_not_yet_effective": pending, "excluded_after_cutoff": excluded_future,
            "revisions": sorted({chosen[d]["revision_id"] for d in chosen}), "bars": final_bars}


def financial_as_known(view: ArchiveView, issuer_id: str, t: datetime) -> tuple[list[dict], list[dict]]:
    """(facts, ambiguous): the latest revision per (concept, period) that was both published and available by t - a later restatement is not visible. Only a tie AT THE
    TOP (equal revision number and availability, different values) is ambiguous; such a fact is not shown and is reported."""
    rows: dict[tuple, list[dict]] = {}
    for r in view.get("FINANCIAL_VINTAGES"):
        if r["issuer_id"] == issuer_id and parse_instant(r["available_at"]) <= t and parse_instant(r["published_at"]) <= t:
            rows.setdefault((r["concept"], r["period_end"]), []).append(r)
    facts, ambiguous = [], []
    for key in sorted(rows):
        top = max((r["revision_no"], r["available_at"]) for r in rows[key])
        tied = [r for r in rows[key] if (r["revision_no"], r["available_at"]) == top]
        if len({(r["value"], r["unit"], r["source_id"]) for r in tied}) > 1:
            ambiguous.append({"concept": key[0], "period_end": key[1], "reason": "AMBIGUOUS_FACT"})
        else:
            facts.append(max(tied, key=lambda r: r["record_key"]))
    return facts, ambiguous
