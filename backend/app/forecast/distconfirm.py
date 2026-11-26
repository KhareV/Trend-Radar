"""The single registered confirmation of candidate DIST_RISK_v1 (docs/forecasting/preregistration-confirm-dist-v1.json) and its separate drift monitor.

Order of access is the point of this module:
  1. `selection` reads ONLY the hash-chained issuance ledger and the exclusion NOTEs: which weekly origins count is fixed before any outcome exists.
  2. `capture_vintages` (called by the score step) stores, once per issued origin, the exchange-adjusted closes t-21..t+21 and the entry opens as provided at
     scoring time, under a content digest. It computes nothing: it is the reproducible scoring vintage the contract's clean rule needs (no |daily log
     return| > 0.35 in sessions t-20..t+21, riskfeat.targets), one session beyond the exit.
  3. `confirm` reads maturity HEADERS (dates and digests) until the gate is met: 26 counted weeks, all matured through t+21, and not before 2027-06-14.
     Only then are price payloads opened, the decision is computed once (distmetrics.decide) and written as an immutable receipt; later calls return it.
  4. `drift_state` is the contract's operational withdrawal rule. It reads matured vintages and returns only AVAILABLE / WITHDRAWN.
The per-record outcome ledger (distshadow.OUTCOMES) is never read here."""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import os
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np

from . import distmetrics as M
from . import distshadow as DS
from .hindcast import _canon, verify_ledger
from .riskfeat import CAP, daily_log_returns
from . import tradingcal as TC
from .shadow import _read, counts_as_prospective, exclusion_scopes
from .tradingcal import IST

