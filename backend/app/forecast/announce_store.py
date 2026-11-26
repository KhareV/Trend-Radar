"""Append-only store and incremental sync logic for the public NSE corporate-announcements feed (docs/forecasting/final-plan/DATA_REFRESH_AND_ANNOUNCEMENTS_PLAN.md). Raw records are never edited: every
accepted batch becomes one immutable chunk file (written to a temporary name and renamed), a small SQLite index remembers `(key -> content sha256, version)`, and a changed record is stored as a NEW version while the
original stays. A crash between writing a chunk and committing the index can only produce a duplicate (same key, same version) that readers collapse. The watermark advances only past fully stored chunks. No network
code lives here: `sync` takes an injected `fetch(from_date, to_date) -> list[dict]`, so tests use fake feeds and the real client (tools/personal/nse_announcements_sync.py) stays outside the application."""
from __future__ import annotations

import datetime as dt
import gzip
import contextlib
import hashlib
import json
import os
import sqlite3
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

SCHEMA = "TR_ANN_STORE_V1"
CAP = 10_000                      # a single response this large is treated as possibly truncated and is split
REQUIRED = ("symbol", "an_dt", "desc")
_FMT = "%d-%b-%Y %H:%M:%S"


class Blocked(Exception):
    """the source refused (401/403/429): stop, do not retry around it."""


class SchemaChanged(Exception):
    """the feed no longer looks like the registered schema: nothing is ingested."""


def key_of(rec: dict) -> str:
    sid = rec.get("seq_id")
    if sid not in (None, ""):
        return f"{rec.get('symbol')}|{sid}"
    # no exchange sequence id (old records): identify the announcement by what it says, so two different announcements at the same second never share a key. An edited text then becomes a NEW record (both stay visible):
    # without an id a correction cannot be told from a second announcement, and keeping both is the safe reading.
    text = hashlib.sha256(str(rec.get("attchmntText") or "").encode()).hexdigest()[:12]
    return f"{rec.get('symbol')}|{rec.get('an_dt')}|{rec.get('desc')}|{text}|{rec.get('attchmntFile')}"


