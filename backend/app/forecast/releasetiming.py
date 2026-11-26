"""Release timing of an input observation versus a declared decision cutoff (audit 2026-11-24 I15). Versioned interface RELEASE_TIMING_V1, for FUTURE studies.

An observation describing exchange session t carries several clocks that must stay apart:
  session_date      the trading day it describes (for NSE delivery/MTO files: the day of the file);
  dissemination_ist when the source published it (None = unknown);
  receipt_utc       when THIS machine first held the immutable bytes (None = unknown; never inferred from a file name or a file's mtime);
  source / basis    where it came from and on what price/quantity basis.
A POLICY declares the decision clock: the session-relative cutoff time (for example 15:30 IST: the close; 18:30 IST: an evening issue). An
observation is admissible for a decision of session t only if it was RECEIVED by that session's cutoff; an unknown receipt is never admissible
for the same session (it is admitted with the session lag the policy declares for unknown receipts, if any). The frozen studies used the file of
day t for day t (delivery.py's contract says it is published after the close): they keep that labelled construction; this module does not alter them.

Missing link (2026-11-24): the delivery backfill manifest records date, size and sha256 but no retrieval time for historical files, so no historical
observation has an authorised receipt vintage; from 2026-11-24 the backfill also writes `retrieved_utc`, and `receipt_from_manifest` reads it."""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

VERSION = "RELEASE_TIMING_V1"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


@dataclass(frozen=True)
class Observation:
    session_date: dt.date
    receipt_utc: dt.datetime | None
    dissemination_ist: dt.datetime | None = None
    source: str = "UNKNOWN"
    basis: str = "UNKNOWN"


@dataclass(frozen=True)
class Policy:
    name: str
    cutoff_ist: dt.time                        # on the decision session's own date
    unknown_receipt_lag_sessions: int | None = 1      # None: an unknown receipt is never admissible


CLOSE_1530 = Policy("CLOSE_1530_IST", dt.time(15, 30))
EVENING_1830 = Policy("EVENING_1830_IST", dt.time(18, 30))


def decision_cutoff(session: dt.date, policy: Policy) -> dt.datetime:
    return dt.datetime.combine(session, policy.cutoff_ist, IST)


def admissible(obs: Observation, decision_session: dt.date, policy: Policy, sessions: list[dt.date] | None = None) -> tuple[bool, str]:
    """(admissible, reason) for using `obs` in a decision on `decision_session` under `policy`."""
    if obs.session_date > decision_session:
        return False, "describes a later session"
    if obs.receipt_utc is None:
        if policy.unknown_receipt_lag_sessions is None:
            return False, "receipt time unknown and this policy never admits an unknown receipt"
        if sessions is None:
            return False, "receipt time unknown: needs the session list to apply the declared lag"
        lag = sum(1 for d in sessions if obs.session_date < d <= decision_session)
        ok = lag >= policy.unknown_receipt_lag_sessions
        return ok, (f"receipt time unknown: admitted with a lag of {lag} sessions" if ok else f"receipt time unknown: needs a lag of {policy.unknown_receipt_lag_sessions} session(s), has {lag}")
    if obs.receipt_utc.tzinfo is None:
        return False, "receipt time has no time zone"
    cut = decision_cutoff(decision_session, policy)
    if obs.receipt_utc <= cut:
        return True, f"received {obs.receipt_utc.astimezone(IST).isoformat(timespec='minutes')} at or before the cutoff {cut.isoformat(timespec='minutes')}"
    return False, f"received {obs.receipt_utc.astimezone(IST).isoformat(timespec='minutes')}, after the cutoff {cut.isoformat(timespec='minutes')}"


def receipt_from_manifest(manifest_dir: Path, session: dt.date) -> dt.datetime | None:
    """the recorded first retrieval of the delivery file of `session` (manifest field `retrieved_utc`), or None when not recorded. A file name or a
    file's modification time is never used as a receipt."""
    best = None
    for fn in sorted(Path(manifest_dir).glob("manifest*.ndjson")):
        try:
            lines = fn.read_text().splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("date") == session.isoformat() and r.get("status") == "ok" and r.get("retrieved_utc"):
                try:
                    t = dt.datetime.fromisoformat(str(r["retrieved_utc"]).replace("Z", "+00:00"))
                except ValueError:
                    continue
                if t.tzinfo is not None and (best is None or t < best):
                    best = t
    return best
