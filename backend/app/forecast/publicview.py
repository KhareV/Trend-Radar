"""The ONE server-side public projection of the forecast journals (audit 2026-11-24 findings I01, I08, I09).

Everything the website, its API and any export says about an issued DIST_RISK_v1 record passes through here before it is serialised. The rules:

* Issue class from trusted issuance metadata only (candidate version, evidence grade, written time; `classify`):
    PROTECTED_PRE_RECEIPT   a live record of the registered confirmation study (preregistration-confirm-dist-v1.json: ONE decision, no interim
                            look). Before the immutable confirmation receipt exists it exposes issue-time fields only: never a realised value, a
                            hit, an unresolved reason, an inclusion flag, or a count/order that depends on resolution.
    RELEASED_BY_RECEIPT     the same record once the receipt for THIS contract exists and the record's origin is ONE OF THE 26 COUNTED ORIGINS
                            the receipt decided. The receipt must carry the canonical contract sha256, status DECIDED, the live grade, exactly 26
                            DISTINCT valid dates that equal the journal's own counted selection (distconfirm.selection, issuance metadata only), and a
                            decision time on or after the earliest decision date and not in the future. Midweek records, NOTE-excluded records and
                            records after the sample are NOT released: the contract is silent on them, so they stay withheld until the owner decides
                            (2026-11-24 boundary review). A rehearsal receipt, a receipt of another contract, or a malformed one unlocks nothing.
    AUTHORISED_HISTORICAL   development-rehearsal records (grade EXPOSED_DEVELOPMENT_REHEARSAL written before the registration): exposed data,
                            labelled as such.
    UNCLASSIFIABLE          anything else (missing/unknown grade or candidate, unparsable time): treated exactly like PROTECTED.
  For a protected or unclassifiable record the outcome ledger is not even opened.
* Range state (I08): AVAILABLE / WITHDRAWN / UNKNOWN from the drift monitor's state file (distconfirm.write_drift_state). Absent, unreadable, corrupt,
  wrong schema or wrong candidate -> UNKNOWN with the reason; only AVAILABLE lets the range be shown. Only the state is published.
* Heads (I09): the ranking and the return range each carry their own origin, horizon, entry, exit (exchange calendar) and lifecycle; feed staleness
  is reported separately by the caller. Hits are decided in log space on stored values; formatting happens once, afterwards."""
from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path

SCHEMA = "TR_PUBLIC_FORECAST_PROJECTION_V1"
PROTECTED, RELEASED, HISTORICAL, UNCLASSIFIABLE = "PROTECTED_PRE_RECEIPT", "RELEASED_BY_RECEIPT", "AUTHORISED_HISTORICAL", "UNCLASSIFIABLE"
SEALED_TEXT = "sealed until the single registered confirmation decision (not before 2027-06-14)"
LIVE_GRADES = ("PROSPECTIVE_SHADOW", "SHADOW_ENTRY_KNOWN")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ENTRY_OPEN, EXIT_CLOSE = dt.time(9, 15), dt.time(15, 30)
RANGE_STATES = ("AVAILABLE", "WITHDRAWN")


def _when(x) -> dt.datetime | None:
    try:
        t = dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else None


def receipt_scope(journal: Path | None, now: dt.datetime | None = None) -> dict | None:
    """the live confirmation receipt of THIS contract, or None (see the module docstring for every condition). Only `confirmation-decision.json` is
    considered, never the rehearsal receipt. The released set is exactly the receipt's counted origins."""
    if journal is None:
        return None
    from . import distconfirm as DC
    try:
        r = json.loads((journal / DC.RECEIPT).read_bytes())
    except (OSError, ValueError):
        return None
    if not isinstance(r, dict) or r.get("status") != "DECIDED" or r.get("contract_sha256") != DC.CONTRACT_SHA256 or r.get("grade") != "PROSPECTIVE_SHADOW":
        return None
    co = r.get("counted_origins")
    if not isinstance(co, list) or len(co) != DC.SAMPLE:
        return None
    try:
        days = [dt.date.fromisoformat(str(x)).isoformat() for x in co]
    except ValueError:
        return None
    if len(set(days)) != DC.SAMPLE or any(str(x) != d for x, d in zip(co, days)):          # 26 DISTINCT dates, written exactly as ISO dates
        return None
    decided = _when(r.get("decided_utc"))
    now = now or dt.datetime.now(dt.timezone.utc)
    if decided is None or decided.astimezone(IST).date() < DC.EARLIEST or decided > now:
        return None
    try:
        selected = [it["day"] for it in DC.selection(journal)]
    except Exception:       # noqa: BLE001 - an unverifiable journal releases nothing
        return None
    if sorted(days) != sorted(selected[: DC.SAMPLE]):
        return None
    return {"counted": frozenset(days), "through_origin": max(days), "decided_utc": r["decided_utc"], "contract_sha256": DC.CONTRACT_SHA256}


