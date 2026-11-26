"""The deterministic alert state machine.

Truth values (TRUE / FALSE / UNKNOWN) are pure functions of immutable published evidence. The machine turns a sequence of truths into at most one alert per
logical key: first-crossing, debounce, cooldown and rearm are applied per (rule version, subject), UNKNOWN never advances anything, and every write for one
evaluation happens in ONE transaction, so an interrupted run leaves no partial state and a retry is safe.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import text

from app.context import service as context_service
from app.context.dedup import primary_member
from app.finance import service as finance
from app.monitoring import catalysts as catalyst_calendar
from app.monitoring import delivery
from app.monitoring.contracts import AlertRule, CatalystChange, CatalystWithin, ContextEvent
from app.monitoring.store import KEEP_EVALUATIONS, MonitorError, MonitorStore, digest, iso, workspace_hash
from app.monitoring.technical import Observation, Truth, evaluate, observe
from app.scans.generations import GenerationPin
from app.serving.service import ServingError, configured_store, verified

EVENT_KINDS = {"SCORE_CHANGE", "RULE_STATE", "RISK_CHANGE", "FACTOR_STATUS", "CATALYST_CHANGE", "CONTEXT_EVENT"}   # the truth IS a transition between two generations
OPEN = ("ACTIVE", "ACKNOWLEDGED")
MAX_RULE_VERSIONS = 400
MAX_LISTINGS_PER_EVALUATION = 200
DISCLOSURE = "Descriptive monitoring of published data. Not a recommendation, forecast or probability."


@dataclass
class Entry:
    rule: AlertRule
    version: int
    created_at: str
    subject: str
    issuer_id: str | None
    session: str
    truth: Truth
    evidence_class: str
    evidence_ref: dict
    evidence_hash: str
    summary: dict
    available_at: str | None


@dataclass
class Gathered:
    entries: list[Entry] = field(default_factory=list)
    unknown: list[dict] = field(default_factory=list)       # (rule, subject, reason): visible to the caller, never an alert
    session: str | None = None
    current_run: str | None = None
    baseline_run: str | None = None
    catalysts: dict[str, dict] = field(default_factory=dict)
    events: dict[str, dict] = field(default_factory=dict)
    context_state: str = "NOT_REQUESTED"


def alert_id(workspace: str, dedupe_key: str) -> str:
    return "alt_" + hashlib.sha256(f"{workspace}|{dedupe_key}".encode()).hexdigest()[:24]


def dedupe_key(workspace: str, rule: AlertRule, subject: str, evidence_ref: dict) -> str:
    """Logical identity of one alert. Technical evidence is keyed by SESSION and METHOD, not by scan run, so two scans of one market day are one alert."""
    return digest({"w": workspace, "rule": rule.rule_hash, "subject": subject, "evidence": evidence_ref})


# ---- rules ------------------------------------------------------------------------------------------------------------------
def set_rules(store: MonitorStore, workspace: str, rules: list[AlertRule]) -> dict:
    """Version-controlled replacement of a workspace's rule set. An unchanged rule is not re-versioned; an absent one is retired, never deleted."""
    incoming = {r.rule_id: r for r in rules}
    if len(incoming) != len(rules):
        raise MonitorError("DUPLICATE_RULE_ID")
    added, changed, retired = 0, 0, 0
    with store.write() as conn:
        store.ensure_workspace(conn, workspace)
        if conn.execute(text("SELECT COUNT(*) FROM tr_monitor_rule WHERE workspace = :w"), {"w": workspace}).scalar() >= MAX_RULE_VERSIONS:
            raise MonitorError("RULE_HISTORY_LIMIT", 429)
        latest = {r["rule_id"]: dict(r) for r in conn.execute(text(
            "SELECT r.* FROM tr_monitor_rule r WHERE r.workspace = :w AND r.version_no = (SELECT MAX(version_no) FROM tr_monitor_rule x WHERE x.workspace = r.workspace AND x.rule_id = r.rule_id)"), {"w": workspace}).mappings()}
        for rule_id, rule in incoming.items():
            old = latest.get(rule_id)
            if old and old["status"] == "ACTIVE" and old["rule_hash"] == rule.rule_hash:
                continue
            conn.execute(text("INSERT INTO tr_monitor_rule (workspace, rule_id, version_no, rule_hash, status, payload, created_at) VALUES (:w, :r, :v, :h, 'ACTIVE', :p, :at)"),
                         {"w": workspace, "r": rule_id, "v": (old["version_no"] + 1) if old else 1, "h": rule.rule_hash, "p": rule.canonical(), "at": iso(store.clock())})
            changed, added = (changed + 1, added) if old else (changed, added + 1)
        for rule_id, old in latest.items():
            if rule_id not in incoming and old["status"] == "ACTIVE":
                conn.execute(text("INSERT INTO tr_monitor_rule (workspace, rule_id, version_no, rule_hash, status, payload, created_at) VALUES (:w, :r, :v, :h, 'RETIRED', :p, :at)"),
                             {"w": workspace, "r": rule_id, "v": old["version_no"] + 1, "h": old["rule_hash"], "p": old["payload"], "at": iso(store.clock())})
                retired += 1
    return {"added": added, "changed": changed, "retired": retired}


