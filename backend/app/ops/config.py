"""P20 trusted disposable-fixture boundary; never a production identity provider.

Import performs no I/O. Only explicit initialize_fixture creates private control
state. Public/production authentication remains unimplemented and fail closed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
import uuid

SCHEMA = "P20_FIXTURE_V1"
MARKER = ".tr-ops-fixture.json"
PATH_KEYS = ("SQLITE_DB_PATH", "TR_SERVING_DB_PATH", "TR_SERVING_PRIVATE_ROOT", "TR_SCAN_PRIVATE_ROOT", "TR_CONTEXT_DB_PATH", "TR_CONTEXT_BLOB_ROOT", "TR_MONITOR_DB_PATH", "TR_ARCHIVE_DB_PATH", "TR_ARCHIVE_ROOT", "TR_LAB_DB_PATH", "TR_CANDIDATE_OPS_DB_PATH", "TR_ASSISTANT_DB_PATH", "TR_OPS_SNAPSHOT_ROOT")


def ai_switch_on() -> bool:
    """The one AI_ENABLED parser for the operational boundary and health.

    It must accept exactly what ``app.ai.policy.ai_enabled`` accepts (stripped,
    case-insensitive); two parsers once disagreed on ``"true "`` and let the
    boundary treat a serving assistant as disabled.
    """
    return os.getenv("AI_ENABLED", "false").strip().lower() in ("true", "1", "yes")


class OpsError(ValueError):
    def __init__(self, code: str, status: int = 503):
        super().__init__(code)
        self.code, self.status = code, status


@dataclass(frozen=True)
class FixtureConfig:
    workspace_root: Path
    fixture_id: str
    capability: str = field(repr=False)

    @property
    def root(self) -> Path:
        return self.workspace_root

    @property
    def control_root(self) -> Path:
        return self.workspace_root / ".ops"

    @property
    def database(self) -> Path:
        return self.control_root / "control.sqlite"


# A personal workstation keeps its state outside the system temp directory (the disposable-root rule below was written for test worlds). It declares that location ONCE, explicitly:
# the directory must exist, be a real directory owned by this user with no group/other access, and lie outside the repository. Only paths STRICTLY inside it are then accepted, and any
# symlink anywhere on such a path is refused. Nothing else about the boundary changes.
_PERSONAL_ROOTS: list[Path] = []
_REPO_ROOT = Path(__file__).resolve().parents[3]


def register_personal_root(path: str | Path) -> Path:
    candidate = Path(path)
    if not candidate.is_absolute() or candidate.is_symlink() or not candidate.is_dir():
        raise OpsError("INVALID_FIXTURE_ROOT")
    root = candidate.resolve()
    if root.is_relative_to(_REPO_ROOT):
        raise OpsError("PERSONAL_ROOT_INSIDE_REPOSITORY")
    _require_private_directory(root)
    if root not in _PERSONAL_ROOTS:
        _PERSONAL_ROOTS.append(root)
    return root


def _require_private_directory(root: Path) -> None:
    st = root.stat()
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise OpsError("PERSONAL_ROOT_NOT_PRIVATE")


def _personal_path(value: str | Path) -> Path | None:
    """The path itself if it lies strictly inside a registered personal root (as given, with no symlink on the way); None if it does not; OpsError if it does but is unsafe."""
    lexical = Path(os.path.normpath(value))
    for root in _PERSONAL_ROOTS:
        if lexical != root and lexical.is_relative_to(root):
            _require_private_directory(root)
            cursor = root
            for part in lexical.relative_to(root).parts:
                cursor = cursor / part
                if cursor.is_symlink():
                    raise OpsError("SYMLINK_REFUSED")
            return lexical
    return None


def _private_root(value: str | Path) -> Path:
    path = Path(value)
    if not path.is_absolute() or path.is_symlink():
        raise OpsError("INVALID_FIXTURE_ROOT")
    personal = _personal_path(path)
    if personal is not None:
        return personal
    resolved = path.resolve()
    bases = {Path(tempfile.gettempdir()).resolve(), Path("/tmp").resolve()}
    base = next((b for b in bases if resolved != b and resolved.is_relative_to(b)), None)
    if base is None:
        raise OpsError("DISPOSABLE_ROOT_REQUIRED")
    cursor = base
    for part in resolved.relative_to(base).parts:
        cursor /= part
        if cursor.is_symlink():
            raise OpsError("SYMLINK_REFUSED")
    return resolved


def _read_private(path: Path, maximum: int) -> bytes:
    if path.is_symlink():
        raise OpsError("SYMLINK_REFUSED")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > maximum:
                raise OpsError("PRIVATE_FIXTURE_STATE_REQUIRED")
            return stream.read(maximum + 1)
    except OSError as exc:
        raise OpsError("FIXTURE_UNCONFIGURED") from exc


def _new_private(path: Path, content: bytes) -> None:
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError as exc:
        raise OpsError("FIXTURE_INITIALIZATION_REFUSED") from exc


def initialize_fixture(workspace_root: str | Path, capability: str | None = None) -> FixtureConfig:
    """Explicit local setup on a disposable temporary workspace; no DB migration.

    The token is local fixture authorization only, never production authentication.
    A caller must not expose this workspace or its Next/backend listeners publicly.
    """
    root = _private_root(workspace_root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (root / MARKER).exists():
        return load_fixture(root, capability)
    control = root / ".ops"
    if control.is_symlink():
        raise OpsError("SYMLINK_REFUSED")
    control.mkdir(mode=0o700, exist_ok=True)
    token = capability or os.getenv("TR_OPS_FIXTURE_CAPABILITY") or secrets.token_urlsafe(32)
    if not 32 <= len(token) <= 128 or not token.isascii() or any(c.isspace() for c in token):
        raise OpsError("INVALID_FIXTURE_CAPABILITY")
    _new_private(control / "fixture.cap", token.encode())
    marker = {"schema_version": SCHEMA, "fixture_id": str(uuid.uuid4()), "disposable": True,
              "capability_sha256": hashlib.sha256(token.encode()).hexdigest(), "created_at": datetime.now(timezone.utc).isoformat()}
    _new_private(root / MARKER, json.dumps(marker, sort_keys=True).encode())
    return FixtureConfig(root, marker["fixture_id"], token)


def load_fixture(workspace_root: str | Path, capability: str | None = None) -> FixtureConfig:
    root = _private_root(workspace_root)
    try:
        marker = json.loads(_read_private(root / MARKER, 2048))
        token = capability or _read_private(root / ".ops" / "fixture.cap", 128).decode("ascii")
        valid = marker["schema_version"] == SCHEMA and marker["disposable"] is True
        valid = valid and str(uuid.UUID(marker["fixture_id"])) == marker["fixture_id"]
        valid = valid and hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), marker["capability_sha256"])
        if not valid:
            raise OpsError("FIXTURE_PROOF_INVALID")
        return FixtureConfig(root, marker["fixture_id"], token)
    except (ValueError, KeyError, TypeError, UnicodeError) as exc:
        if isinstance(exc, OpsError):
            raise
        raise OpsError("FIXTURE_PROOF_INVALID") from exc


def configured_fixture(*, validate_paths: bool = True, path_keys=None) -> FixtureConfig:
    if os.getenv("TR_OPS_AUTH_MODE", "PUBLIC_SAFE") != "DISPOSABLE_FIXTURE" or os.getenv("TR_OPS_FIXTURE_MODE") != "1":
        raise OpsError("PRODUCTION_AUTH_UNAVAILABLE", 403)
    raw = os.getenv("TR_OPS_ROOT", "")
    if not raw:
        raise OpsError("FIXTURE_UNCONFIGURED")
    cfg = load_fixture(raw, os.getenv("TR_OPS_FIXTURE_CAPABILITY"))
    if validate_paths:
        for key in (PATH_KEYS if path_keys is None else path_keys):
            value = os.getenv(key)
            if not value:
                continue
            path = Path(value)
            if not path.is_absolute() or not path.resolve().is_relative_to(cfg.root) or path.is_symlink():
                raise OpsError("FIXTURE_STORE_OUTSIDE_WORKSPACE")
    return cfg


def fixture_headers(cfg: FixtureConfig) -> dict[str, str]:
    return {"X-TR-Ops-Fixture": cfg.capability}
