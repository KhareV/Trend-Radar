"""P16 point-in-time data access. A thin layer over the P15 ``replay`` / ``asof`` internals; it adds no archive, identity or rights logic of its own.

* ``snapshot(t)``  - what a researcher could compute at cutoff t: the universe, factor values and ranks (``pit_core_v1``, recomputed from as-known RAW bars) or a
                     SAVED generation whose trusted P03 publication time is <= t. Inputs satisfy available_at <= t by construction (P15).
* ``realized_env`` - bars, corporate actions and delistings as the archive held them at ITS OWN time: outcomes, never inputs. ``ceiling`` makes a locked window unreachable.
Rights are read at load and re-decided just before anything is released; a revocation in between scrubs the run.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.data.identity import IdentityConflict, MarketStatus
from app.data.rights import RightsRegistry
from app.research import asof, replay
from app.research.archive import ArchiveStore
from app.research.archive_contracts import ArchiveError, FACTOR_SET, digest_json, iso_instant, parse_instant
from app.research.cohorts import FACTORS, WINDOW
from app.research.lab.contracts import LabError
from app.research.lab.execution import ActionRow, BarRow, Env, SessionInfo

SAVED_NUMERIC = ("composite_score", "rs_rank")
MAX_SAVED_AGE_SESSIONS = 10      # a published generation is not reused for a decision made longer after it than this
D = Decimal


def _bar(b) -> BarRow:
    return BarRow(open=D(str(b.open)), high=D(str(b.high)), low=D(str(b.low)), close=D(str(b.close)), volume=None if b.volume is None else D(str(b.volume)))


@dataclass
class Snapshot:
    t: datetime
    state: str                                     # OK | BLOCKED
    decision_session: str | None = None
    members: list[dict] = field(default_factory=list)
    leaves: dict[str, dict[str, float | None]] = field(default_factory=dict)       # listing_id -> {"factor:rs_raw": v, "rank_pct:rs_raw": p, "saved:composite_score": v}
    factor_states: dict[str, dict[str, str]] = field(default_factory=dict)
    gaps: list[dict] = field(default_factory=list)
    validity: str | None = None
    saved: dict | None = None
    survivorship: dict | None = None
    benchmark_state: str | None = None


class LabData:
    def __init__(self, store: ArchiveStore, *, archive_as_of: datetime, universe_id: str, benchmark_id: str, signal_source: str, saved_method_id: str | None, registry: RightsRegistry | None = None, archive_kinds=None):
        self.store = store
        self.fetch = (lambda: registry) if registry is not None else replay.registry_provider
        now = store.clock()
        if archive_as_of > now:
            raise LabError("ARCHIVE_AS_OF_IN_THE_FUTURE", 422)
        self.archive_at = archive_as_of.astimezone(now.tzinfo)
        self.universe_id, self.benchmark_id, self.source, self.saved_method_id = universe_id, benchmark_id, signal_source, saved_method_id
        try:
            self.view = replay.load_view(store, archive_as_of=self.archive_at, universe_id=universe_id, registry=self.fetch(), kinds=archive_kinds)
        except ArchiveError as exc:
            raise LabError(exc.code, exc.status, exc.detail) from exc
        self._snaps: dict[tuple, Snapshot] = {}
        self._series: dict[tuple, Any] = {}
        self.ceiling: str | None = None                          # last session date the realized world may reveal (the locked window is beyond it during a search)
        try:
            self.reg_archive = asof.build_registry(self.view, self.archive_at)
        except (IdentityConflict, ValueError, TypeError, AttributeError, KeyError):
            self.reg_archive = None

    # ---------------------------------------------------------------- provenance
    def fingerprint(self) -> dict:
        refs = sorted((r for rows in self.view.refs.values() for r in rows), key=lambda r: (r["kind"], r["dataset_id"]))
        datasets = [{"dataset_id": r["dataset_id"], "kind": r["kind"], "manifest_hash": r["manifest_hash"], "content_hash": r["content_hash"], "rights_mode": r["rights_mode"], "provider": r["provider"],
                     "vintage": r["vintage"]} for r in refs]
        return {"datasets": datasets, "digest": digest_json([(d["dataset_id"], d["manifest_hash"], d["content_hash"]) for d in datasets]), "synthetic_only": self.view.synthetic_only,
                "calendar_basis": self.view.calendar_basis, "unavailable": dict(self.view.unavailable), "withheld": list(self.view.withheld), "withdrawn": list(self.view.withdrawn),
                "inactive_coverage_declared": bool(self.view.refs.get("UNIVERSE_MEMBERSHIP")) and all(json.loads(r.get("coverage_json") or "{}").get("includes_inactive_listings") is True for r in self.view.refs["UNIVERSE_MEMBERSHIP"]),
                "cohort_version": digest_json([(d["dataset_id"], d["manifest_hash"]) for d in datasets if d["kind"] in ("UNIVERSE_MEMBERSHIP", "SECURITY_MASTER")])}

    def rights_revoked(self) -> bool:
        return replay._revoked_since(self.store, self.view, self.fetch(), self.archive_at)

    def labels(self) -> list[str]:
        out = ["SYNTHETIC_EXAMPLE"] if self.view.synthetic_only or self.view.calendar_basis != "REAL_EXCHANGE_CALENDAR" else []
        if not self.fingerprint()["inactive_coverage_declared"]:
            out.append("SURVIVORSHIP_COVERAGE_NOT_DECLARED")
        return out

    # ---------------------------------------------------------------- calendar
    def schedule(self, start: date, end: date) -> list[SessionInfo]:
        best = asof.resolved_sessions(self.view, self.archive_at)
        unknown = asof.calendar_state(self.view, start, end, self.archive_at)
        if unknown["weekdays_without_record"]:
            raise LabError("CALENDAR_HAS_UNRECORDED_WEEKDAYS", 422, unknown["weekdays_without_record"][0])
        out = []
        for d in sorted(best):
            rec = best[d]
            if rec["kind"] == "CLOSED" or not start.isoformat() <= d <= end.isoformat():
                continue
            close = parse_instant(rec["close_at_utc"])
            if close > self.archive_at:
                continue
            out.append(SessionInfo(d, parse_instant(rec["open_at_utc"]), close))
        if not out:
            raise LabError("NO_SESSIONS_IN_RANGE", 422)
        return out

    def _records(self, sessions: list[SessionInfo]) -> list[dict]:
        best = asof.resolved_sessions(self.view, self.archive_at)
        return [best[x.date] for x in sessions]

    # ---------------------------------------------------------------- inputs (as known at t)
    def snapshot(self, t: datetime) -> Snapshot:
        key = (iso_instant(t),)
        snap = self._snaps.get(key)
        if snap is None:
            snap = self._snaps[key] = self._build_snapshot(t)
        return snap

    def _build_snapshot(self, t: datetime) -> Snapshot:
        view = self.view
        used = replay.REQUIRED_KINDS + ("CORPORATE_ACTIONS", "BENCHMARK_BARS") + (("SAVED_OBSERVATIONS",) if self.source == "SAVED_GENERATION" else ())
        base = replay._universe_payload(view, self.universe_id, t, self.archive_at)
        extra = replay._gaps(view, used)
        if base["universe"] is None or base["universe"]["state"] != "AVAILABLE" or base["validity"] in ("UNREPRODUCIBLE", "RIGHTS_BLOCKED", "ARCHIVE_CORRUPT") or extra:
            return Snapshot(t, "BLOCKED", base.get("decision_session"), gaps=extra or base["gaps"] or [{"kind": "SESSIONS", "reason": "NO_SESSION_AT_AS_OF"}], validity=base["validity"])
        gaps = list(base["gaps"])
        sessions, session = replay._decision(view, t)
        reg = asof.build_registry(view, t)
        members = base["universe"]["listings"]
        snap = Snapshot(t, "OK", session.isoformat(), members=members, gaps=gaps, validity=base["validity"], survivorship=base["survivorship"])
        if self.source == "PIT_FACTORS":
            result: dict[str, Any] = {"benchmark": None, "records": [], "cohorts": {}}
            replay._recompute(view, result, reg, members, sessions, t, self.benchmark_id, {})
            snap.benchmark_state = result["benchmark"]["state"] if result["benchmark"] else None
            for rec in result["records"]:
                leaves, states = {}, {}
                for f in FACTORS:
                    fv = rec["factors"][f]
                    leaves[f"factor:{f}"] = fv["value"] if fv["state"] == "VALID" else None
                    states[f] = fv["state"]
                    rk = rec["ranks"].get(f)
                    leaves[f"rank_pct:{f}"] = rk["percentile"] if rk else None
                snap.leaves[rec["listing_id"]] = leaves
                snap.factor_states[rec["listing_id"]] = states
        else:
            result = {"saved": None, "records": []}
            replay._saved(view, result, self.saved_method_id or "legacy_v1", t, session, members, None)
            saved = result["saved"] or {}
            snap.saved = {k: saved.get(k) for k in ("state", "scan_run_id", "manifest_sha256", "published_at", "session_date", "price_basis", "item_count")}
            if saved.get("state") == "AVAILABLE":
                ages = [x for x in asof.trading_sessions(view, t) if saved["session_date"] < x["session_date"] <= session.isoformat()]
                if len(ages) > MAX_SAVED_AGE_SESSIONS:
                    saved = {**saved, "state": "SAVED_GENERATION_STALE"}
                    snap.saved = {**snap.saved, "state": "SAVED_GENERATION_STALE"}
            if saved.get("state") != "AVAILABLE":
                return Snapshot(t, "BLOCKED", session.isoformat(), gaps=[*gaps, {"kind": "SAVED_OBSERVATIONS", "reason": saved.get("state", "NO_SAVED_GENERATION_AT_AS_OF")}], validity="UNREPRODUCIBLE", saved=snap.saved)
            snap.gaps.append({"kind": "SAVED_OBSERVATIONS", "reason": "SAVED_NON_PIT_BASIS"})
            if snap.validity == "VALID_PIT_REPLAY":
                snap.validity = "PARTIAL"  # same conservative downgrade as the authoritative P15 replay
            by = {i["listing_id"]: i for i in saved["items"]}
            for m in members:
                item = by.get(m["listing_id"])
                snap.leaves[m["listing_id"]] = {f"saved:{f}": (float(item[f]) if item is not None and isinstance(item.get(f), (int, float)) and not isinstance(item.get(f), bool) else None) for f in SAVED_NUMERIC}
        return snap

    def closes_before(self, listing: dict, t: datetime, n: int) -> list[float] | None:
        """The last ``n`` split-adjusted closes known at t (price-momentum baseline); None when the history is not complete."""
        sessions = [x for x in asof.trading_sessions(self.view, t)][-n:]
        if len(sessions) < n or listing["listing_id"] not in self.reg_archive.listings:
            return None
        series = asof.as_known_series(self.view, "PRICE_BARS", listing["listing_id"], listing["instrument_id"], t, sessions, adjust=True)
        return series["closes"] if series["state"] == "AVAILABLE" and not series["missing_sessions"] and len(series["closes"]) == n else None

    def avg_traded_value(self, listing: dict, t: datetime, lookback: int) -> float | None:
        sessions = asof.trading_sessions(self.view, t)[-lookback:]
        if len(sessions) < lookback:
            return None
        series = asof.as_known_series(self.view, "PRICE_BARS", listing["listing_id"], listing["instrument_id"], t, sessions, adjust=False)
        bars = series.get("bars") or []
        if series["state"] != "AVAILABLE" or series["missing_sessions"] or len(bars) != lookback or any(b.volume is None for b in bars):
            return None
        return sum(b.close * b.volume for b in bars) / lookback

    # ---------------------------------------------------------------- realized world (outcomes)
    def _guard(self, sessions: list[SessionInfo]) -> None:
        if self.ceiling is not None and sessions and sessions[-1].date > self.ceiling:
            raise LabError("OOS_ACCESS_VIOLATION", 500, f"{sessions[-1].date} is beyond the locked ceiling {self.ceiling}")

    def realized_bars(self, listing: dict, sessions: list[SessionInfo], *, adjust: bool) -> dict[str, BarRow]:
        self._guard(sessions)
        key = (listing["listing_id"], sessions[0].date, sessions[-1].date, adjust)
        if key not in self._series:
            inst = self.reg_archive.instruments.get(listing["instrument_id"]) if self.reg_archive else None
            lst = self.reg_archive.listings.get(listing["listing_id"]) if self.reg_archive else None
            series = asof.as_known_series(self.view, "PRICE_BARS", listing["listing_id"], listing["instrument_id"], self.archive_at, self._records(sessions), adjust=adjust,
                                          currency=inst.currency if inst else None, exchange=lst.exchange if lst else None)
            if series["state"] in ("ADJUSTMENT_REFUSED", "INVALID_STORED_BAR", "NO_INSTRUMENT_MAPPING"):
                self._series[key] = {"state": series["state"], "reason": series["reasons"].get("*", series["state"]), "bars": {}}
            else:
                self._series[key] = {"state": series["state"], "reason": None, "bars": {b.session_date.isoformat(): _bar(b) for b in series.get("bars", [])}, "reasons": series["reasons"]}
        return self._series[key]["bars"]

    def realized_state(self, listing_id: str, sessions: list[SessionInfo], adjust: bool) -> dict:
        for (l, a, b, adj), v in self._series.items():
            if l == listing_id and a == sessions[0].date and b == sessions[-1].date and adj == adjust:
                return v
        return {"state": "NOT_LOADED"}

    def actions(self, instrument_id: str, sessions: list[SessionInfo]) -> list[ActionRow]:
        every = self.view.grouped("CORPORATE_ACTIONS", "instrument_id").get(instrument_id, ())
        for r in every:
            if r["available_at"] is None and (sessions[0].date <= r["effective_date"] <= sessions[-1].date or sessions[0].date <= r["ex_date"] <= sessions[-1].date):
                raise LabError("ACTION_AVAILABILITY_UNKNOWN", 422, r["revision_id"])        # an event of unknown availability cannot be dropped: silence would book a phantom loss
        rows = [r for r in every if r["available_at"] is not None and parse_instant(r["available_at"]) <= self.archive_at]
        corrected = {r.get("correction_of") for r in rows if r.get("correction_of")}
        out = []
        for r in rows:
            if r["revision_id"] in corrected or not (sessions[0].date <= r["effective_date"] <= sessions[-1].date or sessions[0].date <= r["ex_date"] <= sessions[-1].date):
                continue
            if r["action_type"] in ("SPLIT", "BONUS") and r["ex_date"] != r["effective_date"]:
                raise LabError("UNSUPPORTED_ACTION_TERMS", 422, r["revision_id"])
            if r["action_type"] in ("SPLIT", "BONUS", "DIVIDEND"):
                out.append(ActionRow(r["action_type"], r["ex_date"], r["effective_date"], D(str(r["terms"])), r["revision_id"]))
            elif r["action_type"] in ("RIGHTS", "MERGER"):
                out.append(ActionRow(r["action_type"], r["ex_date"], r["effective_date"], D(0), r["revision_id"]))
        return out

    def delist_date(self, listing_id: str) -> str | None:
        lst = self.reg_archive.listings.get(listing_id) if self.reg_archive else None
        if lst is None or lst.valid_to is None:
            return None
        if lst.market_status != MarketStatus.DELISTED:
            raise LabError("LISTING_ENDED_WITHOUT_DELISTING_STATUS", 422, listing_id)          # a rename or migration is not a write-off; succession is not modelled
        return lst.valid_to.isoformat()

    def realized_env(self, members: list[dict], sessions: list[SessionInfo]) -> Env:
        self._guard(sessions)
        bars: dict[str, dict[str, BarRow]] = {}
        actions: dict[str, list[ActionRow]] = {}
        delist: dict[str, str] = {}
        for m in members:
            lid = m["listing_id"]
            got = self.realized_bars(m, sessions, adjust=False)
            if self._series[(lid, sessions[0].date, sessions[-1].date, False)]["state"] in ("ADJUSTMENT_REFUSED", "INVALID_STORED_BAR"):
                raise LabError("REALIZED_BARS_UNUSABLE", 422, lid)
            bars[lid] = got
            acts = self.actions(m["instrument_id"], sessions)
            if acts:
                actions[lid] = acts
            gone = self.delist_date(lid)
            if gone is not None:
                delist[lid] = gone
        bench = asof.as_known_series(self.view, "BENCHMARK_BARS", self.benchmark_id, None, self.archive_at, self._records(sessions), adjust=False)
        return Env(sessions=sessions, bars=bars, actions=actions, delist_on=delist, benchmark={b.session_date.isoformat(): _bar(b) for b in bench.get("bars", [])})


def regime(data: "LabData", t: datetime) -> str:
    """Benchmark trend regime known at t: UP when the last as-known close is above the mean of the last 100 closes, DOWN otherwise, UNKNOWN when the history is incomplete."""
    sessions = asof.trading_sessions(data.view, t)[-100:]
    if len(sessions) < 100:
        return "UNKNOWN"
    series = asof.as_known_series(data.view, "BENCHMARK_BARS", data.benchmark_id, None, t, sessions, adjust=False)
    if series["state"] != "AVAILABLE" or series["missing_sessions"] or len(series["closes"]) != 100:
        return "UNKNOWN"
    return "UP" if series["closes"][-1] > sum(series["closes"]) / 100 else "DOWN"
