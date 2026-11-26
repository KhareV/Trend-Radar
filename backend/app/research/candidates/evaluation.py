"""P18 evaluation: paired candidate-vs-comparator metrics on identical rows, negative controls, a selection-null for the trial family and the preregistered adoption gate.

Quantities are kept separate on purpose: rank IC (association), rank stability, top-fraction spread (descriptive), turnover and an assumed-cost net spread (a cost sensitivity, not an
executable return). No probability or classification metric exists because no candidate here is a probability model; ``calibration`` and ``precision_recall`` say NOT_APPLICABLE.
No p-value and no confidence interval is produced: inference is UNVERIFIED (see contracts.LIMITATIONS).
"""
from __future__ import annotations

import math
from typing import Mapping, Sequence

from app.research.candidates import numeric as N
from app.research.lab import stats

MIN_IC_N = 5
MIN_DISTINCT_LAGS = 20
DIRECTION_POLICY = "P18_DIRECTIONAL_V2"
DIRECTION_WINDOWS = 4
MIN_DIRECTION_EFFECTIVE_DATES = 3

Scores = Mapping[int, Mapping[str, float | None]]
Labels = Mapping[int, Mapping[str, float]]


def _ic(scores: Mapping[str, float | None], labels: Mapping[str, float], population: Sequence[str]) -> float | None:
    ids = [i for i in population if scores.get(i) is not None and i in labels]
    if len(ids) < MIN_IC_N:
        return None
    r = stats.spearman([scores[i] for i in ids], [labels[i] for i in ids])
    return r["value"] if r.get("state") == "AVAILABLE" else None


def population(a: Scores, b: Scores | None, labels: Labels, dates: Sequence[int]) -> dict[int, list[str]]:
    """Listings scored by every compared scorer AND labelled, per date. Comparisons are only ever made on this identical set."""
    out = {}
    for d in dates:
        ids = [i for i in sorted(labels.get(d, {})) if a.get(d, {}).get(i) is not None and (b is None or b.get(d, {}).get(i) is not None)]
        out[d] = ids
    return out


def ic_series(scores: Scores, labels: Labels, pop: Mapping[int, Sequence[str]], dates: Sequence[int]) -> dict[int, float]:
    out = {}
    for d in dates:
        v = _ic(scores.get(d, {}), labels.get(d, {}), pop.get(d, []))
        if v is not None:
            out[d] = v
    return out


def _top(scores: Mapping[str, float | None], ids: Sequence[str], frac: float) -> list[str]:
    k = max(1, int(math.floor(frac * len(ids))))
    return [i for i, _ in sorted(((i, scores[i]) for i in ids), key=lambda t: (-t[1], t[0]))[:k]]