def active_rules(conn, workspace: str) -> list[tuple[AlertRule, int, str]]:
    rows = conn.execute(text(
        "SELECT r.* FROM tr_monitor_rule r WHERE r.workspace = :w AND r.version_no = (SELECT MAX(version_no) FROM tr_monitor_rule x WHERE x.workspace = r.workspace AND x.rule_id = r.rule_id) "
        "AND r.status = 'ACTIVE' ORDER BY r.rule_id"), {"w": workspace}).mappings().all()
    out = []
    for r in rows:
        rule = AlertRule.model_validate_json(r["payload"])
        first = conn.execute(text("SELECT MIN(created_at) FROM tr_monitor_rule WHERE workspace = :w AND rule_id = :r AND status = 'ACTIVE' AND version_no > "
                                  "COALESCE((SELECT MAX(version_no) FROM tr_monitor_rule WHERE workspace = :w AND rule_id = :r AND status = 'RETIRED'), 0)"), {"w": workspace, "r": r["rule_id"]}).scalar()
        out.append((rule, r["version_no"], first or r["created_at"]))        # editing a rule keeps its cutoff; retiring and re-adding it starts afresh
    return out


# ---- gathering truths --------------------------------------------------------------------------------------------------------
def _headline_technical(rule: AlertRule, obs: Observation, truth: Truth) -> tuple[str, dict]:
    kind, d = rule.condition.kind, truth.detail
    if kind == "SCORE_CHANGE":
        unit = "points" if rule.condition.metric == "composite_score" else "positions"
        before, now = (obs.score_before, obs.score_now) if rule.condition.metric == "composite_score" else (obs.rank_before, obs.rank_now)
        return f"{rule.condition.metric.replace('_', ' ')} moved {d['change']:+g} {unit} ({before} to {now})", {"metric": rule.condition.metric, "change": d["change"], "before": before, "now": now}
    if kind == "LEVEL":
        return f"{rule.condition.metric.replace('_', ' ')} is {d['value']:g} ({rule.condition.op.replace('GTE', 'at or above').replace('LTE', 'at or below')} {d['level']:g})", {"value": d["value"], "level": d["level"]}
    if kind == "RULE_STATE":
        return f"setup criterion {rule.condition.criterion_id} changed from {d['before']} to {d['after']}", {"criterion": rule.condition.criterion_id, "before": d["before"], "after": d["after"]}
    if kind == "FACTOR_STATUS":
        return f"factor {rule.condition.factor_id} data status changed from {d['before']} to {d['after']} (a data-health change, not a price signal)", dict(d, factor=rule.condition.factor_id)
    return f"{rule.condition.metric} changed {d['pct_change']:+.2f}% between comparable generations", {"metric": rule.condition.metric, "pct_change": d["pct_change"]}


def _technical_entry(rule, version, created, obs: Observation, watchlist: str) -> Entry:
    truth = evaluate(rule.condition, obs)
    ref = {"kind": "TECHNICAL", "session": obs.session_date, "method": obs.method_version, "observed": truth.detail}      # the observation that mattered, not the scan run
    headline, changed = _headline_technical(rule, obs, truth) if truth.value else ("", {})
    summary = {"headline": headline, "class": "TECHNICAL_OBSERVATION", "what_changed": changed,
               "reason": f"Rule {rule.rule_id} ({rule.condition.kind}) is satisfied on comparable generations.", "method": {"method_version": obs.method_version, "rule_hash": rule.rule_hash},
               "source": {"scan_run_id": obs.scan_run_id, "manifest_sha256": obs.manifest_sha256, "baseline": obs.baseline, "session_date": obs.session_date},
               "availability": obs.published_at, "relevance": f"{obs.listing_id} is on watchlist {watchlist}.", "disclosure": DISCLOSURE}
    return Entry(rule, version, created, obs.listing_id, obs.issuer_id, obs.session_date, truth, "TECHNICAL_OBSERVATION", ref,
                 digest({"ref": ref, "t": truth.value}), summary, obs.published_at)


