"""P14 test scaffolding: real P03 generations (P09 fixture), a real P10/P11 context store, a disposable monitoring store and a controllable clock.

Nothing here opens a socket, reads a credential or contacts a provider; ``test_monitoring_p14`` additionally installs a guard that fails on any connection attempt.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.context import service as context_service
from app.data.rights import Operation, RightsRecord, RightsRegistry
from app.context.sources import DATASET, META, SYNTHETIC_SOURCES
from app.finance import service as finance
from app.main import app
from app.monitoring import delivery
from app.monitoring.contracts import AlertRule
from app.monitoring.store import MonitorStore
from tests.p09_fixture import publish
from tests.p10_fixture import raw
from tests.p11_fixture import make_env11

T0 = datetime(2026, 11, 1, 12, 30, tzinfo=timezone.utc)
KEY = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
DIVIDEND_TEXT = "The Board of Directors recommended a dividend of Rs. 5.50 per equity share for the financial year ended 31 March 2026."
OTHER_KEY = "9f8e7d6c5b4a39281706f5e4d3c2b1a098765432"
LISTINGS = ("NSE:AAA", "NSE:BBB", "NSE:CCC")


class _Approved(str):
    """A method id that passes the store's `!= "legacy_v1"` policy check: the policy is under test elsewhere, here we need a second method."""
    def __ne__(self, other):
        return False

    __hash__ = str.__hash__


class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, **delta):
        self.now += timedelta(**delta)


def identity(value):
    """AAA and BBB are two listings of ONE issuer; CCC is another issuer."""
    every = {"NSE:AAA": {"issuer_id": "iss_a", "instrument_id": "ins_iss_a"}, "NSE:BBB": {"issuer_id": "iss_a", "instrument_id": "ins_iss_a"},
             "NSE:CCC": {"issuer_id": "iss_b", "instrument_id": "ins_iss_b"}}
    value["identity"] = {k: v for k, v in every.items() if k in value["legacy"]}


def rights_with(registry: RightsRegistry, *, external: bool = False, drop_display: bool = False) -> RightsRegistry:
    records = list(registry.records)
    if external:
        records = [r for r in records if r.operation is not Operation.EXTERNAL_ALERT]          # the fixture registry carries an explicit DENY for external alerts
        records += [RightsRecord(rights_id=f"p14_external_{s.source_id}", provider=s.source_id, dataset=DATASET, jurisdiction="TEST", operation=Operation.EXTERNAL_ALERT, asset_field=META,
                                 agreement_ref="SYNTHETIC_FIXTURE_ONLY", agreement_version="P14_TEST_ONLY", permitted=True, reviewed_at=T0 - timedelta(days=3650)) for s in SYNTHETIC_SOURCES]
    if drop_display:
        records = [r for r in records if not (r.operation is Operation.DISPLAY and r.asset_field == META)]
    return RightsRegistry(tuple(records))


