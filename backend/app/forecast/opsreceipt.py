"""Operational receipt of the weekly return-range stream (audit 2026-11-24 findings I11, I12, I14). READ-ONLY and outcome-free.

Sources, all non-outcome metadata:
  * the hash-chained issuance ledger (distribution-forecasts.ndjson): origin, written time, grade, model, and which names carry five finite quantiles;
  * the scheduler's decision log (scheduled-refresh-log.ndjson): RUN_DECISION / ORIGIN_MISSED lines (decisions and times only);
  * the refresh status file (sync-status.json): the last invocation's step states;
  * the exchange calendar (tradingcal) for the scheduled weekly origins and their entry opens;
  * distconfirm.counts: the published count policy (counted weeks from issuance metadata, matured weeks from maturity headers), never a decision.
It never reads the outcome ledger, a scoring payload or the drift statistics, and it never writes anything: a missed week stays missed (nothing here
can create, backfill or replace an issue).

For each scheduled weekly opportunity since the first prospective origin it reports one state:
  PENDING        the origin session is not final yet
  OPEN           the issuance window is open and nothing is recorded yet
  ISSUED         a complete, prospective four-model issue exists (written before the entry open)
  ISSUED_PARTIAL fewer than four models were written (counted weeks with a partial issue fail the registered operational criterion)
  ISSUED_LATE    written after the entry was known (not prospective)
  ABSTAINED      an attempt ran but no record exists (for example a fit that could not be verified)
  MISSED         the window closed without a record (whether or not the scheduler accounted it)
and, per issue, the issue-time support of every leg, the four-leg intersection, the D_RISK issuance floor (>= 50% of the eligible) and the registered
four-leg floor used by the confirmation (>= 95% of the eligible)."""
from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path

SCHEMA = "TR_OPERATIONS_RECEIPT_V1"
FIRST_ORIGIN = dt.date(2026, 11, 20)
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
FINAL_AT = dt.time(16, 0)
MARGIN = dt.timedelta(minutes=45)
ISSUE_FLOOR, FOUR_LEG_FLOOR = 0.5, 0.95


def _lines(path: Path | None) -> list[dict]:
    out = []
    try:
        for line in Path(path).read_text().splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict):
                out.append(d)
    except (OSError, TypeError):
        pass
    return out


def _finite5(q) -> bool:
    try:
        return len(q) == 5 and all(math.isfinite(float(x)) for x in q)
    except (TypeError, ValueError):
        return False


def support(group: list[dict]) -> dict:
    """issue-time support of one origin's records: names per leg with five finite quantiles, the four-leg intersection and both floors."""
    from . import distshadow as DS
    legs = {}
    for b in group:
        legs[b["model"]] = {t for t, q in zip(b.get("tickers") or [], b.get("quantiles") or []) if _finite5(q)}
    eligible = max((int(b.get("eligible_count") or 0) for b in group), default=0)
    inter = set.intersection(*[legs[m] for m in DS.MODELS]) if all(m in legs for m in DS.MODELS) else set()
    d = len(legs.get("D_RISK", ()))
    return {"eligible": eligible, "per_leg": {m: len(legs[m]) for m in DS.MODELS if m in legs}, "missing_legs": [m for m in DS.MODELS if m not in legs],
            "four_leg_common": len(inter), "d_risk_share": round(d / eligible, 4) if eligible else None, "four_leg_share": round(len(inter) / eligible, 4) if eligible else None,
            "meets_issuance_floor_d_risk_50pct": bool(eligible and d / eligible >= ISSUE_FLOOR), "meets_registered_four_leg_floor_95pct": bool(eligible and len(inter) / eligible >= FOUR_LEG_FLOOR)}


def weekly_origins(first: dt.date, upto: dt.date, cal) -> list[dt.date]:
    """the scheduled weekly origins (last regular session of each ISO week) from the week of `first` through the week containing `upto`."""
    out, monday = [], first - dt.timedelta(days=first.weekday())
    while monday <= upto:
        o = cal.week_origin(monday)
        if o is not None and first <= o:
            out.append(o)
        monday += dt.timedelta(days=7)
    return out


