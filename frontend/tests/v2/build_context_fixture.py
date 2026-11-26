"""Disposable P10 fixture producer: real backend responses for source readiness and document metadata.

Only in-memory synthetic feeds are ingested, into a disposable SQLite file and blob directory (argument 1). No provider,
network, scan, scheduler or public-snapshot access is possible: the ingestion code has no network client.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.context import service, store as S
from app.context.adapters import EnvCredentialProvider, SyntheticFeedAdapter
from app.context.blobs import LocalBlobStore
from app.context.contracts import DocumentsEnvelope, SourcesEnvelope
from app.context.ingest import IngestRunner
from app.context.sources import SYNTHETIC_SOURCES, fixture_registry, source_by_id
from app.data.rights import Operation
from tests.p10_fixture import Clock, ISIN_A, ISIN_B, NOW, identity, raw, rights, statement

os.environ["TR_CONTEXT_FIXTURE_MODE"] = "1"            # the readiness view reports synthetic sources as running only in fixture mode
os.environ.pop("TR_CONTEXT_SYNTHETIC_NEWS_KEY", None)    # and the news source as unconfigured
root = Path(sys.argv[1])
root.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{root / 'context.db'}", poolclass=NullPool)
store = S.ContextStore(engine)
empty_engine = create_engine(f"sqlite:///{root / 'empty.db'}", poolclass=NullPool)
empty_engine.connect().close()
store.upgrade()
clock = Clock()
holder = {"rights": fixture_registry()}
runner = IngestRunner(store, LocalBlobStore(root / "blobs"), lambda: holder["rights"], identity=identity(), clock=clock, fixture_mode=True, sleep=lambda s: None)


def run(source_id, *pages, faults=None):
    return runner.run(source_id, SyntheticFeedAdapter(source_by_id(source_id), pages, faults=faults))


injection = b"<html><body><p>Results: &lt;img src=x onerror=alert(1)&gt; <b>bold</b> done.</p><script>window.__pwned = 1</script></body></html>"
run("synthetic_filings", [raw("filing-1", body=b"<p>Board approved the quarterly results.</p>", refs=(("ISIN", ISIN_A),)),
                          raw("filing-2", body=injection, refs=(("ISIN", ISIN_A), ("NSE_SYMBOL", "BETA"), ("COMPANY_NAME", "Gamma Ltd"))),
                          raw("filing-3", body=b"<p>Name only.</p>", refs=(("COMPANY_NAME", "Nobody Ltd"),)),
                          raw("late", body=b"future", published="2999-01-01T00:00:00Z"),
                          raw("unsafe", body=b"x", url="http://169.254.169.254/latest")])
clock.advance(hours=1)
run("synthetic_filings", [raw("filing-1", body=b"<p>Board approved the REVISED quarterly results.</p>", refs=(("ISIN", ISIN_A),))])
clock.advance(hours=1)
run("synthetic_financial_reports", [statement("q2-2026"), statement("q2-incomplete", body=b"incomplete", scope="UNKNOWN", currency=None, unit_scale="UNKNOWN")])
clock.advance(hours=1)
run("synthetic_ownership", [raw("pledge-1", source_type="OWNERSHIP_GOVERNANCE", body=b"pledge", context={"disclosure_type": "PLEDGE", "as_of_date": "2026-09-30"})])
clock.advance(hours=1)
run("synthetic_macro", [raw("cpi", source_type="OFFICIAL_MACRO", refs=(), body=b"cpi", mime="text/plain", published=None,
                            context={"series_id": "CPI_IND", "reference_period": "2026-09", "release_vintage": "advance", "agency": "Stat office"})],
    faults={0: ConnectionError(), 1: ConnectionError(), 2: ConnectionError()})
clock.advance(minutes=30)
service.now = lambda: clock.now + timedelta(seconds=1)
envp = EnvCredentialProvider()


def sources(registry=None, state_store=store):
    return SourcesEnvelope.model_validate(service.sources(state_store, registry or holder["rights"], service.now(), credentials=envp)).model_dump(mode="json")


def documents(**kw):
    args = dict(source_id=None, source_type=None, issuer_id=None, limit=25, cursor=None, as_of=None)
    args.update(kw)
    return DocumentsEnvelope.model_validate(service.documents(store, holder["rights"], service.now(), **args)).model_dump(mode="json")


first = documents(limit=3)
out = {"sources": sources(), "documents": documents(), "documents_page1": first, "documents_page2": documents(limit=3, cursor=first["next_cursor"]),
       "sources_empty": sources(state_store=S.ContextStore(empty_engine))}
holder["rights"] = rights(revoke=((Operation.DISPLAY, "document_metadata"),), at=clock.now)
out["documents_display_revoked"] = documents()
holder["rights"] = rights(revoke=((Operation.DISPLAY, "document_excerpt"),), at=clock.now)
out["documents_excerpt_revoked"] = documents()
holder["rights"] = fixture_registry()
(root / "p10.json").write_text(json.dumps(out, ensure_ascii=False))
print(json.dumps({"documents": out["documents"]["total"], "sources": len(out["sources"]["sources"])}))
engine.dispose(); empty_engine.dispose()
