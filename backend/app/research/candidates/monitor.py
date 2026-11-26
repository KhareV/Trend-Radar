"""P18 model operations: an append-only, hash-chained event log for experimental models (shadow runs, drift breaches, recoveries, kill/restore) and the pure drift/state logic.

Research history (spec, lock, every trial, selection with the sealed artifact, locked test) lives in the P16 registry; this separate additive store holds only OPERATIONAL events
about a model after its research verdict, so a kill switch or a drift disable never alters an accepted research artifact. Model state is DERIVED from the log plus live checks on every
read; there is no mutable status field to edit. Priority: KILLED > INTEGRITY > RIGHTS > METHOD_CHANGED > DRIFT_DISABLED > SHADOW_ACTIVE. Only SHADOW_ACTIVE serves inference.
"""
from __future__ import annotations

import fcntl
import math
import json
import os
import re
import stat
import threading
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from app.research.archive_contracts import digest_json, iso_instant
from app.research.candidates import numeric as N
from app.research.candidates.contracts import CandidateError
from app.research.lab import stats

KINDS = ("SHADOW_RUN", "DRIFT_BREACH", "RECOVERED", "KILL", "RESTORE")
TABLE = ("CREATE TABLE IF NOT EXISTS tr_cand_event (seq INTEGER PRIMARY KEY AUTOINCREMENT, model_id TEXT NOT NULL, kind TEXT NOT NULL, rkey TEXT NOT NULL, payload_json TEXT NOT NULL, "
         "payload_hash TEXT NOT NULL, chain_hash TEXT NOT NULL, at TEXT NOT NULL, UNIQUE (model_id, kind, rkey))")
TRIGGER_DEFS = {"tr_cand_event_no_update": "BEFORE UPDATE ON tr_cand_event BEGIN SELECT RAISE(ABORT, 'append-only'); END",
                "tr_cand_event_no_delete": "BEFORE DELETE ON tr_cand_event BEGIN SELECT RAISE(ABORT, 'append-only'); END"}
TRIGGERS = tuple(f"CREATE TRIGGER IF NOT EXISTS {name} {body}" for name, body in TRIGGER_DEFS.items())
_LOCK = threading.RLock()

# Chain format v2 binds the event timestamp ``at``. v1 logs (chain over kind/key/payload only) are REFUSED with a typed rebuild requirement: they are never silently rewritten, re-hashed or dropped,
# because re-hashing would launder an unauthenticated ``at`` into a fresh trusted chain.
CHAIN_FORMAT = 2
_CHAIN_TAG = "tr-cand-ops-chain-v2"


def chain_digest(prev: str, kind: str, rkey: str, payload_hash: str, at: str) -> str:
    """v2 chain link: covers the previous head, kind, key, payload hash AND the stored timestamp."""
    return digest_json([_CHAIN_TAG, prev, kind, rkey, payload_hash, at])


def _legacy_v1_chain_digest(prev: str, kind: str, rkey: str, payload_hash: str) -> str:
    return digest_json([prev, kind, rkey, payload_hash])


def _normalise_trigger_sql(sql) -> str:
    """SQLite keeps the CREATE text from the trigger name on (``IF NOT EXISTS`` is dropped); collapse whitespace so only the definition itself is compared."""
    s = " ".join(str(sql or "").split()).rstrip(";").strip()
    return re.sub(r"^CREATE TRIGGER (IF NOT EXISTS )?", "", s, flags=re.IGNORECASE)


