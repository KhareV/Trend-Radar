"""Archive-free synthetic panel for P18 calibration and adversarial tests. It implements the ``Panel`` surface the P18 service uses, so the REAL fit/selection/test code runs on it.

Features are drawn independently per date (a known cross-section carries no memory); labels are overlapping moving sums of innovations (serial dependence), optionally with sector
shocks, heavy tails or a variance regime shift. ``signal`` adds a predictable component of ``momentum_12_1`` to the label; signal=0 is a world with NO predictable relation.
"""
from __future__ import annotations

import math
import random
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from app.research.candidates.contracts import CandidateSpec
from app.research.candidates.panel import DateInput
from app.research.lab import walkforward as wf

FACTORS = ("rs_raw", "momentum_12_1", "high_proximity", "excess_return_63")


def make_spec(*, horizon=5, every=5, sessions=400, test=160, alphas=(0.1, 1.0, 10.0), lookbacks=(), legacy=False, **over) -> dict:
    first = date(2024, 1, 1)
    last = first + timedelta(days=sessions * 2)
    candidates = [{"candidate_id": "sector_z", "method": "SECTOR_REL_ROBUST_Z"}, {"candidate_id": "ridge", "method": "RIDGE_RANK", "ridge_alphas": list(alphas)}]
    if lookbacks:
        candidates.append({"candidate_id": "regime", "method": "REGIME_RIDGE", "ridge_alphas": [1.0], "vol_lookbacks": list(lookbacks)})
    spec = {"title": "Synthetic calibration world", "hypothesis": "Sector-relative factor ranks order the next-week return cross-section.",
            "null_hypothesis": "Factor ranks carry no information about the next-week return cross-section.", "research_family": "p18_synthetic", "archive_as_of": "2026-03-01T00:00:00+00:00",
            "universe_id": "U_SYN", "benchmark_id": "BENCH:SYN", "target": {"horizon_sessions": horizon, "entry": "NEXT_OPEN", "signal_cutoff_minutes_after_close": 60},
            "cohort": {"sector_policy": "SECTOR_RELATIVE", "min_cohort_size": 5}, "rebalance": {"start_date": first.isoformat(), "end_date": last.isoformat(), "every_n_sessions": every},
            "features": {"names": list(FACTORS), "clip_c": 3.0, "missing_policy": "DROP_ROW"}, "candidates": candidates, "search_budget": 24,
            "baseline": {"deterministic": "EQUAL_WEIGHT_SECTOR_REL_RANK", "legacy": "LEGACY_V1_SAVED" if legacy else "NONE"},
            "adoption": {"min_test_dates": 20, "min_median_cohort": 8, "min_ic_margin": 0.02, "max_mean_turnover": 0.95, "require_legacy_comparison": legacy, "observation_domain": "CONTROLLED_SYNTHETIC_STABLE_DIRECTION"},
            "split_plan": {"mode": "EXPANDING", "train_sessions": 60, "validation_sessions": 40, "step_sessions": 40, "embargo_sessions": 2, "test_sessions": test},
            "negative_control": {"draws": 30, "seed": 11}, "sensitivity": {"horizons": [], "weight_draws": 5}}
    for k, v in over.items():
        spec[k] = {**spec[k], **v} if isinstance(v, dict) and isinstance(spec.get(k), dict) else v
    return spec


