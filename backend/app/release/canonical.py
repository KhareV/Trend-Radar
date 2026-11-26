"""Canonical JSON and digests shared by manifests, approvals and candidate identity."""
import hashlib
import json
from datetime import datetime, timezone


def canonical_bytes(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def digest(obj) -> str:
    return hashlib.sha256(canonical_bytes(obj)).hexdigest()


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timezone-aware instant required")
    return value.astimezone(timezone.utc)


def write_text_safely(path, text: str) -> None:
    """Write without following a planted symlink (at the file or any existing parent) and atomically."""
    import os
    from pathlib import Path
    target = Path(path)
    for part in [target, *target.parents]:
        if part.exists() and part.is_symlink():
            raise OSError(f"refusing to write through a symlink: {part}")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + f".tmp{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            tmp.unlink()
