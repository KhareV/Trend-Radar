#!/usr/bin/env python3
"""RANGE_IV_v1 prospective research shadow (docs/forecasting/preregistration-range-iv-v1.json). A separate research version beside DIST_RISK_v1: it
never reads or writes the DIST_RISK_v1 journal, its contract or its confirmation records.

  emit [--session YYYY-MM-DD]   fetch any missing NSE CM / F&O / PR files up to the session (ADR-FC-01 option c conduct), then write one forecast record
                                per eligible F&O stock: the implied-volatility range and the EWMA comparator, with planned entry/exit and a grade
  score                         append outcomes for records whose 20th regular session has a CM file (exchange open/close, share multiplier from Bc)
  status                        counts only (no loss, coverage or outcome value is printed before the registered evaluation)"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import io
import json
import math
import re
import sys
import time
import zipfile
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
OUT = RES / "range-iv-shadow"
REG = ROOT / "docs/forecasting/preregistration-range-iv-v1.json"
IST = ZoneInfo("Asia/Kolkata")
QS = (0.05, 0.25, 0.5, 0.75, 0.95)
CAP, LAM, MIN_OBS = 0.35, 0.94, 60


def registration() -> dict:
    r = json.loads(REG.read_text())
    body = {k: v for k, v in r.items() if k not in ("sha256", "registered_utc")}
    if hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != r["sha256"]:
        raise SystemExit("registration hash does not verify")
    return r


def cal():
    from app.forecast import tradingcal as TC
    c = TC.load_default()
    if c is None:
        raise SystemExit("no exchange calendar")
    return c


def ensure_files(upto: dt.date) -> list[str]:
    """fetch missing CM bhavcopy (raw), F&O (raw + derived) and PR (Bc) files for regular sessions after the newest held CM file, up to `upto`."""
    import bhavcopy_backfill as BB
    import nse_fo_pr_backfill as FB
    c = cal()
    held = sorted(f.stem for f in (RES / "nse-bhavcopy").glob("2*.zip"))
    d = dt.date.fromisoformat(held[-1]) + dt.timedelta(days=1)
    got = []
    while d <= upto:
        if c.regular(d):
            ds = d.isoformat()
            raw = FB.fetch(BB.url_for(d))
            if raw is None:
                d += dt.timedelta(days=1)
                continue
            (RES / "nse-bhavcopy" / f"{ds}.zip").write_bytes(raw)
            time.sleep(FB.DELAY)
            fo = FB.fetch(FB.fo_url(d))
            if fo is not None:
                (FB.RAW / "fo").mkdir(parents=True, exist_ok=True)
                (FB.RAW / "fo" / f"{ds}.zip").write_bytes(fo)
                (FB.FO / f"{ds}.csv.gz").write_bytes(gzip.compress(FB.derive_fo(fo).to_csv(index=False).encode()))
            time.sleep(FB.DELAY)
            pr = FB.fetch(FB.pr_url(d))
            if pr is not None:
                (FB.RAW / "pr").mkdir(parents=True, exist_ok=True)
                (FB.RAW / "pr" / f"{ds}.zip").write_bytes(pr)
                bcb, _ = FB.derive_pr(pr)
                if bcb:
                    (FB.PR / f"{ds}-bc.csv").write_bytes(bcb)
            time.sleep(FB.DELAY)
            got.append(ds)
        d += dt.timedelta(days=1)
    return got


def cm_frame(ds: str) -> pd.DataFrame:
    from app.forecast import bhavpanel as BP
    df = BP.parse_zip((RES / "nse-bhavcopy" / f"{ds}.zip").read_bytes())
    return df[df["series"].isin(["EQ", "BE", "BZ"])].drop_duplicates("symbol", keep="last").set_index("symbol")


def ewma_scale(sessions: list[str]) -> dict:
    """sqrt(20 * EWMA variance) per symbol from exchange close/prevclose log returns over the given CM files (the exchange's own re-basing applies)."""
    state, count = {}, {}
    for ds in sessions:
        f = cm_frame(ds)
        with np.errstate(all="ignore"):
            r = np.clip(np.log(f["close"] / f["prevclose"]), -CAP, CAP)
        for s_, x in r.items():
            if not np.isfinite(x):
                continue
            state[s_] = x * x if s_ not in state else LAM * state[s_] + (1 - LAM) * x * x
            count[s_] = count.get(s_, 0) + 1
    return {s_: math.sqrt(20 * v) for s_, v in state.items() if count[s_] >= MIN_OBS}


def emit(session: str | None) -> dict:
    import opt_a1 as O
    from app.forecast.hindcast import Ledger
    reg = registration()
    c = cal()
    now = dt.datetime.now(IST)
    target = dt.date.fromisoformat(session) if session else c.last_final_session(now)
    fetched = ensure_files(target)
    ds = target.isoformat()
    if not (RES / "nse-bhavcopy" / f"{ds}.zip").exists() or not (RES / "nse-fo" / f"{ds}.csv.gz").exists():
        return {"origin": ds, "records_written": 0, "reason": "CM or F&O file for the session not yet published", "fetched": fetched}
    OUT.mkdir(parents=True, exist_ok=True)
    led = Ledger(OUT / "predictions.ndjson")
    if any(json.loads(l)["body"].get("origin") == ds for l in (OUT / "predictions.ndjson").read_text().splitlines() if l.strip()) if (OUT / "predictions.ndjson").exists() else False:
        return {"origin": ds, "records_written": 0, "reason": "already issued for this origin"}
    held = sorted(f.stem for f in (RES / "nse-bhavcopy").glob("2*.zip") if f.stem <= ds)
    s_ew = ewma_scale(held[-320:])
    cm = cm_frame(ds)
    spot = {s_: float(v) for s_, v in cm["close"].items() if v > 0}
    fo = pd.read_csv(RES / "nse-fo" / f"{ds}.csv.gz")
    feats = O.day_features(fo, spot, target)
    win = c.planned_window(target, 20)
    deadline = c.open_after(target)
    counted_origin = c.week_origin(target) == target
    written = dt.datetime.now(dt.timezone.utc)
    grade = ("PROSPECTIVE" if written < deadline.astimezone(dt.timezone.utc) else "LATE") if counted_origin else "PILOT_MIDWEEK"
    zi, ze = reg["forecasts"]["z_frozen_from_history"]["z_iv"], reg["forecasts"]["z_frozen_from_history"]["z_ew"]
    hashes = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in (("cm", RES / "nse-bhavcopy" / f"{ds}.zip"), ("fo_derived", RES / "nse-fo" / f"{ds}.csv.gz"))}
    n = 0
    for s_, v in sorted(feats.items()):
        iv = v.get("iv_atm")
        if s_ not in s_ew or iv is None or not np.isfinite(iv) or iv <= 0:
            continue
        siv = iv * math.sqrt(20 / 252)
        led.append({"kind": "FORECAST", "candidate": reg["candidate"], "registration_sha256": reg["sha256"], "origin": ds, "symbol": s_,
                    "entry_session": win["entry"].isoformat(), "exit_session": win["exit"].isoformat(), "calendar_basis": win["basis"], "grade": grade,
                    "written_utc": written.isoformat(timespec="seconds"), "deadline_utc": deadline.astimezone(dt.timezone.utc).isoformat(timespec="seconds"),
                    "spot": spot[s_], "iv_atm": float(iv), "s_iv": siv, "s_ew": s_ew[s_],
                    "q_iv": [siv * z for z in zi], "q_ew": [s_ew[s_] * z for z in ze], "inputs_sha256": hashes})
        n += 1
    return {"origin": ds, "records_written": n, "grade": grade, "entry": win["entry"].isoformat(), "exit": win["exit"].isoformat(), "fetched": fetched}


