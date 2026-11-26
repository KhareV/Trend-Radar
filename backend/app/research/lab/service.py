"""P16 experiment lifecycle: register -> lock -> search (train/validation walk-forward) -> select -> single-use held-out test, with validity recomputed on every read.

Nothing is fitted on the test window: during the search the realized world has a ceiling below it (an access above the ceiling is an error), the selection is recorded before the
test exists, and the registry refuses a second test, a trial after the selection and a selection after the test.
"""
from __future__ import annotations

import csv
import io
import json
import itertools
import math
import time
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

from app.data.rights import Decision, Operation, RightsRegistry
from app.research import replay
from app.research.archive import ArchiveStore
from app.research.archive_contracts import ArchiveError, digest_json, iso_instant
from app.research.lab import signals, stats, walkforward as wf
from app.research.lab.contracts import CLAIMS, ENGINE_VERSION, GRID_KEYS, LAB_API, LIMITATIONS, MAX_REBALANCES, MAX_TRIALS, STATS_VERSION, ExperimentSpec, LabError, canonical_spec, spec_hash
from app.research.lab.evaluate import Evaluator
from app.research.lab.pit import LabData
from app.research.lab.registry import LabStore

SEARCH_BUDGET_SECONDS = 90.0
FOREIGN_SPEC_VERSIONS = ("P17_SPEC_V1", "P18_SPEC_V1")            # experiment types that share this registry but are never served as P16 experiments
SHARED_LEDGER_ENGINES = ("P17_EVENT_ENGINE_V1", "P18_CANDIDATE_ENGINE_V1")


def runtime_provenance() -> dict:
    import importlib.metadata
    import platform
    versions = {name: importlib.metadata.version(name) for name in ("numpy", "pandas", "scipy", "sqlalchemy", "pydantic")}
    versions["python"] = platform.python_version()
    return versions


def code_hash() -> str:
    """Fresh source+runtime binding on every use; no process cache hides edits."""
    import importlib.metadata
    root = Path(__file__).resolve().parents[2]
    files = sorted(root.rglob("*.py"))
    dependencies = runtime_provenance()
    payload = b"".join(p.relative_to(root).as_posix().encode() + b"\0" + p.read_bytes() + b"\0" for p in files)
    for name in ("requirements.txt", "constraints-py312-verified.txt"):
        path = root.parent / name
        if path.exists(): payload += name.encode() + b"\0" + path.read_bytes()
    return sha256(payload + digest_json(dependencies).encode()).hexdigest()


def trial_id(params: dict) -> str:
    return "t_" + digest_json(params)[:16]


def expand_grid(grid: dict[str, list]) -> list[dict]:
    keys = sorted(grid)
    if math.prod(len(grid[k]) for k in keys) > MAX_TRIALS:
        raise LabError("TOO_MANY_CONFIGURATIONS", 422, f"more than {MAX_TRIALS}")           # decided from the sizes, before anything is materialised
    out, seen = [], set()
    for combo in itertools.islice(itertools.product(*(grid[k] for k in keys)), MAX_TRIALS + 1):
        params = {k: (int(v) if k in GRID_KEYS else v) for k, v in zip(keys, combo)}
        tid = trial_id(params)
        if tid not in seen:                                                                # 2 and 2.0 are one configuration
            seen.add(tid)
            out.append(params)
    return out


def _source(spec: dict) -> tuple[str, dict]:
    if spec.get("spec_version") in FOREIGN_SPEC_VERSIONS: raise LabError("EXPERIMENT_TYPE_MISMATCH", 409)
    source, tree, _ = signals.validate(spec["signal"], params=set(spec["parameter_grid"]))
    return source, tree


def open_data(archive: ArchiveStore, spec: dict, registry: RightsRegistry | None = None) -> LabData:
    source, _ = _source(spec)
    return LabData(archive, archive_as_of=datetime.fromisoformat(spec["archive_as_of"].replace("Z", "+00:00")), universe_id=spec["universe_id"], benchmark_id=spec["benchmark_id"], signal_source=source,
                   saved_method_id=(spec.get("saved_method_id") or "legacy_v1") if source == "SAVED_GENERATION" else None, registry=registry)


def validate_spec(spec: ExperimentSpec) -> dict:
    try:
        source, tree, _ = signals.validate(spec.signal, params=set(spec.parameter_grid))                  # the vocabulary check comes before anything is hashed or expanded
        s = canonical_spec(spec)
        used = signals.referenced_params(tree)
        unknown = set(s["parameter_grid"]) - set(GRID_KEYS) - used
        if unknown:
            raise LabError("UNUSED_PARAMETER", 422, ",".join(sorted(unknown)))
        if source == "PIT_FACTORS" and s["saved_method_id"] is not None:
            raise LabError("SAVED_METHOD_WITH_PIT_SIGNAL", 422)
        if len(expand_grid(s["parameter_grid"])) > MAX_TRIALS:
            raise LabError("TOO_MANY_CONFIGURATIONS", 422, f"more than {MAX_TRIALS}")
        if s["rebalance"]["holding_horizon_sessions"] > s["split_plan"]["test_sessions"]:
            raise LabError("HORIZON_LONGER_THAN_TEST_WINDOW", 422)
        return s
    except (ValueError, OverflowError, TypeError, RecursionError) as exc:
        if isinstance(exc, LabError):
            raise
        raise LabError("INVALID_SPECIFICATION", 422, type(exc).__name__) from exc


def feasibility(archive: ArchiveStore, spec: dict, registry: RightsRegistry | None = None) -> dict:
    out: dict[str, Any] = {"status": "FEASIBLE", "reasons": [], "labels": [], "fingerprint": None, "checked_at": iso_instant(archive.clock())}
    try:
        data = open_data(archive, spec, registry)
    except (LabError, ArchiveError) as exc:
        out.update({"status": "BLOCKED", "reasons": [exc.code]})
        return out
    out["fingerprint"] = data.fingerprint()
    out["labels"] = data.labels()
    reasons = []
    for kind in replay.REQUIRED_KINDS + ("BENCHMARK_BARS",):
        if kind not in data.view.records:
            reasons.append(f"{kind}:{data.view.unavailable.get(kind, 'NO_DATASET')}")
    if spec["benchmark_id"] not in data.view.grouped("BENCHMARK_BARS", "listing_id"):
        reasons.append("BENCHMARK_NOT_IN_ARCHIVE")
    if _source(spec)[0] == "SAVED_GENERATION" and "SAVED_OBSERVATIONS" not in data.view.records:
        reasons.append(f"SAVED_OBSERVATIONS:{data.view.unavailable.get('SAVED_OBSERVATIONS', 'NO_DATASET')}")
    if not reasons:
        try:
            from datetime import date
            data.schedule(date.fromisoformat(spec["rebalance"]["start_date"]), date.fromisoformat(spec["rebalance"]["end_date"]))
        except LabError as exc:
            reasons.append(exc.code)
    if reasons:
        out.update({"status": "BLOCKED", "reasons": reasons})
    return out


def register(lab: LabStore, archive: ArchiveStore, spec: ExperimentSpec, registry: RightsRegistry | None = None) -> dict:
    s = validate_spec(spec)
    now = archive.clock()
    if spec.archive_as_of > now:
        raise LabError("ARCHIVE_AS_OF_IN_THE_FUTURE", 422)
    fe = feasibility(archive, s, registry)
    experiment_id, created = lab.register(spec_hash=spec_hash(spec), family=s["research_family"], spec=s, feasibility=fe)
    out = get(lab, archive, experiment_id, registry)
    out["already_registered"] = not created
    return out


