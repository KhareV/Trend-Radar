"""P18 lifecycle over the P16 immutable registry and the P15 archive: register -> lock -> search (chronological walk-forward, every trial recorded) -> selection (sealed artifact, written
BEFORE the test exists) -> single-use locked test -> shadow monitoring / kill switch.

It never imports the event-study, AI or relationship packages unless an optional capability is explicitly requested and passes its gate (see capabilities.py), and it never touches a score,
a scan, ``legacy_v1`` or a ranking: candidate scores exist only inside this namespace.
"""
from __future__ import annotations

import csv
import io
import json
import math

from app.research.archive_contracts import digest_json
from app.research.candidates import capabilities, contracts as C, evaluation as E, models as M, monitor as OPS
from app.research.candidates.contracts import CandidateError, CandidateSpec, canonical_spec, coerce_spec, spec_hash
from app.research.candidates.observation import attestation
from app.research.lab import service as lab_service, stats, walkforward
from app.research.lab.contracts import LabError

API = C.API
PREFIX = C.FAMILY_PREFIX
MAX_STUDIES = 500
MAX_INFER_ROWS = 400


# ---------------------------------------------------------------------------------------------------------------- data access
def _open(archive, spec):
    from app.research.candidates.panel import Panel, load_data
    model = coerce_spec(spec)
    data = load_data(archive, model)
    if model.adoption.observation_domain != "UNVERIFIED" and not capabilities.all_synthetic(data.view.refs):
        raise CandidateError("CONTROLLED_OBSERVATION_REQUIRES_ALL_SYNTHETIC_INPUTS", 403)
    if model.optional_capabilities:
        capabilities.require(list(model.optional_capabilities), synthetic_only=capabilities.all_synthetic(data.view.refs), has_event_archive="EVENT_EVIDENCE" in data.view.refs)
    return data, Panel(data, model)


def _exp(lab, study_id):
    e = lab.experiment(study_id)
    if e["spec"].get("spec_version") != C.SPEC_VERSION:
        raise CandidateError("STUDY_NOT_FOUND", 404)
    # Verify the original stored canonical bytes, without adding new defaults
    # to an older spec. Source/runtime binding separately invalidates old locks.
    coerce_spec(e["spec"])
    if e["family"] != PREFIX + e["spec"]["research_family"] or digest_json(e["spec"]) != e["spec_hash"]:
        raise CandidateError("REGISTRY_STUDY_BINDING_INVALID", 503)
    return e


def _fingerprint(data):
    return {"archive": data.fingerprint()}


def _safe(archive, spec, manifest) -> list[str]:
    """Reasons the stored results may no longer be served: archive/rights/method changed since the lock. Recomputed on every read."""
    try:
        from app.research.candidates.panel import load_data
        d = load_data(archive, coerce_spec(spec))
        reasons = []
        if d.fingerprint()["digest"] != manifest["fingerprint"]["digest"]:
            reasons.append("ARCHIVE_CHANGED")
        if manifest["code_hash"] != lab_service.code_hash():
            reasons.append("METHOD_CHANGED")
        if d.rights_revoked() or not lab_service.current_release_allowed(archive, spec, manifest["fingerprint"]["datasets"]):
            reasons.append("RIGHTS_BLOCKED")
        return reasons
    except Exception:
        return ["INPUTS_UNAVAILABLE_OR_RIGHTS_BLOCKED"]


def _rights_ok(data, archive, spec, manifest) -> bool:
    """Cheap per-record rights re-check for loops over an already-loaded archive view (the full _release also reloads and re-hashes everything)."""
    return not data.rights_revoked() and lab_service.current_release_allowed(archive, spec, manifest["fingerprint"]["datasets"])


def _release(archive, spec, manifest, exporting=False) -> bool:
    return not _safe(archive, spec, manifest) and lab_service.current_release_allowed(archive, spec, manifest["fingerprint"]["datasets"], exporting=exporting)


# ---------------------------------------------------------------------------------------------------------------- OOS ledger (same semantics as the P16/P17 registry-level ledger)
def _pool(m):
    return m["schedule"]["first"], m["test_window"]["first"]


def _hits(pool, w):
    return pool[0] <= w["last"] and w["first"] < pool[1]


def _others(lab, eid):
    return [(r["experiment_id"], r["payload"]) for r in lab.all_records("LOCK") if r["experiment_id"] != eid]


def _conflicts(lab, eid, m):
    pool = _pool(m)
    return [o for o, lock in _others(lab, eid) if _hits(pool, lock["test_window"])]


def _prior_exposure(lab, exp, m):
    """Every immutable LOCK reserves its whole pre-test calendar pool; every consumed test window is exposure. Calendar dates only, so alternate splits or archive repackaging cannot reset it."""
    mine, out = m["test_window"], []
    used = {r["experiment_id"] for r in lab.all_records("TEST_STARTED")}
    for other, lock in _others(lab, exp["experiment_id"]):
        w, reasons = lock["test_window"], []
        if _hits(_pool(lock), mine):
            reasons.append("RESERVED_PRE_TEST_RESEARCH_POOL")
        if other in used and w["first"] <= mine["last"] and mine["first"] <= w["last"]:
            reasons.append("CONSUMED_TEST_WINDOW")
        if reasons:
            out.append({"experiment_id": other, "test_window": [w["first"], w["last"]], "same_family": lab.experiment(other)["family"] == exp["family"], "reasons": reasons,
                        "policy": "CONSERVATIVE_CALENDAR_WINDOWS_REGARDLESS_OF_ARCHIVE_REPACKAGING"})
    return sorted(out, key=lambda r: r["experiment_id"])


# ---------------------------------------------------------------------------------------------------------------- capabilities / listing
def capability_report(lab, archive, defaults=None) -> dict:
    from app.research import replay
    view = replay.load_view(archive, archive_as_of=archive.clock(), universe_id=None, registry=replay.registry_provider())
    caps = capabilities.report(synthetic_only=capabilities.all_synthetic(view.refs), has_event_archive="EVENT_EVIDENCE" in view.refs)
    return {"schema_version": API, "state": "ACTIVE", "mode": "FIXTURE_SYNTHETIC_ONLY", "defaults": defaults, "capabilities": caps, "studies": len(list_studies(lab)["studies"]), "methods": list(C.METHODS),
            "versions": {"spec": C.SPEC_VERSION, "engine": C.ENGINE_VERSION, "models": C.MODELS_VERSION, "diagnostics": C.DIAGNOSTICS_VERSION, "normalization": C.NORMALIZATION_VERSION, "regime": C.REGIME_VERSION},
            "production": {"scoring_method": "legacy_v1", "changed": False}, "promotion": C.PROMOTION, "claims": dict(C.CLAIMS), "limitations": list(C.LIMITATIONS)}


def _state(records) -> str:
    kinds = {r["kind"] for r in records}
    sel = next((r["payload"] for r in records if r["kind"] == "SELECTION"), None)
    if "SELECTION" in kinds and not sel["selected"]:
        return "REJECTED_AT_SELECTION" if sel["outcome"] == "REJECTED" else "BLOCKED_AT_SELECTION"
    return "TEST_EVALUATED" if "TEST" in kinds else "TEST_RESERVED" if "TEST_STARTED" in kinds else "SELECTED_TEST_PENDING" if "SELECTION" in kinds else "LOCKED" if "LOCK" in kinds else "REGISTERED"