class OpsStore:
    """Append-only, hash-chained, checkpoint-anchored and cross-process serialised. A missing/forged anchor, a missing trigger or a forked chain fails closed."""

    def __init__(self, engine, clock, checkpoint: Path | None = None):
        self.engine, self.clock, self.checkpoint = engine, clock, checkpoint

    def upgrade(self) -> None:
        with _LOCK, self.engine.begin() as conn:
            conn.exec_driver_sql(TABLE)
            for t in TRIGGERS:
                conn.exec_driver_sql(t)

    @contextmanager
    def _exclusive(self):
        """Process lock + file lock: two writers can never both extend the same chain."""
        with _LOCK:
            path = self.checkpoint.with_suffix(".lock") if self.checkpoint is not None else None
            if path is None:
                yield
                return
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)

    def _schema_ok(self, conn) -> None:
        """The append-only triggers must exist with EXACTLY their canonical definitions and nothing else may be attached to the table: a same-named no-op trigger would re-open UPDATE/DELETE."""
        found = {r[0]: _normalise_trigger_sql(r[2]) for r in conn.exec_driver_sql("SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger' AND lower(tbl_name) = 'tr_cand_event'")}
        expected = {name: _normalise_trigger_sql(f"{name} {body}") for name, body in TRIGGER_DEFS.items()}
        if found != expected:
            raise CandidateError("OPS_SCHEMA_TAMPERED", 503, "append-only triggers missing, altered or extended")

    def _rows(self, conn, model_id):
        return conn.execute(text("SELECT seq, kind, rkey, payload_json, payload_hash, chain_hash, at FROM tr_cand_event WHERE model_id = :m ORDER BY seq"), {"m": model_id}).mappings().all()

    @staticmethod
    def _is_legacy_v1(rows, model_id) -> bool:
        """True only if EVERY row is an internally consistent v1 link (payload hash and v1 chain match): a damaged v1 log is corrupt, not 'legacy'."""
        prev = model_id
        try:
            for r in rows:
                prev = _legacy_v1_chain_digest(prev, r["kind"], r["rkey"], r["payload_hash"])
                if digest_json(json.loads(r["payload_json"])) != r["payload_hash"] or prev != r["chain_hash"]:
                    return False
        except ValueError:
            return False
        return bool(rows)

    @staticmethod
    def _verify_rows(rows, model_id) -> list[dict]:
        out, prev = [], model_id
        for r in rows:
            try:
                payload = json.loads(r["payload_json"])
                prev = chain_digest(prev, r["kind"], r["rkey"], r["payload_hash"], r["at"])
                good = digest_json(payload) == r["payload_hash"] and prev == r["chain_hash"]
            except ValueError:
                good = False
            if not good:
                if OpsStore._is_legacy_v1(rows, model_id):
                    raise CandidateError("OPS_LOG_V1_REBUILD_REQUIRED", 503, f"{model_id}: legacy v1 hash-chain (timestamp not bound); the log is preserved untouched and is not served - "
                                                                             "export it for review and rebuild/recover the operations store; it is never rewritten automatically")
                raise CandidateError("OPS_LOG_CORRUPT", 503, f"{r['kind']}:{r['rkey']}")
            out.append({"seq": r["seq"], "kind": r["kind"], "key": r["rkey"], "at": r["at"], "payload": payload, "chain": r["chain_hash"]})
        return out

    def _anchors(self) -> dict:
        if self.checkpoint is None or not self.checkpoint.exists():
            return {}
        try:
            fd = os.open(self.checkpoint, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd) as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            raise CandidateError("OPS_CHECKPOINT_UNREADABLE", 503) from exc
        if not isinstance(data, dict) or any(not isinstance(v, dict) or not isinstance(v.get("n"), int) or not isinstance(v.get("chain"), str) for v in data.values()):
            raise CandidateError("OPS_CHECKPOINT_UNREADABLE", 503)
        return data

    def _check_anchor(self, conn, model_id, events) -> None:
        """The trusted anchor holds the chain head at count n and, while a write is in flight, the PENDING head (n+1) that was fsynced BEFORE the commit. The log may equal the anchor or the pending
        head - nothing else: a forged tail, an unanchored model, a rolled-back or substituted event all fail closed."""
        if self.checkpoint is None:
            return
        total = conn.execute(text("SELECT COUNT(*) FROM tr_cand_event")).scalar()
        if total and not self.checkpoint.exists():
            raise CandidateError("OPS_CHECKPOINT_MISSING", 503, "a non-empty log needs its trusted anchor")
        a = self._anchors().get(model_id)
        if a is None:
            if events:
                raise CandidateError("OPS_LOG_TRUNCATED", 503, f"{model_id}: events without an anchor")
            return
        if len(events) == a["n"]:
            ok = (a["n"] == 0 and a["chain"] == model_id) or (a["n"] > 0 and events[-1]["chain"] == a["chain"])
        else:
            pend = a.get("pending")
            ok = bool(pend) and len(events) == pend["n"] and events[-1]["chain"] == pend["chain"] and len(events) == a["n"] + 1 and (a["n"] == 0 or events[a["n"] - 1]["chain"] == a["chain"])
        if not ok:
            raise CandidateError("OPS_LOG_TRUNCATED", 503, model_id)

    def _atomic_write(self, data: dict) -> None:
        tmp = self.checkpoint.with_suffix(".tmp")
        try:
            tmp.unlink()                                                   # a planted file or symlink is removed, never followed
        except FileNotFoundError:
            pass
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(json.dumps(data, sort_keys=True))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.checkpoint)
        dfd = os.open(self.checkpoint.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)

    def _write_pending(self, model_id: str, rows: list, new_chain: str) -> None:
        if self.checkpoint is None:
            return
        anchors = self._anchors()
        anchors[model_id] = {"n": len(rows), "chain": rows[-1]["chain"] if rows else model_id, "pending": {"n": len(rows) + 1, "chain": new_chain}}
        self._atomic_write(anchors)

    def _write_checkpoint(self, conn, model_id: str) -> None:
        """Re-anchor ONLY the model just written (the pending intent becomes the confirmed head); other models' anchors are never recomputed from the database."""
        if self.checkpoint is None:
            return
        anchors = self._anchors()
        rows = self._verify_rows(self._rows(conn, model_id), model_id)
        anchors[model_id] = {"n": len(rows), "chain": rows[-1]["chain"]}
        self._atomic_write(anchors)

    def snapshot(self, model_id: str) -> dict:
        """Verified events plus the chain position they were read at: ``{"events", "count", "head"}``. Pass ``count``/``head`` back to ``append`` as ``expected_count``/``expected_head`` so a
        decision taken on this read can only commit if the log has not moved since."""
        with self._exclusive(), self.engine.connect() as conn:
            self._schema_ok(conn)
            out = self._verify_rows(self._rows(conn, model_id), model_id)
            self._check_anchor(conn, model_id, out)
        return {"events": [{k: v for k, v in e.items() if k != "chain"} for e in out], "count": len(out), "head": out[-1]["chain"] if out else model_id}

    def events(self, model_id: str) -> list[dict]:
        return self.snapshot(model_id)["events"]

    def append(self, model_id: str, kind: str, rkey: str, payload: dict, *, expected_head: str | None = None, expected_count: int | None = None) -> tuple[dict, bool]:
        """(event, created). A repeated (model, kind, key) returns the stored event unchanged: shadow runs are idempotent per scan run.

        Conditional append: when ``expected_head`` and/or ``expected_count`` is given, they are compared with the verified log INSIDE the write transaction (before the idempotency lookup) and any
        difference raises OPS_HEAD_CHANGED (409) with nothing written - an operator decision (e.g. a restore) can never be applied on top of a newer event it never saw."""
        if kind not in KINDS:
            raise CandidateError("UNKNOWN_OPS_EVENT", 422)
        body = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)
        with self._exclusive():
            conn = self.engine.connect()
            try:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                self._schema_ok(conn)
                rows = self._verify_rows(self._rows(conn, model_id), model_id)
                self._check_anchor(conn, model_id, rows)
                head = rows[-1]["chain"] if rows else model_id
                if (expected_count is not None and expected_count != len(rows)) or (expected_head is not None and expected_head != head):
                    raise CandidateError("OPS_HEAD_CHANGED", 409, f"{model_id}: the operations log moved since it was read")
                for e in rows:
                    if e["kind"] == kind and e["key"] == rkey:
                        conn.rollback()
                        return {k: v for k, v in e.items() if k != "chain"}, False
                prev = head
                ph = digest_json(payload)
                at = iso_instant(self.clock())                                    # taken once: the SAME string is chained and stored
                new_chain = chain_digest(prev, kind, rkey, ph, at)
                self._write_pending(model_id, rows, new_chain)                    # fsynced intent BEFORE the commit: a crash between the two is recoverable, a forged tail is not
                conn.execute(text("INSERT INTO tr_cand_event (model_id, kind, rkey, payload_json, payload_hash, chain_hash, at) VALUES (:m, :k, :r, :p, :h, :c, :a)"),
                             {"m": model_id, "k": kind, "r": rkey, "p": body, "h": ph, "c": new_chain, "a": at})
                conn.commit()
                self._write_checkpoint(conn, model_id)
            except IntegrityError as exc:
                conn.rollback()
                raise CandidateError("OPS_EVENT_CONFLICT", 409) from exc
            except BaseException:
                conn.rollback()
                raise
            finally:
                conn.close()
        return {"kind": kind, "key": rkey, "payload": payload}, True


