#!/usr/bin/env python3
"""Analyse the P21 representative task study. Counts ONLY rows that are typed HUMAN, carry a consent ID that matches a row of the separate consent register (with a
session and a moderator), have valid numeric fields and are unique per (participant, task). Anything else is rejected and reported.

LIMIT (stated, not hidden): a spreadsheet cannot prove that a row came from a real person. A fabricated row plus a fabricated register entry would pass these checks.
The checks stop honest mistakes and casual simulation; the study gate therefore still requires an independent reviewer to audit the raw session records
(notes, recordings, consent forms) and sign the CORE.HUMAN.USER_VALIDATION approval."""
import csv
import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ID = re.compile(r"^P\d{2,3}$", re.ASCII)               # ASCII digits only: fullwidth or Arabic-Indic digits would make one person several
TASK = re.compile(r"^(?:T(?:[1-9]|1[0-2])|K)$")          # the protocol's tasks, nothing else: T1..T12 and K (the keyboard-only repeat of T2 and T12)
OUTCOMES = {"UNAIDED", "PROMPTED", "INCOMPLETE"}
GRADES = {"CORRECT", "PARTIAL", "INCORRECT", "NA"}
IDENTITY_FIELDS = ("participant_type", "role", "input_method", "device_browser", "session_id", "consent_id")      # who/what the row IS; participants' own words are never scanned
SIMULATION_MARKERS = re.compile(r"\b(persona|simulated|simulation|llm|ai[- ]generated|synthetic user|playwright|automated|bot)\b", re.I)
DEFAULT_REGISTER = Path(__file__).resolve().parents[1] / "docs/user-study/consent-register.csv"


def _num(value, lo, hi, integer=False):
    try:
        x = float(str(value).strip())
    except ValueError:
        return None
    if not math.isfinite(x) or not lo <= x <= hi or (integer and x != int(x)):
        return None
    return int(x) if integer else x


def clean(row: dict) -> dict:
    """ONE normalised copy of a CSV row (every value stripped, an extra column ignored); nothing downstream may read the raw row. Whitespace or case variants of an id
    must never count as different people."""
    return {k: (v if isinstance(v, str) else "").strip() for k, v in row.items() if isinstance(k, str)}


def load_register(path: Path) -> dict[tuple[str, str], dict]:
    """(participant, consent) -> entry. A key that appears twice is AMBIGUOUS and usable by nobody (the last one must not win)."""
    if not path.is_file():
        return {}
    keyed, duplicates = {}, set()
    for raw in csv.DictReader(path.open(newline="")):
        r = clean(raw)
        if not all(r.get(k) for k in ("participant_id", "consent_id", "session_id", "moderator_id")):
            continue
        key = (r["participant_id"].upper(), r["consent_id"])
        duplicates.add(key) if key in keyed else keyed.setdefault(key, r)
    return {k: v for k, v in keyed.items() if k not in duplicates}


KNOWN_TYPES = {"SIMULATED", "PERSONA", "LLM", "BOT", "TEST", "PILOT", "AUTOMATED", "BLANK"}


IDENTIFIERS = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|\+?\d[\d\s().-]{6,}\d")


def scrub(text: str) -> str:
    """A quote the participant allowed us to use may still contain an email address or phone number they mentioned: never print those."""
    return IDENTIFIERS.sub("[REDACTED-IDENTIFIER]", text)