def _adoption_of(records) -> str:
    test = next((r["payload"] for r in records if r["kind"] == "TEST"), None)
    sel = next((r["payload"] for r in records if r["kind"] == "SELECTION"), None)
    if test is not None:
        if test.get("adoption", {}).get("state") == "UNVERIFIED_SHADOW_ONLY" and _model_id(sel, test) is None:
            return "BLOCKED"
        return test.get("adoption", {}).get("state", "BLOCKED")
    if sel is not None and not sel["selected"]:
        return sel["outcome"]
    return "NOT_EVALUATED"


def list_studies(lab) -> dict:
    exps = lab.experiments(spec_version=C.SPEC_VERSION)
    if len(exps) > MAX_STUDIES:
        raise CandidateError("STUDY_CAPACITY_EXCEEDED", 503)
    out = []
    for e in exps:
        recs = lab.records(e["experiment_id"])
        out.append({"study_id": e["experiment_id"], "title": e["title"], "state": _state(recs), "adoption_state": _adoption_of(recs)})
    return {"schema_version": API, "studies": out}


def register(lab, archive, spec) -> dict:
    model = coerce_spec(spec)
    s = canonical_spec(model)
    if model.archive_as_of > archive.clock():
        raise CandidateError("CUTOFF_IN_FUTURE")
    data, panel = _open(archive, s)
    if data.rights_revoked():
        raise CandidateError("RIGHTS_BLOCKED", 403)
    f = _fingerprint(data)
    with lab._lock():
        entries = lab.experiments(spec_version=C.SPEC_VERSION)
        if len(entries) >= MAX_STUDIES and not any(e["spec_hash"] == spec_hash(model) for e in entries):
            raise CandidateError("STUDY_CAPACITY_REACHED", 409)
        eid, _ = lab.register(spec_hash=spec_hash(model), family=PREFIX + s["research_family"], spec=s, feasibility={"status": "FEASIBLE", "fingerprint": f, "labels": data.labels(), "trials": len(C.enumerate_trials(model))})
    return get(lab, archive, eid)


# ---------------------------------------------------------------------------------------------------------------- feature rows
class _Rows:
    """Memoised feature rows per (date, volatility lookback) over ONE panel; features of a date are built from that date's cross-section only."""

    def __init__(self, panel, spec):
        self.panel, self.spec, self.cache = panel, spec, {}

    def get(self, d, lookback=None, event_lookback=None):
        key = (d, lookback, event_lookback)
        if key not in self.cache:
            di = self.panel.date(d)
            if di.state != "OK":
                self.cache[key] = ([], {}, {})
            else:
                f, c = self.spec.features, self.spec.cohort
                events = None if event_lookback is None else (di.events or {}).get(event_lookback)
                self.cache[key] = M.build_date_features(di.listings, di.sectors, di.raw, f.names, clip_c=f.clip_c, min_cohort=c.min_cohort_size, sector_policy=c.sector_policy, date_index=d,
                                                        events=events, vol=self.panel.vol(d, lookback) if lookback else None)
        return self.cache[key][0]


def _overlap(spec):
    return max(1, math.ceil(spec.target.horizon_sessions / spec.rebalance.every_n_sessions))


def _fit(rows: _Rows, panel, spec, trial, seg):
    dates = panel.decisions(tuple(seg))
    lb = trial["params"].get("vol_lookback")
    tr_rows = [r for d in dates for r in rows.get(d, lb, trial.get("event_lookback_sessions"))]
    labels = {d: panel.labels(d) for d in dates}
    return M.fit(trial["method"], trial["params"], tr_rows, labels, features=spec.features.names, clip_c=spec.features.clip_c, sector_policy=spec.cohort.sector_policy,
                 min_cohort=spec.cohort.min_cohort_size, missing_policy=spec.features.missing_policy, event_lookback_sessions=trial.get("event_lookback_sessions"), train_window=list(seg)), dates


def _scores(rows: _Rows, artifact, dates):
    lb = artifact["regimes"]["vol_lookback"] if artifact.get("regimes") else None
    cand = {d: M.predict(artifact, rows.get(d, lb, artifact.get("event_lookback_sessions"))) for d in dates}
    base = {d: {r.listing_id: M.baseline_rank_score(r, artifact["features"]) for r in rows.get(d)} for d in dates}
    return cand, base


# ---------------------------------------------------------------------------------------------------------------- lock
def lock(lab, archive, eid) -> dict:
    e = _exp(lab, eid)
    spec = coerce_spec(e["spec"])
    s = e["spec"]
    if lab.records(eid, "LOCK"):
        return get(lab, archive, eid)
    data, panel = _open(archive, s)
    f = _fingerprint(data)
    if f != e["feasibility"]["fingerprint"]:
        raise CandidateError("INPUTS_CHANGED_SINCE_REGISTRATION", 409)
    sessions = data.sessions
    if len(sessions) < 60:
        raise CandidateError("TOO_FEW_SESSIONS", 422)
    plan = walkforward.build(len(sessions), s["split_plan"], purge_max=panel.purge())
    walkforward.check_chronology(plan)
    for seg in [tuple(x[k]) for x in plan["folds"] for k in ("train", "validation")] + [tuple(plan["test"])]:
        panel.decisions(seg)                                              # every segment must hold enough admissible rebalances (raises TOO_FEW_REBALANCES_IN_SEGMENT)
    trials = C.enumerate_trials(spec)
    from app.research.archive_contracts import FACTOR_SET
    m = {"experiment_id": eid, "engine_version": C.ENGINE_VERSION, "spec_hash": e["spec_hash"], "code_hash": lab_service.code_hash(), "runtime": lab_service.runtime_provenance(),
         "fingerprint": f["archive"], "trials": trials, "search_budget": spec.search_budget, "plan": plan, "labels": data.labels(),
         "frozen_factor_versions": {"factor_set": FACTOR_SET if isinstance(FACTOR_SET, (str, int, float)) else str(FACTOR_SET), "features": list(spec.features.names)},
         "versions": {"models": C.MODELS_VERSION, "diagnostics": C.DIAGNOSTICS_VERSION, "normalization": C.NORMALIZATION_VERSION, "regime": C.REGIME_VERSION},
         "schedule": {"first": sessions[0].date, "last": sessions[-1].date, "sessions": len(sessions), "digest": digest_json([x.date for x in sessions])},
         "test_window": {"first": sessions[plan["test"][0]].date, "last": sessions[plan["test"][1]].date, "status": "LOCKED_UNTOUCHED"}}
    m["observation_assumptions"] = attestation(data)
    with lab._lock():
        prior = _prior_exposure(lab, e, m)
        if _conflicts(lab, eid, m) or any("RESERVED_PRE_TEST_RESEARCH_POOL" in p["reasons"] for p in prior):
            raise CandidateError("RESEARCH_SPLIT_CONFLICT", 409)
        m["prior_test_exposure"] = prior
        m["research_pool_policy"] = "ALL_PRE_TEST_CALENDAR_DATES_RESERVED_INCLUDING_UNUSED_GAPS_AND_PRICE_BASES"
        m["manifest_hash"] = digest_json(m)
        if not _release(archive, s, m):
            raise CandidateError("RIGHTS_OR_INPUTS_CHANGED", 403)
        try:
            lab.append(eid, "LOCK", "lock", m)
        except LabError as ex:
            if ex.code != "RECORD_ALREADY_EXISTS":
                raise
    return get(lab, archive, eid)


def _lock(lab, eid):
    rows = lab.records(eid, "LOCK")
    if not rows:
        raise CandidateError("STUDY_NOT_LOCKED", 409)
    m = rows[0]["payload"]
    e = _exp(lab, eid)
    _verify_lock(e, m)
    _verify_bindings(m, lab.records(eid))
    return m


