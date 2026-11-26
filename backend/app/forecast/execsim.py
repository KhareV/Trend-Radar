"""Executable long-only portfolio evaluation (docs/forecasting/final-plan/FORECAST_VALIDATION_AND_PROMOTION_STANDARD.md section 6; amendment AMD-08). A score is evaluated by what an investor could actually have held, not by a rank
correlation.

Policy (all parameters registered in ExecConfig before any confirmatory run): at each origin t (every `spacing` sessions) the top `n_names` eligible names by score are bought at the OPEN of session t+1 and sold at the CLOSE
of session t+H. With H = 20 and spacing = 5 there are four staggered sleeves, each with a quarter of the capital, and the combined book is marked daily as ONE book (sleeve returns are never summed as independent profits).
Shares are integers at RAW prices, a position is at most `max_weight` of its sleeve and at most `adv_frac` of the name's trailing-20-session median rupee turnover; money that cannot be deployed stays in cash (earning zero).
Costs: effective-dated statutory line items of `costs.py` applied to the correct side and notional (STT both sides, stamp on buys, exchange/SEBI/GST, a flat depository charge PER SCRIP SOLD) plus an explicit assumed slippage
per side. Returns are measured on exchange-adjusted prices, so splits and bonuses do not create jumps; dividend treatment follows the exchange's PREVCLOSE adjustment and is NOT verified. A security that stops trading before its
planned exit is liquidated at its last traded price times (1 + terminal_haircut): the haircut is a sensitivity scenario (0, -30%, -55%), never a measurement. No leverage, no shorting, no live trading."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .costs import SCENARIOS, CostScenario


def historical_scenario(slippage_pct_per_side: float = 0.0) -> CostScenario:
    """the BASE statutory line items asserted for the whole history. ASSUMPTION (disclosed): current-era rates are applied to every date; stamp duty and exchange charges were lower for part of the history, so this is
    conservative for those parts; GST/service-tax differences before 2017 are ignored."""
    s = SCENARIOS["BASE"]
    return dataclasses.replace(s, scenario_id="HISTORICAL_CURRENT_RATES", effective_from="2000-01-01", slippage_per_side_pct=slippage_pct_per_side,
                               assumption_flags=s.assumption_flags + ("current-era statutory rates applied to all historical dates (conservative for older periods)",))


@dataclass(frozen=True)
class ExecConfig:
    capital: float = 500_000.0
    n_names: int = 20
    horizon: int = 20
    spacing: int = 5
    max_weight: float = 0.10                     # of the sleeve
    adv_frac: float = 0.01                       # of trailing-20-session median rupee turnover
    slippage_bps_per_side: float = 10.0          # ASSUMPTION (no bid/ask data)
    terminal_haircut: float = 0.0                # applied when a name stops trading before its exit
    scenario: CostScenario = field(default_factory=historical_scenario)
    start: int = 0
    end: int | None = None


@dataclass
class ExecData:
    """arrays aligned to sessions; adjusted open/close are exchange-adjusted, raw_close and volume give raw prices, shares and turnover."""
    dates: tuple[str, ...]
    open_adj: np.ndarray
    close_adj: np.ndarray
    raw_close: np.ndarray
    volume: np.ndarray

    def __post_init__(self):
        with np.errstate(all="ignore"):
            self.raw_open = self.open_adj * self.raw_close / self.close_adj
            turn = self.raw_close * self.volume
            self.adv = pd.DataFrame(turn.T).rolling(20, min_periods=15).median().shift(1).to_numpy().T      # up to t-1


def _side_cost(cfg: ExecConfig, side: str, value: float, date: str) -> float:
    return cfg.scenario.side_cost_inr(side, value, date) + value * cfg.slippage_bps_per_side / 1e4


def simulate(data: ExecData, scores: dict[int, np.ndarray], eligible: dict[int, np.ndarray], cfg: ExecConfig) -> dict:
    """run the REGISTERED policy: every position is bought at the open of t+1 and sold at the close of t+H EXACTLY (the window of the executable target y_exec), whatever the spacing of the origins. One pooled cash
    account: an entry invests min(NAV / n_sleeves, available cash), so when exits and entries interleave irregularly (weekly origins 4-6 sessions apart) the number of concurrent sleeves varies between about three and
    five and some cash is idle; the idle share is reported. `scores[t]` is an N-vector for origin t (NaN = not scoreable); `eligible[t]` an N-vector bool."""
    D = len(data.dates)
    end = D - 1 if cfg.end is None else cfg.end
    origins = sorted(t for t in scores if cfg.start <= t and t + 1 <= end)
    n_sleeve = max(1, cfg.horizon // cfg.spacing)
    cash = cfg.capital
    positions: list[dict] = []
    entries: dict[int, int] = {t + 1: t for t in origins}
    nav = np.full(D, np.nan)
    stats = {"cost_paid": 0.0, "traded_value": 0.0, "buys": 0, "unfilled": 0, "terminal_exits": 0, "dp_sells": 0}
    holds: list[int] = []
    cash_share = []
    last_px: dict[int, float] = {}
    first_session = origins[0] + 1 if origins else cfg.start
    nav_prev = cfg.capital
    for s in range(first_session, end + 1):
        date = data.dates[s]
        t = entries.get(s)
        if t is not None:                                     # buys at the open of s for origin s-1
            alloc = min(nav_prev / n_sleeve, cash)
            sc, el = scores[t], eligible[t]
            ok = np.where(el & np.isfinite(sc) & np.isfinite(data.raw_open[:, s]) & (data.raw_open[:, s] > 0) & np.isfinite(data.adv[:, s]) & (data.adv[:, s] > 0))[0]
            chosen = ok[np.argsort(-sc[ok], kind="mergesort")[: cfg.n_names]]
            stats["unfilled"] += cfg.n_names - len(chosen)
            per = min(alloc / cfg.n_names, cfg.max_weight * nav_prev)
            for i in chosen:
                px = data.raw_open[i, s]
                sh = int(np.floor(min(per, cfg.adv_frac * data.adv[i, s]) / px))
                if sh < 1:
                    stats["unfilled"] += 1
                    continue
                value = sh * px
                cost = _side_cost(cfg, "BUY", value, date)
                if cost + value > cash:
                    stats["unfilled"] += 1
                    continue
                cash -= value + cost
                stats["cost_paid"] += cost
                stats["traded_value"] += value
                stats["buys"] += 1
                positions.append({"i": int(i), "q": sh * px / data.open_adj[i, s], "entry": s, "exit": t + cfg.horizon})   # units in exchange-adjusted terms: q * adjusted price = the rupees held (invariant to later splits and to the arbitrary scale of the adjusted series)
        for p in positions:
            c = data.close_adj[p["i"], s]
            if np.isfinite(c):
                last_px[p["i"]] = c
        keep = []
        for p in positions:                                   # sells at the close of s
            if p["exit"] != s:
                keep.append(p)
                continue
            i = p["i"]
            c = data.close_adj[i, s]
            if not np.isfinite(c):                            # stopped trading: last traded price times the terminal haircut scenario
                c = last_px.get(i, np.nan) * (1.0 + cfg.terminal_haircut)
                stats["terminal_exits"] += 1
            holds.append(s - p["entry"] + 1)
            if not np.isfinite(c):
                continue
            value = p["q"] * c
            cash += value - _side_cost(cfg, "SELL", value, date)
            stats["cost_paid"] += _side_cost(cfg, "SELL", value, date)
            stats["traded_value"] += value
            stats["dp_sells"] += 1
        positions = keep
        mark = cash + sum(p["q"] * (data.close_adj[p["i"], s] if np.isfinite(data.close_adj[p["i"], s]) else last_px.get(p["i"], 0.0)) for p in positions)
        nav[s] = mark
        nav_prev = mark
        cash_share.append(cash / mark if mark > 0 else 1.0)
    r = np.diff(nav[first_session:end + 1]) / nav[first_session:end]
    stats["holding_sessions"] = {"mean": float(np.mean(holds)) if holds else None, "min": int(min(holds)) if holds else None, "max": int(max(holds)) if holds else None, "n": len(holds)}
    stats["mean_cash_share"] = float(np.mean(cash_share)) if cash_share else None
    return {"nav": nav, "first_session": first_session, "daily_return": r, "stats": stats, "final_value": float(nav[end]) if np.isfinite(nav[end]) else None,
            "turnover_per_year": stats["traded_value"] / cfg.capital / max(1e-9, (end - first_session) / 252.0) / 2.0}


def paired_daily(a: dict, b: dict) -> np.ndarray:
    """daily net-return differences (a minus b) on the common session range, for dependence-aware inference (one observation per DATE of the combined book)."""
    lo = max(a["first_session"], b["first_session"])
    na, nb = a["nav"], b["nav"]
    end = min(np.where(np.isfinite(na))[0].max(), np.where(np.isfinite(nb))[0].max())
    ra = np.diff(na[lo:end + 1]) / na[lo:end]
    rb = np.diff(nb[lo:end + 1]) / nb[lo:end]
    return ra - rb


def zero_cost_scenario() -> CostScenario:
    """no statutory line items and no slippage: used ONLY to measure the gross return forgone by a holding policy (EXEC_BAND_v1), never as a performance figure."""
    return dataclasses.replace(SCENARIOS["BASE"], scenario_id="ZERO_COST_GROSS", effective_from="2000-01-01", brokerage_pct=0.0, stt_buy_pct=0.0, stt_sell_pct=0.0, stamp_buy_pct=0.0, exchange_txn_pct=0.0, sebi_pct=0.0, gst_pct=0.0,
                               dp_sell_flat_inr=0.0, slippage_per_side_pct=0.0, assumption_flags=("gross: all costs removed to isolate the return effect of a holding policy",))


def simulate_roll(data: ExecData, scores: dict[int, np.ndarray], eligible: dict[int, np.ndarray], cfg: ExecConfig, keep_rank: int = 0, chains: int = 4, ledger: list | None = None) -> dict:
    """EXEC_BAND_v1 (docs/forecasting/preregistration-exec-band-v1.json). Origins in date order are dealt to `chains` sleeve chains (origin j -> chain j % chains); a chain ROLLS at the OPEN of t+1 of each of its origins.
    At a roll the chain's held names are RETAINED (no trade) when their score at t is finite and their rank among the valid names of that origin is <= `keep_rank` (and they still trade), otherwise SOLD at that open; the freed slots
    are filled with the best valid names the chain does not already hold, sized as in `simulate` (per = min(min(NAV/chains, cash)/n_names, max_weight*NAV), integer shares, 1% of trailing median turnover, missed fills stay cash).
    keep_rank = 0 retains nothing (ROLL_ALL, the registered comparator). One pooled cash account, one daily-marked book, and on the last session everything is sold at the close and its sell-side costs are paid, so neither
    policy is flattered by unsold positions. `ledger` (a list) receives every executed trade as (session, side, security, shares, price, cost)."""
    D = len(data.dates)
    end = D - 1 if cfg.end is None else cfg.end
    origins = sorted(t for t in scores if cfg.start <= t and t + 1 <= end)
    roll_at = {t + 1: (j % chains, t) for j, t in enumerate(origins)}
    held: dict[int, list[dict]] = {c: [] for c in range(chains)}
    cash = cfg.capital
    nav = np.full(D, np.nan)
    stats = {"cost_paid": 0.0, "traded_value": 0.0, "buys": 0, "sells": 0, "unfilled": 0, "terminal_exits": 0, "retained": 0, "rolls": 0, "slots_at_rolls": 0, "end_liquidation_cost": 0.0}
    holds: list[int] = []
    cash_share: list[float] = []
    max_weight_seen = 0.0
    last_px: dict[int, float] = {}
    first_session = origins[0] + 1 if origins else cfg.start
    nav_prev = cfg.capital

    def log(s, side, i, sh, px, cost):
        if ledger is not None:
            ledger.append((int(s), side, int(i), int(sh), float(px), float(cost)))

    for s in range(first_session, end + 1):
        date = data.dates[s]
        ev = roll_at.get(s)
        if ev is not None:
            c, t = ev
            stats["rolls"] += 1
            sc, el = scores[t], eligible[t]
            valid = np.where(el & np.isfinite(sc))[0]
            rank = np.full(len(sc), np.inf)
            rank[valid[np.argsort(-sc[valid], kind="mergesort")]] = np.arange(1, len(valid) + 1)
            kept, retained = [], set()
            for p in held[c]:
                i = p["i"]
                trading = np.isfinite(data.open_adj[i, s]) and np.isfinite(data.raw_open[i, s]) and data.raw_open[i, s] > 0
                if keep_rank > 0 and trading and rank[i] <= keep_rank:
                    kept.append(p)
                    retained.add(i)
                    stats["retained"] += 1
                    continue
                if trading:
                    value = p["q"] * data.open_adj[i, s]
                    px = data.raw_open[i, s]
                else:                                           # stopped trading before this roll: last traded close times the haircut scenario
                    value = p["q"] * last_px.get(i, np.nan) * (1.0 + cfg.terminal_haircut)
                    px = float("nan")
                    stats["terminal_exits"] += 1
                holds.append(s - p["entry"])
                if not np.isfinite(value):
                    continue
                cost = _side_cost(cfg, "SELL", value, date)
                cash += value - cost
                stats["cost_paid"] += cost
                stats["traded_value"] += value
                stats["sells"] += 1
                log(s, "SELL", i, round(p["q"] * data.open_adj[i, s] / data.raw_open[i, s]) if trading else 0, px, cost)
            slots = cfg.n_names - len(kept)
            stats["slots_at_rolls"] += cfg.n_names
            ok = np.where(el & np.isfinite(sc) & np.isfinite(data.raw_open[:, s]) & (data.raw_open[:, s] > 0) & np.isfinite(data.adv[:, s]) & (data.adv[:, s] > 0))[0]
            ok = np.array([i for i in ok if i not in retained], dtype=int)
            chosen = ok[np.argsort(-sc[ok], kind="mergesort")[:slots]] if len(ok) else ok
            stats["unfilled"] += slots - len(chosen)
            per = min(min(nav_prev / chains, cash) / cfg.n_names, cfg.max_weight * nav_prev)
            for i in chosen:
                px = data.raw_open[i, s]
                sh = int(np.floor(min(per, cfg.adv_frac * data.adv[i, s]) / px))
                if sh < 1:
                    stats["unfilled"] += 1
                    continue
                value = sh * px
                cost = _side_cost(cfg, "BUY", value, date)
                if cost + value > cash:
                    stats["unfilled"] += 1
                    continue
                cash -= value + cost
                stats["cost_paid"] += cost
                stats["traded_value"] += value
                stats["buys"] += 1
                log(s, "BUY", i, sh, px, cost)
                kept.append({"i": int(i), "q": sh * px / data.open_adj[i, s], "entry": s})
            held[c] = kept
        for c in held:
            for p in held[c]:
                x = data.close_adj[p["i"], s]
                if np.isfinite(x):
                    last_px[p["i"]] = x
        per_name: dict[int, float] = {}
        for c in held:
            for p in held[c]:
                x = data.close_adj[p["i"], s]
                per_name[p["i"]] = per_name.get(p["i"], 0.0) + p["q"] * (x if np.isfinite(x) else last_px.get(p["i"], 0.0))
        mark = cash + sum(per_name.values())
        if s == end:                                            # both policies liquidate at the last close, paying the sell-side costs
            for c in held:
                for p in held[c]:
                    i = p["i"]
                    x = data.close_adj[i, s]
                    x = x if np.isfinite(x) else last_px.get(i, np.nan) * (1.0 + cfg.terminal_haircut)
                    holds.append(s - p["entry"] + 1)
                    if not np.isfinite(x):
                        continue
                    value = p["q"] * x
                    cost = _side_cost(cfg, "SELL", value, date)
                    cash += value - cost
                    stats["cost_paid"] += cost
                    stats["end_liquidation_cost"] += cost
                    stats["traded_value"] += value
                    stats["sells"] += 1
                    log(s, "SELL", i, round(p["q"] * x / (data.close_adj[i, s] * data.raw_close[i, s] / data.close_adj[i, s])) if np.isfinite(data.close_adj[i, s]) else 0, float(data.raw_close[i, s]), cost)
                held[c] = []
            per_name, mark = {}, cash
        if mark > 0 and per_name:
            max_weight_seen = max(max_weight_seen, max(per_name.values()) / mark)
        nav[s] = mark
        nav_prev = mark
        cash_share.append(cash / mark if mark > 0 else 1.0)
    r = np.diff(nav[first_session:end + 1]) / nav[first_session:end]
    stats["holding_sessions"] = {"mean": float(np.mean(holds)) if holds else None, "max": int(max(holds)) if holds else None, "n": len(holds)}
    stats["mean_cash_share"] = float(np.mean(cash_share)) if cash_share else None
    stats["max_single_name_weight"] = float(max_weight_seen)
    stats["retained_share"] = stats["retained"] / max(1, stats["slots_at_rolls"])
    return {"nav": nav, "first_session": first_session, "daily_return": r, "stats": stats, "final_value": float(nav[end]) if np.isfinite(nav[end]) else None,
            "turnover_per_year": stats["traded_value"] / cfg.capital / max(1e-9, (end - first_session) / 252.0) / 2.0}
