"""P19 synthetic world: the accepted P09 generations, P11 documents/facts, P13 relationships and P14 alerts, composed from the existing fixtures
(`tests.p14_world` / `tests.p14_fixture` / `tests.p13_fixture`) plus a disposable assistant database and a router-only FastAPI app.

No registry is duplicated here, no socket is opened and no credential is read. It is usable from pytest (`make_world`) and from a real local server
(`build_live` / `python -m tests.p19_world ROOT PORT`) for the frontend fixture captures and the browser tests.
"""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.ai import budget, policy
from app.ai.store import AssistantStore
from app.api.assistant_routes import router
from app.context import service as context_service
from app.finance import service as finance
from app.monitoring import service as monitoring
from app.monitoring.contracts import EvaluateRequest, RulesRequest
from app.monitoring.store import MonitorStore, utc_now
from app.scans.generations import GenerationStore
from tests.p11_fixture import INDUSTRIAL_ROWS, make_env11, stmt
from tests.p13_fixture import seed_relationships
from tests.p14_fixture import DIVIDEND_TEXT, KEY, OTHER_KEY, T0, Clock, Env14

FIN = "synthetic_financial_reports"
ASSISTANT_ENV = ("AI_ENABLED", "TR_ASSISTANT_FIXTURE_MODE", "TR_ASSISTANT_DB_PATH", "TR_ASSISTANT_OPTIONAL", "TR_ASSISTANT_FIXTURE_WORKSPACE", "TR_ASSISTANT_PROVIDER")
FIXTURE_ENV = ("AUTO_SCAN_ON_STARTUP", "DISABLE_SCHEDULER", "TR_SERVING_FIXTURE_MODE", "TR_SERVING_DB_PATH", "TR_SERVING_PRIVATE_ROOT", "TR_CONTEXT_FIXTURE_MODE", "TR_CONTEXT_DB_PATH",
               "TR_CONTEXT_BLOB_ROOT", "TR_MONITOR_FIXTURE_MODE", "TR_MONITOR_DB_PATH", "TR_MONITOR_DELIVERY_ENABLED")


@dataclass
class World19:
    env: Env14
    app: FastAPI
    client: TestClient
    root: Path
    store: AssistantStore
    gen_clock: Clock | None

    # ---- request builders -------------------------------------------------------------------------
    def body(self, question: str, mode: str = "INVESTIGATE", *, ai: bool = True, workspace: bool = False, retain: bool = True, **extra) -> dict:
        return {"question": question, "mode": mode, "consent_flags": {"ai_processing": ai, "workspace_alerts": workspace, "retain_session": retain}, **extra}

    def plan(self, question: str, mode: str = "INVESTIGATE", *, status: int = 200, **kw):
        extra = {k: kw.pop(k) for k in list(kw) if k in ("additional_context", "selected_universe", "as_of")}
        r = self.client.post("/api/v2/assistant/plan", json=self.body(question, mode, **kw, **extra))
        assert r.status_code == status, r.text
        return r.json()

    def answer(self, plan: dict, *, status: int = 200):
        r = self.client.post("/api/v2/assistant/answer", json={"session_id": plan["session_id"], "plan_id": plan["plan_id"]})
        assert r.status_code == status, r.text
        return r.json()

    def ask(self, question: str, mode: str = "INVESTIGATE", **kw):
        plan = self.plan(question, mode, **kw)
        return plan, self.answer(plan)


def build_context(root: Path, *, clock: Clock | None = None, gen_clock: Clock | None = None):
    """The P14 world assembled without module-level side effects beyond environment variables (restore them with reset_env)."""
    root.mkdir(parents=True, exist_ok=True)
    os.environ.update({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1", "TR_SERVING_FIXTURE_MODE": "1", "TR_SERVING_DB_PATH": str(root / "serving.sqlite"),
                       "TR_SERVING_PRIVATE_ROOT": str(root / "private"), "TR_CONTEXT_FIXTURE_MODE": "1", "TR_CONTEXT_DB_PATH": str(root / "context.db"),
                       "TR_CONTEXT_BLOB_ROOT": str(root / "blobs"), "TR_MONITOR_FIXTURE_MODE": "1", "TR_MONITOR_DB_PATH": str(root / "monitor.db")})
    os.environ.pop("TR_MONITOR_DELIVERY_ENABLED", None)
    gens = GenerationStore(create_engine(f"sqlite:///{root / 'serving.sqlite'}", poolclass=NullPool, connect_args={"timeout": 10}), root / "private", **({"clock": gen_clock} if gen_clock else {}))
    gens.upgrade()
    ctx = make_env11(root)
    for method in ("ingest", "ingest_and_normalize"):             # documents a test ingests later get the same documented fixture horizon as the seed
        original = getattr(ctx, method)
        setattr(ctx, method, _with_fixture_retention(original))
    shared = clock or Clock()
    if clock is not None:
        ctx.clock.now = clock.now - timedelta(minutes=30)
    store = MonitorStore(create_engine(f"sqlite:///{root / 'monitor.db'}", poolclass=NullPool, connect_args={"timeout": 5}), clock=shared if clock else utc_now)
    store.upgrade()
    return Env14(store, ctx, gens, shared, client=None, mp=None)