def _verify_lock(e, m):
    if m.get("experiment_id") != e["experiment_id"] or m.get("spec_hash") != e["spec_hash"] or m.get("engine_version") != C.ENGINE_VERSION or m.get("manifest_hash") != digest_json({k: v for k, v in m.items() if k != "manifest_hash"}):
        raise CandidateError("REGISTRY_STUDY_BINDING_INVALID", 503)
    if m.get("trials") != C.enumerate_trials(coerce_spec(e["spec"])):
        raise CandidateError("REGISTRY_STUDY_BINDING_INVALID", 503)


def _verify_bindings(m, records):
    expected = {t["trial_id"]: t for t in m["trials"]}
    trials = {}
    sel = None
    for r in records:
        p, kind = r["payload"], r["kind"]
        if kind == "TRIAL":
            tid = p.get("trial_id")
            if tid != r["key"] or tid not in expected or p.get("lock_manifest_hash") != m["manifest_hash"] or p.get("status") not in ("COMPLETED", "FAILED") or p.get("method") != expected[tid]["method"] or p.get("params") != expected[tid]["params"]:
                raise CandidateError("REGISTRY_STUDY_BINDING_INVALID", 503)
            trials[tid] = p
        if kind in ("SELECTION", "TEST") and p.get("lock_manifest_hash") != m["manifest_hash"]:
            raise CandidateError("REGISTRY_STUDY_BINDING_INVALID", 503)
        if kind == "SELECTION":
            sel = p
            if set(trials) != set(expected):
                raise CandidateError("REGISTRY_SEARCH_HISTORY_INCOMPLETE", 503)
            chosen = p.get("selected")
            if chosen:
                t = trials.get(chosen.get("trial_id"))
                if not t or t["status"] != "COMPLETED" or t.get("validation_score") != chosen.get("validation_score"):
                    raise CandidateError("REGISTRY_SELECTION_BINDING_INVALID", 503)
                M.verify(p["artifact"])
                art = p["artifact"]
                if art["artifact_hash"] != chosen["artifact_hash"]:
                    raise CandidateError("ARTIFACT_INTEGRITY_FAILED", 503)
                tdef = expected[chosen["trial_id"]]
                # the sealed artifact must be the registered trial fitted on the registered final pool - a consistently re-hashed forgery of any of these fields is refused
                if (art["method"] != tdef["method"] or art["params"] != tdef["params"] or art["features"] != m["frozen_factor_versions"]["features"] or art["fit"]["train_window"] != m["plan"]["final_pool"]
                        or art.get("event_lookback_sessions") != tdef.get("event_lookback_sessions")):
                    raise CandidateError("ARTIFACT_BINDING_INVALID", 503)
        if kind == "TEST":
            if p.get("result_hash") != digest_json({k: v for k, v in p.items() if k != "result_hash"}):
                raise CandidateError("REGISTRY_RESULT_BINDING_INVALID", 503)
            chosen = (sel or {}).get("selected")
            if not chosen or p.get("selection_hash") != digest_json(sel) or p.get("selected_trial_id") != chosen["trial_id"] or p.get("test_segment") != m["plan"]["test"] or p.get("artifact_hash") != chosen["artifact_hash"]:
                raise CandidateError("REGISTRY_RESULT_BINDING_INVALID", 503)


# ---------------------------------------------------------------------------------------------------------------- search + selection
def _run_trial(rows, panel, spec, trial, plan):
    """One configuration over every fold: fit on the fold's TRAIN segment only, score its VALIDATION segment, compare with the baseline on identical rows."""
    folds, val_scores, val_pop, labels_all = [], {}, {}, {}
    for f in plan["folds"]:
        art, _ = _fit(rows, panel, spec, trial, f["train"])
        dates = panel.decisions(tuple(f["validation"]))
        cand, base = _scores(rows, art, dates)
        labels = {d: panel.labels(d) for d in dates}
        pop = E.population(cand, base, labels, dates)
        ic_c, ic_b = E.ic_series(cand, labels, pop, dates), E.ic_series(base, labels, pop, dates)
        paired_dates = set(ic_c) & set(ic_b)
        ic_c, ic_b = {d: ic_c[d] for d in sorted(paired_dates)}, {d: ic_b[d] for d in sorted(paired_dates)}
        folds.append({"fold_id": f["fold_id"], "n_train_rows": art["fit"].get("n_train_rows"), "n_val_dates": len(dates), "n_evaluable_dates": len(ic_c), "candidate_ic": N_mean(ic_c), "baseline_ic": N_mean(ic_b),
                      "artifact_hash": art["artifact_hash"]})
        val_scores.update(cand)
        val_pop.update({d: pop[d] if d in paired_dates else [] for d in dates})
        labels_all.update(labels)
    ok = all(x["candidate_ic"] is not None and x["baseline_ic"] is not None for x in folds)
    total_dates = sum(x["n_evaluable_dates"] for x in folds)
    rec = {**trial, "status": "COMPLETED", "folds": folds,
           "validation_score": math.fsum(x["candidate_ic"] * x["n_evaluable_dates"] for x in folds) / total_dates if ok and total_dates else None,
           "baseline_validation_score": math.fsum(x["baseline_ic"] * x["n_evaluable_dates"] for x in folds) / total_dates if ok and total_dates else None,
           "reason": None if ok else "VALIDATION_IC_UNDEFINED_IN_A_FOLD"}
    return rec, val_scores, val_pop, labels_all


def N_mean(values):
    vals = list(values.values()) if isinstance(values, dict) else [v for v in values if v is not None]
    return math.fsum(vals) / len(vals) if vals else None