def configured_ops(clock) -> OpsStore:
    db = os.getenv("TR_CANDIDATE_OPS_DB_PATH")
    if not db or not Path(db).is_absolute() or any(p.casefold() in ("public", "static") for p in Path(db).resolve().parts):
        raise CandidateError("CANDIDATE_OPS_UNCONFIGURED", 503)
    if not Path(db).exists():
        raise CandidateError("CANDIDATE_OPS_UNAVAILABLE", 503)
    return OpsStore(create_engine(f"sqlite:///{db}", poolclass=NullPool, connect_args={"timeout": 5}), clock, Path(db).with_suffix(".checkpoint.json"))


# ---------------------------------------------------------------------------------------------------------------- state
def derive(events: list[dict]) -> dict:
    """Operational state from the log alone (live integrity/rights/method checks are layered on by the service)."""
    killed = drift = False
    clean_since_breach = 0
    for e in events:
        k = e["kind"]
        if k == "KILL":
            killed = True
        elif k == "RESTORE":
            killed = False
        elif k == "DRIFT_BREACH":
            drift, clean_since_breach = True, 0
        elif k == "RECOVERED":
            drift, clean_since_breach = False, 0
        elif k == "SHADOW_RUN" and drift:
            clean_since_breach = clean_since_breach + 1 if not e["payload"]["breaches"] else 0        # recovery needs CONSECUTIVE clean runs: a breaching run resets the count
    return {"killed": killed, "drift_disabled": drift, "clean_runs_since_breach": clean_since_breach, "shadow_runs": sum(1 for e in events if e["kind"] == "SHADOW_RUN")}