def gather(store: MonitorStore, workspace: str, rules: list[tuple[AlertRule, int, str]], watchlists: dict[str, set[str]], *, include_context: bool, now: datetime) -> Gathered:
    out = Gathered()
    applicable = []
    for rule, version, created in rules:
        members = watchlists.get(rule.watchlist_id)
        if members is None:
            out.unknown.append({"rule_id": rule.rule_id, "subject": None, "reason": "WATCHLIST_NOT_SUBMITTED"})
            continue
        applicable.append((rule, version, created, sorted(set(rule.listing_ids) & members)))
    try:
        generations = configured_store()
        pin = generations.pin()
    except ServingError as exc:
        generations, pin = None, None
        out.unknown.append({"rule_id": None, "subject": None, "reason": f"GENERATIONS_{exc.code}"})
    observations: dict[str, Observation | ServingError] = {}
    if pin is not None and pin.scan_run_id:
        out.current_run = pin.scan_run_id
        for listing in sorted({l for _, _, _, ls in applicable for l in ls}):
            try:
                observations[listing] = observe(generations, listing, pin.scan_run_id, pin.manifest_digest)
            except ServingError as exc:
                observations[listing] = exc
        sessions = {o.session_date for o in observations.values() if isinstance(o, Observation)}
        out.session = sorted(sessions)[-1] if sessions else None
        base = [o.baseline for o in observations.values() if isinstance(o, Observation) and o.baseline]
        out.baseline_run = base[0]["scan_run_id"] if base else None
    needs_context = include_context and any(not r.technical for r, *_ in applicable)
    catalysts, events, context_error = {}, {}, None
    if needs_context:
        try:
            for item in catalyst_calendar.build(at=now)[0]:
                catalysts[item["catalyst_id"]] = item
            events = _visible_context_events(now)
            out.context_state = "AVAILABLE"
        except (finance.FinanceError, context_service.ContextError) as exc:
            context_error = exc.code
            out.context_state = f"UNAVAILABLE_{exc.code}"
    elif any(not r.technical for r, *_ in applicable):
        out.context_state = "NOT_REQUESTED"
    out.catalysts, out.events = catalysts, events
    for rule, version, created, listings in applicable:
        for listing in listings:
            obs = observations.get(listing)
            if rule.technical:
                if obs is None or isinstance(obs, ServingError):
                    out.unknown.append({"rule_id": rule.rule_id, "subject": listing, "reason": getattr(obs, "code", "NO_GENERATION")})
                    continue
                entry = _technical_entry(rule, version, created, obs, rule.watchlist_id)
                if entry.truth.value is None:
                    out.unknown.append({"rule_id": rule.rule_id, "subject": listing, "reason": entry.truth.reason})
                    continue
                out.entries.append(entry)
                continue
            if obs is None or isinstance(obs, ServingError) or obs.issuer_id is None or obs.instrument_id is None:
                out.unknown.append({"rule_id": rule.rule_id, "subject": listing, "reason": "IDENTITY_UNRESOLVED"})
                continue
            if not needs_context or context_error:
                out.unknown.append({"rule_id": rule.rule_id, "subject": listing, "reason": "CONTEXT_NOT_REQUESTED" if not include_context else f"CONTEXT_{context_error}"})
                continue
            out.entries.extend(_context_entries(rule, version, created, obs, catalysts, events, now))
    seen, unique = set(), []
    for entry in out.entries:                                           # two listings of one issuer (or an aliased security) produce ONE issuer-level subject
        key = (entry.rule.rule_id, entry.version, entry.subject)
        if key not in seen:
            seen.add(key)
            unique.append(entry)
    out.entries = unique
    return out


def _visible_context_events(now: datetime) -> dict[str, dict]:
    context, knowledge, blobs = finance.configured()
    access = finance.EvidenceAccess(context, blobs, finance.registry_provider(), finance.now())
    visible, groups, _ = finance._visible_events(knowledge, access, now, None)
    result = {}
    for row in visible:
        if "OCCURRED_AFTER_AVAILABLE" in json.loads(row["time_flags_json"]):
            continue                                                    # a scheduled event is a catalyst, not an occurrence
        result[row["event_id"]] = {**row, "members": groups.get(row["cluster_id"], [])}
    return result


