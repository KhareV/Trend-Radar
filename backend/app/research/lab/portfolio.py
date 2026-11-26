"""P16 portfolio accounting. Exact ``Decimal`` cash, whole-share orders, an append-only ledger and a reconciliation that is recomputed from the ledger alone.

Identities (checked by ``reconcile``, to 1e-9):
  cash            = initial + sum(ledger cash flows)
  equity - initial = realized_net_pnl + unrealized_pnl + net_dividends
where a buy adds notional + charges to the cost basis, a sell realises  proceeds - charges - tax - basis_sold,  and a delisting write-off realises  recovery - basis.
No fill can be applied twice, cash cannot go negative and a position cannot go short.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from typing import Any

from app.research.lab.contracts import LabError

ZERO = Decimal(0)
TOL = Decimal("1e-9")


def s(value: Decimal) -> str:
    return format(value, "f")


@dataclass
class Position:
    shares: Decimal = ZERO
    basis: Decimal = ZERO                 # cost of the shares held, including the buy-side charges


@dataclass
class Portfolio:
    initial: Decimal
    cash: Decimal = ZERO
    positions: dict[str, Position] = field(default_factory=dict)
    orders: list[dict] = field(default_factory=list)
    fills: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    realized_net: Decimal = ZERO
    dividends_net: Decimal = ZERO
    charges_paid: Decimal = ZERO
    tax_paid: Decimal = ZERO
    bought_value: Decimal = ZERO
    sold_value: Decimal = ZERO
    _fill_ids: set[str] = field(default_factory=set)

    def __post_init__(self):
        self.cash = self.initial

    def held(self) -> dict[str, Decimal]:
        return {k: p.shares for k, p in sorted(self.positions.items()) if p.shares > 0}

    def _register(self, fill_id: str) -> None:
        if fill_id in self._fill_ids:
            raise LabError("DUPLICATE_FILL", 500, fill_id)
        self._fill_ids.add(fill_id)

    def buy(self, *, fill: dict, qty: Decimal, price: Decimal, charges: dict[str, Decimal]) -> None:
        self._register(fill["fill_id"])
        notional = qty * price
        outlay = notional + charges["total"]
        if qty <= 0 or outlay > self.cash:
            self._fill_ids.discard(fill["fill_id"])
            raise LabError("NEGATIVE_CASH" if qty > 0 else "INVALID_QUANTITY", 500, fill["fill_id"])
        pos = self.positions.setdefault(fill["listing_id"], Position())
        pos.shares += qty
        pos.basis += outlay
        self.cash -= outlay
        self.charges_paid += charges["total"]
        self.bought_value += notional
        self.fills.append({**fill, "side": "BUY", "qty": s(qty), "price": s(price), "notional": s(notional), "charges": {k: s(v) for k, v in charges.items()}, "tax": "0", "cash_effect": s(-outlay)})

    def sell(self, *, fill: dict, qty: Decimal, price: Decimal, charges: dict[str, Decimal], tax_pct: Decimal) -> Decimal:
        self._register(fill["fill_id"])
        pos = self.positions.get(fill["listing_id"])
        if qty <= 0 or pos is None or qty > pos.shares:
            self._fill_ids.discard(fill["fill_id"])
            raise LabError("SHORT_SALE_REFUSED" if qty > 0 else "INVALID_QUANTITY", 500, fill["fill_id"])
        notional = qty * price
        proceeds = notional - charges["total"]
        with localcontext() as ctx:
            ctx.prec = 60
            basis_sold = pos.basis if qty == pos.shares else pos.basis * qty / pos.shares
            tax = max(ZERO, proceeds - basis_sold) * tax_pct / Decimal(100)
        pos.shares -= qty
        pos.basis -= basis_sold
        if pos.shares == 0:
            pos.basis = ZERO
        self.cash += proceeds - tax
        self.realized_net += proceeds - tax - basis_sold
        self.charges_paid += charges["total"]
        self.tax_paid += tax
        self.sold_value += notional
        self.fills.append({**fill, "side": "SELL", "qty": s(qty), "price": s(price), "notional": s(notional), "charges": {k: s(v) for k, v in charges.items()}, "tax": s(tax),
                           "cash_effect": s(proceeds - tax), "basis_sold": s(basis_sold)})
        return proceeds - tax

    def split(self, listing_id: str, ratio: Decimal, session: str, revision_id: str) -> None:
        pos = self.positions.get(listing_id)
        if pos is None or pos.shares <= 0:
            return
        before = pos.shares
        pos.shares *= ratio
        self.events.append({"type": "SPLIT_OR_BONUS", "session": session, "listing_id": listing_id, "ratio": s(ratio), "shares_before": s(before), "shares_after": s(pos.shares), "revision_id": revision_id, "cash_effect": "0"})

    def dividend(self, listing_id: str, entitled: Decimal, per_share: Decimal, tax_pct: Decimal, session: str, revision_id: str) -> Decimal:
        gross = entitled * per_share
        tax = gross * tax_pct / Decimal(100)
        net = gross - tax
        self.cash += net
        self.dividends_net += net
        self.tax_paid += tax
        self.events.append({"type": "DIVIDEND", "session": session, "listing_id": listing_id, "shares_entitled": s(entitled), "per_share": s(per_share), "gross": s(gross), "tax": s(tax), "cash_effect": s(net),
                            "revision_id": revision_id})
        return net

    def delist(self, fill: dict, last_close: Decimal, recovery_fraction: Decimal, tax_pct: Decimal) -> None:
        """Exceptional exit: shares leave at ``recovery_fraction`` of the last observed close (default 0: written off). No charges."""
        self._register(fill["fill_id"])
        pos = self.positions[fill["listing_id"]]
        price = last_close * recovery_fraction
        proceeds = pos.shares * price
        tax = max(ZERO, proceeds - pos.basis) * tax_pct / Decimal(100)
        self.cash += proceeds - tax
        self.realized_net += proceeds - tax - pos.basis
        self.tax_paid += tax
        self.fills.append({**fill, "side": "SELL", "kind": "DELISTING_EXIT", "qty": s(pos.shares), "price": s(price), "notional": s(proceeds), "charges": {}, "tax": s(tax),
                           "cash_effect": s(proceeds - tax), "basis_sold": s(pos.basis), "last_close": s(last_close), "recovery_fraction": s(recovery_fraction)})
        pos.shares, pos.basis = ZERO, ZERO

    def equity(self, marks: dict[str, Decimal]) -> Decimal:
        return self.cash + sum((p.shares * marks[k] for k, p in self.positions.items() if p.shares > 0), ZERO)

    def unrealized(self, marks: dict[str, Decimal]) -> Decimal:
        return sum((p.shares * marks[k] - p.basis for k, p in self.positions.items() if p.shares > 0), ZERO)

    def reconcile(self, marks: dict[str, Decimal]) -> dict[str, Any]:
        """Recomputed from the ledger records only (strings), then compared with the live state."""
        from_ledger = self.initial
        for f in self.fills:
            from_ledger += Decimal(f["cash_effect"])
        for e in self.events:
            from_ledger += Decimal(e["cash_effect"])
        eq = self.equity(marks)
        pnl_gap = eq - self.initial - (self.realized_net + self.unrealized(marks) + self.dividends_net)
        cash_gap = self.cash - from_ledger
        ok = abs(cash_gap) <= TOL and abs(pnl_gap) <= TOL and self.cash >= 0 and all(p.shares >= 0 for p in self.positions.values())
        out = {"ok": ok, "cash_gap": s(cash_gap), "pnl_identity_gap": s(pnl_gap), "cash": s(self.cash), "equity": s(eq), "realized_net_pnl": s(self.realized_net), "unrealized_pnl": s(self.unrealized(marks)),
               "net_dividends": s(self.dividends_net), "charges_paid": s(self.charges_paid), "tax_paid": s(self.tax_paid), "initial": s(self.initial)}
        if not ok:
            raise LabError("ACCOUNTING_IDENTITY_BROKEN", 500, str({k: out[k] for k in ("cash_gap", "pnl_identity_gap")}))
        return out
