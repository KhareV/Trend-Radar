"""P16 test worlds: the P15 synthetic archive plus a lab store, spec builders and independent golden oracles. Every price is invented."""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.research.lab.registry import LabStore
from tests import p15_world as W

UTC = timezone.utc
START, END = 255, 419


def lab_store(tmp_path: Path, clock: W.Clock) -> LabStore:
    tmp_path.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{tmp_path / 'lab.sqlite'}", poolclass=NullPool)
    store = LabStore(engine, clock)
    store.upgrade()
    return store


def base_spec(archive_as_of: datetime | None = None, **over) -> dict:
    """A paper-simulation specification over the P15 fixture world: momentum ordering, 2-4 names, 5-session rebalance and holding."""
    spec = {
        "title": "Momentum ordering on the synthetic fixture", "hypothesis": "Names with the highest 12-1 momentum keep outperforming over the next week.",
        "null_hypothesis": "Momentum ordering has no relation to the next week's return.", "research_family": "fixture_momentum", "mode": "PAPER_SIMULATION", "primary_metric": "TOTAL_RETURN",
        "target": "PORTFOLIO_NET_EQUITY", "hit_target": "POSITIVE_RETURN", "universe_id": "U_FIXTURE", "archive_as_of": (archive_as_of or W.Clock(datetime(2026, 1, 15, tzinfo=UTC))()).isoformat(),
        "benchmark_id": "BENCH:NIFTY_FIXTURE", "signal": {"op": "factor", "name": "momentum_12_1"}, "saved_method_id": None, "eligibility": {},
        "parameter_grid": {"top_n": [2, 3]},
        "execution": {"convention": "NEXT_OPEN_TO_NEXT_OPEN", "signal_cutoff_minutes_after_close": 60, "max_participation": 0.5, "delisting_recovery_fraction": 0.0, "initial_capital": 1_000_000.0, "risk_free_annual": 0.0},
        "cost_model": {"schedule_label": "PLACEHOLDER_NOT_A_FEE_SCHEDULE", "brokerage_bps": 3.0, "slippage_bps": 5.0},
        "rebalance": {"start_date": W.DAYS[START].isoformat(), "end_date": W.DAYS[END].isoformat(), "every_n_sessions": 5, "holding_horizon_sessions": 5},
        "split_plan": {"mode": "ROLLING", "train_sessions": 40, "validation_sessions": 20, "step_sessions": 20, "embargo_sessions": 2, "test_sessions": 30},
        "uncertainty": {"resamples": 200, "seed": 7}, "negative_control": {"draws": 8, "seed": 11},
    }
    spec.update(over)
    return spec


AS_OF = datetime(2026, 3, 1, tzinfo=UTC)
NOW = datetime(2026, 3, 5, tzinfo=UTC)


def lab_world(tmp_path: Path, **kw):
    """The P15 standard world plus a split (SPL, ex session 395) and a cash dividend (AAA, ex session 400), both announced before they take effect and archived BEFORE ``AS_OF``."""
    from app.data.corporate_actions import CorporateAction
    from app.research import archive_builders as B
    w = W.standard_world(tmp_path / "w", **kw)
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    ann = W.ist(W.DAYS[W.SPLIT_EX - 1], 18, 30)
    div = W.ist(W.DAYS[397], 18, 30)
    w.commit("CORPORATE_ACTIONS", B.action_records([CorporateAction("ins_spl", "SPLIT", ann, W.DAYS[W.SPLIT_EX], W.DAYS[W.SPLIT_EX], ann, ann, "2", "act-split", "synthetic_fixture"),
                                                    CorporateAction("ins_aaa", "DIVIDEND", div, W.DAYS[400], W.DAYS[400], div, div, "5.0", "act-div", "synthetic_fixture")]), "actions-v1")
    w.clock.now = NOW
    return w


def lab_spec(**over) -> dict:
    return base_spec(AS_OF, **over)


def saved_world(tmp_path: Path):
    """lab_world plus two real P03 generations (published after the close of sessions D and D+3) archived with trusted publication provenance."""
    from app.research import archive_builders as B
    w = lab_world(tmp_path)
    store, pins = W.publish_generation(tmp_path, w, [(W.D, W.after_close(W.D, 45)), (W.D + 3, W.after_close(W.D + 3, 45))])
    w.clock.now = datetime(2026, 2, 20, tzinfo=UTC)
    for pin in pins:
        w.commit("SAVED_OBSERVATIONS", B.generation_records(store, pin, method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE"), f"gen-{pin.scan_run_id[:8]}")
    w.clock.now = NOW
    return w


def run_all(S, w, lab, **over) -> str:
    """register -> lock -> search; returns the experiment id."""
    from app.research.lab.contracts import ExperimentSpec
    eid = S.register(lab, w.store, ExperimentSpec(**lab_spec(**over)))["experiment_id"]
    S.lock(lab, w.store, eid)
    S.search(lab, w.store, eid)
    return eid
