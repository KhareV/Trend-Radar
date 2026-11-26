"""Explicit additive v2 store; no startup migration or legacy-table mutation."""
from __future__ import annotations

from dataclasses import asdict, replace
from datetime import date, datetime
import json
from math import isfinite

from sqlalchemy import Column, Date, Integer, MetaData, String, Table, Text, inspect, select, text
from sqlalchemy.engine import Engine

from app.data.market_contract import PriceBar, PriceBasis, QualityState, UNKNOWN_VINTAGE, validate_bar
from app.data.market_calendar import MarketSession
from app.data.corporate_actions import CorporateAction


metadata = MetaData()
state = Table("tr_market_schema_state", metadata,
              Column("version", String(16), primary_key=True), Column("active", Integer, nullable=False))
bars = Table("tr_price_bar", metadata,
             Column("listing_id", String, primary_key=True),
             Column("session_date", Date, primary_key=True),
             Column("revision_id", String, primary_key=True),
             Column("payload", Text, nullable=False),
             Column("quality_state", String, nullable=False),
             Column("quality_reasons", Text, nullable=False))
fetch_failures = Table("tr_provider_fetch_failure", metadata,
                       Column("run_id", String, primary_key=True),
                       Column("provider", String, nullable=False),
                       Column("reason", String, nullable=False),
                       Column("attempts", Integer, nullable=False))
sessions = Table("tr_market_session", metadata,
                 Column("exchange", String, primary_key=True), Column("session_date", Date, primary_key=True),
                 Column("calendar_version", String, primary_key=True), Column("payload", Text, nullable=False))
actions = Table("tr_corporate_action", metadata,
                Column("instrument_id", String, primary_key=True), Column("revision_id", String, primary_key=True),
                Column("payload", Text, nullable=False))


def upgrade_market_schema(engine: Engine) -> None:
    metadata.create_all(engine, checkfirst=True)
    with engine.begin() as conn:
        conn.execute(text("INSERT OR REPLACE INTO tr_market_schema_state (version,active) VALUES ('P02',1)"))


def downgrade_market_schema(engine: Engine) -> None:
    """Logical rollback: disable v2 reader, retain audit rows and untouched v1 data."""
    if inspect(engine).has_table("tr_market_schema_state"):
        with engine.begin() as conn:
            conn.execute(text("UPDATE tr_market_schema_state SET active=0 WHERE version='P02'"))


def active(engine: Engine) -> bool:
    if not inspect(engine).has_table("tr_market_schema_state"):
        return False
    with engine.connect() as conn:
        return conn.execute(text("SELECT active FROM tr_market_schema_state WHERE version='P02'")).scalar() == 1


def record_session(engine: Engine, session: MarketSession) -> None:
    if not active(engine):
        raise RuntimeError("P02 schema inactive")
    payload = {"exchange": session.exchange, "session_date": session.session_date.isoformat(),
               "open_at_utc": session.open_at_utc.isoformat() if session.open_at_utc else None,
               "close_at_utc": session.close_at_utc.isoformat() if session.close_at_utc else None,
               "kind": session.kind, "calendar_version": session.calendar_version}
    with engine.begin() as conn:
        conn.execute(sessions.insert().values(exchange=session.exchange, session_date=session.session_date,
                     calendar_version=session.calendar_version, payload=json.dumps(payload, sort_keys=True)))


def record_action(engine: Engine, action: CorporateAction) -> None:
    if not active(engine):
        raise RuntimeError("P02 schema inactive")
    payload = asdict(action)
    for key in ("declared_at", "provider_observed_at", "available_at", "ex_date", "effective_date"):
        if payload[key] is not None:
            payload[key] = payload[key].isoformat()
    with engine.begin() as conn:
        conn.execute(actions.insert().values(instrument_id=action.instrument_id,
                     revision_id=action.revision_id, payload=json.dumps(payload, sort_keys=True)))


def record_fetch_failure(engine: Engine, *, run_id: str, provider: str, reason: str, attempts: int) -> None:
    if not active(engine) or not run_id or not provider or not reason or attempts < 1:
        raise ValueError("active P02 schema and complete fetch failure required")
    with engine.begin() as conn:
        conn.execute(fetch_failures.insert().values(run_id=run_id, provider=provider,
                                                   reason=reason, attempts=attempts))


def _encode(bar: PriceBar) -> str:
    value = asdict(bar)
    for key in ("open", "high", "low", "close", "volume"):
        if isinstance(value[key], float) and not isfinite(value[key]):
            value[key] = str(value[key])
    for key in ("session_date", "observed_at", "source_published_at", "retrieved_at", "first_seen_at", "available_at"):
        if value[key] is not None:
            value[key] = value[key].isoformat()
    value["basis"] = bar.basis.value
    value["quality_state"] = bar.quality_state.value
    return json.dumps(value, sort_keys=True, allow_nan=False)