def journal_facts(journal: Path | None) -> dict:
    """facts about the whole issuance ledger that classification needs: whether its hash chain verifies, and whether it holds any live-grade record.
    A ledger that does not verify seals everything; rehearsal records are historical only in a journal holding no live record at all (the rehearsal
    journals are disposable directories, as distconfirm.selection(rehearsal=True) requires), so a live journal can never claim a historical record."""
    from . import distshadow as DS
    from .hindcast import verify_ledger
    if journal is None or not (journal / DS.LEDGER).exists():
        return {"chain_ok": True, "has_live": False}
    ok = bool(verify_ledger(journal / DS.LEDGER)[0])
    live = any(b.get("kind") == "DIST_PREDICTION" and b.get("evidence_grade") in LIVE_GRADES for b in DS._read(journal / DS.LEDGER))
    return {"chain_ok": ok, "has_live": live}


def classify(rec: dict, receipt: dict | None, facts: dict | None = None) -> str:
    """the disclosure class of one DIST_PREDICTION from its issuance metadata (see module docstring) and the ledger facts (journal_facts)."""
    facts = facts or {"chain_ok": True, "has_live": True}
    if not facts["chain_ok"]:
        return UNCLASSIFIABLE
    from . import distconfirm as DC
    from . import distshadow as DS
    if not isinstance(rec, dict) or rec.get("candidate_version") != DS.CANDIDATE:
        return UNCLASSIFIABLE
    written, grade, origin = _when(rec.get("written_utc")), rec.get("evidence_grade"), str(rec.get("origin_session") or "")
    if written is None or len(origin) != 10:
        return UNCLASSIFIABLE
    if grade == DC.REHEARSAL and written < DC.REGISTERED:
        return UNCLASSIFIABLE if facts["has_live"] else HISTORICAL
    if grade in LIVE_GRADES:
        return RELEASED if receipt and origin in receipt["counted"] else PROTECTED
    return UNCLASSIFIABLE


def outcome_visible(cls: str) -> bool:
    return cls in (RELEASED, HISTORICAL)


STATE_MAX_AGE_DAYS = 10            # the weekly score step rewrites the state; an AVAILABLE older than this is no longer a verified state


def range_state(journal: Path | None, now: dt.datetime | None = None) -> dict:
    """the published drift state of the return range: AVAILABLE, WITHDRAWN or UNKNOWN (with the reason). Nothing else of the state file is exposed."""
    from . import distshadow as DS
    if journal is None:
        return {"state": "UNKNOWN", "reason": "no distribution journal is configured on this machine"}
    p = journal / "range-state.json"
    if not p.exists():
        return {"state": "UNKNOWN", "reason": "the range's drift monitor has not written a verified state yet (the weekly refresh's score step writes it); the range is withheld until it does"}
    try:
        d = json.loads(p.read_bytes())
    except (OSError, ValueError):
        return {"state": "UNKNOWN", "reason": "the range's drift-monitor state could not be read or is corrupt; the range is withheld until a valid state is written"}
    if not isinstance(d, dict) or d.get("schema") != "TR_DIST_RANGE_STATE_V1" or d.get("candidate_version") != DS.CANDIDATE or d.get("state") not in RANGE_STATES:
        return {"state": "UNKNOWN", "reason": "the range's drift-monitor state is not a valid record for this candidate; the range is withheld until a valid state is written"}
    if d["state"] == "WITHDRAWN":
        return {"state": "WITHDRAWN", "reason": "the return range is WITHDRAWN under its confirmation contract (two adjacent months of pooled 90% coverage outside 80-97%); it stays unavailable until a new candidate version is registered"}
    try:
        asof = dt.date.fromisoformat(str(d.get("as_of_ist_date")))
    except ValueError:
        asof = None
    today = (now or dt.datetime.now(dt.timezone.utc)).astimezone(IST).date()
    if asof is None or not 0 <= (today - asof).days <= STATE_MAX_AGE_DAYS:
        return {"state": "UNKNOWN", "reason": f"the range's drift-monitor state is older than {STATE_MAX_AGE_DAYS} days (the weekly score step has not refreshed it); the range is withheld until it does"}
    return {"state": "AVAILABLE", "reason": None}


def head(origin: str | None, now: dt.datetime, horizon: int = 20, cal=None) -> dict | None:
    """one forecast head's own clock: origin, horizon, entry, exit (exchange calendar where covered) and lifecycle BEFORE_ENTRY / IN_WINDOW / EXPIRED.
    Expiry is the close of the horizon-th exchange session, never a calendar-day count."""
    if not origin:
        return None
    from . import tradingcal as TC
    try:
        o = dt.date.fromisoformat(origin)
    except ValueError:
        return None
    cal = cal or TC.load_default() or TC.WEEKDAY_ONLY
    w = cal.planned_window(o, horizon)
    entry_at = dt.datetime.combine(w["entry"], ENTRY_OPEN, IST)
    exit_at = dt.datetime.combine(w["exit"], EXIT_CLOSE, IST)
    life = "BEFORE_ENTRY" if now < entry_at else ("IN_WINDOW" if now <= exit_at else "EXPIRED")
    return {"origin_session": origin, "horizon_sessions": horizon, "entry_session": w["entry"].isoformat(), "exit_session": w["exit"].isoformat(), "calendar_basis": w["basis"],
            "holidays_in_window": [h.isoformat() for h in w["holidays_in_window"]], "lifecycle": life, "age_days": (now.astimezone(IST).date() - o).days}


