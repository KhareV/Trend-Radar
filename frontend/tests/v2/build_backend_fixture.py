"""Disposable cross-language P05 fixture producer. No provider or app startup."""
from datetime import date
import json
from pathlib import Path
import sys

from sqlalchemy import create_engine
from app.scans.generations import GenerationStore
from app.serving.query import Query, normalize, select_sql
from app.serving.snapshot import build_snapshot

root = Path(sys.argv[1])
engine = create_engine(f"sqlite:///{root / 'fixture.sqlite'}")
store = GenerationStore(engine, root / "private")
store.upgrade()
owner = "fixture-owner"
ids = tuple(f"NSE:{i:04d}" for i in range(104))
run = store.create_run(idempotency_key="cross-language", owner_id=owner,
    universe_revision_id="fixture-revision", session_date=date(2026, 1, 2),
    expected_listings=ids, provider_vintages={})
store.transition(run, owner, "INGESTING")
store.transition(run, owner, "CALCULATING")
for listing in ids:
    store.record_member(run, owner, listing, "VALID", "FIXTURE")
store.transition(run, owner, "STAGING")
items = []
for i, listing in enumerate(ids):
    raw = {"listing_id": listing, "ticker": f"T{i}", "sector": None if i % 11 == 0 else "A" if i % 2 else "B",
        "composite_score": None if i % 7 == 0 else i % 4,
        "last_price": None if i % 11 == 0 else i, "rs_rank": None if i % 13 == 0 else i % 100,
        "trend_template_pass": None if i % 3 == 0 else bool(i % 2),
        "vcp_detected": None if i % 5 == 0 else bool(i % 2), "rights_mode": "SYNTHETIC_ONLY"}
    store.stage_payload(run, owner, listing, raw)
    items.append(normalize(raw))
store.stage_artifact(run, owner, "snapshot.json", b"{}")
store.validate(run, owner)
store.publish(run, owner, expected_pointer_version=0)
build_snapshot(store, root / "snapshot")
queries = [{}, {"order": "asc"}, {"sort_by": "ticker"}, {"sort_by": "sector", "order": "asc"},
    {"sort_by": "sector", "order": "desc"}, {"sort_by": "rs_rank"}, {"sort_by": "last_price", "order": "asc"},
    {"trend_template": False}, {"trend_template": True, "vcp": False}, {"vcp": False},
    {"sector": "A", "min_price": 2, "min_rs": 2}, {"sector": ""}]
print(json.dumps({"items": items, "queries": [{"params": params, "expected": [row["listing_id"] for row in select_sql(items, Query(**params))][:100]} for params in queries]}))
engine.dispose()