def _select(rows, panel, spec, s, trial_defs, plan, runs, manifest_hash, with_diagnostics=True, siblings=0):
    """Pure selection step (no registry): the sealed SELECTION payload. Candidates that fail a preregistered validation clause are REJECTED here and never reach the locked test."""
    trials = [runs[t["trial_id"]][0] for t in trial_defs]
    eligible = [r for r in trials if r["validation_score"] is not None]
    rule = s["adoption"]
    best = min(eligible, key=lambda r: (-r["validation_score"], r["trial_id"])) if eligible else None
    null, reasons, outcome, artifact, diag = {"state": "NOT_RUN"}, [], "BLOCKED", None, None
    if best is None:
        reasons.append("NO_TRIAL_WITH_DEFINED_VALIDATION_IC")
    else:
        vs = {t: runs[t][1] for t in runs if runs[t][0]["validation_score"] is not None}
        pops = {t: runs[t][2] for t in vs}
        labels = {}
        for t in vs:
            labels.update(runs[t][3])
        dates = sorted(labels)
        groups = {d: panel.date(d).sectors for d in dates}
        # Other P18 studies locked on the SAME test window compete for the one test: each further sibling shrinks the tail probability allowed to the selected trial (a Bonferroni-style charge).
        q_eff = min(0.999, 1 - (1 - rule["selection_null_quantile"]) / (1 + siblings))
        null = E.selection_null(vs, labels, pops, dates, groups, draws=s["negative_control"]["draws"], seed=s["negative_control"]["seed"], q=q_eff)
        null["sibling_studies_same_test_window"] = siblings
        if null["state"] != "OK":
            reasons.append("SELECTION_NULL_UNDERPOWERED")
        else:
            outcome = "REJECTED"
            if best["validation_score"] - best["baseline_validation_score"] < rule["min_ic_margin"]:
                reasons.append("DOES_NOT_BEAT_DETERMINISTIC_BASELINE_BY_MARGIN_IN_VALIDATION")
            if best["validation_score"] <= null["threshold"]:
                reasons.append("SELECTION_NOT_DISTINGUISHABLE_FROM_TRIAL_FAMILY_NOISE")
            if best["validation_score"] <= 0:
                reasons.append("NON_POSITIVE_VALIDATION_IC")
            # Fixed veto on the already chosen winner. Never try the runner-up
            # after seeing a failed fold or spend the held-out window to tune it.
            if any(f.get("candidate_ic") is None or f.get("baseline_ic") is None or f.get("n_evaluable_dates", 0) / _overlap(spec) < E.MIN_DIRECTION_EFFECTIVE_DATES for f in best["folds"]):
                reasons.append("VALIDATION_DIRECTION_UNAVAILABLE")
                outcome = "BLOCKED"
            elif any(f["candidate_ic"] <= 0 or f["candidate_ic"] < f["baseline_ic"] for f in best["folds"]):
                reasons.append("VALIDATION_DIRECTION_UNSTABLE")
    if any(t["status"] != "COMPLETED" for t in trials):
        reasons.append("TRIAL_FAMILY_INCOMPLETE")
        outcome = "BLOCKED"
    selected = None
    if best is not None and not reasons:
        artifact, _ = _fit(rows, panel, spec, next(t for t in trial_defs if t["trial_id"] == best["trial_id"]), plan["final_pool"])
        selected = {"trial_id": best["trial_id"], "candidate_id": best["candidate_id"], "method": best["method"], "params": best["params"], "validation_score": best["validation_score"],
                    "baseline_validation_score": best["baseline_validation_score"], "artifact_hash": artifact["artifact_hash"]}
        if with_diagnostics:
            from app.research.candidates import diagnostics
            diag = diagnostics.compute(panel, spec, tuple(plan["final_pool"]), labels_allowed=True)
    table = [{k: r.get(k) for k in ("trial_id", "candidate_id", "method", "params", "status", "validation_score", "baseline_validation_score", "reason")} | {"p_value": None, "adjusted_p": None} for r in trials]
    return {"selected": selected, "outcome": "SELECTED" if selected else outcome, "reasons": reasons, "artifact": artifact, "table": table, "selection_null": null,
            "multiple_testing": {"state": "UNVERIFIED", "family_size": len(trials), "registered_search_budget": spec.search_budget, "sibling_studies_same_test_window": siblings, "p_value": None, "reason": "DEPENDENT_OVERLAPPING_LABELS_NO_VALIDATED_INFERENCE",
                                 "method": "Trial-family within-date/within-sector label-permutation null: the selected validation IC must exceed a quantile of the maximum over ALL trials. It is a cheap prefilter that decides which candidate may spend the locked test; the dependence-preserving gate is the persistence-aware time-shift control at the locked test. Neither is a significance test."},
            "diagnostics": diag, "claims": dict(C.CLAIMS), "lock_manifest_hash": manifest_hash}


def search(lab, archive, eid) -> dict:
    e = _exp(lab, eid)
    s = e["spec"]
    m = _lock(lab, eid)
    if lab.records(eid, "SELECTION"):
        return get(lab, archive, eid)
    if _safe(archive, s, m):
        raise CandidateError("STUDY_INVALIDATED", 409)
    spec = coerce_spec(s)
    with lab._lock():
        if _conflicts(lab, eid, m):
            raise CandidateError("RESEARCH_SPLIT_CONFLICT", 409)
    data, panel = _open(archive, s)
    data.ceiling = data.sessions[m["plan"]["final_pool"][1]].date            # nothing beyond the research pool is reachable during the search
    rows = _Rows(panel, spec)
    done = {r["key"]: r["payload"] for r in lab.records(eid, "TRIAL")}
    runs = {}
    for trial in m["trials"]:
        tid = trial["trial_id"]
        try:
            rec, vs, vp, la = _run_trial(rows, panel, spec, trial, m["plan"])
        except (CandidateError, LabError, ValueError, ArithmeticError, KeyError, TypeError) as exc:
            rec, vs, vp, la = {**trial, "status": "FAILED", "folds": [], "validation_score": None, "baseline_validation_score": None, "reason": getattr(exc, "code", type(exc).__name__)}, {}, {}, {}
        rec["lock_manifest_hash"] = m["manifest_hash"]
        runs[tid] = (rec, vs, vp, la)
        if tid in done:
            if digest_json({k: v for k, v in rec.items() if k != "folds"}) != digest_json({k: v for k, v in done[tid].items() if k != "folds"}):
                raise CandidateError("TRIAL_NOT_REPRODUCED", 409)
            continue
        if not _release(archive, s, m):
            raise CandidateError("RIGHTS_OR_INPUTS_CHANGED", 403)
        try:
            lab.append(eid, "TRIAL", tid, rec)
        except LabError as ex:
            if ex.code not in ("RECORD_ALREADY_EXISTS", "REGISTRY_ORDER_VIOLATION"):
                raise
            return get(lab, archive, eid)
    siblings = sum(1 for o, lock in _others(lab, eid) if lock.get("engine_version") == C.ENGINE_VERSION and lock["test_window"] == m["test_window"])
    sel = _select(rows, panel, spec, s, m["trials"], m["plan"], runs, m["manifest_hash"], siblings=siblings)
    if not _release(archive, s, m):
        raise CandidateError("RIGHTS_OR_INPUTS_CHANGED", 403)
    try:
        lab.append(eid, "SELECTION", "selection", sel)
    except LabError as ex:
        if ex.code not in ("RECORD_ALREADY_EXISTS", "REGISTRY_ORDER_VIOLATION"):
            raise
    return get(lab, archive, eid)


# ---------------------------------------------------------------------------------------------------------------- locked test
def _test_binding(selection, m):
    return {"selection_hash": digest_json(selection), "selected_trial_id": selection["selected"]["trial_id"], "test_segment": m["plan"]["test"], "artifact_hash": selection["selected"]["artifact_hash"]}


