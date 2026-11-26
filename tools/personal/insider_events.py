#!/usr/bin/env python3
"""Promoter open-market purchase EVENTS from the exchange's structured insider-trading disclosures (preregistration-long-v23-promoter-purchases.json).
Stages: inventory (counts only, no return is read) | power (simulation on PLACEBO outcomes of non-event stocks, no event outcome is read). Definitions are fixed here and in the registration BEFORE any event outcome is inspected.
  qualifying disclosure : acqMode 'Market Purchase', personCategory in (Promoters, Promoter Group), secType 'Equity Shares', annexure 7(2), quantity > 0 and value > 0;
  availability          : the exchange BROADCAST time (`date`, IST, to the minute); a stamp at or after 15:30 (or date-only) belongs to the NEXT session close (announce.assign_session, as for filings);
  duplicates/amendments : disclosures with the same (symbol, acquirer, transaction from-date, to-date, mode) form ONE group; only the EARLIEST broadcast of a group is used (time and size); later filings of the group are duplicates (same quantity and value) or amendments (different) and are never used;
  episodes              : the first qualifying group of an issuer starts an episode; any later group of the same issuer whose availability session is within 60 sessions of the episode's first availability session belongs to that episode and is NOT a new event; a group at least 60 sessions later starts a new episode;
  event stock-date      : the first weekly forecast origin o at or after the availability session s (origins = the replay's weekly origins); entry at the open of o+1; one stock-date per episode;
  size                  : S = purchase value / trailing 63-session MEDIAN daily traded value (raw close x volume) as of the close of the session BEFORE s (knowable at the broadcast), capped at 20; x = ln(1 + S).
Output of `inventory`: news/nse-pit/inventory.json."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import announce as AN                  # noqa: E402
from long_run import BASE                                # noqa: E402

DIR = BASE / "news" / "nse-pit"
EPISODE_SESSIONS = 60
SIZE_CAP = 20.0
TV_WINDOW = 63
PROMOTER = ("Promoters", "Promoter Group")


def _f(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def load_records(symbols: list[str] | None = None) -> list[dict]:
    out = []
    for fn in sorted(DIR.glob("*.json.gz")):
        sym = fn.name[:-8]
        if symbols is not None and sym not in symbols:
            continue
        for r in json.loads(gzip.decompress(fn.read_bytes())):
            try:
                b = dt.datetime.strptime(r["date"], "%d-%b-%Y %H:%M")
            except (KeyError, ValueError):
                try:
                    b = dt.datetime.strptime(r["date"], "%d-%b-%Y")
                except (KeyError, ValueError):
                    continue
            out.append({"symbol": r.get("symbol") or sym, "broadcast": b, "acq": (r.get("acqName") or "").strip(), "from": r.get("acqfromDt"), "to": r.get("acqtoDt"), "mode": r.get("acqMode"), "person": r.get("personCategory"), "sectype": r.get("secType"),
                        "qty": _f(r.get("secAcq")), "value": _f(r.get("secVal")), "anex": r.get("anex"), "did": r.get("did"), "pct_before": _f(r.get("befAcqSharesPer")), "pct_after": _f(r.get("afterAcqSharesPer"))})
    return out


def qualifies(r: dict) -> tuple[bool, str | None]:
    if r["mode"] != "Market Purchase":
        return False, "not_market_purchase"
    if r["person"] not in PROMOTER:
        return False, "not_promoter_or_promoter_group"
    if r["sectype"] != "Equity Shares":
        return False, "not_equity_shares"
    if r["anex"] != "7(2)":
        return False, "annexure_not_7_2"
    if not (r["qty"] > 0 and r["value"] > 0):
        return False, "zero_quantity_or_value"
    return True, None


def build_events(records: list[dict], dates: tuple[str, ...]) -> dict:
    """groups, duplicates, amendments, episodes. Returns {'events': [...], 'tally': {...}} (no returns are read)."""
    tally = {"records": len(records), "excluded": {}, "qualifying": 0, "groups": 0, "duplicate_filings": 0, "amendment_filings": 0, "episode_followers": 0, "no_session": 0}
    groups: dict[tuple, list[dict]] = {}
    for r in records:
        ok, why = qualifies(r)
        if not ok:
            tally["excluded"][why] = tally["excluded"].get(why, 0) + 1
            continue
        tally["qualifying"] += 1
        groups.setdefault((r["symbol"], r["acq"], r["from"], r["to"], r["mode"]), []).append(r)
    firsts = []
    for key, rs in groups.items():
        rs.sort(key=lambda x: (x["broadcast"], str(x["did"])))
        first = rs[0]
        for later in rs[1:]:
            if later["qty"] == first["qty"] and later["value"] == first["value"]:
                tally["duplicate_filings"] += 1
            else:
                tally["amendment_filings"] += 1
        s = AN.assign_session(first["broadcast"], dates)
        if s is None:
            tally["no_session"] += 1
            continue
        firsts.append({**first, "session": s})
    tally["groups"] = len(firsts)
    events = []
    by_sym: dict[str, list[dict]] = {}
    for g in sorted(firsts, key=lambda x: (x["session"], x["broadcast"])):
        by_sym.setdefault(g["symbol"], []).append(g)
    for sym, gs in by_sym.items():
        start = None
        for g in gs:
            if start is None or g["session"] - start >= EPISODE_SESSIONS:
                start = g["session"]
                events.append(g)
            else:
                tally["episode_followers"] += 1
    tally["episodes"] = len(events)
    return {"events": sorted(events, key=lambda x: (x["session"], x["symbol"])), "tally": tally}


def attach(events: list[dict], p, origins: list[int]) -> list[dict]:
    """origin index, entry session, size measure (denominator as of the close before the availability session)."""
    sym_idx = {(t[:-3] if t.endswith(".NS") else t): k for k, t in enumerate(p.tickers)}
    tv = p.raw_close * p.volume
    out = []
    for e in events:
        k = sym_idx.get(e["symbol"])
        if k is None:
            continue
        s = e["session"]
        o = next((i for i in origins if i >= s), None)
        if o is None or s < TV_WINDOW + 1:
            continue
        med = np.nanmedian(tv[k, s - TV_WINDOW: s])                              # sessions s-63 .. s-1: closed before the availability session
        if not np.isfinite(med) or med <= 0:
            continue
        S = min(e["value"] / med, SIZE_CAP)
        out.append({**e, "k": k, "ticker": p.tickers[k], "origin": o, "size_days_of_volume": float(S), "x": float(np.log1p(S)), "broadcast_iso": e["broadcast"].isoformat(timespec="minutes"), "pct_points_change": e["pct_after"] - e["pct_before"]})
    return out


PREREG = ROOT / "docs/forecasting/preregistration-long-v23-promoter-purchases.json"
WARMUP = 40
MARGIN_PP = 0.15
H = 20
BLOCK_WEEKS = 4


def lad(X: np.ndarray, y: np.ndarray, iters: int = 30) -> np.ndarray:
    """least absolute deviations by iteratively reweighted least squares (registered: 30 iterations, weights 1/max(|r|, 0.05)); X is n x k."""
    w = np.ones(len(y))
    beta = np.zeros(X.shape[1])
    for _ in range(iters):
        Xw = X * w[:, None]
        beta = np.linalg.solve(Xw.T @ X + 1e-9 * np.eye(X.shape[1]), Xw.T @ y)
        w = 1.0 / np.maximum(np.abs(y - X @ beta), 0.05)
    return beta


def run_study(origin: np.ndarray, x: np.ndarray, b0: np.ndarray, actual: np.ndarray) -> dict:
    """expanding fit on PRIOR MATURED events only (origin_j + H + 2 <= the current origin), warm-up of WARMUP matured events; returns arrays over the SCORED events (events are ordered by origin)."""
    order = np.argsort(origin, kind="stable")
    origin, x, b0, actual = origin[order], x[order], b0[order], actual[order]
    resid = actual - b0
    a1, c1, scored = np.full(len(x), np.nan), np.full(len(x), np.nan), np.zeros(len(x), bool)
    cache_for = None
    beta_a = beta_c = None
    for n in range(len(x)):
        prior = np.where(origin + H + 2 <= origin[n])[0]
        if len(prior) < WARMUP:
            continue
        if cache_for != (origin[n], len(prior)):
            ones = np.ones(len(prior))
            beta_a = lad(ones[:, None], resid[prior])
            beta_c = lad(np.column_stack([ones, x[prior]]), resid[prior])
            cache_for = (origin[n], len(prior))
        a1[n] = b0[n] + beta_a[0]
        c1[n] = b0[n] + beta_c[0] + beta_c[1] * x[n]
        scored[n] = True
    return {"order": order, "origin": origin, "x": x, "b0": b0, "actual": actual, "a1": a1, "c1": c1, "scored": scored}


def week_blocks(week_idx: np.ndarray) -> list[np.ndarray]:
    """index arrays of events whose calendar week lies in [w, w + BLOCK_WEEKS - 1], for every week w that has an event."""
    ws = sorted(set(week_idx.tolist()))
    return [np.where((week_idx >= w) & (week_idx < w + BLOCK_WEEKS))[0] for w in ws]


def boot_bounds(d: np.ndarray, blocks: list[np.ndarray], reps: int, rng: np.random.Generator) -> tuple[float, float]:
    """one-sided 95% lower and upper bounds of the mean of d by a moving-block bootstrap over calendar-week blocks."""
    nb = max(len(blocks) // BLOCK_WEEKS, 1)
    means = np.empty(reps)
    for r in range(reps):
        idx = np.concatenate([blocks[j] for j in rng.integers(0, len(blocks), nb)])
        means[r] = d[idx].mean()
    return float(np.percentile(means, 5)), float(np.percentile(means, 95))


def evaluate(st: dict, week_idx_sorted: np.ndarray, reps: int, rng: np.random.Generator) -> dict:
    sc = st["scored"]
    a, b0, a1, c1 = st["actual"][sc], st["b0"][sc], st["a1"][sc], st["c1"][sc]
    wk = week_idx_sorted[sc]
    d_b0 = np.abs(a - b0) - np.abs(a - c1)
    d_a1 = np.abs(a - a1) - np.abs(a - c1)
    blocks = week_blocks(wk)
    lb0, ub0 = boot_bounds(d_b0, blocks, reps, rng)
    lba, uba = boot_bounds(d_a1, blocks, reps, rng)
    weeks = sorted(set(wk.tolist()))
    share = float(np.mean([d_b0[wk == w].mean() > 0 for w in weeks])) if weeks else 0.0
    half = len(d_b0) // 2
    return {"n_scored": int(sc.sum()), "M_B0": float(d_b0.mean()), "M_B0_lower95": lb0, "M_B0_upper95": ub0, "M_A1": float(d_a1.mean()), "M_A1_lower95": lba, "M_A1_upper95": uba, "share_weeks_better": share,
            "halves_positive": bool(d_b0[:half].mean() > 0 and d_b0[half:].mean() > 0), "clusters": {"issuers": None, "weeks": len(weeks)}}


def decide(r: dict) -> str:
    sup = r["M_B0"] >= MARGIN_PP and r["M_B0_lower95"] > 0 and r["M_A1"] > 0 and r["M_A1_lower95"] > 0 and r["share_weeks_better"] > 0.55 and r["halves_positive"]
    if sup:
        return "SUPPORTED_FOR_EVENT_SUBSET"
    return "FUTILE" if r["M_B0_upper95"] < MARGIN_PP else "INCONCLUSIVE"


def event_frame(p, f30, evs: list[dict]):
    """baseline forecasts (replay v18b, ALL universe) and realised outcomes for the events; events without a forecast or outcome are counted, not guessed."""
    import replay_earnings as RE
    ylog = RE.exec_log(p)
    d = BASE / "replay-v18b" / "ALL"
    man = {json.loads(l)["body"]["origin_index"]: json.loads(l)["body"] for l in (d / "generation.ndjson").read_text().splitlines() if l.strip()}
    rows = []
    miss = {"no_forecast_at_origin": 0, "no_outcome": 0}
    cache: dict[int, dict] = {}
    for e in evs:
        o = e["origin"]
        if o not in man:
            miss["no_forecast_at_origin"] += 1
            continue
        if o not in cache:
            z = np.load(d / "gen" / man[o]["predictions_file"])
            cache[o] = {"rows": z["rows"], "pred": z["pred_R_BASE"], "idx": {int(k): n for n, k in enumerate(z["rows"])}}
        c = cache[o]
        n = c["idx"].get(e["k"])
        if n is None or not np.isfinite(c["pred"][n]):
            miss["no_forecast_at_origin"] += 1
            continue
        y = ylog[e["k"], o]
        if not np.isfinite(y):
            miss["no_outcome"] += 1
            continue
        rows.append({**e, "b0": (np.exp(c["pred"][n]) - 1) * 100.0, "actual": (np.exp(y) - 1) * 100.0})
    return rows, miss, ylog, man, cache


def power_stage(p, f30, rows, ylog, man, cache, reps: int = 300, boot: int = 1000, scan_reps: int = 100) -> dict:
    """placebo-outcome power simulation (registered): actual = the realised return of a random NON-event stock of the same origin and traded-value decile + a TRUE effect; no event outcome is read."""
    rng = np.random.default_rng(20261123)
    event_keys = {(r["k"], r["origin"]) for r in rows}
    ev_sessions: dict[int, list[int]] = {}
    for r in rows:
        ev_sessions.setdefault(r["k"], []).append(r["session"])
    tv = f30["tv"]
    origin = np.array([r["origin"] for r in rows])
    x = np.array([r["x"] for r in rows])
    b0 = np.array([r["b0"] for r in rows])
    order = np.argsort(origin, kind="stable")
    wk_all = np.array([dt.date.fromisoformat(p.dates[o]).isocalendar()[0] * 53 + dt.date.fromisoformat(p.dates[o]).isocalendar()[1] for o in origin])
    wk_idx = (wk_all - wk_all.min())
    wk_sorted = wk_idx[order]
    pool = []
    for r in rows:
        o, k = r["origin"], r["k"]
        c = cache[o]
        ok = np.array([int(j) for j in c["rows"] if np.isfinite(ylog[int(j), o]) and (int(j), o) not in event_keys and not any(abs(o - s) < 60 for s in ev_sessions.get(int(j), []))])
        t = tv[:, o]
        dec = np.digitize(t[ok], np.nanquantile(t[c["rows"]], np.linspace(0.1, 0.9, 9)))
        me = int(np.digitize(t[k], np.nanquantile(t[c["rows"]], np.linspace(0.1, 0.9, 9))))
        same = ok[dec == me]
        pool.append(same if len(same) >= 5 else ok)
    placebo_pct = lambda: np.array([(np.exp(ylog[rng.choice(pl), r["origin"]]) - 1) * 100.0 for pl, r in zip(pool, rows)])      # noqa: E731
    xs = (x - x.mean()) / x.std()

    def scenario(effect, reps=reps):
        out = {"supported": 0, "b0_rule": 0, "a1_rule": 0, "M_B0": [], "M_A1": []}
        for _ in range(reps):
            actual = placebo_pct() + effect
            st = run_study(origin, x, b0, actual)
            r = evaluate(st, wk_sorted, boot, rng)
            if r["n_scored"] < 30:
                continue
            out["supported"] += decide(r) == "SUPPORTED_FOR_EVENT_SUBSET"
            out["b0_rule"] += bool(r["M_B0"] >= MARGIN_PP and r["M_B0_lower95"] > 0)
            out["a1_rule"] += bool(r["M_A1"] > 0 and r["M_A1_lower95"] > 0)
            out["M_B0"].append(r["M_B0"])
            out["M_A1"].append(r["M_A1"])
        n = reps
        return {"power_full_rule": out["supported"] / n, "power_B0_condition": out["b0_rule"] / n, "power_A1_condition": out["a1_rule"] / n, "mean_M_B0": float(np.mean(out["M_B0"])), "sd_M_B0": float(np.std(out["M_B0"])), "mean_M_A1": float(np.mean(out["M_A1"])), "sd_M_A1": float(np.std(out["M_A1"]))}
    # effects are applied per event in the ORIGINAL order of `rows`
    res = {"S1_constant_2.0pp": scenario(np.full(len(rows), 2.0)), "S2_size_dependent": scenario(2.0 + 2.0 * xs), "S3_zero_effect": scenario(np.zeros(len(rows)))}
    mde = None
    scan = {}
    for dlt in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0):
        sc = scenario(np.full(len(rows), dlt), scan_reps) if dlt not in (2.0,) else res["S1_constant_2.0pp"]
        scan[str(dlt)] = sc["power_B0_condition"]
        if mde is None and sc["power_B0_condition"] >= 0.8:
            mde = dlt
    proceed = res["S1_constant_2.0pp"]["power_B0_condition"] >= 0.70 and res["S2_size_dependent"]["power_A1_condition"] >= 0.50 and res["S3_zero_effect"]["power_full_rule"] <= 0.10
    return {"scenarios": res, "power_by_constant_shift_for_the_primary_condition": scan, "minimum_detectable_constant_shift_pp_at_80pct_power": mde, "gate_pass": bool(proceed)}


def main() -> None:
    stage = sys.argv[1] if len(sys.argv) > 1 else "inventory"
    from shadow_run import load_store
    import replay_earnings as RE
    p = load_store(BASE / "history-max")                                         # the corrected panel through the loader's sidecar (denominators are traded values: unaffected)
    recs = load_records()
    man = [json.loads(l) for l in (DIR / "manifest.ndjson").read_text().splitlines() if l.strip()]
    built = build_events(recs, p.dates)
    probe = RE.LR.Study(p, RE.PF.compute(p), "dev", len(p.dates))
    origins = [i for i in probe.origins if p.dates[i] >= RE.EVAL_START and i + RE.H <= len(p.dates) - 1]
    evs = attach(built["events"], p, origins)
    inv = {"schema": "TR_INSIDER_INVENTORY_V1", "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "securities_requested": len(man), "securities_with_any_record": len({r["symbol"] for r in recs}), "tally": built["tally"]}
    by_sym: dict[str, int] = {}
    for e in evs:
        by_sym[e["symbol"]] = by_sym.get(e["symbol"], 0) + 1
    wk = lambda i: dt.date.fromisoformat(p.dates[i]).isocalendar()[:2]       # noqa: E731
    weeks = {wk(e["origin"]) for e in evs}
    per_week: dict = {}
    for e in evs:
        per_week[wk(e["origin"])] = per_week.get(wk(e["origin"]), 0) + 1
    counts = sorted(by_sym.values(), reverse=True)
    tot = max(sum(counts), 1)
    after_close = sum(1 for e in evs if e["broadcast"].time() >= dt.time(15, 30))
    inv.update({"events_with_origin_and_size": len(evs), "origins_in_evaluation": len(origins), "distinct_issuers": len(by_sym), "issuer_weeks_with_an_event": len({(e["symbol"], wk(e["origin"])) for e in evs}), "calendar_weeks_with_an_event": len(weeks),
                "events_per_calendar_week": {"mean": float(np.mean(list(per_week.values()))), "max": int(max(per_week.values())) if per_week else 0, "share_of_events_in_a_week_with_another_event": float(sum(v for v in per_week.values() if v > 1) / max(len(evs), 1))},
                "concentration": {"top1_share": counts[0] / tot if counts else None, "top5_share": sum(counts[:5]) / tot, "top10_share": sum(counts[:10]) / tot, "hhi": float(sum((c / tot) ** 2 for c in counts)), "max_events_one_issuer": counts[0] if counts else 0, "median_events_per_issuer": float(np.median(counts)) if counts else 0},
                "overlap": {"same_issuer_events_within_20_sessions": int(sum(1 for sym in by_sym for a, b in zip(sorted(x["session"] for x in evs if x["symbol"] == sym), sorted(x["session"] for x in evs if x["symbol"] == sym)[1:]) if b - a <= 20)), "note": "episodes of one issuer start at least 60 sessions apart, so same-issuer 20-session windows cannot overlap; cross-issuer overlap = events sharing an origin week (market-wide shocks are shared)"},
                "broadcast": {"after_15_30_share": after_close / max(len(evs), 1)}, "events_by_year": {y: sum(1 for e in evs if p.dates[e["origin"]][:4] == y) for y in sorted({p.dates[e["origin"]][:4] for e in evs})},
                "size_days_of_volume": {q: float(np.quantile([e["size_days_of_volume"] for e in evs], q)) for q in (0.1, 0.25, 0.5, 0.75, 0.9)} if evs else None,
                "pct_points_change_median": float(np.median([e["pct_points_change"] for e in evs])) if evs else None})
    if stage == "inventory":
        (DIR / "inventory.json").write_text(json.dumps(inv, indent=1, default=float))
        print(json.dumps(inv, indent=1, default=float))
        return
    prereg = json.loads(PREREG.read_text())
    inputs = RE.build_inputs()
    p2, f30 = inputs[0], inputs[1]
    rows, miss, ylog, man, cache = event_frame(p2, f30, evs)
    cover = {"events_with_origin_and_size": len(evs), "with_baseline_forecast_and_outcome": len(rows), "missing": miss}
    if stage == "power":
        res = power_stage(p2, f30, rows, ylog, man, cache)
        res.update({"schema": "TR_V23_POWER_V1", "prereg_sha256": prereg["sha256_of_body_without_hash"], "coverage": cover, "inventory_ref": "news/nse-pit/inventory.json", "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "reads_event_outcomes": False})
        (DIR / "power.json").write_text(json.dumps(res, indent=1, default=float))
        print(json.dumps(res, indent=1, default=float))
        return
    if stage == "study":
        pw = json.loads((DIR / "power.json").read_text())
        if not pw.get("gate_pass"):
            raise SystemExit("the registered power gate did not pass: the study stops before any fit to real event outcomes (UNDERPOWERED)")
        raise SystemExit("study stage is implemented after the gate passes")
    raise SystemExit("unknown stage")


if __name__ == "__main__":
    main()
