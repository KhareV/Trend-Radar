"""Versioned trusted budgets: request caps, rate/concurrency limits, daily/monthly synthetic spend caps, atomic reservation and idempotent settlement.

All limits are server constants (``POLICY``); a request can only lower nothing and raise nothing. Time is the trusted server clock (``policy.now``),
never a request ``as_of``. Costs are SYNTHETIC micro-units: the deterministic mock is free and no live provider price or approval is invented.
A reservation that is never settled (crash, hang) expires and is CHARGED IN FULL, so a failure cannot be used to dodge a cap.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from app.ai import policy
from app.ai.contracts import BUDGET_VERSION, LimitsView, PLANNER_VERSION, POLICY_VERSION, PROMPT_VERSION
from app.ai.store import AssistantStore, StoreError, iso, new_id, parse


@dataclass(frozen=True)
class BudgetPolicy:
    version: str = BUDGET_VERSION
    max_question_chars: int = 1000
    max_context_notes_chars: int = 1000
    max_body_bytes: int = 16384
    max_response_bytes: int = 262144
    max_tool_calls: int = 12
    max_plan_steps: int = 12
    max_recursion_depth: int = 1                # a step may read an EARLIER step's result; a step can never spawn a step or a plan
    max_claims: int = 30
    max_input_tokens: int = 6000
    max_output_tokens: int = 1500
    session_ttl_seconds: int = 1800
    max_sessions: int = 50
    max_answers_per_session: int = 3
    requests_per_minute: int = 30
    max_in_flight: int = 2
    daily_spend_cap_micros: int = 2_000_000
    monthly_spend_cap_micros: int = 20_000_000
    reservation_ttl_seconds: int = 60
    provider_timeout_ms: int = 3000
    automatic_retries: int = 0
    total_timeout_ms: int = 90000
    stale_after_days: int = 90


POLICY = BudgetPolicy()


def limits_view() -> LimitsView:
    p = POLICY
    return LimitsView(budget_version=p.version, max_question_chars=p.max_question_chars, max_context_notes_chars=p.max_context_notes_chars, max_body_bytes=p.max_body_bytes,
                      max_tool_calls=p.max_tool_calls, max_plan_steps=p.max_plan_steps, max_claims=p.max_claims, max_input_tokens=p.max_input_tokens, max_output_tokens=p.max_output_tokens,
                      session_ttl_seconds=p.session_ttl_seconds, max_sessions=p.max_sessions, requests_per_minute=p.requests_per_minute, max_in_flight=p.max_in_flight,
                      daily_spend_cap_micros=p.daily_spend_cap_micros, monthly_spend_cap_micros=p.monthly_spend_cap_micros, provider_timeout_ms=p.provider_timeout_ms,
                      automatic_retries=p.automatic_retries, spend_unit="SYNTHETIC_MICRO_UNITS")


def estimate_tokens(text: str) -> int:
    return max(1, math.ceil(len(text.encode("utf-8")) / 4))


def price(input_tokens: int, output_tokens: int, in_per_1k: int, out_per_1k: int) -> int:
    """Synthetic micro-units, rounded up so a reservation never under-covers the settlement."""
    return math.ceil(input_tokens * in_per_1k / 1000) + math.ceil(output_tokens * out_per_1k / 1000)


@dataclass(frozen=True)
class Reservation:
    usage_id: str
    kind: str
    reserved_micros: int
    budget_exhausted: bool


@dataclass(frozen=True)
class Outcome:
    status: str                      # COMPLETED | FALLBACK | FAILED | REFUSED | RELEASED(=FAILED with cost 0)
    cost_micros: int = 0
    tool_calls: int = 0
    evidence_items: int = 0
    claims: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    model_version: str | None = None


def reservation_seconds() -> int:
    """Lease covers the whole trusted request deadline plus bounded database/serialization cleanup."""
    return max(POLICY.reservation_ttl_seconds, math.ceil(POLICY.total_timeout_ms / 1000) + 30)


def _day(at: datetime) -> str:
    return at.strftime("%Y-%m-%d")


def _month(at: datetime) -> str:
    return at.strftime("%Y-%m")


def _sweep(conn, at: datetime) -> None:
    """Close out reservations whose owner never settled them: crash, hang or lost worker. They are charged in full (the call may have run)."""
    conn.execute("UPDATE tr_assistant_usage SET status = 'EXPIRED_CHARGED', cost_micros = reserved_micros, settled_at = ? WHERE status = 'RESERVED' AND expires_at <= ?", (iso(at), iso(at)))


def spend(conn, at: datetime) -> dict:
    out = {}
    for label, column, value in (("day", "day", _day(at)), ("month", "month", _month(at))):
        spent = conn.execute(f"SELECT COALESCE(SUM(cost_micros), 0) FROM tr_assistant_usage WHERE {column} = ? AND status <> 'RESERVED'", (value,)).fetchone()[0]
        reserved = conn.execute(f"SELECT COALESCE(SUM(reserved_micros), 0) FROM tr_assistant_usage WHERE {column} = ? AND status = 'RESERVED'", (value,)).fetchone()[0]
        out[label] = (value, spent, reserved)
    return out


def reserve(store: AssistantStore, kind: str, estimate_micros: int, *, ai_mode: str, provider_id: str) -> Reservation:
    """Atomically admit a request: rate limit, concurrency, then spend caps (BEGIN IMMEDIATE serialises concurrent callers).

    Over the spend caps the request is NOT refused: it is admitted with a zero-cost reservation and ``budget_exhausted=True`` so the caller serves the free,
    deterministic evidence-only answer. Rate and concurrency limits do refuse (429)."""
    p = POLICY
    at = policy.now()
    with store.write() as conn:
        _sweep(conn, at)
        store.purge_expired(conn,at)
        if conn.execute("SELECT COUNT(*) FROM tr_assistant_usage WHERE created_at > ?", (iso(at - timedelta(seconds=60)),)).fetchone()[0] >= p.requests_per_minute:
            raise StoreError("RATE_LIMITED", 429)
        if conn.execute("SELECT COUNT(*) FROM tr_assistant_usage WHERE status = 'RESERVED'").fetchone()[0] >= p.max_in_flight:
            raise StoreError("CONCURRENCY_LIMITED", 429)
        totals = spend(conn, at)
        exhausted = estimate_micros > 0 and (totals["day"][1] + totals["day"][2] + estimate_micros > p.daily_spend_cap_micros
                                             or totals["month"][1] + totals["month"][2] + estimate_micros > p.monthly_spend_cap_micros)
        granted = 0 if exhausted else estimate_micros
        usage_id = new_id("use", 12)
        conn.execute("INSERT INTO tr_assistant_usage (usage_id, kind, status, ai_mode, provider_id, prompt_version, policy_version, planner_version, reserved_micros, day, month, created_at, expires_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (usage_id, kind, "RESERVED", ai_mode, provider_id, PROMPT_VERSION, POLICY_VERSION, PLANNER_VERSION, granted, _day(at), _month(at), iso(at),
                                                              iso(at + timedelta(seconds=reservation_seconds()))))
    return Reservation(usage_id, kind, granted, exhausted)


def settle(store: AssistantStore, usage_id: str, outcome: Outcome) -> dict:
    """Idempotent: the first call settles; any later call (retry, double delivery, late timeout path) returns the stored result and changes nothing.
    The charged cost can never exceed the reservation, so concurrent settlements cannot overspend the cap that admitted them."""
    at = policy.now()
    with store.write() as conn:
        row = conn.execute("SELECT * FROM tr_assistant_usage WHERE usage_id = ?", (usage_id,)).fetchone()
        if row is None:
            raise StoreError("STORE_UNAVAILABLE")
        if row["status"] == "RESERVED":
            cost = min(max(0, outcome.cost_micros), row["reserved_micros"])
            conn.execute("UPDATE tr_assistant_usage SET status = ?, cost_micros = ?, tool_calls = ?, evidence_items = ?, claims = ?, input_tokens = ?, output_tokens = ?, model_version = ?, "
                         "settled_at = ? WHERE usage_id = ? AND status = 'RESERVED'",
                         (outcome.status if outcome.status in ("COMPLETED", "FALLBACK", "FAILED", "REFUSED") else "FAILED", cost, outcome.tool_calls, outcome.evidence_items, outcome.claims,
                          outcome.input_tokens, outcome.output_tokens, outcome.model_version, iso(at), usage_id))
            row = conn.execute("SELECT * FROM tr_assistant_usage WHERE usage_id = ?", (usage_id,)).fetchone()
        return dict(row)


def summary(store: AssistantStore) -> dict:
    at = policy.now()
    store.require_active()
    p = POLICY
    with store.write() as conn:                      # the sweep is a write; keep it serialised with reservations
        _sweep(conn, at)
        store.purge_expired(conn,at)
        totals = spend(conn, at)
        last_minute = conn.execute("SELECT COUNT(*) FROM tr_assistant_usage WHERE created_at > ?", (iso(at - timedelta(seconds=60)),)).fetchone()[0]
        in_flight = conn.execute("SELECT COUNT(*) FROM tr_assistant_usage WHERE status = 'RESERVED'").fetchone()[0]
        rows = [dict(r) for r in conn.execute("SELECT * FROM tr_assistant_usage ORDER BY created_at DESC, usage_id LIMIT 50")]
    return {"totals": totals, "last_minute": last_minute, "in_flight": in_flight, "rows": rows, "policy": p}


__all__ = ["POLICY", "BudgetPolicy", "Reservation", "Outcome", "reserve", "settle", "summary", "price", "estimate_tokens", "limits_view", "replace", "parse"]
