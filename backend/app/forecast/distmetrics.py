"""DIST_RISK_v1 confirmation arithmetic (docs/forecasting/preregistration-confirm-dist-v1.json). Pure functions over ONE matched cross-section per counted
origin; distconfirm.py decides which origins exist and when anything may be read. Every number of the registered decision is produced here.

Owner resolutions recorded on 23 Nov 2026 before any confirmation outcome existed (distconfirm.POLICY):
  * the contract's one-sided 95% bounds are REPORTED; both claims (CALIBRATED's non-inferiority, SUPERIORITY) are DECIDED at one-sided 0.025 (its
    Bonferroni level), i.e. with the corresponding 97.5% bounds; the superiority MDE stays at 80% power, one-sided 5%, as the contract states;
  * criterion (5): forecasted share = stocks with a finite forecast from ALL FOUR models / as-of eligible stocks, at every counted origin (>= 0.95);
    unresolved = pooled unresolved / pooled common forecast stock-weeks (< 0.02);
  * months: a counted origin belongs to the calendar month of its ORIGIN date; coverage within a month is pooled over its stock-weeks.
Implementation choices pinned here before any outcome existed (stated in the confirmation memo): the conservative stack uses a moving-block length of
min(13, n // 4) origins and 2,000 resamples (seed 0); the effective number of origins for the MDE uses Bartlett lags up to n // 4."""
from __future__ import annotations

from collections import defaultdict
from statistics import NormalDist

import numpy as np

from . import inference as INF
from .distshadow import MODELS, pinball_matrix

CLAIM_ALPHA = 0.025
REPORT_ALPHA = 0.05
NONINFERIORITY_MARGIN = 0.01       # relative deterioration of mean pinball vs B_HIST
SUPERIORITY_MARGIN = 0.01
MDE_LIMIT = 0.01
COV90, COV50 = (0.86, 0.94), (0.44, 0.56)
MONTH_TOL, MONTH_SHARE, MONTH_MIN_ORIGINS = 0.07, 0.70, 3
FORECAST_SHARE, UNRESOLVED_LIMIT = 0.95, 0.02


def origin_metrics(group: dict[str, dict], outcomes: dict[str, dict], eligible: int, origin: str) -> dict:
    """One counted origin. `group` maps model -> issued record (tickers, quantiles); `outcomes` maps ticker -> {"y": log return or None, "reason", "clean"}.
    Support is the set of stocks with a finite forecast from EVERY model; denominators are kept before price resolution and before the clean filter."""
    fc = {m: dict(zip(group[m]["tickers"], group[m]["quantiles"], strict=True)) for m in MODELS}
    common = sorted(set.intersection(*(set(fc[m]) for m in MODELS)))
    resolved = [s for s in common if outcomes[s]["y"] is not None]
    row = {"origin": origin, "eligible": int(eligible), "forecasted": {m: len(fc[m]) for m in MODELS}, "common": len(common),
           "unresolved": {s: outcomes[s]["reason"] for s in common if outcomes[s]["y"] is None},
           "unclean": sorted(s for s in resolved if not outcomes[s]["clean"])}
    for arm, names in (("all", resolved), ("clean", [s for s in resolved if outcomes[s]["clean"]])):
        y = np.array([outcomes[s]["y"] for s in names], float)
        models = {}
        for m in MODELS:
            q = np.array([fc[m][s] for s in names], float).reshape(-1, 5)
            models[m] = {"loss": float(pinball_matrix(y, q).mean()) if len(names) else None,
                         "hit50": int(((q[:, 1] <= y) & (y <= q[:, 3])).sum()), "hit90": int(((q[:, 0] <= y) & (y <= q[:, 4])).sum())}
        row[arm] = {"n": len(names), "models": models}
    return row