MULT = (re.compile(r"FVSPLT\s+FRM\s+RS\.?\s*([\d.]+)\s+TO\s+R[SE]\.?\s*([\d.]+)", re.I), re.compile(r"BONUS\s+(\d+)\s*:\s*(\d+)", re.I))
ENTITLE = re.compile(r"RIGHTS|DEMERGER|ARRANGEMENT|AMALGAMATION|SCHEME", re.I)


def share_effect(symbol: str, entry: str, exit_: str) -> tuple[float, bool]:
    m, unresolved = 1.0, False
    seen = set()
    for f in sorted((RES / "nse-pr").glob("*-bc.csv")):
        if f.name[:10] > exit_:
            continue
        try:
            bc = pd.read_csv(f, dtype=str)
        except Exception:       # noqa: BLE001
            continue
        bc.columns = [x.strip() for x in bc.columns]
        for r in bc[bc["SYMBOL"].str.strip() == symbol].itertuples():
            try:
                ex = dt.datetime.strptime(str(r.EX_DT).strip(), "%d/%m/%Y").date().isoformat()
            except ValueError:
                continue
            if not (entry < ex <= exit_) or (ex, r.PURPOSE) in seen:
                continue
            seen.add((ex, r.PURPOSE))
            p = str(r.PURPOSE)
            a = MULT[0].search(p)
            b = MULT[1].search(p)
            if a:
                m *= float(a.group(1)) / float(a.group(2))
            elif b:
                m *= (float(b.group(1)) + float(b.group(2))) / float(b.group(2))
            elif ENTITLE.search(p):
                unresolved = True
    return m, unresolved


