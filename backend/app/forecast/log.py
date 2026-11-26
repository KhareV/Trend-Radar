"""Immutable forward-prediction log. Disabled by default.

A prediction is appended once and can never be changed or deleted (database triggers refuse UPDATE and DELETE; each record carries the hash of its predecessor, so the chain is verifiable). The
realised outcome is a SEPARATE append-only record written once, only after the horizon has matured. Every record states its evidence class: REAL records come from real inputs; SYNTHETIC_TEST records
exist only to test this mechanism and are never counted as forward evidence. A model whose status is NO_VALID_FORECAST cannot append a prediction at all."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

REQUIRED = ("listing_id", "ticker", "prediction_time_utc", "market_cutoff_session", "horizon", "scan_run_id", "manifest_sha256", "model_id", "model_version", "feature_hash",
            "predicted_kind", "predicted_value", "uncertainty_status", "decision_price", "decision_price_basis", "earliest_executable_session", "data_quality", "evidence_class")
EVIDENCE = ("REAL", "SYNTHETIC_TEST")
HORIZONS = ("H5", "H20", "H60")
SCHEMA = """
CREATE TABLE IF NOT EXISTS predictions (id INTEGER PRIMARY KEY AUTOINCREMENT, record_json TEXT NOT NULL, record_sha256 TEXT NOT NULL, prev_chain TEXT NOT NULL, chain TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS outcomes (prediction_id INTEGER PRIMARY KEY REFERENCES predictions(id), outcome_json TEXT NOT NULL, outcome_sha256 TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS predictions_no_update BEFORE UPDATE ON predictions BEGIN SELECT RAISE(ABORT, 'predictions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS predictions_no_delete BEFORE DELETE ON predictions BEGIN SELECT RAISE(ABORT, 'predictions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS outcomes_no_update BEFORE UPDATE ON outcomes BEGIN SELECT RAISE(ABORT, 'outcomes are immutable'); END;
CREATE TRIGGER IF NOT EXISTS outcomes_no_delete BEFORE DELETE ON outcomes BEGIN SELECT RAISE(ABORT, 'outcomes are immutable'); END;
"""


class LogError(ValueError):
    pass


def _canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


class PredictionLog:
    def __init__(self, path: Path, *, enabled: bool = False):
        self.path, self.enabled = Path(path), enabled
        self.db = sqlite3.connect(str(self.path))
        self.db.executescript(SCHEMA)

    def append(self, record: dict, model_state: str = "ESTIMATED") -> int:
        if not self.enabled:
            raise LogError("the prediction log is disabled; recording real forward predictions needs the owner's explicit approval")
        if model_state == "NO_VALID_FORECAST":
            raise LogError("a model without a valid forecast cannot record a prediction")
        missing = [k for k in REQUIRED if k not in record or record[k] is None]
        if missing:
            raise LogError(f"missing fields: {missing}")
        if record["evidence_class"] not in EVIDENCE or record["horizon"] not in HORIZONS:
            raise LogError("unknown evidence class or horizon")
        if record["uncertainty_status"] not in ("NOT_ESTIMATED", "ESTIMATED_VALIDATED"):
            raise LogError("uncertainty must be NOT_ESTIMATED or ESTIMATED_VALIDATED (never an unvalidated number)")
        if date.fromisoformat(record["earliest_executable_session"]) <= date.fromisoformat(record["market_cutoff_session"]):
            raise LogError("the earliest executable session must be AFTER the decision cutoff session")
        canonical = _canonical(record)
        digest = hashlib.sha256(canonical.encode()).hexdigest()
        prev = self.db.execute("SELECT chain FROM predictions ORDER BY id DESC LIMIT 1").fetchone()
        prev_chain = prev[0] if prev else "0" * 64
        chain = hashlib.sha256((prev_chain + digest).encode()).hexdigest()
        with self.db:
            cur = self.db.execute("INSERT INTO predictions (record_json, record_sha256, prev_chain, chain) VALUES (?,?,?,?)", (canonical, digest, prev_chain, chain))
        return int(cur.lastrowid)

    def record_outcome(self, prediction_id: int, *, realised_return: float, realised_relative_return: float, last_session: str, matured_through_session: str) -> None:
        row = self.db.execute("SELECT record_json FROM predictions WHERE id=?", (prediction_id,)).fetchone()
        if row is None:
            raise LogError("unknown prediction")
        rec = json.loads(row[0])
        if matured_through_session < last_session:
            raise LogError("the horizon has not matured: an outcome cannot be recorded early")
        outcome = {"prediction_id": prediction_id, "realised_return": realised_return, "realised_relative_return": realised_relative_return, "last_session": last_session,
                   "evidence_class": rec["evidence_class"], "recorded_utc": datetime.now(timezone.utc).isoformat()}
        canonical = _canonical(outcome)
        try:
            with self.db:
                self.db.execute("INSERT INTO outcomes (prediction_id, outcome_json, outcome_sha256) VALUES (?,?,?)", (prediction_id, canonical, hashlib.sha256(canonical.encode()).hexdigest()))
        except sqlite3.IntegrityError as exc:
            raise LogError("an outcome is already recorded for this prediction") from exc

    def verify_chain(self) -> bool:
        prev = "0" * 64
        for rid, rec, digest, prev_chain, chain in self.db.execute("SELECT id, record_json, record_sha256, prev_chain, chain FROM predictions ORDER BY id"):
            if hashlib.sha256(rec.encode()).hexdigest() != digest or prev_chain != prev or hashlib.sha256((prev_chain + digest).encode()).hexdigest() != chain:
                return False
            prev = chain
        return True

    def counts(self) -> dict:
        real = self.db.execute("SELECT COUNT(*) FROM predictions WHERE json_extract(record_json,'$.evidence_class')='REAL'").fetchone()[0]
        mature = self.db.execute("SELECT COUNT(*) FROM outcomes WHERE json_extract(outcome_json,'$.evidence_class')='REAL'").fetchone()[0]
        total = self.db.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]
        return {"enabled": self.enabled, "records": total, "genuine_forward_records": real, "genuine_matured_outcomes": mature, "synthetic_test_records": total - real}