def describe(scores: Scores, labels: Labels, pop: Mapping[int, Sequence[str]], dates: Sequence[int], *, frac: float, cost_bps: float, overlap: int, bench: Mapping[int, float | None] | None = None,
             eligible: Mapping[int, int] | None = None, sectors: Mapping[int, Mapping[str, str | None]] | None = None, regimes: Mapping[int, str | None] | None = None,
             liquidity: Mapping[int, Mapping[str, float | None]] | None = None, min_group: int = 8) -> dict:
    """Descriptive metrics of one scorer on its population. Undefined values are None with a reason; nothing is filled."""
    ics = ic_series(scores, labels, pop, dates)
    evaluable = sorted(ics)
    n = len(evaluable)
    out: dict = {"n_dates": n, "n_dates_requested": len(dates), "effective_dates": (n / overlap) if n else 0.0, "overlap_factor": overlap,
                 "mean_ic": N.mean(list(ics.values())) if n else None, "ic_sd": stats.sample_std(list(ics.values())) if n >= 2 else None,
                 "ic_positive_share": (sum(1 for v in ics.values() if v > 0) / n) if n else None,
                 "median_cohort": N.median([len(pop[d]) for d in evaluable]) if n else None}
    if eligible:
        denom = sum(eligible.get(d, 0) for d in dates)
        out["coverage"] = (sum(len(pop[d]) for d in dates) / denom) if denom else None
    spreads, bens, turn, stab = [], [], [], []
    prev_top = prev_scores = prev_ids = None
    for d in evaluable:
        ids = list(pop[d])
        top = _top(scores[d], ids, frac)
        lab = labels[d]
        base = N.mean([lab[i] for i in ids])
        spreads.append(N.mean([lab[i] for i in top]) - base)
        b = None if bench is None else bench.get(d)
        if b is not None:
            bens.append(N.mean([lab[i] for i in top]) - b)
        if prev_top is not None:
            turn.append(1.0 - len(set(top) & set(prev_top)) / len(top))
        if prev_scores is not None:
            both = [i for i in ids if i in prev_ids]
            if len(both) >= MIN_IC_N:
                r = stats.spearman([scores[d][i] for i in both], [prev_scores[i] for i in both])
                if r.get("state") == "AVAILABLE":
                    stab.append(r["value"])
        prev_top, prev_scores, prev_ids = top, scores[d], set(ids)
    out.update(top_fraction=frac, top_spread_gross=N.mean(spreads) if spreads else None, top_vs_benchmark=N.mean(bens) if bens else None, benchmark_dates=len(bens),
               mean_turnover=N.mean(turn) if turn else None, rank_stability=N.mean(stab) if stab else None)
    out["top_spread_net_assumed_cost"] = None if out["top_spread_gross"] is None or out["mean_turnover"] is None else out["top_spread_gross"] - out["mean_turnover"] * cost_bps / 1e4
    out["cost_basis"] = f"{cost_bps} bps assumed per unit of replaced top-fraction notional (user assumption, not a verified fee schedule); sensitivity only"
    out["by_sector"] = _grouped(ics, sectors, pop, min_group) if sectors else {"state": "NOT_REQUESTED"}
    out["by_regime"] = _by_regime(ics, regimes) if regimes else {"state": "UNAVAILABLE"}
    out["liquidity_split"] = _liquidity(scores, labels, pop, evaluable, liquidity, min_group) if liquidity else {"state": "UNAVAILABLE"}
    out["calibration"] = {"state": "NOT_APPLICABLE", "reason": "NO_PROBABILITY_MODEL"}
    out["precision_recall"] = {"state": "NOT_APPLICABLE", "reason": "NO_BINARY_TARGET_DEFINED"}
    return out


def _grouped(ics, sectors, pop, min_group):
    return {"state": "NOT_COMPUTED_PER_DATE_IC_ONLY", "reason": "IC is pooled across sectors; per-sector association is reported by diagnostics"}


def _by_regime(ics: Mapping[int, float], regimes: Mapping[int, str | None]) -> dict:
    out = {}
    for name in ("LOW", "HIGH"):
        v = [ics[d] for d in ics if regimes.get(d) == name]
        out[name] = {"n_dates": len(v), "mean_ic": N.mean(v) if v else None}
    out["unknown_regime_dates"] = sum(1 for d in ics if regimes.get(d) not in ("LOW", "HIGH"))
    return out


def _liquidity(scores, labels, pop, dates, liquidity, min_group):
    res = {"HIGH": [], "LOW": []}
    for d in dates:
        liq = liquidity.get(d, {})
        ids = [i for i in pop[d] if liq.get(i) is not None]
        if len(ids) < 2 * MIN_IC_N:
            continue
        med = N.median([liq[i] for i in ids])
        for name, grp in (("HIGH", [i for i in ids if liq[i] > med]), ("LOW", [i for i in ids if liq[i] <= med])):
            v = _ic(scores[d], labels[d], grp)
            if v is not None:
                res[name].append(v)
    return {k: {"n_dates": len(v), "mean_ic": N.mean(v) if v else None} for k, v in res.items()}