def score() -> dict:
    from app.forecast.hindcast import Ledger
    p = OUT / "predictions.ndjson"
    if not p.exists():
        return {"scored": 0}
    recs = [json.loads(l)["body"] for l in p.read_text().splitlines() if l.strip()]
    op = OUT / "outcomes.ndjson"
    done = {(json.loads(l)["body"]["origin"], json.loads(l)["body"]["symbol"]) for l in op.read_text().splitlines() if l.strip()} if op.exists() else set()
    led = Ledger(op)
    held = {f.stem for f in (RES / "nse-bhavcopy").glob("2*.zip")}
    n = 0
    for r in recs:
        if r.get("kind") != "FORECAST" or (r["origin"], r["symbol"]) in done or r["exit_session"] not in held or r["entry_session"] not in held:
            continue
        e, x = cm_frame(r["entry_session"]), cm_frame(r["exit_session"])
        if r["symbol"] not in e.index or r["symbol"] not in x.index:
            led.append({"kind": "OUTCOME", "origin": r["origin"], "symbol": r["symbol"], "state": "UNRESOLVED_NO_BAR", "y": None})
            n += 1
            continue
        mult, unres = share_effect(r["symbol"], r["entry_session"], r["exit_session"])
        y = math.log(float(x.loc[r["symbol"], "close"]) * mult / float(e.loc[r["symbol"], "open"]))
        led.append({"kind": "OUTCOME", "origin": r["origin"], "symbol": r["symbol"], "state": "UNRESOLVED_ENTITLEMENT" if unres else "SCORED", "y": None if unres else y,
                    "share_multiplier": mult, "scored_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")})
        n += 1
    return {"scored": n}


def status() -> dict:
    p, o = OUT / "predictions.ndjson", OUT / "outcomes.ndjson"
    recs = [json.loads(l)["body"] for l in p.read_text().splitlines() if l.strip()] if p.exists() else []
    outs = [json.loads(l)["body"] for l in o.read_text().splitlines() if l.strip()] if o.exists() else []
    by = {}
    for r in recs:
        by.setdefault((r["origin"], r["grade"]), 0)
        by[(r["origin"], r["grade"])] += 1
    counted = sorted({r["origin"] for r in recs if r["grade"] == "PROSPECTIVE"})
    return {"origins": [{"origin": k[0], "grade": k[1], "records": v} for k, v in sorted(by.items())], "counted_origins": len(counted), "needed": 52,
            "outcomes_recorded": len(outs), "evaluation": "not before 2027-11-26 and only after 52 counted origins have matured; no loss or coverage is shown before then"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("emit", "score", "status"))
    ap.add_argument("--session")
    a = ap.parse_args()
    out = emit(a.session) if a.cmd == "emit" else (score() if a.cmd == "score" else status())
    print(json.dumps(out, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