def _evaluate_test(rows, panel, spec, artifact, m, with_diagnostics=True):
    s = spec.model_dump(mode="json")
    rule = s["adoption"]
    dates = panel.decisions(tuple(m["plan"]["test"]))
    cand, base = _scores(rows, artifact, dates)
    legacy = {d: dict(panel.date(d).legacy) for d in dates}
    labels = {d: panel.labels(d) for d in dates}
    bench = {d: panel.bench_return(d) for d in dates}
    eligible = {d: len(panel.date(d).listings) for d in dates}
    sectors = {d: panel.date(d).sectors for d in dates}
    liquidity = {d: panel.date(d).liquidity for d in dates}
    lb = artifact["regimes"]["vol_lookback"] if artifact.get("regimes") else None
    thr = artifact["regimes"]["threshold"] if artifact.get("regimes") else None
    regimes = {d: panel.regime_label(panel.vol(d, lb), thr) for d in dates} if lb else {d: None for d in dates}
    overlap = _overlap(spec)
    kw = dict(frac=rule["top_fraction"], cost_bps=rule["cost_bps_per_unit_turnover"], overlap=overlap, bench=bench, eligible=eligible, sectors=sectors, regimes=regimes or None, liquidity=liquidity)
    pop_b = E.population(cand, base, labels, dates)
    if rule["require_legacy_comparison"]:
        pop_b = {d: [i for i in ids if legacy[d].get(i) is not None] for d, ids in pop_b.items()}
    paired_dates = sorted(set(E.ic_series(cand, labels, pop_b, dates)) & set(E.ic_series(base, labels, pop_b, dates)))
    if rule["require_legacy_comparison"]:
        paired_dates = sorted(set(paired_dates) & set(E.ic_series(legacy, labels, pop_b, dates)))
    d_c, d_b = E.describe(cand, labels, pop_b, paired_dates, **kw), E.describe(base, labels, pop_b, paired_dates, **kw)
    for metrics in (d_c, d_b):
        metrics["n_dates_requested"] = len(dates)
        metrics["paired_dates_omitted"] = len(dates) - len(paired_dates)
    # Every control uses exactly the same evaluable date population. Keep the
    # original calendar for fixed window boundaries, and empty omitted dates.
    paired_set = set(paired_dates)
    pop_b = {d: ids if d in paired_set else [] for d, ids in pop_b.items()}
    legacy_block, d_l, d_cl = None, None, None
    if spec.baseline.legacy == "LEGACY_V1_SAVED":
        legacy_scores = {d: {k: v for k, v in legacy[d].items()} for d in dates}
        pop_l = pop_b if rule["require_legacy_comparison"] else E.population(cand, legacy_scores, labels, dates)
        legacy_dates = sorted(set(E.ic_series(cand, labels, pop_l, paired_dates)) & set(E.ic_series(legacy_scores, labels, pop_l, paired_dates)))
        d_l, d_cl = E.describe(legacy_scores, labels, pop_l, legacy_dates, **kw), E.describe(cand, labels, pop_l, legacy_dates, **kw)
        legacy_block = {"mean_ic": d_l["mean_ic"], "n_dates": d_l["n_dates"], "candidate_mean_ic": d_cl["mean_ic"], "basis": "SAVED_GENERATION_NON_PIT_BASIS"}
    persistence, resolved = E.score_persistence(cand, pop_b, dates)
    controls = {"label_permutation": E.permutation_controls(cand, labels, pop_b, dates, sectors, draws=s["negative_control"]["draws"], seed=s["negative_control"]["seed"]),
                "random_score": E.random_score_controls(labels, pop_b, dates, draws=s["negative_control"]["draws"], seed=s["negative_control"]["seed"]),
                "time_shift": E.time_shift_controls(cand, labels, pop_b, dates, guard=max(overlap, persistence), draws=s["negative_control"]["draws"], seed=s["negative_control"]["seed"], persistence_resolved=resolved)}
    controls["time_shift"]["score_persistence_dates"] = persistence
    controls["time_shift"]["score_persistence_resolved"] = resolved
    # A frozen TRAINING-pool volatility threshold defines adverse strata even
    # for non-regime candidates. No test outcomes set the threshold or polarity.
    if not lb:
        training_vols = [panel.vol(d, 20) for d in panel.decisions(tuple(m["plan"]["final_pool"]))]
        training_vols = [v for v in training_vols if v is not None]
        threshold = E.N.median(training_vols) if training_vols else None
        direction_regimes = {d: panel.regime_label(panel.vol(d, 20), threshold) for d in dates}
    else:
        direction_regimes = regimes
    controls["directional_stability"] = E.directional_control(cand, base, labels, pop_b, dates, overlap=overlap, regimes=direction_regimes)
    controls["domain_attestation"] = attestation(panel.data)
    controls["paired_evaluation"] = {"n_dates": len(paired_dates), "dates": paired_dates, "omitted": len(dates) - len(paired_dates)}
    from app.research.candidates import monitor as OPSM
    breach_dates = 0
    scored_dates = 0
    psi_evaluable_dates = 0
    psi_states = {}
    for d in paired_dates:
        r = rows.get(d, lb, artifact.get("event_lookback_sessions"))
        if not r:
            continue
        scored_dates += 1
        dm = OPSM.drift_metrics(artifact, r, cand[d], eligible=eligible[d], limits={**s["drift_limits"]}, vol=panel.vol(d, lb) if lb else None)
        factor_states = {f: v["psi_state"] for f, v in dm["factors"].items()}
        psi_states[str(d)] = factor_states
        psi_evaluable_dates += bool(factor_states) and all(v == "OK" for v in factor_states.values())
        breach_dates += 1 if dm["breaches"] else 0
    drift = {"dates": scored_dates, "breach_dates": breach_dates, "psi_evaluable_dates": psi_evaluable_dates,
             "psi_evaluable_share": psi_evaluable_dates / len(dates) if dates else None, "psi_states": psi_states,
             "breaches": ["PERSISTENT_TRAIN_TO_TEST_DRIFT"] if scored_dates and breach_dates / scored_dates > 0.5 else [], "rule": "more than half of the test dates breach a preregistered drift limit; PSI must be evaluable on at least half of requested dates"}
    gate = E.adoption(rule, d_c, d_b, legacy_block, controls, drift)
    diag = None
    if with_diagnostics:
        from app.research.candidates import diagnostics
        diag = diagnostics.compute(panel, spec, tuple(m["plan"]["test"]), labels_allowed=True)
    return {"state": "EVALUATED", "metrics": {"candidate": d_c, "baseline": d_b, "legacy_v1": d_l, "candidate_on_legacy_rows": d_cl}, "controls": controls, "drift": drift, "adoption": gate,
            "diagnostics": diag, "claims": dict(C.CLAIMS), "promotion": dict(C.PROMOTION), "labels": panel.data.labels(), "reference_turnover": d_c.get("mean_turnover"),
            "association_domain": rule["observation_domain"], "scope": "MECHANICS_DEMONSTRATION_ONLY", "decision_policy": E.DIRECTION_POLICY}


def run_test(lab, archive, eid) -> dict:
    e = _exp(lab, eid)
    s = e["spec"]
    m = _lock(lab, eid)
    if lab.records(eid, "TEST_STARTED"):
        return get(lab, archive, eid)
    records = lab.records(eid, "SELECTION")
    if not records or not records[0]["payload"]["selected"]:
        raise CandidateError("NO_VALID_CANDIDATE", 409)
    sel = records[0]["payload"]
    if _safe(archive, s, m):
        raise CandidateError("STUDY_INVALIDATED", 409)
    spec = coerce_spec(s)
    data, panel = _open(archive, s)
    artifact = sel["artifact"]
    M.verify(artifact)
    with lab._lock():
        if _prior_exposure(lab, e, m):
            raise CandidateError("OOS_WINDOW_PREVIOUSLY_EXPOSED", 409)
        try:
            if not lab.reserve_test(eid):
                return get(lab, archive, eid)
        except LabError as ex:
            if ex.code != "REGISTRY_ORDER_VIOLATION":                  # a late racer after the result exists gets the stored result
                raise
            return get(lab, archive, eid)
    try:
        report = _evaluate_test(_Rows(panel, spec), panel, spec, artifact, m)
    except (CandidateError, LabError, ValueError, ArithmeticError, KeyError, TypeError) as exc:
        report = {"state": "FAILED", "reason": getattr(exc, "code", type(exc).__name__), "adoption": {"state": "BLOCKED", "blocked": ["TEST_EVALUATION_FAILED"], "failed": [], "passed": [], "promotion": "BLOCKED"},
                  "claims": dict(C.CLAIMS), "promotion": dict(C.PROMOTION), "labels": data.labels()}
    report.update(lock_manifest_hash=m["manifest_hash"], prior_test_exposure=_prior_exposure(lab, e, m), **_test_binding(sel, m))
    report["result_hash"] = digest_json(report)
    if not _release(archive, s, m):
        raise CandidateError("RIGHTS_OR_INPUTS_CHANGED", 403)
    lab.append(eid, "TEST", "test", report)
    return get(lab, archive, eid)


