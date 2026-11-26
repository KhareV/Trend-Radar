"""Price-only research candidates, evaluated the way the mandate requires: chronological, non-overlapping decision dates, universe-relative targets, COSTS, a multiple-testing correction across every
hypothesis tried, a positive and a negative control, and a ledger that keeps rejected hypotheses. Everything is EXPLORATORY and labelled so: the saved history is about one year of survivors only.

Nothing here promotes a model. The frozen legacy_v1 composite stays the baseline; a candidate would need real out-of-sample evidence (a locked period and forward records) before it could replace it."""
from __future__ import annotations

import math
import random
from typing import Callable

from .evaluation import MIN_EVAL_DATES, Signal, mom, spearman
from .targets import HORIZONS, MIN_NAMES, Panel, forward_return, relative_outcomes

# Delivery-equity costs: an ASSUMPTION written on 10 Nov 2026 from memory of public fee schedules, NOT cited to a dated source and NOT checked against any broker contract. Components (percent of traded value):
#   buy:  STT 0.100 + NSE transaction ~0.003 + SEBI 0.0001 + GST on those ~0.0006 + stamp duty 0.015  = ~0.119
#   sell: STT 0.100 + the same exchange/SEBI/GST items + depository charge (fixed per scrip: ~0.016% only at a Rs 1 lakh position; it scales as 1/position size)  = ~0.119
#   slippage 0.10 per side (liquid names; small caps are worse). Zero brokerage (a discount broker). NOT modelled: capital-gains tax, non-discount brokerage, market impact, a bid-ask study.
COSTS = {"as_of": "2026-11-10", "buy_pct": 0.119, "sell_pct": 0.119, "slippage_per_side_pct": 0.10, "assumption": True, "source_cited": False,
         "not_modelled": ["capital-gains tax", "non-discount brokerage", "market impact", "wider small-cap spreads"]}
ROUND_TRIP = (COSTS["buy_pct"] + COSTS["sell_pct"] + 2 * COSTS["slippage_per_side_pct"]) / 100.0
QUINTILE = 5


# ---------------------------------------------------------------- statistics (no scipy dependency)
def _betacf(a: float, b: float, x: float) -> float:
    tiny, qab, qap, qam = 1e-300, a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-16:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    return math.exp(lbeta) * _betacf(a, b, x) / a if x < (a + 1.0) / (a + b + 2.0) else 1.0 - math.exp(lbeta) * _betacf(b, a, 1.0 - x) / b


def t_pvalue(t: float, df: int) -> float:
    """Two-sided p-value of a Student t statistic."""
    if df < 1 or not math.isfinite(t):
        return 1.0
    return betainc(df / 2.0, 0.5, df / (df + t * t))


def t_crit(alpha: float, df: int) -> float:
    """Two-sided critical t for a given (adjusted) alpha, by bisection on t_pvalue."""
    lo, hi = 0.0, 1e4
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_pvalue(mid, df) > alpha:
            lo = mid
        else:
            hi = mid
    return hi


def p_greater(t: float | None, df: int) -> float:
    """One-sided p-value for H1: mean > 0."""
    if t is None:
        return 1.0
    p2 = t_pvalue(t, df)
    return p2 / 2 if t > 0 else 1.0 - p2 / 2


def holm(pvalues: list[float]) -> list[float]:
    """Holm-Bonferroni adjusted p-values (family-wise error control), returned in the input order."""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    adj, running = [0.0] * m, 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvalues[i]))
        adj[i] = running
    return adj


def mean_t(xs: list[float]) -> tuple[float, float, float | None]:
    n = len(xs)
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1)) if n > 1 else 0.0
    return m, sd, (m / (sd / math.sqrt(n)) if sd > 0 else None)


# ---------------------------------------------------------------- candidate signals (each uses closes at index <= t only, and ignores names with a suspected corporate-action break inside the window)
def _has_break(panel: Panel, ticker: str, t: int, n: int) -> bool:
    return any(t - n < b <= t for b in (panel.breaks or {}).get(ticker, ()))


def _closes(panel: Panel, ticker: str, t: int, n: int):
    if _has_break(panel, ticker, t, n):
        return None
    seg = panel.closes[ticker][t - n:t + 1] if t - n >= 0 else None
    return seg if seg and all(c is not None for c in seg) else None


def with_warmup(sig: Signal, n: int) -> Signal:
    sig.warmup = n                                                                      # sessions of history the signal needs: the first decision date is n + 1
    return sig