def _context_entries(rule: AlertRule, version, created, obs: Observation, catalysts: dict, events: dict, now: datetime) -> list[Entry]:
    cond, issuer, out = rule.condition, obs.issuer_id, []
    relevance = f"{obs.listing_id} (issuer {issuer}) is on watchlist {rule.watchlist_id}."
    cutoff = iso(rule.source_cutoff) if rule.source_cutoff else None
    if isinstance(cond, (CatalystWithin, CatalystChange)):
        for item in catalysts.values():
            if issuer not in item["issuer_ids"] or (cutoff and item["available_at"] > cutoff):
                continue
            if isinstance(cond, CatalystWithin):
                if cond.event_types and item["event_type"] not in cond.event_types:
                    continue
                # A catalyst announced after the rule existed was certainly not in the window before; one that predates the rule has no known history.
                truth = Truth(catalyst_calendar.meets(item, cond.min_confidence) and item["lifecycle"] == "UPCOMING" and 0 <= item["days_until"] <= cond.days, None,
                              {"days_until": item["days_until"]}, prev=False if item["available_at"] > created else None)
                ref = {"kind": "CATALYST", "catalyst_id": item["catalyst_id"], "scheduled_date": item["scheduled_date"]}
                headline = f"{item['event_type'].replace('_', ' ').lower()} scheduled for {item['scheduled_date']} ({item['date_confidence'].lower()}, {item['days_until']} days away)"
            else:
                # A CHANGE is a transition observed after the rule existed: a revision that moved the date or cancelled the event, or confirmed an earlier statement. First sight of an unchanged catalyst is not one.
                changed = item["available_at"] > created and (item["state"] in ("RESCHEDULED", "CANCELLED") or item["revision_no"] > 1)
                truth = Truth(changed and item["state"] in cond.changes, None, {"state": item["state"]})
                ref = {"kind": "CATALYST", "catalyst_id": item["catalyst_id"], "scheduled_date": item["scheduled_date"], "state": item["state"]}
                headline = f"{item['event_type'].replace('_', ' ').lower()} catalyst is now {item['state'].lower()} ({item['scheduled_date']})"
            summary = {"headline": headline, "class": "CATALYST", "what_changed": {"state": item["state"], "scheduled_date": item["scheduled_date"], "previous_date": item["previous_date"],
                                                                                    "date_confidence": item["date_confidence"], "timezone": item["timezone"]},
                       "reason": f"Rule {rule.rule_id} matches a dated source statement ({item['state_reason']}).", "method": {"rule_hash": rule.rule_hash, "calendar": "P14_CATALYSTS_V1"},
                       "source": {"source_id": item["source"]["source_id"], "document_id": item["source"]["document_id"], "event_id": item["event_id"], "claims": item["source_claim_ids"]},
                       "availability": item["available_at"], "relevance": relevance, "disclosure": DISCLOSURE}
            out.append(Entry(rule, version, created, f"{issuer}:{item['catalyst_id']}", issuer, now.date().isoformat(), truth, "CATALYST", ref,
                             digest({"c": item["catalyst_id"], "s": item["state"], "d": item["scheduled_date"], "t": truth.value}), summary, item["available_at"]))
        return out
    seen_clusters = set()
    for event in sorted(events.values(), key=lambda e: (e["available_at"], e["event_id"])):
        if (issuer not in json.loads(event["issuer_ids_json"]) or event["status"] != "ACTIVE" or not event["pit_eligible"] or event["cluster_id"] in seen_clusters
                or event["event_type"] == "UNKNOWN"):
            continue
        if cond.event_types and event["event_type"] not in cond.event_types:
            continue
        members = event["members"] or [event]
        primary = primary_member(members) or event
        if primary["event_id"] != event["event_id"]:
            continue                                                    # a syndicated duplicate never raises its own alert
        seen_clusters.add(event["cluster_id"])
        verified = primary["source_authority"] >= 3
        if not verified or event["available_at"] <= created or (cutoff and event["available_at"] > cutoff):
            continue                                                    # an unverified report, or news from before the rule existed, is digest material, not an alert
        ref = {"kind": "EVENT", "cluster_id": event["cluster_id"], "event_id": primary["event_id"], "revision_no": primary["revision_no"]}
        summary = {"headline": f"new confirmed-source {event['event_type'].replace('_', ' ').lower()} event available", "class": "VERIFIED_EVENT",
                   "what_changed": {"event_type": event["event_type"], "occurred_date": event["occurred_date"], "revision_no": primary["revision_no"], "reports_in_cluster": len(members)},
                   "reason": f"Rule {rule.rule_id} matches a new event from an official source.", "method": {"rule_hash": rule.rule_hash, "taxonomy": event["taxonomy_version"]},
                   "source": {"source_id": primary["source_id"], "document_id": primary["document_id"], "event_id": primary["event_id"], "cluster_id": event["cluster_id"]},
                   "availability": primary["available_at"], "relevance": relevance, "disclosure": DISCLOSURE}
        out.append(Entry(rule, version, created, f"{issuer}:{event['cluster_id']}", issuer, now.date().isoformat(), Truth(True, None, {}), "VERIFIED_EVENT", ref,
                         digest({"e": primary["event_id"], "r": primary["revision_no"]}), summary, primary["available_at"]))
    return out


# ---- the state machine --------------------------------------------------------------------------------------------------------
def _initial(entry: Entry) -> dict:
    """State of a subject never seen before. A STATE condition that is already true at first sight has not 'crossed' anything."""
    event_like = entry.rule.condition.kind in EVENT_KINDS
    armed = (not entry.rule.first_crossing) or event_like or entry.truth.prev is False
    return {"truth": entry.truth.prev, "armed": armed, "streak": 0, "since_fire": None}


