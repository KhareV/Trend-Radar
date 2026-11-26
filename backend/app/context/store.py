"""Explicit, additive P10 storage (``tr_context_*``). Never created at startup; never touches v1 tables or P03 generations.

Upgrade is idempotent. Downgrade is logical: the reader is disabled and every row (including tombstones) is kept, so
a restore or re-upgrade loses nothing. The legacy ``fundamentals_cache`` is neither read nor written by this module.
"""
from __future__ import annotations

from base64 import urlsafe_b64decode, urlsafe_b64encode
from hashlib import sha256
from datetime import date, datetime, timezone
import time
import json
from typing import Any

from sqlalchemy import (Column, Date, Index, Integer, MetaData, String, Table, Text, UniqueConstraint, and_, func, inspect, or_, select, text, update)
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError, OperationalError

from app.context.documents import (DocumentState, FilingContext, IssuerLink, MacroContext, NewsContext, OwnershipContext, PeriodType, RefKind, Resolution,
                                   Scope, SourceDocument, SourceType, StatementContext, TextState, UnitScale)

SCHEMA_VERSION = "P10"
metadata = MetaData()
schema_state = Table("tr_context_schema_state", metadata, Column("version", String(16), primary_key=True), Column("active", Integer, nullable=False))
document = Table("tr_context_document", metadata,
    Column("document_id", String(40), primary_key=True),
    Column("source_id", String(128), nullable=False), Column("source_item_id", String(128), nullable=False),
    Column("revision_no", Integer, nullable=False), Column("source_type", String(32), nullable=False),
    Column("state", String(16), nullable=False), Column("text_state", String(24), nullable=False),
    Column("source_url", Text), Column("title", Text), Column("content_hash", String(64)), Column("size_bytes", Integer),
    Column("mime", String(64)), Column("language", String(32)), Column("event_date", Date),
    Column("published_at", String(40)), Column("retrieved_at", String(40), nullable=False), Column("first_seen_at", String(40), nullable=False),
    Column("available_at", String(40), nullable=False), Column("last_seen_at", String(40), nullable=False),
    Column("retention_until", String(40)), Column("revoked_at", String(40)),
    Column("revision_of", String(40)), Column("duplicate_of", String(40)), Column("excerpt", Text),
    Column("flags_json", Text, nullable=False), Column("issuer_links_json", Text, nullable=False), Column("context_json", Text, nullable=False),
    Column("rights_id", String(256), nullable=False), Column("rights_json", Text, nullable=False), Column("rights_mode", String(24), nullable=False),
    Column("fingerprint", String(64)), Column("semantic_key", String(64)), Column("revision_target_item", String(128)), Column("links_resolved_at", String(40)),
    Column("superseded_by", String(40)), Column("superseded_at", String(40)), Column("links_history_json", Text, nullable=False, default="[]"),
    UniqueConstraint("source_id", "source_item_id", "revision_no", name="uq_context_item_revision"))
Index("ix_context_document_hash", document.c.source_id, document.c.content_hash)
Index("ix_context_document_semantic", document.c.source_id, document.c.semantic_key)
Index("ix_context_document_listing", document.c.first_seen_at, document.c.document_id)
link = Table("tr_context_link", metadata,
    Column("document_id", String(40), nullable=False), Column("ref_kind", String(16), nullable=False), Column("ref_value", String(200), nullable=False),
    Column("resolution", String(16), nullable=False), Column("issuer_id", String(64)), Column("instrument_id", String(64)), Column("listing_id", String(64)),
    Column("valid_from", String(40), nullable=False), Column("valid_to", String(40)),
    UniqueConstraint("document_id", "ref_kind", "ref_value", "valid_from", name="uq_context_link"))
Index("ix_context_link_issuer", link.c.issuer_id)
checkpoint = Table("tr_context_checkpoint", metadata,
    Column("source_id", String(128), primary_key=True), Column("cursor", String(256)), Column("etag", String(256)),
    Column("last_modified", String(64)), Column("updated_at", String(40), nullable=False), Column("last_complete_at", String(40)))
