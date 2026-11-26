"""P18 point-in-time panel: what a researcher could compute at each decision cutoff, and the later-realised forward labels - kept strictly apart.

A thin layer over the P16 ``LabData`` (which itself sits on the P15 replay/asof internals). It adds no archive, identity, rights or calendar logic of its own.

* ``DateInput``  - the cross-section known at the cutoff: eligible listings, raw factor values, sector as KNOWN then, the saved ``legacy_v1`` comparator, liquidity, optional event flags.
* ``labels(d)``  - split-adjusted forward PRICE returns over the label window ONLY (a corporate action after the exit date cannot touch an earlier label); the locked-window ceiling makes a
                   label beyond the research pool unreachable (LABEL_BEYOND_CEILING), exactly like P16.
* ``vol(d, n)``  - trailing realised benchmark volatility from closes known at the cutoff (never a future close).
Nothing here fills a missing factor: a factor that is not VALID is None.
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from app.research import asof
from app.research.archive_contracts import iso_instant, parse_instant
from app.research.candidates.contracts import CandidateError, CandidateSpec, coerce_spec
from app.research.lab import walkforward as wf
from app.research.lab.contracts import LabError
from app.research.lab.pit import LabData

BASE_KINDS = ("UNIVERSE_MEMBERSHIP", "SECURITY_MASTER", "PRICE_BARS", "BENCHMARK_BARS", "CORPORATE_ACTIONS", "SESSIONS")
D = Decimal
MAX_REBALANCES = 400


def kinds_for(spec: CandidateSpec) -> tuple[str, ...]:
    out = list(BASE_KINDS)
    if spec.baseline.legacy == "LEGACY_V1_SAVED":
        out.append("SAVED_OBSERVATIONS")
    if spec.cohort.sector_policy == "SECTOR_RELATIVE":
        out.append("PIT_SECTOR_MEMBERSHIP")
    if "EVENT_CONDITIONED" in spec.optional_capabilities:
        out.append("EVENT_EVIDENCE")
    return tuple(out)


class CandidateData(LabData):
    def __init__(self, archive, spec: CandidateSpec, rights=None):
        self.spec = spec
        super().__init__(archive, archive_as_of=spec.archive_as_of, universe_id=spec.universe_id, benchmark_id=spec.benchmark_id, signal_source="PIT_FACTORS", saved_method_id=None, registry=rights,
                         archive_kinds=kinds_for(spec))
        self.sessions = self.schedule(spec.rebalance.start_date, spec.rebalance.end_date)
        self.rights = rights


def load_data(archive, spec, rights=None) -> CandidateData:
    return CandidateData(archive, coerce_spec(spec), rights)


@dataclass
class DateInput:
    index: int
    session: str
    cutoff: str
    state: str
    listings: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)
    sectors: dict = field(default_factory=dict)
    legacy: dict = field(default_factory=dict)
    legacy_meta: dict | None = None
    liquidity: dict = field(default_factory=dict)
    events: dict | None = None
    gaps: list = field(default_factory=list)
    validity: str | None = None
    suppressed: dict = field(default_factory=dict)


class Panel:
    def __init__(self, data: CandidateData, spec: CandidateSpec):
        self.data, self.spec = data, spec
        self.sessions = data.sessions
        self._dates: dict[int, DateInput] = {}
        self._labels: dict[int, tuple[dict, dict]] = {}
        self._legacy_data: LabData | None = None
        self._opens = [x.open_utc for x in self.sessions]

    # ------------------------------------------------------------------ calendar / grid
    def purge(self) -> int:
        return wf.purge_length(self.spec.target.horizon_sessions, self.spec.rebalance.every_n_sessions)

    def decisions(self, seg: tuple[int, int]) -> list[int]:
        grid = wf.decision_grid(len(self.sessions), self.spec.rebalance.every_n_sessions)
        if len(grid) > MAX_REBALANCES:
            raise CandidateError("TOO_MANY_REBALANCES", 422)
        out = wf.admissible(grid, tuple(seg), self.purge())
        if len(out) < wf.MIN_REBALANCES:
            raise LabError("TOO_FEW_REBALANCES_IN_SEGMENT", 422, f"{len(out)} admissible rebalances in sessions {seg[0]}..{seg[1]}")
        return out

    def cutoff(self, d: int):
        t = self.sessions[d].close_utc + timedelta(minutes=self.spec.target.signal_cutoff_minutes_after_close)
        if d + 1 < len(self.sessions) and not t < self.sessions[d + 1].open_utc:
            raise LabError("SIGNAL_CUTOFF_AFTER_NEXT_OPEN", 422, self.sessions[d].date)
        return t

    # ------------------------------------------------------------------ inputs known at the cutoff
    def date(self, d: int) -> DateInput:
        if d in self._dates:
            return self._dates[d]
        t = self.cutoff(d)
        snap = self.data.snapshot(t)
        s = self.sessions[d]
        if snap.state == "BLOCKED" or snap.decision_session != s.date:
            out = DateInput(d, s.date, iso_instant(t), "BLOCKED", gaps=list(snap.gaps), validity=snap.validity)
            self._dates[d] = out
            return out
        reg = asof.build_registry(self.data.view, t)
        c = self.spec.cohort
        listings, suppressed = [], {}
        for m in snap.members:
            lid = m["listing_id"]
            lst = reg.listings.get(lid) if reg else None
            ins = reg.instruments.get(m.get("instrument_id")) if reg else None
            if lst is None or ins is None or lst.exchange != c.listing_exchange or ins.currency != c.currency:
                suppressed[lid] = "EXCHANGE_OR_CURRENCY_NOT_ELIGIBLE"
                continue
            if c.min_avg_traded_value is not None:
                v = self.data.avg_traded_value(m, t, c.liquidity_lookback_sessions)
                if v is None or v < c.min_avg_traded_value:
                    suppressed[lid] = "BELOW_LIQUIDITY_FLOOR"
                    continue
            listings.append(lid)
        members = {m["listing_id"]: m for m in snap.members}
        listings.sort()
        raw = {lid: {f[len("factor:"):]: v for f, v in snap.leaves.get(lid, {}).items() if f.startswith("factor:")} for lid in listings}
        sectors = self._sectors(members, listings, s.date, t) if c.sector_policy == "SECTOR_RELATIVE" else {lid: None for lid in listings}
        legacy, meta = self._legacy(t, listings)
        liq = {lid: self.data.avg_traded_value(members[lid], t, c.liquidity_lookback_sessions) for lid in listings}
        events = None
        if "EVENT_CONDITIONED" in self.spec.optional_capabilities:
            from app.research.candidates import events as EV
            issuers = {lid: members[lid].get("issuer_id") for lid in listings}
            events = {lb: EV.event_flags(self.data.view, issuers, t, self.sessions, d, lb) for lb in sorted({x.event_lookback_sessions for x in self.spec.candidates if x.event_lookback_sessions})}
        out = DateInput(d, s.date, iso_instant(t), "OK", listings, raw, sectors, legacy, meta, liq, events, list(snap.gaps), snap.validity, suppressed)
        self._dates[d] = out
        return out

    def _sectors(self, members: dict, listings: list[str], session: str, t) -> dict:
        """Sector as KNOWN at the cutoff: issuer match, known_at <= t, valid interval contains the session; the latest known version wins. A classification learned later is ignored."""
        best: dict[str, tuple] = {}
        for r in self.data.view.get("PIT_SECTOR_MEMBERSHIP"):
            if parse_instant(r["known_at"]) > t or not (r["valid_from"] <= session and (r["valid_to"] is None or session < r["valid_to"])):
                continue
            key = (r["known_at"], r["record_key"])
            if r["issuer_id"] not in best or key > best[r["issuer_id"]][0]:
                best[r["issuer_id"]] = (key, r["sector_id"])
        return {lid: best.get(members[lid].get("issuer_id"), (None, None))[1] for lid in listings}

    def _legacy(self, t, listings: list[str]) -> tuple[dict, dict | None]:
        spec = self.spec
        if spec.baseline.legacy != "LEGACY_V1_SAVED":
            return {}, None
        if self._legacy_data is None:
            self._legacy_data = LabData(self.data.store, archive_as_of=spec.archive_as_of, universe_id=spec.universe_id, benchmark_id=spec.benchmark_id, signal_source="SAVED_GENERATION",
                                        saved_method_id=spec.baseline.saved_method_id, registry=self.data.rights, archive_kinds=kinds_for(spec))
        snap = self._legacy_data.snapshot(t)
        if snap.state != "OK" or not snap.saved or snap.saved.get("state") != "AVAILABLE":
            return {}, {"state": (snap.saved or {}).get("state", "NO_SAVED_GENERATION_AT_AS_OF"), "method_id": spec.baseline.saved_method_id}
        legacy = {lid: snap.leaves.get(lid, {}).get("saved:composite_score") for lid in listings}
        return legacy, {**snap.saved, "method_id": spec.baseline.saved_method_id, "basis": "SAVED_GENERATION_NON_PIT_BASIS"}

    def saved_generations(self) -> list[dict]:
        out = {}
        for r in self.data.view.get("SAVED_OBSERVATIONS"):
            if r.get("record_type") != "GENERATION" or r.get("method_id") != self.spec.baseline.saved_method_id:
                continue
            key = r["scan_run_id"]
            out.setdefault(key, {"scan_run_id": key, "manifest_sha256": r.get("manifest_sha256"), "session_date": r["session_date"], "published_at": r.get("published_at"), "method_id": r["method_id"]})
        return sorted(out.values(), key=lambda g: (g["session_date"], g["scan_run_id"]))

    # ------------------------------------------------------------------ regimes
    def vol(self, d: int, lookback: int) -> float | None:
        t = self.cutoff(d)
        sess = asof.trading_sessions(self.data.view, t)[-(lookback + 1):]
        if len(sess) < lookback + 1:
            return None
        series = asof.as_known_series(self.data.view, "BENCHMARK_BARS", self.data.benchmark_id, None, t, sess, adjust=False)
        if series["state"] != "AVAILABLE" or series["missing_sessions"] or len(series["closes"]) != lookback + 1:
            return None
        cl = series["closes"]
        rets = [cl[i] / cl[i - 1] - 1 for i in range(1, len(cl))]
        mu = math.fsum(rets) / len(rets)
        return math.sqrt(math.fsum((r - mu) ** 2 for r in rets) / (len(rets) - 1))

    @staticmethod
    def regime_label(vol: float | None, threshold: float) -> str | None:
        return None if vol is None else ("HIGH" if vol > threshold else "LOW")

    # ------------------------------------------------------------------ labels (outcomes, never inputs)
    def _window(self, d: int):
        t = self.cutoff(d)
        i = bisect.bisect_right(self._opens, t)
        H = self.spec.target.horizon_sessions
        if i + H >= len(self.sessions):
            return None
        return self.sessions[i: i + H + 1]

    def labels(self, d: int) -> dict[str, float]:
        return self._compute(d)[0]

    def label_gaps(self, d: int) -> dict[str, str]:
        return self._compute(d)[1]

    def _compute(self, d: int):
        if d in self._labels:
            return self._labels[d]
        di = self.date(d)
        if di.state != "OK":
            self._labels[d] = ({}, {"*": "SNAPSHOT_BLOCKED"})
            return self._labels[d]
        window = self._window(d)
        if window is None:
            self._labels[d] = ({}, {"*": "NO_FEASIBLE_ENTRY_OR_EXIT_SESSION"})
            return self._labels[d]
        if self.data.ceiling is not None and window[-1].date > self.data.ceiling:
            raise CandidateError("LABEL_BEYOND_CEILING", 500, f"{window[-1].date} is beyond the locked ceiling {self.data.ceiling}")
        entry, exit_ = window[0], window[-1]
        pick = (lambda b: b.open) if self.spec.target.entry == "NEXT_OPEN" else (lambda b: b.close)
        members = {m["listing_id"]: m for m in self.data.snapshot(self.cutoff(d)).members}
        out, gaps = {}, {}
        for lid in di.listings:
            m = members[lid]
            bars = self.data.realized_bars(m, window, adjust=True)
            st = self.data.realized_state(lid, window, True)
            if st.get("state") in ("ADJUSTMENT_REFUSED", "INVALID_STORED_BAR", "NO_INSTRUMENT_MAPPING"):
                gaps[lid] = st["state"]
                continue
            gone = self.data.delist_date(lid)
            if gone is not None and gone <= entry.date:
                gaps[lid] = "DELISTED_AT_ENTRY"
                continue
            eb, xb = bars.get(entry.date), bars.get(exit_.date)
            if eb is None:
                gaps[lid] = "NO_ENTRY_BAR"
                continue
            if gone is not None and gone <= exit_.date:
                out[lid] = -1.0                                  # P16 convention: delisting recovery assumption 0 (explicit, not imputed from contradictory later bars)
                gaps[lid] = "DELISTED_RECOVERY_ASSUMPTION_ZERO"
                continue
            if xb is None:
                gaps[lid] = "NO_EXIT_BAR"
                continue
            out[lid] = float(pick(xb) / pick(eb) - 1)
        self._labels[d] = (out, gaps)
        return self._labels[d]

    def bench_return(self, d: int) -> float | None:
        window = self._window(d)
        if window is None:
            return None
        if self.data.ceiling is not None and window[-1].date > self.data.ceiling:
            raise CandidateError("LABEL_BEYOND_CEILING", 500)
        series = asof.as_known_series(self.data.view, "BENCHMARK_BARS", self.data.benchmark_id, None, self.data.archive_at, self.data._records(window), adjust=False)
        bars = {b.session_date.isoformat(): b for b in series.get("bars", [])}
        e, x = bars.get(window[0].date), bars.get(window[-1].date)
        if e is None or x is None:
            return None
        pick = (lambda b: D(str(b.open))) if self.spec.target.entry == "NEXT_OPEN" else (lambda b: D(str(b.close)))
        return float(pick(x) / pick(e) - 1)

    def corporate_action_effect(self, d: int) -> dict:
        """Share of labels at ``d`` that differ between the RAW and the split-adjusted forward return by more than 1e-9 (a corporate action inside the label window)."""
        di = self.date(d)
        window = self._window(d)
        if di.state != "OK" or window is None:
            return {"state": "UNAVAILABLE", "labels": 0}
        pick = (lambda b: b.open) if self.spec.target.entry == "NEXT_OPEN" else (lambda b: b.close)
        members = {m["listing_id"]: m for m in self.data.snapshot(self.cutoff(d)).members}
        adj, n, changed, worst = self.labels(d), 0, 0, 0.0
        for lid, v in adj.items():
            raw = self.data.realized_bars(members[lid], window, adjust=False)
            e, x = raw.get(window[0].date), raw.get(window[-1].date)
            if e is None or x is None:
                continue
            n += 1
            diff = abs(float(pick(x) / pick(e) - 1) - v)
            if diff > 1e-9:
                changed += 1
                worst = max(worst, diff)
        return {"state": "AVAILABLE" if n else "UNAVAILABLE", "labels": n, "changed": changed, "share": (changed / n) if n else None, "max_abs_difference": worst}
