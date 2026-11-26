"""P13 append-only SQLite revisions; explicit upgrade, logical rollback. No startup writes."""
from __future__ import annotations
import json
import re
import unicodedata
from datetime import date, datetime, timezone
from typing import Literal
from pydantic import Field, model_validator
from sqlalchemy import Column, Index, Integer, MetaData, String, Table, Text, UniqueConstraint, inspect, select, text
from app.serving.contracts import StrictModel
from app.context.macro_series import CATALOG, ObservationInput, utc
from app.context.relationship_contracts import RelationshipType

metadata = MetaData()
# An append-only log: the newest row is the current state, so activation and rollback are themselves history and the table is immutable too.
state = Table('tr_context_relationship_state', metadata, Column('seq', Integer, primary_key=True, autoincrement=True), Column('version', String, nullable=False),
              Column('active', Integer, nullable=False), Column('at', String, nullable=False))
edge = Table('tr_context_relationship_revision', metadata,
    Column('revision_id', String, primary_key=True), Column('edge_id', String, nullable=False), Column('revision_no', Integer, nullable=False),
    Column('available_at', String, nullable=False), Column('from_entity', String, nullable=False), Column('to_entity', String, nullable=False),
    Column('status', String, nullable=False), Column('payload', Text, nullable=False), Column('recorded_at', String, nullable=False, server_default=''),
    UniqueConstraint('edge_id', 'revision_no'))
Index('ix_p13_edge_known', edge.c.available_at, edge.c.edge_id)
Index('ix_p13_edge_from', edge.c.from_entity, edge.c.available_at)
Index('ix_p13_edge_to', edge.c.to_entity, edge.c.available_at)
observation = Table('tr_context_macro_observation', metadata,
    Column('observation_id', String, primary_key=True), Column('series_id', String, nullable=False), Column('period', String, nullable=False),
    Column('available_at', String, nullable=False), Column('payload', Text, nullable=False), Column('recorded_at', String, nullable=False, server_default=''),
    UniqueConstraint('series_id', 'period', 'available_at'))
Index('ix_p13_macro_known', observation.c.series_id, observation.c.period, observation.c.available_at)

PER_SERIES = 12                                                                   # newest periods served per macro series (8 series x 12 <= the 100-row response cap)
# A relationship states a channel, never a size or a forecast. Free text is therefore constrained, not merely labelled.
_NUMBER = r'(?:\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|forty|fifty|hundred|half|double|triple|quarter)\b)'
FORBIDDEN_TEXT = re.compile(_NUMBER + r'[\s\-]*(?:%|(?:percent|pct|ppt|per\s*cent|bps?|basis\s*points?|x|times|fold|points?|pts)\b)|‰|\b(?:forecast\w*|will|(?:strong\s+)?(?:buy|sell|hold)\s+(?:rating|signal|recommendation|shares?|stock)|target\s*price|recommend\w*|guarantee\w*|should|likely|expected\s+to|predict\w*|project(?:ed|ion|ions)|outperform\w*|underperform\w*|doubl(?:e|es|ed|ing)\s+(?:in|to|its|their|the)|could\s+(?:double|triple|halve)|tenfold|doubling|tripl\w*|halv\w*)\b', re.I)


def entity_ok(entity):
    kind, _, name = entity.partition(':')
    if kind == 'macro':
        return name in CATALOG
    return kind in ('sector', 'issuer') and bool(name)


