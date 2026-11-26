"""P18 factor and regime diagnostics (work package B). Deterministic and versioned; every block states its observation window, information cutoff, population and validity.

Diagnostics DESCRIBE inputs. They recommend (e.g. de-duplication) but never change a candidate, never fill a missing factor and never use PCA/clustering. Association-with-outcome blocks run only
when ``labels_allowed`` (the caller restricts the segment to a window whose labels end inside the research pool). A regime label at date d uses only volatility and thresholds known at d.
"""
from __future__ import annotations

import math

from app.research.candidates import evaluation as E, models as M, numeric as N
from app.research.candidates.contracts import DIAGNOSTICS_VERSION, REGIME_VERSION, CandidateSpec
from app.research.lab import stats

ROLLING = 10
SECTOR_GAP = 0.2
SECTOR_MIN_ROWS = 30


def _block(fn):
    try:
        return fn()
    except Exception as exc:                                               # a failing block is reported, never silently omitted or filled
        return {"state": "UNAVAILABLE", "reason": getattr(exc, "code", type(exc).__name__)}


def _spearman(a, b):
    r = stats.spearman(a, b)
    return r["value"] if r.get("state") == "AVAILABLE" else None


def compute(panel, spec: CandidateSpec, seg: tuple[int, int], *, labels_allowed: bool = True) -> dict:
    names = list(spec.features.names)
    dates = panel.decisions(tuple(seg))
    c, f = spec.cohort, spec.features
    built, reasons, sizes, ok_dates = {}, {}, {}, []
    for d in dates:
        di = panel.date(d)
        if di.state != "OK":
            continue
        rows, why, size = M.build_date_features(di.listings, di.sectors, di.raw, names, clip_c=f.clip_c, min_cohort=c.min_cohort_size, sector_policy=c.sector_policy, date_index=d)
        built[d], reasons[d], sizes[d] = rows, why, size
        ok_dates.append(d)
    cutoff_last = panel.date(ok_dates[-1]).cutoff if ok_dates else None
    out = {"version": DIAGNOSTICS_VERSION, "regime_version": REGIME_VERSION, "method": "deterministic_sector_relative_robust_z", "observation_window": [panel.sessions[seg[0]].date, panel.sessions[seg[1]].date],
           "available_at_cutoff": cutoff_last, "population": {"decision_dates": len(dates), "usable_dates": len(ok_dates), "blocked_dates": len(dates) - len(ok_dates), "mean_eligible": N.mean([len(panel.date(d).listings) for d in ok_dates]) if ok_dates else None},
           "labels_used": bool(labels_allowed)}
    if not ok_dates:
        out.update(validity={"state": "UNAVAILABLE", "reasons": ["NO_USABLE_DECISION_DATE"]})
        return out
    out["factor_correlation"] = _block(lambda: _correlation(built, ok_dates, names))
    out["rank_overlap"] = _block(lambda: _overlap(built, ok_dates, names, 0.2))
    out["rank_stability"] = _block(lambda: _stability(built, ok_dates, names))
    out["redundancy"] = _block(lambda: _redundancy(out["factor_correlation"], names, f.max_pairwise_abs_corr))
    out["missingness"] = _block(lambda: _missingness(panel, ok_dates, names))
    out["cohorts"] = _block(lambda: _cohorts(panel, reasons, sizes, ok_dates, c.min_cohort_size))
    out["ties"] = _block(lambda: _ties(panel, ok_dates, names))
    out["cohort_drift"] = _block(lambda: _drift(panel, built, ok_dates, names))
    lbs = sorted({lb for x in spec.candidates for lb in x.vol_lookbacks}) or [20]
    out["volatility_regimes"] = _block(lambda: _regimes(panel, built, ok_dates, names, lbs, labels_allowed, spec))
    out["outlier_sensitivity"] = _block(lambda: _outliers(panel, spec, ok_dates, labels_allowed))
    out["weight_sensitivity"] = _block(lambda: _weights(built, panel, ok_dates, names, spec, labels_allowed))
    out["window_sensitivity"] = _block(lambda: _windows(panel, spec, seg, labels_allowed))
    out["corporate_action_sensitivity"] = _block(lambda: _actions(panel, ok_dates, labels_allowed))
    out["data_quality"] = _block(lambda: _quality(panel, dates))
    bad = [k for k, v in out.items() if isinstance(v, dict) and v.get("state") == "UNAVAILABLE"]
    out["validity"] = {"state": "VALID" if not bad else "PARTIAL", "reasons": [f"{k}:{out[k].get('reason')}" for k in bad]}
    return out


