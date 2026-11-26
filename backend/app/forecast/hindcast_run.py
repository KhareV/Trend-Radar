"""Runs the pre-registered hindcast (docs/forecasting/preregistration.json) on a saved panel and writes the results plus the two append-only ledgers (predictions, outcomes).

Nothing here chooses a model, a date or a threshold from the outcomes. The verdict rule is fixed in `verdict`: with fewer than MIN_EFFECTIVE_BLOCKS independent horizon blocks or no locked test period, no result can
exceed RESEARCH_ONLY / INSUFFICIENT_HISTORY, whatever the statistics say."""
from __future__ import annotations

import hashlib
import json
import math
import warnings
from pathlib import Path

import numpy as np

from . import costs as C
from .hindcast import (EMBARGO, EVIDENCE_GRADE, FEATURES, MIN_EFFECTIVE_BLOCKS, MIN_TRADED_VALUE_INR, MIN_TRAIN_ORIGINS, TOP_K, TRACK_A_MODELS, AsOfView, Data, Ledger, _break_mask, effective_blocks,
                       conservative_p, features, hac_mean, logit_fit_predict, non_overlap_test, p_one_sided, predict_scores, rank_features, spearman, training_set, weekly_origins)
from .research import holm

HORIZONS = (5, 20, 60)
CAPITAL_INR = 1_000_000.0


def _realised(data: Data, i: int, h: int):
    """Outcomes of origin i (realised labels; computed from the full panel for scoring, never fed back into any prediction; in this retrospective run both are produced in one pass, so the ledger does NOT prove predictions preceded outcomes): statistical cc and executable-proxy oc labels (different quantities)."""
    c, o = data.close, data.open
    with np.errstate(invalid="ignore", divide="ignore"):
        cc = c[:, i + 1 + h] / c[:, i + 1] - 1.0
        oc = c[:, i + h] / o[:, i + 1] - 1.0
    brk = _break_mask(c, i + 1, i + 1 + h)
    return np.where(brk, np.nan, cc), np.where(brk, np.nan, oc)


def verdict(blocks: int, locked_possible: bool, n_origins: int) -> tuple[str, str]:
    if n_origins == 0:
        return "NOT_EVALUABLE", "no test origin has both enough matured training origins and a mature outcome"
    if blocks < MIN_EFFECTIVE_BLOCKS:
        return "INSUFFICIENT_HISTORY", f"{blocks} independent {{h}}-session blocks; at least {MIN_EFFECTIVE_BLOCKS} are required before any statement beyond RESEARCH_ONLY"
    if not locked_possible:
        return "RESEARCH_ONLY", "no locked test period can be reserved from this history"
    return "RESEARCH_ONLY", "evaluated"