def step(entry: Entry, base: dict) -> tuple[dict, str]:
    """(new state, outcome) for one qualifying observation. Outcomes: FIRE | SUPPRESSED_COOLDOWN | HOLD | IDLE."""
    rule, truth = entry.rule, entry.truth.value
    state = dict(base)
    if state["since_fire"] is not None:
        state["since_fire"] += 1                                         # one more evaluated session since the last alert
    cooldown_ok = state["since_fire"] is None or state["since_fire"] > rule.cooldown_sessions
    if rule.rearm == "AFTER_COOLDOWN" and not rule.first_crossing and not state["armed"] and cooldown_ok and state["since_fire"] is not None:
        state["armed"] = True
    if truth is False:
        state["streak"] = 0
        if rule.rearm == "ON_STATE_CHANGE" or rule.first_crossing:
            state["armed"] = True                                        # leaving the true state re-arms: the next true is a genuine crossing
        state["truth"] = False
        return state, "IDLE"
    state["streak"] += 1
    state["truth"] = True
    if not state["armed"] or state["streak"] < rule.debounce_sessions + 1:
        return state, "HOLD"
    if not cooldown_ok:
        return state, "SUPPRESSED_COOLDOWN"
    state["armed"], state["since_fire"] = rule.condition.kind in EVENT_KINDS, 0           # a transition is judged afresh each session; a LEVEL must go false before it can cross again
    return state, "FIRE"


def _load_state(conn, workspace: str, entry: Entry):
    key = f"{entry.version}|{entry.subject}"
    row = conn.execute(text("SELECT * FROM tr_monitor_rule_state WHERE workspace = :w AND rule_id = :r AND subject = :s"), {"w": workspace, "r": entry.rule.rule_id, "s": key}).mappings().first()
    return key, (dict(row) if row else None)


def _save_state(conn, workspace: str, entry: Entry, key: str, row: dict | None, new: dict, pre: dict, now: str) -> None:
    params = {"w": workspace, "r": entry.rule.rule_id, "s": key, "ls": entry.session, "t": None if new["truth"] is None else int(new["truth"]), "a": int(new["armed"]), "k": new["streak"],
              "f": new["since_fire"], "h": entry.evidence_hash, "p": json.dumps(pre), "u": now}
    if row is None:
        conn.execute(text("INSERT INTO tr_monitor_rule_state (workspace, rule_id, subject, last_session, truth, armed, streak, since_fire, evidence_hash, pre_json, updated_at) "
                          "VALUES (:w, :r, :s, :ls, :t, :a, :k, :f, :h, :p, :u)"), params)
    else:
        conn.execute(text("UPDATE tr_monitor_rule_state SET last_session=:ls, truth=:t, armed=:a, streak=:k, since_fire=:f, evidence_hash=:h, pre_json=:p, updated_at=:u "
                          "WHERE workspace=:w AND rule_id=:r AND subject=:s"), params)


def _state_of(row: dict) -> dict:
    return {"truth": None if row["truth"] is None else bool(row["truth"]), "armed": bool(row["armed"]), "streak": row["streak"], "since_fire": row["since_fire"]}


def _set_status(store: MonitorStore, conn, workspace: str, alert: dict, status: str, reason: str, *, superseded_by: str | None = None) -> None:
    conn.execute(text("UPDATE tr_monitor_alert SET status = :s, status_at = :at, status_reason = :r, superseded_by = COALESCE(:b, superseded_by) WHERE alert_id = :a"),
                 {"s": status, "at": iso(store.clock()), "r": reason, "b": superseded_by, "a": alert["alert_id"]})
    store.audit_alert(conn, workspace, alert["alert_id"], status, {"reason": reason, "from": alert["status"], "superseded_by": superseded_by})