def _correlation(built, dates, names):
    pairs = [(a, b) for i, a in enumerate(names) for b in names[i + 1:]]
    pooled, per_date = {}, {}
    for a, b in pairs:
        xs, ys, by = [], [], []
        for d in dates:
            pr = [(r.z[a], r.z[b]) for r in built[d] if r.z.get(a) is not None and r.z.get(b) is not None]
            xs += [p[0] for p in pr]
            ys += [p[1] for p in pr]
            if len(pr) >= E.MIN_IC_N:
                v = _spearman([p[0] for p in pr], [p[1] for p in pr])
                if v is not None:
                    by.append(v)
        key = f"{a}|{b}"
        pooled[key] = _spearman(xs, ys) if len(xs) >= 10 else None
        per_date[key] = {"mean": N.mean(by) if by else None, "n_dates": len(by), "rolling": [N.mean(by[i:i + ROLLING]) for i in range(0, max(0, len(by) - ROLLING + 1), ROLLING)] if len(by) >= ROLLING else []}
    return {"state": "AVAILABLE", "pooled_spearman": pooled, "by_date": per_date, "rolling_window_dates": ROLLING}


def _top(scores, frac):
    k = max(1, int(len(scores) * frac))
    return set(i for i, _ in sorted(scores.items(), key=lambda t: (-t[1], t[0]))[:k])


def _overlap(built, dates, names, frac):
    res = {}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            ov = []
            for d in dates:
                ids = [r.listing_id for r in built[d] if r.z.get(a) is not None and r.z.get(b) is not None]
                if len(ids) >= 10:
                    za = {r.listing_id: r.z[a] for r in built[d] if r.listing_id in ids}
                    zb = {r.listing_id: r.z[b] for r in built[d] if r.listing_id in ids}
                    ta, tb = _top(za, frac), _top(zb, frac)
                    ov.append(len(ta & tb) / len(ta))
            res[f"{a}|{b}"] = {"mean_top_fraction_overlap": N.mean(ov) if ov else None, "n_dates": len(ov)}
    return {"state": "AVAILABLE", "top_fraction": frac, "pairs": res}


def _stability(built, dates, names):
    res = {}
    for f in names:
        v = []
        for p, q in zip(dates, dates[1:]):
            prev = {r.listing_id: r.z[f] for r in built[p] if r.z.get(f) is not None}
            cur = {r.listing_id: r.z[f] for r in built[q] if r.z.get(f) is not None}
            ids = sorted(set(prev) & set(cur))
            if len(ids) >= E.MIN_IC_N:
                s = _spearman([prev[i] for i in ids], [cur[i] for i in ids])
                if s is not None:
                    v.append(s)
        res[f] = {"mean_consecutive_rank_correlation": N.mean(v) if v else None, "n_pairs": len(v)}
    return {"state": "AVAILABLE", "factors": res}


def _redundancy(corr, names, limit):
    if corr.get("state") != "AVAILABLE":
        return {"state": "UNAVAILABLE", "reason": "CORRELATION_UNAVAILABLE"}
    order = {n: i for i, n in enumerate(names)}
    redundant, drop = [], {}
    for key, rho in sorted(corr["pooled_spearman"].items()):
        a, b = key.split("|")
        if rho is not None and abs(rho) >= limit:
            redundant.append({"pair": [a, b], "spearman": rho})
            keep, gone = (a, b) if order[a] < order[b] else (b, a)
            if keep not in drop:
                drop.setdefault(gone, keep)
    return {"state": "AVAILABLE", "threshold": limit, "redundant_pairs": redundant,
            "recommendation": [{"drop": g, "keep": k, "reason": "PAIRWISE_ABS_SPEARMAN_AT_OR_ABOVE_THRESHOLD"} for g, k in sorted(drop.items())], "applied_automatically": False}