class EdgeInput(StrictModel):
    edge_id: str = Field(min_length=1, max_length=100, pattern=r'^[A-Za-z0-9_.:-]+$')
    revision_id: str = Field(min_length=1, max_length=100, pattern=r'^[A-Za-z0-9_.:-]+$')
    revision_no: int = Field(ge=1)
    from_entity: str = Field(max_length=140, pattern=r'^(macro:[a-z0-9_]+|sector:[A-Z0-9_]+|issuer:[A-Za-z0-9_.:-]+)$')
    to_entity: str = Field(max_length=140, pattern=r'^(macro:[a-z0-9_]+|sector:[A-Z0-9_]+|issuer:[A-Za-z0-9_.:-]+)$')
    type: RelationshipType
    relationship_class: Literal['SECTOR_HYPOTHESIS', 'VERIFIED_ISSUER']
    verification_state: Literal['INFERENCE', 'CONFIRMED_FILING_FACT', 'CONTESTED']
    source_claim_ids: list[str] = Field(default_factory=list, max_length=10)
    effective_from: date
    effective_to: date | None = None
    available_at: datetime
    mechanism: str = Field(min_length=1, max_length=600)
    countervailing_channels: list[str] = Field(min_length=1, max_length=10)
    magnitude_status: Literal['UNESTIMATED'] = 'UNESTIMATED'
    conflicts_with: list[str] = Field(default_factory=list, max_length=10)
    status: Literal['PENDING', 'APPROVED', 'REJECTED', 'WITHDRAWN'] = 'PENDING'
    review_reason: str = Field(min_length=1, max_length=400)

    @model_validator(mode='after')
    def valid(self):
        utc(self.available_at)
        for entity in (self.from_entity, self.to_entity):
            if not entity_ok(entity):
                raise ValueError('unknown macro series')
        if len(set(self.source_claim_ids)) != len(self.source_claim_ids):
            raise ValueError('a claim may be cited once per relationship')
        for free in (self.mechanism, *self.countervailing_channels, self.review_reason):
            if not free.strip() or FORBIDDEN_TEXT.search(''.join(c for c in unicodedata.normalize('NFKC', free) if unicodedata.category(c) != 'Cf')):
                raise ValueError('relationship text must be non-blank and state no magnitude, forecast or recommendation')
        for entity in (self.from_entity, self.to_entity):
            if entity.startswith('sector:') and entity[7:] not in CANONICAL_SECTORS and any(entity[7:].upper() in a for a in SECTOR_ALIASES.values()):
                raise ValueError('sector aliases are not identities; store the canonical sector ID')
        if self.from_entity == self.to_entity or (self.effective_to is not None and self.effective_to <= self.effective_from):
            raise ValueError('invalid relationship interval or self edge')
        issuer = any(e.startswith('issuer:') for e in (self.from_entity, self.to_entity))
        if self.relationship_class == 'SECTOR_HYPOTHESIS':
            if issuer or self.source_claim_ids or self.verification_state != 'INFERENCE':
                raise ValueError('sector hypothesis cannot assert an issuer fact')
        elif not issuer or not self.source_claim_ids or self.verification_state == 'INFERENCE':
            raise ValueError('verified issuer edge requires exact P11 claims')
        if any(len(channel) > 600 for channel in self.countervailing_channels):
            raise ValueError('channel too long')
        return self

TABLES = (edge, observation, state)
UNIQUE = {'tr_context_relationship_state': 'seq=NEW.seq',
          'tr_context_relationship_revision': 'revision_id=NEW.revision_id OR (edge_id=NEW.edge_id AND revision_no=NEW.revision_no)',
          'tr_context_macro_observation': 'observation_id=NEW.observation_id OR (series_id=NEW.series_id AND period=NEW.period AND available_at=NEW.available_at)'}
# Synthetic canonical sector registry. Aliases never become identities; an alias claimed by two sectors abstains.
SECTOR_ALIASES = {'AIRLINES': frozenset({'AIRLINE', 'AVIATION', 'AIR_TRANSPORT'}), 'TECH': frozenset({'IT', 'SOFTWARE', 'INFORMATION_TECHNOLOGY', 'SERVICES'}),
                  'IMPORTERS': frozenset({'IMPORT', 'TRADERS', 'SERVICES'})}
CANONICAL_SECTORS = frozenset(SECTOR_ALIASES)
TRIGGERS = tuple(f'tr_p13_{table.name}_{action.lower()}' for table in TABLES for action in ('UPDATE', 'DELETE', 'INSERT'))

def iso(at):
    return at.astimezone(timezone.utc).isoformat(timespec='microseconds')

def trigger_sql(table, action):
    # INSERT OR REPLACE would delete a row sharing ANY unique key without firing DELETE triggers, so every unique key is guarded.
    condition = f' WHEN EXISTS (SELECT 1 FROM {table.name} WHERE {UNIQUE[table.name]})' if action == 'INSERT' else ''
    return f"CREATE TRIGGER tr_p13_{table.name}_{action.lower()} BEFORE {action} ON {table.name}{condition} BEGIN SELECT RAISE(ABORT, 'P13 revisions are immutable'); END"

EXPECTED_TRIGGERS = {f'tr_p13_{table.name}_{action.lower()}': (table.name, ' '.join(trigger_sql(table, action).split())) for table in TABLES for action in ('UPDATE', 'DELETE', 'INSERT')}

