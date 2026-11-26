"""historical replay of as-filed earnings: the stock view shows the aggregate on every stock and the dated example only on its own stock; damaged, hostile or missing files mean no replay section, never a crash or an invented value. Plus the
mechanics of tools/personal/replay_earnings.py that carry the evidence rules: matured labels only, penalty selection on a later block, a shuffle that keeps availability but destroys stock-specific content."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app.forecast import service

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
import replay_earnings as RE                                                      # noqa: E402


def _files(tmp_path, monkeypatch, summary=None, example=None):
    s = {"schema": "TR_REPLAY_SUMMARY_V1", "label": "HISTORICAL REPLAY", "decision": {"verdict": "INCONCLUSIVE"}, "universes": {"ALL": {"matched_origins": 407}}} if summary is None else summary
    e = {"schema": "TR_REPLAY_EXAMPLE_V1", "ticker": "AAA.NS", "origin_session": "2026-01-05", "predictions": [{"model": "R_BASE", "predicted_log_return": 0.0179}]} if example is None else example
    fs, fe = tmp_path / "s.json", tmp_path / "e.json"
    fs.write_text(json.dumps(s))
    fe.write_text(json.dumps(e))
    monkeypatch.setenv("TR_REPLAY_SUMMARY", str(fs))
    monkeypatch.setenv("TR_REPLAY_EXAMPLE", str(fe))
    return fs, fe


def test_the_aggregate_is_shown_for_every_stock_and_the_example_only_on_its_own(tmp_path, monkeypatch):
    _files(tmp_path, monkeypatch)
    own, other = service._replay_view("AAA.NS"), service._replay_view("BBB.NS")
    assert own["aggregate"]["universes"]["ALL"]["matched_origins"] == 407 and own["example"]["predictions"][0]["predicted_log_return"] == 0.0179
    assert other["aggregate"] == own["aggregate"] and other["example"] is None and other["example_ticker"] == "AAA.NS"


def test_missing_wrong_schema_nan_and_oversized_files_mean_no_replay_section(tmp_path, monkeypatch):
    monkeypatch.delenv("TR_REPLAY_SUMMARY", raising=False)
    monkeypatch.delenv("TR_REPLAY_EXAMPLE", raising=False)
    assert service._replay_view("AAA.NS") is None
    fs, fe = _files(tmp_path, monkeypatch, summary={"schema": "SOMETHING_ELSE"})
    assert service._replay_view("AAA.NS") is None
    fs.write_text('{"schema": "TR_REPLAY_SUMMARY_V1", "x": NaN}')
    assert service._replay_view("AAA.NS") is None
    fs.write_text(json.dumps({"schema": "TR_REPLAY_SUMMARY_V1", "pad": "x" * 500_000}))
    assert service._replay_view("AAA.NS") is None


def test_hostile_content_is_rebuilt_from_primitives_with_bounds(tmp_path, monkeypatch):
    deep: dict = {}
    cur = deep
    for _ in range(12):
        cur["n"] = {}
        cur = cur["n"]
    _files(tmp_path, monkeypatch, example={"schema": "TR_REPLAY_EXAMPLE_V1", "ticker": "AAA.NS", "origin_session": "d", "big": "y" * 5000, "many": list(range(500)), "deep": deep, "obj": {"__class__": "x"}})
    ex = service._replay_view("AAA.NS")["example"]
    assert len(ex["big"]) == 900 and len(ex["many"]) == 40 and ex["obj"] == {"__class__": "x"}
    d, depth = ex["deep"], 0
    while isinstance(d, dict) and "n" in d:
        d, depth = d["n"], depth + 1
    assert depth <= 7                                                                # the tree is cut, never followed to the bottom


class FakeStudy:
    """a study over three origins whose features carry the label of THEIR OWN origin in column 0 (so a leak of a later label would change the fit)."""
    def __init__(self, n_origins, ylog_by_origin):
        self.y = ylog_by_origin
        rng = np.random.default_rng(3)
        self.X = {j: rng.uniform(-0.5, 0.5, (30, 4)) for j in range(n_origins)}

    def origin(self, j):
        return np.arange(30), self.X[j], None, None


def test_training_admits_only_labels_whose_exit_was_known_and_penalty_is_chosen_on_a_later_block():
    H = RE.H
    origins = list(range(0, 400, 5))
    D = 460
    rng = np.random.default_rng(1)
    clean = rng.normal(0.0, 0.1, (30, D))
    st = FakeStudy(D, None)
    s = 300
    poisoned = clean.copy()
    poisoned[:, s - H - 1:] = 9.0                                                    # every label of origins j with j + H + 2 > s is replaced by absurd values
    a = RE.Trainer(st, clean, origins).fit(s)
    b = RE.Trainer(st, poisoned, origins).fit(s)
    assert a is not None and np.array_equal(a["model"][0], b["model"][0]) and a["alpha"] == b["alpha"] and a["last_train_origin"] + H + 2 <= s
    assert RE.Trainer(st, clean, origins).fit(50) is None                            # too few matured origins: no model, never a default fit


def test_the_shuffle_control_keeps_who_has_content_but_breaks_which_stock_it_belongs_to(monkeypatch):
    N, D = 40, 5
    cov = np.zeros((N, D), bool)
    cov[:25, 2] = True
    ef = RE.EA.FEATURES
    X = {k: np.zeros((N, D)) for k in (*RE.PF.FEATURES, *RE.PS.NEW_FEATURES, *RE.DV.NEW_FEATURES, *ef)}
    for j, k in enumerate(ef):
        X[k][:, 2] = np.arange(N) + 100 * j
    st = RE.SShuf.__new__(RE.SShuf)
    st.cov, st._done, st.cache = cov, None, {}
    monkeypatch.setattr(RE.UStudy, "origin", lambda self, i: (np.arange(N), np.stack([X[k][:, i] for k in RE.SShuf.COLS], axis=1), None, None))
    idx, Xr, _, _ = st.origin(2)
    j0 = len(RE.SBase.COLS)
    got, orig = Xr[:, j0], np.arange(N, dtype=float)
    assert sorted(got[:25]) == sorted(orig[:25]) and not np.array_equal(got[:25], orig[:25])    # the covered stocks' values are permuted among themselves
    assert np.array_equal(got[25:], orig[25:])                                         # uncovered stocks are untouched


def test_percentile_helper_matches_the_displayed_rank_convention():
    assert RE.pct_of(1, 101) == 100.0 and RE.pct_of(101, 101) == 0.0 and RE.pct_of(51, 101) == 50.0


def test_price_data_note_is_shown_only_for_an_affected_security_and_is_rebuilt_defensively(tmp_path, monkeypatch):
    d = {"schema": "TR_PRICE_DATA_VERSIONS_V1", "versions": {"UNCORRECTED_PROVIDER_SERIES": "x"}, "how_to_read": "TRENT's inputs contain a false session", "affected_securities": {"TRENT.NS": {"break_session": "2026-01-01", "ratio": 1.5, "what": "adjusted one session early"}},
         "records": [{"affected_securities": {"TRENT.NS": {"in_record": True}}}, {"affected_securities": {"TRENT.NS": {"in_record": False}}}], "interpretation_aid": {"2026-11-20": {"TRENT.NS": {"frozen_v1_composite_uncorrected": 52.82, "frozen_v1_composite_with_sidecar": 70.66}}}}
    (tmp_path / "price-data-versions.json").write_text(json.dumps(d))
    monkeypatch.setenv("TR_SHADOW_JOURNAL", str(tmp_path))
    n = service._price_data_note("TRENT.NS")
    assert n["records_in_journal"] == 1 and n["frozen_v1_by_origin"]["2026-11-20"] == {"recorded_basis_uncorrected": 52.82, "with_corrected_series": 70.66} and n["break_session"] == "2026-01-01"
    assert service._price_data_note("INFY.NS") is None
    (tmp_path / "price-data-versions.json").write_text('{"schema": "TR_PRICE_DATA_VERSIONS_V1", "x": NaN}')
    assert service._price_data_note("TRENT.NS") is None
    (tmp_path / "price-data-versions.json").write_text(json.dumps({"schema": "OTHER"}))
    assert service._price_data_note("TRENT.NS") is None