attempt = Table("tr_context_attempt", metadata,
    Column("attempt_id", Integer, primary_key=True, autoincrement=True),
    Column("source_id", String(128), nullable=False), Column("started_at", String(40), nullable=False), Column("finished_at", String(40)),
    Column("status", String(24), nullable=False), Column("mode", String(24), nullable=False), Column("pages", Integer, nullable=False, default=0),
    Column("processed", Integer, nullable=False, default=0), Column("ingested", Integer, nullable=False, default=0),
    Column("unchanged", Integer, nullable=False, default=0), Column("duplicates", Integer, nullable=False, default=0),
    Column("superseded", Integer, nullable=False, default=0), Column("quarantined", Integer, nullable=False, default=0),
    Column("skipped_rights", Integer, nullable=False, default=0), Column("next_checkpoint", String(256)), Column("error_class", String(64)))
Index("ix_context_attempt_running", attempt.c.source_id, unique=True, sqlite_where=attempt.c.status == "RUNNING")
quarantine = Table("tr_context_quarantine", metadata,
    Column("quarantine_id", Integer, primary_key=True, autoincrement=True),
    Column("source_id", String(128), nullable=False), Column("source_item_id", String(256), nullable=False),
    Column("content_hash", String(64)), Column("reasons_json", Text, nullable=False), Column("flags_json", Text, nullable=False),
    Column("observed_at", String(40), nullable=False), Column("attempt_id", Integer),
    UniqueConstraint("source_id", "source_item_id", "content_hash", "reasons_json", name="uq_context_quarantine_observation"))


def keys(content_hash: str, context: dict, refs: list[tuple[str, str]], title: str | None, published_iso: str | None, event_date: object) -> tuple[str, str]:
    """(semantic key, fingerprint). One definition, used at ingestion and when an older store is backfilled, so both always agree."""
    semantic = sha256(json.dumps({"hash": content_hash, "context": context, "refs": sorted(refs)}, sort_keys=True).encode()).hexdigest()
    fingerprint = sha256(json.dumps({"semantic": semantic, "title": title, "published": published_iso, "event": str(event_date) if event_date is not None else "None"}, sort_keys=True).encode()).hexdigest()
    return semantic, fingerprint


