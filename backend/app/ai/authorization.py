"""A stable fingerprint of CURRENT authoritative rights across a complete read pass.

No new registry is created. These are metadata-only snapshots of accepted P01,
P10/P11 and optional P15 authorities. A revision or expiry anywhere during the
final authorization pass makes the response fail closed, including early-source
revocation triggered by a later source read.
"""
import hashlib
import json
import os
from dataclasses import asdict
from concurrent.futures import TimeoutError
import time

from app.ai.workers import TOOL_WORKERS, WorkerCapacity

from app.ai import policy, tools
from app.context import service as context
from app.finance import service as finance


def _registry(registry, at):
    if registry is None:
        return None
    return [{"record":asdict(r), "decision":asdict(registry.decide(provider=r.provider,dataset=r.dataset,jurisdiction=r.jurisdiction,
                                                                  operation=r.operation,asset_field=r.asset_field,at=at))} for r in registry.records]


def signature(plan):
    """None is an unavailable authority and must never count as stable authorization."""
    try:
        state = {
            "finance":_registry(finance.registry_provider(),finance.now()),
            "context":_registry(context.registry_provider(),context.now()),
            "phases":sorted(policy.ACCEPTED_PHASES),
            "optional":sorted(policy.optional_enabled()),
            "flags":{name:os.getenv(name) for name in ("AI_ENABLED","TR_ASSISTANT_FIXTURE_MODE","TR_SERVING_FIXTURE_MODE","TR_CONTEXT_FIXTURE_MODE",
                                                       "TR_MONITOR_FIXTURE_MODE","TR_LAB_FIXTURE_MODE","TR_REPLAY_FIXTURE_MODE","TR_EVENT_STUDIES_FIXTURE_MODE")},
            "configuration":{name:hashlib.sha256((os.getenv(name) or "").encode()).hexdigest() for name in ("TR_SERVING_DB_PATH","TR_SERVING_PRIVATE_ROOT","TR_CONTEXT_DB_PATH","TR_CONTEXT_BLOB_ROOT","TR_MONITOR_DB_PATH","TR_ARCHIVE_DB_PATH","TR_ARCHIVE_ROOT","TR_LAB_DB_PATH")},
            "workspace_binding":hashlib.sha256((policy.fixture_workspace() or "").encode()).hexdigest(),
        }
        if any(s.tool in ("run_existing_research","read_event_studies") and s.eligibility.state=="ELIGIBLE" for s in plan.steps):
            from app.research import replay
            _,archive=tools._lab_readers()
            registry=replay.registry_provider()
            state["archive"]={"state":archive.state(),"registry":_registry(registry,archive.clock()),"datasets":[
                {key:row.get(key) for key in ("dataset_id","status","rights_mode","rights_json","manifest_hash","content_hash")}
                | {"current_rights":replay.rights_state(row,registry,archive.clock())} for row in archive.datasets()]}
        if any(s.tool == "read_event_studies" and s.eligibility.state == "ELIGIBLE" for s in plan.steps):
            from app.research.event_study import service as event_studies
            state["current_event_evidence"] = event_studies.current_evidence_provider(archive)
        raw=json.dumps(state,sort_keys=True,separators=(",",":"),default=str)
        return hashlib.sha256(raw.encode()).hexdigest()
    except Exception:  # no authority error or private record is returned or logged
        return None


def snapshot(plan,deadline):
    """Fingerprint work is itself bounded and uses the existing fixed worker ceiling."""
    if time.monotonic() >= deadline:
        return None
    try:
        future=TOOL_WORKERS.submit(signature,plan)
        return future.result(timeout=max(.001,min(10,deadline-time.monotonic())))
    except (TimeoutError,WorkerCapacity):
        return None
