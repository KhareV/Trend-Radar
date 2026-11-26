"""P18 test world: a LARGER deterministic synthetic point-in-time archive (default 48 listings x 420 sessions, 4 sectors) for ranking-candidate tests. Every price is invented."""
from __future__ import annotations

import random
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app.data.corporate_actions import CorporateAction
from app.data.identity import IdentityRegistry, IdentityState, Instrument, Issuer, Listing, MarketStatus, SymbolAlias
from app.data.market_calendar import MarketSession
from app.data.membership import MembershipInterval
from app.research import archive_builders as B
from app.research.archive_contracts import iso_instant
from tests import p15_world as W
from tests import p16_world as L

UTC = timezone.utc
UNIVERSE, BENCH = "U_P18", "BENCH:P18"
KNOWN = datetime(2021, 11, 1, tzinfo=UTC)


def _merge(base: dict, over: dict) -> dict:
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def candidate_world(tmp_path, *, listings=48, sectors=4, sessions=1000, seed=7, signal=0.0, sector_known_late=(), saved_every=0, saved_from=0, with_sector_membership=True,
                    missing_factor_sector=None, late_sector_listing=None, reversal=0.0):
    days = W.weekdays(sessions, start=__import__("datetime").date(2022, 1, 3))      # 1000 sessions end in late 2025: archived publications must not lie in the wall-clock future
    close = lambda k: W.close_utc(days[k])
    after = lambda k, m=60: close(k) + timedelta(minutes=m)
    now = close(sessions - 1) + timedelta(days=3)
    w = W.make_world(Path(tmp_path), now=now - timedelta(days=2))          # datasets are archived before ``archive_as_of`` (= now - 1 day)
    names = [f"L{i:02d}" for i in range(listings)]
    sector_of = {n: f"SEC{i % sectors}" for i, n in enumerate(names)}
    lst = {n: f"lst_{n.lower()}" for n in names}
    reg = IdentityRegistry()
    for n in names:
        reg.add_issuer(Issuer(f"iss_{n.lower()}", f"{n} Fixture Ltd", ("synthetic_fixture",), IdentityState.VERIFIED, days[0], None, KNOWN))
        reg.add_instrument(Instrument(f"ins_{n.lower()}", f"iss_{n.lower()}", None, "EQUITY", "INR", days[0], None, IdentityState.VERIFIED, ("synthetic_fixture",), KNOWN))
        reg.add_listing(Listing(lst[n], f"ins_{n.lower()}", "NSE", "EQ", MarketStatus.ACTIVE, days[0], None, ("synthetic_fixture",), KNOWN))
        reg.add_alias(SymbolAlias("nse", n, lst[n], days[0], None, KNOWN, "synthetic_fixture"))
        w.ids[n] = lst[n]
    w.reg = reg
    w.commit("SESSIONS", B.session_records([MarketSession("NSE", d, W.open_utc(d), W.close_utc(d), "REGULAR", "fixture-cal-v1") for d in days], calendar_basis="SYNTHETIC_WEEKDAY_ONLY", available_at=KNOWN), "calendar-p18")
    w.commit("SECURITY_MASTER", B.master_records(reg, default_known_at=KNOWN), "master-p18")
    ivs = [MembershipInterval("rev_main", lst[n], f"iss_{n.lower()}", f"ins_{n.lower()}", None, days[0], None, KNOWN, "VERIFIED", 1) for n in names]
    w.commit("UNIVERSE_MEMBERSHIP", B.membership_records(ivs, universe_id=UNIVERSE), "members-p18", universe_id=UNIVERSE, coverage={"includes_inactive_listings": True})

    # ---- prices: market + sector + idiosyncratic noise, plus an optional persistent latent drift --------------------------------------
    rng, qrng = random.Random(seed), random.Random(seed + 1000003)
    quality = [qrng.gauss(0, 1) for _ in names]
    secs = sorted(set(sector_of.values()))
    px = [100.0] * listings
    index = 100.0
    closes: list[list[float]] = []
    for k in range(sessions):
        mkt = rng.gauss(0.0004, 0.008)
        sec = {s: rng.gauss(0, 0.004) for s in secs}
        rets = [mkt + sec[sector_of[n]] + rng.gauss(0, 0.012) + signal * 0.0005 * quality[i] - reversal * 0.002 * ((px[i] / closes[k - 63][i] - 1) / 0.1 if k >= 63 else 0.0) for i, n in enumerate(names)]
        px = [round(p * (1 + r), 9) for p, r in zip(px, rets)]
        index = round(index * (1 + sum(rets) / listings), 9)
        closes.append(px + [index])
    first_bar = {n: (300 if missing_factor_sector is not None and sector_of[n] == missing_factor_sector else 0) for n in names}
    from app.data.market_contract import PriceBar, PriceBasis, QualityState

    def mk(listing: str, k: int, c: float) -> PriceBar:
        when = close(k) + timedelta(minutes=30)
        return PriceBar(listing_id=listing, exchange="NSE", session_date=days[k], open=c, high=c, low=c, close=c, volume=1000.0, currency="INR", basis=PriceBasis.RAW, adjustment_vintage="RAW", provider="SYNTHETIC",
                        source_id="synthetic_fixture", rights_id="SYNTHETIC_ONLY", observed_at=close(k), source_published_at=when, retrieved_at=when, first_seen_at=when, available_at=when,
                        ingestion_run="run-r1", revision_id="r1", quality_state=QualityState.VALID, quality_reasons=())
    bars = [mk(lst[n], k, closes[k][i]) for i, n in enumerate(names) for k in range(first_bar[n], sessions)]
    w.commit("PRICE_BARS", B.bar_records(bars), "bars-p18", coverage={"p18_observation_domain": {"process": "CONTROLLED_SYNTHETIC_STABLE_DIRECTION", "generator_hash": __import__("hashlib").sha256(Path(__file__).read_bytes()).hexdigest()}})
    w.commit("BENCHMARK_BARS", B.bar_records([mk(BENCH, k, closes[k][listings]) for k in range(sessions)]), "bench-p18")
    # The archive refuses an empty dataset: one negligible, pre-announced cash dividend (0.01 INR) keeps the kind present without a visible effect.
    ann = W.ist(days[sessions - 20], 18, 30)
    w.commit("CORPORATE_ACTIONS", B.action_records([CorporateAction("ins_" + names[1].lower(), "DIVIDEND", ann, days[sessions - 10], days[sessions - 10], ann, ann, "0.01", "act-div", "synthetic_fixture")]), "actions-p18")

    # ---- point-in-time sector membership (one record per issuer; a late one is a retroactive classification) --------------------------
    late = dict(sector_known_late)
    if late_sector_listing is not None:
        late[late_sector_listing[0]] = late_sector_listing[1]
    if with_sector_membership:
        recs = [{"record_key": f"sector|{n}", "issuer_id": f"iss_{n.lower()}", "sector_id": sector_of[n], "benchmark_id": BENCH, "valid_from": days[0].isoformat(), "valid_to": None,
                 "known_at": iso_instant(after(late[n]) if n in late else KNOWN), "source_id": "synthetic_fixture"} for n in names]
        w.commit("PIT_SECTOR_MEMBERSHIP", recs, "sectors-p18")

    # ---- saved generations: real P03 generations, plausible but not candidate-identical legacy ordering -------------------------------
    w.saved_sessions = []
    if saved_every > 0:
        from app.scans.generations import GenerationStore
        from sqlalchemy import create_engine
        nrng = random.Random(seed + 7)
        picks = [(k, after(k, 45)) for k in range(saved_from, sessions, saved_every)]
        if picks:
            engine = create_engine(f"sqlite:///{Path(tmp_path) / 'gen.sqlite'}")
            clock = W.Clock(picks[0][1])
            store = GenerationStore(engine, Path(tmp_path) / "gen_private", clock=clock)
            w.p03_store = store
            w.store.publication_store = store
            store.upgrade()
            ids = tuple(lst[n] for n in names)
            pointer, pins = 0, []
            for k, published in picks:
                clock.now = published
                run = store.create_run(idempotency_key=f"gen-{k}", owner_id="fixture-owner", universe_revision_id="rev_main", session_date=days[k], expected_listings=ids, provider_vintages={})
                for state in ("INGESTING", "CALCULATING"):
                    store.transition(run, "fixture-owner", state)
                for listing in ids:
                    store.record_member(run, "fixture-owner", listing, "VALID", "FIXTURE")
                store.transition(run, "fixture-owner", "STAGING")
                back = closes[k - 63] if k >= 63 else closes[0]
                trail = [closes[k][i] / back[i] - 1 for i in range(listings)]
                order = sorted(range(listings), key=lambda i: trail[i])
                rank = {i: r for r, i in enumerate(order)}
                for i, n in enumerate(names):
                    score = round(100.0 * rank[i] / max(listings - 1, 1) + nrng.gauss(0, 3), 6)
                    store.stage_payload(run, "fixture-owner", lst[n], {"listing_id": lst[n], "ticker": n, "sector": sector_of[n], "composite_score": score, "last_price": closes[k][i], "rs_rank": listings - rank[i],
                                                                       "trend_template_pass": bool(rank[i] >= listings // 2), "vcp_detected": None, "rights_mode": "SYNTHETIC_ONLY"})
                store.stage_artifact(run, "fixture-owner", "snapshot.json", b"{}")
                store.validate(run, "fixture-owner")
                pin = store.publish(run, "fixture-owner", expected_pointer_version=pointer)
                pointer = pin.pointer_version
                pins.append((k, pin))
            for k, pin in pins:
                w.commit("SAVED_OBSERVATIONS", B.generation_records(store, pin, method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE"), f"gen-{pin.scan_run_id[:8]}")
                w.saved_sessions.append(days[k])
    w.clock.now = now

    w.archive = w.store
    w.lab = L.lab_store(Path(tmp_path) / "lab", w.clock)
    w.names, w.sector_of = names, sector_of
    w.universe_id, w.benchmark_id = UNIVERSE, BENCH
    w.session_days = days
    w.archive_as_of = now - timedelta(days=1)
    w.quality = dict(zip(names, quality))
    w.closes = closes                      # per session: one close per listing (in `names` order) then the equal-weight benchmark index; for independent oracles

    def spec_dict(**over) -> dict:
        start, end = min(260, max(sessions - 160, 0)), max(sessions - 6, 1)
        spec = {
            "title": "Synthetic sector-relative ranking candidates", "hypothesis": "A robust sector-relative composite of price factors ranks next-week returns better than a deterministic baseline.",
            "null_hypothesis": "The ranking has no relation to next-week sector-relative returns.", "research_family": "p18_synthetic_ranking", "archive_as_of": w.archive_as_of.isoformat(), "universe_id": UNIVERSE, "benchmark_id": BENCH,
            "target": {"horizon_sessions": 5, "entry": "NEXT_OPEN", "signal_cutoff_minutes_after_close": 60}, "cohort": {"sector_policy": "SECTOR_RELATIVE", "min_cohort_size": 6},
            "rebalance": {"start_date": days[start].isoformat(), "end_date": days[end].isoformat(), "every_n_sessions": 5},
            "features": {"names": ["rs_raw", "momentum_12_1", "high_proximity", "excess_return_63"], "clip_c": 3.0, "missing_policy": "DROP_ROW"},
            "candidates": [{"candidate_id": "sector_z", "method": "SECTOR_REL_ROBUST_Z"}, {"candidate_id": "ridge", "method": "RIDGE_RANK", "ridge_alphas": [0.1, 1.0]}], "search_budget": 12,
            "baseline": {"deterministic": "EQUAL_WEIGHT_SECTOR_REL_RANK", "legacy": "NONE" if saved_every == 0 else "LEGACY_V1_SAVED"},
            "adoption": {"min_test_dates": 20, "min_median_cohort": 6, "min_ic_margin": 0.0, "require_legacy_comparison": saved_every > 0, "observation_domain": "CONTROLLED_SYNTHETIC_STABLE_DIRECTION"},
            "split_plan": {"mode": "EXPANDING", "train_sessions": 60, "validation_sessions": 40, "step_sessions": 40, "embargo_sessions": 2, "test_sessions": 300},
            "negative_control": {"draws": 40, "seed": 11},
        }
        return _merge(deepcopy(spec), deepcopy(over))
    w.spec_dict = spec_dict
    return w