def momentum(lookback: int, skip: int = 0) -> Signal:
    base = mom(lookback, skip)

    def clean(panel: Panel, t: int) -> dict[str, float]:
        return {tk: v for tk, v in base(panel, t).items() if not _has_break(panel, tk, t, lookback + skip)}
    clean.__name__ = base.__name__
    return with_warmup(clean, lookback + skip)


def sector_relative(sectors: dict[str, str], lookback: int = 63) -> Signal:
    base = momentum(lookback)

    def sector_rel_mom(panel: Panel, t: int) -> dict[str, float]:
        raw = base(panel, t)
        groups: dict[str, list[float]] = {}
        for tk, v in raw.items():
            groups.setdefault(sectors.get(tk, "?"), []).append(v)
        means = {s: sum(v) / len(v) for s, v in groups.items() if len(v) >= 3}
        return {tk: v - means[sectors.get(tk, "?")] for tk, v in raw.items() if sectors.get(tk, "?") in means}
    return with_warmup(sector_rel_mom, lookback)


def low_vol(lookback: int = 63) -> Signal:
    def lowvol63(panel: Panel, t: int) -> dict[str, float]:
        out = {}
        for tk in panel.closes:
            seg = _closes(panel, tk, t, lookback)
            if seg:
                r = [seg[i + 1] / seg[i] - 1 for i in range(lookback)]
                m = sum(r) / len(r)
                out[tk] = -math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1))
        return out
    return with_warmup(lowvol63, lookback)


def reversal(lookback: int = 5) -> Signal:
    def reversal5(panel: Panel, t: int) -> dict[str, float]:
        out = {}
        for tk in panel.closes:
            seg = _closes(panel, tk, t, lookback)
            if seg:
                out[tk] = -(seg[-1] / seg[0] - 1)
        return out
    return with_warmup(reversal5, lookback)


def random_control(seed: int = 7) -> Signal:
    def random_rank(panel: Panel, t: int) -> dict[str, float]:                  # NEGATIVE CONTROL: no information; must not look significant
        rng = random.Random(seed * 100003 + t)
        return {tk: rng.random() for tk in panel.closes}
    return with_warmup(random_rank, 1)


# ---------------------------------------------------------------- evaluation
OFFSETS = 5     # decision-date grids starting at first_t, first_t+1, ... : one grid is an arbitrary draw (the same H20 test moved p from 0.11 to 0.99 with the start), so all are used and the MEDIAN is reported