def sha_of(rec: dict) -> str:
    return hashlib.sha256(json.dumps(rec, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def event_date(rec: dict) -> dt.date | None:
    try:
        return dt.datetime.strptime(str(rec.get("an_dt", "")).strip(), _FMT).date()
    except ValueError:
        return None


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.chunks = self.root / "chunks"
        self.db_path = self.root / "index.sqlite"
        self.state_path = self.root / "state.json"

    # ---- index -----------------------------------------------------------------------------------------------
    @contextlib.contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        self.root.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.db_path)
        try:
            db.execute("CREATE TABLE IF NOT EXISTS ann (key TEXT PRIMARY KEY, sha TEXT NOT NULL, version INTEGER NOT NULL, event_date TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL)")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def count(self) -> int:
        with self._db() as db:
            return int(db.execute("SELECT COUNT(*) FROM ann").fetchone()[0])

    def symbols_since(self, since: dt.date) -> set[str]:
        """symbols with at least one stored announcement on or after `since` (a coverage check)."""
        with self._db() as db:
            rows = db.execute("SELECT DISTINCT substr(key, 1, instr(key, '|') - 1) FROM ann WHERE event_date >= ?", (since.isoformat(),)).fetchall()
        return {r[0] for r in rows}

    def last_event_date(self) -> dt.date | None:
        with self._db() as db:
            r = db.execute("SELECT MAX(event_date) FROM ann").fetchone()[0]
        return dt.date.fromisoformat(r) if r else None

    # ---- watermark ------------------------------------------------------------------------------------------
    def watermark(self) -> dt.date | None:
        try:
            d = json.loads(self.state_path.read_text())
            return dt.date.fromisoformat(d["watermark_event_date"])
        except (OSError, ValueError, KeyError, TypeError):
            pass
        with self._db() as db:
            r = db.execute("SELECT MAX(event_date) FROM ann").fetchone()[0]
        return dt.date.fromisoformat(r) if r else None

    def set_watermark(self, d: dt.date, now_utc: str) -> None:
        _atomic_write(self.state_path, json.dumps({"schema": SCHEMA, "watermark_event_date": d.isoformat(), "updated_utc": now_utc}).encode())

    # ---- ingest ---------------------------------------------------------------------------------------------
    def ingest(self, rows: list[dict], retrieved_utc: str, label: str) -> dict:
        """validate, version, write one immutable chunk, then commit the index. Returns counts."""
        bad = [r for r in rows if not isinstance(r, dict) or any(not r.get(k) for k in REQUIRED)]
        if rows and len(bad) / len(rows) > 0.05:
            raise SchemaChanged(f"{len(bad)} of {len(rows)} records lack {REQUIRED}")
        good = {}
        for r in rows:
            if isinstance(r, dict) and all(r.get(k) for k in REQUIRED):
                good[(key_of(r), sha_of(r))] = r                 # identical duplicates inside one batch collapse
        out = {"new": 0, "corrections": 0, "unchanged": 0, "invalid": len(bad)}
        lines, upserts = [], []
        pending: dict[str, tuple[str, int]] = {}
        with self._db() as db:
            for (k, sha), r in good.items():
                cur = pending.get(k) or db.execute("SELECT sha, version FROM ann WHERE key = ?", (k,)).fetchone()
                ed = event_date(r)
                if cur is None:
                    out["new"] += 1
                    version = 1
                elif cur[0] != sha:
                    out["corrections"] += 1
                    version = cur[1] + 1
                else:
                    out["unchanged"] += 1
                    upserts.append((k, None, None, ed, "touch"))
                    continue
                lines.append(json.dumps({"key": k, "version": version, "sha256": sha, "retrieved_utc": retrieved_utc, "rec": r}, sort_keys=True, separators=(",", ":"), default=str))
                upserts.append((k, sha, version, ed, "set"))
                pending[k] = (sha, version)
            if lines:
                payload = ("\n".join(lines) + "\n").encode()
                name = f"{label}-{hashlib.sha256(payload).hexdigest()[:16]}.ndjson.gz"
                path = self.chunks / name
                if not path.exists():
                    _atomic_write(path, gzip.compress(payload))
            for k, sha, version, ed, kind in upserts:
                if kind == "touch":
                    db.execute("UPDATE ann SET last_seen = ? WHERE key = ?", (retrieved_utc, k))
                else:
                    db.execute("INSERT INTO ann (key, sha, version, event_date, first_seen, last_seen) VALUES (?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET sha=excluded.sha, version=excluded.version, event_date=excluded.event_date, last_seen=excluded.last_seen",
                               (k, sha, version, ed.isoformat() if ed else None, retrieved_utc, retrieved_utc))
        return out

    # ---- read -----------------------------------------------------------------------------------------------
    def iter_current(self) -> Iterator[tuple[dict, str]]:
        """the latest version of every record as (record, retrieved_utc); duplicates of one (key, version) collapse to the earliest retrieval."""
        best: dict[str, tuple[int, str, dict]] = {}
        for fn in sorted(self.chunks.glob("*.ndjson.gz")):
            try:
                text = gzip.decompress(fn.read_bytes()).decode()
            except (OSError, EOFError):
                continue
            for line in text.splitlines():
                if not line.strip():
                    continue
                w = json.loads(line)
                cur = best.get(w["key"])
                cand = (w["version"], w["retrieved_utc"], w["rec"])
                if cur is None or cand[0] > cur[0] or (cand[0] == cur[0] and cand[1] < cur[1]):
                    best[w["key"]] = cand
        for _, ret, rec in best.values():
            yield rec, ret


def _versions(store: "Store") -> Iterator[tuple[str, int, str, str, dict]]:
    for fn in sorted(store.chunks.glob("*.ndjson.gz")):
        try:
            text = gzip.decompress(fn.read_bytes()).decode()
        except (OSError, EOFError):
            continue
        for line in text.splitlines():
            if line.strip():
                w = json.loads(line)
                yield w["key"], int(w["version"]), str(w["retrieved_utc"]), str(w.get("sha256") or sha_of(w["rec"])), w["rec"]


def iter_known(store: "Store", known_until: str) -> Iterator[tuple[dict, str, int]]:
    """POINT-IN-TIME reader (versioned interface, audit 2026-11-24 I05): for every record identity, the LATEST version among the versions that had been
    retrieved by `known_until` (ISO UTC), as (record, retrieved_utc, version). A later correction or withdrawal does not remove the version that was
    known earlier; it becomes a later event (iter_versions). Deterministic ties: highest version, then earliest retrieval, then sha256.
    Store.iter_current (latest version overall, then filtered by its retrieval time) is the LEGACY reader, kept unchanged for the frozen studies."""
    best: dict[str, tuple[tuple, int, str, dict]] = {}
    for key, ver, ret, sha, rec in _versions(store):
        if ret > known_until:
            continue
        rank = (-ver, ret, sha)                                   # smallest wins: highest version, then earliest retrieval, then sha256
        if key not in best or rank < best[key][0]:
            best[key] = (rank, ver, ret, rec)
    for key in sorted(best):
        _, ver, ret, rec = best[key]
        yield rec, ret, ver


def iter_versions(store: "Store") -> Iterator[tuple[str, int, str, dict]]:
    """every stored version as (key, version, retrieved_utc, record), in retrieval order: later corrections and withdrawals as later events."""
    yield from sorted(((k, v, r, rec) for k, v, r, _, rec in _versions(store)), key=lambda x: (x[2], x[0], x[1]))


def observed_through(store: "Store", known_until: str) -> str | None:
    """the latest retrieval at or before `known_until` (ISO UTC): absence of an event after this moment is UNOBSERVED, not zero. None = no vintage at all."""
    times = [r for _, _, r, _, _ in _versions(store) if r <= known_until]
    return max(times) if times else None


def import_legacy(store: Store, legacy_dir: Path) -> dict:
    """one-time, idempotent import of the per-symbol files written by nse_announcements_backfill.py (their manifest gives the retrieval time)."""
    manifest = {}
    mp = legacy_dir / "manifest.ndjson"
    if mp.exists():
        for line in mp.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                manifest[r["symbol"]] = r.get("fetched_utc", "")
    total = {"new": 0, "corrections": 0, "unchanged": 0, "invalid": 0, "files": 0}
    for fn in sorted(legacy_dir.glob("*.json.gz")):
        sym = fn.name[: -len(".json.gz")]
        try:
            rows = json.loads(gzip.decompress(fn.read_bytes()))
        except (OSError, EOFError, ValueError):
            continue
        if not isinstance(rows, list):
            continue
        r = store.ingest(rows, manifest.get(sym) or "unknown", f"legacy-{sym}")
        for k in ("new", "corrections", "unchanged", "invalid"):
            total[k] += r[k]
        total["files"] += 1
    return total


def sync(store: Store, today: dt.date, fetch: Callable[[dt.date, dt.date], list[dict]], now_utc: str, chunk_days: int = 3, overlap_days: int = 3,
         cap: int = CAP, first_start: dt.date | None = None, pace: Callable[[], None] | None = None) -> dict:
    """incremental market-wide sync from (watermark - overlap) to today in chunks. The watermark advances only after a chunk is stored. Raises Blocked / SchemaChanged without advancing."""
    wm = store.watermark()
    start = (wm - dt.timedelta(days=overlap_days)) if wm else (first_start or today - dt.timedelta(days=30))
    stats = {"requests": 0, "rows_seen": 0, "new": 0, "corrections": 0, "unchanged": 0, "invalid": 0, "from": start.isoformat(), "to": today.isoformat(), "splits": 0}

    def one(a: dt.date, b: dt.date) -> None:
        if pace:
            pace()
        rows = fetch(a, b)
        stats["requests"] += 1
        if len(rows) >= cap and a < b:                           # possibly truncated: split the range
            stats["splits"] += 1
            mid = a + (b - a) // 2
            one(a, mid)
            one(mid + dt.timedelta(days=1), b)
            return
        stats["rows_seen"] += len(rows)
        r = store.ingest(rows, now_utc, f"sync-{a.isoformat()}")
        for k in ("new", "corrections", "unchanged", "invalid"):
            stats[k] += r[k]

    a = start
    while a <= today:
        b = min(a + dt.timedelta(days=chunk_days - 1), today)
        one(a, b)
        store.set_watermark(b, now_utc)                        # only after the chunk (and any splits) is stored
        a = b + dt.timedelta(days=1)
    return stats