def _missingness(panel, dates, names):
    overall = {f: [0, 0] for f in names}
    by_sector = {f: {} for f in names}
    for d in dates:
        di = panel.date(d)
        for lid in di.listings:
            sec = di.sectors.get(lid) or "UNMAPPED"
            for f in names:
                miss = di.raw.get(lid, {}).get(f) is None
                overall[f][0] += miss
                overall[f][1] += 1
                cell = by_sector[f].setdefault(sec, [0, 0])
                cell[0] += miss
                cell[1] += 1
    res = {}
    for f in names:
        rates = {s: (m / n) for s, (m, n) in by_sector[f].items() if n}
        big = [r for s, r in rates.items() if by_sector[f][s][1] >= SECTOR_MIN_ROWS]
        gap = (max(big) - min(big)) if len(big) >= 2 else None
        res[f] = {"missing_rate": overall[f][0] / overall[f][1] if overall[f][1] else None, "rows": overall[f][1], "by_sector": {s: {"rate": rates[s], "rows": by_sector[f][s][1]} for s in sorted(rates)},
                  "sector_rate_gap": gap, "sector_associated": bool(gap is not None and gap >= SECTOR_GAP)}
    flagged = [f for f, v in res.items() if v["sector_associated"]]
    return {"state": "AVAILABLE", "factors": res, "sector_associated_factors": flagged,
            "bias_note": "Missingness concentrated in a sector biases pooled rank statistics toward the observed sectors; rows with a missing factor are dropped, never filled." if flagged else None}


def _cohorts(panel, reasons, sizes, dates, min_cohort):
    counts = {"COHORT_TOO_SMALL": 0, "SECTOR_UNMAPPED": 0, "DEGENERATE_SCALE": 0, "FACTOR_MISSING": 0}
    sector_sizes, single = [], 0
    for d in dates:
        for f in reasons[d]:
            for r in reasons[d][f].values():
                counts[r] = counts.get(r, 0) + 1
        for grp, n in next(iter(sizes[d].values()), {}).items():
            sector_sizes.append(n)
            single += n == 1
    q = (lambda p: sorted(sector_sizes)[min(len(sector_sizes) - 1, int(p * len(sector_sizes)))]) if sector_sizes else None
    return {"state": "AVAILABLE", "min_cohort_size": min_cohort, "suppressed_factor_values_by_reason": counts, "single_member_sector_dates": single,
            "sector_size_quartiles": None if q is None else [q(0.25), q(0.5), q(0.75)], "small_cohort_limitations": "A sector with fewer present values than min_cohort_size is suppressed (no relative score), never pooled or neutralised."}


def _ties(panel, dates, names):
    res = {f: {"tied_values": 0, "values": 0} for f in names}
    for d in dates:
        di = panel.date(d)
        for f in names:
            vals = [di.raw[lid].get(f) for lid in di.listings if di.raw.get(lid, {}).get(f) is not None]
            res[f]["tied_values"] += len(vals) - len(set(vals))
            res[f]["values"] += len(vals)
    probe = N.rank_pct([1.0, 2.0, 2.0, 3.0])
    return {"state": "AVAILABLE", "factors": res, "handling": "tie-averaged ranks; scores are order independent", "order_independent_check": N.rank_pct([2.0, 3.0, 1.0, 2.0]) == [probe[1], probe[3], probe[0], probe[2]]}


