"""Explicit additive, append-only synthetic factor evidence ledger."""
from __future__ import annotations

from sqlalchemy import Column, Integer, MetaData, String, Table, Text, select
from sqlalchemy.engine import Engine
import json

from .methods import CANDIDATE_COVERAGE_V1, FACTOR_IDS
from .types import FactorEvidence

metadata = MetaData()
state = Table("tr_quant_schema_state", metadata,
    Column("version", String(16), primary_key=True),
    Column("active", Integer, nullable=False))
evidence_table = Table("tr_quant_factor_evidence", metadata,
    Column("scan_run_id", String(128), primary_key=True),
    Column("listing_id", String(128), primary_key=True),
    Column("method_id", String(64), primary_key=True),
    Column("factor_id", String(64), primary_key=True),
    Column("evidence_json", Text, nullable=False))


class QuantEvidenceStore:
    def __init__(self, engine: Engine):
        self.engine = engine

    def upgrade(self) -> None:
        metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            existing = connection.execute(select(state.c.version).where(state.c.version == "P04")).first()
            if existing:
                connection.execute(state.update().where(state.c.version == "P04").values(active=1))
            else:
                connection.execute(state.insert().values(version="P04", active=1))

    def downgrade(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(state.update().where(state.c.version == "P04").values(active=0))

    def append(self, item: FactorEvidence) -> None:
        if item.method_id != CANDIDATE_COVERAGE_V1.method_id or item.factor_id not in FACTOR_IDS:
            raise ValueError("only disabled candidate factor evidence can be stored")
        with self.engine.begin() as connection:
            if connection.execute(select(state.c.active).where(state.c.version == "P04")).scalar_one_or_none() != 1:
                raise RuntimeError("P04 evidence ledger inactive")
            connection.execute(evidence_table.insert().values(
                scan_run_id=item.scan_run_id, listing_id=item.listing_id,
                method_id=item.method_id, factor_id=item.factor_id,
                evidence_json=json.dumps(item.as_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False),
            ))

    def read(self, run_id: str, listing_id: str) -> tuple[dict, ...]:
        with self.engine.connect() as connection:
            if connection.execute(select(state.c.active).where(state.c.version == "P04")).scalar_one_or_none() != 1:
                raise RuntimeError("P04 evidence ledger inactive")
            rows = connection.execute(select(evidence_table.c.evidence_json)
                .where(evidence_table.c.scan_run_id == run_id, evidence_table.c.listing_id == listing_id)
                .order_by(evidence_table.c.factor_id)).scalars().all()
            return tuple(json.loads(row) for row in rows)
