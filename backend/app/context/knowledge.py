"""Additive P11 storage: events, clusters, claims, entity links, financial-fact revisions and normalization markers.

Tables are ``tr_context_*`` so they live beside the P10 tables in the same dedicated file (and in the same transactions), but they have their
own schema-state row, upgrade and logical downgrade: P10 keeps working when this layer is absent or disabled. Fact, claim and event rows are
immutable history: a correction adds a revision that links to the previous one; the only columns ever updated are the rights ``withheld_*``
markers and an event/claim ``status``, and withholding clears restricted content while keeping lawful audit metadata (ids, clocks, hashes of nothing
restricted, concept, period).
"""
from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import Column, Index, Integer, MetaData, String, Table, Text, UniqueConstraint, inspect, select, text, update
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError, OperationalError

from app.context.store import StoreBusy

SCHEMA_VERSION = "P11"
metadata = MetaData()
state_table = Table("tr_context_knowledge_state", metadata, Column("version", String(16), primary_key=True), Column("active", Integer, nullable=False))

cluster = Table("tr_context_cluster", metadata,
    Column("cluster_id", String(40), primary_key=True), Column("event_type", String(40), nullable=False), Column("issuer_ids_json", Text, nullable=False),
    Column("event_date", String(10)), Column("created_at", String(40), nullable=False))

event = Table("tr_context_event", metadata,
    Column("event_id", String(40), primary_key=True), Column("cluster_id", String(40), nullable=False), Column("event_type", String(40), nullable=False),
    Column("taxonomy_version", String(32), nullable=False), Column("rule_version", String(32), nullable=False), Column("status", String(16), nullable=False),
    Column("document_id", String(40), nullable=False), Column("source_id", String(128), nullable=False), Column("source_authority", Integer, nullable=False),
    Column("issuer_ids_json", Text, nullable=False), Column("occurred_date", String(10)), Column("effective_date", String(10)),
    Column("published_at", String(40)), Column("disseminated_at", String(40)), Column("retrieved_at", String(40), nullable=False),
    Column("first_seen_at", String(40), nullable=False), Column("available_at", String(40), nullable=False),
    Column("time_state", String(16), nullable=False), Column("time_flags_json", Text, nullable=False), Column("pit_eligible", Integer, nullable=False),
    Column("revision_no", Integer, nullable=False), Column("supersedes_event_id", String(40)),
    Column("withheld_at", String(40)), Column("withheld_reason", String(40)), Column("status_at", String(40)),
    UniqueConstraint("document_id", "event_type", "revision_no", name="uq_context_event_doc"))
Index("ix_context_event_cluster", event.c.cluster_id)
Index("ix_context_event_available", event.c.available_at, event.c.event_id)

claim = Table("tr_context_claim", metadata,
    Column("claim_id", String(40), primary_key=True), Column("event_id", String(40)), Column("document_id", String(40), nullable=False),
    Column("document_hash", String(64), nullable=False), Column("span_start", Integer), Column("span_end", Integer), Column("span_digest", String(64)),
    Column("view_digest", String(64)), Column("subject", String(200), nullable=False), Column("relation", String(64), nullable=False),
    Column("object", String(400)), Column("unit", String(40)), Column("time_window", String(80)), Column("verification_state", String(32), nullable=False),
    Column("status", String(16), nullable=False), Column("supersedes_claim_id", String(40)), Column("extraction_method", String(40), nullable=False),
    Column("rule_version", String(32), nullable=False), Column("first_known_at", String(40), nullable=False), Column("created_at", String(40), nullable=False),
    Column("claim_key", String(64), nullable=False), Column("withheld_at", String(40)), Column("withheld_reason", String(40)), Column("status_at", String(40)))
Index("ix_context_claim_key", claim.c.claim_key)
Index("ix_context_claim_event", claim.c.event_id)

claim_link = Table("tr_context_claim_link", metadata,
    Column("claim_id", String(40), nullable=False), Column("other_claim_id", String(40), nullable=False), Column("link_type", String(16), nullable=False),
    UniqueConstraint("claim_id", "other_claim_id", "link_type", name="uq_context_claim_link"))

entity_link = Table("tr_context_entity_link", metadata,
    Column("link_id", String(40), primary_key=True), Column("owner_kind", String(8), nullable=False), Column("owner_id", String(40), nullable=False),
    Column("mention", String(200), nullable=False), Column("status", String(12), nullable=False), Column("issuer_id", String(64)),
    Column("instrument_ids_json", Text, nullable=False), Column("listing_ids_json", Text, nullable=False), Column("basis", String(40), nullable=False),
    Column("valid_at", String(40), nullable=False), Column("candidates_json", Text, nullable=False), Column("role", String(16), nullable=False))