def _decode(payload: str) -> PriceBar:
    value = json.loads(payload)
    for key in ("open", "high", "low", "close", "volume"):
        if isinstance(value[key], str):
            value[key] = float(value[key])
    value["session_date"] = date.fromisoformat(value["session_date"])
    for key in ("observed_at", "source_published_at", "retrieved_at", "first_seen_at", "available_at"):
        if value[key] is not None:
            value[key] = datetime.fromisoformat(value[key])
    value["basis"] = PriceBasis(value["basis"])
    value["quality_state"] = QualityState(value["quality_state"])
    value["quality_reasons"] = tuple(value["quality_reasons"])
    return PriceBar(**value)


def insert_bar(engine: Engine, bar: PriceBar) -> PriceBar:
    if not active(engine):
        raise RuntimeError("P02 schema not explicitly activated")
    with engine.begin() as conn:
        existing = conn.execute(select(bars).where(bars.c.listing_id == bar.listing_id,
                           bars.c.session_date == bar.session_date)).mappings().all()
        if any(row["revision_id"] == bar.revision_id for row in existing):
            raise ValueError("duplicate bar revision")
        prior_rows = conn.execute(select(bars.c.payload).where(
            bars.c.listing_id == bar.listing_id, bars.c.session_date < bar.session_date)).scalars().all()
        prior_bars = [_decode(payload) for payload in prior_rows]
        prior_bars = [candidate for candidate in prior_bars if candidate.basis == bar.basis
                      and candidate.quality_state == QualityState.VALID]
        previous = max(prior_bars, key=lambda candidate: candidate.session_date) if prior_bars else None
        checked = validate_bar(bar, previous=previous)
        if existing:
            checked = replace(checked, quality_state=QualityState.QUARANTINED,
                              quality_reasons=tuple(sorted(set(checked.quality_reasons + ("CONTRADICTORY_REVISION",)))))
        conn.execute(bars.insert().values(listing_id=checked.listing_id, session_date=checked.session_date,
                     revision_id=checked.revision_id, payload=_encode(checked),
                     quality_state=checked.quality_state.value,
                     quality_reasons=json.dumps(checked.quality_reasons)))
    return checked


def read_as_known(engine: Engine, listing_id: str, cutoff: datetime) -> tuple[PriceBar, ...]:
    if cutoff.tzinfo is None or cutoff.utcoffset().total_seconds() != 0:
        raise ValueError("UTC cutoff required")
    if not active(engine):
        raise RuntimeError("P02 schema inactive")
    with engine.connect() as conn:
        rows = conn.execute(select(bars.c.payload).where(bars.c.listing_id == listing_id)).scalars().all()
    eligible = [_decode(payload) for payload in rows]
    eligible = [bar for bar in eligible if bar.available_at is not None and bar.available_at <= cutoff]
    counts = {}
    for bar in eligible:
        counts[bar.session_date] = counts.get(bar.session_date, 0) + 1
    eligible = [bar for bar in eligible if bar.quality_state == QualityState.VALID
                and counts[bar.session_date] == 1]
    # A new vendor-adjusted vintage cannot silently replace a historical as-known input.
    return tuple(sorted(eligible, key=lambda b: (b.session_date, b.revision_id)))


def legacy_adjusted_preview(engine: Engine, ticker: str, listing_id: str,
                            *, observed_at: datetime) -> tuple[PriceBar, ...]:
    """Read-only legacy adapter. These rows are never PIT eligible or treated as RAW."""
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT date,open,high,low,close,volume FROM daily_prices WHERE ticker=:ticker ORDER BY date"),
                            {"ticker": ticker}).all()
    result = []
    for row in rows:
        day = date.fromisoformat(row[0]) if isinstance(row[0], str) else row[0]
        result.append(PriceBar(listing_id, "NSE", day, row[1], row[2], row[3], row[4], row[5],
                               "INR", PriceBasis.VENDOR_ADJUSTED, UNKNOWN_VINTAGE,
                               "yfinance", "LEGACY_UNKNOWN_SOURCE", None, observed_at, None,
                               observed_at, observed_at, None, "legacy_read_only", f"legacy:{ticker}:{day}",
                               QualityState.QUARANTINED, ("UNKNOWN_VINTAGE_AND_AVAILABILITY",)))
    return tuple(result)


def quality_summary(engine: Engine) -> dict[str, int]:
    if not active(engine):
        return {"valid": 0, "quarantined": 0}
    with engine.connect() as conn:
        rows = conn.execute(select(bars.c.payload)).scalars().all()
    parsed = [_decode(payload) for payload in rows]
    duplicates = {}
    for item in parsed:
        key = (item.listing_id, item.session_date)
        duplicates[key] = duplicates.get(key, 0) + 1
    counts = {"valid": 0, "quarantined": 0}
    for item in parsed:
        key = (item.listing_id, item.session_date)
        counts["quarantined" if item.quality_state == QualityState.QUARANTINED or duplicates[key] > 1 else "valid"] += 1
    return counts
