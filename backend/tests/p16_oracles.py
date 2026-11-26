"""Independent P16 oracles: hand-built worlds and straightforward re-implementations (standard library only). Nothing here imports the production arithmetic
(stats / costs / portfolio); only the plain data containers of ``execution`` and ``contracts`` are used to build inputs."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction

from app.research.lab.contracts import CostModel, ExecutionRule
from app.research.lab.execution import ActionRow, BarRow, Decision, Env, SessionInfo

UTC = timezone.utc
START = date(2026, 1, 5)
OPEN_NEXT = "NEXT_OPEN_TO_NEXT_OPEN"
CLOSE_NEXT = "NEXT_CLOSE_TO_NEXT_CLOSE"


def Dm(x) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(str(x))


def sessions(n: int, start: date = START) -> list[SessionInfo]:
    """09:15-15:30 IST = 03:45-10:00 UTC on consecutive calendar days."""
    out = []
    for k in range(n):
        d = start + timedelta(days=k)
        out.append(SessionInfo(d.isoformat(), datetime(d.year, d.month, d.day, 3, 45, tzinfo=UTC), datetime(d.year, d.month, d.day, 10, 0, tzinfo=UTC)))
    return out


def bar(o, c, v="1000", h=None, l=None) -> BarRow:
    o, c = Dm(o), Dm(c)
    return BarRow(open=o, high=Dm(h) if h is not None else max(o, c), low=Dm(l) if l is not None else min(o, c), close=c, volume=None if v is None else Dm(v))


def world(n: int, series: dict[str, list], actions=None, delist_on=None) -> Env:
    """series[listing] = list (one per session) of (open, close[, volume]) tuples or None for no bar."""
    ss = sessions(n)
    bars: dict[str, dict[str, BarRow]] = {}
    for listing, rows in series.items():
        bars[listing] = {}
        for sess, row in zip(ss, rows):
            if row is not None:
                bars[listing][sess.date] = bar(*row)
    return Env(sessions=ss, bars=bars, actions=actions or {}, delist_on=delist_on or {})


def decision(env: Env, k: int, targets, minutes: int = 60, skipped_reason: str | None = None) -> Decision:
    return Decision(env.sessions[k].date, env.sessions[k].close_utc + timedelta(minutes=minutes), tuple((l, Dm(w)) for l, w in targets), skipped_reason)


def cost(**kw) -> CostModel:
    base = dict(schedule_label="oracle-test", brokerage_bps=0, slippage_bps=0)
    base.update(kw)
    return CostModel(**base)


def rule(convention: str = OPEN_NEXT, **kw) -> ExecutionRule:
    base = dict(convention=convention, max_participation=1.0, initial_capital=10000.0)
    base.update(kw)
    return ExecutionRule(**base)


def action(kind: str, ex: str, terms, rev: str, effective: str | None = None) -> ActionRow:
    return ActionRow(kind, ex, effective or ex, Dm(terms), rev)


# --------------------------------------------------------------------- statistics oracles (Fractions)
def hac_oracle(xs, lags):
    n = len(xs)
    f = [Fraction(x) for x in xs]
    m = sum(f) / n
    d = [x - m for x in f]
    g = [sum(d[t] * d[t - l] for t in range(l, n)) / n for l in range(lags + 1)]
    bracket = g[0] + 2 * sum((1 - Fraction(l, lags + 1)) * g[l] for l in range(1, lags + 1))
    return m, bracket / n   # mean, variance of the mean


def holm_oracle(p: dict):
    items = sorted(p.items(), key=lambda kv: kv[1])
    m = len(items)
    adj = [min(1, (m - i) * v) for i, (_, v) in enumerate(items)]
    for i in range(1, m):
        adj[i] = max(adj[i], adj[i - 1])
    return {k: adj[i] for i, (k, _) in enumerate(items)}


def bh_oracle(p: dict):
    items = sorted(p.items(), key=lambda kv: kv[1])
    m = len(items)
    adj = [min(1, v * m / (i + 1)) for i, (_, v) in enumerate(items)]
    for i in range(m - 2, -1, -1):
        adj[i] = min(adj[i], adj[i + 1])
    return {k: adj[i] for i, (k, _) in enumerate(items)}


def ranks_oracle(xs):
    out = []
    for x in xs:
        below = sum(1 for y in xs if y < x)
        equal = sum(1 for y in xs if y == x)
        out.append(below + (equal + 1) / 2)
    return out