def _drift(panel, built, dates, names):
    half = len(dates) // 2
    if half < 2:
        return {"state": "UNAVAILABLE", "reason": "TOO_FEW_DATES"}
    res = {}
    for f in names:
        a = [r.z[f] for d in dates[:half] for r in built[d] if r.z.get(f) is not None]
        b = [r.z[f] for d in dates[half:] for r in built[d] if r.z.get(f) is not None]
        edges = N.quantile_edges(a) if len(a) >= 20 else None
        res[f] = {"psi_first_vs_second_half": None if edges is None else _psi_equal_bins(edges, b)}
    jac = []
    for p, q in zip(dates, dates[1:]):
        x, y = set(panel.date(p).listings), set(panel.date(q).listings)
        jac.append(len(x & y) / len(x | y) if x | y else None)
    jac = [j for j in jac if j is not None]
    return {"state": "AVAILABLE", "factors": res, "listing_set_jaccard_mean": N.mean(jac) if jac else None}


def _psi_equal_bins(edges, values):
    if len(values) < 20:
        return None
    bins = len(edges) + 1
    counts = [0] * bins
    for v in values:
        counts[sum(1 for e in edges if v > e)] += 1
    exp = 1.0 / bins
    return math.fsum((max(c / len(values), 1e-4) - exp) * math.log(max(c / len(values), 1e-4) / exp) for c in counts)


def _regimes(panel, built, dates, names, lookbacks, labels_allowed, spec):
    out = {"state": "AVAILABLE", "lookbacks": {}, "rule": "label(d) = HIGH if vol(d) > median of vols known on or before d (expanding); a later date never changes an earlier label"}
    for lb in lookbacks:
        vols = [(d, panel.vol(d, lb)) for d in dates]
        labels, seen = {}, []
        for d, v in vols:
            if v is not None:
                seen.append(v)
            labels[d] = None if v is None or len(seen) < 4 else ("HIGH" if v > N.median(seen) else "LOW")
        known = [labels[d] for d in dates if labels[d]]
        trans = sum(1 for a, b in zip(known, known[1:]) if a != b)
        runs = (len(known) / (trans + 1)) if known else None
        block = {"labels": {panel.sessions[d].date: labels[d] for d in dates}, "transitions": trans, "mean_run_length_dates": runs, "unknown_dates": sum(1 for d in dates if labels[d] is None)}
        if labels_allowed:
            scores = {d: {r.listing_id: M.baseline_rank_score(r, names) for r in built[d]} for d in dates}
            lab = {d: panel.labels(d) for d in dates}
            pop = E.population(scores, None, lab, dates)
            ics = E.ic_series(scores, lab, pop, dates)
            block["ic_by_regime"] = {g: {"n_dates": sum(1 for d in ics if labels[d] == g), "mean_ic": N.mean([ics[d] for d in ics if labels[d] == g]) if any(labels[d] == g for d in ics) else None} for g in ("LOW", "HIGH")}
        out["lookbacks"][str(lb)] = block
    return out


def _mean_ic(panel, spec, dates, score_fn, rows_fn):
    scores = {d: {r.listing_id: score_fn(r) for r in rows_fn(d)} for d in dates}
    lab = {d: panel.labels(d) for d in dates}
    pop = E.population(scores, None, lab, dates)
    ics = E.ic_series(scores, lab, pop, dates)
    return (N.mean(list(ics.values())) if ics else None), len(ics)


def _rows(panel, spec, clip_c):
    cache = {}

    def get(d):
        if d not in cache:
            di = panel.date(d)
            cache[d] = M.build_date_features(di.listings, di.sectors, di.raw, spec.features.names, clip_c=clip_c, min_cohort=spec.cohort.min_cohort_size, sector_policy=spec.cohort.sector_policy, date_index=d)[0]
        return cache[d]
    return get


def _outliers(panel, spec, dates, labels_allowed):
    if not labels_allowed:
        return {"state": "NOT_REQUESTED"}
    res = {}
    for c in spec.sensitivity.clip_cs:
        v, n = _mean_ic(panel, spec, dates, lambda r: M.equal_weight_score(r, spec.features.names), _rows(panel, spec, c))
        res[str(c)] = {"mean_ic": v, "n_dates": n}
    return {"state": "AVAILABLE", "score": "SECTOR_REL_ROBUST_Z equal weight", "by_clip_c": res}