def run(data: Data, out_dir: Path, *, scan_ref: str = "") -> dict:
    out_dir = Path(out_dir)
    if (out_dir / "predictions.ndjson").exists() or (out_dir / "outcomes.ndjson").exists():
        raise FileExistsError("this run directory already holds ledgers; every run writes a fresh directory so records are never duplicated or mixed")
    out_dir.mkdir(parents=True, exist_ok=False)
    if not PREREG_SHA:
        raise ValueError("load_prereg_sha() must be called first: every record carries the pre-registration hash")
    pred_ledger, out_ledger = Ledger(out_dir / "predictions.ndjson"), Ledger(out_dir / "outcomes.ndjson")
    origins = weekly_origins(data.dates)
    last = len(data.dates) - 1
    scores_store: dict[tuple[str, int, int], tuple[np.ndarray, np.ndarray]] = {}
    results: dict = {"schema": "TR_HINDCAST_RESULTS_V1", "evidence_grade": EVIDENCE_GRADE, "universe_label": "CURRENT_SURVIVOR_CONDITIONED", "scan_ref": scan_ref,
                     "sessions": len(data.dates), "first_session": data.dates[0], "last_session": data.dates[-1], "securities": len(data.tickers), "weekly_origins_total": len(origins),
                     "benchmark": "UNIVERSE_RELATIVE (Nifty 500 TRI unavailable); rank skill is unaffected by a common benchmark", "locked_test": "IMPOSSIBLE (about one year of history in total)", "horizons": {}}
    ic_family: list[tuple[str, int, list[float]]] = []
    for h in HORIZONS:
        test = [i for i in origins if i + 1 + h <= last and sum(1 for j in origins if j + 1 + h + EMBARGO <= i) >= MIN_TRAIN_ORIGINS]
        hr: dict = {"horizon_sessions": h, "test_origins": [data.dates[i] for i in test], "n_origins": len(test)}
        if not test:
            hr["state"], hr["reason"] = verdict(0, False, 0)
            hr["train_origins_available_at_last_possible_origin"] = sum(1 for j in origins if j + 1 + h + EMBARGO <= max([i for i in origins if i + 1 + h <= last] or [0]))
            results["horizons"][f"H{h}"] = hr
            continue
        per_model: dict[str, list[float | None]] = {m: [] for m in TRACK_A_MODELS}
        per_model_oc: dict[str, list[float | None]] = {m: [] for m in TRACK_A_MODELS}
        brier: dict[str, list[float]] = {"BASE_RATE": [], "LOGIT_RIDGE": []}
        calib: list[tuple[float, float]] = []
        cohort_sizes, excluded = [], []
        for i in test:
            view = AsOfView(data, i)
            X, tv = features(view)
            Xr = rank_features(X)
            elig = ~np.isnan(Xr).any(axis=1)
            tX, ty, _tdates = training_set(view, origins, h)
            tXb, tyb, _ = training_set(view, origins, h, want_binary=True)
            cc, oc = _realised(data, i, h)
            cohort_sizes.append(int(elig.sum()))
            excluded.append({"origin": data.dates[i], "missing_or_short_window": int((~elig).sum()), "label_unavailable": int((elig & np.isnan(cc)).sum())})
            for m in TRACK_A_MODELS:
                s = predict_scores(m, view, Xr, tX, ty, i)
                if s is None:
                    per_model[m].append(None)
                    continue
                scores_store[(m, h, i)] = (s, tv)
                a, b = spearman(np.where(elig, s, np.nan), cc), spearman(np.where(elig, s, np.nan), oc)
                per_model[m].append(a)
                per_model_oc[m].append(b)
                keep = np.where(elig & ~np.isnan(s))[0]
                pid = pred_ledger.append({"kind": "PREDICTION", "evidence_grade": EVIDENCE_GRADE, "model": m, "horizon": h, "target": "TRACK_A_RANK_OF_UNIVERSE_RELATIVE_CC_RETURN", "origin_session": data.dates[i],
                                          "information_cutoff_session": data.dates[i], "train_origins": len(_tdates), "tickers": [data.tickers[k] for k in keep], "scores": [round(float(s[k]), 6) for k in keep], "prereg": PREREG_SHA})
                out_ledger.append({"kind": "OUTCOME", "prediction_chain": pid, "model": m, "horizon": h, "origin_session": data.dates[i], "labels": "cc=close(t+1)->close(t+1+h); oc=open(t+1)->close(t+h)",
                                   "rank_ic_cc": a, "rank_ic_oc": b, "n": int(len(keep))})
            # Track B: own forward return sign
            if tXb is not None:
                base = float(tyb.mean())
                p = logit_fit_predict(tXb, tyb, Xr)
                y = np.where(np.isnan(cc), np.nan, (cc > 0).astype(float))
                ok = elig & ~np.isnan(y) & ~np.isnan(p)
                if ok.sum() >= 30:
                    brier["BASE_RATE"].append(float(np.mean((base - y[ok]) ** 2)))
                    brier["LOGIT_RIDGE"].append(float(np.mean((p[ok] - y[ok]) ** 2)))
                    calib.append((float(p[ok].mean()), float(y[ok].mean())))
                    pred_ledger.append({"kind": "PREDICTION", "evidence_grade": EVIDENCE_GRADE, "model": "LOGIT_RIDGE", "horizon": h, "target": "TRACK_B_P_OWN_RETURN_POSITIVE", "origin_session": data.dates[i],
                                        "information_cutoff_session": data.dates[i], "base_rate_train": round(base, 6), "tickers": [data.tickers[k] for k in np.where(ok)[0]], "scores": [round(float(p[k]), 6) for k in np.where(ok)[0]], "prereg": PREREG_SHA})
        lag = max(1, math.ceil(h / 5) - 1)
        blocks = effective_blocks(test[0], test[-1], h)
        state, why = verdict(blocks, False, len(test))
        hr.update({"test_origins_count": len(test), "mean_cohort_size": float(np.mean(cohort_sizes)), "effective_blocks": blocks, "hac_lag_origins": lag, "state": state, "reason": why.replace("{h}", str(h)),
                   "exclusions_per_origin": excluded, "track_a": {}, "track_b": {}})
        for m, series in per_model.items():
            xs = [x for x in series if x is not None]
            if not xs:
                continue
            if len(xs) != len(test):
                raise RuntimeError(f"{m} H{h}: the IC series has gaps; it would distort the HAC lag and the paired differences")
            mean, se, t = hac_mean(xs, lag)
            hr["track_a"][m] = {"n_origins": len(xs), "mean_rank_ic": mean, "hac_se": se, "t": t, "p_one_sided": p_one_sided(t, len(xs) - 1), "mean_rank_ic_exec_label": float(np.mean([x for x in per_model_oc[m] if x is not None])) if per_model_oc[m] else None,
                                "positive_fraction": float(np.mean([x > 0 for x in xs])), "non_overlapping_origins": non_overlap_test(xs, test, h), "p_conservative": conservative_p(xs, test, h, lag)}
            ic_family.append((m, h, xs, test, blocks))
            if m != "MOM63" and "MOM63" in per_model and len(per_model["MOM63"]) == len(series):
                diffs = [a - b for a, b in zip(series, per_model["MOM63"]) if a is not None and b is not None]
                dm, dse, dt = hac_mean(diffs, lag)
                hr["track_a"][m]["paired_vs_MOM63"] = {"mean_diff": dm, "hac_se": dse, "t": dt}
        if brier["BASE_RATE"]:
            d = [a - b for a, b in zip(brier["BASE_RATE"], brier["LOGIT_RIDGE"])]
            dm, dse, dt = hac_mean(d, lag)
            hr["track_b"] = {"n_origins": len(d), "mean_brier_base_rate": float(np.mean(brier["BASE_RATE"])), "mean_brier_logit": float(np.mean(brier["LOGIT_RIDGE"])),
                             "brier_skill_vs_base_rate": 1.0 - float(np.mean(brier["LOGIT_RIDGE"])) / float(np.mean(brier["BASE_RATE"])), "paired_brier_diff_base_minus_logit": {"mean": dm, "hac_se": dse, "t": dt},
                             "mean_predicted_vs_realised_frequency": {"predicted": float(np.mean([a for a, _ in calib])), "realised": float(np.mean([b for _, b in calib]))},
                             "state": "INSUFFICIENT_HISTORY" if blocks < MIN_EFFECTIVE_BLOCKS else "RESEARCH_ONLY",
                             "note": "stocks on one date share the market move: the effective sample is dates/blocks, not rows; a probability from this model must not be displayed"}
        results["horizons"][f"H{h}"] = hr
    # Holm over the FULL family, on the conservative p (max of HAC and worst thinned p). Counted as p=1 (can only make the adjustment stricter): the unevaluable cells (H60 and any other horizon without origins) and
    # the earlier same-data price-family ledger (docs/RESEARCH_LEDGER_20261111.md: 18 tests on the same panel and similar signals). A p is released only if the horizon has MIN_EFFECTIVE_BLOCKS blocks.
    unevaluable = sum(len(TRACK_A_MODELS) for h in HORIZONS if not results["horizons"][f"H{h}"].get("track_a"))
    PRIOR_LOOKS = 18
    rows = [(m, h, conservative_p(xs, idx, h, max(1, math.ceil(h / 5) - 1)), blocks) for m, h, xs, idx, blocks in ic_family]
    valid = [(m, h, p, bl) for m, h, p, bl in rows if p is not None]
    total = len(valid) + (len(rows) - len(valid)) + unevaluable + PRIOR_LOOKS
    adj = holm([p for _, _, p, _ in valid] + [1.0] * (total - len(valid)))[: len(valid)] if valid else []
    results["multiple_testing"] = {"family_size": total, "executed_tests": len(rows), "unevaluable_counted_as_p1": unevaluable, "prior_looks_counted_as_p1": PRIOR_LOOKS,
                                   "p_used": "max(HAC one-sided p, worst thinned non-overlapping p)",
                                   "holm_adjusted": {f"H{h}/{m}": (a if bl >= MIN_EFFECTIVE_BLOCKS else None) for (m, h, _, bl), a in zip(valid, adj)},
                                   "withheld_for_too_few_blocks": [f"H{h}/{m}" for m, h, _, bl in valid if bl < MIN_EFFECTIVE_BLOCKS]}
    results["negative_controls"] = _controls(results)
    results["economics"] = _economics(data, origins, scores_store, last)
    results["ledgers"] = {"predictions": {"file": "predictions.ndjson", "records": pred_ledger.count, "head_sha256": pred_ledger.head}, "outcomes": {"file": "outcomes.ndjson", "records": out_ledger.count, "head_sha256": out_ledger.head}}
    results["preregistration_sha256"] = PREREG_SHA
    results["amendments_sha256"] = AMEND_SHA
    results["overall_state"] = _overall(results)
    (out_dir / "historical-results.json").write_text(json.dumps(results, indent=1, sort_keys=True, default=_jd, allow_nan=False), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summarise(results), indent=1, sort_keys=True, default=_jd, allow_nan=False), encoding="utf-8")
    return results