# ---------------------------------------------------------------------------------------------------------------- read / reproduce / export
def get(lab, archive, eid) -> dict:
    e = _exp(lab, eid)
    s = e["spec"]
    recs = lab.records(eid)
    by: dict[str, list] = {}
    for r in recs:
        by.setdefault(r["kind"], []).append(r["payload"])
    m = by.get("LOCK", [None])[0]
    if m:
        _verify_lock(e, m)
        _verify_bindings(m, recs)
    reference = m or {"fingerprint": e["feasibility"]["fingerprint"]["archive"], "code_hash": lab_service.code_hash()}
    reasons = _safe(archive, s, reference)
    visible = not reasons and _release(archive, s, reference)
    sel = by.get("SELECTION", [None])[0]
    test = by.get("TEST", [None])[0]
    out = {"schema_version": API, "study_id": eid, "state": _state(recs), "adoption_state": _adoption_of(recs), "spec": s, "manifest": m if visible else None,
           "trials": [{k: v for k, v in r.items() if k != "folds"} | {"fold_ic": [{k: f[k] for k in ("fold_id", "candidate_ic", "baseline_ic", "n_evaluable_dates")} for f in r.get("folds", [])]} for r in by.get("TRIAL", [])] if visible else [],
           "selection": ({k: v for k, v in sel.items() if k != "artifact"} | {"artifact_hash": (sel["selected"] or {}).get("artifact_hash")}) if (sel and visible) else None,
           "test": test if visible else None, "model_id": _model_id(sel, test),
           "validity": {"status": "VALID" if visible else "INVALIDATED", "reasons": reasons or ([] if visible else ["RIGHTS_OR_SOURCE_CHANGED"]), "results_visible": visible},
           "labels": (m or e["feasibility"]).get("labels", []), "claims": dict(C.CLAIMS), "promotion": dict(C.PROMOTION), "production": {"scoring_method": "legacy_v1", "changed": False}, "limitations": list(C.LIMITATIONS),
           "test_status": "EVALUATED" if "TEST_STARTED" in by else "PREVIOUSLY_EXPOSED_WINDOW" if m and _prior_exposure(lab, e, m) else "LOCKED_UNTOUCHED" if m else "NOT_LOCKED"}
    return out


def _model_id(sel, test):
    if (sel and test and sel.get("selected") and test.get("adoption", {}).get("state") == "UNVERIFIED_SHADOW_ONLY"
            and test.get("association_domain") == "CONTROLLED_SYNTHETIC_STABLE_DIRECTION" and test.get("decision_policy") == E.DIRECTION_POLICY
            and test.get("scope") == "MECHANICS_DEMONSTRATION_ONLY" and test.get("controls", {}).get("domain_attestation", {}).get("state") == "BOUND_FIXTURE_ASSERTION"):
        return "mdl_" + sel["selected"]["artifact_hash"][:24]
    return None


def reproduce(lab, archive, eid, target="TEST") -> dict:
    e = _exp(lab, eid)
    s = e["spec"]
    m = _lock(lab, eid)
    if _safe(archive, s, m):
        return {"schema_version": API, "target": target, "reproducible": False, "match": False, "reasons": ["STUDY_INVALIDATED"]}
    spec = coerce_spec(s)
    data, panel = _open(archive, s)
    rows = _Rows(panel, spec)
    if target == "TEST":
        stored_rows = lab.records(eid, "TEST")
        if not stored_rows:
            raise CandidateError("TEST_NOT_COMPLETED", 409)
        stored = stored_rows[0]["payload"]
        sel = lab.records(eid, "SELECTION")[0]["payload"]
        report = _evaluate_test(rows, panel, spec, sel["artifact"], m)
        report.update(lock_manifest_hash=m["manifest_hash"], prior_test_exposure=stored["prior_test_exposure"], **_test_binding(sel, m))
        before, after = stored["result_hash"], digest_json(report)
    elif target == "ARTIFACT":
        found_sel = lab.records(eid, "SELECTION")
        if not found_sel:
            raise CandidateError("STUDY_NOT_SEARCHED", 409)
        sel = found_sel[0]["payload"]
        if not sel["selected"]:
            raise CandidateError("NO_VALID_CANDIDATE", 409)
        data.ceiling = data.sessions[m["plan"]["final_pool"][1]].date
        refit, _ = _fit(rows, panel, spec, next(t for t in m["trials"] if t["trial_id"] == sel["selected"]["trial_id"]), m["plan"]["final_pool"])
        before, after = sel["artifact"]["artifact_hash"], refit["artifact_hash"]
    else:
        with lab._lock():
            if _conflicts(lab, eid, m):
                raise CandidateError("RESEARCH_SPLIT_CONFLICT", 409)
        found = [r["payload"] for r in lab.records(eid, "TRIAL") if r["key"] == target]
        if not found:
            raise CandidateError("TRIAL_NOT_FOUND", 404)
        if found[0]["status"] != "COMPLETED":
            raise CandidateError("FAILED_TRIAL_NOT_REPRODUCIBLE", 409)
        data.ceiling = data.sessions[m["plan"]["final_pool"][1]].date
        trial = next(t for t in m["trials"] if t["trial_id"] == target)
        rec = _run_trial(rows, panel, spec, trial, m["plan"])[0]
        rec["lock_manifest_hash"] = m["manifest_hash"]
        before, after = digest_json(found[0]), digest_json(rec)
    if not _release(archive, s, m):
        return {"schema_version": API, "target": target, "reproducible": False, "match": False, "reasons": ["RIGHTS_OR_SOURCE_CHANGED"]}
    return {"schema_version": API, "target": target, "reproducible": True, "match": before == after, "stored_hash": before, "recomputed_hash": after}


def _cell(x):
    return "'" + x if isinstance(x, str) and x and (x.lstrip()[:1] in "=+-@" or x[:1] in "\t\r\n") else x


def export(lab, archive, eid, format="json"):
    e = _exp(lab, eid)
    m = _lock(lab, eid)
    v = get(lab, archive, eid)
    if not v["test"] or not _release(archive, e["spec"], m, True):
        raise CandidateError("EXPORT_REFUSED", 403)
    if format == "json":
        body, mime = json.dumps({"watermark": "SYNTHETIC_EXAMPLE", "experimental": True, "study": v}, sort_keys=True), "application/json"
    else:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["watermark", "scorer", "mean_ic", "n_dates", "mean_turnover", "rank_stability"])
        for name, d in (v["test"].get("metrics") or {}).items():
            if d:
                w.writerow([_cell(x) for x in ["SYNTHETIC_EXAMPLE", name, d.get("mean_ic"), d.get("n_dates"), d.get("mean_turnover"), d.get("rank_stability")]])
        body, mime = buf.getvalue(), "text/csv"
    if not _release(archive, e["spec"], m, True):
        raise CandidateError("EXPORT_REFUSED", 403)
    return mime, body


# ---------------------------------------------------------------------------------------------------------------- models: state, inference, shadow, kill switch
def _studies_with_models(lab):
    out = []
    for e in lab.experiments(spec_version=C.SPEC_VERSION):
        recs = lab.records(e["experiment_id"])
        sel = next((r["payload"] for r in recs if r["kind"] == "SELECTION"), None)
        test = next((r["payload"] for r in recs if r["kind"] == "TEST"), None)
        mid = _model_id(sel, test)
        if mid:
            out.append((e["experiment_id"], mid, sel, test))
    return out