class RelationshipStore:
    def __init__(self, engine, clock=None):
        self.engine = engine
        self.clock = clock or (lambda: datetime.now(timezone.utc))                     # the STORE stamps when a revision was recorded; callers cannot

    def upgrade(self):
        with self.engine.connect() as conn:
            conn.exec_driver_sql('BEGIN IMMEDIATE')
            try:
                for name in TRIGGERS:
                    conn.exec_driver_sql(f'DROP TRIGGER IF EXISTS {name}')
                if inspect(conn).has_table(state.name) and 'seq' not in {row[1] for row in conn.exec_driver_sql(f'PRAGMA table_info({state.name})')}:
                    conn.exec_driver_sql(f'DROP TABLE {state.name}')                                       # the pre-log shape: one mutable row, replaced by the log
                metadata.create_all(conn)
                columns = {row[1] for row in conn.exec_driver_sql(f'PRAGMA table_info({edge.name})')}
                for table in (edge, observation):                                              # audit column added after the first fixture release
                    if 'recorded_at' not in {row[1] for row in conn.exec_driver_sql(f'PRAGMA table_info({table.name})')}:
                        conn.exec_driver_sql(f"ALTER TABLE {table.name} ADD COLUMN recorded_at TEXT NOT NULL DEFAULT ''")
                if 'status' not in columns:                                                  # a table created before the status column existed
                    conn.exec_driver_sql(f'ALTER TABLE {edge.name} ADD COLUMN status TEXT NOT NULL DEFAULT \'PENDING\'')
                    conn.exec_driver_sql(f"UPDATE {edge.name} SET status = COALESCE(json_extract(payload, '$.status'), 'PENDING')")
                for table in TABLES:
                    for action in ('UPDATE', 'DELETE', 'INSERT'):
                        conn.exec_driver_sql(trigger_sql(table, action))
                self._log(conn, 1)
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    @staticmethod
    def _log(conn, active):
        last = conn.execute(select(state.c.active).where(state.c.version == 'P13').order_by(state.c.seq.desc()).limit(1)).scalar()
        if last != active:
            conn.execute(state.insert().values(version='P13', active=active, at=datetime.now(timezone.utc).isoformat(timespec='microseconds')))

    def state(self):
        if not inspect(self.engine).has_table(state.name):
            return 'NOT_INITIALISED'
        with self.engine.connect() as conn:
            last = conn.execute(select(state.c.active).where(state.c.version == 'P13').order_by(state.c.seq.desc()).limit(1)).scalar()
        return 'ACTIVE' if last == 1 else 'DISABLED'

    def require_active(self):
        with self.engine.connect() as conn:
            found = {r[0]: (r[1], ' '.join((r[2] or '').split())) for r in conn.execute(text("SELECT name, tbl_name, sql FROM sqlite_master WHERE type='trigger'"))}
        # Names alone are not proof: a same-named trigger with a neutered body or table would pass, so the definition itself is compared.
        if self.state() != 'ACTIVE' or any(found.get(name) != expected for name, expected in EXPECTED_TRIGGERS.items()):
            raise RuntimeError('P13 relationship schema is not explicitly active and immutable')

    def downgrade(self):
        if self.state() != 'NOT_INITIALISED':
            with self.engine.connect() as conn:
                conn.exec_driver_sql('BEGIN IMMEDIATE')
                try:
                    self._log(conn, 0)
                    conn.commit()
                except BaseException:
                    conn.rollback()
                    raise

    def append_edge(self, value: EdgeInput, *, evidence_access=None):
        self.require_active()
        if value.relationship_class == 'VERIFIED_ISSUER':
            from app.context.relationship_service import claim_evidence
            from app.context.knowledge import KnowledgeStore
            if evidence_access is None or evidence_access.context.engine is not self.engine or claim_evidence(KnowledgeStore(self.engine), evidence_access, value, value.available_at, False) is None:
                raise ValueError('verified issuer relation requires current rights-cleared exact evidence')
        with self.engine.connect() as conn:
            conn.exec_driver_sql('BEGIN IMMEDIATE')
            try:
                last = conn.execute(select(edge).where(edge.c.edge_id == value.edge_id).order_by(edge.c.revision_no.desc()).limit(1)).mappings().first()
                if value.revision_no != (last['revision_no'] + 1 if last else 1) or (last and iso(value.available_at) <= last['available_at']):
                    raise ValueError('revision must append in knowledge-time order')
                if last:
                    old = json.loads(last['payload'])
                    if (old['from_entity'], old['to_entity'], old['type'], old['relationship_class']) != (value.from_entity, value.to_entity, value.type, value.relationship_class):
                        raise ValueError('edge identity cannot change between revisions')
                conn.execute(edge.insert().values(revision_id=value.revision_id, edge_id=value.edge_id, revision_no=value.revision_no, status=value.status,
                    available_at=iso(value.available_at), from_entity=value.from_entity, to_entity=value.to_entity, payload=value.model_dump_json(), recorded_at=iso(self.clock())))
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def append_observation(self, value: ObservationInput, *, evidence_access=None):
        self.require_active()
        from app.context.relationship_service import macro_evidence
        if evidence_access is None or evidence_access.context.engine is not self.engine or macro_evidence(evidence_access, value, value.available_at, False) is None:
            raise ValueError('macro observation requires synthetic original evidence and current rights')
        with self.engine.connect() as conn:
            conn.exec_driver_sql('BEGIN IMMEDIATE')
            try:
                prior = [json.loads(p) for p in conn.execute(select(observation.c.payload).where(observation.c.series_id == value.series_id, observation.c.period == value.period.isoformat())
                                                             .order_by(observation.c.available_at)).scalars()]
                if prior and (iso(value.available_at) <= iso(datetime.fromisoformat(prior[-1]['available_at'])) or value.release_vintage in {p['release_vintage'] for p in prior} or value.quality != 'REVISED'):
                    raise ValueError('a new vintage must be known later, carry a new label and be marked REVISED')
                if not prior and value.quality != 'REPORTED':
                    raise ValueError('the first vintage of a period is REPORTED')
                conn.execute(observation.insert().values(observation_id=value.observation_id, series_id=value.series_id, period=value.period.isoformat(),
                    available_at=iso(value.available_at), payload=value.model_dump_json(), recorded_at=iso(self.clock())))
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def candidates(self, table, at: datetime, limit=1000):
        """Every revision known by ``at`` (review queue). Readers of the graph use edge_candidates / observation_candidates."""
        self.require_active()
        with self.engine.connect() as conn:
            rows = conn.execute(select(table.c.payload).where(table.c.available_at <= iso(at)).order_by(table.c.available_at.desc()).limit(limit + 1)).scalars().all()
        return [json.loads(row) for row in rows[:limit]], len(rows) > limit

    def revisions_with_audit(self, at: datetime, limit=1000):
        """(payload, recorded_at) for the review queue. ``recorded_at`` is stamped by the store; '' marks a row written before the audit column existed."""
        self.require_active()
        with self.engine.connect() as conn:
            rows = conn.execute(select(edge.c.payload, edge.c.recorded_at).where(edge.c.available_at <= iso(at)).order_by(edge.c.available_at.desc()).limit(limit + 1)).all()
        return [(json.loads(p), r) for p, r in rows[:limit]], len(rows) > limit

    def edge_candidates(self, at: datetime, limit=1000):
        """The latest APPROVED-or-WITHDRAWN revision of each edge known by ``at``. Proposals and rejections are excluded in SQL, so they can never crowd out approved edges."""
        self.require_active()
        query = text(f"""SELECT e.payload FROM {edge.name} e WHERE e.available_at <= :at AND e.status IN ('APPROVED', 'WITHDRAWN')
            AND NOT EXISTS (SELECT 1 FROM {edge.name} n WHERE n.edge_id = e.edge_id AND n.status IN ('APPROVED', 'WITHDRAWN') AND n.available_at <= :at AND n.revision_no > e.revision_no)
            ORDER BY e.edge_id LIMIT :limit""")
        with self.engine.connect() as conn:
            rows = conn.execute(query, {'at': iso(at), 'limit': limit + 1}).scalars().all()
        return [json.loads(row) for row in rows[:limit]], len(rows) > limit

    def observation_candidates(self, at: datetime, per_series=PER_SERIES):
        """The latest vintage known by ``at`` of each (series, period), newest ``per_series`` periods of EACH series, so one busy series cannot starve another."""
        self.require_active()
        query = text(f"""SELECT payload, series_id FROM (SELECT payload, series_id, DENSE_RANK() OVER (PARTITION BY series_id ORDER BY period DESC) AS recency FROM (
                SELECT payload, series_id, period, ROW_NUMBER() OVER (PARTITION BY series_id, period ORDER BY available_at DESC) AS vintage FROM {observation.name} WHERE available_at <= :at)
            WHERE vintage = 1) WHERE recency <= :keep ORDER BY series_id, recency""")
        with self.engine.connect() as conn:
            rows = conn.execute(query, {'at': iso(at), 'keep': per_series + 1}).all()
        counts = {}
        kept = []
        for payload, series in rows:
            counts[series] = counts.get(series, 0) + 1
            if counts[series] <= per_series:
                kept.append(json.loads(payload))
        return kept, any(count > per_series for count in counts.values())