def summarise(r: dict) -> dict:
    """Aggregate-only view for the Forecasts page: no per-security prediction ever leaves the ledger."""
    hz = {}
    for hid, h in r["horizons"].items():
        ta = h.get("track_a") or {}
        hz[hid] = {"state": h.get("state"), "reason": h.get("reason"), "origins": h.get("n_origins"), "effective_blocks": h.get("effective_blocks"), "mean_cohort": h.get("mean_cohort_size"),
                   "models": [{"model": m, "mean_rank_ic": v["mean_rank_ic"], "hac_t": v["t"], "p_thinned_median": (v.get("non_overlapping_origins") or {}).get("median_p"),
                               "holm_p": (r["multiple_testing"]["holm_adjusted"] or {}).get(f"{hid}/{m}")} for m, v in sorted(ta.items())],
                   "track_b": {k: (h.get("track_b") or {}).get(k) for k in ("brier_skill_vs_base_rate", "mean_predicted_vs_realised_frequency", "state")} if h.get("track_b") else None}
    return {"schema": "TR_HINDCAST_SUMMARY_V1", "evidence_grade": r["evidence_grade"], "universe": r["universe_label"], "sessions": r["sessions"], "securities": r["securities"], "first_session": r["first_session"],
            "last_session": r["last_session"], "locked_test": r["locked_test"], "benchmark": r["benchmark"], "overall": r["overall_state"], "family_size": r["multiple_testing"]["family_size"], "horizons": hz,
            "preregistration_sha256": r["preregistration_sha256"], "ledger_heads": {k: v["head_sha256"] for k, v in r["ledgers"].items()},
            "economics": {"state": r["economics"].get("state"), "periods": r["economics"].get("periods"), "note": r["economics"].get("note")}}


