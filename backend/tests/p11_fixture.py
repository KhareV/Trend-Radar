"""P11 test scaffolding on top of the P10 fixtures: an identity registry with two listings, homonyms and a symbol change, derived-data rights,
statement documents in the fixture statement format, and an environment that wires ingestion, normalization and the read API together."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone

from app.context import knowledge as K
from app.context.adapters import RawItem
from app.finance.pipeline import Normalizer
from app.finance.rights import fixture_registry_with_derived
from app.finance.taxonomy import SectorClass
from app.data.identity import IdentityRegistry, IdentityState, Instrument, Issuer, Listing, MarketStatus, SymbolAlias
from app.data.rights import Operation, RightsRegistry
from tests.p10_fixture import Env, ISIN_A, ISIN_B, NOW, UTC, make_env, raw, rights as rights10
from app.context.sources import SYNTHETIC_SOURCES

ISIN_G1, ISIN_G2 = "INE001A01036", "INE040A01034"
KNOWN = datetime(2020, 1, 1, tzinfo=UTC)


def identity11() -> IdentityRegistry:
    from tests.p10_fixture import identity
    registry = identity()
    # iss_a's equity is ALSO listed on BSE: one issuer, one instrument, two listings.
    registry.add_listing(Listing("lst_iss_a_bse", "ins_iss_a", "BSE", "A", MarketStatus.ACTIVE, date(2000, 1, 1), source_refs=("fixture",), known_at=KNOWN))
    # a symbol change: NSE "OLDCO" until 2026-06-01, then "NEWCO", both for iss_c
    registry.add_issuer(Issuer("iss_c", "Changeling Corp", ("CIN:U00000MH2000PLC000003",), IdentityState.VERIFIED, known_at=KNOWN))
    registry.add_instrument(Instrument("ins_iss_c", "iss_c", "INE467B01029", "EQ", "INR", date(2000, 1, 1), identity_state=IdentityState.VERIFIED, source_refs=("fixture",), known_at=KNOWN))
    registry.add_listing(Listing("lst_iss_c", "ins_iss_c", "NSE", "EQ", MarketStatus.ACTIVE, date(2000, 1, 1), source_refs=("fixture",), known_at=KNOWN))
    registry.add_alias(SymbolAlias("NSE", "OLDCO", "lst_iss_c", date(2000, 1, 1), date(2026, 6, 1), KNOWN, "fixture"))
    registry.add_alias(SymbolAlias("NSE", "NEWCO", "lst_iss_c", date(2026, 6, 1), None, KNOWN, "fixture"))
    # homonyms: two different issuers with the same legal name
    for issuer, isin in (("iss_g1", ISIN_G1), ("iss_g2", ISIN_G2)):
        registry.add_issuer(Issuer(issuer, "Gamma Industries Limited", (f"CIN:U9999{issuer[-1]}",), IdentityState.VERIFIED, known_at=KNOWN))
        registry.add_instrument(Instrument(f"ins_{issuer}", issuer, isin, "EQ", "INR", date(2000, 1, 1), identity_state=IdentityState.VERIFIED, source_refs=("fixture",), known_at=KNOWN))
    return registry


SECTORS = {"iss_a": SectorClass.INDUSTRIAL, "iss_b": SectorClass.BANK, "iss_c": SectorClass.INDUSTRIAL}
DOMAINS = {"iss_a": frozenset({"alpha.example"})}


def rights11(*, revoke=(), drop=(), at=None, retention_until=None, revoke_derived_at=None, drop_derived=False) -> RightsRegistry:
    base = rights10(revoke=revoke, drop=drop, at=at, retention_until=retention_until)
    if drop_derived:
        return base
    derived = fixture_registry_with_derived(revoke_derived_at=revoke_derived_at).records[len(fixture_registry_with_derived().records) - len(SYNTHETIC_SOURCES):]
    return RightsRegistry(base.records + derived)


@dataclass
class Env11:
    base: Env
    knowledge: K.KnowledgeStore
    normalizer: Normalizer

    def __getattr__(self, name):
        return getattr(self.base, name)

    def set_rights(self, registry: RightsRegistry) -> None:
        self.base.set_rights(registry)

    def ingest_and_normalize(self, source_id: str, *pages, **kw):
        result, adapter = self.base.ingest(source_id, *pages, **kw)
        return result, [self.normalizer.normalize_document(d["document_id"]) for d in self.base.store.all_documents() if d["state"] == "RETAINED" and d["text_state"] == "HELD"
                        and self.knowledge.state() == "ACTIVE" and d["source_id"] == source_id]

    def docs(self, **where):
        return self.base.docs(**where)

    def rows(self, table, **where):
        with self.knowledge.engine.connect() as conn:
            from sqlalchemy import select
            query = select(table)
            for key, value in where.items():
                query = query.where(table.c[key] == value)
            return [dict(r) for r in conn.execute(query).mappings()]

    def doc_id(self, item_id: str, revision: int = 1) -> str:
        return next(d["document_id"] for d in self.base.docs() if d["source_item_id"] == item_id and d["revision_no"] == revision)


class NewsKey:
    """A fixture credential provider so the synthetic news source can run without any environment variable."""
    def get(self, source):
        from app.context.adapters import Credential
        return Credential(source.source_id, "fixture-key") if source.credential_env else None


def make_env11(tmp_path, **kw) -> Env11:
    ident = identity11()
    kw.setdefault("credentials", NewsKey())
    base = make_env(tmp_path, registry=rights11(), ident=ident, **kw)
    base.set_rights(rights11())
    knowledge = K.KnowledgeStore(base.engine)
    knowledge.upgrade()
    normalizer = Normalizer(base.store, knowledge, base.blobs, lambda: base.holder["rights"], ident, sector_classes=SECTORS, official_domains=DOMAINS, clock=base.clock)
    return Env11(base, knowledge, normalizer)


def statement_text(rows: list[tuple[str, ...]], *, basis="CONSOLIDATED", currency="INR", unit="CRORES", audit="UNAUDITED", periods="c1=2026-07-01..2026-09-30 QUARTER; c2=2025-07-01..2025-09-30 QUARTER") -> str:
    head = f"STATEMENT-FORMAT: v1\nBASIS: {basis}\nCURRENCY: {currency}\nUNIT: {unit}\nAUDIT: {audit}\nPERIODS: {periods}\n"
    return head + "".join(" | ".join(row) + "\n" for row in rows)


def stmt(item_id: str, rows: list[tuple[str, ...]], *, refs=(("ISIN", ISIN_A),), basis="CONSOLIDATED", currency="INR", unit="CRORES", audit="UNAUDITED",
         periods="c1=2026-07-01..2026-09-30 QUARTER; c2=2025-07-01..2025-09-30 QUARTER", period_end="2026-09-30", ctx_scope=None, ctx_currency=None, ctx_unit=None,
         published="2026-10-31T09:00:00+05:30", fiscal_year=2026, period_type="QUARTERLY") -> RawItem:
    body = statement_text(rows, basis=basis, currency=currency, unit=unit, audit=audit, periods=periods).encode()
    context = {"fiscal_year": fiscal_year, "period_type": period_type, "period_end": period_end, "scope": ctx_scope or basis, "filing_type": "Results",
               "currency": ctx_currency or currency, "unit_scale": ctx_unit or unit, "audited": audit == "AUDITED"}
    return raw(item_id, body=body, mime="text/plain", source_type="FINANCIAL_STATEMENT", refs=refs, context=context, published=published)


INDUSTRIAL_ROWS = [("Revenue from operations", "1,250.50", "1,100.00"), ("EBITDA", "210.00", "190.00"), ("Net profit attributable to owners", "88.25", "75.00")]
