"""P15 immutable research partitions and their catalogue.

Layout (all under one private root, never under a ``public`` path)::

    <root>/staging/<dataset_id>.<nonce>/      writes in progress; never read, removed by recover()
    <root>/partitions/<dataset_id>/*.ndjson.gz + manifest.json     committed, immutable
    <root>/quarantine/                         directories found without a catalogue row (never deleted by the code)

Storage format: canonical NDJSON (sorted keys, ASCII, one record per line), gzip with a fixed mtime. Parquet was NOT adopted: ``pyarrow`` is not part of this
project's pinned dependencies, adding it was not authorised, and its files embed writer metadata that would make a byte-reproducible hash depend on a library
version. The hash that identifies a partition is over the *uncompressed canonical bytes*, so it is reproducible anywhere. The partition interface
(``write_partition`` / ``read_partition``) is the single place a Parquet writer could later be added; that is a documented option, not a claim.

The catalogue is a dedicated SQLite file (tables ``tr_archive_*``): dataset, partition, status and audit rows are append-only (triggers); a dataset's life
(COMMITTED -> ROLLED_BACK / CORRUPT) is a log of status events, so a *logical* rollback never deletes bytes or history.
"""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.pool import NullPool

from app.data.rights import Decision, Operation, RightsRegistry
from app.research.archive_contracts import (KINDS, MAX_PARTITION_BYTES, MAX_RECORDS, MAX_RECORD_BYTES, SYNTHETIC_SOURCE, check_licensed, check_synthetic, QUALITY_FIELD, RIGHTS_MODES, SCHEMA_VERSION, ArchiveError, canonical_line, compress, decompress, digest_json,
                                            iso_instant, normalise_record, parse_instant, safe_name, sha)

PREFIX = "tr_archive_"
TABLES = {
    "state": "CREATE TABLE IF NOT EXISTS tr_archive_state (seq INTEGER PRIMARY KEY AUTOINCREMENT, version TEXT NOT NULL, active INTEGER NOT NULL, at TEXT NOT NULL)",
    "dataset": ("CREATE TABLE IF NOT EXISTS tr_archive_dataset (dataset_id TEXT PRIMARY KEY, kind TEXT NOT NULL, schema_version TEXT NOT NULL, provider TEXT NOT NULL, source_id TEXT NOT NULL, "
                "universe_id TEXT, vintage TEXT NOT NULL, rights_mode TEXT NOT NULL, rights_json TEXT NOT NULL, coverage_json TEXT NOT NULL, created_at TEXT NOT NULL, record_count INTEGER NOT NULL, "
                "quality_json TEXT NOT NULL, content_hash TEXT NOT NULL, manifest_hash TEXT NOT NULL, manifest_json TEXT NOT NULL, supersedes TEXT)"),
    "partition": ("CREATE TABLE IF NOT EXISTS tr_archive_partition (dataset_id TEXT NOT NULL, partition_key TEXT NOT NULL, rel_path TEXT NOT NULL, row_count INTEGER NOT NULL, sha256 TEXT NOT NULL, "
                  "first_key TEXT NOT NULL, last_key TEXT NOT NULL, PRIMARY KEY (dataset_id, partition_key))"),
    "status": "CREATE TABLE IF NOT EXISTS tr_archive_status (seq INTEGER PRIMARY KEY AUTOINCREMENT, dataset_id TEXT NOT NULL, status TEXT NOT NULL, at TEXT NOT NULL, reason TEXT NOT NULL)",
    "audit": "CREATE TABLE IF NOT EXISTS tr_archive_audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL)",
}
INDEXES = ("CREATE INDEX IF NOT EXISTS ix_archive_dataset_kind ON tr_archive_dataset (kind, created_at)",
           "CREATE INDEX IF NOT EXISTS ix_archive_status_ds ON tr_archive_status (dataset_id, seq)")
HISTORY = ("tr_archive_dataset", "tr_archive_partition", "tr_archive_status", "tr_archive_audit", "tr_archive_state")


