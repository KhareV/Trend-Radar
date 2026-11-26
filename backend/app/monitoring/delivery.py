"""Consent-gated external delivery: contract, outbox and MOCK adapters only.

External delivery is OFF unless ``TR_MONITOR_DELIVERY_ENABLED=1``; even then every send needs a granted per-channel consent, an alert that still stands, the
right to send that content externally, and passes a rate limit. Recipients must be synthetic (``.invalid``/``example.*``/``mock-``). The real adapters
are stubs that refuse to run: a provider, credentials, a vendor agreement and an owner approval are separate gates (docs/RELEASE_CHECKLIST.md RB-P14-02).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import text

from app.context.sources import META, decide, source_by_id
from app.data.rights import Decision, Operation
from app.monitoring.contracts import CHANNELS
from app.monitoring.store import MAX_CONSENT_EVENTS, MonitorError, MonitorStore, digest, iso, workspace_hash

MAX_PER_CHANNEL_PER_DAY = 20
MAX_ATTEMPTS = 4
BACKOFF_MINUTES = (1, 5, 30)
SYNTHETIC_EMAIL = re.compile(r"^[A-Za-z0-9._+-]{1,64}@(?:[A-Za-z0-9-]+\.)*(?:invalid|example\.com|example\.org|example\.net|test)$")
SYNTHETIC_WEBHOOK = re.compile(r"^https://(?:[A-Za-z0-9-]+\.)*(?:invalid|example\.com|example\.org|example\.net|test)(?:/[A-Za-z0-9._~/-]{0,100})?$")
SYNTHETIC_PUSH = re.compile(r"^mock-[A-Za-z0-9_-]{4,64}$")
MINIMAL_TEXT = "A rule on your TrendRadar watchlist fired. Open the app to review what changed and its source."


def enabled() -> bool:
    return os.getenv("TR_MONITOR_DELIVERY_ENABLED") == "1"


def valid_destination(channel: str, value: str | None) -> bool:
    pattern = {"EMAIL": SYNTHETIC_EMAIL, "WEBHOOK": SYNTHETIC_WEBHOOK, "PUSH": SYNTHETIC_PUSH}[channel]
    return bool(value and pattern.fullmatch(value))


def capabilities() -> dict:
    return {"schema_version": "P14_V1", "delivery_enabled": enabled(), "mode": "MOCK_ONLY", "channels": list(CHANNELS), "real_providers": "RIGHTS_BLOCKED_AND_UNAPPROVED",
            "recipients": "SYNTHETIC_ONLY", "max_per_channel_per_day": MAX_PER_CHANNEL_PER_DAY, "max_attempts": MAX_ATTEMPTS}


# ---- adapters -----------------------------------------------------------------------------------------------------------------
class ProviderNotConfigured(RuntimeError):
    pass


@dataclass
class MockAdapter:
    """Records what WOULD be sent. No socket, no credential, no environment read. Faults are injected by tests."""
    channel: str
    sent: list[dict] = field(default_factory=list)
    seen: set[str] = field(default_factory=set)
    fault: str | None = None                    # None | "garbage" | "timeout" | "unconfigured"

    def send(self, idempotency_key: str, destination: str, message: dict) -> dict:
        if self.fault == "unconfigured":
            raise ProviderNotConfigured("no provider approved")
        if self.fault == "timeout":
            raise TimeoutError("mock provider timeout")
        if self.fault == "garbage":
            return {"ok": "maybe", "extra": object()}                              # a corrupt external response
        duplicate = idempotency_key in self.seen
        if not duplicate:
            self.seen.add(idempotency_key)
            self.sent.append({"channel": self.channel, "destination": destination, "message": message, "idempotency_key": idempotency_key})
        return {"ok": True, "provider_ref": "mock-" + idempotency_key[:12], "duplicate": duplicate}


    def forget(self, destination: str) -> None:
        """Erasure reaches the test double too: nothing about an erased recipient is retained."""
        self.sent[:] = [m for m in self.sent if m["destination"] != destination]


class RealAdapter:
    """Placeholder for a future approved provider. It cannot be constructed into a send: nothing in P14 may contact a vendor."""
    def __init__(self, channel: str):
        self.channel = channel

    def send(self, *_args, **_kwargs):
        raise ProviderNotConfigured("a real delivery provider needs separate owner, privacy, vendor and rights approval")


_ADAPTERS: dict[str, MockAdapter] = {}


def adapter_for(channel: str):
    if os.getenv("TR_MONITOR_DELIVERY_MODE", "MOCK") != "MOCK":
        return RealAdapter(channel)
    return _ADAPTERS.setdefault(channel, MockAdapter(channel))


def reset_mock_adapters() -> None:
    _ADAPTERS.clear()


def valid_response(result) -> bool:
    return isinstance(result, dict) and result.get("ok") is True and isinstance(result.get("provider_ref"), str) and 0 < len(result["provider_ref"]) <= 100


# ---- consent ------------------------------------------------------------------------------------------------------------------
def set_consent(store: MonitorStore, key: str, channel: str, state: str, destination: str | None, statement_version: str) -> dict:
    workspace = workspace_hash(key)
    token = None
    with store.write() as conn:
        store.ensure_workspace(conn, workspace)
        if state == "GRANTED" and conn.execute(text("SELECT COUNT(*) FROM tr_monitor_consent_event WHERE workspace = :w"), {"w": workspace}).scalar() >= MAX_CONSENT_EVENTS:      # withdrawing is never capped
            raise MonitorError("CONSENT_HISTORY_LIMIT", 429)
        if state == "GRANTED":
            if not valid_destination(channel, destination):
                raise MonitorError("DESTINATION_NOT_SYNTHETIC_OR_INVALID")
            token = secrets.token_urlsafe(24)
            unsub = hashlib.sha256(token.encode()).hexdigest()
            dest_hash = hashlib.sha256(destination.encode()).hexdigest()
        else:
            destination, unsub, dest_hash = None, None, None
        previous = conn.execute(text("SELECT state FROM tr_monitor_consent WHERE workspace = :w AND channel = :c"), {"w": workspace, "c": channel}).scalar()
        conn.execute(text("INSERT INTO tr_monitor_consent (workspace, channel, state, destination, statement_version, unsub_hash, updated_at) VALUES (:w, :c, :s, :d, :v, :u, :at) "
                          "ON CONFLICT(workspace, channel) DO UPDATE SET state=:s, destination=:d, statement_version=:v, unsub_hash=:u, updated_at=:at"),
                     {"w": workspace, "c": channel, "s": state, "d": destination, "v": statement_version, "u": unsub, "at": iso(store.clock())})
        if not (state == "WITHDRAWN" and previous in (None, "WITHDRAWN")):                              # repeating a withdrawal changes nothing and adds no history
            conn.execute(text("INSERT INTO tr_monitor_consent_event (workspace, channel, at, state, statement_version, destination_hash) VALUES (:w, :c, :at, :s, :v, :h)"),
                         {"w": workspace, "c": channel, "at": iso(store.clock()), "s": state, "v": statement_version, "h": dest_hash})
        cancelled = 0
        if state == "WITHDRAWN":
            cancelled = _cancel_pending(store, conn, workspace, channel, "CONSENT_WITHDRAWN")
    return {"schema_version": "P14_V1", "channel": channel, "state": state, "effective": state == "GRANTED" and enabled(), "delivery_enabled": enabled(),
            "unsubscribe_token": token, "cancelled_pending": cancelled}


def _cancel_pending(store: MonitorStore, conn, workspace: str, channel: str, reason: str) -> int:
    rows = conn.execute(text("SELECT delivery_id FROM tr_monitor_outbox WHERE workspace = :w AND channel = :c AND status IN ('PENDING','RETRY')"), {"w": workspace, "c": channel}).mappings().all()
    for row in rows:
        conn.execute(text("UPDATE tr_monitor_outbox SET status = 'SUPPRESSED', last_error = :r, updated_at = :at WHERE delivery_id = :d"), {"r": reason, "at": iso(store.clock()), "d": row["delivery_id"]})
        store.audit_delivery(conn, workspace, row["delivery_id"], "SUPPRESSED", {"reason": reason})
    return len(rows)


def unsubscribe(store: MonitorStore, token: str) -> dict:
    """The link inside every message. It needs no workspace key: possession of the token is the capability, and it only ever withdraws."""
    unsub = hashlib.sha256(token.encode()).hexdigest()
    with store.read() as conn:                                                                    # a miss never takes the write lock
        if conn.execute(text("SELECT 1 FROM tr_monitor_consent WHERE unsub_hash = :u AND state = 'GRANTED'"), {"u": unsub}).first() is None:
            return {"schema_version": "P14_V1", "state": "NO_ACTIVE_SUBSCRIPTION"}               # indistinguishable for a wrong, used or expired token
    with store.write() as conn:
        row = conn.execute(text("SELECT workspace, channel FROM tr_monitor_consent WHERE unsub_hash = :u AND state = 'GRANTED'"), {"u": unsub}).mappings().first()
        if row is None:
            return {"schema_version": "P14_V1", "state": "NO_ACTIVE_SUBSCRIPTION"}
        workspace, channel = row["workspace"], row["channel"]
        conn.execute(text("UPDATE tr_monitor_consent SET state='WITHDRAWN', destination=NULL, unsub_hash=NULL, updated_at=:at WHERE workspace=:w AND channel=:c"),
                     {"at": iso(store.clock()), "w": workspace, "c": channel})
        conn.execute(text("INSERT INTO tr_monitor_consent_event (workspace, channel, at, state, statement_version, destination_hash) VALUES (:w, :c, :at, 'WITHDRAWN', 'UNSUBSCRIBE_LINK', NULL)"),
                     {"w": workspace, "c": channel, "at": iso(store.clock())})
        _cancel_pending(store, conn, workspace, channel, "UNSUBSCRIBED")
    return {"schema_version": "P14_V1", "state": "UNSUBSCRIBED", "channel": channel}


def consents(store: MonitorStore, key: str) -> dict:
    workspace = workspace_hash(key)
    with store.read() as conn:
        rows = conn.execute(text("SELECT channel, state, statement_version, updated_at, destination FROM tr_monitor_consent WHERE workspace = :w ORDER BY channel"), {"w": workspace}).mappings().all()
    seen = {r["channel"]: r for r in rows}
    return {"schema_version": "P14_V1", "delivery_enabled": enabled(), "mode": "MOCK_ONLY", "channels": [
        {"channel": c, "state": seen[c]["state"] if c in seen else "NOT_GRANTED", "effective": c in seen and seen[c]["state"] == "GRANTED" and enabled(),
         "destination_masked": _mask(seen[c]["destination"]) if c in seen else None, "statement_version": seen[c]["statement_version"] if c in seen else None,
         "updated_at": seen[c]["updated_at"] if c in seen else None} for c in CHANNELS]}


def _mask(value: str | None) -> str | None:
    return None if not value else (value[:1] + "***" + value[-6:] if len(value) >= 16 else value[:1] + "***")


# ---- queueing and sending ---------------------------------------------------------------------------------------------------------
def enqueue(store: MonitorStore, conn, workspace: str, alert_id: str, dedupe_key: str, mode: str) -> str:
    """Called inside the alert-creating transaction, so an alert and its single outbox row commit together or not at all."""
    if mode == "IN_APP":
        return "IN_APP_ONLY"
    consent = conn.execute(text("SELECT state FROM tr_monitor_consent WHERE workspace = :w AND channel = :c"), {"w": workspace, "c": mode}).scalar()
    if not enabled():
        store.audit_alert(conn, workspace, alert_id, "DELIVERY_NOT_QUEUED", {"channel": mode, "reason": "DELIVERY_DISABLED"})
        return "DELIVERY_DISABLED"
    if consent != "GRANTED":
        store.audit_alert(conn, workspace, alert_id, "DELIVERY_NOT_QUEUED", {"channel": mode, "reason": "NO_CONSENT"})
        return "NO_CONSENT"
    idem = digest({"alert": dedupe_key, "channel": mode})
    delivery_id = "dlv_" + hashlib.sha256(f"{workspace}|{idem}".encode()).hexdigest()[:20]
    conn.execute(text("INSERT OR IGNORE INTO tr_monitor_outbox (delivery_id, workspace, alert_id, channel, idempotency_key, status, attempts, next_attempt_at, created_at, updated_at) "
                      "VALUES (:d, :w, :a, :c, :k, 'PENDING', 0, :at, :at, :at)"), {"d": delivery_id, "w": workspace, "a": alert_id, "c": mode, "k": idem, "at": iso(store.clock())})
    store.audit_delivery(conn, workspace, delivery_id, "QUEUED", {"alert_id": alert_id, "channel": mode})
    return "QUEUED"


def reopen(store: MonitorStore, conn, workspace: str, alert_id: str) -> None:
    """An alert reinstated after a same-session correction is deliverable again: rows suppressed only because it had stopped standing are reopened."""
    rows = conn.execute(text("SELECT o.delivery_id FROM tr_monitor_outbox o JOIN tr_monitor_consent c ON c.workspace = o.workspace AND c.channel = o.channel "
                             "WHERE o.workspace = :w AND o.alert_id = :a AND o.status = 'SUPPRESSED' AND o.last_error LIKE 'ALERT_%' AND c.state = 'GRANTED'"), {"w": workspace, "a": alert_id}).mappings().all()
    if not enabled():
        return                                                                                    # a disabled feature or a withdrawn channel never gets a stale alert back
    for row in rows:
        conn.execute(text("UPDATE tr_monitor_outbox SET status = 'PENDING', last_error = NULL, updated_at = :at WHERE delivery_id = :d"), {"at": iso(store.clock()), "d": row["delivery_id"]})
        store.audit_delivery(conn, workspace, row["delivery_id"], "REOPENED", {"reason": "ALERT_REINSTATED"})


def content_class(alert: dict) -> str:
    """What may leave the system. Technical observations: MINIMAL (market-data external-use rights are unknown). Context alerts: FULL only where the registry
    explicitly allows EXTERNAL_ALERT for that source; DISPLAY permission is NOT a licence to send."""
    from app.finance import service as finance
    if alert["evidence_class"] not in ("CATALYST", "VERIFIED_EVENT"):
        return "MINIMAL"
    try:
        document = json.loads(alert["summary"]).get("source", {}).get("document_id")
        context, _, blobs = finance.configured()
        access = finance.EvidenceAccess(context, blobs, finance.registry_provider(), finance.now())
        row = context.get(document) if document else None
        source = source_by_id(row["source_id"]) if row else None
        if not document or source is None or not access.metadata_ok(document):
            return "DENIED"
        return "FULL" if decide(finance.registry_provider(), source, Operation.EXTERNAL_ALERT, META, finance.now()).decision is Decision.ALLOW else "MINIMAL"
    except Exception:                                                               # an unreadable rights state is a denial, never a default allow
        return "DENIED"


def compose(alert: dict, klass: str, unsubscribe_hint: str) -> dict:
    if klass == "FULL":
        summary = json.loads(alert["summary"])
        return {"alert_id": alert["alert_id"], "text": summary.get("headline", MINIMAL_TEXT), "session_date": alert["session_date"], "unsubscribe": unsubscribe_hint, "content_class": klass}
    return {"alert_id": alert["alert_id"], "text": MINIMAL_TEXT, "unsubscribe": unsubscribe_hint, "content_class": klass}


def process(store: MonitorStore, key: str, *, limit: int = 20, fault=None) -> dict:
    """Send due outbox rows through the (mock) adapters. ``fault`` is a test hook called between the final rights check and the send."""
    workspace = workspace_hash(key)
    now = store.clock()
    results = {"sent": 0, "suppressed": 0, "retry": 0, "dead": 0, "rate_limited": 0, "skipped": 0}
    if not enabled():
        return {"schema_version": "P14_V1", "delivery_enabled": False, **results}
    with store.read() as conn:
        due = [dict(r) for r in conn.execute(text("SELECT * FROM tr_monitor_outbox WHERE workspace = :w AND status IN ('PENDING','RETRY') AND (next_attempt_at IS NULL OR next_attempt_at <= :now) "
                                                  "ORDER BY created_at, delivery_id LIMIT :n"), {"w": workspace, "now": iso(now), "n": limit}).mappings()]
    for row in due:
        with store.write() as conn:
            def settle(status: str, reason: str | None, bucket: str, **extra) -> None:
                conn.execute(text("UPDATE tr_monitor_outbox SET status=:s, last_error=:r, attempts=:a, next_attempt_at=:n, content_class=COALESCE(:c, content_class), payload_hash=COALESCE(:p, payload_hash), updated_at=:at WHERE delivery_id=:d"),
                             {"s": status, "r": reason, "a": extra.get("attempts", row["attempts"]), "n": extra.get("next"), "c": extra.get("klass"), "p": extra.get("payload_hash"), "at": iso(now), "d": row["delivery_id"]})
                store.audit_delivery(conn, workspace, row["delivery_id"], status, {"reason": reason, **{k: v for k, v in extra.items() if k in ("attempts", "klass", "payload_hash")}})
                results[bucket] += 1
            current = conn.execute(text("SELECT status FROM tr_monitor_outbox WHERE delivery_id = :d"), {"d": row["delivery_id"]}).scalar()
            if current not in ("PENDING", "RETRY"):
                results["skipped"] += 1
                continue
            consent = conn.execute(text("SELECT state, destination, unsub_hash FROM tr_monitor_consent WHERE workspace=:w AND channel=:c"), {"w": workspace, "c": row["channel"]}).mappings().first()
            if consent is None or consent["state"] != "GRANTED" or not consent["destination"]:
                settle("SUPPRESSED", "NO_CONSENT_AT_SEND_TIME", "suppressed")
                continue
            alert = conn.execute(text("SELECT * FROM tr_monitor_alert WHERE alert_id = :a"), {"a": row["alert_id"]}).mappings().first()
            if alert is None or alert["status"] not in ("ACTIVE", "ACKNOWLEDGED"):
                settle("SUPPRESSED", f"ALERT_{(alert['status'] if alert else 'MISSING')}", "suppressed")           # a retracted or superseded alert is never sent
                continue
            day = conn.execute(text("SELECT COUNT(*) FROM tr_monitor_outbox WHERE workspace=:w AND channel=:c AND status='SENT' AND updated_at >= :since"),
                               {"w": workspace, "c": row["channel"], "since": iso(now - timedelta(hours=24))}).scalar()
            if day >= MAX_PER_CHANNEL_PER_DAY:
                settle("PENDING", "RATE_LIMITED", "rate_limited", next=iso(now + timedelta(hours=1)))
                continue
            klass = content_class(dict(alert))
            if klass == "DENIED":
                settle("SUPPRESSED", "RIGHTS_DENIED_FOR_EXTERNAL_USE", "suppressed", klass=klass)
                continue
            message = compose(dict(alert), klass, "reply with the unsubscribe link in your TrendRadar settings")
            payload_hash = digest(message)
            if fault:
                fault("between-rights-and-send")
            if content_class(dict(alert)) != klass:
                settle("SUPPRESSED", "RIGHTS_CHANGED_DURING_PREPARATION", "suppressed", klass=klass)             # the final check, immediately before the adapter is called
                continue
            attempts = row["attempts"] + 1
            try:
                response = adapter_for(row["channel"]).send(row["idempotency_key"], consent["destination"], message)
            except ProviderNotConfigured as exc:
                settle("FAILED", f"PROVIDER_UNCONFIGURED: {exc}"[:200], "dead", attempts=attempts, klass=klass, payload_hash=payload_hash)
                continue
            except Exception as exc:                                                                              # timeouts and provider faults are retried with backoff
                response = {"__error__": type(exc).__name__}
            if valid_response(response):
                settle("SENT", None, "sent", attempts=attempts, klass=klass, payload_hash=payload_hash)
            elif attempts >= MAX_ATTEMPTS:
                settle("DEAD", "RETRIES_EXHAUSTED" if "__error__" in response else "INVALID_PROVIDER_RESPONSE", "dead", attempts=attempts, klass=klass, payload_hash=payload_hash)
            else:
                delay = BACKOFF_MINUTES[min(attempts - 1, len(BACKOFF_MINUTES) - 1)]
                settle("RETRY", response.get("__error__", "INVALID_PROVIDER_RESPONSE") if isinstance(response, dict) else "INVALID_PROVIDER_RESPONSE", "retry", attempts=attempts,
                       next=iso(now + timedelta(minutes=delay)), klass=klass, payload_hash=payload_hash)
    return {"schema_version": "P14_V1", "delivery_enabled": True, **results}


def outbox(store: MonitorStore, key: str) -> dict:
    workspace = workspace_hash(key)
    with store.read() as conn:
        rows = conn.execute(text("SELECT delivery_id, alert_id, channel, status, attempts, next_attempt_at, last_error, content_class, created_at, updated_at FROM tr_monitor_outbox "
                                 "WHERE workspace = :w ORDER BY created_at, delivery_id"), {"w": workspace}).mappings().all()
        audit = conn.execute(text("SELECT delivery_id, at, event, detail FROM tr_monitor_delivery_audit WHERE workspace = :w ORDER BY seq"), {"w": workspace}).mappings().all()
    return {"schema_version": "P14_V1", "deliveries": [dict(r) for r in rows], "audit": [{**dict(a), "detail": json.loads(a["detail"])} for a in audit]}
