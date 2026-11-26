"""The main personal workspace (`stocks`): ONE persistent workspace holding the owner's real scans as verified v2 generations.

Everything that publishes goes through the accepted pipeline: P01 membership (backend/data/nifty500.csv) -> the frozen v1 kernel's output -> the scan's member accounting -> the P03 orchestrator
(backend/app/scans/orchestrator.py) -> one atomic generation that the v2 serving layer and the LEGACY_V1_VIEW then serve. This module only prepares inputs and the workspace around it.

Rights: the data is the OWNER'S OWN saved scan, held under an owner grant (local viewing only; see backend/app/scans/rights.py). That grant is a record in the workspace, verified by content hash
every time the data is opened. It is not a licence and not a provider approval."""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
sys.path.insert(0, str(BACKEND))

SCHEMA = "TR_PERSONAL_WORKSPACE_V1"
MARKER = ".trendradar-workspace.json"
STATE = "world-state.json"
PROFILE = "stocks"
NIFTY_CSV = BACKEND / "data" / "nifty500.csv"
GRANT_TEXT = ("The owner of this workstation grants THEMSELVES, on this one machine, the right to ingest, retain and display their own saved scans of NSE stocks inside this private workspace "
              "for personal local viewing only. No redistribution, publication, third-party AI processing, backtesting claims or commercial use is granted. The data provider's own terms were "
              "never reviewed and remain UNDOCUMENTED; this grant does not resolve them. Recorded at the owner's instruction (10 Nov 2026) that their saved scan be used in the v2 system.")
LEGACY_GRANT_TEXTS = ("The owner of this workstation grants THEMSELVES, on this one machine, the right to ingest, retain and display the saved legacy scan in frontend/public/data "
                      "(or its private copy) inside this private workspace for personal viewing only. No redistribution, publication, third-party AI processing, backtesting or "
                      "commercial use is granted. The data provider's own terms were never reviewed and remain UNDOCUMENTED; this grant does not resolve them.")


def workspace_path(home: Path) -> Path:
    return home.resolve() / "workspaces" / PROFILE


def is_complete(ws: Path) -> bool:
    try:
        return json.loads((ws / MARKER).read_text()).get("complete") is True and (ws / STATE).is_file()
    except (OSError, ValueError):
        return False


def read_state(ws: Path) -> dict | None:
    try:
        return json.loads((ws / STATE).read_text()) if is_complete(ws) else None
    except (OSError, ValueError):
        return None


def _store_files(ws: Path) -> list[str]:
    return sorted(str(p.relative_to(ws)) for p in ws.rglob("*") if p.is_file() and p.suffix in (".sqlite", ".db"))


def ensure_workspace(home: Path) -> Path:
    """Create the private workspace skeleton (stores, grant record) if it does not exist. Never replaces or resets an existing one."""
    from app.ops.config import register_personal_root
    from app.scans import rights as R
    ws = workspace_path(home)
    ws.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(ws, 0o700)
    register_personal_root(ws)
    grant = ws / R.GRANT_FILE
    legacy_txt = ws / "owner-grant.txt"
    if not grant.exists():
        carried = legacy_txt.exists() and legacy_txt.read_text().startswith(LEGACY_GRANT_TEXTS)       # the owner's earlier recorded decision (an older workspace) is carried over, not re-invented
        if legacy_txt.exists() and not carried:
            raise SystemExit(f"{legacy_txt} exists but is not the recorded owner grant; refusing to create a new grant over it. Nothing was changed.")
        if not carried and (ws / "screen" / "serving.sqlite").exists():
            raise SystemExit(f"the owner grant {grant} is missing from a workspace that already holds data. A deleted grant is a revocation and is never re-created silently; nothing was changed. "
                             "Restore it from a backup, or move the workspace aside to start a new one.")
        grant.write_text(json.dumps(R.grant_body(GRANT_TEXT), indent=1))
        os.chmod(grant, 0o600)
    return ws


def open_store(ws: Path):
    """The workspace's generation store, in personal mode. Registers the owner grant first (hash-verified); refuses if the record is missing or altered."""
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    from app.ops.config import register_personal_root
    from app.scans import rights as R
    from app.scans.generations import GenerationStore
    register_personal_root(ws)
    try:
        R.register_owner_grant(ws / R.GRANT_FILE)
    except R.GrantError as exc:
        print(f"OWNER GRANT MISSING OR ALTERED: {ws / R.GRANT_FILE} ({exc}). Your saved scan is not opened. Nothing was changed. Restore it from a backup.", file=sys.stderr, flush=True)
        raise SystemExit(3)
    screen = ws / "screen"
    store = GenerationStore(create_engine(f"sqlite:///{screen / 'serving.sqlite'}", poolclass=NullPool, connect_args={"timeout": 10}), screen / "private", rights_mode=R.PERSONAL)
    store.upgrade()
    return store