def trigger_sql() -> dict[str, str]:
    out = {}
    for table in HISTORY:
        out[f"tr_p15_{table}_update"] = f"CREATE TRIGGER tr_p15_{table}_update BEFORE UPDATE ON {table} BEGIN SELECT RAISE(ABORT, 'P15 archive history is append-only'); END"
        out[f"tr_p15_{table}_delete"] = f"CREATE TRIGGER tr_p15_{table}_delete BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT, 'P15 archive history is append-only'); END"
    out["tr_p15_dataset_insert"] = ("CREATE TRIGGER tr_p15_dataset_insert BEFORE INSERT ON tr_archive_dataset WHEN EXISTS (SELECT 1 FROM tr_archive_dataset WHERE dataset_id = NEW.dataset_id) "
                                    "BEGIN SELECT RAISE(ABORT, 'P15 rows are never replaced'); END")
    out["tr_p15_partition_insert"] = ("CREATE TRIGGER tr_p15_partition_insert BEFORE INSERT ON tr_archive_partition WHEN EXISTS (SELECT 1 FROM tr_archive_partition WHERE dataset_id = NEW.dataset_id "
                                      "AND partition_key = NEW.partition_key) BEGIN SELECT RAISE(ABORT, 'P15 rows are never replaced'); END")
    out["tr_p15_status_first_commit"] = ("CREATE TRIGGER tr_p15_status_first_commit BEFORE INSERT ON tr_archive_status WHEN NEW.status = 'COMMITTED' AND EXISTS "
                                         "(SELECT 1 FROM tr_archive_status WHERE dataset_id = NEW.dataset_id) BEGIN SELECT RAISE(ABORT, 'P15 a dataset is committed exactly once'); END")
    out["tr_p15_status_needs_commit"] = ("CREATE TRIGGER tr_p15_status_needs_commit BEFORE INSERT ON tr_archive_status WHEN NEW.status != 'COMMITTED' AND NOT EXISTS "
                                         "(SELECT 1 FROM tr_archive_status WHERE dataset_id = NEW.dataset_id AND status = 'COMMITTED') BEGIN SELECT RAISE(ABORT, 'P15 only a committed dataset can change status'); END")
    for table in ("tr_archive_state", "tr_archive_status", "tr_archive_audit"):
        out[f"tr_p15_{table}_insert"] = (f"CREATE TRIGGER tr_p15_{table}_insert BEFORE INSERT ON {table} WHEN NEW.seq IS NOT NULL AND EXISTS (SELECT 1 FROM {table} WHERE seq = NEW.seq) "
                                         f"BEGIN SELECT RAISE(ABORT, 'P15 rows are never replaced'); END")
    return out


EXPECTED = {name: " ".join(sql.split()) for name, sql in trigger_sql().items()}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def partition_key(kind: str, record: dict) -> str:
    """Partitioning follows how the data is read: by listing and calendar year for series, otherwise by the natural owner."""
    if kind in ("PRICE_BARS", "BENCHMARK_BARS"):
        return f"{record['listing_id']}|{record['session_date'][:4]}"
    if kind == "SESSIONS":
        return f"{record['exchange']}|{record['session_date'][:4]}"
    if kind == "CORPORATE_ACTIONS":
        return record["instrument_id"]
    if kind == "UNIVERSE_MEMBERSHIP":
        return record["revision_id"]
    if kind == "SAVED_OBSERVATIONS":
        return record["scan_run_id"]
    if kind in ("FINANCIAL_VINTAGES", "EVENT_EVIDENCE", "PIT_SECTOR_MEMBERSHIP"):
        return record["issuer_id"] or "GLOBAL"
    return record["record_type"]


@dataclass(frozen=True)
class DatasetSpec:
    kind: str
    provider: str
    source_id: str
    vintage: str
    rights_mode: str = "SYNTHETIC_ONLY"
    universe_id: str | None = None
    coverage: dict | None = None            # declared coverage, e.g. {"includes_inactive_listings": True, "from": "...", "to": "..."}
    rights_dataset: str | None = None       # the rights-registry dataset name for a LICENSED dataset
    supersedes: str | None = None


@dataclass(frozen=True)
class DatasetInfo:
    dataset_id: str
    deduplicated: bool
    record_count: int
    content_hash: str
    manifest_hash: str


