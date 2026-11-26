"""Request-level composition for the P14 routes: workspace capability check, typed errors, no side effects beyond the monitoring store."""
from __future__ import annotations

import re
from datetime import datetime

from app.monitoring import catalysts as catalyst_calendar
from app.monitoring import delivery, digest, engine
from app.monitoring.contracts import AlertRule, ConsentRequest, EvaluateRequest, RulesRequest
from app.monitoring.store import MonitorError, MonitorStore, configured_store, utc_now, workspace_hash
from app.monitoring.technical import observe
from app.serving.service import ServingError, configured_store as generation_store

KEY = re.compile(r"^[A-Za-z0-9_-]{32,128}$")


def store() -> MonitorStore:
    result = configured_store()
    result.require_active()
    return result


def key_of(raw: str | None) -> str:
    if not raw or not KEY.fullmatch(raw) or len(set(raw)) < 12:
        raise MonitorError("WORKSPACE_KEY_REQUIRED", 401)          # a random client-held capability: not an account, not an identity
    return raw


def capabilities() -> dict:
    try:
        state = configured_store().state()
    except MonitorError as exc:
        state = "DISABLED" if exc.status == 403 else "NOT_INITIALISED"
    return {"schema_version": "P14_V1", "rights_mode": "SYNTHETIC_ONLY", "state": state, "delivery": delivery.capabilities(),
            "privacy": {"server_holds": ["opaque workspace key (hashed)", "rule definitions", "listing identifiers of submitted watchlists", "alert instances and audit trail", "consent records"],
                        "never_sent": ["notes", "thesis text", "watchlist names", "tags"]},
            "limits": {"rules": 100, "watchlists": 20, "listings_per_watchlist": 200}}


def put_rules(raw_key: str, body: RulesRequest) -> dict:
    return {"schema_version": "P14_V1", **engine.set_rules(store(), workspace_hash(key_of(raw_key)), body.rules)}


def get_rules(raw_key: str) -> dict:
    s = store()
    with s.read() as conn:
        return {"schema_version": "P14_V1", "rules": [{"version": v, "created_at": created, **rule.model_dump(mode="json"), "rule_hash": rule.rule_hash}
                                                       for rule, v, created in engine.active_rules(conn, workspace_hash(key_of(raw_key)))]}


def evaluate(raw_key: str, body: EvaluateRequest, *, fault=None) -> dict:
    return engine.evaluate_workspace(store(), key_of(raw_key), [w.model_dump() for w in body.watchlists], include_context=body.include_context, fault=fault)


def alerts(raw_key: str, status: str | None, limit: int) -> dict:
    return engine.list_alerts(store(), key_of(raw_key), status=status, limit=limit)


def alert(raw_key: str, alert_id: str) -> dict:
    return engine.get_alert(store(), key_of(raw_key), alert_id)


def act(raw_key: str, alert_id: str, action: str) -> dict:
    return engine.act(store(), key_of(raw_key), alert_id, action)


def catalysts(listing_ids: list[str]) -> dict:
    gens = generation_store()
    pin = gens.pin()
    if pin.scan_run_id is None:
        raise ServingError("NO_DATA", 404)
    issuers, unresolved = {}, []
    for listing in sorted(set(listing_ids)):
        try:
            obs = observe(gens, listing, pin.scan_run_id, pin.manifest_digest)
        except ServingError as exc:
            unresolved.append({"listing_id": listing, "reason": exc.code})
            continue
        if obs.issuer_id:
            issuers.setdefault(obs.issuer_id, []).append(listing)
        else:
            unresolved.append({"listing_id": listing, "reason": "IDENTITY_UNRESOLVED"})
    items, meta = catalyst_calendar.build(at=store().clock(), issuer_ids=set(issuers))
    return {"schema_version": "P14_V1", "rights_mode": "SYNTHETIC_ONLY", "as_of": meta["as_of"], "catalysts": items, "withheld": meta["withheld"], "unresolved": unresolved,
            "issuers": issuers}


def get_digest(body: dict) -> dict:
    since = body["since"]
    return digest.build(watchlists=body["watchlists"], since=since, now=store().clock(), include_context=body["include_context"])


def put_consent(raw_key: str, body: ConsentRequest) -> dict:
    return delivery.set_consent(store(), key_of(raw_key), body.channel, body.state, body.destination, body.statement_version)


def get_consent(raw_key: str) -> dict:
    return delivery.consents(store(), key_of(raw_key))


def unsubscribe(token: str) -> dict:
    return delivery.unsubscribe(store(), token)


def deliver(raw_key: str, limit: int, *, fault=None) -> dict:
    return delivery.process(store(), key_of(raw_key), limit=limit, fault=fault)


def outbox(raw_key: str) -> dict:
    return delivery.outbox(store(), key_of(raw_key))


def erase(raw_key: str) -> dict:
    counts = store().erase(workspace_hash(key_of(raw_key)))
    return {"schema_version": "P14_V1", "erased": True, "rows_removed": sum(counts.values())}
