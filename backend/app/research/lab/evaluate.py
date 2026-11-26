"""P16 evaluation of one parameter set on one chronological segment.

``Evaluator.simulation`` runs the paper portfolio (strategy, equal-weight, price-momentum, seeded random controls, benchmark buy-and-hold) through the same execution engine;
``Evaluator.factor_research`` measures forward split-adjusted price returns of the signal's ordering with no portfolio at all. The two share only the point-in-time snapshot.
A segment is a closed index interval of the study's session list; the realized world handed to the engine contains no session beyond it.
"""
from __future__ import annotations

import math
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Any

from app.research.archive_contracts import digest_json, iso_instant
from app.research.lab import signals, stats, walkforward as wf
from app.research.lab.contracts import CostModel, ExecutionRule, LabError, MAX_REBALANCES, TRADING_DAYS
from app.research.lab.execution import Decision, Env, SessionInfo, first_feasible_index, simulate
from app.research.lab.pit import LabData, Snapshot, regime

D = Decimal
MOMENTUM_LOOKBACK = 127          # 126 returns
MIN_DECISION_COVERAGE = 0.8      # share of decisions that must form a real book (or, in factor research, a defined cross-section)
MIN_BREADTH_FRACTION = 0.5       # a book of fewer than this share of top_n names is thin, not covered
MAX_STALE_SHARE = 0.2


def f(x: Decimal) -> float:
    return float(x)


