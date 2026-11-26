"""Content-addressed blob storage for documents whose rights permit retention of text.

Paths derive only from a validated SHA-256 digest: no source-supplied name, ID or URL ever reaches the file
system, so there is nothing to traverse. The root must be absolute and outside any ``public`` directory.
"""
from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
import re
from typing import Protocol

_HASH = re.compile(r"^[0-9a-f]{64}$")


class BlobError(ValueError):
    pass


class BlobStore(Protocol):
    def delete_temporaries(self) -> int: ...
    def put(self, content: bytes) -> str: ...
    def get(self, content_hash: str) -> bytes | None: ...
    def delete(self, content_hash: str) -> bool: ...
    def exists(self, content_hash: str) -> bool: ...
    def hashes(self) -> set[str]: ...


class LocalBlobStore:
    def __init__(self, root: Path):
        if not root.is_absolute() or "public" in root.resolve().parts:
            raise BlobError("an absolute private blob root outside any public directory is required")
        self.root = root
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(root, 0o700)

    def _path(self, content_hash: str) -> Path:
        if not isinstance(content_hash, str) or not _HASH.fullmatch(content_hash):
            raise BlobError("a SHA-256 hex digest is required")
        path = self.root / content_hash[:2] / content_hash[2:4] / content_hash
        if not path.resolve().is_relative_to(self.root.resolve()):
            raise BlobError("blob path escapes the root")
        return path

    def put(self, content: bytes) -> str:
        """Idempotent and atomic: write to a unique temporary name, fsync, then rename into place."""
        digest = sha256(content).hexdigest()
        path = self._path(digest)
        if path.exists():
            return digest
        for directory in (path.parent.parent, path.parent):                           # every level is created owner-only (mkdir's mode applies to the leaf alone)
            directory.mkdir(mode=0o700, exist_ok=True)
            os.chmod(directory, 0o700)
        temporary = path.parent / f".{digest}.{os.getpid()}.{os.urandom(4).hex()}.tmp"
        try:
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)          # licensed text is readable by the owner only
            with os.fdopen(fd, "wb") as file:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        return digest

    def get(self, content_hash: str) -> bytes | None:
        path = self._path(content_hash)
        if not path.is_file():
            return None
        content = path.read_bytes()
        if sha256(content).hexdigest() != content_hash:
            raise BlobError("stored blob failed its integrity check")
        return content

    def delete(self, content_hash: str) -> bool:
        path = self._path(content_hash)
        existed = path.exists()
        path.unlink(missing_ok=True)
        return existed

    def exists(self, content_hash: str) -> bool:
        return self._path(content_hash).is_file()

    def temporaries(self) -> list[Path]:
        """Half-written files left by a crash between write and rename. They hold content, so they are collected like any blob."""
        return [path for path in self.root.rglob(".*.tmp") if path.is_file()]

    def delete_temporaries(self) -> int:
        removed = 0
        for path in self.temporaries():
            path.unlink(missing_ok=True)
            removed += 1
        return removed

    def hashes(self) -> set[str]:
        return {path.name for path in self.root.rglob("*") if path.is_file() and _HASH.fullmatch(path.name)}
