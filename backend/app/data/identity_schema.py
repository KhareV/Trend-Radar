"""Explicit, additive P01 schema migration; never run during app startup.

Rollback deactivates the v2 schema marker and preserves review/provenance rows.
Old readers remain on the untouched v1 tables. Production execution requires
separate owner approval and a backup.
"""
from __future__ import annotations

from hashlib import sha256
import json

from sqlalchemy import (MetaData, Table, Column, String, Date, DateTime, Integer,
                        ForeignKey, Text, CheckConstraint, select, inspect)
from sqlalchemy.engine import Engine

from app.data.identity import stable_id
from app.data.membership import UniverseImport


metadata = MetaData()
schema_state = Table("tr_identity_schema_state", metadata,
    Column("version", String(16), primary_key=True),
    Column("active", Integer, nullable=False))
issuer = Table("tr_issuer", metadata,
    Column("issuer_id", String(32), primary_key=True),
    Column("legal_name", Text, nullable=False),
    Column("identity_state", String(16), nullable=False),
    Column("source_refs_json", Text, nullable=False),
    Column("valid_from", Date), Column("valid_to", Date),
    Column("known_at", DateTime(timezone=True)))
instrument = Table("tr_instrument", metadata,
    Column("instrument_id", String(32), primary_key=True),
    Column("issuer_id", String(32), ForeignKey("tr_issuer.issuer_id"), nullable=False),
    Column("isin", String(12)), Column("class_name", String(64), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("valid_from", Date, nullable=False), Column("valid_to", Date),
    Column("identity_state", String(16), nullable=False),
    Column("known_at", DateTime(timezone=True)),
    Column("source_refs_json", Text, nullable=False),
    CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="instrument_interval"))
listing = Table("tr_listing", metadata,
    Column("listing_id", String(32), primary_key=True),
    Column("instrument_id", String(32), ForeignKey("tr_instrument.instrument_id"), nullable=False),
    Column("exchange", String(8), nullable=False), Column("series", String(8), nullable=False),
    Column("market_status", String(16), nullable=False),
    Column("known_at", DateTime(timezone=True)),
    Column("source_refs_json", Text, nullable=False),
    Column("valid_from", Date, nullable=False), Column("valid_to", Date),
    CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="listing_interval"))
alias = Table("tr_symbol_alias", metadata,
    Column("alias_id", String(32), primary_key=True),
    Column("listing_id", String(32), ForeignKey("tr_listing.listing_id"), nullable=False),
    Column("provider", String(64), nullable=False), Column("code", String(64), nullable=False),
    Column("valid_from", Date, nullable=False), Column("valid_to", Date),
    Column("known_at", DateTime(timezone=True), nullable=False),
    Column("source_id", String(128), nullable=False))
revision = Table("tr_universe_revision", metadata,
    Column("revision_id", String(32), primary_key=True),
    Column("universe_id", String(128), nullable=False),
    Column("source_id", String(128), nullable=False),
    Column("effective_session_date", Date, nullable=False),
    Column("available_at", DateTime(timezone=True), nullable=False),
    Column("membership_digest", String(64), nullable=False),
    Column("rights_id", String(128)))
membership = Table("tr_membership_interval", metadata,
    Column("revision_id", String(32), ForeignKey("tr_universe_revision.revision_id"), primary_key=True),
    Column("listing_id", String(32), ForeignKey("tr_listing.listing_id"), primary_key=True),
    Column("valid_from", Date, nullable=False), Column("valid_to", Date),
    Column("known_at", DateTime(timezone=True), nullable=False),
    Column("source_row", Integer, nullable=False))
review = Table("tr_identity_review", metadata,
    Column("review_id", String(32), primary_key=True),
    Column("revision_id", String(32), ForeignKey("tr_universe_revision.revision_id"), nullable=False),
    Column("source_row", Integer, nullable=False), Column("reason", String(128), nullable=False),
    Column("raw_digest", String(64), nullable=False), Column("resolution", String(32)))