def _find(lab, model_id):
    for eid, mid, sel, test in _studies_with_models(lab):
        if mid == model_id:
            return eid, sel, test
    raise CandidateError("MODEL_NOT_FOUND", 404)


def _live(lab, archive, eid, sel):
    e = _exp(lab, eid)
    m = _lock(lab, eid)
    live = {"integrity_failed": False, "rights_blocked": False, "method_changed": False}
    try:
        M.verify(sel["artifact"])
    except CandidateError:
        live["integrity_failed"] = True
    reasons = _safe(archive, e["spec"], m)
    live["rights_blocked"] = any(r in reasons for r in ("RIGHTS_BLOCKED", "INPUTS_UNAVAILABLE_OR_RIGHTS_BLOCKED", "ARCHIVE_CHANGED"))
    live["method_changed"] = "METHOD_CHANGED" in reasons
    return e, m, live, reasons


def model_view(lab, archive, ops, model_id) -> dict:
    eid, sel, test = _find(lab, model_id)
    e, m, live, reasons = _live(lab, archive, eid, sel)
    events = ops.events(model_id)
    st = OPS.derive(events)
    state = OPS.effective_state(st, live)
    art = sel["artifact"]
    withheld = bool(reasons) or not _release(archive, e["spec"], m)
    if withheld:                                                          # same rule as get(): when the live checks fail no derived result, identity detail or history is served
        return {"schema_version": API, "model_id": model_id, "study_id": eid, "state": state, "serves_inference": False, "namespace": "EXPERIMENTAL_CANDIDATE", "labels": ["EXPERIMENTAL"],
                "withheld": True, "identity": None, "validation": None, "live_checks": {**live, "reasons": reasons or ["RIGHTS_OR_SOURCE_CHANGED"]}, "ops": st, "shadow_history": [], "events": [],
                "claims": dict(C.CLAIMS), "promotion": dict(C.PROMOTION), "production": {"scoring_method": "legacy_v1", "changed": False}}
    return {"schema_version": API, "model_id": model_id, "study_id": eid, "state": state, "serves_inference": state == "SHADOW_ACTIVE", "namespace": "EXPERIMENTAL_CANDIDATE", "labels": ["EXPERIMENTAL", *m["labels"]],
            "identity": {"artifact_hash": art["artifact_hash"], "spec_hash": e["spec_hash"], "lock_manifest_hash": m["manifest_hash"], "model_version": art["model_version"], "method": art["method"], "params": art["params"],
                         "features": art["features"], "train_window": art["fit"]["train_window"], "dataset_digest": m["fingerprint"]["digest"], "code_hash": m["code_hash"],
                         "parameter_hash": digest_json({"method": art["method"], "params": art["params"], "features": art["features"], "clip_c": art["clip_c"]}), "frozen_factor_versions": m["frozen_factor_versions"],
                         "rights": [{"dataset_id": d["dataset_id"], "rights_mode": d["rights_mode"]} for d in m["fingerprint"]["datasets"]], "locked_test_window": m["test_window"]},
            "validation": {"status": test["adoption"]["state"], "reason": test["adoption"].get("note"), "passed": test["adoption"]["passed"], "association_domain": test["association_domain"], "scope": test["scope"], "decision_policy": test["decision_policy"]}, "live_checks": {**live, "reasons": reasons}, "ops": st,
            "shadow_history": [{"scan_run_id": e2["key"], "at": e2["at"], "breaches": e2["payload"]["breaches"], "coverage": e2["payload"]["coverage"], "generation_manifest_sha256": e2["payload"]["generation_manifest_sha256"],
                                 "pinned_method_id": e2["payload"]["pinned_method_id"], "generation_session": e2["payload"]["generation_session"], "evaluation_scope": e2["payload"].get("evaluation_scope", "UNVERIFIED"),
                                 "factor_drift_evidence": e2["payload"].get("factors", {}), "outcome_stability": e2["payload"].get("outcome_stability", {"state": "UNVERIFIED"})} for e2 in events if e2["kind"] == "SHADOW_RUN"][-50:],
            "events": [{"kind": e2["kind"], "key": e2["key"], "at": e2["at"]} for e2 in events][-100:], "claims": dict(C.CLAIMS), "promotion": dict(C.PROMOTION), "production": {"scoring_method": "legacy_v1", "changed": False}, "withheld": False}


def list_models(lab, archive, ops) -> dict:
    out = []
    for eid, mid, sel, test in _studies_with_models(lab)[:C.MAX_MODELS]:
        v = model_view(lab, archive, ops, mid)
        out.append({k: v[k] for k in ("model_id", "study_id", "state", "serves_inference", "labels")} | {"method": (v["identity"] or {}).get("method"), "validation_status": (v["validation"] or {}).get("status")})
    return {"schema_version": API, "models": out, "namespace": "EXPERIMENTAL_CANDIDATE"}


def _require_active(view):
    if not view["serves_inference"]:
        raise CandidateError("MODEL_DISABLED_" + view["state"], 409)


def infer(lab, archive, ops, model_id, session: str | None = None) -> dict:
    view = model_view(lab, archive, ops, model_id)
    _require_active(view)
    eid, sel, test = _find(lab, model_id)
    e, m, live, reasons = _live(lab, archive, eid, sel)
    spec = coerce_spec(e["spec"])
    data, panel = _open(archive, e["spec"])
    dates = {x.date: i for i, x in enumerate(data.sessions)}
    session = session or data.sessions[-1].date
    if session not in dates:
        raise CandidateError("SESSION_NOT_IN_STUDY_CALENDAR", 422)
    d = dates[session]
    art = sel["artifact"]
    M.verify(art)
    rows = _Rows(panel, spec)
    lb = art["regimes"]["vol_lookback"] if art.get("regimes") else None
    scores = M.predict(art, rows.get(d, lb, art.get("event_lookback_sessions")))
    ranked = sorted(((k, v) for k, v in scores.items() if v is not None), key=lambda t: t[0])[:MAX_INFER_ROWS]      # ordered by listing id: the payload is not shaped like a ranking
    body = {"model_id": model_id, "artifact_hash": art["artifact_hash"], "session": session, "cutoff": panel.date(d).cutoff, "scored": sum(1 for v in scores.values() if v is not None),
            "unscored": sorted(k for k, v in scores.items() if v is None)[:MAX_INFER_ROWS], "scores": [{"listing_id": k, "candidate_score": v} for k, v in ranked]}
    body["inference_hash"] = digest_json(body)
    if not _release(archive, e["spec"], m):
        raise CandidateError("RIGHTS_REVOKED_DURING_INFERENCE", 403)
    if os_kill() or OPS.derive(ops.events(model_id))["killed"]:
        raise CandidateError("MODEL_DISABLED_KILLED", 409)
    return {"schema_version": API, "namespace": "EXPERIMENTAL_CANDIDATE", "label": "EXPERIMENTAL_NOT_A_RANKING", "production": {"scoring_method": "legacy_v1", "changed": False}, **body}


def os_kill() -> bool:
    import os
    return os.getenv("TR_CANDIDATE_MODELS_KILL") == "1"


