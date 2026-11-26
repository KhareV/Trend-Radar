"""Explicit operator commands for the P15 archive: ``python -m app.research.archive_cli upgrade|downgrade|status|verify|recover|list``.
Nothing runs at application start-up; nothing here fetches from a provider."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.research.archive import ArchiveStore
from app.research.archive_contracts import ArchiveError


def store_from_env() -> ArchiveStore:
    db, root = os.getenv("TR_ARCHIVE_DB_PATH"), os.getenv("TR_ARCHIVE_ROOT")
    for value in (db, root):
        if not value or not Path(value).is_absolute() or any(p.casefold() in ("public", "static") for p in Path(value).resolve().parts):
            raise ArchiveError("ARCHIVE_UNCONFIGURED", 503)
    Path(db).parent.mkdir(parents=True, exist_ok=True)
    Path(root).mkdir(parents=True, exist_ok=True)
    return ArchiveStore(create_engine(f"sqlite:///{db}", poolclass=NullPool, connect_args={"timeout": 5}), Path(root))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.research.archive_cli")
    parser.add_argument("command", choices=("upgrade", "downgrade", "status", "verify", "recover", "list"))
    parser.add_argument("--dataset", help="dataset id for verify")
    args = parser.parse_args(argv)
    try:
        store = store_from_env()
        if args.command == "upgrade":
            store.upgrade()
        elif args.command == "downgrade":
            store.downgrade()
        elif args.command == "recover":
            print(json.dumps({"recovery": store.recover()}))
        elif args.command == "verify":
            ids = [args.dataset] if args.dataset else [d["dataset_id"] for d in store.datasets()]
            reports = [store.verify(i) for i in ids]
            print(json.dumps({"verified": reports}))
            return 0 if all(r["ok"] for r in reports) else 2
        elif args.command == "list":
            print(json.dumps({"datasets": [{k: d[k] for k in ("dataset_id", "kind", "vintage", "rights_mode", "status", "record_count")} for d in store.datasets()]}))
        print(json.dumps({"state": store.state(), "network": "NONE", "providers": "NONE"}))
        return 0
    except ArchiveError as exc:
        print(json.dumps({"error": exc.code}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