def invalid_origin(origin: str, eligible: int, reason: str) -> dict:
    """a counted week whose earliest issue cannot be scored (incomplete quartet or invalid metadata): it contributes no forecast, so criterion (5) fails."""
    empty = {"n": 0, "models": {m: {"loss": None, "hit50": 0, "hit90": 0} for m in MODELS}}
    return {"origin": origin, "eligible": int(eligible), "forecasted": {m: 0 for m in MODELS}, "common": 0, "unresolved": {}, "unclean": [], "invalid": reason, "all": empty, "clean": dict(empty)}


def aggregate(rows: list[dict], arm: str) -> dict:
    """pooled coverage (stock-weeks), per-origin losses (equal origin weights), the registered ratio of means r = mean(L_HIST - L_DRISK) / mean(L_HIST), monthly D_RISK coverage."""
    scored = [r for r in rows if r[arm]["n"] > 0]
    n = sum(r[arm]["n"] for r in scored)
    models = {}
    for m in MODELS:
        losses = [r[arm]["models"][m]["loss"] for r in scored]
        models[m] = {"mean_origin_loss": float(np.mean(losses)) if losses else None,
                     "coverage50": sum(r[arm]["models"][m]["hit50"] for r in scored) / n if n else None,
                     "coverage90": sum(r[arm]["models"][m]["hit90"] for r in scored) / n if n else None}
    d = [r[arm]["models"]["B_HIST"]["loss"] - r[arm]["models"]["D_RISK"]["loss"] for r in scored]
    base = models["B_HIST"]["mean_origin_loss"]
    months: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        months[r["origin"][:7]].append(r)
    monthly = {}
    for month, group in sorted(months.items()):
        cnt = sum(r[arm]["n"] for r in group)
        hits = sum(r[arm]["models"]["D_RISK"]["hit90"] for r in group)
        monthly[month] = {"origins": len(group), "n": cnt, "hits90": hits, "coverage90": hits / cnt if cnt else None}
    return {"origins_scored": len(scored), "origins_without_rows": len(rows) - len(scored), "stock_weeks": n, "models": models, "paired_d": d,
            "r": (float(np.mean(d)) / base) if d and base else None, "monthly": monthly}


def _p(x: np.ndarray) -> float:
    return INF.conservative_stack(x, block_len=INF.cap_block(13, len(x)), n_boot=2000, seed=0)["p_max"]


def _upper_deterioration(d: np.ndarray, base: float, alpha: float) -> float | None:
    """one-sided (1 - alpha) upper bound of the relative deterioration -r by inverting the conservative test: the smallest delta for which
    'mean(d) <= -delta * base' is rejected at alpha. The stack p-value is monotone in a shift of the series, so bisection is exact to 1e-6."""
    lo, hi = -2.0, 2.0
    if _p(d + hi * base) >= alpha:
        return None                                               # beyond +200%: reported as unbounded
    if _p(d + lo * base) < alpha:
        return lo
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if _p(d + mid * base) < alpha else (mid, hi)
    return hi