Index("ix_context_entity_owner", entity_link.c.owner_kind, entity_link.c.owner_id)

fact = Table("tr_context_fact", metadata,
    Column("revision_id", String(40), primary_key=True), Column("fact_id", String(40), nullable=False), Column("revision_no", Integer, nullable=False),
    Column("issuer_id", String(64), nullable=False), Column("concept", String(48), nullable=False), Column("taxonomy_version", String(32), nullable=False),
    Column("label_map_version", String(32)), Column("period_start", String(10), nullable=False), Column("period_end", String(10), nullable=False),
    Column("period_type", String(16), nullable=False), Column("consolidation", String(14), nullable=False), Column("sector_class", String(12), nullable=False),
    Column("currency", String(3)), Column("scale", String(10)), Column("value_state", String(14), nullable=False),
    Column("value_reported", String(60)), Column("value_base", String(60)), Column("raw_label", String(200)), Column("audit_status", String(14), nullable=False),
    Column("derivation", String(10), nullable=False), Column("derivation_json", Text, nullable=False), Column("extraction_method", String(40), nullable=False),
    Column("document_id", String(40), nullable=False), Column("source_item_id", String(128), nullable=False), Column("source_id", String(128), nullable=False),
    Column("document_revision", Integer, nullable=False), Column("document_hash", String(64), nullable=False),
    Column("span_start", Integer), Column("span_end", Integer), Column("span_digest", String(64)), Column("view_digest", String(64)),
    Column("filing_published_at", String(40)), Column("first_known_at", String(40), nullable=False), Column("pit_eligible", Integer, nullable=False),
    Column("supersedes_revision_id", String(40)), Column("created_at", String(40), nullable=False),
    Column("withheld_at", String(40)), Column("withheld_reason", String(40)),
    UniqueConstraint("fact_id", "revision_no", name="uq_context_fact_revision"))
Index("ix_context_fact_lookup", fact.c.issuer_id, fact.c.concept, fact.c.period_end)
Index("ix_context_fact_known", fact.c.fact_id, fact.c.first_known_at)

fact_source = Table("tr_context_fact_source", metadata,
    Column("revision_id", String(40), nullable=False), Column("document_id", String(40), nullable=False), Column("document_hash", String(64), nullable=False),
    Column("span_start", Integer), Column("span_end", Integer), Column("span_digest", String(64)), Column("observed_at", String(40), nullable=False),
    UniqueConstraint("revision_id", "document_id", name="uq_context_fact_source"))

fact_withdrawal = Table("tr_context_fact_withdrawal", metadata,
    Column("fact_id", String(40), nullable=False), Column("revision_id", String(40), nullable=False), Column("document_id", String(40), nullable=False),
    Column("withdrawn_at", String(40), nullable=False), UniqueConstraint("fact_id", "document_id", name="uq_context_fact_withdrawal"))
Index("ix_context_fact_withdrawal", fact_withdrawal.c.fact_id)

marker = Table("tr_context_normalization", metadata,
    Column("document_id", String(40), primary_key=True), Column("input_key", String(64), nullable=False), Column("status", String(16), nullable=False),
    Column("counts_json", Text, nullable=False), Column("at", String(40), nullable=False))

rejection = Table("tr_context_extraction_rejection", metadata,
    Column("rejection_id", Integer, primary_key=True, autoincrement=True), Column("document_id", String(40), nullable=False), Column("reasons_json", Text, nullable=False),
    Column("at", String(40), nullable=False), UniqueConstraint("document_id", "reasons_json", name="uq_context_extraction_rejection"))


def _same(table: str, *columns: str) -> str:
    return " AND ".join(f"NEW.{c} IS OLD.{c}" for c in columns)


def _same(*columns: str) -> str:
    return " AND ".join(f"NEW.{c} IS OLD.{c}" for c in columns)


