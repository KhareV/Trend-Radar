"""context-study and earnings-candidate readers: allow-listed, typed, bounded; hostile files read as absent."""
from __future__ import annotations

import json

import pytest

from app.forecast import service


def _env(tmp_path, monkeypatch, env, payload):
    f = tmp_path / (env + ".json")
    f.write_text(payload if isinstance(payload, str) else json.dumps(payload))
    monkeypatch.setenv(env, str(f))


def test_context_studies_are_rebuilt_from_the_allow_list(tmp_path, monkeypatch):
    rows = [{"id": f"s{k}", "title": "Earnings candidate", "target": "20-session cross-sectional rank", "verdict": "NOT_SUPPORTED", "evidence_grade": "EXPLORATORY_HISTORICAL", "prereg_sha256": "ab" * 32,
             "headline": [{"label": "mean IC difference", "value": "+0.002", "tickers": ["X"]}] * 12, "note": "n" * 5000, "expected_return": 0.4} for k in range(14)]
    _env(tmp_path, monkeypatch, "TR_CONTEXT_STUDIES", {"schema": "TR_CONTEXT_STUDIES_V1", "generated_utc": "2026-11-20T10:00:00Z", "rows": 0, "studies": rows, "separation_note": "s", "buy": True})
    out = service._context_studies()
    assert out and len(out["rows"]) == 10 and set(out) == {"schema", "generated_utc", "rows", "separation_note"}
    r = out["rows"][0]
    assert set(r) == {"id", "title", "target", "verdict", "evidence_grade", "prereg_sha256", "headline", "note"} and len(r["headline"]) == 8 and set(r["headline"][0]) == {"label", "value"} and len(r["note"]) == 600


@pytest.mark.parametrize("text", ['{"schema":"TR_CONTEXT_STUDIES_V1","studies":NaN}', "[" * 100000, "oops", '{"schema":"other"}'])
def test_context_studies_reject_hostile_files(tmp_path, monkeypatch, text):
    _env(tmp_path, monkeypatch, "TR_CONTEXT_STUDIES", text)
    assert service._context_studies() is None


def test_missing_env_means_no_section(monkeypatch):
    monkeypatch.delenv("TR_CONTEXT_STUDIES", raising=False)
    monkeypatch.delenv("TR_SHADOW_JOURNAL", raising=False)
    assert service._context_studies() is None and service._earnings_candidate() is None


def test_earnings_candidate_summary_has_counts_only(tmp_path, monkeypatch):
    from app.forecast.hindcast import Ledger
    j = tmp_path / "shadow"
    j.mkdir()
    L = Ledger(j / "predictions.ndjson")
    for m in ("EARN_RIDGE", "EARN_ENSEMBLE"):
        L.append({"kind": "PREDICTION", "evidence_grade": "PROSPECTIVE_SHADOW", "candidate_version": "EARN_F38E_v1", "model": m, "horizon": 20, "origin_session": "2026-11-19", "parser_version": "e1", "earnings_matched_share_of_eligible": 0.61,
                  "tickers": ["A.NS"], "scores": [0.1]})
    L.append({"kind": "PREDICTION", "evidence_grade": "PROSPECTIVE_SHADOW", "model": "RIDGE", "horizon": 20, "origin_session": "2026-11-19", "tickers": ["A.NS"], "scores": [0.1]})
    monkeypatch.setenv("TR_SHADOW_JOURNAL", str(j))
    out = service._earnings_candidate()
    assert out and out["status"] == "EXPERIMENTAL" and out["predictions"] == 2 and out["latest_matched_share"] == 0.61 and out["matured_ensemble_origins"] == 0
    assert "tickers" not in json.dumps(out) and "scores" not in json.dumps(out)