def analyse(path: Path, register: Path | None = None) -> dict:
    rows = [clean(r) for r in csv.DictReader(Path(path).open(newline=""))]
    reg = load_register(Path(register) if register else DEFAULT_REGISTER)
    rejected, ok, seen, review = Counter(), [], set(), []
    for r in rows:
        t = r.get("participant_type", "").upper()
        pid, cid, sid = r.get("participant_id", "").upper(), r.get("consent_id", ""), r.get("session_id", "")
        if t != "HUMAN":
            rejected[f"NOT_HUMAN:{t if t in KNOWN_TYPES else ('BLANK' if not t else 'OTHER')}"] += 1          # free text from a row that failed validation is never echoed
        elif not ID.match(pid):
            rejected["BAD_PARTICIPANT_ID"] += 1
        elif not cid or (pid, cid) not in reg:
            rejected["NO_MATCHING_CONSENT_REGISTER_ENTRY"] += 1
        elif not sid or reg[(pid, cid)]["session_id"].strip() != sid:
            rejected["SESSION_ID_DOES_NOT_MATCH_REGISTER"] += 1
        elif not TASK.match(r.get("task_id", "").upper()):
            rejected["BAD_TASK_ID"] += 1
        elif (r.get("outcome") or "").strip().upper() not in OUTCOMES:
            rejected["BAD_OUTCOME"] += 1
        elif any(SIMULATION_MARKERS.search(str(r.get(k) or "")) for k in IDENTITY_FIELDS):
            rejected["IDENTITY_FIELD_INDICATES_SIMULATION"] += 1
        elif r.get("seconds") and _num(r["seconds"], 0, 4 * 3600) is None:
            rejected["BAD_NUMERIC:seconds"] += 1
        elif _num(r.get("errors") or 0, 0, 1000, True) is None or _num(r.get("nav_failures") or 0, 0, 1000, True) is None:
            rejected["BAD_NUMERIC:counts"] += 1
        elif r.get("confidence_1_7") and _num(r["confidence_1_7"], 1, 7, True) is None:
            rejected["BAD_NUMERIC:confidence_1_7"] += 1
        elif any((r.get(k) or "").strip().upper() not in GRADES | {""} for k in ("missingness", "provenance", "uncertainty", "synthetic_vs_real")):
            rejected["BAD_GRADE"] += 1
        elif (pid, r.get("task_id", "").upper()) in seen:
            rejected["DUPLICATE_PARTICIPANT_TASK"] += 1
        else:
            r = {**r, "participant_id": pid, "task_id": r["task_id"].upper(), "outcome": r["outcome"].upper(), "errors": _num(r.get("errors") or 0, 0, 1000, True), "nav_failures": _num(r.get("nav_failures") or 0, 0, 1000, True),
                 "seconds": r.get("seconds", ""), "confidence_1_7": r.get("confidence_1_7", "")}                     # numbers are parsed ONCE, here, so "3.0" can never crash a later int()
            if r["confidence_1_7"]:
                r["confidence_1_7"] = str(_num(r["confidence_1_7"], 1, 7, True))
            seen.add((pid, r["task_id"])); ok.append(r)
            if SIMULATION_MARKERS.search(str(r.get("notes") or "") + " " + str(r.get("accessibility_issues") or "")):
                review.append(f"{pid}:{r.get('task_id', '')}")         # a participant may truly say "it is simulated data": keep the row, flag it for the auditor
    people = sorted({r["participant_id"] for r in ok})
    n = len(people)
    rows_per = Counter(r["participant_id"] for r in ok if r["outcome"] != "INCOMPLETE")      # an abandoned attempt is not coverage
    covered = sum(1 for c in rows_per.values() if c >= 3)                # a "completed" label needs participants who did a real part of the protocol
    status = "NOT_RUN" if n == 0 else "COMPLETED_SMALL_SAMPLE" if (n >= 6 and covered >= 6) else "DIAGNOSTIC_ONLY"
    out = {"schema": "P21_STUDY_ANALYSIS_V1", "human_user_validation": status, "eligible_participants": n, "eligible_rows": len(ok), "rejected_rows": dict(rejected),
           "baseline": "NONE_RECORDED", "consent_register_entries": len(reg), "participants_with_3_or_more_tasks": covered, "rows_flagged_for_auditor_review": sorted(review),
           "verification_required": "INDEPENDENT_REVIEW_OF_RAW_SESSION_RECORDS (a spreadsheet cannot prove a row came from a real person)",
           "audit_status": "UNAUDITED", "audit_must_finish_before": "the raw-record destruction date (90 days after the last session); destruction is blocked until a signed independent audit exists",
           "note": "Small samples are diagnostic, not population estimates. This output approves nothing."}
    if not ok:
        return out
    tasks = defaultdict(list)
    for r in ok:
        tasks[r["task_id"]].append(r)
    out["tasks"] = {}
    for t, rs in sorted(tasks.items()):
        done = [float(r["seconds"]) for r in rs if r["outcome"].upper() != "INCOMPLETE" and (r.get("seconds") or "").strip()]
        unaided = [float(r["seconds"]) for r in rs if r["outcome"].upper() == "UNAIDED" and (r.get("seconds") or "").strip()]
        conf = [int(r["confidence_1_7"]) for r in rs if (r.get("confidence_1_7") or "").strip()]
        out["tasks"][t] = {"attempts": len(rs), "outcomes": dict(Counter(r["outcome"].upper() for r in rs)),
                           "median_seconds_completed": statistics.median(done) if done else None, "n_timed": len(done),
                           "median_seconds_unaided": statistics.median(unaided) if unaided else None, "n_unaided_timed": len(unaided),         # a PROMPTED time includes the 3-minute hint wait
                           "errors_per_attempt": round(sum(int(r.get("errors") or 0) for r in rs) / len(rs), 3),
                           "errors_total": sum(int(r.get("errors") or 0) for r in rs), "navigation_failures_total": sum(int(r.get("nav_failures") or 0) for r in rs),
                           "comprehension": {k: dict(Counter((r.get(k) or "").upper() for r in rs if (r.get(k) or "").strip())) for k in ("missingness", "provenance", "uncertainty", "synthetic_vs_real")},
                           "median_confidence": statistics.median(conf) if conf else None, "n_confidence": len(conf)}
    seg = defaultdict(set)
    for r in ok:
        seg[("role", r["role"].upper())].add(r["participant_id"]); seg[("input", r["input_method"].upper())].add(r["participant_id"])
    out["segments"] = {f"{k}:{v}": len(p) if len(p) >= 2 else "SUPPRESSED_N_LT_2" for (k, v), p in sorted(seg.items())}
    quotes = {k: v.get("quotes_ok", "").upper() == "YES" for k, v in reg.items()}
    out["accessibility_issues"] = [{"participant": r["participant_id"], "task": r["task_id"],
                                    "issue": scrub(r["accessibility_issues"]) if quotes.get((r["participant_id"], r["consent_id"])) else "[REDACTED: no quote consent recorded]"}
                                   for r in ok if (r.get("accessibility_issues") or "").strip()]
    return out


if __name__ == "__main__":
    p = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "docs/user-study/recording-sheet.csv")
    reg = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    print(json.dumps(analyse(p, reg), indent=1))