class ArchiveStore:
    def __init__(self, engine: Engine, root: Path, clock: Callable[[], datetime] = utc_now, fault: Callable[[str], None] | None = None, *, publication_store=None):
        self.engine, self.root, self.clock, self.fault = engine, Path(root), clock, fault
        # Operator configuration only: archive record/header callers cannot select
        # a publication authority. Replay reads need no live P03 connection.
        self.publication_store = publication_store

    # ---- schema and activation ------------------------------------------------------------------------------------------
    def foreign_tables(self) -> list[str]:
        return [t for t in inspect(self.engine).get_table_names() if not t.startswith(PREFIX)]

    def upgrade(self) -> None:
        if self.foreign_tables():
            raise ArchiveError("FOREIGN_TABLES_PRESENT", 503)
        for sub in ("staging", "partitions", "quarantine"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        database = self.engine.url.database
        with self.engine.connect() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                if inspect(self.engine).has_table("tr_archive_status"):                                              # re-installing guards must not bless a history that already breaks its invariants
                    bad = conn.execute(text("SELECT dataset_id FROM tr_archive_status WHERE status = 'COMMITTED' GROUP BY dataset_id HAVING COUNT(*) > 1")).first()
                    orphan = conn.execute(text("SELECT s.dataset_id FROM tr_archive_status s WHERE s.status != 'COMMITTED' AND NOT EXISTS (SELECT 1 FROM tr_archive_status c WHERE c.dataset_id = s.dataset_id AND c.status = 'COMMITTED' AND c.seq < s.seq)")).first()
                    if bad or orphan:
                        raise ArchiveError("ARCHIVE_HISTORY_INCONSISTENT", 503)
                for (name,) in conn.execute(text("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'tr_p15_%'")).all():
                    conn.exec_driver_sql(f'DROP TRIGGER IF EXISTS "{name}"')
                for sql in (*TABLES.values(), *INDEXES):
                    conn.exec_driver_sql(sql)
                for sql in trigger_sql().values():
                    conn.exec_driver_sql(sql)
                last = conn.execute(text("SELECT active FROM tr_archive_state ORDER BY seq DESC LIMIT 1")).scalar()
                if last != 1:
                    conn.execute(text("INSERT INTO tr_archive_state (version, active, at) VALUES ('P15', 1, :at)"), {"at": iso_instant(self.clock())})
                conn.commit()
                if database and os.path.exists(database):
                    os.chmod(database, 0o600)
            except BaseException:
                conn.rollback()
                raise

    def downgrade(self) -> None:
        """Logical rollback: replay and reads stop; every row and byte is retained, and the leaderboard is untouched."""
        if not inspect(self.engine).has_table("tr_archive_state"):
            return
        with self.engine.begin() as conn:
            if conn.execute(text("SELECT active FROM tr_archive_state ORDER BY seq DESC LIMIT 1")).scalar() == 1:
                conn.execute(text("INSERT INTO tr_archive_state (version, active, at) VALUES ('P15', 0, :at)"), {"at": iso_instant(self.clock())})

    def state(self) -> str:
        if not inspect(self.engine).has_table("tr_archive_state"):
            return "NOT_INSTALLED"
        with self.engine.connect() as conn:
            last = conn.execute(text("SELECT active FROM tr_archive_state ORDER BY seq DESC LIMIT 1")).scalar()
        return "ACTIVE" if last == 1 else "INACTIVE"

    def require_active(self) -> None:
        if self.state() != "ACTIVE":
            raise ArchiveError("ARCHIVE_NOT_ACTIVE", 503)
        with self.engine.connect() as conn:
            found = {r[0]: " ".join((r[1] or "").split()) for r in conn.execute(text("SELECT name, sql FROM sqlite_master WHERE type='trigger'"))}
        if any(found.get(name) != sql for name, sql in EXPECTED.items()) or any(n.lower().startswith("tr_p15_") and n not in EXPECTED for n in found):
            raise ArchiveError("ARCHIVE_STORE_TAMPERED", 503)

    @contextmanager
    def write(self):
        self.require_active()
        conn = self.engine.connect()
        try:
            try:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            except OperationalError as exc:
                raise ArchiveError("ARCHIVE_STORE_BUSY", 503) from exc
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def read(self):
        self.require_active()
        conn = self.engine.connect()
        try:
            yield conn
        finally:
            conn.close()

    def _audit(self, conn, event: str, detail: dict) -> None:
        conn.execute(text("INSERT INTO tr_archive_audit (at, event, detail) VALUES (:at, :e, :d)"), {"at": iso_instant(self.clock()), "e": event, "d": json.dumps(detail, sort_keys=True, default=str)})

    # ---- rights ------------------------------------------------------------------------------------------------------------
    @staticmethod
    def rights_for(spec: DatasetSpec, registry: RightsRegistry | None, at: datetime) -> dict:
        """Unknown provenance blocks empirical use: a LICENSED dataset needs explicit ALLOW for retention, historical research and calculation."""
        if spec.rights_mode not in RIGHTS_MODES:
            raise ArchiveError("INVALID_RIGHTS_MODE")
        if spec.rights_mode == "SYNTHETIC_ONLY":
            if spec.provider != "SYNTHETIC":
                raise ArchiveError("REAL_PROVIDER_CANNOT_BE_LABELLED_SYNTHETIC")
            return {"mode": "SYNTHETIC_ONLY", "rights_ids": [], "empirical_use": "BLOCKED_SYNTHETIC_FIXTURE"}
        if registry is None or not spec.rights_dataset:
            raise ArchiveError("RIGHTS_BLOCKED", 403, "no rights registry or dataset named")
        ids = []
        for operation in (Operation.RETAIN, Operation.HISTORICAL_RESEARCH, Operation.INTERNAL_CALCULATION):
            decision = registry.decide(provider=spec.provider, dataset=spec.rights_dataset, jurisdiction="IN", operation=operation, asset_field="historical_archive", at=at)
            if decision.decision != Decision.ALLOW:
                raise ArchiveError("RIGHTS_BLOCKED", 403, f"{operation.value}: {decision.reason}")
            ids.append(decision.rights_id)
        return {"mode": "LICENSED", "rights_ids": sorted(set(i for i in ids if i)), "provider": spec.provider, "dataset": spec.rights_dataset, "empirical_use": "PERMITTED_BY_RIGHTS_NOT_VALIDATED"}

    # ---- writing -----------------------------------------------------------------------------------------------------------
    def commit_dataset(self, spec: DatasetSpec, records: list[dict], *, registry: RightsRegistry | None = None) -> DatasetInfo:
        """Validate, deduplicate, hash, write atomically, then record in the catalogue. Identical content is the same dataset (idempotent)."""
        try:
            for text_value in (spec.provider, spec.source_id, spec.vintage, spec.universe_id or ""):
                text_value.encode("utf-8")                                                                    # a lone surrogate must fail BEFORE any byte is written
            return self._commit_dataset(spec, records, registry)
        except ArchiveError:
            raise
        except (OverflowError, TypeError, KeyError, RecursionError, ValueError, UnicodeError, AttributeError) as exc:
            raise ArchiveError("INVALID_RECORD", detail=type(exc).__name__) from exc

    def _commit_dataset(self, spec: DatasetSpec, records: list[dict], registry: RightsRegistry | None) -> DatasetInfo:
        self.require_active()
        if spec.kind not in KINDS:
            raise ArchiveError("INVALID_KIND")
        if not spec.source_id or not spec.vintage or len(records) > MAX_RECORDS or (spec.rights_mode == "SYNTHETIC_ONLY" and not SYNTHETIC_SOURCE.fullmatch(spec.source_id)):
            raise ArchiveError("INVALID_DATASET")
        now = self.clock()
        rights = self.rights_for(spec, registry, now)
        unique: dict[str, dict] = {}
        for raw in records:
            rec = normalise_record(spec.kind, raw)
            if spec.rights_mode == "SYNTHETIC_ONLY":
                check_synthetic(spec.kind, rec)
            else:
                check_licensed(spec.kind, rec)
                if spec.kind != "SECURITY_MASTER" and "provider" in rec and rec["provider"] != spec.provider:
                    raise ArchiveError("RECORD_RIGHTS_MISMATCH", detail=rec["record_key"])          # a licensed dataset cannot carry records of another provider or a synthetic marker
            previous = unique.get(rec["record_key"])
            if previous is not None and previous != rec:
                raise ArchiveError("CONFLICTING_DUPLICATE_RECORD", detail=rec["record_key"])
            unique[rec["record_key"]] = rec
        if not unique:
            raise ArchiveError("EMPTY_DATASET")
        if spec.supersedes is not None:
            with self.read() as conn:
                kind = conn.execute(text("SELECT kind FROM tr_archive_dataset WHERE dataset_id = :d"), {"d": spec.supersedes}).scalar()
            if kind != spec.kind:
                raise ArchiveError("SUPERSEDES_UNKNOWN", detail="a dataset can only supersede an existing dataset of the same kind")
        if spec.kind == "SAVED_OBSERVATIONS":
            self._check_generations(list(unique.values()), self.publication_store)
        for rec in unique.values():                         # data cannot be older than the archive that holds it, and not "known" in the archive's future
            for field in (("available_at", "known_at", "published_at", "history_known_at", "disseminated_at", "retrieved_at", "first_seen_at") if spec.kind == "EVENT_EVIDENCE" else ("available_at", "known_at", "published_at")):
                if rec.get(field) and parse_instant(rec[field], field) > now:
                    raise ArchiveError("RECORD_KNOWN_AFTER_ARCHIVE_TIME", detail=f"{rec['record_key']}:{field}")
        groups: dict[str, list[dict]] = {}
        for rec in sorted(unique.values(), key=lambda r: r["record_key"]):
            groups.setdefault(partition_key(spec.kind, rec), []).append(rec)
        parts, blobs = [], {}
        quality_field = QUALITY_FIELD.get(spec.kind)
        quality: dict[str, int] = {}
        for key in sorted(groups):
            lines = [canonical_line(r) for r in groups[key]]
            if any(len(line) > MAX_RECORD_BYTES for line in lines):
                raise ArchiveError("RECORD_TOO_LARGE")
            body = b"".join(lines)
            if len(body) > MAX_PARTITION_BYTES:
                raise ArchiveError("PARTITION_TOO_LARGE")
            name = safe_name(key) + ".ndjson.gz"
            if name in blobs:
                raise ArchiveError("PARTITION_NAME_COLLISION")
            blobs[name] = compress(body)
            parts.append({"partition_key": key, "rel_path": name, "row_count": len(groups[key]), "sha256": sha(body), "first_key": groups[key][0]["record_key"], "last_key": groups[key][-1]["record_key"]})
        for rec in unique.values():
            state = str(rec.get(quality_field, "VALID")) if quality_field else "VALID"
            quality[state] = quality.get(state, 0) + 1
        coverage = dict(spec.coverage or {})
        try:
            json.dumps(coverage, sort_keys=True, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ArchiveError("INVALID_COVERAGE") from exc
        content_hash = digest_json({"schema": SCHEMA_VERSION, "kind": spec.kind, "parts": [(p["partition_key"], p["sha256"], p["row_count"]) for p in parts]})
        dataset_id = "ds_" + digest_json([spec.kind, spec.provider, spec.source_id, spec.universe_id, spec.vintage, content_hash, coverage, spec.rights_mode, spec.rights_dataset])[:24]
        manifest = {"dataset_id": dataset_id, "schema_version": SCHEMA_VERSION, "kind": spec.kind, "provider": spec.provider, "source_id": spec.source_id, "universe_id": spec.universe_id,
                    "vintage": spec.vintage, "rights": rights, "coverage": coverage, "created_at": iso_instant(now), "record_count": len(unique), "quality_distribution": dict(sorted(quality.items())),
                    "content_hash": content_hash, "partitions": parts, "supersedes": spec.supersedes}
        if spec.kind == "SAVED_OBSERVATIONS":
            # This marker is minted only after independently reading the authoritative
            # P03 store. A legacy archive wrapper cannot grant itself provenance.
            manifest["publication_provenance"] = "P03_RECEIPT_V1"
        manifest_hash = digest_json(manifest)
        with self._exclusive():                                                                  # commit and recovery never interleave
            return self._commit_locked(spec, dataset_id, manifest, manifest_hash, blobs, parts, rights, coverage, content_hash, unique, now)

    @staticmethod
    def _check_generations(records: list[dict], generation_store=None) -> None:
        """Bind all archived records to a fresh read of the configured P03 authority.
        A copied manifest, receipt or self-consistent item digest alone is insufficient.
        """
        headers = {r["scan_run_id"]: r for r in records if r["record_type"] == "GENERATION"}
        observed: dict[str, list[dict]] = {}
        for r in records:
            if r["record_type"] == "OBSERVATION":
                observed.setdefault(r["scan_run_id"], []).append(r["payload"])
        for run, payloads in observed.items():
            if len({p["listing_id"] for p in payloads}) != len(payloads):
                raise ArchiveError("GENERATION_INCOMPLETE", detail="duplicate listing in a generation")
        if set(observed) - set(headers) or not headers:
            raise ArchiveError("GENERATION_INCOMPLETE", detail="observations without their header")
        for run, header in headers.items():
            items = observed.get(run, [])
            if not items or header.get("item_count") != len(items) or header.get("items_digest") != digest_json(sorted(items, key=lambda x: x["listing_id"])):
                raise ArchiveError("GENERATION_INCOMPLETE", detail="a header must match its observations")
            if generation_store is None:
                raise ArchiveError("UNVERIFIED_PROVENANCE", detail="the authoritative P03 publication store is required")
            from app.research.archive_builders import generation_records
            from app.scans.generations import GenerationError, GenerationPin
            from app.serving.service import ServingError
            publication = header.get("publication", {})
            try:
                pin = GenerationPin(publication["pointer_version"], run, header["manifest_sha256"])
                expected = generation_records(generation_store, pin, method_id=header["method_id"], price_basis=header["price_basis"])
            except (GenerationError, ServingError, KeyError, TypeError) as exc:
                raise ArchiveError("UNVERIFIED_PROVENANCE", detail="original P03 publication evidence unavailable or inconsistent") from exc
            actual = sorted((r for r in records if r["scan_run_id"] == run), key=lambda r: r["record_key"])
            if actual != sorted(expected, key=lambda r: r["record_key"]):
                raise ArchiveError("GENERATION_PROVENANCE_MISMATCH", detail="archive records differ from the authoritative P03 generation")

    @contextmanager
    def _exclusive(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.root / ".lock", "a+") as handle:
            os.chmod(self.root / ".lock", 0o600)
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _commit_locked(self, spec, dataset_id, manifest, manifest_hash, blobs, parts, rights, coverage, content_hash, unique, now) -> DatasetInfo:
        with self.read() as conn:
            existing = conn.execute(text("SELECT content_hash, manifest_hash FROM tr_archive_dataset WHERE dataset_id = :d"), {"d": dataset_id}).first()
            latest = conn.execute(text("SELECT status FROM tr_archive_status WHERE dataset_id = :d ORDER BY seq DESC LIMIT 1"), {"d": dataset_id}).scalar()
        if existing is not None:
            if latest != "COMMITTED":
                raise ArchiveError("EXISTING_DATASET_" + str(latest or "UNKNOWN"), 409, "use a new vintage label to archive this content again")
            if not self.verify(dataset_id)["ok"]:
                raise ArchiveError("EXISTING_DATASET_CORRUPT", 409, "run recover, then archive under a new vintage label")
            return DatasetInfo(dataset_id, True, len(unique), existing[0], existing[1])          # identical, intact, committed content: the earlier dataset stands
        staging = self.root / "staging" / f"{dataset_id}.{uuid.uuid4().hex[:8]}"
        final = self.root / "partitions" / dataset_id
        staging.mkdir(parents=True, mode=0o700)
        try:
            for name, blob in blobs.items():
                with open(os.open(staging / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
                    handle.write(blob)
                    handle.flush()
                    os.fsync(handle.fileno())
            (staging / "manifest.json").write_text(json.dumps({**manifest, "manifest_hash": manifest_hash}, sort_keys=True, indent=1))
            os.chmod(staging / "manifest.json", 0o600)
            if self.fault:
                self.fault("after-staging")
            if final.exists():                                                                    # leftover of an interrupted earlier attempt: never trusted, moved aside
                shutil.move(str(final), str(self.root / "quarantine" / f"{dataset_id}.{uuid.uuid4().hex[:8]}"))
            os.replace(staging, final)                                                            # atomic on one filesystem
            if self.fault:
                self.fault("after-rename")
            with self.write() as conn:
                conn.execute(text("INSERT INTO tr_archive_dataset (dataset_id, kind, schema_version, provider, source_id, universe_id, vintage, rights_mode, rights_json, coverage_json, created_at, "
                                  "record_count, quality_json, content_hash, manifest_hash, manifest_json, supersedes) VALUES (:d, :k, :s, :p, :si, :u, :v, :rm, :rj, :cj, :c, :n, :q, :ch, :mh, :mj, :sup)"),
                             {"d": dataset_id, "k": spec.kind, "s": SCHEMA_VERSION, "p": spec.provider, "si": spec.source_id, "u": spec.universe_id, "v": spec.vintage, "rm": rights["mode"],
                              "rj": json.dumps(rights, sort_keys=True), "cj": json.dumps(coverage, sort_keys=True), "c": iso_instant(now), "n": len(unique), "q": json.dumps(manifest["quality_distribution"], sort_keys=True),
                              "ch": content_hash, "mh": manifest_hash, "mj": json.dumps(manifest, sort_keys=True), "sup": spec.supersedes})
                for p in parts:
                    conn.execute(text("INSERT INTO tr_archive_partition (dataset_id, partition_key, rel_path, row_count, sha256, first_key, last_key) VALUES (:d, :k, :r, :n, :h, :f, :l)"),
                                 {"d": dataset_id, "k": p["partition_key"], "r": p["rel_path"], "n": p["row_count"], "h": p["sha256"], "f": p["first_key"], "l": p["last_key"]})
                conn.execute(text("INSERT INTO tr_archive_status (dataset_id, status, at, reason) VALUES (:d, 'COMMITTED', :at, 'COMMIT')"), {"d": dataset_id, "at": iso_instant(now)})
                self._audit(conn, "DATASET_COMMITTED", {"dataset_id": dataset_id, "kind": spec.kind, "records": len(unique), "content_hash": content_hash})
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
        return DatasetInfo(dataset_id, False, len(unique), content_hash, manifest_hash)

    # ---- reading -----------------------------------------------------------------------------------------------------------
    def status_as_of(self, conn, dataset_id: str, at: datetime) -> str | None:
        row = conn.execute(text("SELECT status FROM tr_archive_status WHERE dataset_id = :d AND at <= :at ORDER BY seq DESC LIMIT 1"), {"d": dataset_id, "at": iso_instant(at)}).first()
        return row[0] if row else None

    def datasets(self, *, kind: str | None = None, archive_as_of: datetime | None = None) -> list[dict]:
        """Datasets that existed, and were COMMITTED, at archive time ``archive_as_of`` (default: now)."""
        at = archive_as_of or self.clock()
        with self.read() as conn:
            rows = conn.execute(text("SELECT * FROM tr_archive_dataset WHERE (:k IS NULL OR kind = :k) AND created_at <= :at ORDER BY created_at, dataset_id"), {"k": kind, "at": iso_instant(at)}).mappings().all()
            out = []
            for row in rows:
                status = self.status_as_of(conn, row["dataset_id"], at)
                item = dict(row)
                item["status"] = status or "UNKNOWN"
                out.append(item)
        return out

    def current_status(self, dataset_id: str) -> str | None:
        with self.read() as conn:
            row = conn.execute(text("SELECT status FROM tr_archive_status WHERE dataset_id = :d ORDER BY seq DESC LIMIT 1"), {"d": dataset_id}).first()
        return row[0] if row else None

    def _verify_partition(self, dataset_id: str, part: dict) -> bytes:
        path = self.root / "partitions" / dataset_id / part["rel_path"]
        if path.resolve().parent != (self.root / "partitions" / dataset_id).resolve() or not path.is_file():
            raise ArchiveError("ARCHIVE_CORRUPT", 503, "missing partition")
        try:
            body = decompress(path.read_bytes())
        except OSError as exc:
            raise ArchiveError("ARCHIVE_CORRUPT", 503, "unreadable partition") from exc
        if sha(body) != part["sha256"] or body.count(b"\n") != part["row_count"]:
            raise ArchiveError("ARCHIVE_CORRUPT", 503, "hash or count mismatch")
        return body

    def verify(self, dataset_id: str) -> dict:
        """Read-only integrity report: catalogue manifest hash, every partition hash and row count, and the manifest file on disk."""
        with self.read() as conn:
            row = conn.execute(text("SELECT * FROM tr_archive_dataset WHERE dataset_id = :d"), {"d": dataset_id}).mappings().first()
            parts = [dict(p) for p in conn.execute(text("SELECT * FROM tr_archive_partition WHERE dataset_id = :d ORDER BY partition_key"), {"d": dataset_id}).mappings()]
        if row is None:
            raise ArchiveError("DATASET_NOT_FOUND", 404)
        problems = []
        manifest = json.loads(row["manifest_json"])
        if digest_json(manifest) != row["manifest_hash"]:
            problems.append("CATALOGUE_MANIFEST_HASH")
        if [(p["partition_key"], p["sha256"], p["row_count"]) for p in parts] != [(p["partition_key"], p["sha256"], p["row_count"]) for p in manifest["partitions"]]:
            problems.append("PARTITION_LIST_MISMATCH")
        for p in parts:
            try:
                self._verify_partition(dataset_id, p)
            except ArchiveError as exc:
                problems.append(exc.detail or exc.code)
        directory = self.root / "partitions" / dataset_id
        if directory.is_dir() and {p.name for p in directory.iterdir()} != {p["rel_path"] for p in parts} | {"manifest.json"}:
            problems.append("UNEXPECTED_FILES_IN_DATASET_DIRECTORY")
        on_disk = self.root / "partitions" / dataset_id / "manifest.json"
        try:
            disk = json.loads(on_disk.read_text())
            disk_hash = disk.pop("manifest_hash", None)
            if digest_json(disk) != row["manifest_hash"] or disk_hash != row["manifest_hash"]:
                problems.append("MANIFEST_FILE_MISMATCH")
        except (OSError, ValueError):
            problems.append("MANIFEST_FILE_MISSING")
        return {"dataset_id": dataset_id, "ok": not problems, "problems": problems, "manifest_hash": row["manifest_hash"], "content_hash": row["content_hash"], "partitions": len(parts)}

    def load_records(self, dataset_id: str) -> list[dict]:
        """Verified records of one COMMITTED dataset. Any hash or count mismatch fails the whole read: a partly corrupt dataset is never partly used."""
        integrity = self.verify(dataset_id)
        if not integrity["ok"]:
            raise ArchiveError("ARCHIVE_CORRUPT", 503, ", ".join(integrity["problems"]))
        with self.read() as conn:
            parts = [dict(p) for p in conn.execute(text("SELECT * FROM tr_archive_partition WHERE dataset_id = :d ORDER BY partition_key"), {"d": dataset_id}).mappings()]
            row = conn.execute(text("SELECT manifest_json, manifest_hash FROM tr_archive_dataset WHERE dataset_id = :d"), {"d": dataset_id}).first()
        if row is None:
            raise ArchiveError("DATASET_NOT_FOUND", 404)
        if digest_json(json.loads(row[0])) != row[1]:
            raise ArchiveError("ARCHIVE_CORRUPT", 503, "catalogue manifest")
        records = []
        for part in parts:
            body = self._verify_partition(dataset_id, part)
            for line in body.splitlines():
                records.append(json.loads(line))
        return records

    # ---- lifecycle ---------------------------------------------------------------------------------------------------------
    def rollback(self, dataset_id: str, reason: str) -> None:
        """Logical rollback: the dataset stops being used from now on; bytes, rows and the history of its use stay."""
        with self.write() as conn:
            current = conn.execute(text("SELECT status FROM tr_archive_status WHERE dataset_id = :d ORDER BY seq DESC LIMIT 1"), {"d": dataset_id}).scalar()
            if current is None:
                raise ArchiveError("DATASET_NOT_FOUND", 404)
            if current == "COMMITTED":
                conn.execute(text("INSERT INTO tr_archive_status (dataset_id, status, at, reason) VALUES (:d, 'ROLLED_BACK', :at, :r)"), {"d": dataset_id, "at": iso_instant(self.clock()), "r": reason[:200]})
                self._audit(conn, "DATASET_ROLLED_BACK", {"dataset_id": dataset_id, "reason": reason[:200]})

    def mark_corrupt(self, dataset_id: str, reason: str) -> None:
        with self.write() as conn:
            conn.execute(text("INSERT INTO tr_archive_status (dataset_id, status, at, reason) VALUES (:d, 'CORRUPT', :at, :r)"), {"d": dataset_id, "at": iso_instant(self.clock()), "r": reason[:200]})
            self._audit(conn, "DATASET_MARKED_CORRUPT", {"dataset_id": dataset_id, "reason": reason[:200]})

    def recover(self) -> dict:
        """After an interruption: staging leftovers (never committed) are removed; directories with no catalogue row are quarantined, not deleted;
        committed datasets that no longer verify are marked CORRUPT. Re-running changes nothing further."""
        with self._exclusive():
            return self._recover_locked()

    def _recover_locked(self) -> dict:
        removed, quarantined, corrupt = [], [], []
        for entry in sorted((self.root / "staging").glob("*")):
            shutil.rmtree(entry, ignore_errors=True) if entry.is_dir() else entry.unlink(missing_ok=True)
            removed.append(entry.name)
        with self.read() as conn:
            known = {r[0] for r in conn.execute(text("SELECT dataset_id FROM tr_archive_dataset"))}
        for entry in sorted((self.root / "partitions").glob("*")):
            if entry.name not in known:
                target = self.root / "quarantine" / f"{entry.name}.{uuid.uuid4().hex[:8]}"
                shutil.move(str(entry), str(target))
                quarantined.append(entry.name)
        for dataset_id in sorted(known):
            if self.current_status(dataset_id) == "COMMITTED" and not self.verify(dataset_id)["ok"]:
                self.mark_corrupt(dataset_id, "RECOVERY_VERIFY_FAILED")
                corrupt.append(dataset_id)
        with self.write() as conn:
            if removed or quarantined or corrupt:
                self._audit(conn, "RECOVERY", {"staging_removed": len(removed), "quarantined": quarantined, "corrupt": corrupt})
        return {"staging_removed": removed, "quarantined": quarantined, "marked_corrupt": corrupt}


def configured_archive() -> ArchiveStore:
    if os.getenv("TR_REPLAY_FIXTURE_MODE") != "1":
        raise ArchiveError("REPLAY_DISABLED", 403)
    db, root = os.getenv("TR_ARCHIVE_DB_PATH"), os.getenv("TR_ARCHIVE_ROOT")
    for value in (db, root):
        if not value or not Path(value).is_absolute() or any(p.casefold() in ("public", "static") for p in Path(value).resolve().parts):
            raise ArchiveError("ARCHIVE_UNCONFIGURED", 503)
    if not Path(db).exists() or not Path(root).is_dir():
        raise ArchiveError("ARCHIVE_UNAVAILABLE", 503)
    return ArchiveStore(create_engine(f"sqlite:///{db}", poolclass=NullPool, connect_args={"timeout": 5}), Path(root))