# ---------------------------------------------------------------------------------------------------------------- controls
def score_persistence(scores: Scores, pop: Mapping[int, Sequence[str]], dates: Sequence[int]) -> tuple[int, bool]:
    """(persistence length in decision dates, resolved). The length is the smallest lag at which the mean cross-sectional rank correlation between a date's scores and a later date's scores
    falls below 0.25. If no lag up to a third of the dates gets there the persistence is NOT RESOLVED: every admissible shift would still carry the persistent listing-level association, so no
    shifted-label null can be valid. A slow factor keeps a listing's rank, so such an association REPEATS on every date and the cross-section supplies far fewer independent observations
    than dates."""
    ds = [d for d in dates if len(pop.get(d, [])) >= MIN_IC_N]
    cap = max(1, len(ds) // 3)
    for lag in range(1, cap + 1):
        rs = []
        for a, b in zip(ds, ds[lag:]):
            members = set(pop[b])
            ids = [i for i in pop[a] if i in members and scores[a].get(i) is not None and scores[b].get(i) is not None]
            if len(ids) >= MIN_IC_N:
                r = stats.spearman([scores[a][i] for i in ids], [scores[b][i] for i in ids])
                if r.get("state") == "AVAILABLE":
                    rs.append(r["value"])
        if rs and N.mean(rs) < 0.25:
            return lag, True
    return cap, False


def shift_lags(n_dates: int, guard: int) -> list[int]:
    """Circular shifts of the label sequence that keep every date at least ``guard`` positions away from its own labels and from its persistence neighbourhood."""
    return [k for k in range(guard, n_dates - guard + 1)] if n_dates > 2 * guard else []


def time_shift_controls(scores: Scores, labels: Labels, pop: Mapping[int, Sequence[str]], dates: Sequence[int], *, guard: int, draws: int, seed: int, persistence_resolved: bool = True) -> dict:
    """Dependence-preserving negative control (GATING). Each draw pairs the date-i scores with the labels of the date ``lag`` positions later (circularly) for listings present in BOTH
    dates. ``guard`` is at least the label-overlap length AND the score persistence length, so a persistent listing-level association (which survives any shorter shift) is part of the null
    rather than mistaken for skill. Too few distinct admissible shifts -> UNDERPOWERED (the claim cannot be tested), which blocks adoption."""
    ds = [d for d in dates if len(pop.get(d, [])) >= MIN_IC_N]
    lags = shift_lags(len(ds), guard)
    if not persistence_resolved:
        return {"state": "UNDERPOWERED", "reason": "SCORE_PERSISTENCE_NOT_RESOLVED", "distinct_lags": 0, "draws": 0, "values": [], "guard": guard}
    if not lags:
        return {"state": "UNDERPOWERED", "distinct_lags": 0, "draws": 0, "values": [], "guard": guard}
    rng = stats.rng_for(seed, "time_shift")
    chosen = list(lags) if len(lags) <= draws else sorted(rng.sample(lags, draws))
    values = []
    for lag in chosen:
        ics = []
        for pos, d in enumerate(ds):
            other = ds[(pos + lag) % len(ds)]
            ids = [i for i in pop[d] if i in labels.get(other, {})]
            v = _ic(scores[d], labels[other], ids)
            if v is not None:
                ics.append(v)
        if ics:
            values.append(N.mean(ics))
    distinct = len(set(chosen))
    return {"state": "OK" if distinct >= MIN_DISTINCT_LAGS and values else "UNDERPOWERED", "distinct_lags": distinct, "draws": len(values), "values": values, "guard": guard}


def random_score_controls(labels: Labels, pop: Mapping[int, Sequence[str]], dates: Sequence[int], *, draws: int, seed: int) -> dict:
    """P16-style negative control: the same outcomes ordered by a seeded pseudo-random score."""
    values = []
    for k in range(draws):
        rng = stats.rng_for(seed, "random_score", k)
        ics = []
        for d in dates:
            ids = list(pop.get(d, []))
            if len(ids) < MIN_IC_N:
                continue
            sc = {i: rng.random() for i in ids}
            v = _ic(sc, labels[d], ids)
            if v is not None:
                ics.append(v)
        if ics:
            values.append(N.mean(ics))
    return {"state": "OK" if values else "UNDERPOWERED", "draws": len(values), "values": values}


def upper_quantile(values: Sequence[float], q: float) -> float | None:
    """Conservative empirical quantile: the ceil((n+1)q)-th order statistic (the maximum when n is too small to resolve q)."""
    if not values:
        return None
    s = sorted(values)
    k = min(len(s), max(1, math.ceil((len(s) + 1) * q)))
    return s[k - 1]


MIN_NULL_DRAWS = 20
MIN_NULL_DATES = 8


def permuted_labels(labels: Labels, groups: Mapping[int, Mapping[str, str | None]], dates: Sequence[int], rng) -> dict[int, dict[str, float]]:
    """One draw of the cross-sectional null: on every date the realised labels are shuffled AMONG listings of the same sector (an unmapped listing forms its own group). This keeps each date's
    label distribution and sector structure and destroys only the listing-level association with the score; it does not depend on the time structure of slowly moving factors."""
    out = {}
    for d in dates:
        lab = labels.get(d, {})
        by: dict[str, list[str]] = {}
        for lid in sorted(lab):
            by.setdefault((groups.get(d, {}).get(lid) or "UNMAPPED"), []).append(lid)
        shuffled = {}
        for g in sorted(by):
            ids = by[g]
            vals = [lab[i] for i in ids]
            rng.shuffle(vals)
            shuffled.update(dict(zip(ids, vals)))
        out[d] = shuffled
    return out


def permutation_controls(scores: Scores, labels: Labels, pop: Mapping[int, Sequence[str]], dates: Sequence[int], groups, *, draws: int, seed: int) -> dict:
    """Negative control: the SAME scores against within-date, within-sector shuffled outcomes. A candidate must exceed this null's upper quantile."""
    ds = [d for d in dates if len(pop.get(d, [])) >= MIN_IC_N]
    if draws < MIN_NULL_DRAWS or len(ds) < MIN_NULL_DATES:
        return {"state": "UNDERPOWERED", "draws": 0, "values": [], "dates": len(ds)}
    values = []
    for k in range(draws):
        rng = stats.rng_for(seed, "label_permutation", k)
        lab = permuted_labels(labels, groups, ds, rng)
        ics = [v for d in ds if (v := _ic(scores[d], lab[d], pop[d])) is not None]
        if ics:
            values.append(N.mean(ics))
    return {"state": "OK" if len(values) >= MIN_NULL_DRAWS else "UNDERPOWERED", "draws": len(values), "values": values, "dates": len(ds)}


def selection_null(val_scores: Mapping[str, Scores], labels: Labels, pops: Mapping[str, Mapping[int, Sequence[str]]], dates: Sequence[int], groups, *, draws: int, seed: int, q: float) -> dict:
    """Trial-family null: in each draw the labels are permuted (within date and sector, SHARED by every trial so trial dependence is preserved) and the BEST mean validation IC over ALL trials
    is recorded. The selected trial must beat the ``q`` quantile of that maximum - a permutation analogue of a reality check that charges the whole search, not just the winner.
    It is a preregistered necessary condition; dependence-aware validity (overlapping labels, serial correlation) is NOT claimed."""
    ds = [d for d in dates if any(len(pops[t].get(d, [])) >= MIN_IC_N for t in val_scores)]
    if draws < MIN_NULL_DRAWS or len(ds) < MIN_NULL_DATES:
        return {"state": "UNDERPOWERED", "threshold": None, "draws": 0, "dates": len(ds), "trials": len(val_scores)}
    maxima = []
    for k in range(draws):
        lab = permuted_labels(labels, groups, ds, stats.rng_for(seed, "selection_null", k))
        best = None
        for t, sc in val_scores.items():
            ics = [v for d in ds if (v := _ic(sc.get(d, {}), lab[d], pops[t].get(d, []))) is not None]
            if ics:
                m = N.mean(ics)
                best = m if best is None else max(best, m)
        if best is not None:
            maxima.append(best)
    return {"state": "OK" if len(maxima) >= MIN_NULL_DRAWS else "UNDERPOWERED", "threshold": upper_quantile(maxima, q), "draws": len(maxima), "dates": len(ds), "quantile": q, "trials": len(val_scores),
            "null": "WITHIN_DATE_WITHIN_SECTOR_LABEL_PERMUTATION"}


# ---------------------------------------------------------------------------------------------------------------- adoption gate
def directional_control(scores: Scores, baseline: Scores, labels: Labels, pop, dates, *, overlap: int, regimes=None) -> dict:
    """Conservative stability veto, not a significance test. Four fixed chronological
    windows must each have positive IC and nonnegative paired incremental IC.
    No window, regime or polarity is selected after observing outcomes. Missing
    evidence blocks admission. Mechanical overlap reduces the effective count;
    it does not establish independence or calibrate a probability of discovery.
    """
    requested = sorted(dates)
    candidate = ic_series(scores, labels, pop, requested)
    comparator = ic_series(baseline, labels, pop, requested)
    blocks, failed, missing = [], [], []
    for k in range(DIRECTION_WINDOWS):
        ds = requested[k * len(requested) // DIRECTION_WINDOWS:(k + 1) * len(requested) // DIRECTION_WINDOWS]
        paired = [d for d in ds if d in candidate and d in comparator]
        mean_ic = N.mean([candidate[d] for d in paired]) if paired else None
        increment = N.mean([candidate[d] - comparator[d] for d in paired]) if paired else None
        blocks.append({"window": k + 1, "first": ds[0] if ds else None, "last": ds[-1] if ds else None,
                       "n_dates": len(paired), "effective_dates": len(paired) / overlap,
                       "mean_ic": mean_ic, "incremental_ic": increment})
        if len(paired) / overlap < MIN_DIRECTION_EFFECTIVE_DATES:
            missing.append(f"DIRECTION_WINDOW_{k + 1}_UNDERPOWERED")
        elif mean_ic <= 0 or increment < 0:
            failed.append(f"DIRECTION_WINDOW_{k + 1}_ADVERSE")
    strata = {}
    if regimes is not None:
        for name in ("LOW", "HIGH"):
            ds = [d for d in requested if regimes.get(d) == name and d in candidate and d in comparator]
            mean_ic = N.mean([candidate[d] for d in ds]) if ds else None
            increment = N.mean([candidate[d] - comparator[d] for d in ds]) if ds else None
            strata[name] = {"n_dates": len(ds), "mean_ic": mean_ic, "incremental_ic": increment}
            if len(ds) / overlap < MIN_DIRECTION_EFFECTIVE_DATES:
                missing.append(f"DIRECTION_REGIME_{name}_UNDERPOWERED")
            elif mean_ic <= 0 or increment < 0:
                failed.append(f"DIRECTION_REGIME_{name}_ADVERSE")
        if any(regimes.get(d) not in ("LOW", "HIGH") for d in requested):
            missing.append("DIRECTION_REGIME_UNAVAILABLE")
    return {"policy": DIRECTION_POLICY, "state": "UNDERPOWERED" if missing else "OK", "windows": blocks,
            "regimes": strata, "failed": failed, "blocked": missing,
            "inference": "UNVERIFIED", "limitation": "Cannot rule out unobserved or longer-duration sign reversals; no validated predictive value."}


def adoption(rule: Mapping, cand: dict, base: dict, legacy: dict | None, controls: Mapping[str, dict], drift: dict | None) -> dict:
    """The preregistered gate. BLOCKED = a mandatory comparator/sample/control is unavailable (nothing can be concluded); REJECTED = evidence available and a clause failed;
    UNVERIFIED_SHADOW_ONLY = every clause passed (inference still withheld, promotion still BLOCKED). Reasons are exhaustive, not first-failure."""
    blocked, failed, passed = [], [], []
    # A finite contiguous sample cannot establish that its directional regime
    # persists. Unknown processes (including random block signs) are evaluated
    # descriptively but cannot create a served model, however good the IC.
    # The opt-in domain demonstrates mechanics on a known synthetic generator;
    # it is an explicit preregistered assumption, never an inferred property.
    if rule.get("observation_domain") != "CONTROLLED_SYNTHETIC_STABLE_DIRECTION":
        blocked.append("DIRECTIONAL_DOMAIN_UNVERIFIED")
    if controls.get("domain_attestation", {}).get("state") != "BOUND_FIXTURE_ASSERTION":
        blocked.append("DIRECTIONAL_DOMAIN_ATTESTATION_MISMATCH")

    def check(name, ok, bucket=None):
        (passed if ok else (bucket if bucket is not None else failed)).append(name)

    if cand.get("n_dates", 0) < rule["min_test_dates"]:
        blocked.append("INSUFFICIENT_TEST_DATES")
    if (cand.get("median_cohort") or 0) < rule["min_median_cohort"]:
        blocked.append("COHORT_TOO_SMALL")
    if cand.get("mean_ic") is None:
        blocked.append("CANDIDATE_IC_UNDEFINED")
    if base is None or base.get("mean_ic") is None:
        blocked.append("BASELINE_UNAVAILABLE")
    if rule["require_legacy_comparison"] and (legacy is None or legacy.get("mean_ic") is None or legacy.get("n_dates", 0) < rule["min_test_dates"]):
        blocked.append("LEGACY_V1_COMPARATOR_UNAVAILABLE")
    for name in ("label_permutation", "random_score", "time_shift"):
        c = controls.get(name) or {}
        if c.get("state") != "OK":
            blocked.append(f"{name.upper()}_CONTROL_UNDERPOWERED")
    direction = controls.get("directional_stability") or {}
    if direction.get("state") != "OK" or direction.get("policy") != DIRECTION_POLICY:
        blocked.append("DIRECTIONAL_STABILITY_UNVERIFIED")
    failed.extend(direction.get("failed", []))
    if drift is None or (drift.get("psi_evaluable_share") or 0) < 0.5:
        blocked.append("FACTOR_DRIFT_EVIDENCE_UNAVAILABLE")
    if blocked:
        return {"state": "BLOCKED", "blocked": sorted(set(blocked)), "failed": [], "passed": [], "promotion": "BLOCKED"}
    margin = rule["min_ic_margin"]
    check("PAIRED_BASELINE_INCREMENT_AT_LEAST_DESCRIPTIVE_MARGIN", cand["mean_ic"] - base["mean_ic"] >= margin)
    if legacy is not None and legacy.get("mean_ic") is not None and legacy.get("n_dates", 0) >= rule["min_test_dates"]:
        check("PAIRED_LEGACY_INCREMENT_AT_LEAST_DESCRIPTIVE_MARGIN", legacy["candidate_mean_ic"] - legacy["mean_ic"] >= margin)   # both on the dates/listings legacy_v1 covers
    for name in ("label_permutation", "random_score", "time_shift"):
        thr = upper_quantile(controls[name]["values"], rule["control_quantile"])
        check(f"EXCEEDS_{name.upper()}_CONTROL_QUANTILE", thr is not None and cand["mean_ic"] > thr)
    check("POSITIVE_CANDIDATE_IC", cand["mean_ic"] > 0)
    if cand.get("mean_turnover") is not None:
        check("TURNOVER_WITHIN_LIMIT", cand["mean_turnover"] <= rule["max_mean_turnover"])
    if cand.get("top_spread_net_assumed_cost") is not None:
        check("NET_SPREAD_NOT_NEGATIVE_AFTER_ASSUMED_COST", cand["top_spread_net_assumed_cost"] >= 0)
    if drift is not None:
        check("NO_TRAIN_TO_TEST_DRIFT_BREACH", not drift.get("breaches"))
    if failed:
        return {"state": "REJECTED", "blocked": [], "failed": sorted(failed), "passed": sorted(passed), "promotion": "BLOCKED"}
    return {"state": "UNVERIFIED_SHADOW_ONLY", "blocked": [], "failed": [], "passed": sorted(passed), "promotion": "BLOCKED",
            "note": "Controlled synthetic stable-direction observation only; generator assumptions are asserted, not inferred or validated by this sample. Point-estimate margins do not establish baseline superiority. This is not evidence of predictive value; inference is UNVERIFIED and promotion is BLOCKED."}
