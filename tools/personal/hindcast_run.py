#!/usr/bin/env python3
"""Run the pre-registered hindcast on the saved real scan export (local files only; no network, no provider call). Output goes to the private data directory; a summary is written to docs/forecasting."""
from __future__ import annotations

import argparse
import datetime
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.forecast.hindcast import to_data            # noqa: E402
from app.forecast.hindcast_run import load_prereg_sha, run   # noqa: E402
from app.forecast.targets import build_panel          # noqa: E402


def load(export: Path):
    charts, vols = {}, {}
    for f in sorted((export / "stocks").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        chart = d.get("chart") if isinstance(d, dict) else None
        cand = (chart or {}).get("candles") if isinstance(chart, dict) else None
        if not cand:
            continue
        t = f.stem
        charts[t] = {"candles": cand}
        vols[t] = {c["time"]: c.get("volume") for c in cand if isinstance(c.get("time"), str)}
    return charts, vols


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--export", type=Path, default=Path.home() / "Library/Application Support/TrendRadar/private-data/fresh-scan/export")
    ap.add_argument("--out", type=Path, default=None, help="fresh run directory (default: private-data/research/hindcast-<UTC stamp>)")
    a = ap.parse_args()
    charts, vols = load(a.export)
    panel = build_panel(charts)
    data = to_data(panel, vols)
    load_prereg_sha(ROOT / "docs/forecasting/preregistration.json")
    base = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
    out = a.out or base / ("hindcast-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    if not out.resolve().is_relative_to(base.resolve()):
        raise SystemExit("--out must be inside the private research directory (per-security ledgers must never land in the repository)")
    r = run(data, out, scan_ref=str(a.export))
    latest = base / "hindcast-latest"
    latest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(out / "summary.json", latest / "summary.json")           # the page reads this pointer; the run directory with its ledgers is never modified
    print(json.dumps({k: r[k] for k in ("sessions", "securities", "overall_state", "ledgers")}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