# The synthetic sources declare a 30-day document retention (app/context/sources.py).  The worlds ingest on the fixture timeline (2026-11-01) but the
# assistant/finance read side runs on the real clock, so with the production default every fixture filing would be legitimately withheld from
# 2026-12-01 and these tests would expire.  The fixture horizon is far enough that the real clock cannot elapse it during the suite's lifetime
# (10 years of fixture time, not a claim about any real source).  The production 30-day rule is still asserted on its own explicit clock in
# test_context_p10.test_storage_expiry_purges_text_after_the_retention_window, and the assistant's reaction to an ELAPSED window is asserted in
# test_assistant_clock_independence_p19 with ``retention_days=None`` (production default) and an injected clock.
def pin_clocks(monkeypatch, instant) -> None:
    """Pin the trusted read-side clocks (assistant policy, finance, context) to one instant of the fixture timeline; the assistant's cutoff defaults to it."""
    for module in (policy, finance, context_service):
        monkeypatch.setattr(module, "now", lambda instant=instant: instant)


def inject_monitor_clock(monkeypatch, clock) -> None:
    """The monitoring service builds its own store from the environment (real clock); give it the world's clock, as tests/p14_fixture.make_env14 does."""
    import app.api.monitoring_routes as routes_module
    import app.monitoring.service as service_module
    import app.monitoring.store as store_module
    real = store_module.configured_store

    def configured():
        result = real()
        result.clock = clock
        return result

    monkeypatch.setattr(service_module, "configured_store", configured)
    monkeypatch.setattr(routes_module, "configured_store", configured)


FIXTURE_RETENTION_DAYS = 3650
_horizon = {"days": FIXTURE_RETENTION_DAYS}                    # the active choice; None = the production default of each source
_CURRENT = object()


@contextmanager
def fixture_retention(days=_CURRENT):
    """Temporarily give synthetic sources the active retention horizon while the world ingests; always restored, so no test sees another's catalogue.

    It mutates a process-global catalogue and is NOT thread-safe: use it only on the main thread while a world is built or ingested, never while a server runs."""
    from app.context import sources
    chosen = _horizon["days"] if days is _CURRENT else days
    saved, saved_horizon = dict(sources._BY_ID), _horizon["days"]
    try:
        _horizon["days"] = chosen                              # nested ingest wrappers honour an outer explicit choice (including None)
        if chosen is not None:
            for source_id, source in saved.items():
                if source.synthetic and source.default_retention_days is not None:
                    sources._BY_ID[source_id] = replace(source, default_retention_days=chosen)
        yield
    finally:
        sources._BY_ID.clear()
        sources._BY_ID.update(saved)
        _horizon["days"] = saved_horizon


def _with_fixture_retention(function):
    def wrapped(*args, **kwargs):
        with fixture_retention():
            return function(*args, **kwargs)
    wrapped.__name__ = getattr(function, "__name__", "ingest")
    return wrapped


def seed(env: Env14, *, retention_days=_CURRENT, **kw) -> None:
    with fixture_retention(retention_days):
        _seed(env, **kw)


