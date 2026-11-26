"""Wall-clock independence of the P19 worlds, and the assistant's reaction to an ELAPSED retention window (injected clocks, host clock untouched).

The synthetic sources retain documents for 30 days (app/context/sources.py).  The shared P19/P20 worlds ingest on the fixture timeline and use a documented
10-year fixture horizon (tests/p19_world.py) so they do not expire against the real clock; the production 30-day rule is asserted here with
``retention_days=None`` at its TRUE boundary (ingest + 30 days, -1 s / 0 / +1 s) and a day later, with the assistant's cutoff and every read-side clock
pinned to the same instant.  Note for the staleness cases: with the production 30-day retention the synthetic catalogue's sources lapse before their evidence can
reach the 90-day stale label, so the stale-labelling cases use the fixture horizon (valid for any source whose retention exceeds 90 days).
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from tests.p10_fixture import NOW as INGEST                                           # the instant every fixture document is ingested (2026-11-01T12:00Z)
from tests.p14_fixture import Clock, T0                                                # the world clock used elsewhere (INGEST + 30 minutes)
from tests.p19_fixtures import claims, no_network  # noqa: F401
from tests.p19_world import make_world, pin_clocks

RETENTION = timedelta(days=30)
RETENTION_BACKED = ("get_issuer_financials", "get_event_evidence", "get_relationships")


def _world(tmp_path, monkeypatch, **kw):
    """The generations are published on the fixture timeline too: with the real clock they would be 'published' after any cutoff earlier than today."""
    return make_world(tmp_path, monkeypatch, gen_clock=Clock(INGEST), **kw)


def _answer(world, instant):
    return world.ask("Investigate NSE:AAA", "INVESTIGATE", as_of=instant.strftime("%Y-%m-%dT%H:%M:%SZ"))[1]


def _states(answer):
    return {e["tool"]: e["state"] for e in answer["answer"]["coverage"]}


def test_the_documented_fixture_timeline_is_what_the_boundary_cases_assume():
    assert INGEST + timedelta(minutes=30) == T0                                          # a drift here would silently shift every boundary below


def test_production_30_day_retention_is_available_one_second_before_its_boundary(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, retention_days=None)           # production default: documents retained 30 days from ingest
    instant = INGEST + RETENTION - timedelta(seconds=1)
    pin_clocks(monkeypatch, instant)
    answer = _answer(world, instant)
    states = _states(answer)
    assert states["get_issuer_financials"] == "AVAILABLE" and states["get_event_evidence"] == "PARTIAL"
    assert len(claims(answer)) >= 27


@pytest.mark.parametrize("seconds", [0, 1, 86_400])
def test_production_30_day_retention_has_elapsed_exactly_at_and_after_its_boundary(tmp_path, monkeypatch, seconds):
    world = _world(tmp_path, monkeypatch, retention_days=None)
    instant = INGEST + RETENTION + timedelta(seconds=seconds)                   # 0 s = the inclusive boundary: the window is over when retention_until <= now
    pin_clocks(monkeypatch, instant)
    answer = _answer(world, instant)
    states = _states(answer)
    assert all(states[tool] == "UNAVAILABLE" for tool in RETENTION_BACKED), states        # withheld, never relabelled as current evidence
    assert len(claims(answer)) <= 18


def test_the_expired_window_is_a_withdrawal_not_a_silent_fallback_to_older_text(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, retention_days=None)
    before_instant, at_instant = INGEST + RETENTION - timedelta(seconds=1), INGEST + RETENTION
    pin_clocks(monkeypatch, before_instant)
    before = len(claims(_answer(world, before_instant)))
    pin_clocks(monkeypatch, at_instant)
    after = len(claims(_answer(world, at_instant)))
    assert after < before                                                                  # strictly fewer claims the instant the window closes


@pytest.mark.parametrize("days", [31, 85])
def test_default_fixture_horizon_world_is_fresh_inside_the_90_day_staleness_window(tmp_path, monkeypatch, days):
    world = _world(tmp_path, monkeypatch)                                               # documented 10-year fixture horizon
    instant = T0 + timedelta(days=days)
    pin_clocks(monkeypatch, instant)
    answer = _answer(world, instant)
    assert _states(answer)["get_issuer_financials"] == "AVAILABLE" and not any(e["stale"] for e in answer["answer"]["coverage"])
    assert not any("STALE" in " ".join(c["limitations"]) for c in claims(answer))


@pytest.mark.parametrize("days", [95, 400])
def test_evidence_older_than_the_90_day_window_is_served_but_labelled_stale_never_as_current(tmp_path, monkeypatch, days):
    world = _world(tmp_path, monkeypatch)
    instant = T0 + timedelta(days=days)
    pin_clocks(monkeypatch, instant)
    answer = _answer(world, instant)
    assert len(claims(answer)) >= 27                                                        # still within the fixture horizon: served ...
    stale = {e["tool"] for e in answer["answer"]["coverage"] if e["stale"]}
    assert {"get_event_evidence", "get_issuer_financials", "get_public_sources"} <= stale   # ... and every dated source says so
    assert any("STALE" in " ".join(c["limitations"]) for c in claims(answer))