CONTRACT = Path(__file__).resolve().parents[3] / "docs/forecasting/preregistration-confirm-dist-v1.json"
CONTRACT_SHA256 = "26667e7ddcf1924be96b43106d5101857458eba3c4678814c845a294883adde5"
V13_SHA256 = "261221d4d7a907f0c97fa0ca12b7e9329e969fa45e44d5415697f3cc8e0957b2"     # the study hash every issued record carries (prereg_sha256)
REGISTERED = dt.datetime.fromisoformat("2026-11-21T14:45:06+00:00")
EARLIEST = dt.date(2027, 6, 14)
SAMPLE, MIN_BEFORE_READ = 26, 20
REHEARSAL = "EXPOSED_DEVELOPMENT_REHEARSAL"
POLICY = "owner resolutions of 2026-11-23: bounds reported at 95%, claims decided at one-sided 0.025, superiority MDE at one-sided 5%; live cadence anchored at the first eligible live issue; forecasted share = four-model common support / as-of eligible, unresolved = pooled / common stock-weeks, months by origin date"
VINTAGES = "confirmation-vintages"
RECEIPT, REHEARSAL_RECEIPT = "confirmation-decision.json", "confirmation-rehearsal.json"
DRIFT_FILE = "range-state.json"
DRIFT_BAND, DRIFT_MONTH_MIN = (0.80, 0.97), 3
WINDOW = 43                                                     # closes t-21 .. t+21


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _immutable(path: Path, raw: bytes) -> bool:
    """atomic create-if-absent: the first complete writer wins, also across processes; an existing file is never replaced."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
            try:
                os.link(tmp, path)
                return True
            except FileExistsError:
                return False
        finally:
            tmp.unlink(missing_ok=True)


def _chain(path: Path) -> list[dict]:
    if not path.exists():
        return []
    ok, _, _ = verify_ledger(path)
    if not ok:
        raise ValueError(f"{path.name} failed chain verification: nothing is selected or scored")
    return _read(path)


def check_contract() -> None:
    raw = json.loads(CONTRACT.read_bytes())
    recorded = raw.pop("sha256_of_body_without_hash")
    if recorded != CONTRACT_SHA256 or _digest(_canon(raw).encode()) != CONTRACT_SHA256:
        raise ValueError("the confirmation contract does not match its registered hash")


# ---- 1. selection (issuance metadata only) ------------------------------------------------------------------------------------------------------
def _group_problem(day: str, group: list[dict], journal: Path) -> str | None:
    models = [r.get("model") for r in group]
    if len(models) != len(DS.MODELS) or set(models) != set(DS.MODELS):
        return f"incomplete or duplicate four-model issue ({sorted(models)})"
    lead = group[0]
    cutoff = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(15, 30), IST)
    for r in group:
        issued, entry = dt.datetime.fromisoformat(r["written_utc"]), dt.datetime.fromisoformat(r["planned_entry_not_before_utc"])
        if not (cutoff <= issued < entry) or r.get("information_cutoff_session") != day:
            return "issue time outside [origin close, planned entry)"
        for k in ("eligible_count", "data_sha256", "weights_file", "weights_sha256", "planned_entry_not_before_utc", "fit_origin_session"):
            if r.get(k) != lead.get(k):
                return f"inconsistent {k} across the four models"
        q = np.array(r["quantiles"], float).reshape(-1, 5)
        if (r.get("target_version") != DS.TARGET_VERSION or r.get("horizon") != DS.H or tuple(r.get("quantile_levels") or ()) != DS.QS or r.get("prereg_sha256") != V13_SHA256
                or len(r["tickers"]) != len(q) or len(set(r["tickers"])) != len(q) or len(q) != r.get("forecasted_count") or not 0 < r["eligible_count"]
                or len(q) > r["eligible_count"] or not np.isfinite(q).all() or (np.diff(q, axis=1) < 0).any()):
            return "invalid forecast metadata or quantiles"
    if Path(lead["weights_file"]).name != lead["weights_file"]:
        return "invalid weights file reference"
    try:
        art = DS.load_artifact(journal / "artifacts" / lead["weights_file"], lead["weights_sha256"])
    except (OSError, ValueError) as e:
        return f"fit artifact unverifiable: {e}"
    if art.get("target") != DS.TARGET_VERSION or tuple(art.get("quantile_levels") or ()) != DS.QS:
        return "fit artifact for a different target"
    return None


def _cadence_problem(day: str, group: list[dict], all_groups: dict[str, list[dict]], journal: Path, live: bool) -> str | None:
    """the registered 63-session cadence, verified from the records: a reused fit is younger than 63 sessions and was itself issued as a fit; a refit is the
    anchor or comes at least 63 sessions after the previous fit. The first live issue (no cadence fields) is admitted only by its exact entry hashes."""
    lead = group[0]
    fit = lead.get("fit_origin_session")
    if fit is None:
        if live and day == DS.LEGACY_SEED["origin_session"] and DS.legacy_seed_ok(journal):
            return None
        return "no fit provenance (fit_origin_session absent)"
    age, since = lead.get("fit_age_sessions"), lead.get("sessions_since_prior_fit")
    if lead.get("refit_cadence_sessions") != DS.REFIT_SESSIONS or not isinstance(age, int) or not 0 <= age < DS.REFIT_SESSIONS:
        return "fit age outside the 63-session cadence"
    if fit == day:
        if age != 0 or (since is not None and since < DS.REFIT_SESSIONS):
            return "refit before the 63-session cadence was due"
        return None
    src = all_groups.get(fit)
    if not src:
        if live and fit == DS.LEGACY_SEED["origin_session"] and DS.legacy_seed_ok(journal):
            src = [r for r in _read(journal / DS.LEDGER) if r.get("kind") == "DIST_PREDICTION" and r.get("origin_session") == fit and r.get("candidate_version") == DS.CANDIDATE]
        else:
            return "the reused fit has no issue of its own"
    if src[0].get("weights_sha256") != lead.get("weights_sha256"):
        return "the reused fit differs from the fit issued at its origin"
    return None


def exchange_calendar() -> TC.Calendar:
    """the stored NSE holiday master (current year), else the plain weekday rule; replaced in tests."""
    return TC.load_default() or TC.WEEKDAY_ONLY


def scheduled_origin(day: str, journal: Path, cal: TC.Calendar) -> tuple[str | None, str, str | None]:
    """the weekly origin of the ISO week containing `day`: its last REGULAR (Monday-Friday) session under the OFFICIAL exchange calendar (an official
    holiday Friday makes Thursday the scheduled origin). The price store never decides it: a scheduled session that is absent from the store (a missing
    local file) is a DATA GAP, recorded, and the scheduled origin stays where the calendar puts it, so Thursday cannot become countable because Friday's
    file is missing. Where the stored calendar does not cover the year the weekday rule applies (source WEEKDAY_RULE: holidays unverified).
    Returns (scheduled origin or None, source, data-gap note or None); the gap check reads only the dates of a captured vintage header, never prices."""
    d = dt.date.fromisoformat(day)
    o = cal.week_origin(d)
    sched = o.isoformat() if o else None
    source = "EXCHANGE_CALENDAR" if cal.covers(d) else "WEEKDAY_RULE"
    gap = None
    path = _manifest(journal, day)
    if sched and path.is_file():
        sessions = json.loads(path.read_bytes()).get("sessions") or []
        if sessions and sessions[0] <= sched <= sessions[-1] and sched not in sessions:
            gap = f"the scheduled origin {sched} is absent from the price store (missing local data, not an exchange holiday under {source})"
    return sched, source, gap


def selection(journal: Path, rehearsal: bool = False, limit: int | None = SAMPLE, cal: TC.Calendar | None = None, report: dict | None = None) -> list[dict]:
    """the counted weeks in order. Reconciliation of the contract's counted_origins wording (record of 23 Nov 2026): a week's counted origin can only be its
    SCHEDULED weekly origin (the last regular session of the ISO week, the origin the weekly policy issues, from the official exchange calendar; see scheduled_origin); "the EARLIEST strictly prospective,
    non-excluded record of the week" chooses among records for that origin; any other origin in the week is a MIDWEEK record: kept, never counted (so a
    manual midweek issue can never displace the scheduled one). Eligible = written after the registration, strictly prospective, not excluded (rehearsal:
    a disposable journal of pre-registration development records). Each item: day, records by model, entry hashes, and `invalid` (None or a reason; an
    invalid counted week stays counted and fails criterion 5). `report`, when given, receives the midweek issues that were not counted."""
    cal = cal or exchange_calendar()
    entries = DS._entries(journal / DS.LEDGER)
    records = _chain(journal / DS.LEDGER)
    notes = [b for b in _chain(journal / "predictions.ndjson") if b.get("kind") == "NOTE"] + [b for b in records if b.get("kind") == "NOTE"]
    scopes = exclusion_scopes(notes)
    cands = [(b, h) for b, h in entries if b.get("kind") == "DIST_PREDICTION" and b.get("candidate_version") == DS.CANDIDATE]
    if rehearsal and any(b.get("evidence_grade") != REHEARSAL or dt.datetime.fromisoformat(b["written_utc"]) >= REGISTERED for b, _ in cands):
        raise ValueError("a rehearsal needs a disposable journal holding only pre-registration development records graded " + REHEARSAL)
    all_groups: dict[str, list[dict]] = defaultdict(list)
    hashes: dict[str, dict[str, str]] = defaultdict(dict)
    for b, h in cands:
        excluded = any(o == b["origin_session"] and (c is None or c == DS.CANDIDATE) for o, c in scopes)
        eligible = (not excluded) if rehearsal else (counts_as_prospective(b, scopes) and dt.datetime.fromisoformat(b["written_utc"]) > REGISTERED)
        if eligible:
            all_groups[b["origin_session"]].append(b)
            hashes[b["origin_session"]][b["model"]] = h
    out, weeks, midweek, gaps = [], set(), [], []
    for day in sorted(all_groups):
        week = dt.date.fromisoformat(day).isocalendar()[:2]
        sched, source, gap = scheduled_origin(day, journal, cal)
        if gap:
            gaps.append({"origin": day, "scheduled_origin": sched, "source": source, "gap": gap})
        if day != sched:
            midweek.append({"origin": day, "scheduled_origin": sched, "source": source})
            continue                                              # midweek records are kept but never counted
        if week in weeks:
            continue
        weeks.add(week)
        group = all_groups[day]
        problem = _group_problem(day, group, journal) or _cadence_problem(day, group, all_groups, journal, live=not rehearsal)
        out.append({"day": day, "records": {r["model"]: r for r in group}, "entry_sha256": hashes[day], "invalid": problem,
                    "eligible": max((r.get("eligible_count") or 0) for r in group)})
        if limit is not None and len(out) == limit:
            break
    if report is not None:
        report["midweek_not_counted"] = midweek
        report["data_gaps"] = gaps
    return out


# ---- 2. scoring vintages (mechanical capture, no metric) ----------------------------------------------------------------------------------------------
def _manifest(journal: Path, day: str) -> Path:
    return journal / VINTAGES / f"{day}.json"


def capture_vintages(panel, journal: Path) -> dict:
    """store the scoring vintage of every issued origin whose clean window has matured (closes through t+21 for at least half the securities)."""
    days = {b["origin_session"] for b in _read(journal / DS.LEDGER) if b.get("kind") == "DIST_PREDICTION" and b.get("candidate_version") == DS.CANDIDATE}
    pos = {d: i for i, d in enumerate(panel.dates)}
    wrote = waiting = 0
    for day in sorted(days):
        i = pos.get(day)
        if _manifest(journal, day).exists():
            continue
        if i is None or i < 21 or i + 21 >= len(panel.dates) or min(np.isfinite(panel.close[:, j]).mean() for j in (i + 20, i + 21)) < 0.5:
            waiting += 1
            continue
        dates = [str(x) for x in panel.dates[i - 21: i + 22]]
        buf = io.BytesIO()
        np.savez_compressed(buf, dates=np.array(dates), tickers=np.array([str(t) for t in panel.tickers]), close=np.asarray(panel.close[:, i - 21: i + 22], float),
                            entry=np.asarray(panel.open[:, i + 1], float))
        raw = buf.getvalue()
        sha = _digest(raw)
        _immutable(journal / VINTAGES / f"{sha}.npz", raw)
        head = {"schema": "TR_DIST_SCORING_VINTAGE_V1", "origin": day, "exit": dates[-2], "clean_through": dates[-1], "sha256": sha, "asof_session": str(panel.dates[-1]), "sessions": dates,
                "captured_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
        wrote += _immutable(_manifest(journal, day), _canon(head).encode())
    return {"vintages_written": int(wrote), "waiting": waiting}


def maturity_header(journal: Path, day: str) -> dict | None:
    """dates and digest of a captured vintage; never opens the price payload."""
    path = _manifest(journal, day)
    if not path.is_file():
        return None
    v = json.loads(path.read_bytes())
    if (v.get("schema") != "TR_DIST_SCORING_VINTAGE_V1" or v.get("origin") != day or not day < v["exit"] < v["clean_through"] <= v["asof_session"]
            or len(v.get("sha256", "")) != 64 or any(c not in "0123456789abcdef" for c in v["sha256"])):
        raise ValueError(f"invalid maturity header for {day}")
    return v


def read_outcomes(journal: Path, head: dict, names) -> dict[str, dict]:
    """THE ONLY READ OF REALISED PRICES in this module: per stock the log return open(t+1) -> close(t+20), an unresolved reason, and the clean flag."""
    raw = (journal / VINTAGES / f"{head['sha256']}.npz").read_bytes()
    if _digest(raw) != head["sha256"]:
        raise ValueError("scoring vintage digest mismatch")
    with np.load(io.BytesIO(raw), allow_pickle=False) as z:
        dates, tick, close, entry = z["dates"].tolist(), z["tickers"].tolist(), z["close"], z["entry"]
    if (len(dates) != WINDOW or dates != sorted(set(dates)) or dates[21] != head["origin"] or dates[-2:] != [head["exit"], head["clean_through"]]
            or len(set(tick)) != len(tick) or close.shape != (len(tick), WINDOW) or entry.shape != (len(tick),)):
        raise ValueError("invalid scoring vintage dimensions or dates")
    at = {t: k for k, t in enumerate(tick)}
    clean = ~(np.abs(np.nan_to_num(daily_log_returns(close), nan=0.0)) > CAP).any(axis=1)
    out = {}
    for s in names:
        k = at.get(s)
        reason = "NOT_IN_PANEL" if k is None else ("NO_ENTRY_OPEN" if not (np.isfinite(entry[k]) and entry[k] > 0) else ("NO_EXIT_CLOSE" if not (np.isfinite(close[k, -2]) and close[k, -2] > 0) else None))
        out[s] = {"y": None if reason else float(np.log(close[k, -2] / entry[k])), "reason": reason, "clean": bool(k is not None and clean[k])}
    return out


def _origin_row(journal: Path, item: dict, head: dict) -> dict:
    if item["invalid"]:
        return {**M.invalid_origin(item["day"], item["eligible"], item["invalid"]), "scoring_sha256": head["sha256"], "entry_sha256": item["entry_sha256"]}
    names = sorted(set().union(*(r["tickers"] for r in item["records"].values())))
    row = M.origin_metrics(item["records"], read_outcomes(journal, head, names), item["eligible"], item["day"])
    return {**row, "scoring_sha256": head["sha256"], "entry_sha256": item["entry_sha256"]}


# ---- 3. the single decision ----------------------------------------------------------------------------------------------------------------------------
def _waiting(journal: Path, rehearsal: bool, today: dt.date) -> tuple[dict, list[dict], dict, dict]:
    """the published count policy: counted weeks (issuance metadata) and matured weeks (maturity HEADERS: dates only). No price payload is opened."""
    rep: dict = {}
    items = selection(journal, rehearsal, report=rep)
    heads = {it["day"]: maturity_header(journal, it["day"]) for it in items}
    matured = sum(1 for h in heads.values() if h is not None and dt.date.fromisoformat(h["clean_through"]) <= today)
    wait = {"status": "WAITING", "counted_weeks": len(items), "matured_weeks": matured, "sample": SAMPLE, "earliest_decision": EARLIEST.isoformat(),
            "first_counted_origin": items[0]["day"] if items else None, "midweek_not_counted": rep["midweek_not_counted"], "data_gaps": rep["data_gaps"], "contract_sha256": CONTRACT_SHA256}
    return wait, items, heads, rep


def counts(journal: Path, now: dt.datetime | None = None) -> dict:
    """the WAITING counts of the live stream WITHOUT ever deciding or writing (for operational views): the receipt if one exists, else the counts.
    Unlike `confirm`, this can never open a price payload or create the receipt, even after the date gate."""
    check_contract()
    now = now or dt.datetime.now(dt.timezone.utc)
    receipt = journal / RECEIPT
    if receipt.exists():
        return {"status": "DECIDED", "receipt": "PRESENT", "contract_sha256": CONTRACT_SHA256}
    wait, items, _, _ = _waiting(journal, False, now.astimezone(IST).date())
    return {**wait, "counted_origins": [it["day"] for it in items], "invalid_counted": [it["day"] for it in items if it["invalid"]]}


def confirm(journal: Path, rehearsal: bool = False, now: dt.datetime | None = None) -> dict:
    check_contract()
    now = now or dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(IST).date()
    receipt = journal / (REHEARSAL_RECEIPT if rehearsal else RECEIPT)
    if receipt.exists():
        return json.loads(receipt.read_bytes())
    wait, items, heads, rep = _waiting(journal, rehearsal, today)
    matured = wait["matured_weeks"]
    if len(items) < SAMPLE or matured < SAMPLE or (not rehearsal and today < EARLIEST):
        return wait                                               # counts only: no price payload has been opened
    rows = [_origin_row(journal, it, heads[it["day"]]) for it in items]
    res = M.decide(rows)
    res.update({"status": "SOFTWARE_REHEARSAL" if rehearsal else "DECIDED", "contract_sha256": CONTRACT_SHA256, "policy": POLICY, "decided_utc": now.isoformat(timespec="seconds"),
                "counted_origins": [it["day"] for it in items], "midweek_not_counted": rep["midweek_not_counted"], "data_gaps": rep["data_gaps"], "grade": REHEARSAL if rehearsal else "PROSPECTIVE_SHADOW"})
    _immutable(receipt, _canon(res).encode())
    return json.loads(receipt.read_bytes())


# ---- 4. operational drift monitor ---------------------------------------------------------------------------------------------------------------------
def drift_state(journal: Path, now: dt.datetime | None = None, rehearsal: bool = False) -> dict:
    """the contract's withdrawal rule, as specified by the owner on 23 Nov 2026. Coverage is D_RISK's pooled 90% coverage on clean, four-model common-support
    stock-weeks of the counted origins of one origin month. A month QUALIFIES only when (a) it has closed (the IST date is past its last day), (b) every
    counted origin in it has matured through t+21 or has a documented terminal status (an invalid counted week: its reason is recorded), and (c) it has at
    least 3 evaluable (matured, valid) counted origins. Two ADJACENT calendar months that both qualify and both lie outside [0.80, 0.97] withdraw the range;
    a month that does not qualify (missing, open, incomplete) breaks adjacency, so it can never bridge two breaches. Only the state is returned."""
    now = now or dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(IST).date()
    months: dict[str, dict] = defaultdict(lambda: {"evaluable": 0, "pending": 0, "terminal": 0, "n": 0, "hits": 0})
    for it in selection(journal, rehearsal, limit=None):
        m = months[it["day"][:7]]
        if it["invalid"]:
            m["terminal"] += 1
            continue
        head = maturity_header(journal, it["day"])
        if head is None or dt.date.fromisoformat(head["clean_through"]) > today:
            m["pending"] += 1
            continue
        row = _origin_row(journal, it, head)
        m["evaluable"] += 1
        m["n"] += row["clean"]["n"]
        m["hits"] += row["clean"]["models"]["D_RISK"]["hit90"]

    qualifying, withdrawn = drift_decision(months, today)
    return {"schema": "TR_DIST_RANGE_STATE_V1", "candidate_version": DS.CANDIDATE, "state": "WITHDRAWN" if withdrawn else "AVAILABLE", "withdrawn_after_month": withdrawn,
            "months_qualifying": len(qualifying), "months_waiting": sorted(k for k in months if k not in qualifying), "as_of_ist_date": today.isoformat(),
            "rule": "two adjacent closed, complete calendar months (at least 3 evaluable counted origins each) with pooled 90% coverage outside [0.80, 0.97] (preregistration-confirm-dist-v1.json drift_and_rollback; owner specification 2026-11-23)"}


def drift_decision(months: dict[str, dict], today: dt.date) -> tuple[dict[str, dict], str | None]:
    """pure rule over per-month tallies {"evaluable", "pending", "terminal", "n", "hits"}: the qualifying months and the month after which the range is
    withdrawn (None if not). Closed = `today` is on or after the first day of the next month; adjacency is by calendar month, never by qualifying order."""
    def closed(k: str) -> bool:
        y, mo = int(k[:4]), int(k[5:])
        return today >= dt.date(y + (mo == 12), 1 if mo == 12 else mo + 1, 1)

    qualifying = {k: v for k, v in months.items() if closed(k) and v["pending"] == 0 and v["evaluable"] >= DRIFT_MONTH_MIN and v["n"] > 0}
    breach = {k: not (DRIFT_BAND[0] <= v["hits"] / v["n"] <= DRIFT_BAND[1]) for k, v in qualifying.items()}
    for k in sorted(breach):
        y, mo = int(k[:4]), int(k[5:])
        prev = f"{y - (mo == 1)}-{12 if mo == 1 else mo - 1:02d}"
        if breach[k] and breach.get(prev):
            return qualifying, k
    return qualifying, None


def write_drift_state(journal: Path, now: dt.datetime | None = None) -> dict:
    """atomically replace the state file read by the stock page; a WITHDRAWN state is never reverted (the breach months remain in the record)."""
    path = journal / DRIFT_FILE
    if path.exists() and json.loads(path.read_bytes()).get("state") == "WITHDRAWN":
        return json.loads(path.read_bytes())
    st = drift_state(journal, now)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1))
    tmp.replace(path)
    return st
