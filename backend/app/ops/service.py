"""Read-only, bounded fixture operational health over authoritative stores.

Missing/unmeasured evidence never becomes healthy. No schema migration, source
fetch, scheduler, research execution or AI inference is performed by a probe.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import time

from app.ops.config import ai_switch_on, configured_fixture, _read_private, OpsError
from app.ops.contracts import HealthResponse, OpsHealth
from app.ops.telemetry import METRICS


def _row(component, status="UNCONFIGURED", reason="NOT_CONFIGURED", coverage=None, last=None, latency=None):
    return OpsHealth(component=component, status=status, last_success=last, latency=latency,
                     coverage=coverage or {}, rights_mode="SYNTHETIC_ONLY" if status in ("AVAILABLE", "DEGRADED", "DISABLED") else "BLOCKED" if status == "BLOCKED" else "UNCONFIGURED",
                     alert_level="INFO" if status in ("AVAILABLE", "DISABLED") else "CRITICAL" if status in ("UNAVAILABLE", "BLOCKED") else "WARNING", reason=reason)


def _bound(cfg, raw):
    if not raw:
        raise OpsError("NOT_CONFIGURED")
    path = Path(raw)
    if not path.is_absolute() or path.is_symlink() or not path.resolve().is_relative_to(cfg.root):
        raise OpsError("FIXTURE_STORE_OUTSIDE_WORKSPACE")
    return path


def _counts(path, query):
    # SQL is always a fixed trusted literal, never an API/model argument.
    if not path.is_file() or path.is_symlink():
        raise OpsError("STORE_UNAVAILABLE")
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=.1) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=100")
        return conn.execute(query).fetchall()


def health(optional_components=None):
    cfg = configured_fixture(validate_paths=False)
    at = datetime.now(timezone.utc)
    metrics = METRICS.snapshot()
    components = [_row("api", "AVAILABLE", "BOUNDED_LOCAL_MEASUREMENTS", {"requests": metrics["requests"], "errors": metrics["errors"], "p50_ms": metrics["p50_ms"], "p95_ms": metrics["p95_ms"], "sample_capacity": metrics["sample_capacity"], "retention_seconds": metrics["retention_seconds"]}, metrics["last_success"], metrics["p95_ms"]),
                  _row("configuration", "AVAILABLE", "DISPOSABLE_FIXTURE_PROOF_VERIFIED")]
    bad_config = False
    for key, low, high in (("SCHEDULER_HOUR_UTC",0,23),("SCHEDULER_MINUTE_UTC",0,59),("STALE_SCAN_MAX_AGE_HOURS",1,8760)):
        raw = os.getenv(key)
        if raw is not None:
            try:
                bad_config = bad_config or not low <= int(raw) <= high
            except ValueError:
                bad_config = True
    if bad_config:
        components[1] = _row("configuration", "BLOCKED", "INVALID_OPERATIONAL_CONFIGURATION")
    elif os.getenv("AUTO_SCAN_ON_STARTUP", "false").lower() in ("true", "1", "yes") or os.getenv("DISABLE_SCHEDULER", "1").lower() not in ("true", "1", "yes"):
        components[1] = _row("configuration", "DEGRADED", "UNAUTHORIZED_STARTUP_FLAGS_IGNORED")
    pin = store = None
    if os.getenv("TR_SERVING_FIXTURE_MODE") == "1":
        started = time.perf_counter()
        try:
            _bound(cfg, os.getenv("TR_SERVING_DB_PATH")); _bound(cfg, os.getenv("TR_SERVING_PRIVATE_ROOT"))
            from app.serving.service import configured_store, verified
            store = configured_store(); pin = store.pin()
            manifest, items, published = verified(store, pin)
            if len(items) > 2000:
                raise OpsError("HEALTH_POPULATION_LIMIT")
            age = max(0, (at - datetime.fromisoformat(published.replace("Z", "+00:00"))).total_seconds())
            coverage = {"expected": manifest["expected_count"], "accounted": manifest["accounted_count"], "eligible": manifest["eligible_count"], "scan_run_id": pin.scan_run_id, "manifest_sha256": pin.manifest_digest, "pointer_version": pin.pointer_version, "age_seconds": round(age, 3)}
            stale = age > 86400
            components.append(_row("publication", "DEGRADED" if stale else "AVAILABLE", "STALE_GENERATION" if stale else "VERIFIED_PINNED_GENERATION", coverage, datetime.fromisoformat(published.replace("Z", "+00:00")), (time.perf_counter()-started)*1000))
            components.append(_row("source_rights", "AVAILABLE", "CURRENT_SYNTHETIC_GENERATION_RIGHTS", {"denials_observed": metrics["events"]["rights_denied"], "revocations_observed": metrics["events"]["revocation"]}, at))
        except Exception:
            METRICS.event("publication_failed")
            components += [_row("publication", "UNAVAILABLE", "GENERATION_VERIFICATION_FAILED"), _row("source_rights", "UNAVAILABLE", "CURRENT_RIGHTS_UNCONFIRMED", {"denials_observed": metrics["events"]["rights_denied"], "revocations_observed": metrics["events"]["revocation"]})]
    else:
        components += [_row("publication"), _row("source_rights", "BLOCKED", "SOURCE_RIGHTS_NOT_CONFIGURED")]
    try:
        root = _bound(cfg, os.getenv("TR_OPS_SNAPSHOT_ROOT"))
        from app.serving.snapshot import read_snapshot
        manifest, rows = read_snapshot(root)
        if pin is None or manifest["scan_run_id"] != pin.scan_run_id or manifest["manifest_sha256"] != pin.manifest_digest:
            raise OpsError("STATIC_LIVE_GENERATION_MISMATCH")
        components.append(_row("snapshot", "AVAILABLE", "VERIFIED_SAME_GENERATION", {"items": len(rows), "scan_run_id": manifest["scan_run_id"]}, at))
    except Exception:
        components.append(_row("snapshot", "UNAVAILABLE" if os.getenv("TR_OPS_SNAPSHOT_ROOT") else "UNCONFIGURED", "SNAPSHOT_UNCONFIRMED"))
    try:
        data = _counts(cfg.database, "SELECT state,COUNT(*) FROM tr_ops_job GROUP BY state")
        values = {key.lower(): count for key, count in data if key in ("PENDING", "RUNNING", "SUCCEEDED", "EXHAUSTED")}
        components.append(_row("jobs", "DEGRADED" if values.get("exhausted", 0) else "AVAILABLE", "BOUNDED_FIXTURE_QUEUE", values))
    except Exception:
        components.append(_row("jobs"))
    # No external provider exists. A zero-error counter is not provider readiness.
    components.append(_row("providers", "BLOCKED", "EXTERNAL_PROVIDERS_NOT_AUTHORIZED", {"failures_observed": metrics["events"]["provider_failed"], "quarantine_observed": metrics["events"]["quarantine"]}))
    try:
        metadata = json.loads(_read_private(cfg.control_root / "backup-health.json", 4096))
        from app.ops.recovery import RecoveryManager
        report = RecoveryManager(cfg.root, Path(metadata["backup_root"]), Path(metadata["authority_root"])).verify_backup(metadata["backup_id"])
        if report["integrity"] != "PASS":
            raise OpsError("BACKUP_UNCONFIRMED")
        components.append(_row("backup", "AVAILABLE", "INTEGRITY_ONLY_NOT_RESTORE_AUTHORITY", {"bytes": report["bytes"], "members": report["member_count"]}, datetime.fromisoformat(metadata["checked_at"])))
    except Exception:
        components.append(_row("backup", "UNAVAILABLE" if (cfg.control_root / "backup-health.json").exists() else "UNCONFIGURED", "BACKUP_UNCONFIRMED"))
    try:
        if os.getenv("TR_MONITOR_FIXTURE_MODE") != "1":
            raise OpsError("DISABLED")
        rows = _counts(_bound(cfg, os.getenv("TR_MONITOR_DB_PATH")), "SELECT COUNT(*) FROM tr_monitor_consent_event")
        components.append(_row("monitor", "AVAILABLE", "FIXTURE_CONSENT_LEDGER_READ_ONLY", {"consent_events": rows[0][0]}))
    except Exception:
        components.append(_row("monitor", "UNAVAILABLE" if os.getenv("TR_MONITOR_FIXTURE_MODE") == "1" else "DISABLED", "MONITOR_UNAVAILABLE" if os.getenv("TR_MONITOR_FIXTURE_MODE") == "1" else "MONITOR_DISABLED"))
    enabled = any(os.getenv(k) == "1" for k in ("TR_REPLAY_FIXTURE_MODE", "TR_LAB_FIXTURE_MODE", "TR_EVENT_STUDIES_FIXTURE_MODE", "TR_CANDIDATE_MODELS_FIXTURE_MODE"))
    components.append(_row("research", "BLOCKED" if os.getenv("TR_CANDIDATE_MODELS_KILL") == "1" else "DEGRADED" if enabled else "DISABLED", "GLOBAL_MODEL_KILL_ACTIVE" if os.getenv("TR_CANDIDATE_MODELS_KILL") == "1" else "OPTIONAL_RESEARCH_NOT_EXECUTED" if enabled else "OPTIONAL_RESEARCH_DISABLED"))
    try:
        if not (ai_switch_on() and os.getenv("TR_ASSISTANT_FIXTURE_MODE") == "1"):
            raise OpsError("DISABLED")
        path = _bound(cfg, os.getenv("TR_ASSISTANT_DB_PATH"))
        values = _counts(path, "SELECT COALESCE(SUM(cost_micros),0),COALESCE(SUM(CASE WHEN status='RESERVED' THEN reserved_micros ELSE 0 END),0),COUNT(*) FROM tr_assistant_usage")[0]
        components.append(_row("assistant", "AVAILABLE", "LOCAL_USAGE_ONLY_EXTERNAL_OFF", {"spent_synthetic_micros": values[0], "reserved_synthetic_micros": values[1], "usage_records": values[2]}))
    except Exception:
        components.append(_row("assistant", "UNAVAILABLE" if (ai_switch_on() and os.getenv("TR_ASSISTANT_FIXTURE_MODE") == "1") else "DISABLED", "ASSISTANT_UNAVAILABLE" if (ai_switch_on() and os.getenv("TR_ASSISTANT_FIXTURE_MODE") == "1") else "ASSISTANT_DISABLED"))
    # Never release two different generation epochs as an apparently current view.
    if store is not None and pin is not None:
        try:
            verified(store, pin)  # fresh rights/integrity decision before release
            changed = store.pin() != pin
            state, reason = "DEGRADED", "GENERATION_CHANGED_DURING_HEALTH"
        except Exception:
            changed = True
            state, reason = "UNAVAILABLE", "FINAL_GENERATION_AUTHORIZATION_FAILED"
        if changed:
            components = [c.model_copy(update={"status": state, "reason": reason, "alert_level": "WARNING" if state == "DEGRADED" else "CRITICAL"}) if c.component in ("publication", "snapshot", "source_rights") else c for c in components]
    return HealthResponse(measured_at=at, components=components, limits={"max_request_bytes":262144, "max_in_flight":4, "telemetry_samples":512, "telemetry_retention_seconds":3600}, optional_components={k:v for k,v in (optional_components or {}).items() if k in ("replay", "lab", "event_studies", "candidates", "assistant") and v in ("AVAILABLE", "UNAVAILABLE")})
