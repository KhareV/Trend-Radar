"""One model registry for the research tournament (docs/forecasting/model-registry.json). It records what was actually done to each candidate and refuses statuses that are not backed by evidence:
a paper review, a licence check or a download is never recorded as a performance evaluation, a smoke test needs a measured Mac observation, and any performance status needs a hindcast run reference with
its evidence grade and holdout state. There is no second forecasting backend: this file only describes candidates; estimation lives in hindcast.py."""
from __future__ import annotations

import json
from pathlib import Path

STATUSES = ("RESEARCHED", "SOURCE_VERIFIED", "LICENSE_VERIFIED", "CHECKPOINT_VERIFIED", "RESOURCE_PREFLIGHT", "LOADED", "SMOKE_TESTED", "ZERO_SHOT_EVALUATED", "LOCALLY_TRAINED", "FULL_HISTORICAL_EVALUATION",
            "SHADOW_PROSPECTIVE", "INSUFFICIENT_DATA", "DEFERRED_WITH_REASON", "REJECTED", "NOT_RUN")
EVIDENCE_LABELS = ("TRUE_PIT_REPLAY", "RECONSTRUCTED_PRICE_HINDCAST", "RETROSPECTIVE_PRETRAINED_CHECKPOINT", "RETROSPECTIVE_FEATURE_RECONSTRUCTION", "CURRENT_SURVIVOR_CONDITIONED", "PROSPECTIVE_SHADOW", "NONE")
TIERS = (0, 1, 2, 3)
REQUIRED = ("id", "tier", "family", "name", "official_sources", "licence", "licence_verified", "weight_revision", "release_date", "pretraining", "nse_overlap_risk", "inputs", "output", "runtime", "checkpoint_size",
            "historical_data_eligibility", "mac_measurement", "results_ref", "status", "reason", "evidence_label")
# statuses that assert something was RUN need evidence of that run
NEEDS_MAC = ("RESOURCE_PREFLIGHT", "LOADED", "SMOKE_TESTED", "ZERO_SHOT_EVALUATED", "LOCALLY_TRAINED", "FULL_HISTORICAL_EVALUATION", "SHADOW_PROSPECTIVE")
NEEDS_RESULTS = ("ZERO_SHOT_EVALUATED", "FULL_HISTORICAL_EVALUATION", "SHADOW_PROSPECTIVE")
NEEDS_REVISION = ("CHECKPOINT_VERIFIED", "RESOURCE_PREFLIGHT", "LOADED", "SMOKE_TESTED", "ZERO_SHOT_EVALUATED", "FULL_HISTORICAL_EVALUATION", "SHADOW_PROSPECTIVE")
PRETRAINED_FAMILIES = ("financial_foundation", "general_foundation")


def validate(registry: dict) -> list[str]:
    errs: list[str] = []
    seen: set[str] = set()
    for e in registry.get("models", []):
        i = e.get("id", "?")
        missing = [k for k in REQUIRED if k not in e]
        if missing:
            errs.append(f"{i}: missing {missing}")
            continue
        if i in seen:
            errs.append(f"{i}: duplicate id")
        seen.add(i)
        if e["status"] not in STATUSES:
            errs.append(f"{i}: unknown status {e['status']}")
        if e["tier"] not in TIERS:
            errs.append(f"{i}: unknown tier")
        if e["evidence_label"] not in EVIDENCE_LABELS:
            errs.append(f"{i}: unknown evidence label")
        if not e["official_sources"] and e["status"] not in ("RESEARCHED", "NOT_RUN", "DEFERRED_WITH_REASON", "INSUFFICIENT_DATA", "REJECTED"):
            errs.append(f"{i}: {e['status']} without an official source")
        if e["status"] in ("LICENSE_VERIFIED",) and not e["licence_verified"]:
            errs.append(f"{i}: LICENSE_VERIFIED but licence_verified is false")
        if e["status"] in NEEDS_MAC and not (isinstance(e["mac_measurement"], dict) and {"peak_rss_mb", "latency_s", "date"} <= set(e["mac_measurement"])):
            errs.append(f"{i}: {e['status']} needs a measured Mac observation (peak_rss_mb, latency_s, date)")
        if e["status"] in NEEDS_RESULTS and not (isinstance(e["results_ref"], dict) and {"run", "evidence_grade", "holdout_state"} <= set(e["results_ref"])):
            errs.append(f"{i}: {e['status']} needs results_ref with run, evidence_grade and holdout_state")
        if e["status"] in NEEDS_REVISION and not (isinstance(e["weight_revision"], str) and len(e["weight_revision"]) >= 7 and e["weight_revision"] != "NOT_VERIFIED"):
            errs.append(f"{i}: {e['status']} needs a verified weight revision")
        if e["status"] == "FULL_HISTORICAL_EVALUATION" and (e["results_ref"] or {}).get("holdout_state") == "DEVELOPMENT_EXPOSED":
            errs.append(f"{i}: a development-exposed period cannot support FULL_HISTORICAL_EVALUATION as confirmation")
        if e["family"] in PRETRAINED_FAMILIES and e["status"] in ("ZERO_SHOT_EVALUATED", "FULL_HISTORICAL_EVALUATION") and e["evidence_label"] not in ("RETROSPECTIVE_PRETRAINED_CHECKPOINT", "PROSPECTIVE_SHADOW"):
            errs.append(f"{i}: a pretrained checkpoint cannot carry a point-in-time label; use RETROSPECTIVE_PRETRAINED_CHECKPOINT or PROSPECTIVE_SHADOW")
        if not str(e["reason"]).strip():
            errs.append(f"{i}: a reason is required")
    return errs


def load(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))
