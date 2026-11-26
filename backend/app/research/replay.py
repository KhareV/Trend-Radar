"""P15 read-only historical replay.

``replay`` answers: "what would a researcher have been able to compute at ``as_of_utc``, from what the archive held at ``archive_as_of``?". Two kinds of
reconstruction, never blended:

* ``RECOMPUTE`` - factor inputs recomputed from as-known RAW bars, split-reconstructed from actions known by the cutoff (``pit_core_v1``);
* ``SAVED``     - observations that an earlier published generation really stored (``legacy_v1`` and any other method), replayed verbatim with the method and
                  price basis it carried. A saved ``legacy_v1`` observation is NOT recomputed: its vendor-adjusted vintage is unknown.

If a required vintage is missing, corrupt, rights-blocked, withdrawn or in conflict the answer is ``UNREPRODUCIBLE`` (or ``RIGHTS_BLOCKED``) with the reason, not an
approximation from today's data. Realized outcomes live in a separate ``outcome`` block labelled ``REALIZED_AFTER_DECISION`` and never touch an input.
A synthetic dataset anywhere among the inputs makes the whole replay a fixture; no empirical claim is ever made.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Callable

from app.data.identity import IdentityConflict, IdentityRegistry
from app.data.rights import Decision, Operation, RightsRegistry
from app.research import asof
from app.research.archive import ArchiveStore
from app.research.archive_contracts import KINDS, REPLAY_VERSION, FACTOR_SET, ArchiveError, digest_json, iso_instant, parse_instant
from app.research.cohorts import FACTORS, WINDOW, compute_factors, rank_cohorts

MAX_LISTINGS = 1000
MAX_HORIZON = 252
REQUIRED_KINDS = ("SESSIONS", "UNIVERSE_MEMBERSHIP", "SECURITY_MASTER", "PRICE_BARS")
READ_OPERATIONS = (Operation.RETAIN, Operation.HISTORICAL_RESEARCH, Operation.INTERNAL_CALCULATION, Operation.DISPLAY)
LIMITATIONS = ("A replay of a SYNTHETIC fixture demonstrates code and the user interface only; it is not evidence about any market.",
               "No survivorship-bias-free claim is made: that needs a licensed historical constituent source proven to include inactive and delisted listings.",
               "Factor values are recomputed from RAW bars adjusted only for splits and bonuses known at the cutoff; dividends, rights issues and mergers are not applied to inputs.",
               "A realized outcome is a label measured after the decision; it is never an input and is not a forecast or a validated strategy result.",
               "Ranks are computed only among members that have a complete factor history; recent listings and short histories are left out of the ranks, which is itself a selection effect.",
               "Calendar basis and inactive-listing coverage are declared by the data supplier and recorded here; this application does not verify them.")

registry_provider: Callable[[], RightsRegistry] = lambda: RightsRegistry(())      # no real-provider grant ships with the application


def _utc(value: datetime | None, default: datetime) -> datetime:
    if value is None:
        return default
    if value.tzinfo is None or value.utcoffset() is None:
        raise ArchiveError("NAIVE_INSTANT")
    try:
        return value.astimezone(timezone.utc)
    except (OverflowError, ValueError) as exc:
        raise ArchiveError("INVALID_INSTANT") from exc


def _ref(row: dict) -> dict:
    return {"dataset_id": row["dataset_id"], "kind": row["kind"], "vintage": row["vintage"], "rights_mode": row["rights_mode"], "created_at": row["created_at"], "record_count": row["record_count"],
            "content_hash": row["content_hash"], "manifest_hash": row["manifest_hash"], "provider": row["provider"], "coverage_json": row["coverage_json"]}


def rights_state(row: dict, registry: RightsRegistry, now: datetime) -> str | None:
    """None when the dataset may be used now; otherwise the reason it may not. Evaluated at READ time: a revocation, an expiry or a retention end is immediate."""
    if row["rights_mode"] != "LICENSED":
        return None
    rights = json.loads(row["rights_json"])
    for operation in READ_OPERATIONS:
        decision = registry.decide(provider=rights.get("provider", row["provider"]), dataset=rights.get("dataset", ""), jurisdiction="IN", operation=operation, asset_field="historical_archive", at=now)
        if decision.decision != Decision.ALLOW:
            return f"{operation.value}:{decision.reason}"
    return None


def load_view(store: ArchiveStore, *, archive_as_of: datetime, universe_id: str | None, registry: RightsRegistry, kinds=None) -> asof.ArchiveView:
    """Verified, rights-checked, merged records of the datasets that existed at ``archive_as_of`` and are still usable NOW. A dataset that has since been rolled
    back is withdrawn data and is never served, whatever archive time is asked for; a corrupt or rights-blocked one makes its kind unavailable."""
    view = asof.ArchiveView()
    now = store.clock()
    synthetic = []
    for kind in (kinds if kinds is not None else tuple(k for k in KINDS if k not in ("EVENT_EVIDENCE", "PIT_SECTOR_MEMBERSHIP"))):
        merged: dict[str, dict] = {}
        refs, reason = [], None
        rows = store.datasets(kind=kind, archive_as_of=archive_as_of)
        replaced = set()                                                                                    # ids superseded (transitively) by a live COMMITTED dataset of the same kind
        by_id = {r["dataset_id"]: r for r in rows}
        for r in rows:
            if r["status"] == "COMMITTED" and store.current_status(r["dataset_id"]) == "COMMITTED":
                nxt = r.get("supersedes")
                while nxt and nxt not in replaced:
                    replaced.add(nxt)
                    nxt = by_id.get(nxt, {}).get("supersedes")
        for row in rows:
            if row["status"] != "COMMITTED":
                if row["status"] == "CORRUPT":
                    reason = reason or "ARCHIVE_CORRUPT"
                elif row["status"] == "ROLLED_BACK" and (kind != "UNIVERSE_MEMBERSHIP" or universe_id is None or row["universe_id"] == universe_id):
                    view.withdrawn.append({"dataset_id": row["dataset_id"], "kind": kind, "reason": "ROLLED_BACK", "replaced": row["dataset_id"] in replaced})
                continue
            if kind == "UNIVERSE_MEMBERSHIP" and universe_id is not None and row["universe_id"] != universe_id:
                continue
            current = store.current_status(row["dataset_id"])
            if current == "ROLLED_BACK":
                view.withdrawn.append({"dataset_id": row["dataset_id"], "kind": kind, "reason": "ROLLED_BACK"})
                continue
            if current == "CORRUPT":
                view.withheld.append({"dataset_id": row["dataset_id"], "kind": kind, "reason": "ARCHIVE_CORRUPT"})
                reason = "ARCHIVE_CORRUPT"
                continue
            blocked = rights_state(row, registry, now)
            if blocked:
                view.withheld.append({"dataset_id": row["dataset_id"], "kind": kind, "reason": "RIGHTS_BLOCKED"})
                reason = "RIGHTS_BLOCKED"
                continue
            try:
                records = store.load_records(row["dataset_id"])
            except ArchiveError as exc:
                view.withheld.append({"dataset_id": row["dataset_id"], "kind": kind, "reason": exc.code})
                reason = "ARCHIVE_CORRUPT" if reason != "RIGHTS_BLOCKED" else reason
                continue
            if kind == "SAVED_OBSERVATIONS" and json.loads(row["manifest_json"]).get("publication_provenance") != "P03_RECEIPT_V1":
                view.withheld.append({"dataset_id": row["dataset_id"], "kind": kind, "reason": "UNVERIFIED_PROVENANCE"})
                reason = reason or "UNVERIFIED_PROVENANCE"
                continue
            for rec in records:
                key = rec["record_key"]
                if key in merged and merged[key] != rec:
                    reason = "ARCHIVE_CONFLICT"
                merged[key] = rec
            refs.append(_ref(row))
            synthetic.append(row["rights_mode"] == "SYNTHETIC_ONLY")
        if reason == "ARCHIVE_CONFLICT":
            view.unavailable[kind] = reason
            continue
        if merged:
            view.records[kind] = [merged[k] for k in sorted(merged)]
            view.refs[kind] = refs
            if reason in ("RIGHTS_BLOCKED", "ARCHIVE_CORRUPT"):
                view.unavailable[kind] = "PARTIAL_" + reason                       # some datasets of this kind were unusable: the rest do not make a complete record
            elif reason == "UNVERIFIED_PROVENANCE":
                view.unavailable[kind] = reason
        else:
            view.unavailable[kind] = reason or "NO_DATASET"
    view.synthetic_only = (not synthetic) or any(synthetic)                         # ANY synthetic dataset among the inputs makes the replay a fixture
    bases = {r["calendar_basis"] for r in view.get("SESSIONS")}
    view.calendar_basis = None if not bases else bases.pop() if len(bases) == 1 else "MIXED"
    return view


def coverage_summary(store: ArchiveStore, registry: RightsRegistry | None = None) -> dict:
    """What a researcher can ask about: the archived session range, the calendar basis and the universes. Only datasets whose use is permitted NOW contribute."""
    registry = registry or registry_provider()
    now = store.clock()
    out: dict[str, Any] = {"sessions": None, "universes": []}
    rows = [r for r in store.datasets(archive_as_of=now) if r["status"] == "COMMITTED" and rights_state(r, registry, now) is None]
    out["universes"] = sorted({r["universe_id"] for r in rows if r["kind"] == "UNIVERSE_MEMBERSHIP" and r["universe_id"]})
    try:
        days, bases = [], set()
        for row in rows:
            if row["kind"] == "SESSIONS":
                for rec in store.load_records(row["dataset_id"]):
                    if rec["kind"] != "CLOSED":
                        days.append(rec["session_date"])
                    bases.add(rec["calendar_basis"])
        if days:
            out["sessions"] = {"first": min(days), "last": max(days), "count": len(set(days)), "calendar_basis": bases.pop() if len(bases) == 1 else "MIXED"}
    except ArchiveError:
        out["sessions"] = None
    return out


def _gaps(view: asof.ArchiveView, used: tuple[str, ...]) -> list[dict]:
    """A required kind that is absent or only partly usable is a gap; so is ANY unusable (corrupt / rights-blocked / conflicting) dataset of a kind this request uses.
    A kind that simply has no dataset is not a gap unless it is required (no corporate action archived means none is known)."""
    out = []
    withdrawn_kinds = {w["kind"] for w in view.withdrawn if not w.get("replaced")}                         # a rollback that has a live successor is a correction, not a loss
    for kind in used:
        if kind in withdrawn_kinds:
            out.append({"kind": kind, "reason": "WITHDRAWN_DATASET"})                                              # a rolled-back dataset of an input kind would otherwise vanish silently (e.g. an unapplied split)
            continue
        reason = view.unavailable.get(kind)
        if kind in REQUIRED_KINDS and (kind not in view.records or (reason or "").startswith("PARTIAL_")):
            out.append({"kind": kind, "reason": reason or "NO_DATASET"})
        elif kind not in REQUIRED_KINDS and reason and reason != "NO_DATASET":
            out.append({"kind": kind, "reason": reason})
    return out


def _validity(view: asof.ArchiveView, gaps: list[dict], partial: bool, survivorship_declared: bool = True) -> tuple[str, str]:
    reasons = {g["reason"] for g in gaps}
    if any("RIGHTS_BLOCKED" in r for r in reasons):
        return "RIGHTS_BLOCKED", "BLOCKED"
    if any("ARCHIVE_CORRUPT" in r for r in reasons):
        return "ARCHIVE_CORRUPT", "BLOCKED"
    if gaps:
        return "UNREPRODUCIBLE", "BLOCKED"
    if view.synthetic_only or view.calendar_basis != "REAL_EXCHANGE_CALENDAR":
        return ("PARTIAL" if partial else "SYNTHETIC_FIXTURE_ONLY"), "BLOCKED_SYNTHETIC_OR_APPROXIMATE_INPUTS"
    return ("PARTIAL" if partial or not survivorship_declared else "VALID_PIT_REPLAY"), "PERMITTED_BY_RIGHTS_NOT_VALIDATED"


def survivorship(view: asof.ArchiveView, universe: dict, reg_now: IdentityRegistry | None, session: date) -> dict:
    """Warnings, plus a REALIZED_AFTER_DECISION annotation computed from the registry as it is known NOW (never from the cutoff's)."""
    warnings = ["NO_SURVIVORSHIP_BIAS_FREE_CLAIM"]
    if view.synthetic_only:
        warnings.append("SYNTHETIC_UNIVERSE_NOT_A_REAL_HISTORICAL_CONSTITUENT_LIST")
    declared = [json.loads(r.get("coverage_json") or "{}").get("includes_inactive_listings") is True for r in view.refs.get("UNIVERSE_MEMBERSHIP", [])]
    if not declared or not all(declared):
        warnings.append("INACTIVE_AND_DELISTED_COVERAGE_NOT_DECLARED")
    later_inactive = []
    if reg_now is not None:
        for listing_id in sorted(l["listing_id"] for l in universe.get("listings", [])):
            listing = reg_now.listings.get(listing_id)
            if listing is not None and listing.valid_to is not None and listing.valid_to > session:
                later_inactive.append(listing_id)
    return {"warnings": warnings, "inactive_coverage_declared": bool(declared) and all(declared),
            "members_later_delisted": {"label": "REALIZED_AFTER_DECISION", "count": len(later_inactive), "listing_ids": later_inactive[:50], "note": "Shown only to demonstrate that former members are retained; never an input."}}


def coverage_report(view: asof.ArchiveView) -> dict:
    datasets = {k: [{key: v for key, v in r.items() if key != "coverage_json"} for r in view.refs.get(k, [])] for k in KINDS if view.refs.get(k)}
    return {"datasets": datasets, "unavailable": view.unavailable, "withheld": view.withheld, "withdrawn": view.withdrawn, "calendar": {"basis": view.calendar_basis}, "synthetic_only": view.synthetic_only}


def _benchmark(view: asof.ArchiveView, benchmark_id: str | None, t: datetime, sessions: list[dict]) -> dict:
    # Only a benchmark that had at least one bar AVAILABLE by the cutoff can be chosen by default (a series backfilled later must not change an input).
    window = [s["session_date"] for s in sessions[-64:]]
    candidates = [k for k, rows in view.grouped("BENCHMARK_BARS", "listing_id").items() if any(parse_instant(r["available_at"]) <= t for r in rows)]
    usable = {k: set(asof.as_known_series(view, "BENCHMARK_BARS", k, None, t, sessions[-WINDOW:], adjust=False)["dates"]) for k in candidates}     # bars that would actually be USED, not merely present
    ranked = sorted(candidates, key=lambda k: (-len(set(window) & usable[k]), k))                              # the best-covering series, decided by information available at t only
    tie = len(ranked) > 1 and len(set(window) & usable[ranked[0]]) == len(set(window) & usable[ranked[1]])
    chosen = benchmark_id or (ranked[0] if ranked else None)
    ids = sorted(candidates)
    if chosen is None or chosen not in ids:
        return {"state": "MISSING", "benchmark_id": chosen, "closes": {}, "missing_sessions": [s["session_date"] for s in sessions[-64:]]}
    series = asof.as_known_series(view, "BENCHMARK_BARS", chosen, None, t, sessions[-WINDOW:], adjust=False)
    window = [s["session_date"] for s in sessions[-64:]]
    present = set(series["dates"])
    missing = [d for d in window if d not in present]
    return {"state": "COMPLETE" if not missing else "GAPS", "benchmark_id": chosen, "closes": dict(zip(series["dates"], series["closes"])), "missing_sessions": missing, "vintage": series["vintage"],
            "default_tie_broken_by_name": bool(tie and benchmark_id is None)}


def _decision(view: asof.ArchiveView, t: datetime):
    sessions = asof.trading_sessions(view, t)
    return sessions, (date.fromisoformat(sessions[-1]["session_date"]) if sessions else None)


def _blocked_payload(base: dict, view: asof.ArchiveView, gaps: list[dict], extra: dict | None = None) -> dict:
    validity, empirical = _validity(view, gaps, False)
    return {**base, "validity": validity, "empirical_use": empirical, "gaps": gaps, "universe": None, "survivorship": None, "coverage": coverage_report(view), "limitations": list(LIMITATIONS), **(extra or {})}


def _calendar_end(t: datetime) -> date:
    """The last exchange-local date whose session could have closed by t: today's date if t is at or after 15:30 IST, otherwise yesterday's."""
    local = t.astimezone(asof.IST)
    day = local.date()
    return day if (local.hour, local.minute) >= (15, 30) else date.fromordinal(day.toordinal() - 1)


def _universe_payload(view, universe_id, t, archive_at):
    gaps = _gaps(view, REQUIRED_KINDS + ("CORPORATE_ACTIONS", "BENCHMARK_BARS"))
    sessions, session = _decision(view, t)
    out: dict[str, Any] = {"schema_version": REPLAY_VERSION, "as_of_utc": iso_instant(t), "archive_as_of": iso_instant(archive_at), "universe_id": universe_id}
    if session is None or gaps:
        return _blocked_payload(out, view, gaps or [{"kind": "SESSIONS", "reason": "NO_SESSION_AT_AS_OF"}])
    window_start = date.fromisoformat(sessions[max(0, len(sessions) - WINDOW)]["session_date"])
    unknown = asof.calendar_state(view, window_start, _calendar_end(t), t)                                         # through the cutoff's own exchange-local day, so a missing or late tail is seen
    if unknown["weekdays_without_record"]:
        return _blocked_payload(out, view, [{"kind": "SESSIONS", "reason": "CALENDAR_HAS_UNRECORDED_WEEKDAYS"}], {"calendar": unknown, "decision_session": session.isoformat()})
    try:
        reg = asof.build_registry(view, t)
    except (IdentityConflict, ValueError, TypeError, AttributeError, KeyError):
        return _blocked_payload(out, view, [{"kind": "SECURITY_MASTER", "reason": "IDENTITY_CONFLICT"}])
    universe = asof.pit_universe(view, universe_id, t, session, reg)
    if len(universe["listings"]) > MAX_LISTINGS:
        raise ArchiveError("TOO_MANY_LISTINGS", 422, f"{len(universe['listings'])} members; the limit is {MAX_LISTINGS}")
    try:
        reg_now = asof.build_registry(view, archive_at)
    except (IdentityConflict, ValueError):
        reg_now = None
    surv = survivorship(view, universe, reg_now, session)
    problems = sorted({e["reason"] for e in universe["excluded"] if e["reason"] != "NOT_EFFECTIVE_AT_SESSION"})
    empty = universe["state"] == "COHORT_EMPTY"
    validity, empirical = _validity(view, [], bool(problems) or empty, surv["inactive_coverage_declared"])
    gaps_out: list[dict] = []
    if universe["state"] == "UNIVERSE_NOT_KNOWN_AT_AS_OF":
        validity, empirical = "UNREPRODUCIBLE", "BLOCKED"
        gaps_out = [{"kind": "UNIVERSE_MEMBERSHIP", "reason": "UNIVERSE_NOT_KNOWN_AT_AS_OF"}]
    elif problems:
        gaps_out = [{"kind": "UNIVERSE_MEMBERSHIP", "reason": "MEMBERS_EXCLUDED:" + ",".join(problems)}]
    elif empty:
        gaps_out = [{"kind": "UNIVERSE_MEMBERSHIP", "reason": "EMPTY_UNIVERSE"}]
    elif not surv["inactive_coverage_declared"] and validity == "PARTIAL":
        gaps_out = [{"kind": "UNIVERSE_MEMBERSHIP", "reason": "INACTIVE_COVERAGE_NOT_DECLARED"}]
    return {**out, "validity": validity, "empirical_use": empirical, "gaps": gaps_out, "universe": universe, "survivorship": surv, "coverage": coverage_report(view), "limitations": list(LIMITATIONS),
            "calendar": unknown, "decision_session": session.isoformat()}


def _times(store: ArchiveStore, as_of_utc: datetime, archive_as_of: datetime | None) -> tuple[datetime, datetime, datetime]:
    now = store.clock()
    archive_at = _utc(archive_as_of, now)
    t = _utc(as_of_utc, now)
    if archive_at > now:
        raise ArchiveError("ARCHIVE_AS_OF_IN_THE_FUTURE", 422)
    if t > archive_at:
        raise ArchiveError("AS_OF_AFTER_ARCHIVE_TIME", 422)
    return now, archive_at, t


def _revoked_since(store: ArchiveStore, view: asof.ArchiveView, registry: RightsRegistry, archive_at: datetime) -> bool:
    """The final decision, taken with a FRESH registry just before anything is released."""
    used = {r["dataset_id"] for rows in view.refs.values() for r in rows}
    now = store.clock()
    return any(row["dataset_id"] in used and rights_state(row, registry, now) for row in store.datasets(archive_as_of=archive_at))


def _scrub(result: dict, view: asof.ArchiveView) -> dict:
    """A result whose right was revoked mid-request: lifecycle only. No identifiers, hashes, counts, clocks or calendar of the datasets survive."""
    keep = ("schema_version", "as_of_utc", "archive_as_of", "universe_id", "method_id", "price_basis", "factor_set", "limitations", "claims")
    out = {k: result.get(k) for k in keep if k in result}
    hidden = [{"kind": r["kind"], "reason": "RIGHTS_BLOCKED"} for rows in view.refs.values() for r in rows]
    out.update({"validity": "RIGHTS_BLOCKED", "empirical_use": "BLOCKED", "gaps": [{"kind": "RIGHTS", "reason": "RIGHTS_BLOCKED"}], "universe": None, "survivorship": None, "records": [], "cohorts": {}, "benchmark": None,
                "saved": None, "financials": None, "outcome": None, "coverage": {"datasets": {}, "unavailable": {}, "withheld": hidden, "withdrawn": [], "calendar": {"basis": None}, "synthetic_only": view.synthetic_only},
                "provenance": {"replay_version": REPLAY_VERSION, "datasets": [], "method": {"method_id": result.get("method_id"), "factor_set": result.get("factor_set")}}})
    return out


def universe_at(store: ArchiveStore, *, as_of_utc: datetime, universe_id: str, archive_as_of: datetime | None, registry: RightsRegistry | None = None) -> dict:
    fetch = (lambda: registry) if registry is not None else registry_provider
    now, archive_at, t = _times(store, as_of_utc, archive_as_of)
    view = load_view(store, archive_as_of=archive_at, universe_id=universe_id, registry=fetch())
    payload = _universe_payload(view, universe_id, t, archive_at)
    if _revoked_since(store, view, fetch(), archive_at):
        return {**_scrub(payload, view), "schema_version": REPLAY_VERSION, "limitations": list(LIMITATIONS)}
    return payload


def replay(store: ArchiveStore, *, as_of_utc: datetime, universe_id: str, method_id: str = FACTOR_SET, archive_as_of: datetime | None = None, price_basis: str = "RECONSTRUCTED_AS_KNOWN",
           benchmark_id: str | None = None, include_financials: bool = False, outcome_horizon: int | None = None, screen: dict | None = None,
           registry: RightsRegistry | None = None) -> dict:
    fetch = (lambda: registry) if registry is not None else registry_provider
    now, archive_at, t = _times(store, as_of_utc, archive_as_of)
    if price_basis != "RECONSTRUCTED_AS_KNOWN" and method_id == FACTOR_SET:
        raise ArchiveError("PRICE_BASIS_NOT_POINT_IN_TIME", 422, "only RECONSTRUCTED_AS_KNOWN bars may feed a historical factor")
    if outcome_horizon is not None and not 1 <= outcome_horizon <= MAX_HORIZON:
        raise ArchiveError("INVALID_HORIZON", 422)
    if screen is not None:
        try:
            json.dumps(screen, allow_nan=False)
        except (TypeError, ValueError, RecursionError) as exc:
            raise ArchiveError("INVALID_SCREEN", 422, "screen is not plain JSON") from exc
    if screen is not None and method_id == FACTOR_SET:
        raise ArchiveError("SCREEN_REQUIRES_A_SAVED_METHOD", 422, "a saved screen applies to a saved generation, not to recomputed factors")
    view = load_view(store, archive_as_of=archive_at, universe_id=universe_id, registry=fetch())
    used = REQUIRED_KINDS + ("CORPORATE_ACTIONS", "BENCHMARK_BARS") + (("SAVED_OBSERVATIONS",) if method_id != FACTOR_SET else ()) + (("FINANCIAL_VINTAGES",) if include_financials else ())
    base = _universe_payload(view, universe_id, t, archive_at)
    extra_gaps = _gaps(view, used)
    request = {"as_of_utc": iso_instant(t), "archive_as_of": iso_instant(archive_at), "universe_id": universe_id, "method_id": method_id, "price_basis": price_basis, "benchmark_id": benchmark_id,
               "include_financials": include_financials, "outcome_horizon": outcome_horizon, "screen_hash": None if screen is None else digest_json(screen)}
    result: dict[str, Any] = {"schema_version": REPLAY_VERSION, "as_of_utc": request["as_of_utc"], "archive_as_of": request["archive_as_of"], "universe_id": universe_id, "method_id": method_id,
                              "price_basis": price_basis, "factor_set": FACTOR_SET if method_id == FACTOR_SET else None, "validity": base["validity"], "empirical_use": base["empirical_use"],
                              "gaps": base["gaps"], "universe": base["universe"], "survivorship": base["survivorship"], "coverage": base["coverage"], "records": [], "cohorts": {}, "benchmark": None,
                              "saved": None, "financials": None, "outcome": None, "limitations": list(LIMITATIONS), "claims": {"survivorship_bias_free": False, "forecasting_validated": False, "empirically_validated": False}}
    if "calendar" in base:
        result["calendar"], result["decision_session"] = base["calendar"], base["decision_session"]
    if extra_gaps and base["universe"] is not None:                                                                  # an unusable dataset the request depends on blocks the whole replay
        validity, empirical = _validity(view, extra_gaps, False)
        result.update({"validity": validity, "empirical_use": empirical, "gaps": extra_gaps, "universe": None, "survivorship": None})
    if result["universe"] is None or result["validity"] in ("UNREPRODUCIBLE", "RIGHTS_BLOCKED", "ARCHIVE_CORRUPT"):
        result["provenance"] = _provenance(view, request, result, None)
        return _scrub(result, view) if _revoked_since(store, view, fetch(), archive_at) else result                    # every exit takes the final rights decision
    base_gaps = list(result["gaps"])
    sessions, session = _decision(view, t)
    reg = asof.build_registry(view, t)
    members = result["universe"]["listings"]
    result["decision_session"] = session.isoformat()
    result["clocks"] = {"decision_cutoff_utc": iso_instant(t), "decision_session": session.isoformat(), "decision_session_close_utc": sessions[-1]["close_at_utc"], "archive_time_utc": iso_instant(archive_at),
                        "calendar_basis": view.calendar_basis}
    audit: dict[str, Any] = {}
    if method_id != FACTOR_SET:
        _saved(view, result, method_id, t, session, members, screen)
    else:
        _recompute(view, result, reg, members, sessions, t, benchmark_id, audit)
        request["benchmark_id"] = result["benchmark"]["benchmark_id"]                                        # the RESOLVED benchmark is part of the reproducibility manifest
    if include_financials:
        result["financials"] = _financials(view, members, t)
    if outcome_horizon:
        try:
            reg_outcome = asof.build_registry(view, archive_at)                                                       # outcomes may use everything the archive knew by its own time
        except (IdentityConflict, ValueError):
            reg_outcome = reg
        result["outcome"] = _outcome(view, reg_outcome, members, session, outcome_horizon, archive_at)
    # INSUFFICIENT_HISTORY (an IPO, a short history) is an honest state of the world; a missing input, a stale bar or a refused adjustment is a gap in the archive.
    partial = any(f["state"] in ("MISSING_INPUT", "STALE", "PROVIDER_ERROR") for r in result["records"] for f in r["factors"].values()) if method_id == FACTOR_SET else False
    partial = partial or bool(result.get("saved") and result["saved"].get("state") != "AVAILABLE")
    declared = bool(result["survivorship"] and result["survivorship"]["inactive_coverage_declared"])
    missing_factors = sum(1 for r in result["records"] for f in r["factors"].values() if f["state"] in ("MISSING_INPUT", "STALE", "PROVIDER_ERROR")) if method_id == FACTOR_SET else 0
    if missing_factors:
        result["gaps"] = [*result["gaps"], {"kind": "FACTORS", "reason": f"FACTOR_INPUTS_MISSING:{missing_factors}"}]
    nothing_ranked = method_id == FACTOR_SET and result["cohorts"].get("rs_raw", {}).get("cohort_size", 0) == 0
    if nothing_ranked and not base_gaps:
        base_gaps = [{"kind": "FACTORS", "reason": "NO_RANKABLE_LISTINGS"}]                                       # nothing could be computed at that moment: not a clean replay
        result["gaps"] = [*result["gaps"], *base_gaps]
    partial = partial or bool(base_gaps)
    validity, empirical = _validity(view, [], partial, declared)
    if not declared and validity == "PARTIAL" and not any(g["reason"] == "INACTIVE_COVERAGE_NOT_DECLARED" for g in result["gaps"]):
        result["gaps"] = [*result["gaps"], {"kind": "UNIVERSE_MEMBERSHIP", "reason": "INACTIVE_COVERAGE_NOT_DECLARED"}]
    if method_id != FACTOR_SET and validity == "VALID_PIT_REPLAY":
        validity = "PARTIAL"                                                                                         # a saved generation's price basis is not point-in-time reconstructable
        result["gaps"] = [*result["gaps"], {"kind": "SAVED_OBSERVATIONS", "reason": "SAVED_NON_PIT_BASIS"}]
    if result.get("saved") and result["saved"]["state"] == "NO_SAVED_GENERATION_AT_AS_OF":
        validity, empirical = "UNREPRODUCIBLE", "BLOCKED"
        result["gaps"] = [{"kind": "SAVED_OBSERVATIONS", "reason": "NO_SAVED_GENERATION_AT_AS_OF"}]
    elif result.get("saved") and result["saved"]["state"] != "AVAILABLE":
        validity, empirical = "UNREPRODUCIBLE", "BLOCKED"
        result["gaps"] = [{"kind": "SAVED_OBSERVATIONS", "reason": result["saved"]["state"]}]
    result["validity"], result["empirical_use"] = validity, empirical
    # Rights are decided again just before anything is released: a revocation during the computation is honoured.
    if _revoked_since(store, view, fetch(), archive_at):
        return _scrub(result, view)
    result["provenance"] = _provenance(view, request, result, result.get("decision_session"))
    if audit:
        result["audit_after_cutoff"] = {"label": "EXCLUDED_FROM_INPUTS_AND_FROM_THE_RESULT_HASH", "listings": audit}
    return result


def _provenance(view: asof.ArchiveView, request: dict, result: dict, session: str | None) -> dict:
    refs = sorted((r for rows in view.refs.values() for r in rows), key=lambda r: (r["kind"], r["dataset_id"]))
    core = {"replay_version": REPLAY_VERSION, "request": request, "decision_session": session, "datasets": [(r["dataset_id"], r["manifest_hash"]) for r in refs]}
    hashed = {k: result.get(k) for k in ("validity", "empirical_use", "gaps", "universe", "records", "cohorts", "benchmark", "saved", "financials", "outcome")}
    return {"replay_version": REPLAY_VERSION, "datasets": [{k: v for k, v in r.items() if k != "coverage_json"} for r in refs], "manifest_hash": digest_json(core), "result_hash": digest_json(hashed),
            "method": {"method_id": result["method_id"], "factor_set": result.get("factor_set")}}


def _recompute(view, result, reg, members, sessions, t, benchmark_id, audit):
    bench = _benchmark(view, benchmark_id, t, sessions)
    result["benchmark"] = {k: v for k, v in bench.items() if k != "closes"}
    per_listing, records = {}, []
    all_dates = [s["session_date"] for s in sessions]
    for m in members:
        listing = reg.listings[m["listing_id"]]
        since = [d for d in all_dates if date.fromisoformat(d) >= listing.valid_from]
        expected = since[-WINDOW:]
        wanted = set(expected)
        series = asof.as_known_series(view, "PRICE_BARS", m["listing_id"], m["instrument_id"], t, [s for s in sessions if s["session_date"] in wanted], adjust=True,
                                      currency=reg.instruments[m["instrument_id"]].currency, exchange=listing.exchange)
        truncated = listing.valid_from < date.fromisoformat(all_dates[0])
        if series["state"] in ("NO_INSTRUMENT_MAPPING", "ADJUSTMENT_REFUSED", "INVALID_STORED_BAR"):
            factors = {f: {"state": "MISSING_INPUT", "value": None, "reason": series["reasons"].get("*", series["state"])} for f in FACTORS}
        else:
            factors = compute_factors(series["closes"], series["dates"], expected, bench["closes"] if bench["state"] != "MISSING" else None, listed_sessions=len(since), history_truncated=truncated)
        per_listing[m["listing_id"]] = factors
        valid = all(f["state"] == "VALID" for f in factors.values())
        records.append({"listing_id": m["listing_id"], "symbol_at_session": m["symbol_at_session"], "issuer_id": m["issuer_id"], "instrument_id": m["instrument_id"], "sessions_since_listing": len(since),
                        "state": "VALID" if valid else "PARTIAL_FACTORS", "factors": factors, "inputs": {"price_basis": "RECONSTRUCTED_AS_KNOWN", "adjustment_vintage": series.get("vintage"), "actions_applied": series.get("actions_applied", []),
                        "actions_known_not_yet_effective": series.get("actions_known_not_yet_effective", []), "revisions_used": series.get("revisions", []), "bar_state": series["state"],
                        "missing_sessions": series["missing_sessions"][:20], "bar_reasons": series["reasons"]}})
        if any(series["excluded_after_cutoff"].values()):
            audit[m["listing_id"]] = series["excluded_after_cutoff"]
    cohorts = rank_cohorts(per_listing)
    for rec in records:
        rec["ranks"] = {f: cohorts[f]["ranks"].get(rec["listing_id"]) for f in FACTORS}
    result["records"] = records
    result["cohorts"] = {f: {"cohort_size": c["cohort_size"], "state": c["state"]} for f, c in cohorts.items()}


def _saved(view, result, method_id, t, session, members, screen):
    headers = [r for r in view.get("SAVED_OBSERVATIONS") if r["record_type"] == "GENERATION" and r["method_id"] == method_id]
    for header in headers:
        payloads = [r["payload"] for r in view.get("SAVED_OBSERVATIONS") if r["record_type"] == "OBSERVATION" and r["scan_run_id"] == header["scan_run_id"]]
        if not _saved_binding_intact(header, payloads):
            result["saved"] = {"state": "GENERATION_INTEGRITY_FAILED", "method_id": method_id, "items": [], "item_count": 0,
                               "note": "Original publication evidence is absent or does not match the archived generation."}
            return
    # Original availability comes from the P03 receipt, independently checked at
    # archive insertion. Session time and archive insertion time never stand in for it.
    gens = [r for r in headers if parse_instant(r["publication"]["published_at"]) <= t and r["source_manifest"]["session_date"] <= session.isoformat()]
    if not gens:
        result["saved"] = {"state": "NO_SAVED_GENERATION_AT_AS_OF", "method_id": method_id}
        return
    gen = max(gens, key=lambda r: (r["published_at"], r["scan_run_id"]))
    items = [r["payload"] for r in view.get("SAVED_OBSERVATIONS") if r["record_type"] == "OBSERVATION" and r["scan_run_id"] == gen["scan_run_id"]]
    items.sort(key=lambda x: x["listing_id"])
    expected = gen.get("item_count")
    intact = expected == len(items) and gen.get("items_digest") == items_digest(items)                         # a header and its observations must match exactly (count and digest)
    saved: dict[str, Any] = {"state": "AVAILABLE" if intact else "GENERATION_INTEGRITY_FAILED", "method_id": method_id, "scan_run_id": gen["scan_run_id"], "manifest_sha256": gen["manifest_sha256"],
                             "published_at": gen["published_at"], "session_date": gen["session_date"], "price_basis": gen.get("price_basis"), "recomputable_as_known": False,
                             "note": "Replayed as stored. Its price basis is not point-in-time reconstructable, so it is not recomputed.", "items": items, "item_count": len(items)}
    member_ids = {m["listing_id"] for m in members}
    saved_ids = {i["listing_id"] for i in items}
    if not intact:
        saved["items"], saved["item_count"] = [], 0                                                         # nothing of a generation that does not match its own header is shown
        saved["note"] = "The archived observations do not match their generation header, so none are shown."
        result["saved"], result["records"] = saved, []
        return
    saved["universe_check"] = {"in_pit_universe_not_in_generation": sorted(member_ids - saved_ids)[:50], "in_generation_not_in_pit_universe": sorted(saved_ids - member_ids)[:50]}
    if screen is not None:
        from app.screening.evaluator import evaluate_array
        from app.serving.service import ServingError
        try:
            saved["screen"] = evaluate_array(items, screen, gen["session_date"])
        except ServingError as exc:
            raise ArchiveError("INVALID_SCREEN", 422, exc.code) from exc
    result["saved"] = saved
    result["records"] = []


def _saved_binding_intact(header: dict, items: list[dict]) -> bool:
    """Check the immutable evidence copied at trusted P03 ingestion; this self-check
    is only used for datasets with the independently minted catalogue provenance marker."""
    try:
        publication, manifest = header["publication"], header["source_manifest"]
        receipt = {k: publication[k] for k in ("scan_run_id", "pointer_version", "manifest_digest", "published_at")}
        return (digest_json(receipt) == publication["receipt_sha256"]
                and digest_json(manifest) == header["manifest_sha256"] == publication["manifest_digest"]
                and header["scan_run_id"] == publication["scan_run_id"] == manifest["scan_run_id"]
                and header["method_id"] == manifest["method_version"]
                and header["session_date"] == manifest["session_date"]
                and header["universe_revision_id"] == manifest["universe_revision_id"]
                and header["rights_mode"] == manifest["rights_mode"]
                and parse_instant(header["published_at"]) == parse_instant(publication["published_at"])
                and header["item_count"] == len(items) == manifest["payload_count"] == manifest["eligible_count"]
                and {i["listing_id"] for i in items} == {i["listing_id"] for i in manifest["payloads"]}
                and len({i["listing_id"] for i in items}) == len(items)
                and header["items_digest"] == items_digest(items))
    except (KeyError, TypeError, ValueError, ArchiveError):
        return False


def items_digest(items: list[dict]) -> str:
    return digest_json(sorted(items, key=lambda x: x["listing_id"]))


def _financials(view, members, t):
    if "FINANCIAL_VINTAGES" not in view.records:
        return {"state": "UNAVAILABLE", "reason": view.unavailable.get("FINANCIAL_VINTAGES", "NO_DATASET"), "issuers": []}
    out, ambiguous_all = [], []
    for issuer in sorted({m["issuer_id"] for m in members})[:200]:
        rows, ambiguous = asof.financial_as_known(view, issuer, t)
        if ambiguous:
            ambiguous_all.append({"issuer_id": issuer, "facts": ambiguous})
        if rows:
            out.append({"issuer_id": issuer, "facts": [{k: r[k] for k in ("concept", "period_end", "value", "unit", "revision_no", "published_at", "available_at", "source_id")} for r in rows]})
    return {"state": "AVAILABLE" if out else "AMBIGUOUS_FACTS" if ambiguous_all else "NO_FACTS_KNOWN_AT_AS_OF", "issuers": out, "ambiguous": ambiguous_all, "note": "Latest revision per period with available_at <= the cutoff; a later restatement is not visible."}


def _outcome(view, reg, members, session, horizon, archive_at):
    """REALIZED_AFTER_DECISION: split-adjusted price change from the decision close to the close ``horizon`` sessions later, from what the archive held at ``archive_at``.
    Only sessions that had CLOSED by ``archive_at`` count. A listing that stopped trading, or whose adjustment is refused, has no outcome value (with its state),
    never an invented zero or total loss."""
    best = asof.resolved_sessions(view, archive_at)
    traded = [best[d] for d in sorted(best) if best[d]["kind"] != "CLOSED" and parse_instant(best[d]["close_at_utc"]) <= archive_at]
    later = [s for s in traded if s["session_date"] > session.isoformat()]
    if len(later) < horizon:
        return {"label": "REALIZED_AFTER_DECISION", "state": "HORIZON_NOT_REACHED_IN_ARCHIVE", "horizon_sessions": horizon, "items": []}
    end_session = later[horizon - 1]
    unknown = asof.calendar_state(view, date.fromordinal(session.toordinal() + 1), date.fromisoformat(end_session["session_date"]), archive_at)
    if unknown["weekdays_without_record"]:
        return {"label": "REALIZED_AFTER_DECISION", "state": "CALENDAR_HAS_UNRECORDED_WEEKDAYS", "horizon_sessions": horizon, "items": []}     # counting sessions across an unknown day would shift the horizon
    window = [s for s in traded if s["session_date"] <= end_session["session_date"]][-(WINDOW + horizon):]
    items = []
    for m in members:
        series = asof.as_known_series(view, "PRICE_BARS", m["listing_id"], m["instrument_id"], archive_at, window, adjust=True,
                                      currency=reg.instruments[m["instrument_id"]].currency if m["instrument_id"] in reg.instruments else None, exchange=reg.listings[m["listing_id"]].exchange if m["listing_id"] in reg.listings else None)
        by = dict(zip(series["dates"], series["closes"]))
        start, end = by.get(session.isoformat()), by.get(end_session["session_date"])
        listing = reg.listings.get(m["listing_id"])
        if series["state"] == "ADJUSTMENT_REFUSED":
            state, value = "ADJUSTMENT_REFUSED", None
        elif start is None:
            state, value = "NO_DECISION_CLOSE", None
        elif end is None:
            ended = listing is not None and listing.valid_to is not None and listing.valid_to <= date.fromisoformat(end_session["session_date"])
            state, value = ("DELISTED_BEFORE_HORIZON" if ended else "NO_BAR_AT_HORIZON"), None
        else:
            state, value = "REALIZED", end / start - 1.0
        items.append({"listing_id": m["listing_id"], "state": state, "price_change": value, "actions_applied": series.get("actions_applied", [])})
    return {"label": "REALIZED_AFTER_DECISION", "state": "AVAILABLE", "horizon_sessions": horizon, "decision_session": session.isoformat(), "end_session": end_session["session_date"],
            "method": "SPLIT_ADJUSTED_CLOSE_TO_CLOSE_PRICE_CHANGE_NO_DIVIDENDS_NO_COSTS", "items": items,
            "note": "Measured after the decision with information that did not exist at the cutoff. The starting close is the latest revision of the decision bar the archive held at its own time (it can differ from the input close if that bar was repriced later). Not an input, not a forecast, not a strategy result."}