def build(journal: Path | None, log: Path | None, sync_status: Path | None, now: dt.datetime, cal=None, first: dt.date = FIRST_ORIGIN, with_counts: bool = True) -> dict:
    from . import distshadow as DS
    from . import tradingcal as TC
    from .shadow import exclusion_scopes
    cal = cal or TC.load_default() or TC.WEEKDAY_ONLY
    raw = DS._read(journal / DS.LEDGER) if journal is not None else []
    preds = [b for b in raw if b.get("kind") == "DIST_PREDICTION" and b.get("candidate_version") == DS.CANDIDATE]
    scopes = exclusion_scopes(raw)
    by_origin: dict[str, list[dict]] = {}
    for b in preds:
        by_origin.setdefault(b["origin_session"], []).append(b)
    entries = _lines(log)
    n = now.astimezone(IST)
    weeks = []
    sched = weekly_origins(first, n.date(), cal)
    for o in sched:
        key = o.isoformat()
        final_at = dt.datetime.combine(o, FINAL_AT, IST)
        entry_open = cal.open_after(o).astimezone(IST)
        deadline = entry_open - MARGIN
        group = by_origin.get(key, [])
        attempts = [e for e in entries if e.get("kind") == "RUN_DECISION" and e.get("expected_session") == key]
        ran = [e for e in attempts if e.get("decision") == "RUN"]
        accounted = any(e.get("kind") == "ORIGIN_MISSED" and e.get("origin") == key for e in entries)
        if group:
            prospective = all(b.get("evidence_grade") == "PROSPECTIVE_SHADOW" for b in group)
            st = "ISSUED_LATE" if not prospective else ("ISSUED" if {b["model"] for b in group} >= set(DS.MODELS) else "ISSUED_PARTIAL")
        elif n < final_at:
            st = "PENDING"
        elif n <= deadline and not accounted:
            st = "OPEN"
        elif ran and not accounted:
            st = "ABSTAINED"
        else:
            st = "MISSED"
        w = {"origin": key, "weekday": o.strftime("%A"), "state": st, "entry_open_ist": entry_open.isoformat(timespec="minutes"), "deadline_ist": deadline.isoformat(timespec="minutes"),
             "attempts": len(attempts), "runs_started": len(ran), "last_decision": (attempts[-1].get("decision") if attempts else None), "last_run_outcome": (ran[-1].get("outcome") if ran else None),
             "accounted_missed_by_scheduler": accounted, "excluded_by_note": any(oo == key and (c is None or c == DS.CANDIDATE) for oo, c in scopes)}
        if group:
            first_written = min(b["written_utc"] for b in group)
            w.update({"written_utc": first_written, "models_written": sorted({b["model"] for b in group}), "support": support(group)})
        weeks.append(w)
    midweek = sorted(k for k in by_origin if dt.date.fromisoformat(k) not in sched)
    try:
        status = json.loads(Path(sync_status).read_text()) if sync_status else None
    except (OSError, ValueError):
        status = None
    last_inv = None
    if isinstance(status, dict) and isinstance(status.get("steps"), dict):
        last_inv = {s: {"status": (v or {}).get("status"), "invocation": (v or {}).get("invocation"), "expected_session": (v or {}).get("expected_session"), "coverage_through": (v or {}).get("coverage_through"),
                        "note": (v or {}).get("version") if s == "journal" else None} for s, v in status["steps"].items() if isinstance(v, dict)}
    counts = None
    if with_counts and journal is not None and preds:
        from . import distconfirm as DC
        try:
            c = DC.counts(journal, now)
            counts = {k: c.get(k) for k in ("status", "counted_weeks", "matured_weeks", "sample", "earliest_decision", "first_counted_origin", "midweek_not_counted", "invalid_counted", "receipt")}
        except Exception as e:     # noqa: BLE001
            counts = {"status": "UNKNOWN", "error": type(e).__name__}
    tally = {k: sum(1 for w in weeks if w["state"] == k) for k in ("PENDING", "OPEN", "ISSUED", "ISSUED_PARTIAL", "ISSUED_LATE", "ABSTAINED", "MISSED")}
    return {"schema": SCHEMA, "as_of_ist": n.isoformat(timespec="minutes"), "first_origin": first.isoformat(), "scheduled_opportunities": len([w for w in weeks if w["state"] != "PENDING"]),
            "tally": tally, "weeks": weeks, "midweek_issues_not_counted": midweek, "last_refresh_steps": last_inv, "confirmation_counts": counts,
            "sealed": "no outcome, hit, coverage, loss or drift statistic is read or shown here; the 26-week decision stays sealed until its gate",
            "calendar": "stored NSE holiday master" if cal.years else "weekday fallback (no stored calendar)"}
