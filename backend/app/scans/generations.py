"""Explicit, additive generation store with complete accounting and atomic CAS publication.

This store is for synthetic/disposable P03 work only. The v1 scanner, public
snapshot exporter and real providers are not connected to it. No schema is
created on application startup.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
from uuid import uuid4

from sqlalchemy import (Column, Date, Integer, LargeBinary, MetaData, String, Table, Text,
                        inspect, select, update, insert)
from app.scans.rights import MODES as RIGHTS_MODES, SYNTHETIC as _SYNTHETIC, rights_allowed
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError

SCHEMA_VERSION = "P03_FIXTURE_V1"
POLICY_VERSION = "FIXTURE_COMPLETE_NO_PROVIDER_ERRORS_V1"
DISPOSITIONS = {"VALID", "INELIGIBLE", "MISSING_SOURCE", "PROVIDER_ERROR", "QUARANTINED", "EXCLUDED_BY_POLICY"}
FACTOR_STATES = {"VALID", "MISSING", "INSUFFICIENT", "STALE", "ERROR"}
TERMINAL = {"PUBLISHED", "FAILED", "CANCELLED", "REJECTED"}
TRANSITIONS = {
    "CREATED": {"INGESTING", "FAILED", "CANCELLED"},
    "INGESTING": {"CALCULATING", "FAILED", "CANCELLED"},
    "CALCULATING": {"STAGING", "FAILED", "CANCELLED"},
    "STAGING": {"VALIDATING", "REJECTED", "FAILED", "CANCELLED"},
    "VALIDATING": {"PUBLISHED", "REJECTED", "FAILED"},
}

metadata = MetaData()
schema_state = Table("tr_scan_schema_state", metadata,
    Column("version", String, primary_key=True), Column("active", Integer, nullable=False))
runs = Table("tr_scan_run", metadata,
    Column("scan_run_id", String, primary_key=True),
    Column("intent_key", String, unique=True, nullable=False),
    Column("intent_digest", String, nullable=False),
    Column("attempt_id", String, nullable=False),
    Column("parent_run_id", String),
    Column("owner_id", String, nullable=False),
    Column("universe_revision_id", String, nullable=False),
    Column("session_date", Date, nullable=False),
    Column("expected_json", Text, nullable=False),
    Column("provider_vintages_json", Text, nullable=False),
    Column("method_version", String, nullable=False),
    Column("created_at", String, nullable=False),
    Column("finished_at", String),
    Column("state", String, nullable=False),
    Column("failure_reason", String),
    Column("data_digest", String))
members = Table("tr_scan_member", metadata,
    Column("scan_run_id", String, primary_key=True), Column("listing_id", String, primary_key=True),
    Column("disposition", String, nullable=False), Column("reason_code", String, nullable=False),
    Column("source_refs_json", Text, nullable=False))
factors = Table("tr_scan_factor", metadata,
    Column("scan_run_id", String, primary_key=True), Column("listing_id", String, primary_key=True),
    Column("factor_id", String, primary_key=True), Column("state", String, nullable=False))
payloads = Table("tr_scan_payload", metadata,
    Column("scan_run_id", String, primary_key=True), Column("listing_id", String, primary_key=True),
    Column("payload_json", Text, nullable=False), Column("sha256", String, nullable=False))
artifacts = Table("tr_scan_artifact", metadata,
    Column("scan_run_id", String, primary_key=True), Column("path", String, primary_key=True),
    Column("sha256", String, nullable=False), Column("size", Integer, nullable=False),
    Column("rights_class", String, nullable=False), Column("content", LargeBinary, nullable=False))
manifests = Table("tr_scan_manifest", metadata,
    Column("scan_run_id", String, primary_key=True), Column("payload_json", Text, nullable=False),
    Column("sha256", String, nullable=False))
active_pointer = Table("tr_active_generation", metadata,
    Column("singleton", Integer, primary_key=True), Column("pointer_version", Integer, nullable=False),
    Column("scan_run_id", String), Column("manifest_digest", String), Column("published_at", String))
publications = Table("tr_generation_publication", metadata,
    Column("scan_run_id", String, primary_key=True), Column("pointer_version", Integer, nullable=False),
    Column("manifest_digest", String, nullable=False), Column("published_at", String, nullable=False),
    Column("receipt_sha256", String, nullable=False))
publication_intents = Table("tr_generation_publication_intent", metadata,
    Column("scan_run_id", String, primary_key=True), Column("pointer_version", Integer, nullable=False),
    Column("manifest_digest", String, nullable=False), Column("provisional_at", String, nullable=False))


class GenerationError(ValueError):
    """An immutable-generation invariant or publication gate failed."""


class GenerationRightsError(GenerationError):
    """Stored rights metadata no longer permits use; distinct from corruption."""


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: bytes | str) -> str:
    return sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class GenerationPin:
    pointer_version: int
    scan_run_id: str | None
    manifest_digest: str | None


class GenerationStore:
    def __init__(self, engine: Engine, private_root: Path, *, clock=_utc_now, rights_mode: str = _SYNTHETIC):
        if not private_root.is_absolute() or "public" in private_root.resolve().parts:
            raise ValueError("private absolute artifact root required")
        if rights_mode not in RIGHTS_MODES or not rights_allowed(rights_mode):
            raise ValueError("rights mode not permitted in this process")
        self.rights_mode = rights_mode
        self.engine = engine
        self.private_root = private_root
        self.clock = clock

    def _timestamp(self) -> str:
        value = self.clock()
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise GenerationError("publication clock must return an aware datetime")
        return value.astimezone(timezone.utc).isoformat()

    def upgrade(self) -> None:
        """Run explicitly against a selected disposable database only."""
        metadata.create_all(self.engine, checkfirst=True)
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            # Publication evidence is additive. Existing PUBLISHED runs are deliberately
            # not backfilled because their original publication instant is unproven.
            conn.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS tr_publication_no_update BEFORE UPDATE ON tr_generation_publication BEGIN SELECT RAISE(ABORT, 'P03 publication receipts are append-only'); END")
            conn.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS tr_publication_no_delete BEFORE DELETE ON tr_generation_publication BEGIN SELECT RAISE(ABORT, 'P03 publication receipts are append-only'); END")
            conn.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS tr_publication_no_replace BEFORE INSERT ON tr_generation_publication WHEN EXISTS (SELECT 1 FROM tr_generation_publication WHERE scan_run_id=NEW.scan_run_id) BEGIN SELECT RAISE(ABORT, 'P03 publication receipt already exists'); END")
            conn.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS tr_publication_intent_no_update BEFORE UPDATE ON tr_generation_publication_intent BEGIN SELECT RAISE(ABORT, 'P03 publication intents are append-only'); END")
            conn.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS tr_publication_intent_no_delete BEFORE DELETE ON tr_generation_publication_intent BEGIN SELECT RAISE(ABORT, 'P03 publication intents are append-only'); END")
            conn.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS tr_publication_intent_no_replace BEFORE INSERT ON tr_generation_publication_intent WHEN EXISTS (SELECT 1 FROM tr_generation_publication_intent WHERE scan_run_id=NEW.scan_run_id) BEGIN SELECT RAISE(ABORT, 'P03 publication intent already exists'); END")
            if conn.execute(select(schema_state.c.version).where(schema_state.c.version == SCHEMA_VERSION)).first() is None:
                conn.execute(insert(schema_state).values(version=SCHEMA_VERSION, active=1))
            else:
                conn.execute(update(schema_state).where(schema_state.c.version == SCHEMA_VERSION).values(active=1))
            if conn.execute(select(active_pointer.c.singleton)).first() is None:
                conn.execute(insert(active_pointer).values(singleton=1, pointer_version=0,
                                                            scan_run_id=None, manifest_digest=None,
                                                            published_at=None))

    def downgrade(self) -> None:
        """Logical rollback retains run evidence and leaves v1 tables untouched."""
        if inspect(self.engine).has_table("tr_scan_schema_state"):
            with self.engine.begin() as conn:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                conn.execute(update(schema_state).where(schema_state.c.version == SCHEMA_VERSION).values(active=0))
                conn.execute(update(active_pointer).where(active_pointer.c.singleton == 1).values(
                    pointer_version=active_pointer.c.pointer_version + 1,
                    scan_run_id=None, manifest_digest=None, published_at=None))

    def is_active(self) -> bool:
        if not inspect(self.engine).has_table("tr_scan_schema_state"):
            return False
        with self.engine.connect() as conn:
            return conn.execute(select(schema_state.c.active).where(schema_state.c.version == SCHEMA_VERSION)).scalar() == 1

    def _require_active(self) -> None:
        if not self.is_active():
            raise GenerationError("P03 schema not explicitly active")

    def _run(self, conn, run_id: str) -> dict:
        row = conn.execute(select(runs).where(runs.c.scan_run_id == run_id)).mappings().first()
        if row is None:
            raise GenerationError("unknown scan run")
        return dict(row)

    def create_run(self, *, idempotency_key: str, owner_id: str, universe_revision_id: str,
                   session_date: date, expected_listings: tuple[str, ...],
                   provider_vintages: dict[str, str], method_version: str = "legacy_v1",
                   parent_run_id: str | None = None) -> str:
        self._require_active()
        if not all((idempotency_key, owner_id, universe_revision_id, method_version)):
            raise GenerationError("complete run intent required")
        if len(expected_listings) != len(set(expected_listings)) or any(not x for x in expected_listings):
            raise GenerationError("duplicate or blank expected listing")
        if method_version != "legacy_v1":
            raise GenerationError("unapproved method version")
        expected = tuple(sorted(expected_listings))
        intent = _json({"universe_revision_id": universe_revision_id, "session_date": session_date.isoformat(),
                        "expected": expected, "provider_vintages": provider_vintages,
                        "method_version": method_version, "parent_run_id": parent_run_id})
        intent_digest = _digest(intent)
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            existing = conn.execute(select(runs.c.scan_run_id, runs.c.intent_digest).where(
                runs.c.intent_key == idempotency_key)).first()
            if existing:
                if existing.intent_digest != intent_digest:
                    raise GenerationError("idempotency key reused for different intent")
                return existing.scan_run_id
            if parent_run_id is not None:
                parent = self._run(conn, parent_run_id)
                if parent["state"] not in TERMINAL:
                    raise GenerationError("retry parent must be terminal")
            run_id = uuid4().hex
            conn.execute(insert(runs).values(scan_run_id=run_id, intent_key=idempotency_key,
                intent_digest=intent_digest, attempt_id=uuid4().hex, parent_run_id=parent_run_id,
                owner_id=owner_id, universe_revision_id=universe_revision_id,
                session_date=session_date, expected_json=_json(expected),
                provider_vintages_json=_json(provider_vintages), method_version=method_version,
                created_at=self._timestamp(), finished_at=None, state="CREATED", failure_reason=None,
                data_digest=None))
        return run_id

    def transition(self, run_id: str, owner_id: str, target: str, *, reason: str | None = None) -> None:
        self._require_active()
        if target in {"VALIDATING", "PUBLISHED"}:
            raise GenerationError("validation and publication require dedicated guarded operations")
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            run = self._run(conn, run_id)
            if run["owner_id"] != owner_id:
                raise GenerationError("stale or foreign run owner")
            if target not in TRANSITIONS.get(run["state"], set()):
                raise GenerationError(f"illegal state transition {run['state']} -> {target}")
            if target in {"FAILED", "CANCELLED", "REJECTED"} and not reason:
                raise GenerationError("terminal failure reason required")
            changed = conn.execute(update(runs).where(runs.c.scan_run_id == run_id,
                runs.c.state == run["state"]).values(state=target, failure_reason=reason,
                finished_at=self._timestamp() if target in TERMINAL else None))
            if changed.rowcount != 1:
                raise GenerationError("concurrent state change")

    def _stage_guard(self, conn, run_id: str, owner_id: str, states: set[str]) -> dict:
        run = self._run(conn, run_id)
        if run["owner_id"] != owner_id or run["state"] not in states:
            raise GenerationError("run owner or stage state invalid")
        return run

    def record_member(self, run_id: str, owner_id: str, listing_id: str,
                      disposition: str, reason_code: str, source_refs: tuple[str, ...] = ()) -> None:
        self._require_active()
        if disposition not in DISPOSITIONS or not reason_code:
            raise GenerationError("member disposition and reason required")
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            run = self._stage_guard(conn, run_id, owner_id, {"CALCULATING", "STAGING"})
            if listing_id not in json.loads(run["expected_json"]):
                raise GenerationError("member not in expected universe")
            try:
                conn.execute(insert(members).values(scan_run_id=run_id, listing_id=listing_id,
                    disposition=disposition, reason_code=reason_code,
                    source_refs_json=_json(source_refs)))
            except IntegrityError as exc:
                raise GenerationError("duplicate member disposition") from exc

    def record_factor(self, run_id: str, owner_id: str, listing_id: str,
                      factor_id: str, state: str) -> None:
        self._require_active()
        if state not in FACTOR_STATES or not factor_id:
            raise GenerationError("factor state and ID required")
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            run = self._stage_guard(conn, run_id, owner_id, {"CALCULATING", "STAGING"})
            if listing_id not in json.loads(run["expected_json"]):
                raise GenerationError("factor listing not expected")
            try:
                conn.execute(insert(factors).values(scan_run_id=run_id, listing_id=listing_id,
                    factor_id=factor_id, state=state))
            except IntegrityError as exc:
                raise GenerationError("duplicate factor state") from exc

    def stage_payload(self, run_id: str, owner_id: str, listing_id: str, value: dict) -> None:
        self._require_active()
        if value.get("listing_id") != listing_id or value.get("rights_mode") != self.rights_mode:
            raise GenerationError("payload identity or fixture rights invalid")
        raw = _json(value)
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            run = self._stage_guard(conn, run_id, owner_id, {"STAGING"})
            if listing_id not in json.loads(run["expected_json"]):
                raise GenerationError("payload listing not expected")
            try:
                conn.execute(insert(payloads).values(scan_run_id=run_id, listing_id=listing_id,
                    payload_json=raw, sha256=_digest(raw)))
            except IntegrityError as exc:
                raise GenerationError("duplicate staged payload") from exc

    def stage_artifact(self, run_id: str, owner_id: str, relative_path: str,
                       content: bytes, *, rights_class: str | None = None) -> None:
        self._require_active()
        rights_class = rights_class or self.rights_mode
        path = PurePosixPath(relative_path)
        if (rights_class != self.rights_mode or path.is_absolute() or ".." in path.parts
                or not relative_path or relative_path.startswith(".") or "\\" in relative_path
                or relative_path == "manifest.json"):
            raise GenerationError("artifact path or rights not allowed")
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            self._stage_guard(conn, run_id, owner_id, {"STAGING"})
            target = self.private_root / run_id / relative_path
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.resolve().is_relative_to(self.private_root.resolve()):
                raise GenerationError("artifact path escapes private root")
            try:
                with target.open("xb") as file:
                    file.write(content)
                conn.execute(insert(artifacts).values(scan_run_id=run_id, path=relative_path,
                    sha256=_digest(content), size=len(content), rights_class=rights_class,
                    content=content))
            except (FileExistsError, IntegrityError) as exc:
                raise GenerationError("duplicate staged artifact") from exc

    def _verified_artifacts(self, conn, run_id: str) -> list[dict]:
        result = []
        rows = conn.execute(select(artifacts).where(artifacts.c.scan_run_id == run_id)).mappings().all()
        if not rows:
            raise GenerationError("at least one run-scoped artifact required")
        for row in rows:
            path = self.private_root / run_id / row["path"]
            # Rights are evaluated before any file or integrity check so a
            # revocation is never reported as (and cached over as) a transient
            # integrity failure.
            if not rights_allowed(row["rights_class"]):
                raise GenerationRightsError("artifact rights no longer permit use")
            if not path.is_file():
                raise GenerationError("manifest artifact missing")
            content = path.read_bytes()
            if len(content) != row["size"] or _digest(content) != row["sha256"] or _digest(row["content"]) != row["sha256"]:
                raise GenerationError("artifact checksum mismatch")
            result.append({"path": row["path"], "sha256": row["sha256"], "size": row["size"],
                           "rights_class": row["rights_class"]})
        return sorted(result, key=lambda item: item["path"])

    def _verified_payloads(self, conn, run_id: str) -> list[dict]:
        rows = conn.execute(select(payloads).where(payloads.c.scan_run_id == run_id)).mappings().all()
        for row in rows:
            if _digest(row["payload_json"]) != row["sha256"]:
                raise GenerationError("payload checksum mismatch")
        return rows

    def validate(self, run_id: str, owner_id: str) -> dict:
        """Reject incomplete or corrupt fixture generations; never move active pointer."""
        self._require_active()
        try:
            with self.engine.begin() as conn:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                run = self._stage_guard(conn, run_id, owner_id, {"STAGING"})
                expected = set(json.loads(run["expected_json"]))
                rows = conn.execute(select(members).where(members.c.scan_run_id == run_id)).mappings().all()
                dispositions = {row["listing_id"]: row["disposition"] for row in rows}
                if len(rows) != len(expected) or set(dispositions) != expected:
                    raise GenerationError("incomplete member accounting")
                failures = {"MISSING_SOURCE", "PROVIDER_ERROR", "QUARANTINED"}
                if any(state in failures for state in dispositions.values()):
                    raise GenerationError("fixture publication policy rejects source/processing failures")
                staged = self._verified_payloads(conn, run_id)
                if any(json.loads(row["payload_json"]).get("rights_mode") != self.rights_mode for row in staged):
                    raise GenerationError("payload rights differ from the generation rights")       # one generation, one rights mode: no mixing
                valid = {listing for listing, state in dispositions.items() if state == "VALID"}
                if {row["listing_id"] for row in staged} != valid:
                    raise GenerationError("valid member payload count mismatch")
                artifact_rows = self._verified_artifacts(conn, run_id)
                if any(a["rights_class"] != self.rights_mode for a in artifact_rows):
                    raise GenerationError("artifact rights differ from the generation rights")
                factor_rows = conn.execute(select(factors).where(factors.c.scan_run_id == run_id)).mappings().all()
                factor_counts: dict[str, dict[str, int]] = {}
                for row in factor_rows:
                    factor_counts.setdefault(row["factor_id"], {}).setdefault(row["state"], 0)
                    factor_counts[row["factor_id"]][row["state"]] += 1
                counts = {state: sum(1 for actual in dispositions.values() if actual == state)
                          for state in sorted(DISPOSITIONS)}
                manifest = {"schema_version": SCHEMA_VERSION, "scan_run_id": run_id,
                    "universe_revision_id": run["universe_revision_id"],
                    "session_date": run["session_date"].isoformat() if isinstance(run["session_date"], date) else run["session_date"],
                    "method_version": run["method_version"], "provider_vintages": json.loads(run["provider_vintages_json"]),
                    "created_at": run["created_at"], "published_at": None,
                    "expected_count": len(expected),
                    "accounted_count": len(rows), "eligible_count": len(valid),
                    "failure_count": sum(counts[state] for state in failures),
                    "dispositions": counts, "factor_coverage": factor_counts,
                    "payload_count": len(staged),
                    "payloads": sorted([{"listing_id": row["listing_id"], "sha256": row["sha256"]}
                                        for row in staged], key=lambda item: item["listing_id"]),
                    "artifacts": artifact_rows,
                    "rights_mode": self.rights_mode, "policy_version": POLICY_VERSION}
                raw = _json(manifest)
                manifest_path = self.private_root / run_id / "manifest.json"
                try:
                    with manifest_path.open("xb") as file:
                        file.write(raw.encode())
                except OSError as exc:
                    raise GenerationError("run-scoped manifest write failed") from exc
                conn.execute(insert(manifests).values(scan_run_id=run_id, payload_json=raw, sha256=_digest(raw)))
                conn.execute(update(runs).where(runs.c.scan_run_id == run_id, runs.c.state == "STAGING").values(
                    state="VALIDATING", data_digest=_digest(raw)))
                return manifest
        except (GenerationError, IntegrityError) as exc:
            with self.engine.begin() as conn:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                conn.execute(update(runs).where(runs.c.scan_run_id == run_id,
                    runs.c.owner_id == owner_id, runs.c.state == "STAGING").values(
                    state="REJECTED", failure_reason=str(exc)[:300], finished_at=self._timestamp()))
            raise GenerationError(str(exc)) from exc

    def pin(self) -> GenerationPin:
        if not self.is_active():
            return GenerationPin(0, None, None)
        with self.engine.connect() as conn:
            row = conn.execute(select(active_pointer).where(active_pointer.c.singleton == 1)).mappings().one()
        return GenerationPin(row["pointer_version"], row["scan_run_id"], row["manifest_digest"])

    def publish(self, run_id: str, owner_id: str, *, expected_pointer_version: int) -> GenerationPin:
        """One SQLite transaction validates the manifest and swaps the pointer by CAS."""
        self._require_active()
        try:
            with self.engine.begin() as conn:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                run = self._stage_guard(conn, run_id, owner_id, {"VALIDATING"})
                record = conn.execute(select(manifests).where(manifests.c.scan_run_id == run_id)).mappings().one()
                if _digest(record["payload_json"]) != record["sha256"] or run["data_digest"] != record["sha256"]:
                    raise GenerationError("manifest digest mismatch")
                manifest_path = self.private_root / run_id / "manifest.json"
                if not manifest_path.is_file() or _digest(manifest_path.read_bytes()) != record["sha256"]:
                    raise GenerationError("manifest file missing or corrupt")
                manifest = json.loads(record["payload_json"])
                staged = self._verified_payloads(conn, run_id)
                staged_hashes = sorted([{"listing_id": row["listing_id"], "sha256": row["sha256"]}
                                       for row in staged], key=lambda item: item["listing_id"])
                if len(staged) != manifest["payload_count"] or staged_hashes != manifest["payloads"]:
                    raise GenerationError("manifest payload hash mismatch")
                if manifest["artifacts"] != self._verified_artifacts(conn, run_id):
                    raise GenerationError("manifest artifact mismatch")
                pointer = conn.execute(select(active_pointer).where(active_pointer.c.singleton == 1)).mappings().one()
                if pointer["pointer_version"] != expected_pointer_version:
                    raise GenerationError("stale pointer version; concurrent publisher won")
                # This is a provisional pointer timestamp. A trustworthy
                # availability receipt is sampled only after COMMIT returns.
                published_at = self._timestamp()
                if datetime.fromisoformat(published_at) < datetime.fromisoformat(run["created_at"]):
                    raise GenerationError("publication precedes run creation")
                if datetime.fromisoformat(published_at).date() < run["session_date"]:
                    raise GenerationError("publication precedes market session")
                changed = conn.execute(update(active_pointer).where(active_pointer.c.singleton == 1,
                    active_pointer.c.pointer_version == expected_pointer_version).values(
                    pointer_version=expected_pointer_version + 1, scan_run_id=run_id,
                    manifest_digest=record["sha256"], published_at=published_at))
                if changed.rowcount != 1:
                    raise GenerationError("concurrent pointer swap")
                conn.execute(insert(publication_intents).values(scan_run_id=run_id,
                    pointer_version=expected_pointer_version + 1, manifest_digest=record["sha256"], provisional_at=published_at))
                conn.execute(update(runs).where(runs.c.scan_run_id == run_id,
                    runs.c.state == "VALIDATING").values(state="PUBLISHED", finished_at=published_at))
            # This second transaction attests a conservative availability time.
            # A crash here leaves an immutable intent for explicit recovery.
            self.finalize_publication(run_id)
            return GenerationPin(expected_pointer_version + 1, run_id, record["sha256"])
        except OperationalError as exc:
            raise GenerationError("concurrent publisher or database write failure") from exc

    def finalize_publication(self, run_id: str) -> dict:
        """Explicitly attest a committed publication at the current time; never backdate it."""
        self._require_active()
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            intent = conn.execute(select(publication_intents).where(publication_intents.c.scan_run_id == run_id)).mappings().first()
            existing = conn.execute(select(publications).where(publications.c.scan_run_id == run_id)).mappings().first()
            run = conn.execute(select(runs).where(runs.c.scan_run_id == run_id)).mappings().first()
            if intent is None or run is None or run["state"] != "PUBLISHED" or run["data_digest"] != intent["manifest_digest"] or run["finished_at"] != intent["provisional_at"]:
                raise GenerationError("no verified committed publication intent")
            if existing is None:
                verified_at = self._timestamp()
                if datetime.fromisoformat(verified_at) < datetime.fromisoformat(intent["provisional_at"]):
                    raise GenerationError("publication clock moved backwards before availability attestation")
                body = {"scan_run_id": run_id, "pointer_version": intent["pointer_version"],
                    "manifest_digest": intent["manifest_digest"], "published_at": verified_at}
                conn.execute(insert(publications).values(**body, receipt_sha256=_digest(_json(body))))
        return self.publication_receipt(run_id)

    def read_pinned(self, pin: GenerationPin) -> dict:
        """All rows come from one pinned run; never resolve latest per ticker/date."""
        if pin.scan_run_id is None or not self.is_active():
            return {"status": "LEGACY_UNVERIFIED", "scan_run_id": None, "items": []}
        evidence = self.publication_evidence(pin)
        return {"status": "PUBLISHED_FIXTURE", "scan_run_id": pin.scan_run_id,
                "pointer_version": pin.pointer_version, "manifest": evidence["manifest"], "publication": evidence,
                "items": evidence["items"]}

    def publication_evidence(self, pin: GenerationPin) -> dict:
        """Verify a historical pin against its append-only original publication receipt."""
        if pin.scan_run_id is None or pin.manifest_digest is None:
            raise GenerationError("original publication evidence unavailable")
        receipt = self.publication_receipt(pin.scan_run_id)
        # Legacy read APIs identify a pinned run by run id and manifest digest
        # and pass pointer_version=0. The receipt supplies its original version.
        if (receipt["manifest_digest"] != pin.manifest_digest
                or (pin.pointer_version != 0 and receipt["pointer_version"] != pin.pointer_version)):
            raise GenerationError("publication receipt does not match generation pin")
        # Re-read every archived P03 object through its normal verifier before exporting evidence.
        base = self._read_pinned_without_receipt(pin)
        if base["manifest"] != receipt["manifest"]:
            raise GenerationError("publication evidence manifest mismatch")
        receipt["items"] = base["items"]
        return receipt

    def _read_pinned_without_receipt(self, pin: GenerationPin) -> dict:
        """Internal payload verification used by publication_evidence without recursion."""
        with self.engine.connect() as conn:
            record = conn.execute(select(manifests).where(manifests.c.scan_run_id == pin.scan_run_id)).mappings().first()
            run = self._run(conn, pin.scan_run_id)
            if record is None or run["state"] != "PUBLISHED" or record["sha256"] != pin.manifest_digest or _digest(record["payload_json"]) != pin.manifest_digest:
                raise GenerationError("pinned manifest invalid")
            manifest_path = self.private_root / pin.scan_run_id / "manifest.json"
            if not manifest_path.is_file() or _digest(manifest_path.read_bytes()) != pin.manifest_digest:
                raise GenerationError("pinned manifest file invalid")
            manifest = json.loads(record["payload_json"])
            staged = conn.execute(select(payloads).where(payloads.c.scan_run_id == pin.scan_run_id)).mappings().all()
            staged_hashes = sorted([{"listing_id": row["listing_id"], "sha256": row["sha256"]}
                                   for row in staged], key=lambda item: item["listing_id"])
            if (len(staged) != manifest["payload_count"] or staged_hashes != manifest["payloads"]
                    or any(_digest(row["payload_json"]) != row["sha256"] for row in staged)):
                raise GenerationError("pinned payload integrity failure")
            if manifest["artifacts"] != self._verified_artifacts(conn, pin.scan_run_id):
                raise GenerationError("pinned artifact integrity failure")
        return {"manifest": manifest, "items": [json.loads(row["payload_json"]) for row in sorted(staged, key=lambda row: row["listing_id"])]}

    def publication_receipt(self, scan_run_id: str) -> dict:
        """Return original immutable publication evidence; never synthesize receipts for legacy runs."""
        if not self.is_active():
            raise GenerationError("P03 schema not explicitly active")
        with self.engine.connect() as conn:
            rec = conn.execute(select(publications).where(publications.c.scan_run_id == scan_run_id)).mappings().first()
            intent = conn.execute(select(publication_intents).where(publication_intents.c.scan_run_id == scan_run_id)).mappings().first()
            run = conn.execute(select(runs).where(runs.c.scan_run_id == scan_run_id)).mappings().first()
            manifest_row = conn.execute(select(manifests).where(manifests.c.scan_run_id == scan_run_id)).mappings().first()
        if rec is None or intent is None or run is None or manifest_row is None:
            raise GenerationError("original publication evidence unavailable")
        if (intent["pointer_version"] != rec["pointer_version"] or intent["manifest_digest"] != rec["manifest_digest"]
                or intent["provisional_at"] != run["finished_at"]):
            raise GenerationError("publication intent mismatch")
        receipt = {k: rec[k] for k in ("scan_run_id", "pointer_version", "manifest_digest", "published_at")}
        try:
            finished = datetime.fromisoformat(run["finished_at"])
            attested = datetime.fromisoformat(rec["published_at"])
            if finished.tzinfo is None or attested.tzinfo is None or finished > attested:
                raise ValueError("invalid publication ordering")
        except (TypeError, ValueError) as exc:
            raise GenerationError("publication receipt chronology invalid") from exc
        if (_digest(_json(receipt)) != rec["receipt_sha256"] or run["state"] != "PUBLISHED"
                or manifest_row["sha256"] != rec["manifest_digest"]
                or _digest(manifest_row["payload_json"]) != rec["manifest_digest"]):
            raise GenerationError("publication receipt integrity failure")
        manifest_path = self.private_root / scan_run_id / "manifest.json"
        if not manifest_path.is_file() or _digest(manifest_path.read_bytes()) != rec["manifest_digest"]:
            raise GenerationError("publication manifest file invalid")
        manifest = json.loads(manifest_row["payload_json"])
        if (manifest.get("scan_run_id") != scan_run_id or manifest.get("session_date") != run["session_date"].isoformat()
                or manifest.get("universe_revision_id") != run["universe_revision_id"]
                or manifest.get("method_version") != run["method_version"]):
            raise GenerationError("publication receipt identity mismatch")
        try:
            published = datetime.fromisoformat(rec["published_at"])
            created = datetime.fromisoformat(manifest["created_at"])
            if (published.tzinfo is None or created.tzinfo is None or published < created
                    or published.date() < run["session_date"]):
                raise ValueError("invalid publication chronology")
        except (TypeError, ValueError, KeyError) as exc:
            raise GenerationError("publication receipt chronology invalid") from exc
        return {**receipt, "receipt_sha256": rec["receipt_sha256"], "manifest": manifest}

    def status(self) -> dict:
        if not self.is_active():
            return {"mode": "UNCONFIGURED", "active": None, "in_progress": [], "rights_mode": self.rights_mode}
        pin = self.pin()
        with self.engine.connect() as conn:
            pointer = conn.execute(select(active_pointer).where(active_pointer.c.singleton == 1)).mappings().one()
            rows = conn.execute(select(runs.c.scan_run_id, runs.c.state).where(
                runs.c.state.not_in(TERMINAL))).all()
        return {"mode": self.rights_mode, "active": {"scan_run_id": pin.scan_run_id,
                 "pointer_version": pin.pointer_version, "published_at": pointer["published_at"]}
                 if pin.scan_run_id else None,
                 "in_progress": [{"scan_run_id": row.scan_run_id, "state": row.state} for row in rows],
                 "rights_mode": self.rights_mode}

    def recover_interrupted(self) -> int:
        """Explicit restart recovery: nonterminal attempts fail; pointer is untouched."""
        self._require_active()
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            changed = conn.execute(update(runs).where(runs.c.state.not_in(TERMINAL)).values(
                state="FAILED", failure_reason="INTERRUPTED_RESTART", finished_at=self._timestamp()))
        return changed.rowcount or 0
