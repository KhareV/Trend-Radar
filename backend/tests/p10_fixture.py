"""Shared P10 test scaffolding: disposable storage, fixture feeds, an identity registry and a rights registry builder.

Nothing here opens a socket; ``test_context_p10`` additionally installs a guard that fails the run on any connection attempt.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.context import store as S
from app.context.adapters import PageRequest, RawItem, SyntheticFeedAdapter
from app.context.blobs import LocalBlobStore
from app.context.ingest import IngestRunner
from app.context.sources import SYNTHETIC_SOURCES, fixture_registry, fixture_rights_records, source_by_id
from app.data.identity import IdentityRegistry, IdentityState, Instrument, Issuer, IssuerSuccession, Listing, MarketStatus, SymbolAlias
from app.data.rights import Operation, RightsRegistry

UTC = timezone.utc
NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
HOST = "fixtures.trendradar.test"
ISIN_A, ISIN_B = "INE002A01018", "INE009A01021"      # both pass the ISIN check digit


class Clock:
    def __init__(self, now: datetime = NOW):
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now = self.now + timedelta(**delta)


def identity() -> IdentityRegistry:
    registry = IdentityRegistry()
    known = datetime(2020, 1, 1, tzinfo=UTC)
    for iss, name, isin, code, bse, cin in (("iss_a", "Alpha Industries", ISIN_A, "ALPHA", "500001", "U00000MH2000PLC000001"),
                                            ("iss_b", "Beta Systems", ISIN_B, "BETA", "500002", "U00000MH2000PLC000002")):
        registry.add_issuer(Issuer(iss, name, (f"CIN:{cin}",), IdentityState.VERIFIED, known_at=known))
        registry.add_instrument(Instrument(f"ins_{iss}", iss, isin, "EQ", "INR", date(2000, 1, 1), identity_state=IdentityState.VERIFIED, source_refs=("fixture",), known_at=known))
        registry.add_listing(Listing(f"lst_{iss}", f"ins_{iss}", "NSE", "EQ", MarketStatus.ACTIVE, date(2000, 1, 1), source_refs=("fixture",), known_at=known))
        registry.add_alias(SymbolAlias("NSE", code, f"lst_{iss}", date(2000, 1, 1), None, known, "fixture"))
        registry.add_alias(SymbolAlias("BSE", bse, f"lst_{iss}", date(2000, 1, 1), None, known, "fixture"))
    return registry


def rights(*, revoke: tuple[tuple[Operation, str], ...] = (), drop: tuple[tuple[Operation, str], ...] = (), at: datetime | None = None,
           retention_until: datetime | None = None) -> RightsRegistry:
    """The fixture registry, optionally with some grants revoked (record kept, ``revoked_at`` set) or absent (UNKNOWN => denied)."""
    records = []
    for source in SYNTHETIC_SOURCES:
        for record in fixture_rights_records(source, retention_until=retention_until):
            key = (record.operation, record.asset_field)
            if key in drop:
                continue
            if key in revoke:
                record = replace(record, revoked_at=at or NOW - timedelta(minutes=1))
            records.append(record)
    return RightsRegistry(tuple(records))


def raw(item_id: str = "f1", *, body: bytes = b"<html><body><p>Board approved the results.</p></body></html>", mime: str = "text/html; charset=utf-8",
        source_type: str = "CORPORATE_FILING", url: str | None = "default", published: str | None = "2026-10-31T09:00:00+05:30",
        refs: tuple = (("ISIN", ISIN_A),), context: dict | None = None, **extra) -> RawItem:
    if url == "default":
        url = f"https://{HOST}/docs/{item_id}"
    if context is None:
        context = {"filing_type": "Outcome of Board Meeting"} if source_type == "CORPORATE_FILING" else {}
    return RawItem(source_item_id=item_id, source_type=source_type, mime=mime, body=body, url=url, title=f"Title {item_id}", published_raw=published,
                   issuer_refs=refs, context=context, **extra)


def statement(item_id: str = "s1", *, body: bytes = b"Quarterly results text", **context) -> RawItem:
    base = {"fiscal_year": 2026, "period_type": "QUARTERLY", "period_end": "2026-09-30", "scope": "CONSOLIDATED", "filing_type": "Results",
            "currency": "INR", "unit_scale": "CRORES", "audited": False}
    base.update(context)
    return raw(item_id, body=body, mime="text/plain", source_type="FINANCIAL_STATEMENT", context=base)


@dataclass
class Env:
    engine: object
    store: S.ContextStore
    blobs: LocalBlobStore
    clock: Clock
    holder: dict = field(default_factory=dict)
    runner: IngestRunner | None = None
    sleeps: list = field(default_factory=list)

    @property
    def registry(self) -> RightsRegistry:
        return self.holder["rights"]

    def set_rights(self, registry: RightsRegistry) -> None:
        self.holder["rights"] = registry

    def adapter(self, source_id: str, *pages, faults=None) -> SyntheticFeedAdapter:
        return SyntheticFeedAdapter(source_by_id(source_id), pages, faults=faults)

    def ingest(self, source_id: str, *pages, faults=None, max_pages: int = 20, adapter=None):
        adapter = adapter or self.adapter(source_id, *pages, faults=faults)
        return self.runner.run(source_id, adapter, max_pages=max_pages), adapter

    def docs(self, **where) -> list[dict]:
        return [d for d in self.store.all_documents() if all(d[k] == v for k, v in where.items())]

    def blob_files(self) -> list[Path]:
        return [p for p in self.blobs.root.rglob("*") if p.is_file()]


def make_env(tmp_path: Path, *, fixture_mode: bool = True, registry: RightsRegistry | None = None, ident: IdentityRegistry | None = None,
             credentials=None, **runner_options) -> Env:
    engine = create_engine(f"sqlite:///{tmp_path / 'context.db'}", poolclass=NullPool, connect_args={"timeout": 0.3})
    store = S.ContextStore(engine)
    store.upgrade()
    blobs = LocalBlobStore(tmp_path / "blobs")
    clock = Clock()
    env = Env(engine, store, blobs, clock)
    env.set_rights(registry or fixture_registry())
    env.runner = IngestRunner(store, blobs, lambda: env.holder["rights"], identity=ident if ident is not None else identity(), credentials=credentials, clock=clock,
                              fixture_mode=fixture_mode, sleep=env.sleeps.append, **runner_options)
    return env