def apply(store: MonitorStore, conn, workspace: str, gathered: Gathered, eval_id: str) -> dict:
    """Everything an evaluation writes. Called inside the caller's single write transaction."""
    stamp = iso(store.clock())
    created, existing, suppressed, corrected, retracted, superseded, queued, reinstated = [], 0, [], [], [], [], {}, []
    new_by_chain: dict[str, str] = {}
    for entry in gathered.entries:
        key, row = _load_state(conn, workspace, entry)
        same_session = row is not None and row["last_session"] == entry.session
        if same_session and row["evidence_hash"] == entry.evidence_hash:
            existing += 1                                               # an identical observation of an already-evaluated session changes nothing
            continue
        pre = json.loads(row["pre_json"]) if same_session else (_state_of(row) if row else _initial(entry))
        new, outcome = step(entry, pre)
        dkey = dedupe_key(workspace, entry.rule, entry.subject, entry.evidence_ref)
        aid = alert_id(workspace, dkey)
        found = conn.execute(text("SELECT * FROM tr_monitor_alert WHERE workspace = :w AND dedupe_key = :k"), {"w": workspace, "k": dkey}).mappings().first()
        open_same = [dict(r) for r in conn.execute(text(
            "SELECT * FROM tr_monitor_alert WHERE workspace = :w AND rule_id = :r AND rule_version = :v AND subject = :s AND session_date = :d AND status IN ('ACTIVE','ACKNOWLEDGED')"),
            {"w": workspace, "r": entry.rule.rule_id, "v": entry.version, "s": entry.subject, "d": entry.session}).mappings()] \
            if same_session and entry.evidence_class == "TECHNICAL_OBSERVATION" else []     # context revisions are handled by the evidence sweep below
        if outcome == "FIRE":
            if found is None:
                conn.execute(text(
                    "INSERT INTO tr_monitor_alert (alert_id, workspace, dedupe_key, rule_id, rule_version, rule_hash, subject, issuer_id, kind, evidence_class, evidence_ref, summary, session_date, "
                    "available_at, created_at, status, status_at, status_reason, superseded_by, eval_id) VALUES (:id, :w, :k, :r, :v, :h, :s, :i, :kind, :c, :ref, :sum, :sess, :av, :at, 'ACTIVE', :at, NULL, NULL, :e)"),
                    {"id": aid, "w": workspace, "k": dkey, "r": entry.rule.rule_id, "v": entry.version, "h": entry.rule.rule_hash, "s": entry.subject, "i": entry.issuer_id,
                     "kind": entry.rule.condition.kind, "c": entry.evidence_class, "ref": json.dumps(entry.evidence_ref, sort_keys=True), "sum": json.dumps(entry.summary, sort_keys=True, default=str),
                     "sess": entry.session, "av": entry.available_at, "at": stamp, "e": eval_id})
                store.audit_alert(conn, workspace, aid, "CREATED", {"rule_id": entry.rule.rule_id, "rule_version": entry.version, "eval_id": eval_id, "evidence_hash": entry.evidence_hash})
                created.append(aid)
                for old in open_same:                                   # the same observation, corrected: the earlier alert no longer stands
                    _set_status(store, conn, workspace, old, "SUPERSEDED", "SOURCE_CORRECTED_SAME_SESSION", superseded_by=aid)
                    superseded.append(old["alert_id"])
                queued[aid] = delivery.enqueue(store, conn, workspace, aid, dkey, entry.rule.delivery_mode)
                new_by_chain[f"{entry.rule.rule_id}|{entry.subject}"] = aid
            elif same_session and found["status"] in ("SUPERSEDED", "RETRACTED") and entry.evidence_class == "TECHNICAL_OBSERVATION":
                # The same observation returned after a correction was itself corrected back: the earlier alert stands again, and anything that replaced it does not.
                _set_status(store, conn, workspace, dict(found), "ACTIVE", "REINSTATED_SAME_SESSION")
                reinstated.append(found["alert_id"])
                delivery.reopen(store, conn, workspace, found["alert_id"])
                for old in open_same:
                    if old["alert_id"] != found["alert_id"]:
                        _set_status(store, conn, workspace, old, "SUPERSEDED", "SOURCE_CORRECTED_SAME_SESSION", superseded_by=found["alert_id"])
                        superseded.append(old["alert_id"])
            else:
                existing += 1                                           # the logical key already exists: same session re-scanned, or the same event re-read
                if same_session and found["status"] in OPEN:
                    store.audit_alert(conn, workspace, found["alert_id"], "REEVALUATED_UNCHANGED_KEY", {"eval_id": eval_id})
        else:
            if outcome == "SUPPRESSED_COOLDOWN":
                suppressed.append({"rule_id": entry.rule.rule_id, "subject": entry.subject})
            for old in open_same:
                # The same session now evaluates differently (a correction): the earlier alert no longer stands.
                _set_status(store, conn, workspace, old, "RETRACTED", "SOURCE_CORRECTED_SAME_SESSION")
                corrected.append(old["alert_id"])
        _save_state(conn, workspace, entry, key, row, new, pre, stamp)
    # catalysts and events that changed under existing alerts
    for alert in conn.execute(text("SELECT * FROM tr_monitor_alert WHERE workspace = :w AND status IN ('ACTIVE','ACKNOWLEDGED','DISMISSED') AND evidence_class IN ('CATALYST','VERIFIED_EVENT')"),
                              {"w": workspace}).mappings().all():
        alert = dict(alert)
        if alert["alert_id"] in created:
            continue                                                    # an alert born in this very evaluation already describes the current evidence
        ref = json.loads(alert["evidence_ref"])
        verdict = _context_verdict(ref, gathered)
        if verdict is None:
            continue
        status, reason = verdict
        successor = next((aid for chain, aid in new_by_chain.items() if chain.startswith(f"{alert['rule_id']}|{alert['issuer_id']}:")), None)
        if alert["status"] == "DISMISSED":
            store.audit_alert(conn, workspace, alert["alert_id"], "ANNOTATED", {"reason": reason, "note": "dismissed alert; underlying evidence changed"})
            continue
        _set_status(store, conn, workspace, alert, status, reason, superseded_by=successor if status == "SUPERSEDED" else None)
        (retracted if status == "RETRACTED" else superseded).append(alert["alert_id"])
    return {"created": created, "reinstated": reinstated, "delivery": queued, "unchanged": existing, "suppressed_cooldown": suppressed, "corrected": corrected, "retracted": retracted, "superseded": superseded}