def _weights(built, panel, dates, names, spec, labels_allowed):
    if not labels_allowed:
        return {"state": "NOT_REQUESTED"}
    lab = {d: panel.labels(d) for d in dates}
    rng = stats.rng_for(spec.sensitivity.seed, "weights")
    vals = []
    for _ in range(spec.sensitivity.weight_draws):
        w = [rng.expovariate(1.0) for _ in names]
        tot = sum(w)
        w = [x / tot for x in w]
        scores = {d: {r.listing_id: (None if any(r.z.get(f) is None for f in names) else math.fsum(wi * r.z[f] for wi, f in zip(w, names))) for r in built[d]} for d in dates}
        pop = E.population(scores, None, lab, dates)
        ics = E.ic_series(scores, lab, pop, dates)
        if ics:
            vals.append(N.mean(list(ics.values())))
    if not vals:
        return {"state": "UNAVAILABLE", "reason": "NO_DEFINED_IC"}
    return {"state": "AVAILABLE", "draws": len(vals), "mean_ic_min": min(vals), "mean_ic_median": N.median(vals), "mean_ic_max": max(vals), "mean_ic_sd": stats.sample_std(vals) if len(vals) > 1 else None}


def _windows(panel, spec, seg, labels_allowed):
    if not labels_allowed:
        return {"state": "NOT_REQUESTED"}
    from app.research.candidates.panel import Panel
    res = {}
    for h in [spec.target.horizon_sessions, *spec.sensitivity.horizons]:
        try:
            sp = spec.model_copy(update={"target": spec.target.model_copy(update={"horizon_sessions": h})})
            p2 = panel if h == spec.target.horizon_sessions else Panel(panel.data, sp)
            ds = p2.decisions(tuple(seg))
            v, n = _mean_ic(p2, sp, ds, lambda r: M.baseline_rank_score(r, spec.features.names), _rows(p2, sp, spec.features.clip_c))
            res[str(h)] = {"mean_ic": v, "n_dates": n}
        except Exception as exc:
            res[str(h)] = {"mean_ic": None, "state": "UNAVAILABLE", "reason": getattr(exc, "code", type(exc).__name__)}
    return {"state": "AVAILABLE", "score": "EQUAL_WEIGHT_SECTOR_REL_RANK baseline", "by_horizon_sessions": res}


def _actions(panel, dates, labels_allowed):
    if not labels_allowed:
        return {"state": "NOT_REQUESTED"}
    eff = [panel.corporate_action_effect(d) for d in dates]
    av = [e for e in eff if e["state"] == "AVAILABLE"]
    n = sum(e["labels"] for e in av)
    ch = sum(e["changed"] for e in av)
    return {"state": "AVAILABLE" if av else "UNAVAILABLE", "labels": n, "labels_changed_by_adjustment": ch, "share": (ch / n) if n else None,
            "max_abs_difference": max([e["max_abs_difference"] for e in av], default=None), "note": "RAW vs split-adjusted forward return; other archived action vintages are not compared (NO_ALTERNATE_VINTAGE)."}


def _quality(panel, dates):
    rows, prev = [], None
    for d in dates:
        di = panel.date(d)
        n = len(di.listings)
        rows.append({"session": di.session, "state": di.state, "validity": di.validity, "eligible": n, "gaps": [f"{g.get('kind')}:{g.get('reason')}" for g in di.gaps][:5], "saved_generation": (di.legacy_meta or {}).get("state", "AVAILABLE" if di.legacy else None),
                     "coverage_change_flag": bool(prev and prev > 0 and abs(n - prev) / prev > 0.25)})
        prev = n
    return {"state": "AVAILABLE", "dates": rows[:400], "blocked_dates": sum(1 for r in rows if r["state"] != "OK"), "coverage_change_dates": sum(1 for r in rows if r["coverage_change_flag"])}