def effective_state(ops: dict, live: dict) -> str:
    if os.getenv("TR_CANDIDATE_MODELS_KILL") == "1":
        return "KILLED_GLOBAL"
    if ops["killed"]:
        return "KILLED"
    if live.get("integrity_failed"):
        return "DISABLED_INTEGRITY"
    if live.get("rights_blocked"):
        return "DISABLED_RIGHTS"
    if live.get("method_changed"):
        return "DISABLED_METHOD_CHANGED"
    if ops["drift_disabled"]:
        return "DISABLED_DRIFT"
    return "SHADOW_ACTIVE"


# ---------------------------------------------------------------------------------------------------------------- drift
MIN_PSI_N = 40


def _bin_psi(edges, shares, values) -> tuple[float | None, float | None, str]:
    """(PSI, noise-floor-adjusted limit multiplier base, state). PSI of ``values`` against the TRAINING bin shares on the frozen edges. Fewer than 40 values -> undefined (reported as
    INSUFFICIENT_N, never as zero): a small cohort cannot support a distribution comparison, and its PSI is dominated by sampling noise (about (bins-1)/n under no drift)."""
    if not edges or not shares:
        return None, None, "NO_TRAINING_EDGES"
    if len(values) < MIN_PSI_N:
        return None, None, "INSUFFICIENT_N"
    bins = len(edges) + 1
    counts = [0] * bins
    for v in values:
        counts[sum(1 for e in edges if v > e)] += 1
    exp = [max(x, 1e-4) for x in shares]
    act = [max(c / len(values), 1e-4) for c in counts]
    return math.fsum((a - e) * math.log(a / e) for e, a in zip(exp, act)), (bins - 1) / len(values), "OK"