def _pct(x: float) -> float:
    return round((math.exp(x) - 1.0) * 100.0, 2)


def _pct5(q) -> list | None:
    try:
        v = [float(x) for x in q]
    except (TypeError, ValueError):
        return None
    return [_pct(x) for x in v] if len(v) == 5 and all(math.isfinite(x) and abs(x) < 20 for x in v) else None


def hit90(y_log: float, q_log) -> bool:
    """inside the 90% range, decided on the stored log values at full precision (never on the rounded percentages)."""
    return float(q_log[0]) <= float(y_log) <= float(q_log[4])


def history(journal: Path | None, ticker: str, now: dt.datetime, limit: int = 8, receipt: dict | None = None, cal=None, range_ok: bool = True, facts: dict | None = None) -> list[dict]:
    """the stock's issued return-range records, newest first, projected for the public. Order and length depend on issuance only. When the range is
    not verified AVAILABLE (`range_ok` False) no interval of any row is published either: the history must not re-publish a withheld range."""
    if journal is None:
        return []
    from . import distshadow as DS
    rows = DS.stock_issues(journal, ticker, limit)
    facts = facts or journal_facts(journal)
    classes = {r["origin_session"]: classify(r["record"], receipt, facts) for r in rows}
    want = [r for r in rows if outcome_visible(classes[r["origin_session"]])]
    outs, outs_error = {}, False
    if want:
        try:
            outs = DS.stock_outcomes(journal, ticker, [r["chain_key"] for r in want])
        except Exception:       # noqa: BLE001 - an unreadable outcome ledger degrades only the visible outcome cells
            outs_error = True
    res = []
    for r in rows:
        cls = classes[r["origin_session"]]
        q = r["quantiles"].get("D_RISK") or []
        p = _pct5(q) if range_ok else None
        h = head(r["origin_session"], now, cal=cal)
        item = {"origin_session": r["origin_session"], "written_utc": r["written_utc"], "evidence_grade": r["evidence_grade"], "issue_class": cls,
                "interval90_percent": [p[0], p[4]] if p else None, "interval50_percent": [p[1], p[3]] if p else None,
                "entry_session": h["entry_session"] if h else None, "exit_session": h["exit_session"] if h else None, "lifecycle": h["lifecycle"] if h else None,
                "outcome_visibility": "VISIBLE" if outcome_visible(cls) else "SEALED", "outcome": None}
        if not range_ok:
            item["range_withheld"] = True
        if outcome_visible(cls):
            o = outs.get(r["chain_key"])
            if outs_error:
                item["outcome"] = {"state": "UNKNOWN", "realised_percent": None, "inside_interval90": None, "unresolved_reason": "the outcome ledger could not be read"}
            elif o is None:
                item["outcome"] = {"state": "NOT_SCORED_YET", "realised_percent": None, "inside_interval90": None, "unresolved_reason": None}
            elif o["realised_log_return"] is None:
                item["outcome"] = {"state": "UNRESOLVED", "realised_percent": None, "inside_interval90": None, "unresolved_reason": o["unresolved_reason"]}
            else:
                y = float(o["realised_log_return"])
                item["outcome"] = {"state": "SCORED", "realised_percent": _pct(y), "inside_interval90": hit90(y, q) if _pct5(q) else None, "unresolved_reason": None}
        res.append(item)
    return res


def issue_counts(journal: Path | None, now: dt.datetime, cal=None) -> dict | None:
    """issuance-only counts of the return-range journal for the public page: records, distinct prospective origins, and how many of their holding
    windows have ENDED on the exchange calendar (a date fact, never read from the outcome ledger)."""
    if journal is None:
        return None
    from . import distshadow as DS
    from .shadow import counts_as_prospective, exclusion_scopes
    raw = DS._read(journal / DS.LEDGER)
    preds = [b for b in raw if b.get("kind") == "DIST_PREDICTION" and b.get("candidate_version") == DS.CANDIDATE]
    if not preds:
        return None
    scopes = exclusion_scopes(raw)
    origins = sorted({b["origin_session"] for b in preds if counts_as_prospective(b, scopes)})
    ended = sum(1 for o in origins if (head(o, now, cal=cal) or {}).get("lifecycle") == "EXPIRED")
    last = max(preds, key=lambda b: b["origin_session"])
    return {"predictions_prospective": sum(1 for b in preds if counts_as_prospective(b, scopes)), "distinct_prospective_origins": len(origins), "windows_ended_prospective": ended,
            "latest_origin": last["origin_session"], "latest_forecasted": last.get("forecasted_count"), "latest_eligible": last.get("eligible_count"),
            "performance": SEALED_TEXT}