@dataclass
class Env14:
    store: MonitorStore
    ctx: object
    gens: object
    clock: Clock
    client: TestClient
    key: str = KEY
    sessions: int = 0
    mp: object = None
    pins: list = field(default_factory=list)

    def headers(self, key=None):
        return {"X-TR-Workspace": key or self.key}

    def publish(self, name: str, at: int, *, listings=("NSE:AAA", "NSE:BBB", "NSE:CCC"), expected=None, **kw):
        if kw.get("method_version", "legacy_v1") != "legacy_v1":
            kw["method_version"] = _Approved(kw["method_version"])           # the store approves only legacy_v1; a test-only bypass lets us build a second method
        pin = publish(self.gens, name, at=at, listings=listings, expected=expected, p09_transform=identity, **kw)
        self.pins.append(pin)
        return pin

    def tick(self, **delta):
        self.clock.advance(**delta)
        self.ctx.clock.now = self.clock.now - timedelta(minutes=30)

    def rule(self, rule_id="r1", condition=None, *, watchlist="w1", listings=("NSE:AAA",), **kw) -> dict:
        body = {"rule_id": rule_id, "watchlist_id": watchlist, "listing_ids": list(listings),
                "condition": condition or {"kind": "LEVEL", "metric": "composite_score", "op": "GTE", "level": 50}, **kw}
        AlertRule.model_validate(body)
        return body

    def put_rules(self, *rules, key=None):
        response = self.client.put("/api/v2/monitor/rules", json={"rules": list(rules)}, headers=self.headers(key))
        assert response.status_code == 200, response.text
        return response.json()

    def evaluate(self, watchlists=None, *, key=None, include_context=True, status=200):
        body = {"watchlists": watchlists if watchlists is not None else [{"watchlist_id": "w1", "listing_ids": list(LISTINGS)}], "include_context": include_context}
        response = self.client.post("/api/v2/monitor/evaluate", json=body, headers=self.headers(key))
        assert response.status_code == status, response.text
        return response.json()

    def alerts(self, key=None, status=None):
        response = self.client.get("/api/v2/monitor/alerts", params={"status": status} if status else {}, headers=self.headers(key))
        assert response.status_code == 200, response.text
        return response.json()["alerts"]

    def schedule(self, item_id: str, date_raw: str, *, category=None, authority="synthetic_filings", body=None, refs=None, revision=False):
        """A catalyst: a filing published BEFORE the date it announces. ``revision`` re-sends the same item (a correction)."""
        context = {"filing_type": "Board meeting intimation"}
        if category:
            context["announcement_category"] = category
        text = body or f"The Board of Directors will meet on {date_raw} to consider the unaudited financial results for the quarter ended 30 September 2026."
        kwargs = {"source_type": "CORPORATE_FILING" if authority == "synthetic_filings" else "LICENSED_NEWS"}
        if authority != "synthetic_filings":
            context = {"publisher": "Wire", "license_ref": "L1"}
        item = replace(raw(item_id, body=text.encode(), mime="text/plain", context=context, **({"refs": refs} if refs is not None else {}), **kwargs), event_date_raw=date_raw)
        self.ctx.ingest_and_normalize(authority, [item])


def make_env14(tmp_path: Path, monkeypatch, fixture_store) -> Env14:
    clock = Clock()
    ctx = make_env11(tmp_path)
    ctx.clock.now = clock.now - timedelta(minutes=30)
    monkeypatch.setenv("TR_CONTEXT_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_CONTEXT_DB_PATH", str(tmp_path / "context.db"))
    monkeypatch.setenv("TR_CONTEXT_BLOB_ROOT", str(tmp_path / "blobs"))
    monkeypatch.setattr(finance, "registry_provider", lambda: ctx.base.registry)
    monkeypatch.setattr(finance, "now", lambda: clock.now)
    monkeypatch.setattr(context_service, "now", lambda: clock.now)
    db = tmp_path / "monitor.db"
    store = MonitorStore(create_engine(f"sqlite:///{db}", poolclass=NullPool, connect_args={"timeout": 2}), clock=clock)
    store.upgrade()
    monkeypatch.setenv("TR_MONITOR_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_MONITOR_DB_PATH", str(db))
    monkeypatch.delenv("TR_MONITOR_DELIVERY_ENABLED", raising=False)
    monkeypatch.delenv("TR_MONITOR_DELIVERY_MODE", raising=False)
    import app.monitoring.store as store_module
    real = store_module.configured_store

    def configured():
        result = real()
        result.clock = clock
        return result

    import app.monitoring.service as service_module
    import app.api.monitoring_routes as routes_module
    monkeypatch.setattr(service_module, "configured_store", configured)
    monkeypatch.setattr(routes_module, "configured_store", configured)
    delivery.reset_mock_adapters()
    return Env14(store, ctx, fixture_store, clock, ops_client(app, tmp_path, monkeypatch), mp=monkeypatch)


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