def inference(d_list: list[float], base: float) -> dict:
    """registered criterion (3) and the superiority claim on the paired series d_t = L_HIST - L_DRISK (clean, common support)."""
    d = np.asarray(d_list, float)
    n = len(d)
    if n < 8 or base is None or base <= 0 or float(np.ptp(d)) == 0.0:
        return {"reliable": False, "reason": "fewer than 8 scored origins, a non-positive baseline loss or a constant differential", "n": n}
    size = {str(k): float(v) for k, v in INF.empirical_size(d, INF.fast_p_max).items()}    # the promotion standard's gate: worst one-sided size at nominal 0.05 under 13/26/52-origin dependence
    size_ok = size["worst"] <= INF.SIZE_LIMIT
    neff = INF.effective_n(d, max_lag=max(1, n // 4))
    z = NormalDist().inv_cdf(0.95) + NormalDist().inv_cdf(0.80)
    mde = float(z * d.std(ddof=1) / np.sqrt(neff) / base)
    bounds = {}
    for label, alpha in (("95", REPORT_ALPHA), ("97.5", CLAIM_ALPHA)):
        u = _upper_deterioration(d, base, alpha)
        bounds[label] = {"upper_relative_deterioration": u, "lower_relative_gain": None if u is None else -u}
    p_ni = _p(d + NONINFERIORITY_MARGIN * base)                   # H0: deterioration >= 1%
    p_sup = _p(d - SUPERIORITY_MARGIN * base)                     # H0: gain <= 1%
    return {"reliable": bool(size_ok), "n": n, "mean_d": float(d.mean()), "relative_r": float(d.mean() / base), "effective_origins": neff, "relative_mde_80_one_sided_05": mde,
            "empirical_size": size, "size_ok": bool(size_ok), "bounds": bounds, "p_noninferiority": p_ni, "p_superiority": p_sup,
            "noninferior": bool(size_ok and p_ni < CLAIM_ALPHA), "superior_bound_met": bool(size_ok and p_sup < CLAIM_ALPHA)}


def decide(rows: list[dict]) -> dict:
    """the registered verdict. CALIBRATED needs all of (1)-(5); UNCALIBRATED when (1) or (4) fails; INCONCLUSIVE otherwise. SUPERIORITY is evaluated only
    for a CALIBRATED range and only if the MDE is at most 1% (else UNDERPOWERED, not failed)."""
    clean, allw = aggregate(rows, "clean"), aggregate(rows, "all")
    risk, hist = clean["models"]["D_RISK"], clean["models"]["B_HIST"]
    common = sum(r["common"] for r in rows)
    unresolved = sum(len(r["unresolved"]) for r in rows)
    counted_months = [m for m in clean["monthly"].values() if m["origins"] >= MONTH_MIN_ORIGINS and m["n"] > 0]
    in_band = [abs(m["coverage90"] - 0.90) <= MONTH_TOL + 1e-12 for m in counted_months]
    stats = inference(clean["paired_d"], hist["mean_origin_loss"])
    crit = {
        "1_pooled_coverage": bool(clean["stock_weeks"] and COV90[0] <= risk["coverage90"] <= COV90[1] and COV50[0] <= risk["coverage50"] <= COV50[1]),
        "2_monthly_coverage": bool(counted_months and sum(in_band) / len(counted_months) >= MONTH_SHARE),
        "3_noninferiority": bool(stats.get("noninferior", False)),
        "4_calibration_vs_baseline": bool(clean["stock_weeks"] and abs(risk["coverage90"] - 0.90) <= abs(hist["coverage90"] - 0.90) + 1e-12),
        "5_operational": bool(rows and all(r["common"] >= FORECAST_SHARE * r["eligible"] and r["eligible"] > 0 for r in rows) and common and unresolved < UNRESOLVED_LIMIT * common),
    }
    if not (crit["1_pooled_coverage"] and crit["4_calibration_vs_baseline"]):
        verdict = "UNCALIBRATED"
    elif all(crit.values()):
        verdict = "CALIBRATED"
    else:
        verdict = "INCONCLUSIVE"
    if verdict != "CALIBRATED":
        superiority = "NOT_EVALUATED"
    elif not stats.get("reliable") or stats["relative_mde_80_one_sided_05"] > MDE_LIMIT:
        superiority = "UNDERPOWERED"
    else:
        superiority = "SUPERIOR" if stats["superior_bound_met"] else "NOT_SUPPORTED"
    return {"verdict": verdict, "superiority": superiority, "criteria": crit, "inference": stats,
            "operational": {"common_forecast_stock_weeks": common, "unresolved": unresolved, "unresolved_share": unresolved / common if common else None,
                            "min_forecasted_share": min((r["common"] / r["eligible"] for r in rows if r["eligible"]), default=None)},
            "counted_months": len(counted_months), "months_in_band": int(sum(in_band)),
            "clean_primary": {k: v for k, v in clean.items() if k != "paired_d"}, "all_windows_reported": {k: v for k, v in allw.items() if k != "paired_d"},
            "origins": rows}
