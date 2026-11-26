"""Opening-order execution, versioned EXEC_OPEN_V2 (audit 2026-11-24 I07), for FUTURE simulations. The frozen simulator (execsim.simulate /
simulate_roll, used by the registered EXEC_BAND_v1 and earlier studies) is unchanged.

The legacy path reconstructs the raw open of the entry session as open_adj * raw_close / close_adj ON THE ENTRY SESSION, and filters candidates by it:
a valid morning open whose same-day close is missing disappears and a deeper-ranked name takes the slot, although the close was unknowable when the
opening order was placed. Here:
  1. `freeze_orders` decides the names AND quantities before the open of t+1, from information known at the close of t only: scores, eligibility,
     the trailing ADV through t-1 (as the legacy) and the reference price raw_close[t]. The list never changes afterwards.
  2. `fill_at_open` executes each frozen order at the OBSERVED raw open of t+1 (a raw-basis open array; never reconstructed through a later close):
     FILLED (shares, price, cost), UNFILLED_NO_OPEN (no open: the cash stays uninvested), UNFILLED_CASH (not enough cash), UNKNOWN_FILL (the open
     itself is unknown/not finite while later bars exist: no price is assumed). Cash, shares, costs and proceeds are reported per order.
  3. A RESERVE replaces an unfilled order only under a predeclared executable rule: trigger "UNFILLED_NO_OPEN", time "OPEN_T_PLUS_2", price "OPEN";
     the reserve list is frozen together with the main list. Without a declared reserve, unfilled cash stays cash.
  4. `value_at` marks positions at an observed close; a missing close is UNRESOLVED (no imputed value), never zero and never the last price silently."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

VERSION = "EXEC_OPEN_V2"


@dataclass(frozen=True)
class Reserve:
    trigger: str = "UNFILLED_NO_OPEN"
    time: str = "OPEN_T_PLUS_2"
    price: str = "OPEN"
    size: int = 0                                   # names held in reserve, ranked after the main list


@dataclass(frozen=True)
class OpenPolicy:
    n_names: int = 20
    budget: float = 500_000.0
    adv_frac: float = 0.01
    cost_rate: float = 0.001                        # per side, of traded value (an invented flat rate for the interface; studies pass their own scenario)
    reserve: Reserve = field(default_factory=Reserve)


def freeze_orders(t: int, scores: np.ndarray, eligible: np.ndarray, raw_close: np.ndarray, adv: np.ndarray, pol: OpenPolicy) -> dict:
    """the order list and quantities for entry at the open of t+1, from data through the close of t only. `adv` is the trailing ADV known at t
    (through t-1, as the legacy); `raw_close[:, t]` the reference price. Nothing at t+1 or later is read."""
    ref = raw_close[:, t]
    ok = np.where(eligible & np.isfinite(scores) & np.isfinite(ref) & (ref > 0) & np.isfinite(adv) & (adv > 0))[0]
    ranked = ok[np.argsort(-scores[ok], kind="mergesort")]
    per = pol.budget / pol.n_names
    def order(i):
        q = int(math.floor(min(per, pol.adv_frac * adv[i]) / ref[i]))
        return {"i": int(i), "quantity": q, "ref_price": float(ref[i])}
    main = [order(i) for i in ranked[: pol.n_names]]
    reserve = [order(i) for i in ranked[pol.n_names: pol.n_names + pol.reserve.size]]
    return {"version": VERSION, "origin": int(t), "main": [o for o in main if o["quantity"] >= 1], "too_small": [o["i"] for o in main if o["quantity"] < 1],
            "reserve": [o for o in reserve if o["quantity"] >= 1], "reserve_rule": pol.reserve.__dict__, "frozen_before": "open of t+1"}


def _fill(o: dict, px: float, cash: float, pol: OpenPolicy, when: str) -> tuple[dict, float]:
    value = o["quantity"] * px
    cost = value * pol.cost_rate
    if value + cost > cash:
        return {**o, "state": "UNFILLED_CASH", "when": when}, cash
    return {**o, "state": "FILLED", "when": when, "fill_price": px, "shares": o["quantity"], "value": value, "cost": cost}, cash - value - cost


def fill_at_open(orders: dict, raw_open: np.ndarray, pol: OpenPolicy, cash: float | None = None, later_bars: np.ndarray | None = None) -> dict:
    """execute the frozen list at the observed raw open of t+1 (and a declared reserve at the open of t+2). `later_bars[i]` True when the name has
    any bar after t+1 (so a missing open is UNKNOWN_FILL rather than a halt). Returns per-order states and the cash reconciliation."""
    t = orders["origin"]
    cash0 = pol.budget if cash is None else cash
    cash = cash0
    out, freed = [], 0
    for o in orders["main"]:
        px = raw_open[o["i"], t + 1]
        if not (np.isfinite(px) and px > 0):
            st = "UNKNOWN_FILL" if (later_bars is not None and bool(later_bars[o["i"]])) else "UNFILLED_NO_OPEN"
            out.append({**o, "state": st, "when": "OPEN_T_PLUS_1"})
            freed += st == "UNFILLED_NO_OPEN"
            continue
        r, cash = _fill(o, float(px), cash, pol, "OPEN_T_PLUS_1")
        out.append(r)
    res = []
    if pol.reserve.size and pol.reserve.trigger == "UNFILLED_NO_OPEN" and pol.reserve.time == "OPEN_T_PLUS_2" and t + 2 < raw_open.shape[1]:
        for o in orders["reserve"][:freed]:
            px = raw_open[o["i"], t + 2]
            if np.isfinite(px) and px > 0:
                r, cash = _fill(o, float(px), cash, pol, "OPEN_T_PLUS_2")
            else:
                r = {**o, "state": "UNFILLED_NO_OPEN", "when": "OPEN_T_PLUS_2"}
            res.append(r)
    filled = [x for x in out + res if x["state"] == "FILLED"]
    spent = sum(x["value"] + x["cost"] for x in filled)
    return {"version": VERSION, "orders": out, "reserve_fills": res, "cash_start": cash0, "cash_end": cash, "invested": sum(x["value"] for x in filled), "costs": sum(x["cost"] for x in filled),
            "reconciles": abs(cash0 - spent - cash) < 1e-6, "unfilled_cash_idle": cash, "states": {s: sum(1 for x in out if x["state"] == s) for s in ("FILLED", "UNFILLED_NO_OPEN", "UNFILLED_CASH", "UNKNOWN_FILL")}}


def value_at(fills: dict, raw_close: np.ndarray, s: int, pol: OpenPolicy) -> dict:
    """mark-to-close at session s (gross and net of a selling cost); a position whose close is missing is UNRESOLVED and excluded from the known value."""
    known, unresolved = 0.0, []
    for x in fills["orders"] + fills["reserve_fills"]:
        if x["state"] != "FILLED":
            continue
        c = raw_close[x["i"], s]
        if np.isfinite(c) and c > 0:
            known += x["shares"] * float(c)
        else:
            unresolved.append(x["i"])
    sell_cost = known * pol.cost_rate
    return {"session": int(s), "known_gross": known, "known_net_of_sell_cost": known - sell_cost, "unresolved_positions": unresolved,
            "valuation": "COMPLETE" if not unresolved else "UNRESOLVED", "cash": fills["cash_end"]}
