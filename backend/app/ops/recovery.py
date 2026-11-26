"""Local, fixture-only P20 backup and inactive-epoch restore.

No runtime path is changed here.  An operator must independently drain writers,
retain the authority head outside the backup/workspace, and inspect the staged
epoch before any separately authorized activation.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import tempfile
import time
import uuid

from .config import load_fixture
from .recovery_contracts import (
    AUTHORITY_SCHEMA, BACKUP_SCHEMA, FIXTURE_SCHEMA, MAX_MANIFEST_BYTES,
    MAX_MEMBER_BYTES, MAX_MEMBERS, MAX_TOTAL_BYTES, RecoveryError,
)


# Every configured path is an existing contract. Optional stores are included
# only when configured; an absent configured store is recorded as absent.
STORE_PATHS = {
    "SQLITE_DB_PATH": ("sqlite", True),
    "TR_SERVING_DB_PATH": ("sqlite", False),
    "TR_SERVING_PRIVATE_ROOT": ("tree", False),
    "TR_OPS_SNAPSHOT_ROOT": ("tree", False),
    "TR_SCAN_PRIVATE_ROOT": ("tree", True),
    "TR_CONTEXT_DB_PATH": ("sqlite", True),
    "TR_CONTEXT_BLOB_ROOT": ("tree", True),
    "TR_MONITOR_DB_PATH": ("sqlite", True),
    "TR_ARCHIVE_DB_PATH": ("sqlite", True),
    "TR_ARCHIVE_ROOT": ("tree", True),
    "TR_LAB_DB_PATH": ("sqlite", True),
    "TR_CANDIDATE_OPS_DB_PATH": ("sqlite", True),
    "TR_ASSISTANT_DB_PATH": ("sqlite", True),
    "P20_JOB_LEDGER": ("sqlite", True),
}
CHECKPOINT_STORES = {"TR_LAB_DB_PATH", "TR_CANDIDATE_OPS_DB_PATH"}
SQLITE_COPY_DEADLINE_SECONDS = 30.0
LOCK_DEADLINE_SECONDS = 5.0


def _canonical(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_tree_dirs(root: Path) -> None:
    for base, dirs, _ in os.walk(root, topdown=False, followlinks=False):
        if any((Path(base) / name).is_symlink() for name in dirs):
            raise RecoveryError("symlink staging directory")
        _fsync_dir(Path(base))


def _atomic_json(path: Path, obj: object) -> None:
    fd, name = tempfile.mkstemp(prefix=".recovery-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(_canonical(obj))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        _fsync_dir(path.parent)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _read_json(path: Path, limit: int = MAX_MANIFEST_BYTES) -> dict:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as exc:
        raise RecoveryError("unreadable metadata") from exc
    try:
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode) or os.fstat(fd).st_size > limit:
            raise RecoveryError("invalid metadata file")
        raw = os.read(fd, limit + 1)
        if len(raw) > limit:
            raise RecoveryError("oversize metadata")
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise RecoveryError("invalid metadata shape")
        return value
    except (OSError, ValueError, TypeError) as exc:
        raise RecoveryError("unreadable metadata") from exc
    finally:
        os.close(fd)


def _regular(path: Path) -> bool:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(mode):
        raise RecoveryError("nonregular member or symlink")
    return True


def _safe_tree(root: Path) -> list[Path]:
    if root.is_symlink():
        raise RecoveryError("symlink root")
    if not root.exists():
        return []
    if not root.is_dir():
        raise RecoveryError("tree root is not a directory")
    out: list[Path] = []
    def walk_error(exc: OSError):
        raise RecoveryError("unreadable tree") from exc

    for base, dirs, files in os.walk(root, followlinks=False, onerror=walk_error):
        for name in dirs:
            p = Path(base) / name
            if p.is_symlink() or not p.is_dir():
                raise RecoveryError("unsafe directory")
        for name in files:
            p = Path(base) / name
            if not _regular(p):
                raise RecoveryError("unsafe file")
            out.append(p)
            if len(out) > MAX_MEMBERS:
                raise RecoveryError("member limit")
    return sorted(out)


def _file_digest(path: Path) -> tuple[str, int]:
    size = path.stat().st_size
    if size > MAX_MEMBER_BYTES:
        raise RecoveryError("member size limit")
    digest = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        while chunk := os.read(fd, 1024 * 1024):
            digest.update(chunk)
    finally:
        os.close(fd)
    if path.stat().st_size != size:
        raise RecoveryError("file changed during read")
    return digest.hexdigest(), size


def _copy_regular(source: Path, destination: Path) -> None:
    if not _regular(source):
        raise RecoveryError("source member missing")
    src_fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        if os.fstat(src_fd).st_size > MAX_MEMBER_BYTES:
            raise RecoveryError("member size limit")
        dst_fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except BaseException:
        os.close(src_fd)
        raise
    try:
        with os.fdopen(src_fd, "rb") as src, os.fdopen(dst_fd, "wb") as dst:
            src_fd = dst_fd = -1
            copied = 0
            while chunk := src.read(1024 * 1024):
                copied += len(chunk)
                if copied > MAX_MEMBER_BYTES:
                    raise RecoveryError("member size limit")
                dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
    finally:
        if src_fd >= 0:
            os.close(src_fd)
        if dst_fd >= 0:
            os.close(dst_fd)


def _sqlite_copy(source: Path, destination: Path) -> None:
    deadline = time.monotonic() + SQLITE_COPY_DEADLINE_SECONDS
    def progress(status, remaining, total):
        if time.monotonic() >= deadline:
            raise RecoveryError("sqlite backup deadline exceeded")
    if not _regular(source):
        raise RecoveryError("configured sqlite store missing")
    if source.stat().st_size > MAX_MEMBER_BYTES:
        raise RecoveryError("sqlite size limit")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # SQLite's online backup includes committed WAL content in one database
    # snapshot.  It intentionally does not copy -wal or -shm files.
    uri = source.as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=min(.1, SQLITE_COPY_DEADLINE_SECONDS)) as src:
        with sqlite3.connect(destination) as dst:
            src.backup(dst, pages=256, sleep=0.02, progress=progress)
            result = dst.execute("PRAGMA integrity_check").fetchone()
            if result != ("ok",):
                raise RecoveryError("sqlite integrity failure")
            # The source may use WAL. Freeze the destination into one standalone
            # SQLite file so sidecars can never become unmanifested members.
            dst.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            dst.execute("PRAGMA journal_mode=DELETE")
    os.chmod(destination, 0o600)
    if destination.stat().st_size > MAX_MEMBER_BYTES:
        raise RecoveryError("sqlite backup size limit")
    with destination.open("rb") as stream:
        os.fsync(stream.fileno())


def _sqlite_logical_digest(path: Path) -> str:
    if not _regular(path):
        raise RecoveryError("governance sqlite missing")
    # A temporary SQLite backup avoids comparing WAL-dependent file bytes.
    with tempfile.TemporaryDirectory(prefix="tr-recovery-digest-") as temp:
        copy = Path(temp) / "snapshot.sqlite"
        _sqlite_copy(path, copy)
        digest = hashlib.sha256()
        with sqlite3.connect(copy) as conn:
            for statement in conn.iterdump():
                digest.update(statement.encode())
                digest.update(b"\n")
        return digest.hexdigest()


def _tree_digest(path: Path) -> str:
    return _sha(_canonical([(str(p.relative_to(path)), *_file_digest(p)) for p in _safe_tree(path)]))


def _validate_p05_group(database: Path, artifacts: Path, export: Path) -> tuple[str, str]:
    """Validate the actual P03 store and P05 export against one active pin."""
    if not _regular(database) or not artifacts.is_dir() or not export.is_dir():
        raise RecoveryError("P05 serving group incomplete")
    _safe_tree(artifacts)
    _safe_tree(export)
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    from app.scans.generations import GenerationStore
    from app.scans.rights import SERVING_MODES
    from app.serving.service import verified
    from app.serving.snapshot import read_snapshot

    # The fixture DB must already exist. A read-only creator prevents a
    # validation or health probe from silently creating a missing store.
    engine = create_engine("sqlite://", poolclass=NullPool,
                           creator=lambda: sqlite3.connect(database.as_uri() + "?mode=ro", uri=True))
    try:
        store = GenerationStore(engine, artifacts)
        pin = store.pin()
        verified(store, pin, modes=SERVING_MODES)                    # integrity of the owner's own saved-scan workspace is verified too
        manifest, _ = read_snapshot(export)
        if (manifest.get("scan_run_id") != pin.scan_run_id
                or manifest.get("manifest_sha256") != pin.manifest_digest):
            raise RecoveryError("P05 export and P03 active pin differ")
        return pin.scan_run_id, pin.manifest_digest
    except RecoveryError:
        raise
    except Exception as exc:
        raise RecoveryError("P05 serving group invalid") from exc
    finally:
        engine.dispose()


def _serving_rights(database: Path | None) -> str | None:
    """Opaque digest of P03's mutable rights gates, never a new rights grant.

    This projection is retained in independent authority even if the entire
    serving group is lost. Immutable generation hashes alone cannot retain a
    later mutable artifact denial.
    """
    if database is None or not database.exists():
        return None
    if not _regular(database):
        raise RecoveryError("serving rights store unavailable")
    try:
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=.1) as conn:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            present = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tr_scan_artifact'").fetchone()
            rows = conn.execute("SELECT scan_run_id,path,rights_class FROM tr_scan_artifact ORDER BY scan_run_id,path LIMIT 100001").fetchall() if present else []
            if len(rows) > 100000:
                raise RecoveryError("serving rights projection limit")
            return _sha(_canonical({"p03_rights_table":bool(present), "artifact_rights":rows}))
    except sqlite3.Error as exc:
        raise RecoveryError("serving rights projection unavailable") from exc


def _serving_names(inventory: dict) -> tuple[str, ...]:
    pair = ("TR_SERVING_DB_PATH", "TR_SERVING_PRIVATE_ROOT")
    export = "TR_OPS_SNAPSHOT_ROOT"
    if export in inventory and not all(name in inventory for name in pair):
        raise RecoveryError("P05 export requires serving DB and artifacts")
    if not all(name in inventory for name in pair):
        return ()
    return (*pair, export) if export in inventory else pair


def _serving_fingerprint(paths: dict[str, Path]) -> tuple[str, ...] | None:
    if not paths:
        return None
    present = {name: path.exists() for name, path in paths.items()}
    if len(set(present.values())) != 1:
        raise RecoveryError("mixed serving components")
    if not all(present.values()):
        return tuple("ABSENT" for _ in paths)
    if "TR_OPS_SNAPSHOT_ROOT" in paths:
        pin = _validate_p05_group(paths["TR_SERVING_DB_PATH"], paths["TR_SERVING_PRIVATE_ROOT"],
                                  paths["TR_OPS_SNAPSHOT_ROOT"])
    else:
        pin = ()
    digests = tuple(_sqlite_logical_digest(path) if name == "TR_SERVING_DB_PATH" else _tree_digest(path)
                    for name, path in paths.items())
    return (*digests, *pin)


def _engine(database: Path):
    """Open a file by name only; a path is never parsed as URL syntax (``?``, ``#``, ``%``)."""
    from sqlalchemy import create_engine
    from sqlalchemy.engine import URL
    from sqlalchemy.pool import NullPool
    return create_engine(URL.create("sqlite", database=str(database)), poolclass=NullPool, connect_args={"timeout": 5})


def _verify_native_checkpoint(name: str, database: Path, checkpoint: Path) -> None:
    """Verify existing P16/P18 history against its own trusted checkpoint."""
    if not database.exists():
        if checkpoint.exists():
            raise RecoveryError("orphan registry checkpoint")
        return
    from sqlalchemy import text
    engine = _engine(database)
    try:
        if name == "TR_LAB_DB_PATH":
            from app.research.lab.registry import LabStore
            if not _regular(checkpoint):
                raise RecoveryError("registry checkpoint missing")
            store = LabStore(engine)
            # LabStore uses the database's native sibling path.
            if store.checkpoint_path != checkpoint:
                raise RecoveryError("registry checkpoint path mismatch")
            store._guards()
            store._verify_checkpoint()
        else:
            from app.research.candidates.monitor import OpsStore
            store = OpsStore(engine, lambda: None, checkpoint)
            with engine.connect() as conn:
                store._schema_ok(conn)
                ids = [r[0] for r in conn.execute(text("SELECT DISTINCT model_id FROM tr_cand_event"))]
            if ids and not _regular(checkpoint):
                raise RecoveryError("candidate checkpoint missing")
            anchors = store._anchors() if checkpoint.exists() else {}
            for model_id in set(ids) | set(anchors):
                store.snapshot(model_id)
    except Exception as exc:
        raise RecoveryError("registry history/checkpoint invalid") from exc
    finally:
        engine.dispose()


MAX_DENIED_ROWS = 5000


def _p03_denied(database: Path | None) -> list[list[str]] | None:
    """Every P03 artifact whose rights class is not the fixture grant; denials only ever grow."""
    if database is None or not database.exists():
        return None
    try:
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=.1) as conn:
            conn.execute("PRAGMA query_only=ON")
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tr_scan_artifact'").fetchone():
                return []
            rows = conn.execute("SELECT scan_run_id,path FROM tr_scan_artifact WHERE rights_class != 'SYNTHETIC_ONLY' ORDER BY scan_run_id,path LIMIT ?", (MAX_DENIED_ROWS + 1,)).fetchall()
    except sqlite3.Error as exc:
        raise RecoveryError("serving rights projection unavailable") from exc
    if len(rows) > MAX_DENIED_ROWS:
        raise RecoveryError("rights denial ledger limit")
    return [[r[0], r[1]] for r in rows]