def _event_study_locks(lab):
    return [r for r in lab.all_records("LOCK") if r["payload"].get("engine_version") in SHARED_LEDGER_ENGINES]

def _event_study_exposure(lab,exp,manifest):
    """P17-only integration: original P16-only exposure behavior is unchanged."""
    locks=_event_study_locks(lab)
    if not locks:return []
    from app.research.event_study.service import _pool,_pool_hits_test
    used={r['experiment_id'] for r in lab.all_records('TEST_STARTED')}
    mine=manifest['test_window'];out=[]
    for record in locks:
        other=record['experiment_id'];m=record['payload'];w=m['test_window'];reasons=[]
        if other==exp['experiment_id']:continue
        tag='P18' if m.get('engine_version')=='P18_CANDIDATE_ENGINE_V1' else 'P17'
        if _pool_hits_test(_pool(m),mine):reasons.append(f'RESERVED_{tag}_RESEARCH_POOL')
        if other in used and w['first']<=mine['last'] and mine['first']<=w['last']:reasons.append(f'CONSUMED_{tag}_TEST_WINDOW')
        if reasons:out.append({'experiment_id':other,'test_window':[w['first'],w['last']],'same_family':False,'reasons':reasons})
    return out

def _event_study_guard(lab,exp,manifest,*,testing=False):
    locks=_event_study_locks(lab)
    if not locks:return
    from app.research.event_study.service import _pool,_pool_hits_test
    for record in locks:
        other=record['payload']
        if _pool_hits_test(_pool(manifest),other['test_window']) or _pool_hits_test(_pool(other),manifest['test_window']):
            raise LabError('EVENT_STUDY_SPLIT_CONFLICT',409)
    if testing and _event_study_exposure(lab,exp,manifest):
        raise LabError('EVENT_STUDY_OOS_PREVIOUSLY_EXPOSED',409)


# ---------------------------------------------------------------------------------------------------------------- lock
def lock(lab: LabStore, archive: ArchiveStore, experiment_id: str, registry: RightsRegistry | None = None) -> dict:
    exp = lab.experiment(experiment_id)
    _source(exp["spec"])  # A P17 study cannot be read or mutated as a P16 experiment.
    if lab.records(experiment_id, "LOCK"):
        return get(lab, archive, experiment_id, registry)
    spec = exp["spec"]
    fe = feasibility(archive, spec, registry)
    if fe["status"] != "FEASIBLE":
        raise LabError("STUDY_BLOCKED", 422, ",".join(fe["reasons"]))
    if exp["feasibility"].get("fingerprint") and exp["feasibility"]["fingerprint"]["digest"] != fe["fingerprint"]["digest"]:
        raise LabError("ARCHIVE_CHANGED_SINCE_REGISTRATION", 409)
    data = open_data(archive, spec, registry)
    from datetime import date
    sched = data.schedule(date.fromisoformat(spec["rebalance"]["start_date"]), date.fromisoformat(spec["rebalance"]["end_date"]))
    ev = Evaluator(data, spec, sched)
    trials, rejected = [], []
    for params in expand_grid(spec["parameter_grid"]):
        try:
            resolved = ev.resolve(params)
            trials.append({"trial_id": trial_id(params), "params": params, "purge": ev.purge(resolved)})
        except LabError as exc:
            rejected.append({"trial_id": trial_id(params), "params": params, "reason": exc.code, "detail": exc.detail})
    if not trials:
        raise LabError("NO_VALID_CONFIGURATION", 422)
    plan = wf.build(len(sched), spec["split_plan"], purge_max=max(t["purge"] for t in trials))
    wf.check_chronology(plan)
    segments = [tuple(f[k]) for f in plan["folds"] for k in ("train", "validation")] + [tuple(plan["test"])]
    runnable = []
    for t in trials:
        resolved = ev.resolve(t["params"])
        grid = wf.decision_grid(len(sched), resolved["every_n_sessions"])
        short = [seg for seg in segments if len(wf.admissible(grid, seg, t["purge"])) < wf.MIN_REBALANCES]
        if short:
            rejected.append({"trial_id": t["trial_id"], "params": t["params"], "reason": "TOO_FEW_REBALANCES_IN_SEGMENT", "detail": f"segment {short[0][0]}..{short[0][1]}"})   # (including the held-out window)
        else:
            runnable.append(t)
    trials = runnable
    if not trials:
        raise LabError("NO_VALID_CONFIGURATION", 422)
    for d in range(len(sched) - 1):
        ev.cutoff(d)                                                           # every decision cutoff must precede the next open (an after-close, pre-open signal)
    manifest = {"experiment_id": experiment_id, "spec_hash": exp["spec_hash"], "engine_version": ENGINE_VERSION, "stats_version": STATS_VERSION, "api": LAB_API, "code_hash": code_hash(), "runtime": runtime_provenance(),
                "fingerprint": fe["fingerprint"], "labels": fe["labels"], "schedule": {"first": sched[0].date, "last": sched[-1].date, "sessions": len(sched), "digest": digest_json([x.date for x in sched]),
                                                                                       "calendar_basis": data.view.calendar_basis}, "plan": plan, "trials": trials, "rejected_at_lock": rejected,
                "test_window": {"first": sched[plan["test"][0]].date, "last": sched[plan["test"][1]].date, "status": "LOCKED_UNTOUCHED"}, "locked_at": iso_instant(archive.clock()),
                "family_experiments": len(lab.experiments(spec["research_family"],exclude_spec_version=FOREIGN_SPEC_VERSIONS))}
    with lab._lock():
        _event_study_guard(lab,exp,manifest)
        manifest["prior_test_exposure"] = _prior_exposure(lab, exp, manifest)
        manifest["manifest_hash"] = digest_json({k: v for k, v in manifest.items() if k not in ("locked_at", "family_experiments", "prior_test_exposure")})
        if data.rights_revoked():
            raise LabError("RIGHTS_REVOKED_DURING_LOCK", 403)
        try:
            lab.append_many(experiment_id, [("LOCK", "lock", manifest)] + [("TRIAL", r["trial_id"], {"trial_id": r["trial_id"], "status": "REJECTED", "params": r["params"], "reason": r["reason"], "detail": r["detail"]})
                                                                          for r in rejected])             # the lock and the configurations rejected at lock become durable together or not at all
        except LabError as exc:
            if exc.code != "RECORD_ALREADY_EXISTS":
                raise
    return get(lab, archive, experiment_id, registry)


def _prior_exposure(lab: LabStore, exp: dict, manifest: dict) -> list[dict]:
    """Held-out windows are single-use per experiment, but a researcher can register a variant afterwards. Any consumed test of ANOTHER experiment on the same archive cohort (membership +
    security master) whose test window overlaps this one is disclosed, whatever its universe, benchmark, title or family label. Computed again at test time, when it matters most."""
    out = []
    mine = manifest["test_window"]
    cohort = manifest["fingerprint"].get("cohort_version")
    used = {r["experiment_id"]: r for kind in ("TEST_STARTED", "TEST") for r in lab.all_records(kind)}
    for r in used.values():
        other_id = r["experiment_id"]
        if other_id == exp["experiment_id"]:
            continue
        locks = lab.records(other_id, "LOCK")
        if not locks or locks[0]["payload"]["fingerprint"].get("cohort_version") != cohort:
            continue
        w = locks[0]["payload"]["test_window"]
        if w["first"] <= mine["last"] and mine["first"] <= w["last"]:
            out.append({"experiment_id": other_id, "test_window": [w["first"], w["last"]], "same_family": lab.experiment(other_id)["family"] == exp["family"]})
    seen={r['experiment_id'] for r in out}
    out.extend(r for r in _event_study_exposure(lab,exp,manifest) if r['experiment_id'] not in seen)
    return sorted(out, key=lambda x: x["experiment_id"])


