"""P16 paper execution. A deterministic, session-by-session simulator over REALIZED bars.

Clocks (never blended):
  signal_known_at          the research cutoff t (UTC) after the decision session's close; every signal input satisfies available_at <= t
  eligible_execution_at    the open of the FIRST session whose open is strictly after t  (never the decision session, whatever the convention)
  fill_time                that session's open (NEXT_OPEN_TO_NEXT_OPEN) or close (NEXT_CLOSE_TO_NEXT_CLOSE)
The simulator rebalances to equal target weights at the fill reference price, sells before buys, caps each order by a participation limit of the session volume, refuses
fills without a valid bar or volume, and never fabricates a price: a session without a bar is a rejected order, a stale mark or a delisting exit, each visible in the ledger.
Corporate actions and delistings are REALIZED events from the archive as it stood at its own time (they happened whether or not a decision-time feed knew them).
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, localcontext

from app.research.lab import costs as C
from app.research.lab.contracts import CostModel, ExecutionRule, LabError
from app.research.lab.portfolio import Portfolio, s

ZERO = Decimal(0)
D = C.D


@dataclass(frozen=True)
class SessionInfo:
    date: str
    open_utc: datetime
    close_utc: datetime


@dataclass(frozen=True)
class BarRow:
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal | None


@dataclass(frozen=True)
class ActionRow:
    action_type: str
    ex_date: str
    effective_date: str
    terms: Decimal
    revision_id: str


@dataclass
class Env:
    """The realized world of one simulation segment. Nothing outside ``sessions`` is represented, which is how a locked test window stays unreachable."""
    sessions: list[SessionInfo]
    bars: dict[str, dict[str, BarRow]]
    actions: dict[str, list[ActionRow]] = field(default_factory=dict)
    delist_on: dict[str, str] = field(default_factory=dict)          # listing_id -> first session date on which the listing no longer trades
    benchmark: dict[str, BarRow] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    decision_session: str
    signal_known_at: datetime
    targets: tuple[tuple[str, Decimal], ...]        # ordered; weights sum to <= 1
    skipped_reason: str | None = None               # no signal could be formed: nothing is traded and the book is left as it is


def first_feasible_index(env: Env, signal_known_at: datetime) -> int | None:
    opens = [x.open_utc for x in env.sessions]
    i = bisect.bisect_right(opens, signal_known_at)
    return i if i < len(opens) else None


def _ref(bar: BarRow, convention: str) -> Decimal:
    return bar.open if convention == "NEXT_OPEN_TO_NEXT_OPEN" else bar.close


def simulate(env: Env, decisions: list[Decision], cost: CostModel, rule: ExecutionRule, label: str) -> dict:
    if not decisions:
        raise LabError("NO_DECISIONS", 422)
    with localcontext() as ctx:
        ctx.prec = 60
        return _simulate(env, decisions, cost, rule, label)


def _simulate(env: Env, decisions: list[Decision], cost: CostModel, rule: ExecutionRule, label: str) -> dict:
    dates = [x.date for x in env.sessions]
    index = {d: i for i, d in enumerate(dates)}
    pf = Portfolio(initial=D(rule.initial_capital))
    pending: dict[int, tuple[Decision, Decimal]] = {}
    by_decision: dict[int, Decision] = {}
    for dec in decisions:
        if dec.decision_session not in index:
            raise LabError("DECISION_SESSION_OUTSIDE_SEGMENT", 422, dec.decision_session)
        i = index[dec.decision_session]
        if dec.signal_known_at < env.sessions[i].close_utc:
            raise LabError("SIGNAL_BEFORE_DECISION_CLOSE", 422, dec.decision_session)       # an after-close signal is the only kind this laboratory forms
        if i in by_decision:
            raise LabError("DUPLICATE_DECISION", 422, dec.decision_session)
        by_decision[i] = dec
    start = min(by_decision)
    last_close: dict[str, Decimal] = {}
    curve: list[dict] = []
    applied: set[str] = set()
    convention = rule.convention
    div_tax, cgt = D(cost.dividend_tax_pct), D(cost.capital_gains_tax_pct)
    participations: list[Decimal] = []
    clipped = 0
    stale_marks = 0
    rebalance_stats: list[dict] = []
    unfilled_decisions: list[dict] = []
    max_e_ref: Decimal | None = None
    for i in range(start, len(env.sessions)):
        sess = env.sessions[i]
        prev_date = dates[i - 1] if i > start else None
        # 1. realized corporate actions on held listings (shares as held at the start of the session)
        div_credits: list[tuple[str, Decimal, ActionRow]] = []
        entitled_at_start = {k: v for k, v in pf.held().items()}                      # a cash dividend is per PRE-action share: a same-day split must not change the entitlement
        for listing, rows in sorted(env.actions.items()):
            held = pf.positions.get(listing)
            if held is None or held.shares <= 0:
                continue
            for a in sorted(rows, key=lambda r: (r.effective_date, r.revision_id)):
                if a.revision_id in applied:
                    continue
                if a.action_type in ("SPLIT", "BONUS") and (prev_date is None or a.effective_date > prev_date) and a.effective_date <= sess.date:
                    applied.add(a.revision_id)
                    pf.split(listing, a.terms, sess.date, a.revision_id)
                    if listing in last_close:
                        last_close[listing] /= a.terms  # a stale mark must use the same post-action share unit
                elif a.action_type == "DIVIDEND" and (prev_date is None or a.ex_date > prev_date) and a.ex_date <= sess.date:
                    applied.add(a.revision_id)
                    div_credits.append((listing, entitled_at_start[listing], a))
                elif a.action_type in ("RIGHTS", "MERGER") and (prev_date is None or a.effective_date > prev_date) and a.effective_date <= sess.date:
                    raise LabError("UNSUPPORTED_CORPORATE_ACTION_ON_HELD_POSITION", 422, f"{listing}:{a.action_type}:{a.revision_id}")
        # 2. delistings: a held listing that stops trading leaves at the declared recovery of its last close (default 0)
        for listing in sorted(pf.held()):
            gone = env.delist_on.get(listing)
            if gone is not None and gone <= sess.date:
                if listing not in last_close:
                    raise LabError("DELISTING_WITHOUT_ANY_OBSERVED_CLOSE", 422, listing)
                pf.delist({"fill_id": f"{label}|DELIST|{listing}|{sess.date}", "order_id": f"{label}|DELIST|{listing}", "listing_id": listing, "exec_session": sess.date,
                           "fill_time": sess.open_utc.isoformat().replace("+00:00", "Z"), "signal_known_at": None, "eligible_execution_at": None, "decision_session": None,
                           "convention": "EXCEPTIONAL_EXIT"}, last_close[listing], D(rule.delisting_recovery_fraction), cgt)
        # 3. fills of the decision that became executable in this session
        if i in pending:
            dec, e_ref = pending.pop(i)
            stats = _fill(pf, env, sess, dec, e_ref, cost, rule, label, cgt, participations)
            clipped += stats["clipped"]
            rebalance_stats.append(stats)
        # 4. dividends are credited at the close, to the shares held BEFORE this session's trades
        for listing, entitled, a in div_credits:
            pf.dividend(listing, entitled, a.terms, div_tax, sess.date, a.revision_id)
        # 5. mark to market at the close; a held listing without a bar keeps its last observed close and is counted as stale
        marks: dict[str, Decimal] = {}
        stale_today = 0
        for listing in pf.held():
            bar = env.bars.get(listing, {}).get(sess.date)
            if bar is not None:
                last_close[listing] = bar.close
            elif listing not in last_close:
                raise LabError("HELD_LISTING_WITHOUT_ANY_OBSERVED_CLOSE", 422, listing)
            else:
                stale_today += 1
            marks[listing] = last_close[listing]
        for listing in pf.positions:
            marks.setdefault(listing, last_close.get(listing, ZERO))
        stale_marks += stale_today
        eq = pf.equity(marks)
        invested = eq - pf.cash
        curve.append({"session": sess.date, "equity": eq, "cash": pf.cash, "invested": invested, "positions": len(pf.held()), "stale_marks": stale_today,
                      "weights": {k: (p.shares * marks[k] / eq) for k, p in pf.positions.items() if p.shares > 0} if eq > 0 else {}})
        # 6. a decision taken after this close can first trade in a later session
        if i in by_decision:
            dec = by_decision[i]
            if dec.skipped_reason is not None:
                unfilled_decisions.append({"decision_session": dec.decision_session, "reason": dec.skipped_reason})
            else:
                j = first_feasible_index(env, dec.signal_known_at)
                if j is None:
                    unfilled_decisions.append({"decision_session": dec.decision_session, "reason": "NO_FEASIBLE_EXECUTION_SESSION_IN_WINDOW"})
                elif j <= i:
                    raise LabError("IMPOSSIBLE_SAME_SESSION_FILL", 500, dec.decision_session)
                elif j in pending:
                    raise LabError("TWO_DECISIONS_FOR_ONE_SESSION", 422, dec.decision_session)
                else:
                    pending[j] = (dec, eq)
                    max_e_ref = eq if max_e_ref is None else max(max_e_ref, eq)
    for j, (dec, _) in sorted(pending.items()):
        unfilled_decisions.append({"decision_session": dec.decision_session, "reason": "WINDOW_ENDED_BEFORE_EXECUTION"})
    final_marks = {k: last_close.get(k, ZERO) for k in pf.positions}
    recon = pf.reconcile(final_marks)
    return {"portfolio": pf, "curve": curve, "reconciliation": recon, "rebalances": rebalance_stats, "unfilled_decisions": unfilled_decisions, "participations": participations,
            "fills_clipped_by_liquidity": clipped, "stale_marks": stale_marks, "last_close": last_close}


def _floor(x: Decimal) -> Decimal:
    return x.to_integral_value(rounding="ROUND_FLOOR")


def _fill(pf: Portfolio, env: Env, sess: SessionInfo, dec: Decision, e_ref: Decimal, cost: CostModel, rule: ExecutionRule, label: str, cgt: Decimal, participations: list[Decimal]) -> dict:
    convention = rule.convention
    fill_time = sess.open_utc if convention == "NEXT_OPEN_TO_NEXT_OPEN" else sess.close_utc
    if not fill_time > dec.signal_known_at:
        raise LabError("LOOKAHEAD_VIOLATION", 500, f"{dec.decision_session}: fill {fill_time} not after signal {dec.signal_known_at}")
    held = pf.held()
    targets = dict(dec.targets)
    plan: list[tuple[str, str, Decimal]] = []
    sizing_bps = D(cost.slippage_bps)
    sell_plan, buy_plan = [], []
    for listing in sorted(set(held) | set(targets)):
        bar = env.bars.get(listing, {}).get(sess.date)
        have = held.get(listing, ZERO)
        if listing not in targets:
            sell_plan.append((listing, have))
            continue
        if bar is None:
            buy_plan.append((listing, None))                                                   # cannot size without a price: becomes a rejected order below
            continue
        price = _ref(bar, convention) * (Decimal(1) + sizing_bps / C.BP)
        want = _floor(targets[listing] * e_ref / price)
        delta = want - have
        if delta >= 1:
            buy_plan.append((listing, delta))
        elif delta <= -1:
            sell_plan.append((listing, -delta))
    order_rank = {l: n for n, (l, _) in enumerate(dec.targets)}
    buy_plan.sort(key=lambda x: (order_rank.get(x[0], 10**9), x[0]))
    stats = {"decision_session": dec.decision_session, "exec_session": sess.date, "e_ref": e_ref, "buys": ZERO, "sells": ZERO, "orders": 0, "filled": 0, "rejected": 0, "partial": 0, "clipped": 0}
    base = {"signal_known_at": dec.signal_known_at.isoformat().replace("+00:00", "Z"), "eligible_execution_at": sess.open_utc.isoformat().replace("+00:00", "Z"),
            "fill_time": fill_time.isoformat().replace("+00:00", "Z"), "decision_session": dec.decision_session, "exec_session": sess.date, "convention": convention}
    for side, items in (("SELL", sell_plan), ("BUY", buy_plan)):
        for listing, qty in items:
            order_id = f"{label}|{dec.decision_session}|{listing}|{side}"
            order = {"order_id": order_id, "listing_id": listing, "side": side, "requested_qty": None if qty is None else s(qty), "signal_known_at": base["signal_known_at"],
                     "eligible_execution_at": base["eligible_execution_at"], "decision_session": dec.decision_session, "exec_session": sess.date}
            stats["orders"] += 1
            bar = env.bars.get(listing, {}).get(sess.date)
            reason = None
            if env.delist_on.get(listing) is not None and env.delist_on[listing] <= sess.date:
                reason = "DELISTED_AT_EXECUTION"
            elif bar is None or qty is None:
                reason = "NO_BAR_IN_FILL_SESSION"
            elif bar.volume is None:
                reason = "LIQUIDITY_UNKNOWN"
            elif bar.volume <= 0:
                reason = "NO_LIQUIDITY"
            if reason:
                pf.orders.append({**order, "status": "REJECTED", "reason": reason, "filled_qty": "0"})
                stats["rejected"] += 1
                continue
            cap = _floor(D(rule.max_participation) * bar.volume)
            fill_qty = qty if qty <= cap else cap
            if fill_qty < qty:
                stats["clipped"] += 1
            if fill_qty <= 0:
                pf.orders.append({**order, "status": "REJECTED", "reason": "PARTICIPATION_CAP_BELOW_ONE_SHARE", "filled_qty": "0"})
                stats["rejected"] += 1
                continue
            reference = _ref(bar, convention)
            participation = fill_qty / bar.volume
            price, slip = C.fill_price(reference, side, cost, participation)
            if side == "BUY":
                lo, hi = 0, int(fill_qty)
                while lo < hi:                                            # the largest whole quantity whose notional plus charges the cash can pay
                    mid = (lo + hi + 1) // 2
                    n = Decimal(mid) * price
                    if n + C.charges(n, "BUY", cost)["total"] <= pf.cash:
                        lo = mid
                    else:
                        hi = mid - 1
                fill_qty = Decimal(lo)
                if fill_qty <= 0:
                    pf.orders.append({**order, "status": "REJECTED", "reason": "INSUFFICIENT_CASH", "filled_qty": "0"})
                    stats["rejected"] += 1
                    continue
                participation = fill_qty / bar.volume
                price, slip = C.fill_price(reference, side, cost, participation)
            notional = fill_qty * price
            charges = C.charges(notional, side, cost)
            fill = {"fill_id": order_id, "order_id": order_id, "listing_id": listing, "kind": "MARKET_FILL", "reference_price": s(reference), "slippage_bps": s(slip), "participation": s(participation),
                    "bar_volume": s(bar.volume), **base}
            participations.append(participation)
            if side == "BUY":
                pf.buy(fill=fill, qty=fill_qty, price=price, charges=charges)
                stats["buys"] += notional
            else:
                pf.sell(fill=fill, qty=fill_qty, price=price, charges=charges, tax_pct=cgt)
                stats["sells"] += notional
            partial = fill_qty < qty
            pf.orders.append({**order, "status": "PARTIALLY_FILLED" if partial else "FILLED", "reason": ("LIQUIDITY_OR_CASH_LIMIT" if partial else None), "filled_qty": s(fill_qty)})
            stats["partial" if partial else "filled"] += 1
    return stats