rights = Table("tr_source_rights", metadata,
    Column("rights_id", String(128), primary_key=True),
    Column("provider", String(128), nullable=False), Column("dataset", String(128), nullable=False),
    Column("jurisdiction", String(32), nullable=False), Column("operation", String(40), nullable=False),
    Column("asset_field", String(128), nullable=False), Column("agreement_ref", String(128), nullable=False),
    Column("agreement_version", String(64), nullable=False), Column("permitted", Integer, nullable=False),
    Column("reviewed_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True)), Column("revoked_at", DateTime(timezone=True)),
    Column("retention_until", DateTime(timezone=True)), Column("review_due", DateTime(timezone=True)))


def upgrade_identity_schema(engine: Engine) -> None:
    metadata.create_all(engine)
    with engine.begin() as connection:
        current = connection.execute(select(schema_state.c.version).where(
            schema_state.c.version == "P01")).first()
        if current:
            connection.execute(schema_state.update().where(schema_state.c.version == "P01").values(active=1))
        else:
            connection.execute(schema_state.insert().values(version="P01", active=1))


def downgrade_identity_schema(engine: Engine) -> None:
    """Logical rollback: disable v2 readers without destroying mapping evidence."""
    with engine.begin() as connection:
        connection.execute(schema_state.update().where(schema_state.c.version == "P01").values(active=0))


def identity_schema_active(engine: Engine) -> bool:
    if "tr_identity_schema_state" not in inspect(engine).get_table_names():
        return False
    with engine.connect() as connection:
        return connection.execute(select(schema_state.c.active).where(
            schema_state.c.version == "P01")).scalar_one_or_none() == 1


def persist_universe_import(engine: Engine, imported: UniverseImport) -> None:
    """Atomically stage a reviewed/provisional import; never publish it.

    Caller must explicitly upgrade on a disposable or approved database first.
    Real-source activation is a separate rights decision, never implied here.
    """
    if not identity_schema_active(engine):
        raise RuntimeError("P01 identity schema inactive")
    by_row = {d.row_number: d for d in imported.dispositions}
    with engine.begin() as connection:
        existing = connection.execute(select(revision.c.membership_digest).where(
            revision.c.revision_id == imported.revision.revision_id)).scalar_one_or_none()
        if existing is not None:
            if existing != imported.revision.membership_digest:
                raise ValueError("revision digest collision")
            return
        connection.execute(revision.insert().values(
            revision_id=imported.revision.revision_id,
            universe_id=imported.revision.universe_id, source_id=imported.revision.source_id,
            effective_session_date=imported.revision.effective_session_date,
            available_at=imported.revision.available_at,
            membership_digest=imported.revision.membership_digest,
            rights_id=imported.revision.rights_id))
        for item in imported.memberships:
            disposition = by_row[item.source_row]
            legal_name = disposition.source_name or disposition.symbol or "UNRESOLVED"
            old_name = connection.execute(select(issuer.c.legal_name).where(
                issuer.c.issuer_id == item.issuer_id)).scalar_one_or_none()
            if old_name is not None and old_name != legal_name:
                raise ValueError("issuer name change requires explicit transition review")
            if old_name is None:
                connection.execute(issuer.insert().values(
                    issuer_id=item.issuer_id, legal_name=legal_name,
                    identity_state=item.identity_state,
                    source_refs_json=json.dumps([imported.revision.source_id]),
                    valid_from=item.valid_from, valid_to=item.valid_to,
                    known_at=item.known_at))
                connection.execute(instrument.insert().values(
                    instrument_id=item.instrument_id, issuer_id=item.issuer_id,
                    isin=disposition.source_isin, class_name="legacy_csv_provisional", currency="INR",
                    valid_from=item.valid_from, valid_to=item.valid_to,
                    identity_state=item.identity_state, known_at=item.known_at,
                    source_refs_json=json.dumps([imported.revision.source_id])))
                connection.execute(listing.insert().values(
                    listing_id=item.listing_id, instrument_id=item.instrument_id,
                    exchange=disposition.exchange, series=disposition.series,
                    market_status="UNKNOWN", valid_from=item.valid_from,
                    valid_to=item.valid_to, known_at=item.known_at,
                    source_refs_json=json.dumps([imported.revision.source_id])))
                if item.legacy_ticker:
                    connection.execute(alias.insert().values(
                        alias_id=stable_id("lst", imported.revision.source_id,
                                           "yfinance:" + item.legacy_ticker),
                        listing_id=item.listing_id, provider="yfinance",
                        code=item.legacy_ticker, valid_from=item.valid_from,
                        valid_to=item.valid_to, known_at=item.known_at,
                        source_id=imported.revision.source_id))
            connection.execute(membership.insert().values(
                revision_id=item.revision_id, listing_id=item.listing_id,
                valid_from=item.valid_from, valid_to=item.valid_to,
                known_at=item.known_at, source_row=item.source_row))
        for disposition in imported.dispositions:
            if disposition.disposition == "CONFLICTED":
                raw_digest = sha256(json.dumps(disposition.__dict__, sort_keys=True).encode()).hexdigest()
                connection.execute(review.insert().values(
                    review_id=stable_id("rev", imported.revision.revision_id,
                                        str(disposition.row_number)),
                    revision_id=imported.revision.revision_id,
                    source_row=disposition.row_number, reason=disposition.reason,
                    raw_digest=raw_digest, resolution=None))
