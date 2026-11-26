"""Explicit operator commands for the P10 context store. Nothing here is scheduled or started by the application.

    python -m app.context.cli upgrade | downgrade | status | reconcile | relink | gc | run-fixture <synthetic_source_id>

Every command needs ``TR_CONTEXT_DB_PATH`` (a dedicated absolute file) and, for ingestion, ``TR_CONTEXT_BLOB_ROOT`` (a private
absolute directory). ``run-fixture`` accepts only synthetic sources and requires ``TR_CONTEXT_FIXTURE_MODE=1``; there is no
command that contacts a real provider, because none has a recorded right or an adapter.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.context import store as S
from app.context.adapters import EnvCredentialProvider, RawItem, SyntheticFeedAdapter
from app.context.blobs import LocalBlobStore
from app.context.ingest import IngestRunner
from app.context.sources import fixture_registry, source_by_id

USAGE = __doc__ or ""


def _store() -> S.ContextStore:
    db = os.getenv("TR_CONTEXT_DB_PATH")
    if not db or not Path(db).is_absolute() or "public" in Path(db).resolve().parts:
        raise SystemExit("TR_CONTEXT_DB_PATH must be an absolute path outside any public directory")
    engine = create_engine(f"sqlite:///{db}", poolclass=NullPool, connect_args={"timeout": 5})
    if S.foreign_tables(engine):
        raise SystemExit("refusing a database that also holds another application's tables; use a dedicated file")
    return S.ContextStore(engine)


def _runner(store: S.ContextStore) -> IngestRunner:
    root = os.getenv("TR_CONTEXT_BLOB_ROOT")
    if not root:
        raise SystemExit("TR_CONTEXT_BLOB_ROOT is required")
    return IngestRunner(store, LocalBlobStore(Path(root)), fixture_registry(), credentials=EnvCredentialProvider(), fixture_mode=os.getenv("TR_CONTEXT_FIXTURE_MODE") == "1")


def _fixture_pages(source_id: str) -> list[list[RawItem]]:
    """A tiny built-in synthetic feed so the command can be exercised end to end without any file or network."""
    source = source_by_id(source_id)
    kind = source.source_types[0].value
    context = {"CORPORATE_FILING": {"filing_type": "Fixture announcement"}, "LICENSED_NEWS": {"publisher": "Fixture wire", "license_ref": "FIXTURE-LICENCE"},
               "OFFICIAL_MACRO": {"series_id": "FIXTURE_SERIES", "reference_period": "2026-09", "release_vintage": "fixture", "agency": "Fixture agency"},
               "OWNERSHIP_GOVERNANCE": {"disclosure_type": "PLEDGE", "as_of_date": "2026-09-30"},
               "FINANCIAL_STATEMENT": {"fiscal_year": 2026, "period_type": "QUARTERLY", "period_end": "2026-09-30", "scope": "CONSOLIDATED", "filing_type": "Results", "currency": "INR", "unit_scale": "CRORES"}}[kind]
    return [[RawItem(source_item_id="fixture-1", source_type=kind, mime="text/plain", body=b"synthetic fixture document", url=f"https://{source.allowed_hosts[0]}/fixture-1",
                     title="Synthetic fixture document", published_raw="2026-10-31T09:00:00+05:30", context=context)]]


def _p11(command: str, store: S.ContextStore) -> int:
    """P11 layer commands. They never fetch anything; ``p11-normalize`` reads documents already held by P10 and derives events, claims and facts from them."""
    from app.context.knowledge import KnowledgeStore
    from app.finance.pipeline import Normalizer
    from app.finance.rights import fixture_registry_with_derived
    knowledge = KnowledgeStore(store.engine)
    if command == "p11-upgrade":
        store.require_active()
        knowledge.upgrade()
    elif command == "p11-downgrade":
        knowledge.downgrade()
    elif command == "p11-status":
        print(json.dumps({"p10": store.state(), "p11": knowledge.state()}))
        return 0
    else:
        if knowledge.state() == "NOT_INITIALISED" or (command == "p11-normalize" and knowledge.state() != "ACTIVE"):
            raise SystemExit("the P11 layer is not active; run p11-upgrade first")
        root = os.getenv("TR_CONTEXT_BLOB_ROOT")
        if not root:
            raise SystemExit("TR_CONTEXT_BLOB_ROOT is required")
        from app.data.identity import IdentityRegistry
        # No P01 registry is persisted by this application yet, so the command line normalizes with an EMPTY registry: every entity stays UNLINKED
        # and no fact (which needs a uniquely resolved issuer) is produced. Code that owns a registry calls Normalizer directly.
        normalizer = Normalizer(store, knowledge, LocalBlobStore(Path(root)), fixture_registry_with_derived(), IdentityRegistry())
        if command == "p11-normalize":
            print(json.dumps([{"document_id": r.document_id, "status": r.status, "reasons": r.reasons} for r in normalizer.normalize_pending()]))
        else:
            print(json.dumps(normalizer.reconcile().__dict__))
        return 0
    print(json.dumps({"ok": True, "p11": knowledge.state()}))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in {"upgrade", "downgrade", "status", "reconcile", "relink", "gc", "run-fixture", "p11-upgrade", "p11-downgrade", "p11-status", "p11-normalize", "p11-reconcile"}:
        print(USAGE)
        return 2
    command, store = args[0], _store()
    if command.startswith("p11-"):
        return _p11(command, store)
    if command == "upgrade":
        store.upgrade()
        os.chmod(os.environ["TR_CONTEXT_DB_PATH"], 0o600)
    elif command == "downgrade":
        store.downgrade()
    elif command == "status":
        print(json.dumps({"store_state": store.state()}))
        return 0
    else:
        if command in ("reconcile", "gc"):
            if store.state() == "NOT_INITIALISED":
                raise SystemExit("the context store has not been initialised")     # purging stays possible after a logical downgrade: revoked text must not outlive its rights
        else:
            store.require_active()
        runner = _runner(store)
        if command == "reconcile":
            print(json.dumps(runner.reconcile().__dict__))
            return 0
        if command == "relink":
            raise SystemExit("relink needs a P01 identity registry, which this command line does not load; run IngestRunner.relink() from code that supplies one")
        if command == "gc":
            print(json.dumps({"blobs_deleted": runner.gc_blobs()}))
            return 0
        else:
            source = source_by_id(args[1]) if len(args) > 1 else None
            if source is None or not source.synthetic:
                raise SystemExit("run-fixture accepts a synthetic source id only; real sources have no adapter and no recorded rights")
            result = runner.run(source.source_id, SyntheticFeedAdapter(source, _fixture_pages(source.source_id)))
            print(json.dumps({k: v for k, v in result.__dict__.items() if v is not None}))
            return 0 if result.status in ("SUCCEEDED", "NOT_MODIFIED") else 1
    print(json.dumps({"ok": True, "store_state": store.state()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