def _context_verdict(ref: dict, gathered: Gathered) -> tuple[str, str] | None:
    """What a context alert should become given the evidence visible now; None = still standing (or not decidable here)."""
    if gathered.context_state != "AVAILABLE":
        return None                                                     # an unavailable provider is not a retraction
    if ref["kind"] == "CATALYST":
        item = gathered.catalysts.get(ref["catalyst_id"])
        if item is None or "state" in ref:
            return None                                                 # a change NOTICE (rescheduled / cancelled) records something that happened; it is not retracted by it
        if item["state"] == "CANCELLED":
            return "RETRACTED", "CATALYST_CANCELLED"
        if item["scheduled_date"] != ref["scheduled_date"]:
            return "SUPERSEDED", "CATALYST_RESCHEDULED"
        return None
    event = gathered.events.get(ref["event_id"])
    if event is None:
        return None
    if event["status"] == "WITHDRAWN":
        return "RETRACTED", "EVENT_WITHDRAWN"
    if event["status"] == "SUPERSEDED":
        return "SUPERSEDED", "EVENT_REVISED"
    return None


# ---- orchestration -------------------------------------------------------------------------------------------------------------
def evaluate_workspace(store: MonitorStore, key: str, watchlists: list[dict], *, include_context: bool = True, fault=None) -> dict:
    """Idempotent, restart-safe evaluation. ``fault`` is a test hook that raises inside the write transaction."""
    workspace = workspace_hash(key)
    members = {w["watchlist_id"]: set(w["listing_ids"]) for w in watchlists}
    now = store.clock()
    if len({l for w in watchlists for l in w["listing_ids"]}) > MAX_LISTINGS_PER_EVALUATION:
        raise MonitorError("TOO_MANY_LISTINGS", 422)
    with store.read() as conn:
        rules = active_rules(conn, workspace)
    if not rules:
        return {"schema_version": "P14_V1", "state": "NO_RULES", "created": [], "unchanged": 0, "unknown": [], "evaluation": None}
    gathered = gather(store, workspace, rules, members, include_context=include_context, now=now)
    request_hash = digest({"rules": [(r.rule_hash, v) for r, v, _ in rules], "members": {k: sorted(v) for k, v in members.items()}, "session": gathered.session,
                           "run": gathered.current_run, "ctx": include_context, "entries": [e.evidence_hash for e in gathered.entries]})
    eval_id = "ev_" + uuid.uuid4().hex[:20]                              # one row per attempt, however often the same request repeats
    with store.write() as conn:                                         # an interrupted earlier attempt is closed out, never resumed half-way
        store.assert_live(conn, workspace)
        conn.execute(text("DELETE FROM tr_monitor_evaluation WHERE workspace = :w AND eval_id NOT IN (SELECT eval_id FROM tr_monitor_evaluation WHERE workspace = :w ORDER BY started_at DESC, rowid DESC LIMIT :k)"),
                     {"w": workspace, "k": KEEP_EVALUATIONS})
        conn.execute(text("UPDATE tr_monitor_evaluation SET status = 'INTERRUPTED', finished_at = :at WHERE workspace = :w AND status = 'STARTED'"), {"w": workspace, "at": iso(now)})
        conn.execute(text("INSERT INTO tr_monitor_evaluation (eval_id, workspace, request_hash, session_date, current_run, baseline_run, status, started_at) VALUES (:e, :w, :h, :s, :c, :b, 'STARTED', :at)"),
                     {"e": eval_id, "w": workspace, "h": request_hash, "s": gathered.session, "c": gathered.current_run, "b": gathered.baseline_run, "at": iso(now)})
    with store.write() as conn:
        store.assert_live(conn, workspace)
        if fault:
            fault("before-apply")
        summary = apply(store, conn, workspace, gathered, eval_id)
        if fault:
            fault("after-apply")
        summary["unknown"] = gathered.unknown
        summary["context"] = gathered.context_state
        conn.execute(text("UPDATE tr_monitor_evaluation SET status = 'COMPLETED', finished_at = :at, summary = :s WHERE eval_id = :e"),
                     {"at": iso(store.clock()), "s": json.dumps({k: v for k, v in summary.items() if k != "unknown"}, default=str), "e": eval_id})
    return {"schema_version": "P14_V1", "state": "COMPLETED", "evaluation": {"eval_id": eval_id, "session_date": gathered.session, "current_run": gathered.current_run, "baseline_run": gathered.baseline_run}, **summary}


