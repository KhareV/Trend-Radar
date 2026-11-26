#!/usr/bin/env python3
"""ONE-SHOT, MANUAL refresh of the owner's saved scan. This is the only place in the personal workstation that contacts a market-data provider.

    refresh_scan.py --home DIR --yes-contact-yahoo

What it does, exactly: runs the original v1 scanner ONCE (backend/app/scanner.py) for the Nifty 500 universe in backend/data/nifty500.csv plus the ^NSEI benchmark. That downloads
prices and fundamentals from Yahoo Finance through the `yfinance` library (hosts such as query1/query2.finance.yahoo.com), computes the scores, and exports JSON.
EVERYTHING it writes goes to <home>/private-data/fresh-scan (mode 0700): a private fixture ops root with the SQLite file, and the export folder. It never writes into the repository (STATIC_EXPORT_DIR is redirected;
the tracked frontend/public/data is not touched), never schedules anything, never sends anything anywhere, and never runs unless the flag above is given.
Yahoo's terms for this use are UNDOCUMENTED; running it is the owner's own decision for personal local viewing. Nothing else here calls the network."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
KEEP = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "TZ")


def dest(home: Path) -> Path:
    return home.resolve() / "private-data" / "fresh-scan"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--home", type=Path, required=True)
    ap.add_argument("--yes-contact-yahoo", action="store_true", help="required: acknowledges that this contacts Yahoo Finance once")
    a = ap.parse_args()
    home = a.home.resolve()
    if not a.yes_contact_yahoo:
        print("Refusing to run: this contacts Yahoo Finance (via yfinance) to download fresh prices for ~500 stocks. Re-run with --yes-contact-yahoo.", file=sys.stderr)
        return 2
    if home.is_relative_to(REPO.resolve()):
        print("--home must be outside the repository", file=sys.stderr)
        return 2
    out = dest(home)
    (home / "private-data").mkdir(parents=True, exist_ok=True, mode=0o700)
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    (out / "export").mkdir(exist_ok=True, mode=0o700)
    env = {k: os.environ[k] for k in KEEP if k in os.environ}
    env.update({"SQLITE_DB_PATH": str(out / "scan.sqlite"), "STATIC_EXPORT_DIR": str(out / "export"), "AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1", "PYTHONUNBUFFERED": "1"})
    print(f"Scanning once. Results go to {out} (the repository is not touched). This takes several minutes ...", flush=True)
    # The legacy scanner's database layer is behind the accepted P20 boundary: it only opens a database inside a private fixture ops root. Give it one, inside the fresh-scan folder.
    code = ("import os, sys, logging\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])\n"
            "import serve_workstation as SW\n"
            "out = Path(sys.argv[3]); SW.register_root(out)\n"
            "import app.ops.config as C\n"
            "cfg = C.initialize_fixture(out / 'ops-root')\n"
            "os.environ.update(TR_OPS_AUTH_MODE='DISPOSABLE_FIXTURE', TR_OPS_FIXTURE_MODE='1', TR_OPS_ROOT=str(cfg.root), TR_OPS_FIXTURE_CAPABILITY=cfg.capability, SQLITE_DB_PATH=str(cfg.root / 'scan.sqlite'))\n"
            "logging.basicConfig(level=logging.INFO, format='%(message)s')\n"
            "from app.scanner import run_full_scan\n"
            "r = run_full_scan(); print('SCAN RESULT', r)\n"
            "if r.get('scanned', 0) <= 0: sys.exit(1)\n"
            "import stocks_workspace as SWK\n"
            "bundles, scan_date, completed_at, members, report = SWK.bundles_from_scan_db()\n"
            "result = SWK.publish(Path(sys.argv[4]), bundles, members, scan_date, completed_at, 'v1 scanner (yfinance)', report)\n"
            "print('PUBLISHED', result.scan_run_id, SWK.report_line(report, result))\n")
    env.pop("SQLITE_DB_PATH", None)
    r = subprocess.run([str(BACKEND / ".venv312" / "bin" / "python"), "-c", code, str(BACKEND), str(REPO / "tools" / "personal"), str(out), str(home)], cwd=BACKEND, env={**env, "PYTHONPATH": str(BACKEND)})
    if r.returncode != 0:
        print("The scan or its publication did not complete; the previously published generation is unchanged.", file=sys.stderr)
        return 1
    print("Scan finished and published as a new verified generation.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