# ---------------------------------------------------------------------------------------------------------------- evaluation helpers
def _run(ev: Evaluator, params: dict, seg: tuple[int, int], label: str) -> dict:
    if ev.spec["mode"] == "FACTOR_RESEARCH":
        return ev.factor_research(params, seg)
    return ev.simulation(params, seg, "SIGNAL", label=label)


def _compact(summary: dict, ev: Evaluator) -> dict:
    m = summary["metrics"]
    keep = ("mean_ic", "ic_count", "hit_rate", "independent_label_count", "overlap_factor") if summary["kind"] == "FACTOR_RESEARCH" else \
           ("total_return", "sharpe", "excess_total_return", "max_drawdown", "turnover", "hit_rate", "samples")
    out = {"primary": ev.primary(summary), "metrics": {k: m[k] for k in keep if k in m}, "segment": summary["segment"], "decision_counts": summary["decision_counts"]}
    return out


def _series(summary: dict, ev: Evaluator) -> dict[str, float]:
    """The dated series whose mean is the null of the PRIMARY metric, used by every p-value, the Holm/BH family and the Reality Check:
    MEAN_IC: dated IC; SHARPE: daily excess over risk-free; TOTAL_RETURN: log wealth growth; EXCESS_TOTAL_RETURN: log relative wealth with a complete benchmark window."""
    if summary["kind"] == "FACTOR_RESEARCH":
        return dict(zip(summary["ic_dates"], summary["ic_series"]))
    metric = ev.spec["primary_metric"]
    rf = (1.0 + ev.rule.risk_free_annual) ** (1.0 / 252) - 1.0
    out, bench = {}, summary["bench"]
    if metric == "EXCESS_TOTAL_RETURN" and any(v is None for v in bench):
        return {}  # a missing benchmark pair must not remove the loss that defines terminal relative wealth
    for i, (d, r) in enumerate(zip(summary["dates"], summary["returns"]), start=1):
        if metric == "EXCESS_TOTAL_RETURN":
            if bench[i] is None or bench[i - 1] is None:
                continue
            if r <= -1 or bench[i] <= 0 or bench[i - 1] <= 0:
                return {}  # ruin has no finite log-wealth mean; never clip or remove the loss
            out[d] = math.log1p(r) - math.log(bench[i] / bench[i - 1])
        else:
            if metric == "TOTAL_RETURN" and r <= -1:
                return {}
            out[d] = r - rf if metric == "SHARPE" else math.log1p(r)
    return out


NULLS = {"MEAN_IC": "mean information coefficient <= 0", "SHARPE": "mean daily excess return over the risk-free rate <= 0 (Sharpe ratio <= 0)", "TOTAL_RETURN": "mean log daily wealth growth <= 0 (geometric total-return null)",
         "EXCESS_TOTAL_RETURN": "mean log daily wealth relative to the benchmark <= 0"}


def _strip(summary: dict) -> dict:
    return {k: v for k, v in summary.items() if k not in ("returns", "dates", "bench")}