# ---- reading and acting on alerts ---------------------------------------------------------------------------------------------------
def _hidden(alert: dict, cache: dict | None = None) -> str | None:
    """Rights are re-checked at READ time: a stored alert never outlives the right to show what it says."""
    try:
        if alert["evidence_class"] in ("CATALYST", "VERIFIED_EVENT"):
            summary = json.loads(alert["summary"])
            document = summary.get("source", {}).get("document_id")
            if cache is not None and "access" in cache:
                access = cache["access"]
            else:
                context, _, blobs = finance.configured()
                access = finance.EvidenceAccess(context, blobs, finance.registry_provider(), finance.now())
                if cache is not None:
                    cache["access"] = access                                  # one rights context per request, with its per-document decisions
            return None if document and access.metadata_ok(document) else "RIGHTS_WITHHELD"
        source = json.loads(alert["summary"]).get("source", {})
        generations = configured_store()
        run, manifest = source.get("scan_run_id"), source.get("manifest_sha256")
        if run and manifest:                                                      # the generation's own rights/integrity gate, for THIS alert's pin
            key = (run, manifest)
            if cache is not None and key in cache:
                return cache[key]
            try:
                verified(generations, GenerationPin(0, run, manifest))
                outcome = None
            except ServingError as exc:
                outcome = f"GENERATION_{exc.code}"
            if cache is not None:
                cache[key] = outcome
            return outcome
    except (finance.FinanceError, context_service.ContextError):
        return "CONTEXT_UNAVAILABLE_OR_RIGHTS_WITHHELD"
    except ServingError as exc:
        return f"GENERATION_{exc.code}"
    return None


def alert_view(alert: dict, *, audit: list[dict] | None = None, cache: dict | None = None) -> dict:
    hidden = _hidden(alert, cache)
    summary = json.loads(alert["summary"])
    if hidden:
        # Everything that could reveal WHAT or WHEN is dropped: only the lifecycle remains.
        summary = {"withheld": True, "reason": hidden, "class": summary.get("class"), "disclosure": DISCLOSURE}
        alert = {**alert, "subject": "withheld", "issuer_id": None, "kind": "WITHHELD", "session_date": None, "available_at": None, "dedupe_key": "withheld",
                 "status_reason": None, "status_at": None}
        audit = None if audit is None else [{"at": a["at"], "action": "LIFECYCLE_EVENT", "detail": {}} for a in audit]
    return {"alert_id": alert["alert_id"], "rule_id": alert["rule_id"], "rule_version": alert["rule_version"], "rule_hash": alert["rule_hash"], "kind": alert["kind"],
            "evidence_class": alert["evidence_class"], "subject": alert["subject"], "issuer_id": alert["issuer_id"], "session_date": alert["session_date"], "available_at": alert["available_at"],
            "created_at": alert["created_at"], "status": alert["status"], "status_at": alert["status_at"], "status_reason": alert["status_reason"], "superseded_by": alert["superseded_by"],
            "dedupe_key": alert["dedupe_key"], "summary": summary, "display": "WITHHELD" if hidden else "SHOWN", **({"audit": audit} if audit is not None else {})}


def list_alerts(store: MonitorStore, key: str, *, status: str | None, limit: int) -> dict:
    workspace = workspace_hash(key)
    with store.read() as conn:
        rows = conn.execute(text("SELECT * FROM tr_monitor_alert WHERE workspace = :w AND (:s IS NULL OR status = :s) ORDER BY created_at DESC, alert_id LIMIT :n"), {"w": workspace, "s": status, "n": limit}).mappings().all()
    cache: dict = {}
    return {"schema_version": "P14_V1", "alerts": [alert_view(dict(r), cache=cache) for r in rows]}


def get_alert(store: MonitorStore, key: str, alert_id_: str) -> dict:
    workspace = workspace_hash(key)
    with store.read() as conn:
        row = conn.execute(text("SELECT * FROM tr_monitor_alert WHERE workspace = :w AND alert_id = :a"), {"w": workspace, "a": alert_id_}).mappings().first()
        if row is None:
            raise MonitorError("ALERT_NOT_FOUND", 404)                  # another workspace's alert is indistinguishable from an absent one
        audit = [{"at": a["at"], "action": a["action"], "detail": json.loads(a["detail"])} for a in conn.execute(
            text("SELECT * FROM tr_monitor_alert_audit WHERE workspace = :w AND alert_id = :a ORDER BY seq"), {"w": workspace, "a": alert_id_}).mappings()]
    return alert_view(dict(row), audit=audit)


def act(store: MonitorStore, key: str, alert_id_: str, action: str) -> dict:
    workspace = workspace_hash(key)
    target = {"ACKNOWLEDGE": "ACKNOWLEDGED", "DISMISS": "DISMISSED"}[action]
    with store.write() as conn:
        row = conn.execute(text("SELECT * FROM tr_monitor_alert WHERE workspace = :w AND alert_id = :a"), {"w": workspace, "a": alert_id_}).mappings().first()
        if row is None:
            raise MonitorError("ALERT_NOT_FOUND", 404)
        row = dict(row)
        if row["status"] == target:
            pass                                                        # repeating an action is a no-op, not a second audit entry
        elif row["status"] in ("RETRACTED", "SUPERSEDED") or (target == "ACKNOWLEDGED" and row["status"] == "DISMISSED"):
            raise MonitorError("ALERT_STATE_FINAL", 409)
        else:
            _set_status(store, conn, workspace, row, target, "USER_ACTION")
    return get_alert(store, key, alert_id_)