# ------------------------------------------------------------------ inputs
def _utc(text: str) -> datetime:
    """The original scanner stores naive UTC timestamps (datetime.utcnow()); make that explicit."""
    dt = datetime.fromisoformat(str(text).replace("Z", "+00:00").replace(" ", "T"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def bundles_from_export(src: Path):
    """The original exporter's folder (leaderboard.json, stocks/*.json, status.json) -> kernel bundles. Files that cannot be trusted (unreadable, malformed, another scan date) are SKIPPED and
    reported; nothing is repaired or filled in. Returns (bundles, scan_date, completed_at, scan_members, report)."""
    from collections import Counter
    from app.scans.orchestrator import ScanBundle
    rows = {r["ticker"]: r for r in json.loads((src / "leaderboard.json").read_text()) if isinstance(r, dict) and isinstance(r.get("ticker"), str)}
    files = sorted(f for f in (src / "stocks").glob("*.json") if f.name != "index.json" and f.is_file() and not f.is_symlink())
    if not files:
        raise SystemExit(f"no saved stock files under {src / 'stocks'}")
    status = json.loads((src / "status.json").read_text())
    parsed, skipped = {}, []
    for f in files:
        try:
            if f.stat().st_size > 20_000_000:
                raise ValueError("file larger than 20 MB")
            d = json.loads(f.read_text())
            stock, chart = d["stock"], d.get("chart")
            t = stock["ticker"]
            if not isinstance(t, str) or t not in rows or not isinstance(stock.get("scan_date"), str):
                raise ValueError("ticker not in the leaderboard or scan_date missing")
            if chart is not None and not (isinstance(chart, dict) and isinstance(chart.get("candles"), list)):
                raise ValueError("chart shape")
            parsed[t] = (stock, chart)
        except Exception as exc:                                   # noqa: BLE001 - report and continue
            skipped.append((f.name, f"{type(exc).__name__}: {str(exc)[:80]}"))
    scan_date = Counter(s["scan_date"] for s, _ in parsed.values()).most_common(1)[0][0]
    bundles = {}
    for t, (stock, chart) in parsed.items():
        if stock["scan_date"] != scan_date:
            skipped.append((t, f"scan date {stock['scan_date']} differs from {scan_date}"))
            continue
        bundles[t] = ScanBundle(t, rows[t], stock, chart)
    acc = status.get("accounting") or {}
    members = {t: (v["disposition"], v["reason"]) for t, v in (acc.get("not_scored") or {}).items()} or None
    report = {"files": len(files), "imported": len(bundles), "skipped": skipped, "scan_status_tickers": status.get("tickers_scanned"), "scan_date": scan_date}
    return bundles, date.fromisoformat(scan_date), _utc(status.get("last_completed_at") or f"{scan_date}T00:00:00"), members, report


def members_from_price_db(db_path: Path, csv_text: str, scored: set[str]) -> dict:
    """Evidence-based dispositions for the members that have no score, from the scan's own price table (opened read-only): rows present, usable closes present. Nothing is guessed."""
    import csv as _csv
    import sqlite3
    from io import StringIO
    from app.scans import accounting as A
    db = sqlite3.connect(str(db_path))
    db.execute("PRAGMA query_only=ON")
    out = {}
    for row in _csv.DictReader(StringIO(csv_text)):
        t = (row.get("Symbol") or "").strip().upper() + ".NS"
        if t in scored:
            continue
        rows, closes = db.execute("SELECT COUNT(*), SUM(close IS NOT NULL) FROM daily_prices WHERE ticker=?", (t,)).fetchone()
        verdict = A.classify_member(row.get("Company Name"), row.get("ISIN Code"), int(closes or 0), int(rows or 0))
        out[t] = verdict or (A.FAILED, "has enough closes but no score was recorded")
    db.close()
    return out


def bundles_from_scan_db():
    """Inside a process whose get_engine() is the scan database (see refresh_scan.py): build the kernel bundles with the original exporter's own builders. No recomputation."""
    from app.api.routes import build_chart_payload, build_leaderboard_payload, build_stock_payload
    from app.database import get_engine, get_last_completed_scan, get_scan_members
    from app.scans.orchestrator import ScanBundle
    engine = get_engine()
    last = get_last_completed_scan(engine)
    if last is None:
        raise SystemExit("no completed scan in the scan database")
    rows = build_leaderboard_payload(engine, limit=100_000)
    bundles, skipped = {}, []
    for row in rows:
        t = row.get("ticker")
        if not t:
            continue
        try:
            stock = build_stock_payload(t, engine)
            if stock is None:
                skipped.append((t, "no per-stock record"))
                continue
            try:
                chart = build_chart_payload(t, days=365)
            except Exception:                                      # noqa: BLE001
                chart = None
            bundles[t] = ScanBundle(t, row, stock, chart)
        except Exception as exc:                                   # noqa: BLE001
            skipped.append((t, f"{type(exc).__name__}: {str(exc)[:80]}"))
    scan_date = max(str(r.get("scan_date")) for r in rows)
    report = {"files": len(rows), "imported": len(bundles), "skipped": skipped, "scan_status_tickers": last.get("tickers_scanned"), "scan_date": scan_date}
    return bundles, date.fromisoformat(scan_date), _utc(str(last["finished_at"])), get_scan_members(engine), report


# ------------------------------------------------------------------ publish
def report_line(report: dict, result) -> str:
    sk = report["skipped"]
    extra = f"; {len(sk)} skipped ({', '.join(f'{n}: {why}' for n, why in sk[:3])}{'…' if len(sk) > 3 else ''})" if sk else ""
    return (f"{result.counts.get('SCORED', 0)} scored of {result.counts['members']} members (universe rows {result.universe['input']}, excluded by P01 {result.universe['excluded']}); "
            f"latest price bar {result.session_date}; the scan ran on {report['scan_date']}{extra}")


def publish(home: Path, bundles, scan_members, scan_date: date, completed_at: datetime, source_label: str, report: dict, min_scored_fraction: float = 0.95):
    """Publish one verified generation into the workspace (creating it on first use). The previous generation stays in the store; a failure leaves it active."""
    from app.scans.orchestrator import publish_scan
    from app.serving.snapshot import build_snapshot
    ws = ensure_workspace(home)
    from tests import p19_world as W                               # builds the (empty) context and monitor stores; the same helper the accepted worlds use
    screen = ws / "screen"
    first = not is_complete(ws)
    W.build_context(screen)
    store = open_store(ws)
    result = publish_scan(store, csv_text=NIFTY_CSV.read_text(encoding="utf-8-sig"), bundles=bundles, scan_members=scan_members, scan_date=scan_date, scan_completed_at=completed_at,
                          source_label=source_label, min_scored_fraction=min_scored_fraction)
    build_snapshot(store, screen / "snapshot")
    if first:
        from tests.ops_fixture import activate_fixture
        os.environ["TR_OPS_SNAPSHOT_ROOT"] = str(screen / "snapshot")
        activate_fixture(screen)
    state = {"schema": SCHEMA, "profile": PROFILE, "env": {}, "stores": _store_files(ws), "data": "OWNER_HELD_SAVED_SCAN_REAL", "session_date": result.session_date, "scan_date": report["scan_date"],
             "stocks": result.counts.get("SCORED", 0), "source": source_label, "published_at": datetime.now(timezone.utc).isoformat(), "scan_run_id": result.scan_run_id}
    (ws / STATE).write_text(json.dumps(state, indent=1, sort_keys=True))
    os.chmod(ws / STATE, 0o600)
    (ws / MARKER).write_text(json.dumps({"schema": SCHEMA, "complete": True, "profile": PROFILE}, indent=1))      # written LAST on first creation
    return result


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Publish the owner's saved scan (an exporter folder) into the stocks workspace as one verified v2 generation.")
    ap.add_argument("action", choices=("publish-export",))
    ap.add_argument("--home", type=Path, required=True)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--min-scored-fraction", type=float, default=0.95)
    ap.add_argument("--scan-db", type=Path, default=None, help="the scan's SQLite file (read only): used to record WHY each unscored member has no score")
    a = ap.parse_args()
    home = a.home.resolve()
    if home.is_relative_to(REPO.resolve()):
        raise SystemExit("--home must be outside the repository")
    for noisy in ("TR_OPS_AUTH_MODE", "TR_OPS_FIXTURE_MODE", "TR_OPS_ROOT"):
        os.environ.pop(noisy, None)
    os.environ.update(AUTO_SCAN_ON_STARTUP="false", DISABLE_SCHEDULER="1", STATIC_EXPORT_DIR="")
    bundles, scan_date, completed_at, members, report = bundles_from_export(a.source)
    if a.scan_db and members is None:
        members = members_from_price_db(a.scan_db, NIFTY_CSV.read_text(encoding="utf-8-sig"), set(bundles))
    result = publish(home, bundles, members, scan_date, completed_at, "v1 exporter output (saved scan)", report, a.min_scored_fraction)
    print(f"published generation {result.scan_run_id}: {report_line(report, result)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
