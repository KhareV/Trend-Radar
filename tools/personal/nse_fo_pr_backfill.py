#!/usr/bin/env python3
"""Paced backfill of two NSE archives as COMPACT DERIVED TABLES (ADR-FC-01 option c: honest client, about one request every 1.2 s, stop on
401/403/429 or a non-zip body, nothing re-fetched once stored; raw files are hashed in the manifest and NOT kept, because the disk is nearly full).

  F&O bhavcopy (before 8 Jul 2024: content/historical/DERIVATIVES/YYYY/MON/foDDMONYYYYbhav.csv.zip; from then: content/fo/BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip)
      -> nse-fo/YYYY-MM-DD.csv.gz: stock futures and stock options of the two nearest expiries; options only within +-25% of the underlying
         (UDiFF underlying price; before July 2024 the near-month stock future's settlement price as the proxy)
  PR market-activity zip (archives/equities/bhavcopy/pr/PRddmmyy.zip)
      -> nse-pr/YYYY-MM-DD-bc.csv (the exchange corporate-actions file: series, symbol, record and ex date, purpose with terms)
      -> nse-pr/YYYY-MM-DD-mcap.csv.gz (symbol, series, issue size, close, market cap) where the zip carries an MCAP file
Sessions: the dates of the held CM bhavcopy archive. Usage: nse_fo_pr_backfill.py START END"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import http.client
import io
import json
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
FO, PR = RES / "nse-fo", RES / "nse-pr"
RAW = RES / "nse-fo-pr-raw"                                             # raw zips kept since 25 Nov 2026 (disk freed by the owner)
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
DELAY = 1.2
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


def fo_url(d: dt.date) -> str:
    if d >= dt.date(2024, 7, 8):
        return f"https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
    return f"https://nsearchives.nseindia.com/content/historical/DERIVATIVES/{d.year}/{MON[d.month - 1]}/fo{d.day:02d}{MON[d.month - 1]}{d.year}bhav.csv.zip"


def pr_url(d: dt.date) -> str:
    return f"https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR{d:%d%m%y}.zip"


def fetch(url: str) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
            break
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                raise SystemExit(f"stopping: HTTP {e.code} at {url}")
            return None
        except (urllib.error.URLError, TimeoutError, OSError, http.client.IncompleteRead, http.client.RemoteDisconnected):
            if attempt == 3:
                raise SystemExit(f"stopping: repeated network errors at {url}")
            time.sleep(15 * (attempt + 1))                              # transient: back off and retry the same file
    if not raw.startswith(b"PK"):
        raise SystemExit(f"stopping: not a zip (possible block page) at {url}")
    return raw


def derive_fo(raw: bytes) -> pd.DataFrame:
    z = zipfile.ZipFile(io.BytesIO(raw))
    df = pd.read_csv(z.open(z.namelist()[0]))
    df.columns = [c.strip() for c in df.columns]
    if "TckrSymb" in df.columns:                                       # UDiFF
        df = df.rename(columns={"TckrSymb": "symbol", "FinInstrmTp": "inst", "XpryDt": "expiry", "StrkPric": "strike", "OptnTp": "otype", "ClsPric": "close", "SttlmPric": "settle",
                                "OpnIntrst": "oi", "ChngInOpnIntrst": "doi", "TtlTradgVol": "volume", "UndrlygPric": "under"})
        df["inst"] = df["inst"].map({"STF": "FUTSTK", "STO": "OPTSTK", "IDF": "FUTIDX", "IDO": "OPTIDX"}).fillna(df["inst"])
        df["expiry"] = pd.to_datetime(df["expiry"]).dt.date
    else:
        df = df.rename(columns={"INSTRUMENT": "inst", "SYMBOL": "symbol", "EXPIRY_DT": "expiry", "STRIKE_PR": "strike", "OPTION_TYP": "otype", "CLOSE": "close", "SETTLE_PR": "settle",
                                "OPEN_INT": "oi", "CHG_IN_OI": "doi", "CONTRACTS": "volume"})
        df["expiry"] = pd.to_datetime(df["expiry"], format="%d-%b-%Y").dt.date
        df["under"] = float("nan")
    df = df[df["inst"].isin(["FUTSTK", "OPTSTK"])].copy()
    df["symbol"] = df["symbol"].astype(str).str.strip()
    exps = df.groupby("symbol")["expiry"].transform(lambda s: s.rank(method="dense"))
    df = df[exps <= 2]
    fut = df[df["inst"] == "FUTSTK"].sort_values("expiry").groupby("symbol")["settle"].first()
    proxy = df["symbol"].map(fut)
    df["under"] = df["under"].where(df["under"].notna() & (df["under"] > 0), proxy)
    opt = df["inst"] == "OPTSTK"
    keep = ~opt | ((df["strike"] >= 0.75 * df["under"]) & (df["strike"] <= 1.25 * df["under"]) & ((df["oi"] > 0) | (df["volume"] > 0)))
    cols = ["inst", "symbol", "expiry", "strike", "otype", "close", "settle", "oi", "doi", "volume", "under"]
    return df.loc[keep, cols]


def derive_pr(raw: bytes) -> tuple[bytes | None, pd.DataFrame | None]:
    z = zipfile.ZipFile(io.BytesIO(raw))
    bc = next((n for n in z.namelist() if n.lower().startswith("bc")), None)
    mc = next((n for n in z.namelist() if n.upper().startswith("MCAP")), None)
    bcb = z.read(bc) if bc else None
    mcd = None
    if mc:
        m = pd.read_csv(z.open(mc))
        m.columns = [c.strip() for c in m.columns]
        mcd = m[["Symbol", "Series", "Issue Size", "Close Price/Paid up value(Rs.)", "Market Cap(Rs.)"]] if "Symbol" in m.columns else None
    return bcb, mcd


def main(start: str, end: str) -> None:
    FO.mkdir(parents=True, exist_ok=True)
    PR.mkdir(parents=True, exist_ok=True)
    (RAW / "fo").mkdir(parents=True, exist_ok=True)
    (RAW / "pr").mkdir(parents=True, exist_ok=True)
    sessions = sorted(f.stem for f in (RES / "nse-bhavcopy").glob("2*.zip") if start <= f.stem <= end)
    done = set()
    for p in RES.glob("nse-fo-pr-manifest*.ndjson"):
        for line in p.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                done.add((r["kind"], r["date"]))
    reverse = len(sys.argv) > 3 and sys.argv[3] == "--reverse"
    man = (RES / f"nse-fo-pr-manifest-{start}{'-rev' if reverse else ''}.ndjson").open("a")
    n = 0

    def done_now() -> set:
        out = set()
        for p in RES.glob("nse-fo-pr-manifest*.ndjson"):
            for line in p.read_text().splitlines():
                if line.strip():
                    r = json.loads(line)
                    out.add((r["kind"], r["date"]))
        return out
    for ds in (reversed(sessions) if reverse else sessions):
        if n % 20 == 0:
            done = done_now()                                          # another worker may be filling the same range from the other end
        if ("fo", ds) in done and ("pr", ds) in done:
            continue
        d = dt.date.fromisoformat(ds)
        for kind, url in (("fo", fo_url(d)), ("pr", pr_url(d))):
            if (kind, ds) in done:
                continue
            raw = fetch(url)
            rec = {"kind": kind, "date": ds, "url": url, "fetched_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
            if raw is None:
                rec["status"] = "absent"
            else:
                rec.update(status="ok", raw_bytes=len(raw), raw_sha256=hashlib.sha256(raw).hexdigest())
                (RAW / kind / f"{ds}.zip").write_bytes(raw)
                try:
                    if kind == "fo":
                        df = derive_fo(raw)
                        (FO / f"{ds}.csv.gz").write_bytes(gzip.compress(df.to_csv(index=False).encode()))
                        rec["rows"] = len(df)
                    else:
                        bcb, mcd = derive_pr(raw)
                        if bcb:
                            (PR / f"{ds}-bc.csv").write_bytes(bcb)
                        if mcd is not None:
                            (PR / f"{ds}-mcap.csv.gz").write_bytes(gzip.compress(mcd.to_csv(index=False).encode()))
                        rec["bc"], rec["mcap"] = bool(bcb), mcd is not None
                except Exception as e:      # noqa: BLE001
                    rec.update(status="parse_error", error=str(e)[:200])
            man.write(json.dumps(rec) + "\n")
            man.flush()
            n += 1
            if n % 200 == 0:
                print(time.strftime("%H:%M:%S"), "files", n, "at", ds, flush=True)
            time.sleep(DELAY)
    print("done", n, flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