# History cannot be rewritten even by a bug or a stray SQL statement. A fact revision may only be WITHHELD (content cleared, withheld_at set, once); an event
# or claim may additionally change status (ACTIVE -> SUPERSEDED/WITHDRAWN) together with its status_at. Nothing can be deleted, and INSERT OR REPLACE over an
# existing key is refused (SQLite would otherwise replace the row without firing the update trigger).
_FACT_CORE = ("revision_id", "fact_id", "revision_no", "issuer_id", "concept", "taxonomy_version", "period_start", "period_end", "period_type", "consolidation", "sector_class",
              "currency", "scale", "value_state", "audit_status", "derivation", "extraction_method", "document_id", "source_item_id", "source_id", "document_revision", "document_hash",
              "filing_published_at", "first_known_at", "pit_eligible", "supersedes_revision_id", "created_at")
_CLAIM_CORE = ("claim_id", "event_id", "document_id", "document_hash", "subject", "relation", "unit", "verification_state", "supersedes_claim_id", "extraction_method",
               "rule_version", "first_known_at", "created_at", "claim_key")
_EVENT_CORE = ("event_id", "cluster_id", "event_type", "taxonomy_version", "rule_version", "document_id", "source_id", "source_authority", "issuer_ids_json", "occurred_date", "effective_date",
               "published_at", "disseminated_at", "retrieved_at", "first_seen_at", "available_at", "time_state", "time_flags_json", "pit_eligible", "revision_no", "supersedes_event_id")
_WITHHOLD = "(OLD.withheld_at IS NULL AND NEW.withheld_at IS NOT NULL)"
_STATUS = "(NEW.status IS OLD.status AND NEW.status_at IS OLD.status_at OR (OLD.status = 'ACTIVE' AND NEW.status IN ('SUPERSEDED', 'WITHDRAWN') AND NEW.status_at IS NOT NULL))"


def _guard(name: str, table: str, condition: str, message: str) -> str:
    return f"CREATE TRIGGER {name} BEFORE UPDATE ON {table} WHEN NOT ({condition}) BEGIN SELECT RAISE(ABORT, '{message}'); END"


def _no(name: str, table: str, action: str, message: str) -> str:
    return f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, '{message}'); END"


def _no_replace(table: str, key: str) -> str:
    return (f"CREATE TRIGGER {table}_no_replace BEFORE INSERT ON {table} WHEN EXISTS (SELECT 1 FROM {table} WHERE {key} = NEW.{key}) "
            f"BEGIN SELECT RAISE(ABORT, 'rows are immutable: an existing key cannot be replaced'); END")


TRIGGERS = (
    _guard("tr_context_fact_immutable", "tr_context_fact", f"OLD.withheld_at IS NULL AND NEW.withheld_at IS NOT NULL AND {_same(*_FACT_CORE)}", "fact revisions are immutable: only withholding is allowed"),
    _no("tr_context_fact_no_delete", "tr_context_fact", "DELETE", "fact revisions cannot be deleted"),
    _no_replace("tr_context_fact", "revision_id"),
    _guard("tr_context_claim_immutable", "tr_context_claim",
           f"{_same(*_CLAIM_CORE)} AND {_STATUS} AND ((NEW.object IS OLD.object AND NEW.time_window IS OLD.time_window AND NEW.span_start IS OLD.span_start AND NEW.span_end IS OLD.span_end "
           f"AND NEW.span_digest IS OLD.span_digest AND NEW.view_digest IS OLD.view_digest AND NEW.withheld_at IS OLD.withheld_at AND NEW.withheld_reason IS OLD.withheld_reason) OR {_WITHHOLD})",
           "claims are immutable: only a status change or withholding is allowed"),
    _no("tr_context_claim_no_delete", "tr_context_claim", "DELETE", "claims cannot be deleted"),
    _no_replace("tr_context_claim", "claim_id"),
    _guard("tr_context_event_immutable", "tr_context_event",
           f"{_same(*_EVENT_CORE)} AND {_STATUS} AND ((NEW.withheld_at IS OLD.withheld_at AND NEW.withheld_reason IS OLD.withheld_reason) OR {_WITHHOLD})",
           "events are immutable: only a status change or withholding is allowed"),
    _no("tr_context_event_no_delete", "tr_context_event", "DELETE", "events cannot be deleted"),
    _no_replace("tr_context_event", "event_id"),
    _no("tr_context_cluster_no_update", "tr_context_cluster", "UPDATE", "clusters are immutable"),
    _no("tr_context_cluster_no_delete", "tr_context_cluster", "DELETE", "clusters cannot be deleted"),
    _no_replace("tr_context_cluster", "cluster_id"),
    _guard("tr_context_entity_link_immutable", "tr_context_entity_link", f"{_same('link_id', 'owner_kind', 'owner_id', 'status', 'issuer_id', 'instrument_ids_json', 'listing_ids_json', 'basis', 'valid_at', 'candidates_json', 'role')} "
           "AND (NEW.mention IS OLD.mention OR NEW.mention = '')", "entity links are immutable: only the printed name can be cleared"),
    _no("tr_context_entity_link_no_delete", "tr_context_entity_link", "DELETE", "entity links cannot be deleted"),
    _no_replace("tr_context_entity_link", "link_id"),
    _no("tr_context_fact_source_no_update", "tr_context_fact_source", "UPDATE", "fact sources are immutable"),
    _no("tr_context_claim_link_no_update", "tr_context_claim_link", "UPDATE", "claim links are immutable"),
    _no("tr_context_fact_withdrawal_no_update", "tr_context_fact_withdrawal", "UPDATE", "withdrawals are immutable"),
    _no("tr_context_fact_withdrawal_no_delete", "tr_context_fact_withdrawal", "DELETE", "withdrawals cannot be deleted"),
)
TRIGGER_NAMES = tuple(re.match(r"CREATE TRIGGER (\S+)", t).group(1) for t in TRIGGERS)


