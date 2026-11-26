"""Synthetic point-in-time world for P15 tests. Every price, date and identifier is invented; nothing touches a provider.

Calendar: 420 weekday sessions from 2024-01-01 (index 0..419), NSE hours 09:15-15:30 IST. Prices are exact geometric series, ``close(k) = 100 * (1 + r) ** k``,
so factor values have closed forms that the tests compute independently of the production code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.data.corporate_actions import CorporateAction
from app.data.identity import IdentityRegistry, IdentityState, Instrument, Issuer, Listing, MarketStatus, SymbolAlias
from app.data.market_calendar import MarketSession
from app.data.market_contract import PriceBar, PriceBasis, QualityState
from app.data.membership import MembershipInterval
from app.research import archive_builders as B
from app.research.archive import ArchiveStore, DatasetSpec
from app.research.archive_contracts import iso_instant

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc
N = 420
D = 380                          # the main decision session index
SPLIT_EX = 395                   # SPL: raw prices halve from this session (a 2-for-1 split); the action itself is archived only by tests that want it
RATES = {"AAA": 0.0010, "BBB": 0.0015, "CCC": 0.0005, "DEL": 0.0020, "EARLY": 0.0012, "IPO": 0.0030, "LATE": 0.0007, "REUSE1": 0.0004, "REUSE2": 0.0006, "SPL": 0.0011, "REP": 0.0009,
         "BENCH": 0.0008}


def weekdays(count: int, start: date = date(2024, 1, 1)) -> list[date]:
    out, day = [], start
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


DAYS = weekdays(N)


def open_utc(day: date) -> datetime:
    return datetime.combine(day, time(9, 15), tzinfo=IST).astimezone(UTC)


def close_utc(day: date) -> datetime:
    return datetime.combine(day, time(15, 30), tzinfo=IST).astimezone(UTC)


def ist(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime.combine(day, time(hh, mm), tzinfo=IST).astimezone(UTC)


def after_close(k: int, minutes: int = 60) -> datetime:
    return close_utc(DAYS[k]) + timedelta(minutes=minutes)


class Clock:
    def __init__(self, now: datetime):
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def price(rate: float, k: int, base: float = 100.0) -> float:
    return round(base * (1 + rate) ** k, 9)


def bar(listing: str, k: int, close: float, *, revision: str = "r1", available_at: datetime | None = None, basis: PriceBasis = PriceBasis.RAW,
        quality: QualityState = QualityState.VALID, exchange: str = "NSE", provider: str = "SYNTHETIC", rights_id: str = "SYNTHETIC_ONLY", source_id: str = "synthetic_fixture") -> PriceBar:
    day = DAYS[k]
    when = available_at or (close_utc(day) + timedelta(minutes=30))
    return PriceBar(listing_id=listing, exchange=exchange, session_date=day, open=close, high=close, low=close, close=close, volume=1000.0, currency="INR", basis=basis,
                    adjustment_vintage="RAW" if basis == PriceBasis.RAW else "VENDOR:UNKNOWN", provider=provider, source_id=source_id, rights_id=rights_id,
                    observed_at=close_utc(day), source_published_at=when, retrieved_at=when, first_seen_at=when, available_at=when, ingestion_run="run-" + revision, revision_id=revision,
                    quality_state=quality, quality_reasons=() if quality == QualityState.VALID else ("TEST",))


def sessions(holidays: tuple[int, ...] = ()) -> list[MarketSession]:
    out = []
    for k, day in enumerate(DAYS):
        if k in holidays:
            out.append(MarketSession("NSE", day, None, None, "CLOSED", "fixture-cal-v1"))
        else:
            out.append(MarketSession("NSE", day, open_utc(day), close_utc(day), "REGULAR", "fixture-cal-v1"))
    return out


def lid(name: str) -> str:
    return f"lst_{name.lower()}"


@dataclass
class World:
    store: ArchiveStore
    clock: Clock
    root: Path
    reg: IdentityRegistry = field(default_factory=IdentityRegistry)
    ids: dict[str, str] = field(default_factory=dict)
    holidays: tuple[int, ...] = ()
    licensed: object | None = None            # a RightsRegistry: datasets are then committed as LICENSED under a TEST-ONLY stand-in vendor (never a real source)
    p03_store: object | None = None

    # ---- identity ---------------------------------------------------------------------------------------------------
    def build_master(self) -> IdentityRegistry:
        reg = IdentityRegistry()
        known = datetime(2023, 12, 1, tzinfo=UTC)
        spec = {"AAA": (0, None), "BBB": (0, None), "CCC": (0, None), "DEL": (0, D + 10), "EARLY": (0, 350), "IPO": (370, None), "LATE": (0, None), "REUSE1": (0, 200),
                "REUSE2": (200, None), "SPL": (0, None), "REP": (0, None)}
        for name, (start, end) in spec.items():
            iss, ins, lst = f"iss_{name.lower()}", f"ins_{name.lower()}", lid(name)
            reg.add_issuer(Issuer(iss, f"{name} Fixture Ltd", ("synthetic_fixture",), IdentityState.VERIFIED, DAYS[0], None, known))
            reg.add_instrument(Instrument(ins, iss, None, "EQUITY", "INR", DAYS[start], None if end is None else DAYS[end], IdentityState.VERIFIED, ("synthetic_fixture",), known))
            reg.add_listing(Listing(lst, ins, "NSE", "EQ", MarketStatus.ACTIVE if end is None else MarketStatus.DELISTED, DAYS[start], None if end is None else DAYS[end], ("synthetic_fixture",), known))
            code = "REUSE" if name.startswith("REUSE") else name
            reg.add_alias(SymbolAlias("nse", code, lst, DAYS[start], None if end is None else DAYS[end], known, "synthetic_fixture"))
            self.ids[name] = lst
        self.reg = reg
        return reg

    ENDS = {"DEL": D + 10, "EARLY": 350, "REUSE1": 200}
    STARTS = {"IPO": 370, "REUSE2": 200}              # a security that begins later is KNOWN only from shortly before it begins - not from 2023

    def announce(self, name: str) -> datetime:
        """An end (delisting, alias end) becomes KNOWN five sessions before it takes effect - never before."""
        return after_close(self.ENDS[name] - 5)

    def master_records(self) -> list[dict]:
        """The security master with honest revisions: an ended listing/instrument/alias is first recorded as open-ended (known 2023-12-01) and its end is added as a LATER revision."""
        known = datetime(2023, 12, 1, tzinfo=UTC)
        final = B.master_records(self.reg, default_known_at=known)
        out = []
        for rec in final:
            ident = rec.get("listing_id") or rec.get("instrument_id") or rec.get("issuer_id") or ""
            started = next((n for n in self.STARTS if ident.endswith("_" + n.lower())), None)
            if started:
                when = after_close(self.STARTS[started] - 5)
                out.append({**rec, "known_at": iso_instant(when), "record_key": rec["record_key"].rsplit("|", 1)[0] + "|" + iso_instant(when)})
                continue
            name = next((n for n in self.ENDS if rec.get("listing_id") == lid(n) or rec.get("instrument_id") == f"ins_{n.lower()}"), None)
            if name and rec.get("valid_to"):
                opening = {**rec, "valid_to": None, "known_at": iso_instant(known), "record_key": rec["record_key"].rsplit("|", 1)[0] + "|" + iso_instant(known)}
                if rec["record_type"] == "LISTING":
                    opening["market_status"] = "ACTIVE"
                out.append(opening)
                out.append({**rec, "known_at": iso_instant(self.announce(name)), "record_key": rec["record_key"].rsplit("|", 1)[0] + "|" + iso_instant(self.announce(name))})
            else:
                out.append(rec)
        return out

    def member_records(self, universe_id: str = "U_FIXTURE") -> list[dict]:
        """Membership assertions with honest revisions: an ended membership is first asserted open-ended and later CORRECTED (superseded) when the end is announced."""
        records = []
        known = datetime(2023, 12, 1, tzinfo=UTC)
        for m in self.intervals():
            name = next((n for n in self.ENDS if m.listing_id == lid(n)), None)
            started = next((n for n in self.STARTS if m.listing_id == lid(n)), None)
            if started:
                records += B.membership_records([MembershipInterval(m.revision_id, m.listing_id, m.issuer_id, m.instrument_id, None, m.valid_from, m.valid_to, after_close(self.STARTS[started] - 5), m.identity_state, m.source_row)], universe_id=universe_id)
            elif name and m.valid_to is not None:
                opening = MembershipInterval(m.revision_id, m.listing_id, m.issuer_id, m.instrument_id, None, m.valid_from, None, known, m.identity_state, m.source_row)
                closing = MembershipInterval("rev_end", m.listing_id, m.issuer_id, m.instrument_id, None, m.valid_from, m.valid_to, self.announce(name), m.identity_state, m.source_row)
                first = B.membership_records([opening], universe_id=universe_id)[0]
                second = B.membership_records([closing], universe_id=universe_id, supersedes={m.listing_id: first["record_key"]})[0]
                records += [first, second]
            else:
                records += B.membership_records([m], universe_id=universe_id)
        return records

    def intervals(self, extra_late_known: datetime | None = None) -> list[MembershipInterval]:
        out = []
        known = datetime(2023, 12, 1, tzinfo=UTC)
        spec = {"AAA": (0, None), "BBB": (0, None), "CCC": (0, None), "DEL": (0, D + 10), "EARLY": (0, 350), "IPO": (370, None), "REUSE1": (0, 200), "REUSE2": (200, None),
                "SPL": (0, None), "REP": (0, None)}
        for name, (start, end) in spec.items():
            lst = self.reg.listings[lid(name)]
            ins = self.reg.instruments[lst.instrument_id]
            out.append(MembershipInterval("rev_main", lst.listing_id, ins.issuer_id, ins.instrument_id, None, DAYS[start], None if end is None else DAYS[end], known, "VERIFIED", 1))
        lst = self.reg.listings[lid("LATE")]
        ins = self.reg.instruments[lst.instrument_id]
        # LATE: effective from session 300, but only LEARNED after the main cutoff - a retroactive addition
        out.append(MembershipInterval("rev_late", lst.listing_id, ins.issuer_id, ins.instrument_id, None, DAYS[300], None, extra_late_known or after_close(D + 5), "VERIFIED", 2))
        return out

    # ---- datasets ---------------------------------------------------------------------------------------------------
    def commit(self, kind: str, records: list[dict], vintage: str, **extra):
        if self.licensed is not None:
            records = [self._licensed_markers(r) for r in records]
            spec = DatasetSpec(kind=kind, provider="TESTVENDOR", source_id="test_licensed_stand_in", vintage=vintage, rights_mode="LICENSED", rights_dataset="fixture_hist",
                               universe_id=extra.pop("universe_id", None), coverage=extra.pop("coverage", None), **extra)
            return self.store.commit_dataset(spec, records, registry=self.licensed)
        spec = DatasetSpec(kind=kind, provider="SYNTHETIC", source_id="synthetic_fixture", vintage=vintage, universe_id=extra.pop("universe_id", None), coverage=extra.pop("coverage", None), **extra)
        return self.store.commit_dataset(spec, records)

    @staticmethod
    def _licensed_markers(rec: dict) -> dict:
        """A licensed stand-in vendor: the records carry its name, never a synthetic marker (the archive refuses those under a grant)."""
        out = dict(rec)
        if out.get("source_id") == "synthetic_fixture":
            out["source_id"] = "test_licensed_stand_in"
        if out.get("source_refs"):
            out["source_refs"] = ["test_licensed_stand_in" if s == "synthetic_fixture" else s for s in out["source_refs"]]
        return out

    def ordinal(self, k: int) -> int:
        return k - sum(1 for h in self.holidays if h < k)

    def px(self, name: str, k: int) -> float:
        value = price(RATES[name], self.ordinal(k))
        return round(value / 2, 9) if name == "SPL" and k >= SPLIT_EX else value

    def commit_calendar(self, basis: str = "SYNTHETIC_WEEKDAY_ONLY", holidays: tuple[int, ...] = ()):
        recs = B.session_records(sessions(holidays), calendar_basis=basis, available_at=datetime(2023, 12, 1, tzinfo=UTC))
        return self.commit("SESSIONS", recs, f"calendar-{basis}")

    def series_bars(self, name: str, *, upto: int | None = None, start: int = 0, skip: tuple[int, ...] = ()) -> list[PriceBar]:
        end = N if upto is None else upto
        kw = {"provider": "TESTVENDOR", "rights_id": "TEST_RIGHTS", "source_id": "test_licensed_stand_in"} if self.licensed is not None else {}
        return [bar(self.ids.get(name, lid(name)), k, self.px(name, k), **kw) for k in range(start, end) if k not in skip and k not in self.holidays]


def make_world(tmp_path: Path, *, now: datetime = datetime(2026, 1, 15, tzinfo=UTC), holidays: tuple[int, ...] = (), licensed=None) -> World:
    tmp_path.mkdir(parents=True, exist_ok=True)
    root = tmp_path / "archive"
    engine = create_engine(f"sqlite:///{tmp_path / 'archive.sqlite'}", poolclass=NullPool)
    clock = Clock(now)
    store = ArchiveStore(engine, root, clock)
    store.upgrade()
    return World(store, clock, root, holidays=holidays, licensed=licensed)


def standard_world(tmp_path: Path, *, calendar_basis: str = "SYNTHETIC_WEEKDAY_ONLY", holidays: tuple[int, ...] = (), licensed=None) -> World:
    """The main archive: calendar, identities, memberships, bars for every listing, a benchmark missing session 320. No corporate action and no reprice yet."""
    w = make_world(tmp_path, holidays=holidays, licensed=licensed)
    w.build_master()
    w.commit_calendar(calendar_basis, holidays)
    w.commit("SECURITY_MASTER", w.master_records(), "master-v1")
    w.commit("UNIVERSE_MEMBERSHIP", w.member_records(), "members-v1", universe_id="U_FIXTURE", coverage={"includes_inactive_listings": True})
    bars: list[PriceBar] = []
    for name in ("AAA", "BBB", "CCC", "LATE", "SPL", "REP"):
        bars += w.series_bars(name)
    bars += w.series_bars("DEL", upto=D + 10)
    bars += w.series_bars("EARLY", upto=350)
    bars += w.series_bars("IPO", start=370)
    bars += w.series_bars("REUSE1", upto=200)
    bars += w.series_bars("REUSE2", start=200)
    w.commit("PRICE_BARS", B.bar_records(bars), "bars-v1")
    kw = {"provider": "TESTVENDOR", "rights_id": "TEST_RIGHTS", "source_id": "test_licensed_stand_in"} if licensed is not None else {}
    bench = [bar("BENCH:NIFTY_FIXTURE", k, price(RATES["BENCH"], w.ordinal(k)), **kw) for k in range(N) if k != 320 and k not in holidays]
    w.commit("BENCHMARK_BARS", B.bar_records(bench), "bench-v1")
    return w


def t_main() -> datetime:
    return after_close(D, 60)


# ---- independent golden oracles (closed forms; they do not call production code) ------------------------------------------------------
def golden_rs(rate: float) -> float:
    g = 1 + rate
    return 0.4 * (g ** 63 - 1) + 0.2 * (g ** 126 - 1) + 0.2 * (g ** 189 - 1) + 0.2 * (g ** 252 - 1)


def golden_mom(rate: float) -> float:
    return (1 + rate) ** 231 - 1


def golden_excess(rate: float, bench: float) -> float:
    return ((1 + rate) ** 63 - 1) - ((1 + bench) ** 63 - 1)


def publish_generation(tmp_path, w, picks):
    """Publish real disposable P03 generations with an explicit synthetic clock at the publication boundary; never rewrite historical evidence."""
    from app.scans.generations import GenerationStore
    engine = create_engine(f"sqlite:///{tmp_path / 'gen.sqlite'}")
    publication_clock = Clock(picks[0][1])
    store = GenerationStore(engine, tmp_path / "gen_private", clock=publication_clock)
    w.p03_store = store
    w.store.publication_store = store
    store.upgrade()
    ids = tuple(lid(n) for n in ("AAA", "BBB", "CCC", "DEL", "SPL", "REP"))
    pins, pointer = [], 0
    for k, published in picks:
        publication_clock.now = published
        run = store.create_run(idempotency_key=f"gen-{k}", owner_id="fixture-owner", universe_revision_id="rev_main", session_date=DAYS[k], expected_listings=ids, provider_vintages={})
        store.transition(run, "fixture-owner", "INGESTING")
        store.transition(run, "fixture-owner", "CALCULATING")
        for listing in ids:
            store.record_member(run, "fixture-owner", listing, "VALID", "FIXTURE")
        store.transition(run, "fixture-owner", "STAGING")
        for i, listing in enumerate(ids):
            store.stage_payload(run, "fixture-owner", listing, {"listing_id": listing, "ticker": listing[4:].upper(), "sector": "A" if i % 2 else "B", "composite_score": 10 * (i + 1) + k % 7, "last_price": 100.0 + i,
                                                                "rs_rank": i + 1, "trend_template_pass": bool(i % 2), "vcp_detected": None, "rights_mode": "SYNTHETIC_ONLY"})
        store.stage_artifact(run, "fixture-owner", "snapshot.json", b"{}")
        store.validate(run, "fixture-owner")
        pin = store.publish(run, "fixture-owner", expected_pointer_version=pointer)
        pointer = pin.pointer_version
        pins.append(pin)
    return store, pins


def rich_world(tmp_path: Path) -> World:
    """The standard world plus everything the UI shows: a split announced after the main cutoff, a later vendor reprice, a restated quarterly report and two saved generations."""
    from app.research import archive_builders as B2
    w = standard_world(tmp_path / "w")
    store, pins = publish_generation(tmp_path, w, [(D, after_close(D, 45)), (D + 3, after_close(D + 3, 45))])
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    announced = ist(DAYS[SPLIT_EX - 1], 18, 30)
    w.commit("CORPORATE_ACTIONS", B2.action_records([CorporateAction("ins_spl", "SPLIT", announced, DAYS[SPLIT_EX], DAYS[SPLIT_EX], announced, announced, "2", "act-1", "synthetic_fixture")]), "actions-v1")
    w.commit("PRICE_BARS", B2.bar_records([bar(lid("REP"), D - 1, round(price(RATES["REP"], D - 1) * 1.05, 9), revision="r2", available_at=after_close(D + 5))]), "bars-reprice")
    w.commit("FINANCIAL_VINTAGES", [B2.financial_record(issuer_id="iss_aaa", concept="Revenue", period_end="2024-12-31", value=v, unit="INR_CR", revision_no=n, published_at=after_close(k), available_at=after_close(k), source_id="synthetic_fixture")
                                    for n, v, k in ((1, 100.0, 300), (2, 93.0, D + 8))], "fin-v1")
    for pin in pins:
        w.commit("SAVED_OBSERVATIONS", B2.generation_records(store, pin, method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE"), f"gen-{pin.scan_run_id[:8]}")
    return w
