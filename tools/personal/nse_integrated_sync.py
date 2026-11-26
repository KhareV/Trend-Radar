#!/usr/bin/env python3
"""Paced, resumable collection of the NSE INTEGRATED FILING results list per security (`https://www.nseindia.com/api/integrated-filing-results?index=equities&type=Integrated Filing- Financials&symbol=<S>`), the
successor of the quarterly results listing (which returns no quarter after 31-Dec-2024). One request per security, >= 3 s apart, honest User-Agent, no cookies, stop on HTTP 401/403/429 or a non-JSON page, no workaround.
Raw list kept gzip with sha256 and retrieval time (`nse-integrated/<SYMBOL>.json.gz`, `manifest.ndjson`); the filings' XBRL instances are then fetched by nse_results_docs_sync.collect (its listing loader reads these
lists through backend/app/forecast/integrated_filing.py). Owner decision ADR-FC-01 (residual terms risk accepted for local derived tables). Local files only.
  --symbols A,B     only these securities;   --refresh-after DAYS   re-fetch a list older than this (default: never re-fetch);   --missing-quarter YYYY-MM-DD   only securities whose stored list lacks that quarter end"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import http.client
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.forecast import integrated_filing as IF       # noqa: E402

RES = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
DIR = RES / "nse-integrated"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
URL = "https://www.nseindia.com/api/integrated-filing-results?index=equities&type=" + urllib.parse.quote("Integrated Filing- Financials") + "&symbol={s}"
DELAY = 3.0


def symbols_in_store(res: Path = RES) -> list[str]:
    return sorted(f.name[: -len(".NS.csv.gz")] for f in (res / "history-max").glob("*.NS.csv.gz"))


def stored_quarters(sym: str, directory: Path) -> set[str]:
    try:
        rows = json.loads(gzip.decompress((directory / f"{sym}.json.gz").read_bytes()))["data"]
    except (OSError, ValueError, KeyError, EOFError):
        return set()
    out = set()
    for r in rows:
        e = IF._qe(r.get("qe_Date"))
        if e:
            out.add(e.isoformat())
    return out


def collect(symbols: list[str], directory: Path = DIR, refresh_after_days: float | None = None, missing_quarter: str | None = None, delay: float = DELAY, opener=urllib.request.urlopen, quiet: bool = False) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    man = directory / "manifest.ndjson"
    last: dict[str, str] = {}
    if man.exists():
        for l in man.read_text().splitlines():
            if l.strip():
                m = json.loads(l)
                last[m["symbol"]] = m["fetched_utc"]
    now = dt.datetime.now(dt.timezone.utc)
    queue = []
    for s in symbols:
        if s in last:
            age = (now - dt.datetime.fromisoformat(last[s].replace("Z", "+00:00"))).total_seconds() / 86400
            if missing_quarter:
                if missing_quarter in stored_quarters(s, directory):
                    continue
            elif refresh_after_days is None or age < refresh_after_days:
                continue
        queue.append(s)
    n = errors = 0
    stopped = None
    with man.open("a") as mf:
        i = 0
        while i < len(queue):
            s = queue[i]
            try:
                with opener(urllib.request.Request(URL.format(s=urllib.parse.quote(s)), headers={"User-Agent": UA, "Accept": "application/json"}), timeout=60) as r:
                    raw = r.read()
                data = json.loads(raw)
                if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                    raise ValueError("not an integrated-filing list")
                fn = directory / f"{s}.json.gz"
                new_rows = len(data["data"])
                if fn.exists():                                               # the earlier list is kept as a vintage when the exchange's list changed (revisions, corrections): nothing the exchange said is ever overwritten unseen
                    try:
                        old = json.loads(gzip.decompress(fn.read_bytes()))["data"]
                        new_rows = len({str(r.get("seq_Id")) for r in data["data"]} - {str(r.get("seq_Id")) for r in old})
                    except (OSError, ValueError, KeyError, EOFError):
                        pass
                    if hashlib.sha256(raw).hexdigest() != hashlib.sha256(gzip.decompress(fn.read_bytes())).hexdigest():
                        (directory / "_versions").mkdir(exist_ok=True)
                        (directory / "_versions" / f"{s}.{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json.gz").write_bytes(fn.read_bytes())
                fn.write_bytes(gzip.compress(raw))
                mf.write(json.dumps({"symbol": s, "fetched_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ") if n == 0 else dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "n": len(data["data"]), "new_rows": new_rows, "sha256": hashlib.sha256(raw).hexdigest()}) + "\n")
                mf.flush()
                errors, n, i = 0, n + 1, i + 1
                if n % 25 == 0 and not quiet:
                    print(time.strftime("%H:%M:%S"), "fetched", n, "of", len(queue), "up to", s, flush=True)
            except urllib.error.HTTPError as e:
                if e.code in (401, 403, 429):
                    stopped = f"HTTP_{e.code}"
                    break
                errors += 1
            except ValueError:
                stopped = "NOT_JSON_OR_NOT_A_LIST"
                break
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
                errors += 1
            if errors >= 5:
                stopped = "REPEATED_ERRORS"
                break
            if errors:
                time.sleep(min(10, delay * 3))
                continue
            time.sleep(delay)
    return {"fetched": n, "stopped": stopped, "queue": len(queue)}


FIRST_QUARTER = dt.date(2025, 3, 31)
OPEN_AFTER_DAYS = 10                   # the earliest filings arrive about ten days after a quarter end
GIVE_UP_AFTER_DAYS = 30                # stop polling a laggard this long after its filing deadline (45 days; 60 for the year-end quarter)


def latest_open_quarter(today: dt.date) -> dt.date | None:
    """the latest quarter end whose filing window has opened (first filings expected), not before the first integrated quarter."""
    best = None
    for y in (today.year - 1, today.year):
        for m, d in ((3, 31), (6, 30), (9, 30), (12, 31)):
            q = dt.date(y, m, d)
            if q >= FIRST_QUARTER and q + dt.timedelta(days=OPEN_AFTER_DAYS) <= today and (best is None or q > best):
                best = q
    return best


def refresh(today: dt.date | None = None, cap: int = 200, directory: Path = DIR, symbols: list[str] | None = None, **kw) -> dict:
    """the WEEKLY pass: poll only securities whose stored list still lacks the latest open quarter (never-fetched securities first, then the least recently polled), at most `cap` lists, and only while the
    quarter is inside its filing window plus GIVE_UP_AFTER_DAYS. A normal week outside results season therefore costs no request at all."""
    today = today or dt.date.today()
    q = latest_open_quarter(today)
    if q is None:
        return {"polled": 0, "quarter": None, "stopped": None, "fetched": 0}
    deadline = q + dt.timedelta(days=60 if q.month == 3 else 45)
    syms = symbols if symbols is not None else symbols_in_store()
    last: dict[str, str] = {}
    man = directory / "manifest.ndjson"
    if man.exists():
        for l in man.read_text().splitlines():
            if l.strip():
                m = json.loads(l)
                last[m["symbol"]] = m["fetched_utc"]
    never = [s for s in syms if s not in last]
    laggards = [] if today > deadline + dt.timedelta(days=GIVE_UP_AFTER_DAYS) else sorted((s for s in syms if s in last and q.isoformat() not in stored_quarters(s, directory)), key=lambda s: last[s])
    order = (never + laggards)[:cap]
    if not order:
        return {"polled": 0, "quarter": q.isoformat(), "stopped": None, "fetched": 0}
    out = collect(order, directory, missing_quarter=q.isoformat(), quiet=True, **kw)
    return {"polled": len(order), "quarter": q.isoformat(), "stopped": out["stopped"], "fetched": out["fetched"]}


REVISIT_WINDOW_DAYS = 120               # a revision is most likely while the filing is recent (median 9 days, 90th percentile 108 days after the original in the stored data, longest 462)
REVISIT_RECENT_CAP = 40                 # lists re-polled per weekly run among issuers with a recent filing (least recently polled first)
REVISIT_SWEEP_CAP = 10                  # plus a slow rotating sweep over all other issuers, so a very late revision is still found (about every 50 weeks per issuer)


def _latest_publication(sym: str, directory: Path) -> dt.date | None:
    try:
        rows = json.loads(gzip.decompress((directory / f"{sym}.json.gz").read_bytes()))["data"]
    except (OSError, ValueError, KeyError, EOFError):
        return None
    best = None
    for r in rows:
        v = r.get("revised_Date") if str(r.get("type_Sub") or "").lower() == "revision" else r.get("broadcast_Date")
        m = IF._qe(str(v or "")[:11].strip()) if v else None                  # 'dd-Mon-yyyy hh:mm:ss' / 'dd-MON-yyyy ...'
        if m and (best is None or m > best):
            best = m
    return best


def revisit(today: dt.date | None = None, directory: Path = DIR, symbols: list[str] | None = None, recent_cap: int = REVISIT_RECENT_CAP, sweep_cap: int = REVISIT_SWEEP_CAP, **kw) -> dict:
    """the bounded REVISION pass. `refresh` only visits issuers still missing the latest quarter, so an issuer already complete would never be looked at again and a later revision would stay undiscovered. This pass
    re-polls (a) up to `recent_cap` issuers with a filing published within REVISIT_WINDOW_DAYS, least recently polled first, and (b) up to `sweep_cap` other issuers, least recently polled first. New rows (revisions) are
    detected by filing id; the earlier list is kept as a vintage; the revision's documents are fetched by the normal document pass. Same source limits: paced, honest User-Agent, stop on refusal."""
    today = today or dt.date.today()
    syms = symbols if symbols is not None else symbols_in_store()
    last: dict[str, str] = {}
    man = directory / "manifest.ndjson"
    if man.exists():
        for l in man.read_text().splitlines():
            if l.strip():
                m = json.loads(l)
                last[m["symbol"]] = m["fetched_utc"]
    known = [s for s in syms if s in last]
    recent, other = [], []
    for s in known:
        lp = _latest_publication(s, directory)
        (recent if lp is not None and (today - lp).days <= REVISIT_WINDOW_DAYS else other).append(s)
    pick = sorted(recent, key=lambda s: last[s])[:recent_cap] + sorted(other, key=lambda s: last[s])[:sweep_cap]
    if not pick:
        return {"polled": 0, "stopped": None, "fetched": 0, "new_rows": 0}
    before = len(man.read_text().splitlines()) if man.exists() else 0
    out = collect(pick, directory, refresh_after_days=0, quiet=True, **kw)
    new_rows = sum(json.loads(l).get("new_rows", 0) for l in man.read_text().splitlines()[before:] if l.strip())
    return {"polled": len(pick), "stopped": out["stopped"], "fetched": out["fetched"], "new_rows": new_rows}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols")
    ap.add_argument("--refresh-after", type=float)
    ap.add_argument("--missing-quarter")
    a = ap.parse_args()
    syms = a.symbols.split(",") if a.symbols else symbols_in_store()
    out = collect(syms, refresh_after_days=a.refresh_after, missing_quarter=a.missing_quarter)
    print(json.dumps(out))
    return 2 if out["stopped"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
