"""A complete synthetic P14 world (generations, context, monitoring store) for the cross-language fixtures and the live browser server. No pytest needed."""
from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.context import service as context_service
from app.finance import service as finance
from app.monitoring.store import MonitorStore, utc_now
from app.scans.generations import GenerationStore
from tests.p14_fixture import DIVIDEND_TEXT, Clock, Env14, KEY
from tests.p11_fixture import make_env11


def build_world(root: Path, *, controlled_clock: bool) -> Env14:
    root.mkdir(parents=True, exist_ok=True)
    os.environ.update({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1", "TR_SERVING_FIXTURE_MODE": "1", "TR_SERVING_DB_PATH": str(root / "serving.sqlite"),
                       "TR_SERVING_PRIVATE_ROOT": str(root / "private"), "TR_CONTEXT_FIXTURE_MODE": "1", "TR_CONTEXT_DB_PATH": str(root / "context.db"),
                       "TR_CONTEXT_BLOB_ROOT": str(root / "blobs"), "TR_MONITOR_FIXTURE_MODE": "1", "TR_MONITOR_DB_PATH": str(root / "monitor.db")})
    os.environ.pop("TR_MONITOR_DELIVERY_ENABLED", None)
    gens = GenerationStore(create_engine(f"sqlite:///{root / 'serving.sqlite'}", poolclass=NullPool, connect_args={"timeout": 10}), root / "private")
    gens.upgrade()
    clock = Clock()
    ctx = make_env11(root)
    if controlled_clock:
        ctx.clock.now = clock.now - timedelta(minutes=30)
        finance.now = lambda: clock.now
        context_service.now = lambda: clock.now
        finance.registry_provider = lambda: ctx.base.registry
    store = MonitorStore(create_engine(f"sqlite:///{root / 'monitor.db'}", poolclass=NullPool, connect_args={"timeout": 5}), clock=clock if controlled_clock else utc_now)
    store.upgrade()
    return Env14(store, ctx, gens, clock, client=None, mp=None)


def seed_rich(env: Env14, *, earn_date: str = "2026-11-10", div_date: str = "2026-10-30", rumour_date: str = "2026-10-29") -> None:
    """Two sessions where AAA crosses 50 upward, one confirmed catalyst and one official event for iss_a, plus an unverified report about iss_b.

    The defaults are the fixture timeline (world present 2026-11-01): the catalyst is nine days ahead, the official event two days and the report three days
    behind.  A world whose present is the real present (the live browser server) passes the same offsets relative to its own present, because a catalyst
    announced after its date is, correctly, not a catalyst.
    """
    from datetime import date as _date
    spoken = _date.fromisoformat(rumour_date)
    env.publish("w0", 290, scores={"NSE:AAA": 40, "NSE:BBB": 52, "NSE:CCC": 50})
    env.publish("w1", 291, scores={"NSE:AAA": 60, "NSE:BBB": 52, "NSE:CCC": 71})
    env.schedule("earn", earn_date)
    env.schedule("div", div_date, body=DIVIDEND_TEXT)
    env.schedule("rumour", rumour_date, authority="synthetic_news", refs=(("ISIN", "INE009A01021"),), body=f"Sources say the company agreed to acquire a 26% stake in a supplier on {spoken.day} {spoken:%B %Y}.")