def _one_grid(panel: Panel, signal: Signal, h: int, start: int, round_trip: float) -> dict | None:
    ics, gross, turns, prev = [], [], [], None
    t = start
    while t + h < len(panel.dates):
        out = relative_outcomes(panel, t, h)
        sig = signal(panel, t)
        names = [n for n in out if n in sig]
        if len(names) >= MIN_NAMES:
            ic = spearman([sig[n] for n in names], [out[n] for n in names])
            if ic is not None:
                order = sorted(names, key=lambda n: sig[n])
                q = max(1, len(order) // QUINTILE)
                top = set(order[-q:])
                ics.append(ic)
                gross.append(sum(out[n] for n in top) / q)                          # universe-relative return of the top quintile
                turns.append(1.0 if prev is None else 1.0 - len(top & prev) / len(top))      # share of the holding replaced (the first period pays the full entry)
                prev = top
        t += h
    return {"ics": ics, "gross": gross, "turn": turns} if len(ics) >= 2 else None


def evaluate(panel: Panel, signal: Signal, horizon_id: str, first_t: int | None = None, *, round_trip: float = ROUND_TRIP) -> dict:
    """Rank IC (the predeclared primary metric) and the long-only top-quintile result, gross and after costs, on decision dates spaced h sessions apart, over several date grids.
    Net = gross - turnover x round trip (turnover measured from the actual membership); the stress case charges 100% turnover every period. Benchmark: a cost-free equal-weight buy-and-hold."""
    h = HORIZONS[horizon_id]
    warm = getattr(signal, "warmup", None)
    start0 = first_t if first_t is not None else ((warm + 1) if warm is not None else 127)
    grids = [g for g in (_one_grid(panel, signal, h, start0 + o, round_trip) for o in range(min(OFFSETS, h))) if g]
    row = {"signal": signal.__name__, "horizon": horizon_id, "first_decision_index": start0}
    n = min((len(g["ics"]) for g in grids), default=0)
    if not grids or n < MIN_EVAL_DATES:
        return {**row, "dates": n, "status": "NOT_EVALUABLE", "reason": f"only {n} independent dates; at least {MIN_EVAL_DATES} are required"}
    per = []
    for g in grids:
        m_ic, sd_ic, t_ic = mean_t(g["ics"])
        m_g, _, t_g = mean_t(g["gross"])
        turn = sum(g["turn"]) / len(g["turn"])
        net = [x - tu * round_trip for x, tu in zip(g["gross"], g["turn"])]
        m_n, _, t_n = mean_t(net)
        per.append({"n": len(g["ics"]), "ic": m_ic, "sd": sd_ic, "t": t_ic or 0.0, "p": t_pvalue(t_ic or 0.0, len(g["ics"]) - 1), "gross": m_g, "turn": turn, "net": m_n, "net_p": p_greater(t_n, len(g["ics"]) - 1),
                    "net_full": m_g - round_trip})
    med = lambda k: sorted(x[k] for x in per)[len(per) // 2]               # noqa: E731
    mid = sorted(per, key=lambda x: x["p"])[len(per) // 2]
    df = n - 1
    return {**row, "status": "EVALUATED", "dates": n, "grids": len(per), "mean_rank_ic": round(sum(x["ic"] for x in per) / len(per), 4), "ic_range": [round(min(x["ic"] for x in per), 4), round(max(x["ic"] for x in per), 4)],
            "ic_t": round(med("t"), 2), "p_raw": mid["p"], "p_worst_grid": max(x["p"] for x in per), "ic_sd": round(mid["sd"], 4),
            "top_quintile_gross_excess_pct": round(med("gross") * 100, 3), "one_way_turnover": round(med("turn"), 2), "top_quintile_net_excess_pct": round(med("net") * 100, 3),
            "net_p_greater": med("net_p"), "net_full_turnover_pct": round(med("net_full") * 100, 3), "round_trip_cost_pct": round(round_trip * 100, 3), "df": df}


def run_family(panel: Panel, signals: list[Signal], horizons: tuple[str, ...], first_t: int | None = None) -> dict:
    """Every (signal, horizon) is one hypothesis in ONE FIXED family (non-evaluable rows count as p = 1, so the correction does not depend on how much data happened to exist). Holm-Bonferroni is applied to the
    rank-IC p-values and, separately, to the one-sided net-excess p-values; nothing is dropped from the ledger."""
    rows = [evaluate(panel, s, h, first_t) for s in signals for h in horizons]
    m = len(rows)
    ics = holm([r["p_raw"] if r["status"] == "EVALUATED" else 1.0 for r in rows])
    nets = holm([r["net_p_greater"] if r["status"] == "EVALUATED" else 1.0 for r in rows])
    for r, p_ic, p_net in zip(rows, ics, nets):
        if r["status"] == "EVALUATED":
            r["p_holm"], r["p_net_holm"] = p_ic, p_net
            r["min_detectable_ic_50pct_power"] = round(t_crit(0.05 / m, r["df"]) * r["ic_sd"] / math.sqrt(r["dates"]), 3)         # an IC smaller than this could easily be missed
            r["decision"] = decide(r)
        else:
            r["decision"] = "NOT_EVALUABLE"
    return {"family_size": m, "evaluated": sum(1 for r in rows if r["status"] == "EVALUATED"), "rows": rows, "costs": COSTS, "offsets": OFFSETS,
            "note": "universe-relative top-quintile returns versus a cost-free equal-weight benchmark; net charges the measured turnover times a full round trip; survivors only; about one year of history"}


def decide(r: dict) -> str:
    """Predeclared rule (written before the final run was read, but NOT frozen by a hash or a commit: it is the author's choice):
    * Holm-adjusted rank-IC p < 0.05 with a NEGATIVE IC  -> REJECTED_WRONG_SIGN (the signal works backwards);
    * Holm-adjusted rank-IC p < 0.05 with a positive IC AND Holm-adjusted one-sided net-excess p < 0.05 -> PROMISING_UNVERIFIED (still only exploratory);
    * the same IC but net excess not shown > 0 -> REJECTED_BY_COSTS;
    * otherwise NOT_SUPPORTED_UNDERPOWERED: absence of evidence, NOT evidence of absence (see min_detectable_ic_50pct_power)."""
    if r["p_holm"] < 0.05:
        if r["mean_rank_ic"] < 0:
            return "REJECTED_WRONG_SIGN"
        return "PROMISING_UNVERIFIED" if r["p_net_holm"] < 0.05 else "REJECTED_BY_COSTS"
    return "NOT_SUPPORTED_UNDERPOWERED"