def drift_metrics(artifact: dict, rows, scores: dict, *, eligible: int, limits: dict, legacy: dict | None = None, vol: float | None = None, previous_top: list | None = None,
                  reference_turnover: float | None = None, top_fraction: float = 0.2) -> dict:
    """ShadowMetrics body for ONE scan run: coverage, missingness drift, per-factor PSI against the frozen training distribution, cohort-size drift, regime drift, rank agreement with
    legacy_v1, turnover versus the previous shadow run, and the breach list. Calibration is NOT_APPLICABLE (no probability model). Undefined metrics are None, never zero."""
    fp = artifact["train_fingerprint"]
    features = artifact["features"]
    scored = [i for i, v in scores.items() if v is not None]
    cov = (len(scored) / eligible) if eligible else None
    factors = {}
    for f in features:
        present = [r.z[f] for r in rows if r.z.get(f) is not None]
        miss = (1 - len(present) / len(rows)) if rows else None
        train = fp["factors"][f]
        psi, floor, pstate = _bin_psi(train["edges"], train.get("shares"), present)
        factors[f] = {"missing_rate": miss, "missing_rate_delta": None if miss is None else abs(miss - train["missing_rate"]), "psi": psi, "psi_state": pstate, "n": len(present),
                      "psi_limit_effective": None if psi is None else max(limits["max_factor_psi"], 4 * floor)}
    size_delta = None
    if fp.get("mean_rows_per_date") and rows:
        size_delta = abs(len(rows) / fp["mean_rows_per_date"] - 1.0)
    regime = None
    if vol is not None and fp.get("vol_median") is not None and fp.get("vol_mad"):
        regime = abs(vol - fp["vol_median"]) / fp["vol_mad"]
    agreement = None
    if legacy:
        ids = [i for i in scored if legacy.get(i) is not None]
        if len(ids) >= 5:
            r = stats.spearman([scores[i] for i in ids], [legacy[i] for i in ids])
            agreement = r["value"] if r.get("state") == "AVAILABLE" else None
    top = sorted(scored, key=lambda i: (-scores[i], i))[:max(1, int(len(scored) * top_fraction))] if scored else []
    turnover = None if not previous_top or not top else 1.0 - len(set(top) & set(previous_top)) / len(top)       # an empty previous top set is undefined, not total turnover
    breaches = []
    if cov is not None and cov < limits["min_coverage"]:
        breaches.append("COVERAGE_BELOW_LIMIT")
    if cov is None:
        breaches.append("COVERAGE_UNDEFINED")
    if any(v["missing_rate_delta"] is not None and v["missing_rate_delta"] > limits["max_missing_rate_delta"] for v in factors.values()):
        breaches.append("MISSINGNESS_DRIFT")
    if any(v["psi"] is not None and v["psi"] > v["psi_limit_effective"] for v in factors.values()):
        breaches.append("FACTOR_DISTRIBUTION_DRIFT")
    if size_delta is not None and size_delta > limits["max_cohort_size_ratio_delta"]:
        breaches.append("COHORT_SIZE_DRIFT")
    if regime is not None and regime > limits["max_regime_vol_shift"]:
        breaches.append("REGIME_DRIFT")
    if agreement is not None and agreement < limits["min_rank_agreement"]:
        breaches.append("RANK_AGREEMENT_BELOW_LIMIT")
    if turnover is not None and reference_turnover is not None and abs(turnover - reference_turnover) > limits["max_turnover_delta"]:
        breaches.append("TURNOVER_DRIFT")
    return {"coverage": cov, "scored": len(scored), "eligible": eligible, "factors": factors, "cohort_size_ratio_delta": size_delta, "regime_vol_shift": regime, "rank_agreement_with_legacy_v1": agreement,
            "turnover_vs_previous_run": turnover, "top_ids": top, "calibration": {"state": "NOT_APPLICABLE", "reason": "NO_PROBABILITY_MODEL"}, "breaches": sorted(set(breaches))}
