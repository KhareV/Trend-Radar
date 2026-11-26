"""Disposable P09 fixture producer: real backend envelopes for evidence, comparison and the leaderboard.

No provider, scan, scheduler or public-snapshot access. Argument 1 is an empty private directory.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

from sqlalchemy import create_engine

from app.analytics.stock_evidence import comparison, evidence
from app.scans.generations import GenerationStore
from app.serving.query import Query
from app.serving.service import leaderboard
from app.serving.snapshot import build_snapshot
from tests.p09_fixture import AT, SESSIONS, publish

root = Path(sys.argv[1])
root.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{root / 'fixture.sqlite'}")
store = GenerationStore(engine, root / "private")
store.upgrade()
FIVE = ("NSE:AAA", "NSE:BBB", "NSE:CCC", "NSE:DDD", "NSE:EEE")
earlier = publish(store, "p09-earlier", at=AT - 5, listings=FIVE[:4], scores={"NSE:AAA": 30.0, "NSE:BBB": 80.0, "NSE:CCC": 60.0, "NSE:DDD": 40.0})
# EEE keeps its recomputed legacy score (reproduces); AAA-DDD are overridden so the published value does not reproduce.
pin = publish(store, "p09-current", at=AT, listings=FIVE, scores={"NSE:AAA": 90.0, "NSE:BBB": 50.0, "NSE:CCC": 60.0, "NSE:DDD": 10.0},
              sectors={"NSE:AAA": "TECH", "NSE:BBB": "TECH", "NSE:CCC": "BANK", "NSE:DDD": "TECH", "NSE:EEE": "BANK"})
build_snapshot(store, root / "snapshot", pin)
out = {"earlier": {"scan_run_id": earlier.scan_run_id, "manifest_sha256": earlier.manifest_digest},
       "pin": {"scan_run_id": pin.scan_run_id, "manifest_sha256": pin.manifest_digest},
       "leaderboard": leaderboard(store, Query(), limit=1000),
       "evidence": {listing: evidence(store, listing, pin.scan_run_id, pin.manifest_digest) for listing in FIVE},
       "evidence_with_prior": evidence(store, "NSE:AAA", pin.scan_run_id, pin.manifest_digest, earlier.scan_run_id, earlier.manifest_digest),
       "compare2": comparison(store, list(FIVE[:2]), pin.scan_run_id, pin.manifest_digest, 126),
       "compare5": comparison(store, list(FIVE), pin.scan_run_id, pin.manifest_digest, 126),
       "compare_mixed": comparison(store, ["NSE:AAA", "NSE:CCC"], pin.scan_run_id, pin.manifest_digest, 63),
       "evidence_not_in_baseline": evidence(store, "NSE:EEE", pin.scan_run_id, pin.manifest_digest, earlier.scan_run_id, earlier.manifest_digest),
       "session": SESSIONS[AT].isoformat()}

# A baseline whose manifest declares another method version, produced by the real service code. The synthetic store can only
# publish legacy_v1, so the loader boundary is varied for this one response (the run table and intent digest are untouched).
import app.analytics.stock_evidence as module
real_load, real_expected = module.load, module.expected_ids
def other_method_load(store_, pin_):
    manifest, items, published, calendar = real_load(store_, pin_)
    return ({**manifest, "method_version": "synthetic_method_v2"} if pin_.scan_run_id == earlier.scan_run_id else manifest), items, published, calendar
module.load = other_method_load
module.expected_ids = lambda store_, manifest: real_expected(store_, {**manifest, "method_version": "legacy_v1"})
try:
    out["evidence_method_changed"] = evidence(store, "NSE:AAA", pin.scan_run_id, pin.manifest_digest, earlier.scan_run_id, earlier.manifest_digest)
finally:
    module.load, module.expected_ids = real_load, real_expected
(root / "p09.json").write_text(json.dumps(out, ensure_ascii=False))
print(json.dumps({"listings": len(FIVE), "run": pin.scan_run_id}))
engine.dispose()
