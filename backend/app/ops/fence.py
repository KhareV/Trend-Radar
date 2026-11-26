"""Private cross-process maintenance fence shared by requests and recovery."""
from contextlib import contextmanager
import fcntl
import os
import stat
from app.ops.config import OpsError


@contextmanager
def shared_workspace(cfg):
    path = cfg.control_root / "workspace.lock"
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except OSError as exc:
        raise OpsError("MAINTENANCE_UNAVAILABLE") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise OpsError("PRIVATE_FIXTURE_STATE_REQUIRED")
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise OpsError("MAINTENANCE_ACTIVE") from exc
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