class SyntheticPanel:
    def __init__(self, spec: CandidateSpec, *, listings=48, sessions=400, seed=1, signal=0.0, kind="iid", sectors=4, sector_missing=None, rho=0.95, drift_sd=0.4, sector_level=False):
        self.spec = spec
        self.H = spec.target.horizon_sessions
        first = date(2024, 1, 1)
        self.sessions = [SimpleNamespace(date=(first + timedelta(days=i)).isoformat(), close_utc=datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)) for i in range(sessions)]
        self.data = SimpleNamespace(ceiling=None, labels=lambda: ["SYNTHETIC_EXAMPLE"], sessions=self.sessions, benchmark_id="BENCH:SYN")
        set_observation_process(self, "CONTROLLED_SYNTHETIC_STABLE_DIRECTION")
        rng = random.Random(seed)
        ids = [f"L{i:02d}" for i in range(listings)]
        self.ids, self.sector_of = ids, {lid: f"SEC{i % sectors}" for i, lid in enumerate(ids)}
        T = sessions + self.H + 2
        def innovation(t):
            scale = 2.0 if kind == "regime" and t > T // 2 else 1.0
            if kind == "heavy_t3":
                u = rng.gauss(0, 1)
                chi = sum(rng.gauss(0, 1) ** 2 for _ in range(3))
                return scale * u / math.sqrt(chi / 3.0) / math.sqrt(3.0)
            return scale * rng.gauss(0, 1)
        sector_shock = {(s, t): (rng.gauss(0, 1) if kind == "sector_shock" else 0.0) for s in set(self.sector_of.values()) for t in range(T)}
        e = {lid: [innovation(t) + sector_shock[(self.sector_of[lid], t)] for t in range(T)] for lid in ids}
        if kind == "ar08":
            for lid in ids:
                for t in range(1, T):
                    e[lid][t] = 0.8 * e[lid][t - 1] + 0.6 * e[lid][t]
        self.raw, self.labels_by = {}, {}
        persistent = kind == "persistent_null"             # persistent factors AND persistent listing effects that are NOT related to them: the chance cross-sectional association repeats on every date
        sec_drift = {sec: rng.gauss(0, drift_sd) for sec in set(self.sector_of.values())}
        drift = {lid: (sec_drift[self.sector_of[lid]] if sector_level else rng.gauss(0, drift_sd)) for lid in ids} if persistent else {lid: 0.0 for lid in ids}
        sec_x = {sec: {f: 0.0 for f in FACTORS} for sec in sec_drift}
        prev = None
        for d in range(sessions):
            x = {lid: {"momentum_12_1": rng.gauss(0, 1), "high_proximity": rng.gauss(0, 1), "excess_return_63": rng.gauss(0, 1)} for lid in ids}
            if persistent and prev is not None:
                x = {lid: {f: rho * prev[lid][f] + math.sqrt(1 - rho ** 2) * v for f, v in x[lid].items()} for lid in ids}
            if persistent and sector_level:                       # a persistent SECTOR-level factor component, unrelated to the persistent sector-level label drift
                for sec in sec_x:
                    sec_x[sec] = {f: rho * v + math.sqrt(1 - rho ** 2) * rng.gauss(0, 1) for f, v in sec_x[sec].items()}
                x = {lid: {f: v + 1.5 * sec_x[self.sector_of[lid]][f] for f, v in x[lid].items()} for lid in ids}
            prev = {lid: dict(v) for lid, v in x.items()}
            for lid in ids:
                x[lid]["rs_raw"] = 0.6 * x[lid]["momentum_12_1"] + 0.8 * rng.gauss(0, 1)
                if sector_missing and self.sector_of[lid] == sector_missing:
                    x[lid]["excess_return_63"] = None
            self.raw[d] = x
            self.labels_by[d] = {lid: sum(e[lid][d + 1:d + 1 + self.H]) / math.sqrt(self.H) + signal * x[lid]["momentum_12_1"] + drift[lid] for lid in ids}
        vol_rng = random.Random(seed + 77)
        self.vols = [0.01 * (2.0 if kind == "regime" and d > sessions // 2 else 1.0) * (1 + 0.4 * math.sin(d / 17.0)) + 0.001 * vol_rng.random() for d in range(sessions)]
        self._cache = {}

    def purge(self):
        return wf.purge_length(self.H, self.spec.rebalance.every_n_sessions)

    def decisions(self, seg):
        grid = wf.decision_grid(len(self.sessions), self.spec.rebalance.every_n_sessions)
        out = wf.admissible(grid, tuple(seg), self.purge())
        if len(out) < wf.MIN_REBALANCES:
            from app.research.lab.contracts import LabError
            raise LabError("TOO_FEW_REBALANCES_IN_SEGMENT", 422)
        return out

    def cutoff(self, d):
        return self.sessions[d].close_utc

    def date(self, d):
        if d not in self._cache:
            sectors = dict(self.sector_of) if self.spec.cohort.sector_policy == "SECTOR_RELATIVE" else {lid: None for lid in self.ids}
            self._cache[d] = DateInput(d, self.sessions[d].date, self.sessions[d].close_utc.isoformat(), "OK", list(self.ids), self.raw[d], sectors, {}, None, {lid: 1e7 for lid in self.ids}, None, [], "VALID_PIT_REPLAY")
        return self._cache[d]

    def labels(self, d):
        if self.data.ceiling is not None and self.sessions[min(len(self.sessions) - 1, d + self.H + 1)].date > self.data.ceiling:
            from app.research.candidates.contracts import CandidateError
            raise CandidateError("LABEL_BEYOND_CEILING", 500)
        return dict(self.labels_by[d])

    def vol(self, d, lookback):
        return self.vols[d] if d >= lookback else None

    @staticmethod
    def regime_label(vol, threshold):
        return None if vol is None else ("HIGH" if vol > threshold else "LOW")

    def bench_return(self, d):
        return 0.0

    def saved_generations(self):
        return []

    def corporate_action_effect(self, d):
        return {"state": "UNAVAILABLE", "labels": 0}


def run_pipeline(spec_dict: dict, **world) -> dict:
    """The REAL search/selection/locked-test code on a SyntheticPanel (no registry, no archive). Returns adoption state plus the raw payloads."""
    from app.research.candidates import service as S
    from app.research.candidates.contracts import canonical_spec, coerce_spec, enumerate_trials
    spec = coerce_spec(spec_dict)
    s = canonical_spec(spec)
    panel = world.pop("_panel", None) or SyntheticPanel(spec, **world)
    plan = wf.build(len(panel.sessions), s["split_plan"], purge_max=panel.purge())
    wf.check_chronology(plan)
    trials = enumerate_trials(spec)
    m = {"plan": plan, "trials": trials, "manifest_hash": "sim"}
    panel.data.ceiling = panel.sessions[plan["final_pool"][1]].date
    rows = S._Rows(panel, spec)
    runs = {}
    for t in trials:
        try:
            rec, vs, vp, la = S._run_trial(rows, panel, spec, t, plan)
        except Exception as exc:                                    # mirrors S.search: a failed configuration is a recorded FAILED trial
            rec, vs, vp, la = {**t, "status": "FAILED", "folds": [], "validation_score": None, "baseline_validation_score": None, "reason": getattr(exc, "code", type(exc).__name__)}, {}, {}, {}
        runs[t["trial_id"]] = (rec, vs, vp, la)
    sel = S._select(rows, panel, spec, s, trials, plan, runs, "sim", with_diagnostics=False)
    out = {"panel": panel, "spec": spec, "plan": plan, "selection": sel, "runs": runs, "rows": rows, "manifest": m, "state": sel["outcome"] if not sel["selected"] else None}
    if sel["selected"]:
        panel.data.ceiling = None
        out["test"] = S._evaluate_test(rows, panel, spec, sel["artifact"], m, with_diagnostics=False)
        out["state"] = out["test"]["adoption"]["state"]
    return out


def set_observation_process(panel, process):
    """Bind a fixture-author process assertion to an in-memory manifest."""
    import hashlib
    import json
    from pathlib import Path
    from app.research.archive_contracts import digest_json
    manifest = {"coverage": {"p18_observation_domain": {"process": process, "generator_hash": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}}}
    panel.data.view = SimpleNamespace(refs={"PRICE_BARS": [{"dataset_id": "synthetic_panel", "rights_mode": "SYNTHETIC_ONLY", "manifest_json": json.dumps(manifest), "manifest_hash": digest_json(manifest)}]})