class Evaluator:
    def __init__(self, data: LabData, spec: dict, schedule: list[SessionInfo]):
        self.data, self.spec, self.sched = data, spec, schedule
        self.cost, self.rule = CostModel(**spec["cost_model"]), ExecutionRule(**spec["execution"])
        self.source, self.tree, _ = signals.validate(spec["signal"], params=set(spec["parameter_grid"]))
        self.elig = spec["eligibility"]
        self.notes: dict[str, set] = {"validity": set(), "gaps": set(), "inactive_coverage_declared": set()}

    # ------------------------------------------------------------------ parameters and clocks
    def resolve(self, pset: dict) -> dict:
        p = dict(pset)
        p.setdefault("every_n_sessions", self.spec["rebalance"]["every_n_sessions"])
        p.setdefault("holding_horizon_sessions", self.spec["rebalance"]["holding_horizon_sessions"])
        p["top_n"], p["every_n_sessions"], p["holding_horizon_sessions"] = int(p["top_n"]), int(p["every_n_sessions"]), int(p["holding_horizon_sessions"])
        if p["top_n"] < 1 or p["top_n"] > 200:
            raise LabError("PARAMETER_REJECTED", 422, "top_n must be between 1 and 200")
        if not 1 <= p["every_n_sessions"] <= 252 or not 1 <= p["holding_horizon_sessions"] <= 252:
            raise LabError("PARAMETER_REJECTED", 422, "rebalance step and holding horizon must be between 1 and 252 sessions")
        return p

    def purge(self, p: dict) -> int:
        return wf.purge_length(p["holding_horizon_sessions"], p["every_n_sessions"])

    def cutoff(self, d: int):
        t = self.sched[d].close_utc + timedelta(minutes=self.rule.signal_cutoff_minutes_after_close)
        if d + 1 < len(self.sched) and not t < self.sched[d + 1].open_utc:
            raise LabError("SIGNAL_CUTOFF_AFTER_NEXT_OPEN", 422, self.sched[d].date)
        return t

    def decisions(self, p: dict, seg: tuple[int, int]) -> list[int]:
        grid = wf.decision_grid(len(self.sched), p["every_n_sessions"])
        if len(grid) > MAX_REBALANCES:
            raise LabError("PARAMETER_REJECTED", 422, f"more than {MAX_REBALANCES} rebalances")
        out = wf.admissible(grid, seg, self.purge(p))
        if len(out) < wf.MIN_REBALANCES:
            raise LabError("TOO_FEW_REBALANCES_IN_SEGMENT", 422, f"{len(out)} admissible rebalances in sessions {seg[0]}..{seg[1]}")
        return out

    # ------------------------------------------------------------------ eligibility and signal
    def eligible_members(self, snap: Snapshot, t) -> list[dict]:
        out = []
        for m in snap.members:
            lid = m["listing_id"]
            if lid in self.elig["exclude_listing_ids"] or (self.elig["include_listing_ids"] is not None and lid not in self.elig["include_listing_ids"]):
                continue
            if self.elig["min_avg_traded_value"] is not None:
                v = self.data.avg_traded_value(m, t, self.elig["liquidity_lookback_sessions"])
                if v is None or v < self.elig["min_avg_traded_value"]:
                    continue
            out.append(m)
        return out

    def signal_rows(self, snap: Snapshot, t, p: dict) -> tuple[list[tuple[dict, float]], dict]:
        members = self.eligible_members(snap, t)
        params = {k: v for k, v in p.items()}
        values = signals.evaluate(self.tree, {m["listing_id"]: snap.leaves.get(m["listing_id"], {}) for m in members}, params)
        rows = [(m, values[m["listing_id"]]) for m in members if values.get(m["listing_id"]) is not None]
        rows.sort(key=lambda r: (-r[1], r[0]["listing_id"]))
        return rows, {"universe": len(snap.members), "eligible": len(members), "with_signal": len(rows), "missing_signal": len(members) - len(rows)}

    # ------------------------------------------------------------------ selectors
    @staticmethod
    def equal(rows: list[dict]) -> tuple:
        return tuple((m["listing_id"], D(1) / D(len(rows))) for m in rows) if rows else ()

    def targets(self, kind: str, rows, p: dict, snap: Snapshot, t, seed: int | None) -> tuple[tuple, list[dict]]:
        n = p["top_n"]
        if kind == "SIGNAL":
            chosen = [m for m, _ in rows[:n]]
        elif kind == "EQUAL_WEIGHT":
            chosen = [m for m, _ in rows]
        elif kind == "RANDOM":
            chosen = sorted((m for m, _ in rows), key=lambda m: sha256(f"{seed}|{snap.decision_session}|{m['listing_id']}".encode()).hexdigest())[:n]
        elif kind == "MOMENTUM":
            scored = []
            for m in self.eligible_members(snap, t):
                closes = self.data.closes_before(m, t, MOMENTUM_LOOKBACK)
                if closes is not None:
                    scored.append((m, closes[-1] / closes[0] - 1.0))
            scored.sort(key=lambda r: (-r[1], r[0]["listing_id"]))
            chosen = [m for m, _ in scored[:n]]
        else:
            raise LabError("UNKNOWN_SELECTOR", 500)
        return self.equal(chosen), chosen

    # ------------------------------------------------------------------ paper simulation
    def simulation(self, pset: dict, seg: tuple[int, int], kind: str = "SIGNAL", seed: int | None = None, label: str = "run", detail: bool = False) -> dict:
        p = self.resolve(pset)
        ds = self.decisions(p, seg)
        sess = self.sched[seg[0]: seg[1] + 1]
        decisions: list[Decision] = []
        traded: dict[str, dict] = {}
        counts = {"decisions": len(ds), "skipped": 0, "empty_target": 0, "covered": 0, "thin": 0}
        regimes: dict[str, str] = {}
        skip_reasons: list[dict] = []
        for d in ds:
            t = self.cutoff(d)
            snap = self.data.snapshot(t)
            if snap.state == "BLOCKED" or snap.decision_session != self.sched[d].date:
                reason = "SNAPSHOT_BLOCKED:" + ",".join(sorted({g["reason"] for g in snap.gaps})) if snap.state == "BLOCKED" else "CALENDAR_VERSION_DISAGREES"
                decisions.append(Decision(self.sched[d].date, t, (), skipped_reason=reason))
                counts["skipped"] += 1
                skip_reasons.append({"decision_session": self.sched[d].date, "reason": reason})
                continue
            self.notes["validity"].add(snap.validity)
            self.notes["gaps"].update(f"{g['kind']}:{g['reason']}" for g in snap.gaps)
            if snap.survivorship is not None:
                self.notes["inactive_coverage_declared"].add(bool(snap.survivorship.get("inactive_coverage_declared")))
            rows, cov = self.signal_rows(snap, t, p)
            tg, chosen = self.targets(kind, rows, p, snap, t, seed)
            if not chosen:
                counts["empty_target"] += 1
            elif len(chosen) < math.ceil(MIN_BREADTH_FRACTION * p["top_n"]) and kind != "EQUAL_WEIGHT":
                counts["thin"] += 1
            else:
                counts["covered"] += 1
            for m in chosen:
                traded[m["listing_id"]] = m
            decisions.append(Decision(snap.decision_session, t, tg))
            regimes[self.sched[d].date] = regime(self.data, t)
        env = self.data.realized_env(list(traded.values()), sess)
        env.bars = {k: v for k, v in env.bars.items() if k in traded}
        result = simulate(env, decisions, self.cost, self.rule, f"{label}|{kind}")
        return self.summarise(result, env, sess, decisions, p, seg, counts, regimes, skip_reasons, kind, detail)

    def summarise(self, result, env: Env, sess: list[SessionInfo], decisions: list[Decision], p: dict, seg, counts, regimes, skip_reasons, kind, detail) -> dict:
        pf = result["portfolio"]
        init = f(pf.initial)
        curve = result["curve"]
        by_date = {c["session"]: c for c in curve}
        dates = [x.date for x in sess]
        eq = [f(by_date[d]["equity"]) if d in by_date else init for d in dates]       # the book is flat cash until the first decision
        # benchmark buy-and-hold on the same clock: invested at the same entry convention, never filled where a bar is missing
        entry_idx = first_feasible_index(env, decisions[0].signal_known_at)
        bench: list[float | None] = []
        bstate = "AVAILABLE"
        if entry_idx is None:
            bench, bstate = [None] * len(dates), "NO_FEASIBLE_ENTRY_SESSION"
        else:
            eb = env.benchmark.get(dates[entry_idx])
            level = None if eb is None else (eb.open if self.rule.convention == "NEXT_OPEN_TO_NEXT_OPEN" else eb.close)
            if level is None:
                bench, bstate = [None] * len(dates), "BENCHMARK_ENTRY_BAR_MISSING"
            else:
                for i, d in enumerate(dates):
                    if i < entry_idx:
                        bench.append(init)
                    else:
                        row = env.benchmark.get(d)
                        bench.append(None if row is None else f(D(str(init)) * row.close / level))
        returns = stats.returns_from_equity(eq)
        m = self.metrics(eq, returns, bench, dates, p, result, pf, decisions, regimes, by_date, counts)
        out: dict[str, Any] = {"kind": kind, "params": p, "segment": {"start": dates[0], "end": dates[-1], "sessions": len(dates), "index": list(seg)}, "metrics": m, "decision_counts": counts,
                               "data_validity": self.data_validity(), "skipped_decisions": skip_reasons[:50], "unfilled_decisions": result["unfilled_decisions"][:50], "benchmark_state": bstate, "reconciliation": result["reconciliation"],
                               "returns": returns, "dates": dates[1:], "bench": bench}
        if detail:
            out["curve"] = [{"session": d, "equity": s_, "benchmark": b} for d, s_, b in zip(dates, [format(by_date[d]["equity"], "f") if d in by_date else format(D(str(init)), "f") for d in dates], bench)]
            out["drawdown"] = self.drawdown_series(eq)
            out["ledger"] = {"orders": pf.orders[:5000], "fills": pf.fills[:5000], "events": pf.events[:2000], "truncated": len(pf.orders) > 5000 or len(pf.fills) > 5000}
        return out

    def data_validity(self) -> dict:
        """Carried from the P15 snapshots into every result: the worst replay validity seen, the non-blocking gaps, and whether inactive/delisted coverage was declared."""
        order = ["VALID_PIT_REPLAY", "SYNTHETIC_FIXTURE_ONLY", "PARTIAL", "UNREPRODUCIBLE"]
        seen = [v for v in self.notes["validity"] if v]
        worst = max(seen, key=lambda v: order.index(v) if v in order else len(order)) if seen else None
        declared = self.notes["inactive_coverage_declared"]
        return {"worst_replay_validity": worst, "gaps": sorted(self.notes["gaps"])[:20], "inactive_listings_coverage_declared": (all(declared) if declared else None),
                "survivorship_bias_free": False}

    @staticmethod
    def drawdown_series(eq: list[float]) -> list[float]:
        peak, out = eq[0], []
        for v in eq:
            peak = max(peak, v)
            out.append(v / peak - 1.0)
        return out

    def metrics(self, eq, returns, bench, dates, p, result, pf, decisions, regimes, by_date, counts) -> dict:
        rf = self.rule.risk_free_annual
        n = len(returns)
        m: dict[str, Any] = {"total_return": stats.total_return(eq), "annualised_return": stats.annualised_return(eq), "volatility": stats.volatility(returns), "sharpe": stats.sharpe(returns, rf),
                             "max_drawdown": stats.max_drawdown(eq)}
        common = [i for i, b in enumerate(bench) if b is not None]
        if len(common) >= 2 and common[-1] > common[0] and eq[common[0]] > 0:
            a, b = common[0], common[-1]
            sr, br = eq[b] / eq[a] - 1.0, bench[b] / bench[a] - 1.0
            m["benchmark_total_return"] = stats.metric(br)
            m["excess_total_return"] = {**stats.metric(sr - br), "window": [dates[a], dates[b]], "coverage": len(common) / len(bench)}
            pairs = [(returns[i - 1], bench[i] / bench[i - 1] - 1.0) for i in range(1, len(bench)) if bench[i] is not None and bench[i - 1] is not None]
            active = [x - y for x, y in pairs]
            sd = stats.sample_std(active) if len(active) >= 2 else None
            m["information_ratio"] = stats.metric(None if sd is None or sd <= stats.ZERO_VOL else stats.mean(active) / sd * math.sqrt(TRADING_DAYS), "ZERO_TRACKING_ERROR" if sd is not None else "FEWER_THAN_TWO_PAIRS")
            m["tracking_error"] = stats.metric(None if sd is None else sd * math.sqrt(TRADING_DAYS), "FEWER_THAN_TWO_PAIRS")
            vb = stats.sample_std([y for _, y in pairs]) if len(pairs) >= 2 else None
            beta = None if vb is None or vb <= stats.ZERO_VOL else (stats.pearson([x for x, _ in pairs], [y for _, y in pairs]) or 0.0) * stats.sample_std([x for x, _ in pairs]) / vb
            m["beta"] = stats.metric(beta, "BENCHMARK_VARIANCE_ZERO_OR_SAMPLE_SHORT")
        else:
            for k in ("benchmark_total_return", "excess_total_return", "information_ratio", "tracking_error", "beta"):
                m[k] = stats.metric(None, "BENCHMARK_UNAVAILABLE_FOR_THE_WINDOW", "UNDEFINED")
        # hit rate over complete rebalance periods (between consecutive decision-session closes)
        dec_dates = [d.decision_session for d in decisions]
        idx = {d: i for i, d in enumerate(dates)}
        hits = total = 0
        for a, b in zip(dec_dates, dec_dates[1:]):
            if a not in idx or b not in idx or eq[idx[a]] <= 0:
                continue
            r = eq[idx[b]] / eq[idx[a]] - 1.0
            if self.spec["hit_target"] == "POSITIVE_RETURN":
                total += 1
                hits += r > 0
            elif bench[idx[a]] is not None and bench[idx[b]] is not None:
                total += 1
                hits += r > bench[idx[b]] / bench[idx[a]] - 1.0
        m["hit_rate"] = {**stats.metric(hits / total if total else None, "NO_COMPLETE_REBALANCE_PERIOD", "INSUFFICIENT_SAMPLE"), "target": self.spec["hit_target"], "n": total}
        # turnover, costs, exposure, concentration, capacity
        rb = result["rebalances"]
        one_way = [f((r["buys"] + r["sells"]) / 2 / r["e_ref"]) for r in rb if r["e_ref"] > 0]
        years = max(n, 1) / TRADING_DAYS
        m["turnover"] = {**stats.metric(stats.mean(one_way) if one_way else None, "NO_EXECUTED_REBALANCE", "INSUFFICIENT_SAMPLE"), "annualised_one_way": (sum(one_way) / years) if one_way else None, "rebalances": len(one_way),
                         "traded_value": format(pf.bought_value + pf.sold_value, "f")}
        avg_eq = stats.mean(eq)
        m["costs"] = {"charges": format(pf.charges_paid, "f"), "taxes": format(pf.tax_paid, "f"), "drag_bps_of_average_equity": (f(pf.charges_paid + pf.tax_paid) / avg_eq * 1e4) if avg_eq > 0 else None,
                      "schedule_label": self.cost.schedule_label, "schedule_status": self.cost.status}
        active_days = [c for c in result["curve"] if c["equity"] > 0]
        m["exposure"] = {**stats.metric(stats.mean([f(c["invested"] / c["equity"]) for c in active_days]) if active_days else None, "NO_CURVE", "INSUFFICIENT_SAMPLE"), "definition": "mean invested value / equity at session closes"}
        hhis = [sum(f(w) ** 2 for w in c["weights"].values()) for c in active_days if c["weights"]]
        maxw = [max(f(w) for w in c["weights"].values()) for c in active_days if c["weights"]]
        m["concentration"] = {**stats.metric(stats.mean(hhis) if hhis else None, "NEVER_INVESTED", "INSUFFICIENT_SAMPLE"), "max_weight": max(maxw) if maxw else None, "effective_names": (1 / stats.mean(hhis)) if hhis else None,
                              "definition": "mean Herfindahl index of position weights"}
        parts = result["participations"]
        mx = max(parts) if parts else None
        m["capacity"] = {"max_participation_observed": None if mx is None else f(mx), "participation_cap": self.rule.max_participation, "fills_clipped_by_liquidity": result["fills_clipped_by_liquidity"],
                         "scale_before_cap_binds_at_largest_fill": None if not mx else self.rule.max_participation / f(mx),
                         "note": "Rough: proportional scaling of capital, same universe and prices, ignores price impact beyond the configured linear term."}
        fills = [x for x in pf.fills if x.get("kind") == "MARKET_FILL"]
        m["samples"] = {"sessions": len(eq), "return_observations": n, "rebalances_executed": len(rb), "orders": len(pf.orders), "fills": len(fills), "rejected_orders": sum(1 for o in pf.orders if o["status"] == "REJECTED"),
                        "partial_fills": sum(1 for o in pf.orders if o["status"] == "PARTIALLY_FILLED"), "stale_marks": result["stale_marks"], "delisting_exits": sum(1 for x in pf.fills if x.get("kind") == "DELISTING_EXIT"),
                        "benchmark_coverage": (len(common) / len(bench)) if bench else 0.0}
        # regime sensitivity (descriptive): rebalance-period returns grouped by the benchmark regime KNOWN at the decision
        groups: dict[str, list[float]] = {}
        for a, b in zip(dec_dates, dec_dates[1:]):
            if a in idx and b in idx and a in regimes and eq[idx[a]] > 0:
                groups.setdefault(regimes[a], []).append(eq[idx[b]] / eq[idx[a]] - 1.0)
        m["regime_sensitivity"] = {"definition": "benchmark close above/below its 100-session mean, known at the decision", "groups": {k: {"periods": len(v), "mean_period_return": stats.mean(v)} for k, v in sorted(groups.items())},
                                   "note": "Descriptive only; a handful of periods per regime supports no inference."}
        m["sector_sensitivity"] = {"state": "UNAVAILABLE", "reason": "NO_POINT_IN_TIME_SECTOR_CLASSIFICATION_IN_ARCHIVE"}
        # A book that never held a position, or that formed a real book in too few decisions, has no performance: it is not "0.0", and it is never a candidate.
        sessions_n = max(len(eq), 1)
        coverage = counts["covered"] / max(counts["decisions"], 1)
        stale_share = result["stale_marks"] / sessions_n
        reason = ("NEVER_INVESTED" if not fills else "INSUFFICIENT_DECISION_COVERAGE" if coverage < MIN_DECISION_COVERAGE else "TOO_MANY_STALE_MARKS" if stale_share > MAX_STALE_SHARE else None)
        m["coverage_gate"] = {"state": "FAILED" if reason else "PASSED", "reason": reason, "decisions": counts["decisions"], "covered_decisions": counts["covered"], "empty_target_decisions": counts["empty_target"],
                              "thin_decisions": counts["thin"], "skipped_decisions": counts["skipped"], "coverage": coverage, "minimum": MIN_DECISION_COVERAGE, "market_fills": len(fills), "stale_share": stale_share}
        if reason:
            for k in ("total_return", "annualised_return", "volatility", "sharpe", "excess_total_return", "information_ratio", "tracking_error", "beta", "benchmark_total_return"):
                m[k] = stats.metric(None, reason, "UNDEFINED")
            m["max_drawdown"] = {"state": "UNDEFINED", "depth": None, "reason": reason}
            m["hit_rate"] = {**stats.metric(None, reason, "UNDEFINED"), "target": self.spec["hit_target"], "n": m["hit_rate"]["n"]}
        return m

    def primary(self, summary: dict) -> float | None:
        name = self.spec["primary_metric"]
        m = summary["metrics"]
        key = {"SHARPE": "sharpe", "TOTAL_RETURN": "total_return", "EXCESS_TOTAL_RETURN": "excess_total_return", "MEAN_IC": "mean_ic"}[name]
        v = m.get(key)
        return v["value"] if v and v.get("state") == "AVAILABLE" else None

    # ------------------------------------------------------------------ factor forward-outcome research
    def factor_research(self, pset: dict, seg: tuple[int, int], detail: bool = False, control_seeds: list[int] | None = None) -> dict:
        p = self.resolve(pset)
        ds = self.decisions(p, seg)
        H = p["holding_horizon_sessions"]
        sess = self.sched[seg[0]: seg[1] + 1]
        index = {x.date: i for i, x in enumerate(sess)}
        periods, members_all, blocked = [], {}, []
        snaps = []
        for d in ds:
            t = self.cutoff(d)
            snap = self.data.snapshot(t)
            if snap.state == "BLOCKED" or snap.decision_session != self.sched[d].date:
                blocked.append({"decision_session": self.sched[d].date, "reason": "SNAPSHOT_BLOCKED"})
                continue
            rows, cov = self.signal_rows(snap, t, p)
            snaps.append((d, t, snap, rows, cov))
            for m, _ in rows:
                members_all[m["listing_id"]] = m
        env_full = self.data.realized_env(list(members_all.values()), sess)
        adj_cache: dict[tuple, dict] = {}
        recovery = self.rule.delisting_recovery_fraction
        conv = self.rule.convention
        pick = (lambda b: b.open) if conv == "NEXT_OPEN_TO_NEXT_OPEN" else (lambda b: b.close)
        ics, ic_dates = [], []
        controls: dict[int, list[float]] = {c: [] for c in (control_seeds or [])}
        regimes: dict[str, list[float]] = {}
        for d, t, snap, rows, cov in snaps:
            local = first_feasible_index(env_full, t)
            if local is None or local + H >= len(sess):
                blocked.append({"decision_session": self.sched[d].date, "reason": "NO_FEASIBLE_ENTRY_OR_EXIT_SESSION"})
                continue
            entry, exit_ = sess[local], sess[local + H]
            window = sess[local: local + H + 1]
            self.notes["validity"].add(snap.validity)
            self.notes["gaps"].update(f"{g['kind']}:{g['reason']}" for g in snap.gaps)
            if snap.survivorship is not None:
                self.notes["inactive_coverage_declared"].add(bool(snap.survivorship.get("inactive_coverage_declared")))
            got, sig, reasons = [], [], {}
            def adjusted(m):
                """Adjusted bars of THIS label window only: an action effective after the exit date can neither change nor remove an earlier observation."""
                key = (m["listing_id"], window[0].date, window[-1].date)
                if key not in adj_cache:
                    adj_cache[key] = self.data.realized_bars(m, window, adjust=True)
                    adj_cache[key + ("state",)] = self.data.realized_state(m["listing_id"], window, True)
                return adj_cache[key], adj_cache[key + ("state",)]
            for m, v in rows:
                lid = m["listing_id"]
                bars_w, state_w = adjusted(m)
                if state_w.get("state") in ("ADJUSTMENT_REFUSED", "INVALID_STORED_BAR", "NO_INSTRUMENT_MAPPING"):
                    reasons[lid] = state_w["state"] if state_w.get("reason") is None else "ADJUSTMENT_REFUSED"
                    continue
                eb, xb = bars_w.get(entry.date), bars_w.get(exit_.date)
                gone = env_full.delist_on.get(lid)
                if gone is not None and gone <= entry.date:
                    reasons[lid] = "DELISTED_AT_ENTRY"
                    continue
                if gone is not None and gone <= exit_.date:
                    xb = None  # contradictory post-delisting bars never override the declared exit
                if eb is None:
                    reasons[lid] = "NO_ENTRY_BAR"
                    continue
                if xb is None:
                    gone = env_full.delist_on.get(lid)
                    if gone is not None and gone <= exit_.date:
                        prior = [k for k in sorted(bars_w) if entry.date <= k < gone]
                        if prior:
                            got.append((lid, v, f(bars_w[prior[-1]].close * D(str(recovery)) / pick(eb) - 1)))
                            reasons[lid] = "DELISTED_RECOVERY_ASSUMPTION"
                            sig.append(v)
                            continue
                    reasons[lid] = "NO_EXIT_BAR"
                    continue
                got.append((lid, v, f(pick(xb) / pick(eb) - 1)))
                sig.append(v)
            ic = stats.spearman([g[1] for g in got], [g[2] for g in got]) if got else stats.metric(None, "NO_OUTCOMES", "INSUFFICIENT_SAMPLE")
            top = [g for g in got if g[0] in {m['listing_id'] for m, _ in rows[: p['top_n']]}]
            ben_e, ben_x = env_full.benchmark.get(entry.date), env_full.benchmark.get(exit_.date)
            bret = None if ben_e is None or ben_x is None else f(pick(ben_x) / pick(ben_e) - 1)
            ret_all = [g[2] for g in got]
            median = sorted(ret_all)[len(ret_all) // 2] if ret_all else None
            if self.spec["hit_target"] == "POSITIVE_RETURN":
                hits = [g[2] > 0 for g in top]
            else:
                hits = [g[2] > bret for g in top] if bret is not None else []
            reg = regime(self.data, t)
            period = {"decision_session": self.sched[d].date, "entry_session": entry.date, "exit_session": exit_.date, "signal_known_at": iso_instant(t), "n_eligible": cov["eligible"], "n_signals": cov["with_signal"],
                      "n_outcomes": len(got), "missing_outcomes": len(rows) - len(got), "ic": ic, "spread": stats.bucket_spread([g[1] for g in got], ret_all) if got else stats.metric(None, "NO_OUTCOMES", "INSUFFICIENT_SAMPLE"),
                      "top_n_mean_return": stats.mean([g[2] for g in top]) if top else None, "universe_mean_return": stats.mean(ret_all) if ret_all else None, "benchmark_return": bret, "regime": reg,
                      "hits": sum(hits), "hit_n": len(hits), "reasons": dict(sorted(reasons.items())) if detail else {k: v for k, v in list(sorted(reasons.items()))[:5]}}
            periods.append(period)
            if ic["state"] == "AVAILABLE":
                ics.append(ic["value"])
                ic_dates.append(self.sched[d].date)
                regimes.setdefault(reg, []).append(ic["value"])
            for c in controls:                                               # negative control: the same outcomes ordered by a seeded pseudo-random score instead of the signal
                rnd = [int(sha256(f"{c}|{self.sched[d].date}|{g[0]}".encode()).hexdigest()[:12], 16) / 16 ** 12 for g in got]
                cic = stats.spearman(rnd, [g[2] for g in got]) if got else None
                if cic and cic["state"] == "AVAILABLE":
                    controls[c].append(cic["value"])
        overlap = wf.overlap_factor(H, p["every_n_sessions"])
        block = max(2 * overlap, math.ceil(max(len(ics), 1) ** (1 / 3)))             # 2x the overlap; still approximate (measured size ~10% at nominal 5% for MA(3) labels) - decisions use the thinned p-values
        u = self.spec["uncertainty"]
        coverage_ic = len(ics) / max(len(ds), 1)
        outcome_cov = sum(x["n_outcomes"] for x in periods) / max(1, sum(x["n_signals"] for x in periods))
        gate = ("NEVER_DEFINED" if not ics else "INSUFFICIENT_DECISION_COVERAGE" if coverage_ic < MIN_DECISION_COVERAGE else "INSUFFICIENT_OUTCOME_COVERAGE" if outcome_cov < 0.5 else None)
        mean_ic = stats.metric(stats.mean(ics) if len(ics) >= 3 and gate is None else None, gate or "FEWER_THAN_3_DEFINED_CROSS_SECTIONS", "UNDEFINED" if gate else "INSUFFICIENT_SAMPLE")
        hits_t, hit_n = sum(x["hits"] for x in periods), sum(x["hit_n"] for x in periods)
        metrics = {"mean_ic": mean_ic, "coverage_gate": {"state": "FAILED" if gate else "PASSED", "reason": gate, "decisions": len(ds), "defined_cross_sections": len(ics), "coverage": coverage_ic, "minimum": MIN_DECISION_COVERAGE,
                                                       "outcome_coverage": outcome_cov, "minimum_outcome_coverage": 0.5}, "ic_count": len(ics), "overlap_factor": overlap, "independent_label_count": len(ics) // overlap,
                   "hit_rate": {**stats.metric(hits_t / hit_n if hit_n else None, "NO_TOP_N_OUTCOMES", "INSUFFICIENT_SAMPLE"), "target": self.spec["hit_target"], "n": hit_n},
                   "regime_sensitivity": {"definition": "benchmark close above/below its 100-session mean, known at the decision", "groups": {k: {"periods": len(v), "mean_ic": stats.mean(v)} for k, v in sorted(regimes.items())}},
                   "sector_sensitivity": {"state": "UNAVAILABLE", "reason": "NO_POINT_IN_TIME_SECTOR_CLASSIFICATION_IN_ARCHIVE"},
                   "samples": {"decisions": len(ds), "decisions_blocked": len(blocked), "cross_sections_with_ic": len(ics), "outcomes": sum(x["n_outcomes"] for x in periods), "missing_outcomes": sum(x["missing_outcomes"] for x in periods),
                               "coverage": outcome_cov},
                   "return_label": "SPLIT_ADJUSTED_PRICE_RETURN_NO_DIVIDENDS_NO_COSTS"}
        metrics["data_validity"] = self.data_validity()
        if mean_ic["state"] == "AVAILABLE":
            metrics["mean_ic_interval"] = stats.gap_batch_inference({i // p["every_n_sessions"]: ic for d, ic in zip(ic_dates, ics) for i, session in enumerate(self.sched) if session.date == d}, overlap=overlap, level=u["level"], domain=u.get("domain", "UNVERIFIED") if self.data.view.refs and all(r["rights_mode"] == "SYNTHETIC_ONLY" for rows in self.data.view.refs.values() for r in rows) else "UNVERIFIED")
            metrics["mean_ic_hac"] = stats.hac_mean(ics, overlap - 1)
            metrics["naive_t_statistic_not_valid_under_overlap"] = (mean_ic["value"] / (stats.sample_std(ics) / math.sqrt(len(ics)))) if len(ics) > 1 and stats.sample_std(ics) > 0 else None
        out = {"kind": "FACTOR_RESEARCH", "params": p, "segment": {"start": sess[0].date, "end": sess[-1].date, "sessions": len(sess), "index": list(seg)}, "metrics": metrics, "decision_counts": {"decisions": len(ds), "blocked": len(blocked)},
               "blocked_decisions": blocked[:50], "ic_series": ics, "ic_dates": ic_dates,
               "control_mean_ics": {str(c): (stats.mean(v) if len(v) >= 3 else None) for c, v in controls.items()}}
        if detail:
            out["periods"] = periods
        return out