def iso(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")


def parse_iso(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _context_dict(context: Any) -> dict:
    out = {}
    for key, value in context.__dict__.items():
        out[key] = value.value if hasattr(value, "value") else (value.isoformat() if isinstance(value, date) else value)
    return out


def _context_from(source_type: SourceType, data: dict):
    if source_type is SourceType.CORPORATE_FILING:
        return FilingContext(**data)
    if source_type is SourceType.FINANCIAL_STATEMENT:
        return StatementContext(fiscal_year=data["fiscal_year"], period_type=PeriodType(data["period_type"]), period_end=date.fromisoformat(data["period_end"]),
                                scope=Scope(data["scope"]), filing_type=data["filing_type"], currency=data["currency"], unit_scale=UnitScale(data["unit_scale"]),
                                audited=data["audited"], original_tables_present=data["original_tables_present"])
    if source_type is SourceType.OWNERSHIP_GOVERNANCE:
        return OwnershipContext(data["disclosure_type"], date.fromisoformat(data["as_of_date"]), data["category"])
    if source_type is SourceType.OFFICIAL_MACRO:
        return MacroContext(**data)
    return NewsContext(**data)


def link_dict(link: IssuerLink) -> dict:
    return {"ref_kind": link.ref_kind.value, "ref_value": link.ref_value, "resolution": link.resolution.value, "issuer_id": link.issuer_id,
            "instrument_id": link.instrument_id, "listing_id": link.listing_id, "note": link.note}


def document_row(doc: SourceDocument, *, last_seen_at: datetime, rights: dict, fingerprint: str, semantic_key: str, revision_target_item: str | None = None) -> dict:
    return {"document_id": doc.document_id, "source_id": doc.source_id, "source_item_id": doc.source_item_id, "revision_no": doc.revision_no,
            "source_type": doc.source_type.value, "state": doc.state.value, "text_state": doc.text_state.value, "source_url": doc.source_url, "title": doc.title,
            "content_hash": doc.content_hash, "size_bytes": doc.size_bytes, "mime": doc.mime, "language": doc.language, "event_date": doc.event_date,
            "published_at": iso(doc.published_at), "retrieved_at": iso(doc.retrieved_at), "first_seen_at": iso(doc.first_seen_at),
            "available_at": iso(doc.available_at), "last_seen_at": iso(last_seen_at), "retention_until": iso(doc.retention_until),
            "revoked_at": iso(doc.revoked_at), "revision_of": doc.revision_of, "duplicate_of": doc.duplicate_of, "excerpt": doc.excerpt,
            "flags_json": json.dumps(list(doc.flags)), "issuer_links_json": json.dumps([link_dict(link) for link in doc.issuer_links]),
            "context_json": json.dumps(_context_dict(doc.context), sort_keys=True), "rights_id": doc.rights_id,
            "rights_json": json.dumps(rights, sort_keys=True), "rights_mode": doc.rights_mode,
            "fingerprint": fingerprint, "semantic_key": semantic_key, "revision_target_item": revision_target_item, "links_resolved_at": iso(doc.retrieved_at),
            "superseded_by": None, "superseded_at": None,
            "links_history_json": json.dumps([{"at": iso(doc.retrieved_at), "links": [link_dict(link) for link in doc.issuer_links]}])}


def document_from_row(row: dict) -> SourceDocument:
    """Round-trip for live (non-tombstone) rows; a revoked tombstone intentionally cannot be rebuilt as a full document."""
    source_type = SourceType(row["source_type"])
    return SourceDocument(
        source_id=row["source_id"], source_item_id=row["source_item_id"], revision_no=row["revision_no"], source_type=source_type,
        retrieved_at=parse_iso(row["retrieved_at"]), first_seen_at=parse_iso(row["first_seen_at"]), available_at=parse_iso(row["available_at"]),
        rights_id=row["rights_id"], state=DocumentState(row["state"]), text_state=TextState(row["text_state"]),
        context=_context_from(source_type, json.loads(row["context_json"])), source_url=row["source_url"], title=row["title"],
        content_hash=row["content_hash"], size_bytes=row["size_bytes"], mime=row["mime"], language=row["language"],
        issuer_links=tuple(IssuerLink(RefKind(d["ref_kind"]), d["ref_value"], Resolution(d["resolution"]), d["issuer_id"], d["instrument_id"], d["listing_id"], d["note"])
                           for d in json.loads(row["issuer_links_json"])),
        event_date=row["event_date"], published_at=parse_iso(row["published_at"]), retention_until=parse_iso(row["retention_until"]),
        revoked_at=parse_iso(row["revoked_at"]), revision_of=row["revision_of"], duplicate_of=row["duplicate_of"], excerpt=row["excerpt"],
        flags=tuple(json.loads(row["flags_json"])), rights_mode=row["rights_mode"])


def foreign_tables(engine: Engine) -> set[str]:
    """Any table that is not ours. A context transaction must never be able to block, or be mixed with, another application's data."""
    return {name for name in inspect(engine).get_table_names() if not name.startswith("tr_context_") and not name.startswith("sqlite_")}


class StoreBusy(RuntimeError):
    pass


class ContextStore:
    def __init__(self, engine: Engine):
        self.engine = engine

    # ---- lifecycle ----------------------------------------------------------------------------------
    def upgrade(self) -> None:
        """Idempotent and atomic. The whole migration (rebuilds, new columns, backfills, state row) runs under one write lock in one transaction, so a
        failure leaves the previous schema intact and concurrent upgraders serialise instead of corrupting each other."""
        deadline = time.monotonic() + 30
        while True:
            try:
                conn = self.begin()
                break
            except StoreBusy:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.1)
        try:
            self._upgrade_locked(conn)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _upgrade_locked(self, conn: Connection) -> None:
        self._rebuild_old_link_table(conn)
        metadata.create_all(conn, checkfirst=True)
        self._add_missing_columns(conn)
        self._backfill(conn)
        conn.execute(text("INSERT OR REPLACE INTO tr_context_schema_state (version, active) VALUES (:v, 1)"), {"v": SCHEMA_VERSION})

    def _rebuild_old_link_table(self, conn: Connection) -> None:
        """The first P10 build had a link table without validity intervals and a narrower unique key; SQLite cannot alter a constraint, so rebuild it."""
        existing = inspect(conn)
        if existing.has_table("tr_context_link") and "valid_from" not in {c["name"] for c in existing.get_columns("tr_context_link")}:
            conn.exec_driver_sql("DROP INDEX IF EXISTS ix_context_link_issuer")
            conn.exec_driver_sql("ALTER TABLE tr_context_link RENAME TO tr_context_link_previous")
            link.create(conn)
            conn.exec_driver_sql("INSERT INTO tr_context_link (document_id, ref_kind, ref_value, resolution, issuer_id, instrument_id, listing_id, valid_from, valid_to) "
                                 "SELECT document_id, ref_kind, ref_value, resolution, issuer_id, instrument_id, listing_id, '', NULL FROM tr_context_link_previous")
        if inspect(conn).has_table("tr_context_link_previous"):
            conn.exec_driver_sql("DROP TABLE tr_context_link_previous")                 # also clears the leftover of an earlier non-atomic attempt (links are refilled below)

    def _backfill(self, conn: Connection) -> None:
        """Rows written by an earlier build lack change-detection keys, link history, supersession bookkeeping or link rows; derive them from what is stored
        so an identical re-sighting is 'unchanged' and a point-in-time view is right."""
        for row in [dict(r) for r in conn.execute(select(document).where(document.c.fingerprint.is_(None), document.c.state != "REVOKED", document.c.content_hash.is_not(None))).mappings()]:
            links = json.loads(row["issuer_links_json"])
            semantic, fingerprint = keys(row["content_hash"], json.loads(row["context_json"]), [(item["ref_kind"], item["ref_value"]) for item in links], row["title"], row["published_at"], row["event_date"])
            conn.execute(update(document).where(document.c.document_id == row["document_id"]).values(semantic_key=semantic, fingerprint=fingerprint))
        for row in [dict(r) for r in conn.execute(select(document).where(document.c.links_history_json == "[]", document.c.state != "REVOKED")).mappings()]:
            conn.execute(update(document).where(document.c.document_id == row["document_id"]).values(
                links_history_json=json.dumps([{"at": row["retrieved_at"], "links": json.loads(row["issuer_links_json"])}])))
        for row in [dict(r) for r in conn.execute(select(document).where(document.c.state == "SUPERSEDED", document.c.superseded_by.is_(None))).mappings()]:
            child = conn.execute(select(document.c.document_id, document.c.available_at).where(document.c.revision_of == row["document_id"]).order_by(document.c.revision_no, document.c.document_id).limit(1)).first()
            if child is not None:
                conn.execute(update(document).where(document.c.document_id == row["document_id"]).values(superseded_by=child[0], superseded_at=child[1]))
        have = {r[0] for r in conn.execute(select(link.c.document_id).distinct())}
        for row in [dict(r) for r in conn.execute(select(document).where(document.c.state != "REVOKED", document.c.issuer_links_json != "[]")).mappings()]:
            if row["document_id"] not in have:
                self.write_links(conn, row["document_id"], json.loads(row["issuer_links_json"]), row["links_resolved_at"] or row["retrieved_at"])

    def _add_missing_columns(self, conn: Connection) -> None:
        """Additive migration: a table created by an earlier P10 build gains any column added since. Nothing is dropped or rewritten."""
        existing = inspect(conn)
        for table in metadata.sorted_tables:
            have = {column["name"] for column in existing.get_columns(table.name)}
            for column in table.columns:
                if column.name in have:
                    continue
                kind = column.type.compile(self.engine.dialect)
                default = " NOT NULL DEFAULT '[]'" if column.name == "links_history_json" else " NOT NULL DEFAULT ''" if not column.nullable else ""
                conn.exec_driver_sql(f'ALTER TABLE {table.name} ADD COLUMN {column.name} {kind}{default}')
            for index in table.indexes:
                index.create(conn, checkfirst=True)                           # indexes on columns that were just added

    def downgrade(self) -> None:
        """Logical rollback: disable the reader, keep every row."""
        if inspect(self.engine).has_table("tr_context_schema_state"):
            with self.engine.begin() as conn:
                conn.execute(text("UPDATE tr_context_schema_state SET active=0 WHERE version=:v"), {"v": SCHEMA_VERSION})

    def active(self) -> bool:
        if not inspect(self.engine).has_table("tr_context_schema_state"):
            return False
        with self.engine.connect() as conn:
            return conn.execute(text("SELECT active FROM tr_context_schema_state WHERE version=:v"), {"v": SCHEMA_VERSION}).scalar() == 1

    def state(self) -> str:
        if not inspect(self.engine).has_table("tr_context_schema_state"):
            return "NOT_INITIALISED"
        return "ACTIVE" if self.active() else "DISABLED"

    def last_attempt(self, source_id: str) -> dict | None:
        with self.engine.connect() as conn:
            row = conn.execute(select(attempt).where(attempt.c.source_id == source_id).order_by(attempt.c.attempt_id.desc()).limit(1)).mappings().first()
            return dict(row) if row else None

    def coverage(self, source_id: str) -> dict:
        with self.engine.connect() as conn:
            states = {state: count for state, count in conn.execute(select(document.c.state, func.count()).where(document.c.source_id == source_id).group_by(document.c.state))}
            span = conn.execute(select(func.min(document.c.published_at), func.max(document.c.published_at), func.max(document.c.last_seen_at))
                                .where(document.c.source_id == source_id, document.c.state != "REVOKED")).first()
            unresolved = conn.execute(select(func.count()).where(document.c.source_id == source_id, document.c.state != "REVOKED",
                                                                 document.c.flags_json.like('%"ISSUER_UNRESOLVED"%'))).scalar() or 0
            reasons: dict[str, int] = {}
            quarantined = 0
            for (blob,) in conn.execute(select(quarantine.c.reasons_json).where(quarantine.c.source_id == source_id)):
                quarantined += 1
                for reason in json.loads(blob):
                    reasons[reason] = reasons.get(reason, 0) + 1
            cp = conn.execute(select(checkpoint.c.cursor, checkpoint.c.last_complete_at).where(checkpoint.c.source_id == source_id)).first()
        return {"states": states, "earliest_published_at": span[0], "latest_published_at": span[1], "last_seen_at": span[2], "unresolved": unresolved,
                "quarantined": quarantined, "quarantine_reasons": reasons, "last_complete_at": cp[1] if cp else None, "checkpoint_pending": bool(cp and cp[0])}

    def require_active(self) -> None:
        if not self.active():
            raise RuntimeError("P10 context schema is not explicitly active")

    def begin(self) -> Connection:
        """A write transaction that takes the SQLite write lock immediately (no lost updates between concurrent runners)."""
        conn = self.engine.connect()
        try:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        except OperationalError as exc:
            conn.close()
            raise StoreBusy("the context store is locked by another writer") from None      # no SQL text in the message
        return conn

    # ---- documents ----------------------------------------------------------------------------------
    @staticmethod
    def latest(conn: Connection, source_id: str, source_item_id: str) -> dict | None:
        row = conn.execute(select(document).where(document.c.source_id == source_id, document.c.source_item_id == source_item_id)
                           .order_by(document.c.revision_no.desc()).limit(1)).mappings().first()
        return dict(row) if row else None

    @staticmethod
    def by_semantic(conn: Connection, source_id: str, semantic_key: str, exclude_items: set[str]) -> dict | None:
        """An earlier document with the same bytes AND the same declared context and references, from another item."""
        row = conn.execute(select(document).where(document.c.source_id == source_id, document.c.semantic_key == semantic_key,
                                                  document.c.source_item_id.not_in(exclude_items), document.c.state.in_(("RETAINED", "METADATA_ONLY", "SUPERSEDED")))
                           .order_by(document.c.first_seen_at, document.c.document_id).limit(1)).mappings().first()
        return dict(row) if row else None

    @staticmethod
    def insert(conn: Connection, row: dict) -> bool:
        try:
            conn.execute(document.insert().values(**row))
        except IntegrityError:
            return False
        ContextStore.write_links(conn, row["document_id"], json.loads(row["issuer_links_json"]), row["retrieved_at"])
        return True

    @staticmethod
    def write_links(conn: Connection, document_id: str, items: list[dict], at: str) -> None:
        """Link rows are versioned: each carries the interval during which this system believed it."""
        conn.execute(link.delete().where(link.c.document_id == document_id, link.c.valid_from == at))    # a repeat pass at the same instant replaces its own rows
        for item in items:
            conn.execute(link.insert().values(document_id=document_id, ref_kind=item["ref_kind"], ref_value=item["ref_value"], resolution=item["resolution"],
                                              issuer_id=item["issuer_id"], instrument_id=item["instrument_id"], listing_id=item["listing_id"], valid_from=at, valid_to=None))

    @staticmethod
    def close_links(conn: Connection, document_id: str, at: str) -> None:
        conn.execute(link.update().where(link.c.document_id == document_id, link.c.valid_to.is_(None)).values(valid_to=at))

    @staticmethod
    def delete_links(conn: Connection, document_id: str) -> None:
        conn.execute(link.delete().where(link.c.document_id == document_id))

    @staticmethod
    def supersede(conn: Connection, row: dict, by_document_id: str, at: str) -> None:
        """Durable supersession: who replaced this document and from when. A live document becomes SUPERSEDED; an expired one keeps its state."""
        values = {"superseded_by": by_document_id, "superseded_at": at}
        if row["state"] in ("RETAINED", "METADATA_ONLY", "DUPLICATE"):
            values["state"] = "SUPERSEDED"
        conn.execute(update(document).where(document.c.document_id == row["document_id"]).values(**values))

    @staticmethod
    def set_fields(conn: Connection, document_id: str, **values: Any) -> None:
        conn.execute(update(document).where(document.c.document_id == document_id).values(**values))

    @staticmethod
    def hash_in_use(conn: Connection, content_hash: str, *, excluding: str | None = None) -> bool:
        query = select(func.count()).where(document.c.content_hash == content_hash, document.c.text_state == "HELD")
        if excluding:
            query = query.where(document.c.document_id != excluding)
        return (conn.execute(query).scalar() or 0) > 0

    def held_hashes(self) -> set[str]:
        with self.engine.connect() as conn:
            return {row[0] for row in conn.execute(select(document.c.content_hash).where(document.c.text_state == "HELD", document.c.content_hash.is_not(None)))}

    def get(self, document_id: str) -> dict | None:
        with self.engine.connect() as conn:
            row = conn.execute(select(document).where(document.c.document_id == document_id)).mappings().first()
            return dict(row) if row else None

    def all_documents(self) -> list[dict]:
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(select(document).order_by(document.c.first_seen_at, document.c.document_id)).mappings()]

    def page(self, *, source_id: str | None, source_type: str | None, issuer_id: str | None, limit: int, cursor: str | None,
             available_by: datetime | None = None, allowed_sources: set[str] | None = None) -> tuple[list[dict], str | None, int, int]:
        """Live documents newest-first: (rows, next cursor, matching total, tombstones withheld). Only documents available by ``available_by``."""
        clauses = [document.c.state != "REVOKED"]
        if available_by is not None:
            clauses.append(document.c.available_at <= iso(available_by))
        if allowed_sources is not None:
            clauses.append(document.c.source_id.in_(sorted(allowed_sources)) if allowed_sources else text("1=0"))
        if source_id:
            clauses.append(document.c.source_id == source_id)
        if source_type:
            clauses.append(document.c.source_type == source_type)
        if issuer_id:
            moment = iso(available_by) if available_by is not None else iso(datetime.now(timezone.utc))
            clauses.append(document.c.document_id.in_(select(link.c.document_id).where(link.c.issuer_id == issuer_id, link.c.valid_from <= moment,
                                                                                     or_(link.c.valid_to.is_(None), link.c.valid_to > moment))))
        with self.engine.connect() as conn:
            total = conn.execute(select(func.count()).select_from(document).where(and_(*clauses))).scalar() or 0
            tombstone_query = select(func.count()).select_from(document).where(document.c.state == "REVOKED")
            if source_id:
                tombstone_query = tombstone_query.where(document.c.source_id == source_id)
            if source_type:
                tombstone_query = tombstone_query.where(document.c.source_type == source_type)
            if issuer_id:
                tombstone_query = tombstone_query.where(text("1=0"))                          # tombstones carry no identity links, so they cannot match an issuer filter
            if available_by is not None:
                tombstone_query = tombstone_query.where(document.c.available_at <= iso(available_by))      # a tombstone first seen after as_of is later knowledge
            withheld = conn.execute(tombstone_query).scalar() or 0
            query = select(document).where(and_(*clauses))
            if cursor:
                seen, ident = self.decode_cursor(cursor)
                query = query.where(or_(document.c.first_seen_at < seen, and_(document.c.first_seen_at == seen, document.c.document_id > ident)))
            rows = [dict(row) for row in conn.execute(query.order_by(document.c.first_seen_at.desc(), document.c.document_id).limit(limit + 1)).mappings()]
        more = len(rows) > limit
        rows = rows[:limit]
        token = urlsafe_b64encode(json.dumps([rows[-1]["first_seen_at"], rows[-1]["document_id"]]).encode()).decode().rstrip("=") if more and rows else None
        return rows, token, total, withheld

    @staticmethod
    def decode_cursor(cursor: str) -> tuple[str, str]:
        """Strictly typed: a tampered cursor is a ValueError, never a driver error."""
        try:
            seen, ident = json.loads(urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
            if not isinstance(seen, str) or not isinstance(ident, str) or len(ident) > 64 or len(seen) > 40:
                raise ValueError
            datetime.fromisoformat(seen)
        except Exception as exc:
            raise ValueError("INVALID_CURSOR") from exc
        return seen, ident

    @staticmethod
    def purge_quarantine(conn: Connection, source_id: str) -> None:
        conn.execute(quarantine.delete().where(quarantine.c.source_id == source_id))

    # ---- checkpoints / attempts / quarantine -----------------------------------------------------------
    @staticmethod
    def get_checkpoint(conn: Connection, source_id: str) -> dict | None:
        row = conn.execute(select(checkpoint).where(checkpoint.c.source_id == source_id)).mappings().first()
        return dict(row) if row else None

    @staticmethod
    def put_checkpoint(conn: Connection, source_id: str, *, cursor: str | None, etag: str | None, last_modified: str | None, at: datetime, complete: bool) -> None:
        existing = conn.execute(select(checkpoint.c.last_complete_at).where(checkpoint.c.source_id == source_id)).first()
        complete_at = iso(at) if complete else (existing[0] if existing else None)
        conn.execute(text("INSERT OR REPLACE INTO tr_context_checkpoint (source_id, cursor, etag, last_modified, updated_at, last_complete_at) VALUES (:s,:c,:e,:m,:u,:l)"),
                     {"s": source_id, "c": cursor, "e": etag, "m": last_modified, "u": iso(at), "l": complete_at})

    @staticmethod
    def quarantine_item(conn: Connection, *, source_id: str, source_item_id: str, content_hash: str | None, reasons: list[str], flags: list[str], at: datetime, attempt_id: int | None) -> bool:
        try:
            conn.execute(quarantine.insert().values(source_id=source_id, source_item_id=str(source_item_id)[:256], content_hash=content_hash or "-",   # "-" keeps the unique key effective
                                                    reasons_json=json.dumps(sorted(reasons)), flags_json=json.dumps(sorted(flags)), observed_at=iso(at), attempt_id=attempt_id))
            return True
        except IntegrityError:
            return False                                            # the same observation is recorded once

    def recover_interrupted(self, at: datetime) -> int:
        """Explicit restart recovery: attempts left RUNNING by a dead process become INTERRUPTED; checkpoints are untouched."""
        with self.engine.begin() as conn:
            result = conn.execute(update(attempt).where(attempt.c.status == "RUNNING").values(status="INTERRUPTED", finished_at=iso(at), error_class="PROCESS_INTERRUPTED"))
            return result.rowcount or 0