def _seed(env: Env14, *, financials: bool = True, relationships: bool = True, alerts: bool = True, gen_clock: Clock | None = None, gen_times: tuple | None = None,
          conflict: bool = False) -> None:
    """Two sessions (AAA crosses 50 upward), a confirmed catalyst and dividend for iss_a, an unverified report about iss_b, iss_a statements, P13 edges and P14 alerts."""
    if gen_clock is not None and gen_times:
        gen_clock.now = gen_times[0]
    env.publish("w0", 290, scores={"NSE:AAA": 40, "NSE:BBB": 52, "NSE:CCC": 50})
    rules = RulesRequest.model_validate({"rules": [env.rule("r_aaa", listings=("NSE:AAA",), first_crossing=True)]})
    other = RulesRequest.model_validate({"rules": [env.rule("r_ccc", condition={"kind": "LEVEL", "metric": "composite_score", "op": "GTE", "level": 60}, listings=("NSE:CCC",), watchlist="w9")]})
    if alerts:
        monitoring.put_rules(KEY, rules)
        monitoring.put_rules(OTHER_KEY, other)
        for key, wl in ((KEY, [{"watchlist_id": "w1", "listing_ids": ["NSE:AAA", "NSE:BBB", "NSE:CCC"]}]), (OTHER_KEY, [{"watchlist_id": "w9", "listing_ids": ["NSE:CCC"]}])):
            monitoring.evaluate(key, EvaluateRequest.model_validate({"watchlists": wl, "include_context": False}))
    if gen_clock is not None and gen_times:
        gen_clock.now = gen_times[1]
    env.publish("w1", 291, scores={"NSE:AAA": 60, "NSE:BBB": 52, "NSE:CCC": 71})
    env.schedule("earn", "2026-11-10")
    env.schedule("div", "2026-10-30", body=DIVIDEND_TEXT)
    env.schedule("rumour", "2026-10-29", authority="synthetic_news", refs=(("ISIN", "INE009A01021"),), body="Sources say the company agreed to acquire a 26% stake in a supplier on 29 October 2026.")
    if conflict:
        env.schedule("div_news", "2026-10-30", authority="synthetic_news", body=DIVIDEND_TEXT.replace("5.50", "6.00"))
    if financials:
        env.ctx.ingest_and_normalize(FIN, [stmt("q2fy26", INDUSTRIAL_ROWS)])
    if relationships:
        seed_relationships(env.ctx)
    if alerts:
        for key, wl in ((KEY, [{"watchlist_id": "w1", "listing_ids": ["NSE:AAA", "NSE:BBB", "NSE:CCC"]}]), (OTHER_KEY, [{"watchlist_id": "w9", "listing_ids": ["NSE:CCC"]}])):
            monitoring.evaluate(key, EvaluateRequest.model_validate({"watchlists": wl, "include_context": True}))


def configure_assistant(root: Path, *, optional: str = "P13,P14", provider: str | None = "MOCK", workspace: str | None = KEY) -> AssistantStore:
    db = root / "assistant.sqlite"
    store = AssistantStore(db)
    store.upgrade()
    os.environ.update({"AI_ENABLED": "true", "TR_ASSISTANT_FIXTURE_MODE": "1", "TR_ASSISTANT_DB_PATH": str(db), "TR_ASSISTANT_OPTIONAL": optional})
    for name, value in (("TR_ASSISTANT_FIXTURE_WORKSPACE", workspace), ("TR_ASSISTANT_PROVIDER", provider)):
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    return store


def make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    return app


def make_world(tmp_path: Path, monkeypatch, *, optional: str = "P13,P14", provider: str | None = "MOCK", seed_data: bool = True, controlled_clock: bool = False,
               gen_clock: Clock | None = None, rpm: int = 10_000, **seed_kw) -> World19:
    """pytest entry: environment variables and module hooks are restored by monkeypatch, so nothing leaks into other tests."""
    for name in (*ASSISTANT_ENV, *FIXTURE_ENV):
        # Register initially absent variables too: delenv(..., raising=False)
        # alone records nothing when absent, while the builder assigns via os.
        monkeypatch.setenv(name, os.environ.get(name, ""))
        monkeypatch.delenv(name, raising=False)                        # registers the original value: monkeypatch restores it after the test
    clock = Clock() if controlled_clock else None
    monkeypatch.setitem(_horizon, "days", seed_kw.get("retention_days", FIXTURE_RETENTION_DAYS))        # later ingests in this test follow the same choice
    env = build_context(tmp_path / "world", clock=clock, gen_clock=gen_clock)
    if clock is not None:
        monkeypatch.setattr(finance, "now", lambda: clock.now)
        monkeypatch.setattr(context_service, "now", lambda: clock.now)
    monkeypatch.setattr(finance, "registry_provider", lambda: env.ctx.base.registry)
    monkeypatch.setattr(context_service, "registry_provider", lambda: env.ctx.base.registry)
    if seed_data:
        seed(env, gen_clock=gen_clock, **seed_kw)
    store = configure_assistant(tmp_path / "world", optional=optional, provider=provider)
    monkeypatch.setattr(budget, "POLICY", replace(budget.POLICY, requests_per_minute=rpm))
    app = make_app()
    client = ops_client(app, tmp_path, monkeypatch)
    w = World19(env, app, client, tmp_path / "world", store, gen_clock)
    return w


def build_live(root: Path, *, optional: str = "P13,P14") -> FastAPI:
    """A real local server world on the real clock; require the actual application's router integration."""
    env = build_context(root)
    finance.registry_provider = lambda: env.ctx.base.registry
    context_service.registry_provider = lambda: env.ctx.base.registry
    seed(env)
    configure_assistant(root, optional=optional)
    from app.main import app
    assert "/api/v2/assistant/plan" in app.openapi()["paths"], "P19 must be mounted by the real application"
    return app


if __name__ == "__main__":                                                  # python -m tests.p19_world ROOT PORT
    import uvicorn
    uvicorn.run(build_live(Path(sys.argv[1])), host="127.0.0.1", port=int(sys.argv[2]), log_level="warning")


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