class KnowledgeStore:
    def __init__(self, engine: Engine):
        self.engine = engine

    # ---- lifecycle -----------------------------------------------------------------------------------
    def upgrade(self) -> None:
        conn = self.begin()
        try:
            metadata.create_all(conn, checkfirst=True)
            for name, statement in zip(TRIGGER_NAMES, TRIGGERS):
                conn.exec_driver_sql(f"DROP TRIGGER IF EXISTS {name}")                  # always recreated, so a stale body can never survive an upgrade
                conn.exec_driver_sql(statement)
            conn.execute(text("INSERT OR REPLACE INTO tr_context_knowledge_state (version, active) VALUES (:v, 1)"), {"v": SCHEMA_VERSION})
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def downgrade(self) -> None:
        """Logical rollback: the P11 readers stop, every row (including withheld ones) is kept; P10 is unaffected."""
        if inspect(self.engine).has_table("tr_context_knowledge_state"):
            with self.engine.begin() as conn:
                conn.execute(text("UPDATE tr_context_knowledge_state SET active=0 WHERE version=:v"), {"v": SCHEMA_VERSION})

    def state(self) -> str:
        if not inspect(self.engine).has_table("tr_context_knowledge_state"):
            return "NOT_INITIALISED"
        with self.engine.connect() as conn:
            return "ACTIVE" if conn.execute(text("SELECT active FROM tr_context_knowledge_state WHERE version=:v"), {"v": SCHEMA_VERSION}).scalar() == 1 else "DISABLED"

    def triggers_intact(self) -> bool:
        with self.engine.connect() as conn:
            present = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'trigger'"))}
        return set(TRIGGER_NAMES) <= present

    def require_active(self) -> None:
        if self.state() != "ACTIVE":
            raise RuntimeError("P11 knowledge schema is not explicitly active")
        if not self.triggers_intact():
            raise RuntimeError("P11 immutability triggers are missing; run the P11 upgrade")

    def begin(self) -> Connection:
        conn = self.engine.connect()
        try:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        except OperationalError:
            conn.close()
            raise StoreBusy("the context store is locked by another writer") from None
        return conn

    # ---- generic helpers -----------------------------------------------------------------------------
    @staticmethod
    def insert(conn: Connection, table: Table, row: dict[str, Any]) -> bool:
        try:
            conn.execute(table.insert().values(**row))
            return True
        except IntegrityError:
            return False

    @staticmethod
    def one(conn: Connection, table: Table, **where: Any) -> dict | None:
        query = select(table)
        for key, value in where.items():
            query = query.where(table.c[key] == value)
        row = conn.execute(query.limit(1)).mappings().first()
        return dict(row) if row else None

    def all(self, table: Table, order: Any = None) -> list[dict]:
        with self.engine.connect() as conn:
            query = select(table)
            if order is not None:
                query = query.order_by(order)
            return [dict(r) for r in conn.execute(query).mappings()]

    # ---- fact revisions ------------------------------------------------------------------------------
    @staticmethod
    def latest_revision(conn: Connection, fact_id: str) -> dict | None:
        row = conn.execute(select(fact).where(fact.c.fact_id == fact_id).order_by(fact.c.revision_no.desc()).limit(1)).mappings().first()
        return dict(row) if row else None

    @staticmethod
    def dumps(value: Any) -> str:
        return json.dumps(value, sort_keys=True)
