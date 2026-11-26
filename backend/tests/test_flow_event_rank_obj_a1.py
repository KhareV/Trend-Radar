"""tools/personal/flow_event_a1.py and rank_obj_a1.py: event timing and the rank-objective helpers (synthetic data only)."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]


def _mod(name, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("TRENDRADAR_HOME", raising=False)
    for p in ("tools/personal", "backend"):
        if str(ROOT / p) not in sys.path:
            sys.path.insert(0, str(ROOT / p))
    for m in ("trhome", name):
        sys.modules.pop(m, None)
    return importlib.import_module(name)


DATES = ("2024-08-21", "2024-08-22", "2024-08-23", "2024-08-26", "2024-08-27", "2024-09-26", "2024-09-27", "2024-09-30", "2024-10-01")


def test_event_known_after_release_day_and_pending_until_the_index_trade(tmp_path, monkeypatch):
    F = _mod("flow_event_a1", tmp_path, monkeypatch)
    ev = pd.DataFrame([("ind_prs23082024.pdf", "2024-08-23", "2024-09-30", 217, "TRENT", 1)], columns=["pr", "ann", "eff", "index_id", "symbol", "sign"])
    sc = F.pending_scores(ev, list(DATES), DATES, {"TRENT": [7]})
    pend = sc.set_index("origin").score.to_dict()
    assert "2024-08-23" not in pend                                     # release after hours: not known at that day's close
    assert pend["2024-08-26"] == 4.0                                    # Nifty 50 tier weight
    assert "2024-09-26" in pend and "2024-09-27" not in pend            # funds trade at the 27 Sep close (last session before 30 Sep)
    assert sc[sc["first"]].origin.tolist() == ["2024-08-26"]


def test_later_release_supersedes_and_an_upgrade_nets_tiers(tmp_path, monkeypatch):
    F = _mod("flow_event_a1", tmp_path, monkeypatch)
    ev = pd.DataFrame([("ind_prs21082024.pdf", "2024-08-21", "2024-09-30", 217, "X", 1), ("ind_prs21082024.pdf", "2024-08-21", "2024-09-30", 218, "X", -1)],
                      columns=["pr", "ann", "eff", "index_id", "symbol", "sign"])
    sc = F.pending_scores(ev, ["2024-08-26"], DATES, {"X": [1]})
    assert sc.score.tolist() == [2.0]                                   # Next 50 -> Nifty 50: +4 - 2
    assert F.ann_date("ind_prs02072020_1.pdf").isoformat() == "2020-07-02" and F.ann_date("x.pdf") is None


def test_rank_target_and_weighted_ridge(tmp_path, monkeypatch):
    Rk = _mod("rank_obj_a1", tmp_path, monkeypatch)
    y = np.array([3.0, 1.0, 2.0, np.nan, 10.0, 20.0])
    iv = np.array([0, 0, 0, 0, 1, 1])
    r = Rk.centred_rank_by_origin(y, iv)
    assert np.allclose(r[[0, 1, 2]], [1 / 3, -1 / 3, 0.0]) and np.isnan(r[3]) and np.allclose(r[[4, 5]], [-0.25, 0.25])
    rng = np.random.default_rng(0)
    Z = rng.standard_normal((400, 3))
    yy = Z @ np.array([1.0, -2.0, 0.5]) + 0.01 * rng.standard_normal(400)
    b, _, _ = Rk.wridge(Z, yy, np.ones(400), 1e-6)
    assert np.allclose(b, [1.0, -2.0, 0.5], atol=0.01)
    b2, _, _ = Rk.wridge(Z, yy, np.ones(400) * 7.0, 1e-6)              # weights are scale-free
    assert np.allclose(b, b2)