def _jd(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    raise TypeError(type(o))


def _controls(r: dict) -> dict:
    out = {}
    for hid, hr in r["horizons"].items():
        ta = hr.get("track_a") or {}
        out[hid] = {m: {"mean_rank_ic": ta[m]["mean_rank_ic"], "t": ta[m]["t"]} for m in ("RANDOM_CONTROL", "ELASTICNET_SHUFFLED") if m in ta}
    return out


def _overall(r: dict) -> dict:
    """Derived, not hard-coded: without a reservable locked test period nothing may be reported as a valid forecast, whatever the statistics say."""
    states = {hid: hr.get("state") for hid, hr in r["horizons"].items()}
    locked = not str(r.get("locked_test", "")).startswith("IMPOSSIBLE")
    ok = locked and all(v == "RESEARCH_ONLY" for v in states.values() if v != "NOT_EVALUABLE")
    return {"track_a": "RESEARCH_ONLY" if ok else "NO_VALID_FORECAST", "track_b": "NO_VALID_FORECAST", "horizon_states": states,
            "reason": "history is about one year: too few independent horizon blocks, no reservable locked test, no true benchmark TRI, a current-survivor universe (which can bias momentum results upward), and the frozen v1 baseline cannot be recomputed as-of; "
                      "every number here is exploratory and may not be shown as a forecast", "allowed_status": "RESEARCH_ONLY"}


def rebalance_schedule(test: list[int], h: int, last: int) -> list[int]:
    """Rebalance on ACTUAL origins (scores exist only there): the first test origin, then the first origin at least h sessions later, and so on, while the whole period open(i+1) -> open(i+1+h) lies inside the data."""
    sched, nxt = [], None
    for i in test:
        if nxt is not None and i < nxt:
            continue
        if i + 1 + h > last:
            break
        sched.append(i)
        nxt = i + h
    return sched


def _economics(data: Data, origins: list[int], store: dict, last: int, h: int = 20) -> dict:
    """Mechanics of the pre-registered long-only simulation (as amended: trades at open(t+1), periods open->open). Costs on ACTUAL executed deltas, including the final liquidation. Few periods: mechanics only."""
    test = [i for i in origins if (("MOM63", h, i) in store)]
    sched = rebalance_schedule(test, h, last)
    if not sched:
        return {"state": "NOT_EVALUABLE", "reason": "no complete rebalance period"}
    models = ("MOM63", "MOM126_21", "RIDGE_RANK", "ELASTICNET_RANK", "RANDOM_CONTROL")
    out: dict = {"state": "RESEARCH_ONLY", "rebalance_origins": [data.dates[i] for i in sched], "periods": len(sched), "capital_inr": CAPITAL_INR,
                 "entry_exit": "trade at open(t+1); period = open(t+1) -> open(t+1+H); everything is sold at the final period end (exit costs included); no leverage or shorting",
                 "note": "very few periods: no Sharpe, drawdown or significance is computed. EW_UNIVERSE is a GROSS (zero-cost) research reference, so a comparison with a net result is cost-asymmetric by construction.", "by_scenario": {}}
    for sc_id, sc in C.SCENARIOS.items():
        for k in (10, 20, 30):
            for m in models + ("EW_UNIVERSE",):
                out["by_scenario"].setdefault(f"{sc_id}/K{k}", {})[m] = _simulate(data, store, sched, m, sc, k, h)
    return out


def _simulate(data: Data, store, sched: list[int], model: str, sc: C.CostScenario, k: int, h: int, ew_costs: bool = False) -> dict:
    o = data.open
    ew = model == "EW_UNIVERSE"
    free = ew and not ew_costs                    # the equal-weight reference is GROSS unless ew_costs is set (then it pays the same costs on its actual trades)
    held: dict[int, float] = {}            # security index -> current rupee value
    cash = CAPITAL_INR
    cost_total, traded_total, unfilled, unavailable = 0.0, 0.0, 0, 0
    period_ret = []
    for p, i in enumerate(sched):
        e = i + 1
        d = data.dates[e]
        s, tv = store[("MOM63" if ew else model, h, i)]
        liquid = np.where(~np.isnan(s) & (tv >= MIN_TRADED_VALUE_INR))[0]          # no filter on the t+1 open: whether a name can be filled is only discovered at t+1
        pick = list(liquid) if ew else list(liquid[np.argsort(-s[liquid], kind="stable")][:k])
        start_equity = cash + sum(held.values())
        tradable = lambda j: not np.isnan(o[j, e])                                  # noqa: E731
        target = {j: start_equity / (len(pick) if ew else k) for j in pick}
        sells = {j: v - target.get(j, 0.0) for j, v in held.items() if v > target.get(j, 0.0) and tradable(j)}
        for j, v in sells.items():
            held[j] -= v
            cash += v
            if held[j] <= 1e-9:
                held.pop(j)
        buys = {}
        for j, tgt in target.items():
            if tgt > held.get(j, 0.0):
                if tradable(j):
                    buys[j] = tgt - held.get(j, 0.0)
                else:
                    unfilled += 1
        sell_fee = 0.0 if free else C.rebalance_cost_inr(sc, d, {}, {str(j): v for j, v in sells.items()})
        cash -= sell_fee
        scale = 1.0
        total_b = sum(buys.values())
        if total_b > 0 and not free:                                                   # buy fees are proportional to value, so the affordable fraction is exact: no implicit borrowing
            f = C.rebalance_cost_inr(sc, d, {str(j): v for j, v in buys.items()}, {}) / total_b
            scale = min(1.0, max(0.0, cash) / (total_b * (1.0 + f)))
        elif total_b > 0:
            scale = min(1.0, max(0.0, cash) / total_b)
        buys = {j: v * scale for j, v in buys.items()}
        buy_fee = 0.0 if free else C.rebalance_cost_inr(sc, d, {str(j): v for j, v in buys.items()}, {})
        for j, v in buys.items():
            held[j] = held.get(j, 0.0) + v
            cash -= v
        cash -= buy_fee
        cost_total += sell_fee + buy_fee
        traded_total += sum(sells.values()) + sum(buys.values())
        end = i + 1 + h
        for j in list(held):
            with np.errstate(invalid="ignore", divide="ignore"):
                r = o[j, end] / o[j, e] - 1.0
            if np.isnan(r):
                unavailable += 1
                r = 0.0
            held[j] *= 1.0 + r
        period_ret.append((cash + sum(held.values())) / start_equity - 1.0)           # NET of this period's own trading costs
    # terminal liquidation at the last period end: exit costs are part of the result
    if held and not free:
        d = data.dates[sched[-1] + 1 + h]
        fee = C.rebalance_cost_inr(sc, d, {}, {str(j): v for j, v in held.items()})
        cost_total += fee
        traded_total += sum(held.values())
        cash += sum(held.values()) - fee
        held = {}
    final = cash + sum(held.values())
    return {"net_total_return": final / CAPITAL_INR - 1.0, "basis": "gross (no costs)" if free else "net of all costs including final liquidation", "period_returns": [round(x, 6) for x in period_ret],
            "costs_inr": round(cost_total, 2), "traded_value_inr": round(traded_total, 2), "turnover_x_capital": traded_total / CAPITAL_INR, "unfilled_buys": unfilled, "unavailable_period_returns": unavailable,
            "final_cash_inr": round(cash, 2)}


PREREG_SHA = ""
AMEND_SHA = ""


def load_prereg_sha(path: Path) -> str:
    global PREREG_SHA, AMEND_SHA
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    body = {k: v for k, v in d.items() if k != "sha256_of_body_without_hash"}
    calc = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if calc != d.get("sha256_of_body_without_hash"):
        raise ValueError("preregistration file does not match its recorded hash")
    PREREG_SHA = calc
    am = Path(path).with_name("preregistration-amendments.json")
    AMEND_SHA = hashlib.sha256(am.read_bytes()).hexdigest() if am.is_file() else ""
    return PREREG_SHA
