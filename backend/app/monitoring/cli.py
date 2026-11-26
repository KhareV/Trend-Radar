"""Explicit operator commands for the P14 monitoring store: ``python -m app.monitoring.cli upgrade|downgrade|status``.

Nothing runs at import or application start. The database path comes from ``TR_MONITOR_DB_PATH`` (an absolute path outside any ``public`` directory);
the file is created private (0600) and a file holding other applications' tables is refused.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.monitoring.store import MonitorError, MonitorStore


def store_from_env() -> MonitorStore:
    db = os.getenv("TR_MONITOR_DB_PATH")
    if not db or not Path(db).is_absolute() or "public" in Path(db).resolve().parts:
        raise MonitorError("MONITOR_STORE_UNCONFIGURED", 503)
    path = Path(db)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.touch(mode=0o600)
    os.chmod(path, 0o600)
    return MonitorStore(create_engine(f"sqlite:///{path}", poolclass=NullPool, connect_args={"timeout": 5}))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.monitoring.cli")
    parser.add_argument("command", choices=("upgrade", "downgrade", "status", "compact"))
    args = parser.parse_args(argv)
    try:
        store = store_from_env()
        if args.command == "upgrade":
            store.upgrade()
        elif args.command == "downgrade":
            store.downgrade()
        elif args.command == "compact":
            store.compact()
        print(json.dumps({"state": store.state(), "delivery": "DISABLED_BY_DEFAULT"}))
        return 0
    except MonitorError as exc:
        print(json.dumps({"error": exc.code}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