def shadow(lab, archive, ops, model_id, limit: int = 24) -> dict:
    """Shadow-monitor every archived, in-calendar generation not yet processed (oldest first), at most ``limit`` per call; ``remaining`` says how many are left. Each run is rights-checked
    again immediately before it is persisted, and a kill or a live-check failure stops the batch."""
    view = model_view(lab, archive, ops, model_id)
    if view["state"] in ("KILLED", "KILLED_GLOBAL", "DISABLED_INTEGRITY", "DISABLED_RIGHTS", "DISABLED_METHOD_CHANGED"):
        raise CandidateError("MODEL_DISABLED_" + view["state"], 409)
    eid, sel, test = _find(lab, model_id)
    e, m, live, reasons = _live(lab, archive, eid, sel)
    spec = coerce_spec(e["spec"])
    s = e["spec"]
    data, panel = _open(archive, e["spec"])
    art = sel["artifact"]
    M.verify(art)
    rows = _Rows(panel, spec)
    lb = art["regimes"]["vol_lookback"] if art.get("regimes") else None
    index = {x.date: i for i, x in enumerate(data.sessions)}
    done = {x["key"] for x in ops.events(model_id) if x["kind"] == "SHADOW_RUN"}
    todo = [g for g in panel.saved_generations() if g["session_date"] in index and g["scan_run_id"] not in done]
    processed = []
    for g in todo[:limit]:
        events = ops.events(model_id)
        if OPS.derive(events)["killed"] or os_kill():
            raise CandidateError("MODEL_DISABLED_KILLED", 409)
        d = index[g["session_date"]]
        di = panel.date(d)
        fr = rows.get(d, lb, art.get("event_lookback_sessions"))
        scores = M.predict(art, fr) if fr else {}
        last = next((x["payload"] for x in reversed(events) if x["kind"] == "SHADOW_RUN"), None)
        # Turnover is comparable with the reference only across the registered rebalance step; a same-session or different-cadence pair is undefined, not zero.
        prev = last["top_ids"] if last is not None and last.get("top_ids") and index.get(last.get("generation_session")) is not None and d - index[last["generation_session"]] == spec.rebalance.every_n_sessions else None
        # The legacy comparator must be THIS generation's own saved scores; whichever generation happens to be known at the cutoff is not evidence about this scan run.
        own = di.legacy_meta is not None and di.legacy_meta.get("scan_run_id") == g["scan_run_id"]
        metrics = OPS.drift_metrics(art, fr, scores, eligible=len(di.listings), limits=s["drift_limits"], legacy=(di.legacy or None) if own else None, vol=panel.vol(d, lb) if lb else None, previous_top=prev,
                                    reference_turnover=test.get("reference_turnover"), top_fraction=s["adoption"]["top_fraction"])
        metrics["legacy_comparator"] = {"scan_run_id": (di.legacy_meta or {}).get("scan_run_id"), "state": "OWN_GENERATION" if own else "LEGACY_GENERATION_MISMATCH_OR_UNAVAILABLE"}
        try:                                                                  # reported, not gating: realised-outcome decay once the labels have matured (None until then)
            matured = panel.labels(d)
        except Exception:
            matured = {}
        ids = [i for i in matured if scores.get(i) is not None]
        metrics["matured_ic"] = E._ic(scores, matured, ids) if len(ids) >= E.MIN_IC_N else None
        # Realised outcomes can veto experimental inference, never validate it.
        # Only post-fit dates with fully matured labels contribute. No missing
        # label is filled or counted as a successful observation.
        past = [x["payload"] for x in events if x["kind"] == "SHADOW_RUN"
                and index.get(x["payload"].get("generation_session"), -1) > m["plan"]["test"][1]]
        by_session = {x["generation_session"]: x["matured_ic"] for x in past if x.get("matured_ic") is not None}
        if d > m["plan"]["test"][1] and metrics["matured_ic"] is not None:
            by_session[g["session_date"]] = metrics["matured_ic"]
        outcomes = [by_session[key] for key in sorted(by_session, key=lambda key: index[key])[-8:]]
        metrics["outcome_stability"] = {"policy": E.DIRECTION_POLICY, "n_dates": len(outcomes), "state": "UNVERIFIED" if len(outcomes) < 8 else "OBSERVED",
                                        "mean_ic": N_mean(outcomes) if outcomes else None}
        if len(outcomes) >= 8 and N_mean(outcomes) <= 0:
            metrics["breaches"].append("ADVERSE_MATURED_OUTCOME_DIRECTION")
        payload = {"scan_run_id": g["scan_run_id"], "generation_manifest_sha256": g["manifest_sha256"], "pinned_method_id": g.get("method_id", "legacy_v1"), "generation_session": g["session_date"],
                   "generation_published_at": g["published_at"], "artifact_hash": art["artifact_hash"], "lock_manifest_hash": m["manifest_hash"], "decision_cutoff": di.cutoff, "production_changed": False,
                   "evaluation_scope": "IN_SAMPLE_OBSERVATION" if d <= m["plan"]["final_pool"][1] else "LOCKED_TEST_OBSERVATION" if d <= m["plan"]["test"][1] else "POST_TEST_OBSERVATION", **metrics}
        if not _rights_ok(data, archive, s, m):                            # revoked mid-run: nothing derived from restricted data is persisted
            raise CandidateError("RIGHTS_REVOKED_DURING_SHADOW", 403)
        ops.append(model_id, "SHADOW_RUN", g["scan_run_id"], payload)
        st = OPS.derive(ops.events(model_id))
        limits = s["drift_limits"]
        if metrics["breaches"] and not st["drift_disabled"]:
            ops.append(model_id, "DRIFT_BREACH", g["scan_run_id"], {"scan_run_id": g["scan_run_id"], "breaches": metrics["breaches"]})
        elif st["drift_disabled"] and not metrics["breaches"] and st["clean_runs_since_breach"] >= limits["recovery_runs"]:
            ops.append(model_id, "RECOVERED", g["scan_run_id"], {"scan_run_id": g["scan_run_id"], "clean_runs": st["clean_runs_since_breach"]})
        processed.append({"scan_run_id": g["scan_run_id"], "breaches": metrics["breaches"], "coverage": metrics["coverage"]})
    out = model_view(lab, archive, ops, model_id)
    return {"schema_version": API, "model_id": model_id, "processed": processed, "remaining": max(0, len(todo) - len(processed)), "state": out["state"], "serves_inference": out["serves_inference"]}


def kill(lab, archive, ops, model_id, reason: str) -> dict:
    _find(lab, model_id)
    for _ in range(5):                                                   # a stale key racing a KILL+RESTORE is deduplicated (created=False): re-read and try the next key
        events = ops.events(model_id)
        if OPS.derive(events)["killed"]:
            break
        n = sum(1 for e in events if e["kind"] == "KILL")
        _, created = ops.append(model_id, "KILL", f"kill-{n + 1}", {"reason": reason[:200]})
        if created:
            break
    if not OPS.derive(ops.events(model_id))["killed"]:
        raise CandidateError("KILL_NOT_RECORDED", 409)
    return model_view(lab, archive, ops, model_id)


def restore(lab, archive, ops, model_id, reason: str) -> dict:
    snap = ops.snapshot(model_id)
    view = model_view(lab, archive, ops, model_id)
    if not OPS.derive(snap["events"])["killed"]:
        raise CandidateError("MODEL_NOT_KILLED", 409)
    if view["live_checks"]["integrity_failed"] or view["live_checks"]["rights_blocked"] or view["live_checks"]["method_changed"]:
        raise CandidateError("RESTORE_REFUSED_LIVE_CHECK_FAILED", 409)
    n = sum(1 for e in snap["events"] if e["kind"] == "RESTORE")
    ops.append(model_id, "RESTORE", f"restore-{n + 1}", {"reason": reason[:200]}, expected_head=snap["head"], expected_count=snap["count"])
    return model_view(lab, archive, ops, model_id)