def _denied_key(row: list[str]) -> str:
    """Fixed-width key so the signed authority stays small however long a stored path is."""
    return _sha(_canonical(row))[:32]


def _lab_history(database: Path) -> dict[str, list[str]]:
    from app.research.lab.registry import LabStore
    engine = _engine(database)
    try:
        store = LabStore(engine)
        store._guards()
        return store._snapshot()["tables"]
    except Exception as exc:
        raise RecoveryError("registry history/checkpoint invalid") from exc
    finally:
        engine.dispose()


def _candidate_history(database: Path) -> dict[str, list[str]]:
    from sqlalchemy import text
    engine = _engine(database)
    try:
        with engine.connect() as conn:
            if not conn.execute(text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tr_cand_event'")).fetchone():
                return {}
            out: dict[str, list[str]] = {}
            for model_id, chain in conn.execute(text("SELECT model_id,chain_hash FROM tr_cand_event ORDER BY model_id,seq")):
                out.setdefault(model_id, []).append(chain)
            return out
    except Exception as exc:
        raise RecoveryError("registry history/checkpoint invalid") from exc
    finally:
        engine.dispose()


def _history_state(inventory: dict) -> dict:
    """Append-only governed histories, read through their native verifiers."""
    state: dict = {}
    if "TR_SERVING_DB_PATH" in inventory:
        denied = _p03_denied(inventory["TR_SERVING_DB_PATH"][0])
        if denied is not None:
            state["p03_denied"] = denied
    lab = inventory.get("TR_LAB_DB_PATH")
    if lab and lab[0].exists():
        state["lab"] = _lab_history(lab[0])
    cand = inventory.get("TR_CANDIDATE_OPS_DB_PATH")
    if cand and cand[0].exists():
        state["candidates"] = _candidate_history(cand[0])
    return state


def _history_anchor(state: dict) -> dict:
    """Compact, signed high-water marks: counts and prefix digests, never row content."""
    anchor: dict = {}
    if "p03_denied" in state:
        anchor["p03_denied"] = sorted(_denied_key(r) for r in state["p03_denied"])
    if "lab" in state:
        anchor["lab"] = {t: {"n": len(rows), "prefix": _sha(_canonical(rows))} for t, rows in state["lab"].items()}
    if "candidates" in state:
        anchor["candidates"] = {m: {"n": len(rows), "head": rows[-1]} for m, rows in state["candidates"].items()}
    return anchor


def _history_regressions(previous: dict, state: dict) -> list[str]:
    """Names of components whose anchored history was truncated, replaced or reversed."""
    bad: list[str] = []
    if "p03_denied" in previous:
        keys = previous["p03_denied"]
        if not isinstance(keys, list) or any(not isinstance(k, str) for k in keys):
            raise RecoveryError("authority history anchor incompatible")
        now = {_denied_key(r) for r in state.get("p03_denied", [])}
        if any(key not in now for key in keys):
            bad.append("P03 rights denial")
    for table, mark in previous.get("lab", {}).items():
        rows = state.get("lab", {}).get(table)
        if rows is None or len(rows) < mark["n"] or _sha(_canonical(rows[:mark["n"]])) != mark["prefix"]:
            bad.append("P16 registry " + table)
    for model, mark in previous.get("candidates", {}).items():
        rows = state.get("candidates", {}).get(model)
        if rows is None or len(rows) < mark["n"] or rows[mark["n"] - 1] != mark["head"]:
            bad.append("P18 model history")
    return bad


class RecoveryManager:
    """Explicit path-bound recovery manager for one disposable fixture."""

    def __init__(self, workspace_root: Path | str, backup_root: Path | str, authority_root: Path | str):
        if not all(Path(raw).is_absolute() for raw in (workspace_root, backup_root, authority_root)):
            raise RecoveryError("absolute recovery roots required")
        self.workspace = Path(workspace_root).absolute()
        self.backups = Path(backup_root).absolute()
        self.authority = Path(authority_root).absolute()
        for root in (self.workspace, self.backups, self.authority):
            if not root.is_absolute() or root.is_symlink() or root.resolve() != root:
                raise RecoveryError("unsafe recovery root")
        if not self.workspace.is_dir() or not self.backups.is_dir() or not self.authority.is_dir():
            raise RecoveryError("recovery roots must already exist")
        if any(root.stat().st_mode & 0o077 for root in (self.backups, self.authority)):
            raise RecoveryError("private backup and authority roots required")
        if self.workspace == self.backups or self.workspace == self.authority or self.backups == self.authority:
            raise RecoveryError("recovery roots must be independent")
        for a, b in ((self.workspace, self.backups), (self.workspace, self.authority), (self.backups, self.authority)):
            if a in b.parents or b in a.parents:
                raise RecoveryError("recovery roots may not nest")
        try:
            fixture = load_fixture(self.workspace)
        except ValueError as exc:
            raise RecoveryError("disposable fixture proof required") from exc
        self.fixture_id = fixture.fixture_id
        self._lock_path = self.authority / ".recovery.lock"
        self._workspace_lock_path = self.workspace / ".ops" / "workspace.lock"

    @contextlib.contextmanager
    def _locked(self):
        workspace_fd = os.open(self._workspace_lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        fd = os.open(self._lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            deadline = time.monotonic() + LOCK_DEADLINE_SECONDS
            for lock_fd in (workspace_fd, fd):
                while True:
                    try:
                        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise RecoveryError("recovery lock deadline exceeded") from None
                        time.sleep(0.01)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
            fcntl.flock(workspace_fd, fcntl.LOCK_UN)
            os.close(workspace_fd)

    def _signing_key(self, *, create: bool = False) -> bytes:
        path = self.authority / ".signing-key"
        if create and not path.exists():
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            try:
                key = os.urandom(32)
                os.write(fd, key)
                os.fsync(fd)
            finally:
                os.close(fd)
            _fsync_dir(self.authority)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            key = os.read(fd, 33)
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or len(key) != 32:
                raise RecoveryError("authority signing key invalid")
            return key
        finally:
            os.close(fd)

    def _signature(self, obj: dict) -> str:
        return hmac.new(self._signing_key(), _canonical(obj), hashlib.sha256).hexdigest()

    def _inventory(self) -> dict[str, tuple[Path, str, bool]]:
        result: dict[str, tuple[Path, str, bool]] = {}
        for name, (kind, governed) in STORE_PATHS.items():
            configured = str(self.workspace / ".ops" / "control.sqlite") if name == "P20_JOB_LEDGER" else os.getenv(name)
            if not configured:
                continue
            p = Path(configured)
            if name != "P20_JOB_LEDGER" and (self.workspace / ".ops" == p or self.workspace / ".ops" in p.parents):
                raise RecoveryError("configured stores cannot include operational secrets")
            if not p.is_absolute() or p.is_symlink() or self.workspace not in p.parents:
                raise RecoveryError(f"unsafe configured path: {name}")
            if any(part in ("..", ".") for part in p.parts) or any(c in configured for c in "?#%"):
                raise RecoveryError(f"unsafe configured path: {name}")
            if any(parent.is_symlink() for parent in p.parents if parent != self.workspace and self.workspace in parent.parents):
                raise RecoveryError(f"symlink configured path: {name}")
            result[name] = (p, kind, governed)
        return result

    def _governance(self, inventory: dict[str, tuple[Path, str, bool]]) -> dict[str, str]:
        state = {}
        for name, (path, kind, governed) in inventory.items():
            if not governed:
                continue
            if kind == "sqlite":
                if path.exists():
                    state[name] = _sqlite_logical_digest(path)
                else:
                    state[name] = "ABSENT"
            else:
                state[name] = _tree_digest(path) if path.exists() else "ABSENT"
            if name in CHECKPOINT_STORES:
                cp = Path(str(path) + ".checkpoint.json") if name == "TR_LAB_DB_PATH" else path.with_suffix(".checkpoint.json")
                state[name + ":checkpoint"] = _file_digest(cp)[0] if _regular(cp) else "ABSENT"
                _verify_native_checkpoint(name, path, cp)
        return state

    def _authority_record(self) -> dict:
        record = _read_json(self.authority / "latest.json")
        if record.get("schema_version") != AUTHORITY_SCHEMA or record.get("fixture_id") != self.fixture_id:
            raise RecoveryError("authority incompatible")
        head = record.get("head")
        signature = record.get("signature")
        content = {k: v for k, v in record.items() if k not in ("head", "signature")}
        if not isinstance(head, str) or head != _sha(_canonical(content)):
            raise RecoveryError("authority head invalid")
        if not isinstance(signature, str) or not hmac.compare_digest(signature, self._signature(content)):
            raise RecoveryError("authority signature invalid")
        return record

    def attest_current_governance(self, *, allow_rights_regression: bool = False,
                                  allow_inventory_change: bool = False) -> str:
        """Record current live governance after an operator-verified mutation.

        Attestation never lowers the independently retained high-water marks: a
        previously denied P03 artifact, a recorded lab/candidate history entry
        or a governed store that existed cannot be attested away. Only a P03
        denial may be knowingly lifted, by an explicit operator argument.
        """
        with self._locked():
            if (self.authority / ".signing-key").exists() and not (self.authority / "latest.json").exists():
                raise RecoveryError("authority record missing; rebootstrap refused")
            self._signing_key(create=True)
            inventory = self._inventory()
            current = self._governance(inventory)
            serving_rights = _serving_rights(inventory["TR_SERVING_DB_PATH"][0] if "TR_SERVING_DB_PATH" in inventory else None)
            if "TR_SERVING_DB_PATH" in inventory and serving_rights is None:
                raise RecoveryError("cannot attest missing serving rights")
            history = _history_state(inventory)
            previous = None
            try:
                previous = self._authority_record()
                seq, prev = previous["sequence"] + 1, previous["head"]
            except FileNotFoundError:
                seq, prev = 1, "GENESIS"
            except RecoveryError:
                if (self.authority / "latest.json").exists():
                    raise
                seq, prev = 1, "GENESIS"
            if previous is not None:
                if not allow_inventory_change and set(previous["inventory"]) - set(inventory):
                    raise RecoveryError("attestation would shrink the configured inventory")
                for name, digest in previous["governance"].items():
                    if name in inventory and digest != "ABSENT" and current.get(name) == "ABSENT":
                        raise RecoveryError("attestation would drop a governed store: " + name)
                regressed = _history_regressions(previous.get("history", {}), history)
                if allow_rights_regression:
                    regressed = [r for r in regressed if r != "P03 rights denial"]
                if regressed:
                    raise RecoveryError("attestation would regress anchored history: " + ", ".join(sorted(set(regressed))))
            record = {"schema_version": AUTHORITY_SCHEMA, "fixture_id": self.fixture_id,
                      "sequence": seq, "previous_head": prev, "governance": current,
                      "inventory": sorted(inventory), "serving_rights":serving_rights,
                      "history": _history_anchor(history)}
            record["head"] = _sha(_canonical(record))
            record["signature"] = self._signature({k: v for k, v in record.items() if k not in ("head", "signature")})
            if len(_canonical(record)) > MAX_MANIFEST_BYTES // 2:
                # An authority too large to read back would brick attest/backup/restore.
                raise RecoveryError("authority record would exceed its size limit")
            _atomic_json(self.authority / "latest.json", record)
            return record["head"]

    def create_backup(self, *, quiesced: bool = False) -> dict:
        """Capture existing stores; caller declares whether writers were drained."""
        started = time.monotonic()
        with self._locked():
            inventory = self._inventory()
            current = self._governance(inventory)
            serving_names = _serving_names(inventory)
            serving_before = _serving_fingerprint({name: inventory[name][0] for name in serving_names})
            authority = self._authority_record()
            serving_rights = _serving_rights(inventory["TR_SERVING_DB_PATH"][0] if "TR_SERVING_DB_PATH" in inventory else None)
            if serving_rights != authority.get("serving_rights"):
                raise RecoveryError("serving rights differ from current authority")
            if authority["governance"] != current or authority["inventory"] != sorted(inventory):
                raise RecoveryError("current governance differs from authority")
            backup_id = uuid.uuid4().hex
            stage = self.backups / (".partial-" + backup_id)
            final = self.backups / backup_id
            stage.mkdir(mode=0o700)
            members: list[dict] = []
            total = 0
            try:
                payload = stage / "payload"
                payload.mkdir(mode=0o700)
                for name, (source, kind, governed) in inventory.items():
                    target = payload / name
                    if not source.exists():
                        continue
                    if kind == "sqlite":
                        _sqlite_copy(source, target)
                        candidates = [(target, name)]
                    else:
                        candidates = []
                        for source_file in _safe_tree(source):
                            rel = source_file.relative_to(source)
                            dest = target / rel
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            _copy_regular(source_file, dest)
                            candidates.append((dest, str(Path(name) / rel)))
                    if name in CHECKPOINT_STORES:
                        cp = Path(str(source) + ".checkpoint.json") if name == "TR_LAB_DB_PATH" else source.with_suffix(".checkpoint.json")
                        if _regular(cp):
                            cp_dest = payload / (name + ".checkpoint.json")
                            _copy_regular(cp, cp_dest)
                            candidates.append((cp_dest, name + ".checkpoint.json"))
                    for file, rel in candidates:
                        digest, size = _file_digest(file)
                        total += size
                        members.append({"path": rel, "sha256": digest, "size": size})
                        if total > MAX_TOTAL_BYTES or len(members) > MAX_MEMBERS:
                            raise RecoveryError("backup size or member limit")
                if self._governance(inventory) != current:
                    raise RecoveryError("governance changed during backup")
                if _serving_rights(inventory["TR_SERVING_DB_PATH"][0] if "TR_SERVING_DB_PATH" in inventory else None) != serving_rights or _serving_rights(payload / "TR_SERVING_DB_PATH") != serving_rights:
                    raise RecoveryError("serving rights changed during backup")
                backed_serving = _serving_fingerprint({name: payload / name for name in serving_names})
                if quiesced:
                    if _serving_fingerprint({name: inventory[name][0] for name in serving_names}) != serving_before:
                        raise RecoveryError("serving generation changed during backup")
                    if backed_serving != serving_before:
                        raise RecoveryError("P05 backup components do not share current pin")
                manifest = {"schema_version": BACKUP_SCHEMA, "fixture_id": self.fixture_id,
                            "backup_id": backup_id, "authority_head": authority["head"],
                            "governance": current, "serving_rights":serving_rights, "inventory": {k: {"kind": v[1], "governed": v[2],
                                                                     "present": v[0].exists()} for k, v in inventory.items()},
                            "members": sorted(members, key=lambda m: m["path"]),
                            "consistency": "QUIESCED" if quiesced else "PER_COMPONENT_SQLITE",
                            "created_unix_ns": time.time_ns()}
                manifest["digest"] = _sha(_canonical(manifest))
                manifest["signature"] = self._signature({k: v for k, v in manifest.items() if k != "signature"})
                _atomic_json(stage / "manifest.json", manifest)
                _fsync_tree_dirs(stage)
                os.replace(stage, final)
                _fsync_dir(self.backups)
                return {"backup_id": backup_id, "authority_head": authority["head"],
                        "duration_ms": round((time.monotonic() - started) * 1000, 3),
                        "bytes": total, "consistency": manifest["consistency"]}
            except BaseException:
                shutil.rmtree(stage, ignore_errors=True)
                raise

    def _verified_backup(self, backup_id: str) -> tuple[Path, dict]:
        if len(backup_id) != 32 or any(c not in "0123456789abcdef" for c in backup_id):
            raise RecoveryError("invalid backup id")
        base = self.backups / backup_id
        if not base.is_dir() or base.is_symlink():
            raise RecoveryError("backup missing or unsafe")
        manifest = _read_json(base / "manifest.json")
        signature = manifest.pop("signature", None)
        if not isinstance(signature, str) or not hmac.compare_digest(signature, self._signature(manifest)):
            raise RecoveryError("manifest signature mismatch")
        digest = manifest.pop("digest", None)
        if digest != _sha(_canonical(manifest)):
            raise RecoveryError("manifest checksum mismatch")
        manifest["digest"] = digest
        if (manifest.get("schema_version") != BACKUP_SCHEMA or manifest.get("fixture_id") != self.fixture_id
                or manifest.get("backup_id") != backup_id):
            raise RecoveryError("backup incompatible")
        if (manifest.get("consistency") not in {"QUIESCED", "PER_COMPONENT_SQLITE"}
                or type(manifest.get("created_unix_ns")) is not int or manifest["created_unix_ns"] < 0):
            raise RecoveryError("backup metadata incompatible")
        declared_inventory = manifest.get("inventory")
        if not isinstance(declared_inventory, dict) or any(
            name not in STORE_PATHS or not isinstance(value, dict)
            or set(value) != {"kind", "governed", "present"}
            or (value["kind"], value["governed"]) != STORE_PATHS[name]
            or not isinstance(value["present"], bool)
            for name, value in declared_inventory.items()
        ):
            raise RecoveryError("backup inventory incompatible")
        members = manifest.get("members")
        if not isinstance(members, list) or len(members) > MAX_MEMBERS:
            raise RecoveryError("invalid members")
        expected = set()
        total = 0
        for item in members:
            if not isinstance(item, dict) or set(item) != {"path", "sha256", "size"}:
                raise RecoveryError("invalid member metadata")
            rel = Path(item["path"])
            if rel.is_absolute() or len(rel.parts) < 1 or any(p in ("..", ".", "") for p in rel.parts):
                raise RecoveryError("unsafe member path")
            if rel.parts[0] not in set(STORE_PATHS) | {n + ".checkpoint.json" for n in CHECKPOINT_STORES}:
                raise RecoveryError("unknown backup component")
            if str(rel) in expected:
                raise RecoveryError("duplicate member")
            expected.add(str(rel))
            path = base / "payload" / rel
            if not _regular(path):
                raise RecoveryError("missing or unsafe member")
            found, size = _file_digest(path)
            if found != item["sha256"] or size != item["size"]:
                raise RecoveryError("member checksum mismatch")
            total += size
            if total > MAX_TOTAL_BYTES:
                raise RecoveryError("total size limit")
        actual = {str(p.relative_to(base / "payload")) for p in _safe_tree(base / "payload")}
        if actual != expected:
            raise RecoveryError("unmanifested backup member")
        if {p.name for p in base.iterdir()} != {"payload", "manifest.json"}:
            raise RecoveryError("unmanifested backup metadata")
        serving_names = _serving_names(declared_inventory)
        if "serving_rights" not in manifest or _serving_rights(base / "payload" / "TR_SERVING_DB_PATH") != manifest["serving_rights"]:
            raise RecoveryError("backup serving rights projection mismatch")
        if serving_names:
            if len({declared_inventory[name]["present"] for name in serving_names}) != 1:
                raise RecoveryError("mixed serving components in backup")
            _serving_fingerprint({name: base / "payload" / name for name in serving_names})
        return base, manifest

    def verify_backup(self, backup_id: str) -> dict:
        """Read-only integrity report; it does not grant restore authority."""
        _, manifest = self._verified_backup(backup_id)
        return {"backup_id": backup_id, "fixture_id": self.fixture_id,
                "authority_head_at_capture": manifest["authority_head"],
                "consistency": manifest["consistency"],
                "member_count": len(manifest["members"]),
                "bytes": sum(m["size"] for m in manifest["members"]),
                "integrity": "PASS"}

    @staticmethod
    def _assert_staged_epoch(stage: Path, staged_files: dict, members: dict, inventory: dict,
                             current: dict, preserved: list) -> None:
        """Every staged byte is accounted for: nothing unexpected, nothing unequal to its source of truth.

        Backup-sourced files must equal their verified manifest member; a preserved governed store must
        equal the live governance digest it was copied under. Only the two empty lock siblings that the
        native registries create when opened for verification are tolerated besides stores/checkpoints.
        """
        expected_roots = set()
        for name in inventory:
            if (stage / name).exists():
                expected_roots.add(name)
            if name in CHECKPOINT_STORES and (stage / (name + ".checkpoint.json")).exists():
                expected_roots.add(name + ".checkpoint.json")
        for rel, digest in staged_files.items():
            top = rel.split("/")[0]
            if rel in ("TR_LAB_DB_PATH.lock", "TR_CANDIDATE_OPS_DB_PATH.checkpoint.lock"):
                if (stage / rel).stat().st_size != 0:
                    raise RecoveryError("staged component differs from verified backup")
                continue
            if top not in expected_roots:
                raise RecoveryError("unexpected staged member")
            component = top[:-len(".checkpoint.json")] if top.endswith(".checkpoint.json") else top
            if component not in preserved and members.get(rel) != digest:
                raise RecoveryError("staged component differs from verified backup")
        for name in preserved:
            source, kind, governed = inventory[name]
            staged = stage / name
            if not governed or not staged.exists():
                continue  # the shared serving group is checked by its coupled pin and rights projection
            actual = _sqlite_logical_digest(staged) if kind == "sqlite" else _tree_digest(staged)
            if actual != current[name]:
                raise RecoveryError("staged component differs from live governance")
            if name in CHECKPOINT_STORES and (stage / (name + ".checkpoint.json")).exists():
                if _file_digest(stage / (name + ".checkpoint.json"))[0] != current.get(name + ":checkpoint"):
                    raise RecoveryError("staged component differs from live governance")

    def restore_to_epoch(self, backup_id: str, *, expected_authority_head: str,
                         quiesced: bool = False) -> dict:
        """Validate and atomically publish an inactive epoch under backup_root.

        A caller must supply the independently retained latest authority head
        and assert drained writers.  This function never edits live stores.
        """
        if not quiesced:
            raise RecoveryError("restore requires an operator maintenance fence and drained writers")
        started = time.monotonic()
        with self._locked():
            base, manifest = self._verified_backup(backup_id)
            if manifest.get("consistency") != "QUIESCED":
                raise RecoveryError("backup lacks cross-store quiescence attestation")
            authority = self._authority_record()
            if authority["head"] != expected_authority_head:
                raise RecoveryError("authority rollback or stale head")
            inventory = self._inventory()
            if sorted(inventory) != authority["inventory"] or set(inventory) != set(manifest["inventory"]):
                raise RecoveryError("configured inventory changed")
            current = self._governance(inventory)
            if current != authority["governance"]:
                raise RecoveryError("current governance missing or unverifiable")
            live_rights = _serving_rights(inventory["TR_SERVING_DB_PATH"][0] if "TR_SERVING_DB_PATH" in inventory else None)
            if live_rights is not None and live_rights != authority.get("serving_rights"):
                raise RecoveryError("current serving rights differ from authority")
            if live_rights is None and manifest["serving_rights"] != authority.get("serving_rights"):
                raise RecoveryError("backup serving rights differ from current authority")
            serving_names = _serving_names(inventory)
            live_serving = _serving_fingerprint({name: inventory[name][0] for name in serving_names})
            backup_serving = _serving_fingerprint({name: base / "payload" / name for name in serving_names})
            if serving_names and len({manifest["inventory"][name]["present"] for name in serving_names}) != 1:
                raise RecoveryError("mixed serving components in backup")
            preserve_serving = bool(live_serving and live_serving[0] != "ABSENT" and live_serving != backup_serving)
            stage = self.backups / (".restore-partial-" + uuid.uuid4().hex)
            final = self.backups / ("restore-" + uuid.uuid4().hex)
            stage.mkdir(mode=0o700)
            members = {m["path"]: m["sha256"] for m in manifest["members"]}
            preserved: list[str] = []
            try:
                for name, (source, kind, governed) in inventory.items():
                    backup_present = manifest["inventory"][name]["present"]
                    changed = governed and current[name] != manifest["governance"].get(name)
                    # A shared rights/market DB is kept whole when rights state
                    # changed. No old permission row is ever merged into it.
                    use_live = bool(changed or (preserve_serving and name in serving_names))
                    if use_live:
                        preserved.append(name)
                    if not (source.exists() if use_live else backup_present):
                        continue
                    dest = stage / name
                    origin = source if use_live else base / "payload" / name
                    if kind == "sqlite" and use_live:
                        _sqlite_copy(origin, dest)
                    elif kind == "sqlite":
                        # Byte-exact copy of the verified member, checked as staged: a
                        # payload swapped after verification (and reverted) cannot slip in.
                        _copy_regular(origin, dest)
                        if _file_digest(dest)[0] != members.get(name):
                            raise RecoveryError("staged component differs from verified backup")
                    else:
                        dest.mkdir(mode=0o700)
                        for member in _safe_tree(origin):
                            target = dest / member.relative_to(origin)
                            target.parent.mkdir(parents=True, exist_ok=True)
                            _copy_regular(member, target)
                    if name in CHECKPOINT_STORES:
                        cp = (Path(str(source) + ".checkpoint.json") if name == "TR_LAB_DB_PATH" else source.with_suffix(".checkpoint.json")) if use_live else base / "payload" / (name + ".checkpoint.json")
                        if _regular(cp):
                            _copy_regular(cp, stage / (name + ".checkpoint.json"))
                        _verify_native_checkpoint(name, dest, stage / (name + ".checkpoint.json"))
                if _serving_fingerprint({name: stage / name for name in serving_names}) != (live_serving if preserve_serving else backup_serving):
                    raise RecoveryError("staged serving generation does not share verified pin")
                # Staged bytes must be exactly the verified backup, not whatever the
                # payload paths held when they were re-read after verification.
                for name, (source, kind, governed) in inventory.items():
                    if name in preserved or not (stage / name).exists():
                        continue
                    staged = stage / name
                    if kind == "tree":
                        found = {str(Path(name) / p.relative_to(staged)): _file_digest(p)[0] for p in _safe_tree(staged)}
                        wanted = {k: v for k, v in members.items() if k.startswith(name + "/")}
                        if found != wanted:
                            raise RecoveryError("staged component differs from verified backup")
                    if name in CHECKPOINT_STORES and (stage / (name + ".checkpoint.json")).exists():
                        if _file_digest(stage / (name + ".checkpoint.json"))[0] != members.get(name + ".checkpoint.json"):
                            raise RecoveryError("staged component differs from verified backup")
                staged_files = {str(p.relative_to(stage)): _file_digest(p)[0] for p in _safe_tree(stage)}
                self._assert_staged_epoch(stage, staged_files, members, inventory, current, preserved)
                # Recheck authority and live state immediately before publish.
                if _serving_rights(stage / "TR_SERVING_DB_PATH") != authority.get("serving_rights"):
                    raise RecoveryError("staged serving rights differ from current authority")
                if _serving_rights(inventory["TR_SERVING_DB_PATH"][0] if "TR_SERVING_DB_PATH" in inventory else None) != live_rights:
                    raise RecoveryError("serving rights changed during restore")
                if self._authority_record()["head"] != expected_authority_head or self._governance(inventory) != current:
                    raise RecoveryError("governance changed during restore")
                if _serving_fingerprint({name: inventory[name][0] for name in serving_names}) != live_serving:
                    raise RecoveryError("serving generation changed during restore")
                receipt = {"schema_version": "P20_RESTORE_EPOCH_V1", "fixture_id": self.fixture_id,
                           "backup_id": backup_id, "authority_head": expected_authority_head,
                           "preserved_current_components": preserved, "inactive": True,
                           "created_unix_ns": time.time_ns()}
                if {str(p.relative_to(stage)): _file_digest(p)[0] for p in _safe_tree(stage)} != staged_files:
                    raise RecoveryError("staged epoch changed during restore")
                receipt["files"] = staged_files
                receipt["signature"] = self._signature(receipt)
                _atomic_json(stage / "restore-receipt.json", receipt)
                _fsync_tree_dirs(stage)
                os.replace(stage, final)
                _fsync_dir(self.backups)
                duration_ms = round((time.monotonic() - started) * 1000, 3)
                backup_age_seconds = max(0.0, (time.time_ns() - manifest["created_unix_ns"]) / 1_000_000_000)
                return {"epoch_path": str(final), "inactive": True,
                        "preserved_current_components": preserved,
                        "duration_ms": duration_ms, "restore_staging_ms": duration_ms,
                        "backup_age_seconds": round(backup_age_seconds, 3)}
            except BaseException:
                shutil.rmtree(stage, ignore_errors=True)
                raise

    def verify_epoch(self, epoch_path: Path | str) -> dict:
        """Read-only check that a published inactive epoch is byte-for-byte what restore staged."""
        epoch = Path(epoch_path)
        if epoch.is_symlink() or not epoch.is_dir() or epoch.parent != self.backups or not epoch.name.startswith("restore-"):
            raise RecoveryError("epoch missing or unsafe")
        receipt = _read_json(epoch / "restore-receipt.json")
        signature = receipt.pop("signature", None)
        if (not isinstance(signature, str) or not hmac.compare_digest(signature, self._signature(receipt))
                or receipt.get("schema_version") != "P20_RESTORE_EPOCH_V1" or receipt.get("fixture_id") != self.fixture_id):
            raise RecoveryError("epoch receipt invalid")
        files = receipt.get("files")
        if not isinstance(files, dict):
            raise RecoveryError("epoch receipt invalid")
        found = {str(p.relative_to(epoch)): _file_digest(p)[0] for p in _safe_tree(epoch) if p.name != "restore-receipt.json" or p.parent != epoch}
        if found != files:
            raise RecoveryError("epoch differs from restore receipt")
        return {"epoch": epoch.name, "backup_id": receipt.get("backup_id"), "members": len(files), "integrity": "PASS"}

    def reconcile(self) -> int:
        """Remove only abandoned staging directories; published epochs remain."""
        removed = 0
        with self._locked():
            for path in self.backups.iterdir():
                if path.name.startswith((".partial-", ".restore-partial-")):
                    if path.is_symlink() or not path.is_dir():
                        raise RecoveryError("unsafe interrupted staging path")
                    shutil.rmtree(path)
                    removed += 1
            _fsync_dir(self.backups)
        return removed
