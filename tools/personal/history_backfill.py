#!/usr/bin/env python3
"""Resumable, rate-limited daily-history backfill into a SEPARATE research store (private-data/research/history-max); the published scan generation is never touched.

Authorisation: the owner directed this on 19 Nov 2026 (personal, local-only use). Yahoo's terms still restrict automated collection without its permission; that is the owner's decision and risk, recorded in
docs/forecasting/data-source-access-and-vintages.md. Conduct: one request at a time, a fixed pause between requests, and an immediate stop on any rate-limit / authentication / block signal (no retries to
get round it, no identity rotation, no concurrency). Stores RAW OHLC (auto_adjust=False), Adj Close, dividends and splits separately: the conventions are never mixed. Each file is gzip CSV; a manifest records
sha256, rows, first/last date, fetch time, library version and request parameters."""
from __future__ import annotations

import argparse
import datetime
import gzip
import hashlib
import json
import random
import sys
import time
from pathlib import Path

import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parents[2]
BASE = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
EXPORT = BASE.parent / "fresh-scan/export/stocks"
PAUSE_S = 1.0
STOP_MARKERS = ("429", "too many requests", "rate limit", "ratelimit", "401", "403", "forbidden", "unauthorized", "blocked")


def universe() -> list[tuple[str, str]]:
    out = []
    for p in sorted(EXPORT.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        s = d.get("stock") if isinstance(d, dict) else None
        s = s[0] if isinstance(s, list) and s else s
        if isinstance(s, dict) and s.get("ticker"):
            out.append((s["ticker"], s.get("sector") or "UNKNOWN"))
    return out


def probe_sample(u, n=16, seed=20261119):
    """Seeded, sector-stratified, fixed BEFORE any retrieval: round-robin over sectors in a seeded order."""
    rng = random.Random(seed)
    by = {}
    for t, s in u:
        by.setdefault(s, []).append(t)
    sectors = sorted(by)
    rng.shuffle(sectors)
    for s in sectors:
        by[s].sort()
        rng.shuffle(by[s])
    pick = []
    while len(pick) < n and any(by.values()):
        for s in sectors:
            if by[s] and len(pick) < n:
                pick.append(by[s].pop())
    return pick


def fetch_one(sym: str) -> pd.DataFrame:
    df = yf.Ticker(sym).history(period="max", interval="1d", auto_adjust=False, actions=True, raise_errors=True)
    return df


def run(symbols: list[str], out: Path, limit_failures: int = 3, refresh: bool = False) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    man_path = out / "manifest.ndjson"
    done = set()
    if man_path.exists() and not refresh:
        done = {json.loads(l)["symbol"] for l in man_path.read_text().splitlines() if l.strip()}
    stats = {"fetched": 0, "skipped_done": 0, "empty": 0, "failed": [], "stopped": None}
    consecutive = 0
    for sym in symbols:
        if sym in done:
            stats["skipped_done"] += 1
            continue
        try:
            df = fetch_one(sym)
        except Exception as exc:       # noqa: BLE001
            msg = f"{type(exc).__name__}: {exc}".lower()
            stats["failed"].append({"symbol": sym, "error": msg[:200]})
            if any(m in msg for m in STOP_MARKERS):
                stats["stopped"] = f"stop signal at {sym}: {msg[:200]}"
                break
            consecutive += 1
            if consecutive >= limit_failures:
                stats["stopped"] = f"{limit_failures} consecutive failures"
                break
            time.sleep(PAUSE_S)
            continue
        consecutive = 0
        if df is None or df.empty:
            stats["empty"] += 1
            rec = {"symbol": sym, "rows": 0}
        else:
            df = df.copy()
            df.index = pd.to_datetime(df.index).tz_localize(None).normalize() if getattr(df.index, "tz", None) is not None else pd.to_datetime(df.index).normalize()
            df.index.name = "date"
            fn = out / (sym.replace("/", "_") + ".csv.gz")
            with gzip.open(fn, "wt", encoding="utf-8", newline="") as fh:
                df.to_csv(fh)
            rec = {"symbol": sym, "rows": int(len(df)), "first": str(df.index[0].date()), "last": str(df.index[-1].date()), "sha256": hashlib.sha256(fn.read_bytes()).hexdigest(), "columns": list(df.columns)}
        rec.update({"fetched_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "yfinance": yf.__version__, "params": "Ticker.history(period='max', interval='1d', auto_adjust=False, actions=True)"})
        with open(man_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
        stats["fetched"] += 1
        time.sleep(PAUSE_S)
    return stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("probe", "backfill"), required=True)
    ap.add_argument("--out", type=Path, default=BASE / "history-max")
    ap.add_argument("--refresh", action="store_true", help="re-fetch every symbol in full (adjusted history can shift after dividends/splits, so a partial append would mix conventions); later manifest lines supersede earlier ones")
    a = ap.parse_args()
    u = universe()
    syms = probe_sample(u) if a.mode == "probe" else ["^NSEI", "^CRSLDX"] + [t for t, _ in u]      # price indices as benchmark PROXIES (no TRI is available from this source)
    print("symbols:", len(syms), "first few:", syms[:6])
    if not a.out.resolve().is_relative_to(BASE.resolve()):
        raise SystemExit("--out must be inside the private research directory")
    print(json.dumps(run(syms, a.out, refresh=a.refresh), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