def _inference(ev: Evaluator, series: dict[str, float], p: dict, level: float = 0.95) -> dict:
    step = p["every_n_sessions"] if ev.spec["mode"] == "FACTOR_RESEARCH" else 1
    positions = {s.date: i // step for i, s in enumerate(ev.sched)}
    overlap = wf.overlap_factor(p["holding_horizon_sessions"], step) if ev.spec["mode"] == "FACTOR_RESEARCH" else 1
    return stats.gap_batch_inference({positions[d]: v for d, v in series.items()}, overlap=overlap, level=level, domain=ev.spec["uncertainty"].get("domain", "UNVERIFIED") if ev.data.view.refs and all(r["rights_mode"] == "SYNTHETIC_ONLY" for rows in ev.data.view.refs.values() for r in rows) else "UNVERIFIED")


def _pvalue(ev: Evaluator, series: dict[str, float], p: dict, block: int, u: dict, label: str) -> float | None:
    return _inference(ev, series, p, u["level"])["p_value"]


def _block(ev: Evaluator, n: int, plan: dict, params_list: list[dict]) -> int:
    if ev.spec["mode"] == "FACTOR_RESEARCH":
        base = max(wf.overlap_factor(p["holding_horizon_sessions"], p["every_n_sessions"]) for p in params_list)
    else:
        base = max(p["every_n_sessions"] for p in params_list)
    return max(base, math.ceil(max(n, 1) ** (1 / 3)))


def detail_report(ev: Evaluator, params: dict, seg: tuple[int, int], label: str) -> dict:
    """One window, fully reported: the strategy with its ledger, the three baselines, the seeded random controls and the uncertainty of the headline."""
    spec, u, nc = ev.spec, ev.spec["uncertainty"], ev.spec["negative_control"]
    seeds = [nc["seed"] + j for j in range(nc["draws"])]
    if spec["mode"] == "FACTOR_RESEARCH":
        res = ev.factor_research(params, seg, detail=True, control_seeds=seeds)
        primary = ev.primary(res)
        ctl = [v for v in res["control_mean_ics"].values() if v is not None]
        series = _series(res, ev)
        vals = [series[k] for k in sorted(series)]
        p = ev.resolve(params)
        block = _block(ev, len(vals), {}, [p])
        out = {"mode": "FACTOR_RESEARCH", "factor": {k: v for k, v in res.items() if k != "control_mean_ics"}, "uncertainty": {"p_value_primary_null": _pvalue(ev, series, p, block, u, "detail") if vals else None,
                                                                                                                              "primary_null_definition": "one-sided p-value of H0: " + NULLS["MEAN_IC"] + " - gap-separated batch-mean Student t; requires stationary short memory and at least 8 separated batches", "block_length": block, "series_n": len(vals)}}
    else:
        strat = ev.simulation(params, seg, "SIGNAL", label=label, detail=True)
        primary = ev.primary(strat)
        base = {"EQUAL_WEIGHT": ev.simulation(params, seg, "EQUAL_WEIGHT", label=label), "PRICE_MOMENTUM_126": ev.simulation(params, seg, "MOMENTUM", label=label)}
        ctl = []
        for sd in seeds:
            r = ev.simulation(params, seg, "RANDOM", seed=sd, label=label)
            v = ev.primary(r)
            if v is not None:
                ctl.append(v)
        series = _series(strat, ev)
        vals = [series[k] for k in sorted(series)]
        p = ev.resolve(params)
        block = _block(ev, len(vals), {}, [p])
        rets = strat["returns"]
        rf = ev.rule.risk_free_annual
        unc = {"block_length": block, "level": u["level"], "resamples": u["resamples"], "seed": u["seed"],
               "sharpe_interval": stats.exploratory_interval(stats.bootstrap_ci(rets, lambda x: stats.sharpe_value(x, rf), block=block, resamples=u["resamples"], seed=u["seed"], level=u["level"], label="sharpe")),
               "mean_daily_return_interval": _inference(ev, dict(zip(strat["dates"], rets)), p, u["level"]),
               "mean_daily_return_hac": stats.hac_mean(rets, max(0, params.get("every_n_sessions", ev.spec["rebalance"]["every_n_sessions"]) - 1)),
               "p_value_primary_null": _pvalue(ev, series, p, block, u, "detail") if vals else None,
               "primary_null_definition": "one-sided gap-batch Student t p-value of H0: " + NULLS[spec["primary_metric"]], "series_n": len(vals)}
        bench_curve = [{"session": c["session"], "equity": c["benchmark"]} for c in strat["curve"]]
        out = {"mode": "PAPER_SIMULATION", "strategy": _strip(strat), "baselines": {k: {"metrics": _lite(v["metrics"]), "segment": v["segment"], "params": v["params"], "decision_counts": v["decision_counts"]} for k, v in base.items()},
               "benchmark_buy_and_hold": {"definition": "the benchmark index held from the first feasible entry, no costs, not a tradable portfolio", "state": strat["benchmark_state"], "curve": bench_curve,
                                          "total_return": strat["metrics"]["benchmark_total_return"]}, "uncertainty": unc}
    infer = _inference(ev, series, p, u["level"]) if primary is not None else {"state": "UNDEFINED", "reason": "PRIMARY_METRIC_UNDEFINED", "p_value": None, "low": None, "high": None, "point": None, "method": "GAP_BATCH_STUDENT_T_V1"}
    out["uncertainty"]["primary_inference"] = infer
    out["uncertainty"]["p_value_primary_null"] = infer["p_value"]
    out["uncertainty"]["block_length"] = infer.get("block_length")
    k = len(ctl)
    out["negative_control"] = {"draws_requested": nc["draws"], "draws_defined": k, "seed_base": nc["seed"], "selector": "uniform random subset of the same eligible names, same N, same dates and costs" if spec["mode"] == "PAPER_SIMULATION"
                               else "the same realized outcomes ordered by a seeded pseudo-random score",
                               "primary_metric": spec["primary_metric"], "strategy_value": primary, "control_values": ctl,
                               "p_value_control_at_least_strategy": ((1 + sum(1 for v in ctl if primary is not None and v >= primary)) / (k + 1)) if k and primary is not None else None,
                               "note": "The share of seeded random draws that did at least as well as this one configuration. It is NOT adjusted for the many configurations tried (the multiple-testing block is) and is not a hypothesis test of any market."}
    out.update({"labels": [], "claims": dict(CLAIMS), "primary_value": primary, "label": label})
    return out


def _fit(payload: dict) -> dict:
    """A record must fit the store: if it does not, the ledgers (the bulky part) are dropped and the record says so, rather than wedging the experiment."""
    import json as _json
    if len(_json.dumps(payload, default=str)) <= 11 * 1024 * 1024:
        return payload
    def strip(x):
        if isinstance(x, dict):
            return {k: ({"truncated": True} if k == "ledger" else strip(v)) for k, v in x.items()}
        return x
    out = strip(payload)
    out["ledger_truncated_for_size"] = True
    return out


def _lite(m: dict) -> dict:
    keep = ("total_return", "sharpe", "max_drawdown", "excess_total_return", "turnover", "samples", "costs")
    return {k: m[k] for k in keep if k in m}


# ---------------------------------------------------------------------------------------------------------------- search and selection
def search(lab: LabStore, archive: ArchiveStore, experiment_id: str, registry: RightsRegistry | None = None, budget_seconds: float = SEARCH_BUDGET_SECONDS) -> dict:
    exp = lab.experiment(experiment_id)
    _source(exp["spec"])  # A P17 study cannot be read or mutated as a P16 experiment.
    locks = lab.records(experiment_id, "LOCK")
    if not locks:
        raise LabError("EXPERIMENT_NOT_LOCKED", 409)
    manifest = locks[0]["payload"]
    if lab.records(experiment_id, "SELECTION"):
        return get(lab, archive, experiment_id, registry)
    with lab._lock():
        _event_study_guard(lab,exp,manifest)
    spec = exp["spec"]
    reasons = _validity_reasons(archive, exp, manifest, registry)
    if reasons:
        raise LabError("EXPERIMENT_INVALIDATED", 409, ",".join(reasons))
    data = open_data(archive, spec, registry)
    from datetime import date
    sched = data.schedule(date.fromisoformat(spec["rebalance"]["start_date"]), date.fromisoformat(spec["rebalance"]["end_date"]))
    plan = manifest["plan"]
    data.ceiling = sched[plan["final_pool"][1]].date                                    # the held-out window is unreachable for the whole search
    ev = Evaluator(data, spec, sched)
    done = {r["key"] for r in lab.records(experiment_id, "TRIAL")}
    started = time.monotonic()
    pending = [t for t in manifest["trials"] if t["trial_id"] not in done]
    for t in pending:
        if time.monotonic() - started > budget_seconds:
            break
        rec = _trial(ev, t, plan)
        if data.rights_revoked():
            raise LabError("RIGHTS_REVOKED_DURING_SEARCH", 403)                                  # nothing computed after a revocation is persisted
        try:
            lab.append(experiment_id, "TRIAL", t["trial_id"], rec)
        except LabError as exc:
            if exc.code not in ("RECORD_ALREADY_EXISTS", "REGISTRY_ORDER_VIOLATION"):
                raise
            return get(lab, archive, experiment_id, registry)                                    # a concurrent search got there first
    done = {r["key"] for r in lab.records(experiment_id, "TRIAL")}
    if all(t["trial_id"] in done for t in manifest["trials"]):
        if data.rights_revoked():
            raise LabError("RIGHTS_REVOKED_DURING_SEARCH", 403)
        try:
            _select(lab, ev, exp, manifest, sched)
        except LabError as exc:
            if exc.code not in ("RECORD_ALREADY_EXISTS", "REGISTRY_ORDER_VIOLATION"):
                raise
    return get(lab, archive, experiment_id, registry)


def _trial(ev: Evaluator, t: dict, plan: dict) -> dict:
    folds, series = [], {}
    try:
        for f in plan["folds"]:
            tr = _run(ev, t["params"], tuple(f["train"]), t["trial_id"])
            folds.append({"fold_id": f["fold_id"], "train": _compact(tr, ev), "validation": {"primary": None, "metrics": {}, "reason": "VALIDATION_NOT_COMPLETED"}})
            va = _run(ev, t["params"], tuple(f["validation"]), t["trial_id"])
            series[f["fold_id"]] = _series(va, ev)
            folds[-1]["validation"] = _compact(va, ev)
    except LabError as exc:
        status = "REJECTED" if exc.code in ("PARAMETER_REJECTED", "TOO_FEW_REBALANCES_IN_SEGMENT", "INVALID_SIGNAL") else "FAILED"
        return {"trial_id": t["trial_id"], "status": status, "params": t["params"], "reason": exc.code, "detail": exc.detail, "folds": folds}
    except (ValueError, OverflowError, TypeError, ArithmeticError, KeyError) as exc:               # a configuration that cannot run is a recorded FAILURE, never a wedged experiment
        return {"trial_id": t["trial_id"], "status": "FAILED", "params": t["params"], "reason": "TRIAL_RUNTIME_ERROR", "detail": type(exc).__name__, "folds": folds}
    vals = [f["validation"]["primary"] for f in folds]
    score = stats.mean(vals) if all(v is not None for v in vals) else None
    return {"trial_id": t["trial_id"], "status": "COMPLETED", "params": t["params"], "folds": folds, "validation_score": score, "validation_undefined_folds": sum(v is None for v in vals),
            "pooled_validation_series": {d: v for fid in sorted(series) for d, v in sorted(series[fid].items())}}


def _select(lab: LabStore, ev: Evaluator, exp: dict, manifest: dict, sched) -> None:
    experiment_id = exp["experiment_id"]
    plan, spec, u = manifest["plan"], exp["spec"], exp["spec"]["uncertainty"]
    recs = {r["key"]: r["payload"] for r in lab.records(experiment_id, "TRIAL")}
    trials = [recs[t["trial_id"]] for t in manifest["trials"]] + [recs[k] for k in sorted(recs) if recs[k]["status"] == "REJECTED" and k not in {t["trial_id"] for t in manifest["trials"]}]
    completed = [t for t in trials if t["status"] == "COMPLETED"]
    scored = [t for t in completed if t["validation_score"] is not None]
    best = min(scored, key=lambda t: (-t["validation_score"], t["trial_id"])) if scored else None
    params_list = [ev.resolve(t["params"]) for t in completed] or [ev.resolve(manifest["trials"][0]["params"])]
    n_pool = max((len(t["pooled_validation_series"]) for t in completed), default=0)
    block = _block(ev, n_pool, plan, params_list)
    available_p: set[str] = set()
    pvals: dict[str, float] = {t["trial_id"]: 1.0 for t in trials}  # all attempted configurations count, even unavailable/failed
    for t in scored:
        series = t["pooled_validation_series"]
        vals = [series[d] for d in sorted(series)]
        pv = _pvalue(ev, series, ev.resolve(t["params"]), block, u, t["trial_id"])
        if pv is not None:
            pvals[t["trial_id"]] = pv
            available_p.add(t["trial_id"])
    holm_adj, bh_adj = stats.holm(pvals) if pvals else {}, stats.benjamini_yekutieli(pvals) if pvals else {}
    rc: dict[str, Any] = {"state": "INSUFFICIENT_SAMPLE", "p_value": None}
    if best is not None:
        keys = sorted(best["pooled_validation_series"])
        comparable = {t["trial_id"]: [t["pooled_validation_series"][d] for d in keys] for t in scored if sorted(t["pooled_validation_series"]) == keys}
        rc = stats.reality_check(comparable, block=block, resamples=u["resamples"], seed=u["seed"], focus=best["trial_id"])
        rc.update({"state": "UNAVAILABLE", "p_value": None, "reason": "EXPLORATORY_UNCALIBRATED_DEPENDENCE"})
        rc["selected_is_best_mean_candidate"] = rc.get("best_mean_candidate") == best["trial_id"]
        rc["note"] = "p_value is the snooping-adjusted p-value of the SELECTED candidate's mean statistic against the maximum over all compared candidates (White 2000)."
        if ev.spec["mode"] == "FACTOR_RESEARCH":
            rc["overlap_caveat"] = "bootstrap Reality Check is uncalibrated and its p-value is withheld; Holm/BY use qualified separated-batch means"
        rc["candidates_compared"] = len(comparable)
        rc["candidates_scored"] = len(scored)
        if len(comparable) < len(scored):
            rc["restriction"] = "REALITY_CHECK_RESTRICTED_TO_CANDIDATES_WITH_THE_SAME_DATED_SERIES"
    table = [{"trial_id": t["trial_id"], "params": t["params"], "status": t["status"], "validation_score": t.get("validation_score"), "p_value": pvals.get(t["trial_id"]) if t["trial_id"] in available_p else None, "holm_adjusted_p": holm_adj.get(t["trial_id"]) if t["trial_id"] in available_p else None,
              "bh_adjusted_q": bh_adj.get(t["trial_id"]) if t["trial_id"] in available_p else None, "reason": t.get("reason")} for t in trials]
    nested = []
    for fi, f in enumerate(plan["folds"]):
        tr_scores = [(t["folds"][fi]["train"]["primary"], t) for t in trials if len(t.get("folds", [])) > fi and t["folds"][fi]["train"]["primary"] is not None]
        if tr_scores:
            top = min(tr_scores, key=lambda x: (-x[0], x[1]["trial_id"]))[1]
            nested.append({"fold_id": f["fold_id"], "chosen_on_train": top["trial_id"], "train_value": top["folds"][fi]["train"]["primary"], "validation_value": top["folds"][fi]["validation"]["primary"]})
    stability: dict[str, Any] = {"state": "NO_SELECTION"}
    if best is not None:
        ranks = []
        for fi, f in enumerate(plan["folds"]):
            col = sorted(((t["folds"][fi]["validation"]["primary"], t["trial_id"]) for t in scored), key=lambda x: (-x[0], x[1]))
            ranks.append(1 + [tid for _, tid in col].index(best["trial_id"]))
        quart = max(1, math.ceil(0.25 * len(scored)))
        vals = [f["validation"]["primary"] for f in best["folds"]]
        stability = {"state": "AVAILABLE", "fold_ranks": ranks, "candidates": len(scored), "folds_in_top_quartile": sum(r <= quart for r in ranks), "fold_values": vals,
                     "fold_value_std": stats.sample_std(vals) if len(vals) > 1 else None, "median_candidate_validation_score": sorted(t["validation_score"] for t in scored)[len(scored) // 2],
                     "selected_minus_median_candidate": best["validation_score"] - sorted(t["validation_score"] for t in scored)[len(scored) // 2]}
    details = {}
    if best is not None:
        for f in plan["folds"]:
            details[f["fold_id"]] = detail_report(ev, best["params"], tuple(f["validation"]), f"{best['trial_id']}|{f['fold_id']}")
            details[f["fold_id"]]["labels"] = manifest["labels"]
    payload = {"selected": None if best is None else {"trial_id": best["trial_id"], "params": best["params"], "validation_score": best["validation_score"]}, "reason": None if best is not None else "NO_VALID_CANDIDATE",
               "rule": "highest mean validation primary metric across all folds; every fold must be defined; ties by trial id", "primary_metric": spec["primary_metric"], "trials_total": len(trials),
               "trials_completed": len(completed), "trials_failed": sum(t["status"] == "FAILED" for t in trials), "trials_rejected": sum(t["status"] == "REJECTED" for t in trials),
               "family_experiments": len(lab.experiments(spec["research_family"],exclude_spec_version=FOREIGN_SPEC_VERSIONS)), "table": table, "multiple_testing": {"pvalue_definition": "one-sided gap-batch Student t p-value of H0: " + NULLS[spec["primary_metric"]] + ", over dated validation sessions; gaps preserved; minimum 8 separated batches; unavailable trials count as p=1",
               "inference_domain": spec["uncertainty"].get("domain", "UNVERIFIED"), "available_inference_candidates": len(available_p), "family_size": len(pvals), "holm": "family-wise error rate (Holm-Bonferroni)", "benjamini_hochberg": "Benjamini-Yekutieli FDR under arbitrary dependence; field bh_adjusted_q retained for compatibility", "reality_check": rc, "block_length": block,
               "selected_p": pvals.get(best["trial_id"]) if best and best["trial_id"] in available_p else None, "selected_holm_p": holm_adj.get(best["trial_id"]) if best and best["trial_id"] in available_p else None, "selected_bh_q": bh_adj.get(best["trial_id"]) if best and best["trial_id"] in available_p else None},
               "nested_train_selected_validation": nested, "nested_mean_validation": stats.mean([n["validation_value"] for n in nested]) if len(nested) == len(plan["folds"]) and all(n["validation_value"] is not None for n in nested) else None, "stability": stability, "fold_details": details,
               "lock_manifest_hash": manifest["manifest_hash"], "labels": manifest["labels"], "claims": dict(CLAIMS)}
    if ev.data.rights_revoked():
        raise LabError("RIGHTS_REVOKED_DURING_SEARCH", 403)
    lab.append(experiment_id, "SELECTION", "selection", _fit(payload))


# ---------------------------------------------------------------------------------------------------------------- the held-out test
def run_test(lab: LabStore, archive: ArchiveStore, experiment_id: str, registry: RightsRegistry | None = None) -> dict:
    exp = lab.experiment(experiment_id)
    _source(exp["spec"])  # A P17 study cannot be read or mutated as a P16 experiment.
    existing = lab.records(experiment_id, "TEST")
    if existing:
        out = get(lab, archive, experiment_id, registry)
        out["test_already_evaluated"] = True
        return out
    sel = lab.records(experiment_id, "SELECTION")
    if not sel:
        raise LabError("NO_SELECTION_RECORDED", 409)
    selection = sel[0]["payload"]
    if selection["selected"] is None:
        raise LabError("TEST_NOT_RUN_NO_SELECTION", 409)
    manifest = lab.records(experiment_id, "LOCK")[0]["payload"]
    reasons = _validity_reasons(archive, exp, manifest, registry)
    if reasons:
        raise LabError("EXPERIMENT_INVALIDATED", 409, ",".join(reasons))                    # the single use is not consumed by an invalid run
    spec = exp["spec"]
    data = open_data(archive, spec, registry)
    from datetime import date
    sched = data.schedule(date.fromisoformat(spec["rebalance"]["start_date"]), date.fromisoformat(spec["rebalance"]["end_date"]))
    ev = Evaluator(data, spec, sched)
    seg = tuple(manifest["plan"]["test"])
    params = selection["selected"]["params"]
    with lab._lock():
        _event_study_guard(lab,exp,manifest,testing=True)
        if not lab.reserve_test(experiment_id):
            out = get(lab, archive, experiment_id, registry)
            out["test_already_evaluated"] = True
            return out
    try:
        report = detail_report(ev, params, seg, f"{selection['selected']['trial_id']}|TEST")
    except (LabError, ValueError, ArithmeticError, KeyError, TypeError) as exc:
        if data.rights_revoked():
            raise LabError("RIGHTS_REVOKED_DURING_TEST", 403) from exc
        # the single use is consumed by a test that could not complete: the failure is recorded, so a bad outcome cannot be quietly retried or hidden
        report = {"mode": spec["mode"], "status": "FAILED", "reason": exc.code if isinstance(exc, LabError) else "TEST_RUNTIME_ERROR", "detail": getattr(exc, "detail", None) or type(exc).__name__,
                  "primary_value": None, "claims": dict(CLAIMS), "negative_control": {"p_value_control_at_least_strategy": None}, "uncertainty": None}
    if data.rights_revoked():
        raise LabError("RIGHTS_REVOKED_DURING_TEST", 403)
    report["labels"] = manifest["labels"]
    report["selection_trial_id"] = selection["selected"]["trial_id"]
    report["lock_manifest_hash"] = manifest["manifest_hash"]
    report["prior_test_exposure"] = _prior_exposure(lab, exp, manifest)                    # at test time, inside the result hash
    report["result_hash"] = digest_json(report)
    try:
        lab.append(experiment_id, "TEST", "test", _fit(report))
    except LabError as exc:
        if exc.code != "RECORD_ALREADY_EXISTS":
            raise                                                                       # a concurrent request consumed the single use first: return what it stored
    out = get(lab, archive, experiment_id, registry)
    out["test_already_evaluated"] = False
    return out


# ---------------------------------------------------------------------------------------------------------------- validity
SOFT_REASONS = {"ARCHIVE_CHANGED", "DATASET_WITHDRAWN", "METHOD_CHANGED", "ENGINE_VERSION_CHANGED"}


def _validity_reasons(archive: ArchiveStore, exp: dict, manifest: dict | None, registry: RightsRegistry | None) -> list[str]:
    reasons = []
    reference = manifest["fingerprint"] if manifest else exp["feasibility"].get("fingerprint")
    try:
        archive.require_active()
        data = open_data(archive, exp["spec"], registry)
    except (LabError, ArchiveError) as exc:
        return [exc.code]                                                                  # not evaluable (inactive, tampered, disabled...) is never "valid" and never visible
    fp = data.fingerprint()
    if reference is not None and fp["digest"] != reference["digest"]:
        reasons.append("ARCHIVE_CHANGED")
    for w in fp["withheld"]:
        reasons.append(w["reason"])
    if fp["withdrawn"]:
        reasons.append("DATASET_WITHDRAWN")
    if manifest is not None:
        if manifest["code_hash"] != code_hash():
            reasons.append("METHOD_CHANGED")
        if manifest["engine_version"] != ENGINE_VERSION or manifest["stats_version"] != STATS_VERSION:
            reasons.append("ENGINE_VERSION_CHANGED")
    if data.rights_revoked():
        reasons.append("RIGHTS_BLOCKED")
    return sorted(set(reasons))


def validity(archive: ArchiveStore, exp: dict, manifest: dict | None, registry: RightsRegistry | None = None) -> dict:
    reasons = _validity_reasons(archive, exp, manifest, registry)
    advanced = None
    try:
        at = datetime.fromisoformat(exp["spec"]["archive_as_of"].replace("Z", "+00:00"))
        advanced = len(archive.datasets()) > len(archive.datasets(archive_as_of=at))
    except (ArchiveError, ValueError):
        pass
    blocked = any(r not in SOFT_REASONS for r in reasons)                                  # rights, corruption, an unreadable archive: nothing derived from the data is shown
    return {"status": "INVALIDATED" if reasons else "VALID", "reasons": reasons, "results_visible": not blocked, "archive_advanced_since_as_of": advanced,
            "meaning": "VALID: the datasets, rights and code that produced the results are unchanged. INVALIDATED: the results can no longer be reproduced as recorded."}


def current_release_allowed(archive: ArchiveStore, spec: dict, datasets: list[dict], registry: RightsRegistry | None = None, *, exporting: bool = False) -> bool:
    """Fresh metadata-only rights check AFTER assembling a response, using original locked dataset IDs."""
    try:
        archive.require_active()
        at = datetime.fromisoformat(spec["archive_as_of"].replace("Z", "+00:00"))
        rows = {r["dataset_id"]: r for r in archive.datasets(archive_as_of=at)}
        fresh = registry if registry is not None else replay.registry_provider()
        now = archive.clock()
        for d in datasets:
            row = rows.get(d["dataset_id"])
            if row is None or replay.rights_state(row, fresh, now): return False
            if exporting and (archive.current_status(d["dataset_id"]) != "COMMITTED" or any(row[k] != d[k] for k in ("content_hash", "manifest_hash"))): return False
            if exporting and row["rights_mode"] == "LICENSED":
                rights = json.loads(row["rights_json"])
                if fresh.decide(provider=rights.get("provider", row["provider"]), dataset=rights.get("dataset", ""), jurisdiction="IN", operation=Operation.REDISTRIBUTE, asset_field="historical_archive", at=now).decision != Decision.ALLOW: return False
        return True
    except (LabError, ArchiveError, ValueError, KeyError, TypeError):
        return False


def _locked_datasets(lab: LabStore, experiment_id: str) -> list[dict]:
    locks = lab.records(experiment_id, "LOCK")
    return locks[0]["payload"]["fingerprint"]["datasets"] if locks else []


def reproduce(lab: LabStore, archive: ArchiveStore, experiment_id: str, target: str, registry: RightsRegistry | None = None) -> dict:
    exp = lab.experiment(experiment_id)
    _source(exp["spec"])  # A P17 study cannot be read or mutated as a P16 experiment.
    manifest = lab.records(experiment_id, "LOCK")[0]["payload"] if lab.records(experiment_id, "LOCK") else None
    if manifest is None:
        raise LabError("EXPERIMENT_NOT_LOCKED", 409)
    reasons = _validity_reasons(archive, exp, manifest, registry)
    if reasons:
        return {"target": target, "reproducible": False, "match": False, "reasons": reasons}
    if target != "TEST":
        with lab._lock():
            _event_study_guard(lab,exp,manifest)
    spec = exp["spec"]
    data = open_data(archive, spec, registry)
    from datetime import date
    sched = data.schedule(date.fromisoformat(spec["rebalance"]["start_date"]), date.fromisoformat(spec["rebalance"]["end_date"]))
    ev = Evaluator(data, spec, sched)
    if target == "TEST":
        stored = lab.records(experiment_id, "TEST")
        if not stored:
            raise LabError("TEST_NOT_EVALUATED", 409)           # reproduction can never be the first look at the held-out window
        sel = lab.records(experiment_id, "SELECTION")[0]["payload"]["selected"]
        report = detail_report(ev, sel["params"], tuple(manifest["plan"]["test"]), f"{sel['trial_id']}|TEST")
        report["labels"] = manifest["labels"]
        report["selection_trial_id"] = sel["trial_id"]
        report["lock_manifest_hash"] = manifest["manifest_hash"]
        before = stored[0]["payload"]["result_hash"]
        report["prior_test_exposure"] = stored[0]["payload"].get("prior_test_exposure", [])             # (a fact about the moment of testing, replayed as recorded)
        report["result_hash"] = digest_json(report)
        if data.rights_revoked() or not current_release_allowed(archive, spec, manifest["fingerprint"]["datasets"], registry):
            return {"target": target, "reproducible": False, "match": False, "reasons": ["RIGHTS_BLOCKED"]}
        return {"target": target, "reproducible": True, "match": report["result_hash"] == before, "stored_hash": before, "recomputed_hash": report["result_hash"]}
    if target.startswith("t_"):
        rec = [r for r in lab.records(experiment_id, "TRIAL") if r["key"] == target]
        if not rec or rec[0]["payload"]["status"] != "COMPLETED":
            raise LabError("TRIAL_NOT_FOUND", 404)
        data.ceiling = sched[manifest["plan"]["final_pool"][1]].date
        ev = Evaluator(data, spec, sched)
        again = _trial(ev, {"trial_id": target, "params": rec[0]["payload"]["params"]}, manifest["plan"])
        a, b = digest_json({k: v for k, v in rec[0]["payload"].items()}), digest_json(again)
        if data.rights_revoked() or not current_release_allowed(archive, spec, manifest["fingerprint"]["datasets"], registry):
            return {"target": target, "reproducible": False, "match": False, "reasons": ["RIGHTS_BLOCKED"]}
        return {"target": target, "reproducible": True, "match": a == b, "stored_hash": a, "recomputed_hash": b}
    raise LabError("UNKNOWN_TARGET", 422)


# ---------------------------------------------------------------------------------------------------------------- views
def get(lab: LabStore, archive: ArchiveStore, experiment_id: str, registry: RightsRegistry | None = None, include_validity: bool = True) -> dict:
    exp = lab.experiment(experiment_id)
    _source(exp["spec"])  # A P17 study cannot be read or mutated as a P16 experiment.
    recs = lab.records(experiment_id)
    by: dict[str, list] = {}
    for r in recs:
        by.setdefault(r["kind"], []).append(r)
    manifest = by["LOCK"][0]["payload"] if "LOCK" in by else None
    if manifest is not None and manifest["spec_hash"] != exp["spec_hash"]:
        raise LabError("REGISTRY_RECORD_CORRUPT", 503, "lock does not belong to this specification")
    selection = by["SELECTION"][0]["payload"] if "SELECTION" in by else None
    test = by["TEST"][0]["payload"] if "TEST" in by else None
    trials = [r["payload"] for r in by.get("TRIAL", [])]
    for rec in (selection, test):
        if rec is not None and manifest is not None and rec.get("lock_manifest_hash") != manifest["manifest_hash"]:
            raise LabError("REGISTRY_RECORD_CORRUPT", 503, "record does not match the lock")
    expected = len(manifest["trials"]) + len(manifest["rejected_at_lock"]) if manifest else 0
    if test is not None:
        state = "TEST_EVALUATED"
    elif "TEST_STARTED" in by:
        state = "TEST_RESERVED"
    elif selection is not None:
        state = "SELECTED_NO_VALID_CANDIDATE" if selection["selected"] is None else "SELECTED_TEST_PENDING"
    elif manifest is not None:
        state = "SEARCH_INCOMPLETE" if trials else "LOCKED"
    else:
        state = "BLOCKED" if exp["feasibility"]["status"] != "FEASIBLE" else "REGISTERED"
    val = validity(archive, exp, manifest, registry) if include_validity else None
    visible = val is None or val["results_visible"]
    out = {"schema_version": LAB_API, "experiment_id": experiment_id, "spec_hash": exp["spec_hash"], "family": exp["family"], "created_at": exp["created_at"], "state": state, "spec": exp["spec"],
           "signal_ast_hash": signals.ast_hash(_source(exp["spec"])[1]), "feasibility": {k: v for k, v in exp["feasibility"].items() if k != "fingerprint"}, "validity": val,
           "labels": (manifest or {}).get("labels") or exp["feasibility"].get("labels", []), "claims": dict(CLAIMS), "limitations": list(LIMITATIONS),
           "manifest": None if manifest is None or not visible else {k: v for k, v in manifest.items() if k != "trials"} | {"trial_count": len(manifest["trials"])},
           "dataset_manifest": None if manifest is None or not visible else manifest["fingerprint"]["datasets"],
           "trials": [] if not visible else [{k: v for k, v in t.items() if k not in ("pooled_validation_series", "folds")} | ({"validation_score": t.get("validation_score")} if t["status"] == "COMPLETED" else {}) for t in trials],
           "trials_expected": expected, "trials_recorded": len(trials),
           "selection": selection if visible else None, "test": test if visible else None, "family_experiments": len(lab.experiments(exp["family"],exclude_spec_version=FOREIGN_SPEC_VERSIONS)),
           "test_status": "EVALUATED" if test or "TEST_STARTED" in by else (("PREVIOUSLY_EXPOSED_WINDOW" if manifest.get("prior_test_exposure") or _event_study_exposure(lab,exp,manifest) else "LOCKED_UNTOUCHED") if manifest else "NOT_LOCKED")}
    refs = manifest["fingerprint"]["datasets"] if manifest else (exp["feasibility"].get("fingerprint") or {}).get("datasets", [])
    if visible and not current_release_allowed(archive, exp["spec"], refs, registry):
        visible = False
        out.update({"manifest": None, "dataset_manifest": None, "trials": [], "selection": None, "test": None,
                    "validity": {**(val or {}), "status": "INVALIDATED", "reasons": ["RIGHTS_BLOCKED"], "results_visible": False}})
    if not visible:
        out["results_withheld"] = "RIGHTS_BLOCKED"
    return out


def list_experiments(lab: LabStore, family: str | None = None) -> dict:
    return {"schema_version": LAB_API, "experiments": lab.experiments(family,exclude_spec_version=FOREIGN_SPEC_VERSIONS)}


def compare(lab: LabStore, archive: ArchiveStore, ids: list[str], registry: RightsRegistry | None = None) -> dict:
    rows = []
    for i in ids:
        v = get(lab, archive, i, registry)
        sel, test = v["selection"], v["test"]
        s = v["spec"]
        headline = None
        if test is not None:
            headline = {"primary_metric": s["primary_metric"], "value": test.get("primary_value"), "negative_control_p": test["negative_control"]["p_value_control_at_least_strategy"],
                        "uncertainty": test.get("uncertainty")}
        rows.append({"experiment_id": i, "title": s["title"], "mode": s["mode"], "state": v["state"], "validity": None if v["validity"] is None else v["validity"]["status"], "labels": v["labels"],
                     "primary_metric": s["primary_metric"], "universe_id": s["universe_id"], "benchmark_id": s["benchmark_id"], "convention": s["execution"]["convention"], "cost_schedule": s["cost_model"]["schedule_label"],
                     "horizon": s["rebalance"]["holding_horizon_sessions"], "configurations_tried": None if sel is None else sel["trials_total"], "selected": None if sel is None else sel["selected"],
                     "selected_holm_p": None if sel is None else sel["multiple_testing"]["selected_holm_p"],
                     "reality_check_p_for_selected": None if sel is None else sel["multiple_testing"]["reality_check"].get("p_value"),
                     "test": headline, "family_experiments": v["family_experiments"], "archive_as_of": s["archive_as_of"], "cost_model": s["cost_model"], "initial_capital": s["execution"]["initial_capital"],
                     "hit_target": s["hit_target"], "test_window": None if v["manifest"] is None else [v["manifest"]["test_window"]["first"], v["manifest"]["test_window"]["last"]],
                     "prior_test_exposure": [] if test is None else test.get("prior_test_exposure", [])})
    if any(not current_release_allowed(archive, lab.experiment(i)["spec"], _locked_datasets(lab, i), registry) for i in ids):
        for row in rows:
            row.update({"validity": "INVALIDATED", "selected": None, "selected_holm_p": None, "reality_check_p_for_selected": None, "test": None, "test_window": None, "prior_test_exposure": []})
    keys = ("mode", "universe_id", "benchmark_id", "convention", "horizon", "primary_metric", "cost_schedule", "archive_as_of", "cost_model", "initial_capital", "hit_target", "test_window")
    differing = [k for k in keys if len({json.dumps(r[k], sort_keys=True) for r in rows}) > 1]
    return {"schema_version": LAB_API, "experiments": rows, "comparable": not differing, "differences": differing,
            "note": "Experiments that differ in mode, universe, benchmark, execution convention, horizon, metric or cost assumptions measure different things; compare them side by side, not as a ranking.",
            "claims": dict(CLAIMS)}


def export(lab: LabStore, archive: ArchiveStore, experiment_id: str, kind: str, registry: RightsRegistry | None = None) -> tuple[str, str]:
    """(content_type, body). A dataset obtained under a licence leaves only if the rights registry allows REDISTRIBUTE for it NOW; a synthetic fixture exports with its watermark."""
    v = get(lab, archive, experiment_id, registry)
    if v["validity"] is None or v["validity"]["status"] != "VALID":
        raise LabError("EXPORT_NOT_LICENSED" if v["validity"] and not v["validity"]["results_visible"] else "EXPORT_REFUSED_INVALIDATED", 403 if v["validity"] and not v["validity"]["results_visible"] else 409, "results withheld or not reproducible")
    manifest = v["manifest"]
    if v["test"] is None:
        raise LabError("NOTHING_TO_EXPORT", 409, "the held-out test has not been evaluated")
    reg = registry if registry is not None else replay.registry_provider()
    now = archive.clock()
    rows = {r["dataset_id"]: r for r in archive.datasets(archive_as_of=datetime.fromisoformat(v["spec"]["archive_as_of"].replace("Z", "+00:00")))}
    for d in (v["dataset_manifest"] or []):
        if d["rights_mode"] == "LICENSED":
            rights = json.loads(rows[d["dataset_id"]]["rights_json"]) if d["dataset_id"] in rows else {}
            decision = reg.decide(provider=rights.get("provider", d["provider"]), dataset=rights.get("dataset", ""), jurisdiction="IN", operation=Operation.REDISTRIBUTE, asset_field="historical_archive", at=now)
            if decision.decision != Decision.ALLOW:
                raise LabError("EXPORT_NOT_LICENSED", 403, f"{d['kind']}: {decision.reason}")
    mark = "SYNTHETIC_EXAMPLE" if "SYNTHETIC_EXAMPLE" in v["labels"] else "LICENSED_DATA_RESULT"
    if kind == "json":
        body = json.dumps({"watermark": mark, "experiment_id": experiment_id, "spec_hash": v["spec_hash"], "result_hash": v["test"]["result_hash"], "claims": v["claims"], "test": v["test"]}, sort_keys=True)
        if not current_release_allowed(archive, v["spec"], _locked_datasets(lab, experiment_id), registry, exporting=True): raise LabError("EXPORT_NOT_LICENSED", 403)
        return "application/json", body
    out = io.StringIO()
    w = csv.writer(out)
    cell = lambda x: ("'" + x) if isinstance(x, str) and x[:1] in ("=", "+", "-", "@", "\t", "\r") else x           # no cell may start a spreadsheet formula
    w.writerow(["watermark", "experiment_id", "result_hash", "kind", "order_id", "listing_id", "side", "qty", "price", "notional", "charges_total", "tax", "signal_known_at", "eligible_execution_at", "fill_time"])
    for fill in (v["test"].get("strategy") or {}).get("ledger", {}).get("fills", []):
        w.writerow([cell(x) for x in [mark, experiment_id, v["test"]["result_hash"], fill.get("kind"), fill["order_id"], fill["listing_id"], fill["side"], fill["qty"], fill["price"], fill["notional"],
                    (fill.get("charges") or {}).get("total", "0"), fill["tax"], fill.get("signal_known_at"), fill.get("eligible_execution_at"), fill["fill_time"]]])
    body = out.getvalue()
    if not current_release_allowed(archive, v["spec"], _locked_datasets(lab, experiment_id), registry, exporting=True): raise LabError("EXPORT_NOT_LICENSED", 403)
    return "text/csv", body
