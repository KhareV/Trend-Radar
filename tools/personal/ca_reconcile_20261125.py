#!/usr/bin/env python3
"""Corporate-action reconciliation of the exposed exchange-basis liquid-250 benchmark (owner instruction 2026-11-25, after
LIQUID250_BENCHMARK_AND_SOURCE_DECISION_20261125.md). HISTORICAL REPLAY. Reads only records already held; no collection (ADR-FC-01). The benchmark
outputs are frozen (copied and hashed) first and never rewritten; the saved replay predictions, the confirmation contract and the scheduler are not
touched. No model is fitted.

PRIMARY TARGET (unchanged): price return of the position bought with ONE share at the open of t+1, valued at the close of t+20 = shares held at exit x
raw exit close / raw entry open - 1. A split, bonus or consolidation changes the share count by its terms; an entitlement that the exchange valued by
re-basing the previous close on the ex-date (rights, demerger, scheme) is valued at that re-basing (equivalent to selling the entitlement at the
exchange's theoretical value). Cash dividends are EXCLUDED from the primary target; SHAREHOLDER_RETURN_DIV is reported separately (dividends with
ex-date inside the window, per share held, not reinvested).

Evidence, highest first: EXCHANGE_CA_LIST (the exchange's corporate-actions list, held for 22 symbols), EXCHANGE_DAILY_REBASE (the exchange's own
PREVCLOSE re-basing in the daily file), EXCHANGE_NOTICE (dated exchange announcement: action type and record date, rarely terms), PROVIDER_RECORD
(third-party split/dividend record with terms; store names only). A price move or an ISIN change only FLAGS a case; it never sets terms.

  freeze     copy + hash the benchmark artifacts; record the definitions
  evidence   raw daily-file chain per identity, session-gap detection, events (rebase / jump / ISIN change) and record events; classify every
             affected window of every issued grid row; write the evidence table
  measure    original vs reconciled labels on the same rows; value-correction vs row-loss decomposition; unresolved bounds; dividend-inclusive label
  cases      the hand-reconciled representative cases"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
BEN = RES / "liquid250-benchmark-20261125"
OUT = RES / "ca-reconcile-20261125"
H = 20
GAP_SHARE = 0.5                 # a session where most securities' PREVCLOSE differs from the archived previous close = an unarchived session in between
REBASE_TOL = 0.001
JUMP_LO, JUMP_HI = 0.65, 1.6
SPREADS = (1.0, 2.5, 5.0, 10.0)


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def sha_file(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# ---- stage: freeze ---------------------------------------------------------------------------------------------------------------------------------
def stage_freeze() -> dict:
    fz = OUT / "frozen-benchmark"
    if (OUT / "frozen-benchmark.json").exists():
        raise SystemExit("benchmark already frozen; never rewritten")
    fz.mkdir(parents=True, exist_ok=True)
    files = ["issuance.json", "issuance.npz", "availability.json", "availability.npz", "basis.json", "benchmark.json"]
    rec = {}
    for f in files:
        shutil.copy2(BEN / f, fz / f)
        rec[f] = sha_file(fz / f)
        assert rec[f] == sha_file(BEN / f)
    rec["liquid250_benchmark_20261125.py"] = sha_file(ROOT / "tools/personal/liquid250_benchmark_20261125.py")
    body = {"frozen_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "source_dir": str(BEN), "sha256": rec,
            "issuance_hash": json.loads((BEN / "issuance.json").read_text())["sha256"],
            "definitions": {"target_primary": "PRICE_RETURN: open t+1 -> close t+20 of the position bought with one share; share-count changes by their terms; exchange-valued entitlements at the exchange's PREVCLOSE re-basing; cash dividends excluded",
                            "target_secondary": "SHAREHOLDER_RETURN_DIV: the primary plus cash dividends (ex-date in t+2 .. t+20) per share held, not reinvested; separate label and result",
                            "comparators": {"ZERO": "0", "HIST_MEDIAN": "pooled median simple return of every issued-and-scored row of matured grid origins from 2012 (j + 22 <= i), recomputed on whichever label set is being scored"},
                            "weighting": "equal forecast dates (date-balanced MAE)", "population": "the frozen issuance (as-of liquid-250 roster AND exchange-basis eligibility), unchanged"}}
    (OUT / "frozen-benchmark.json").write_text(json.dumps(body, indent=1))
    log("frozen", rec)
    return body


# ---- raw daily files ---------------------------------------------------------------------------------------------------------------------------------
def raw_rows(dates):
    from app.forecast import bhavpanel as BP
    pos = {d: i for i, d in enumerate(dates)}
    frames = []
    for fn in sorted((RES / "nse-bhavcopy").glob("2*.zip")):
        i = pos.get(fn.stem)
        if i is None:
            continue
        try:
            df = BP.parse_zip(fn.read_bytes())
        except Exception:       # noqa: BLE001
            continue
        if len(df) >= 50:
            df = df[["symbol", "open", "close", "prevclose", "qty", "isin"]].copy()
            df["s"] = np.int32(i)
            frames.append(df)
    sc = BP.load_symbol_changes(RES / "nse-master" / "symbolchange.csv", dates[0])
    ren = []
    for r in sc.itertuples():
        i = pos.get(r.date) if r.date in pos else next((k for k, d in enumerate(dates) if d >= r.date), None)
        if i is not None:
            ren.append((str(r.old), str(r.new), i))
    rows, _ = BP.identities(pd.concat(frames, ignore_index=True), ren)
    return rows.sort_values(["ident", "s"], kind="mergesort").reset_index(drop=True)


def parse_records(store_symbols: set[str], dates) -> list[dict]:
    """action records with terms or type and date from held exchange and provider records."""
    ix = {d: i for i, d in enumerate(dates)}

    def sess(d):                                                     # first session on or after the date
        k = ix.get(d)
        if k is not None:
            return k
        return next((i for i, x in enumerate(dates) if x >= d), None)

    out = []
    # (1) the exchange's corporate-actions list (targeted, 22 symbols)
    for f in sorted((RES / "news" / "nse-corporate-actions").glob("*.json.gz")):
        for x in json.loads(gzip.decompress(f.read_bytes())):
            subj = str(x.get("subject") or "")
            try:
                ex = dt.datetime.strptime(x["exDate"], "%d-%b-%Y").date().isoformat()
            except (KeyError, ValueError):
                continue
            low = subj.lower()
            kind, m, amt = "OTHER", None, None
            if "split" in low or "sub-division" in low:
                v = re.findall(r"r[se]\.?\s*(\d+(?:\.\d+)?)", low)
                if len(v) >= 2 and float(v[1]) > 0:
                    kind, m = "SPLIT", float(v[0]) / float(v[1])
                else:
                    kind = "SPLIT"
            elif "bonus" in low:
                v = re.search(r"(\d+)\s*:\s*(\d+)", low)
                kind = "BONUS"
                if v:
                    a, b = float(v.group(1)), float(v.group(2))
                    m = (a + b) / b
            elif "consolidat" in low:
                kind = "CONSOLIDATION"
            elif "rights" in low:
                kind = "RIGHTS"
            elif "demerger" in low or "arrangement" in low or "amalgamation" in low:
                kind = "SCHEME"
            elif "dividend" in low:
                kind = "DIVIDEND"
                v = re.findall(r"r[se]\.?\s*(\d+(?:\.\d+)?)", low)
                amt = sum(float(z) for z in v) if v else None
            out.append({"symbol": x.get("symbol"), "ex_date": ex, "s": sess(ex), "kind": kind, "multiplier": m, "amount": amt, "source": "EXCHANGE_CA_LIST", "text": subj[:160], "announced": None})
    # (2) provider records (split ratio, dividend amount on the ex-date; amounts are split-adjusted by the provider, restored below)
    for sym in sorted(store_symbols):
        f = RES / "history-max" / f"{sym}.NS.csv.gz"
        if not f.is_file():
            continue
        df = pd.read_csv(f, usecols=["date", "Dividends", "Stock Splits"])
        sp = df[df["Stock Splits"].fillna(0) > 0]
        dv = df[df["Dividends"].fillna(0) > 0]
        for r in sp.itertuples():
            out.append({"symbol": sym, "ex_date": r.date, "s": sess(r.date), "kind": "SPLIT_OR_BONUS", "multiplier": float(r._3), "amount": None, "source": "PROVIDER_RECORD", "text": f"Stock Splits {r._3}", "announced": None})
        for r in dv.itertuples():
            later = sp[sp["date"] > r.date]["Stock Splits"].prod() if len(sp[sp["date"] > r.date]) else 1.0
            out.append({"symbol": sym, "ex_date": r.date, "s": sess(r.date), "kind": "DIVIDEND", "multiplier": None, "amount": float(r.Dividends) * float(later), "source": "PROVIDER_RECORD", "text": f"Dividends {r.Dividends} (x{later} later splits)", "announced": None})
    # (3) dated exchange notices: action type and record date (terms only when the text states a ratio)
    pat = re.compile(r"record date for the purpose of\s+(.+?)\s+is\s+(\d{2}-[a-z]{3}-\d{4})", re.I)
    for sym in sorted(store_symbols):
        f = RES / "nse-announcements" / f"{sym}.json.gz"
        if not f.is_file():
            continue
        try:
            items = json.loads(gzip.decompress(f.read_bytes()))
        except Exception:       # noqa: BLE001
            continue
        for x in items:
            t = str(x.get("attchmntText") or "")
            mm = pat.search(t)
            if not mm:
                continue
            purpose = mm.group(1).lower()
            if "dividend" in purpose and not re.search(r"bonus|split|sub-?division|rights|demerger|scheme", purpose):
                kind = "DIVIDEND"
            elif "bonus" in purpose:
                kind = "BONUS"
            elif "split" in purpose or "sub-division" in purpose or "subdivision" in purpose:
                kind = "SPLIT"
            elif "rights" in purpose:
                kind = "RIGHTS"
            elif re.search(r"demerger|scheme|arrangement|amalgamation", purpose):
                kind = "SCHEME"
            else:
                continue
            try:
                rd = dt.datetime.strptime(mm.group(2), "%d-%b-%Y").date().isoformat()
                an = dt.datetime.strptime(x["an_dt"], "%d-%b-%Y %H:%M:%S").isoformat()
            except (KeyError, ValueError):
                continue
            ratio = re.search(r"(\d+)\s*:\s*(\d+)", t)
            out.append({"symbol": sym, "ex_date": rd, "s": sess(rd), "kind": kind, "multiplier": None, "amount": None, "source": "EXCHANGE_NOTICE", "text": t[:160], "announced": an,
                        "ratio_text": ratio.group(0) if ratio else None})
    return [r for r in out if r["s"] is not None]


# ---- stage: evidence ---------------------------------------------------------------------------------------------------------------------------------
def stage_evidence() -> dict:
    import liquid250_benchmark_20261125 as L
    if not (OUT / "frozen-benchmark.json").exists():
        raise SystemExit("freeze first")
    c = L.ctx()
    bp, p, aud, info, row_of, st_of = c["bp"], c["p"], c["aud"], c["info"], c["row_of"], c["st_of"]
    dates = list(bp.dates)
    D = len(dates)
    rows = raw_rows(bp.dates)
    log("raw rows", len(rows))
    same = rows["ident"].to_numpy()[1:] == rows["ident"].to_numpy()[:-1]
    prevc = np.r_[np.nan, np.where(same, rows["close"].to_numpy()[:-1], np.nan)]
    rows["r"] = rows["prevclose"] / prevc                             # exchange re-basing ratio (1 = none)
    rows["j"] = rows["close"] / rows["prevclose"]
    prev_isin = np.r_[None, np.where(same, rows["isin"].to_numpy()[:-1], None)]
    rows["isin_change"] = [bool(a and b and a != b) for a, b in zip(prev_isin, rows["isin"].to_numpy())]
    reb = (rows["r"] - 1).abs() > REBASE_TOL
    share = reb.groupby(rows["s"]).mean()
    n_s = rows.groupby("s").size()
    gap_s = set(share[(share > GAP_SHARE) & (n_s > 200)].index.tolist())
    gap_dates = sorted(dates[s] for s in gap_s)
    log("session-gap dates", gap_dates)
    # gap restoration. When the missed session's daily file is held (a session outside the panel calendar), its close separates the missed move from a
    # stock's own re-basing on the next session; otherwise the next file's PREVCLOSE carries both, and a restoration above 10% is unresolved (confounded).
    from app.forecast import bhavpanel as BP
    held = {f.stem: f for f in (RES / "nse-bhavcopy").glob("2*.zip")}
    offmap = {}
    for s in gap_s:
        between = [d for d in held if dates[s - 1] < d < dates[s]]
        if len(between) == 1:
            try:
                z = BP.parse_zip(held[between[0]].read_bytes())
                offmap[s] = (between[0], dict(zip(z["symbol"], z["close"])))
            except Exception:       # noqa: BLE001
                pass
    pv = prevc
    g = np.zeros(len(rows))
    conf = np.zeros(len(rows), bool)
    sv, sy, rv = rows["s"].to_numpy(), rows["symbol"].to_numpy(), rows["r"].to_numpy()
    for n_ in np.where(np.isin(sv, list(gap_s)))[0]:
        s = int(sv[n_])
        if s in offmap and sy[n_] in offmap[s][1] and np.isfinite(pv[n_]) and pv[n_] > 0:
            g[n_] = np.log(offmap[s][1][sy[n_]] / pv[n_])
        elif np.isfinite(rv[n_]) and rv[n_] > 0:
            g[n_] = np.log(rv[n_])
            conf[n_] = abs(g[n_]) > 0.10 and s not in offmap
            if s in offmap and abs(g[n_]) > 0.10:                      # held file, stock absent from it: no trade on the missed day; the ratio is its own re-basing
                g[n_] = 0.0
    rows["g"], rows["gconf"] = g, conf
    rows["r_action"] = np.where(np.isin(sv, list(gap_s)), rv / np.exp(g), rv)
    log("gap dates with the missed session's file held:", sorted(offmap[s][0] for s in offmap))
    # identity id -> panel row; issued grid rows
    kept = aud["kept_idents"]
    prow = {int(v): k for k, v in enumerate(kept)}
    rows = rows[rows["ident"].isin(prow.keys())].copy()
    rows["k"] = rows["ident"].map(prow).astype(int)
    N = len(kept)
    O, C, PC, R, J = (np.full((N, D), np.nan) for _ in range(5))
    k_, s_ = rows["k"].to_numpy(), rows["s"].to_numpy()
    O[k_, s_], C[k_, s_], PC[k_, s_], R[k_, s_], J[k_, s_] = (rows[x].to_numpy() for x in ("open", "close", "prevclose", "r_action", "j"))
    GCONF = np.zeros((N, D), bool)
    GCONF[k_, s_] = rows["gconf"].to_numpy()
    ISC = np.zeros((N, D), bool)
    ISC[k_, s_] = rows["isin_change"].to_numpy()
    lj = np.where(np.isfinite(J), np.log(J), 0.0)
    G = np.zeros((N, D))
    G[k_, s_] = rows["g"].to_numpy()
    cumJ, cumG = np.cumsum(lj, axis=1), np.cumsum(G, axis=1)
    # recovered close of the unarchived session 2025-02-01 = PREVCLOSE of the next archived file (exchange record)
    miss = [i for i, d in enumerate(dates) if d >= "2012" and not np.isfinite(C[:, i]).any()]
    recov = {}
    for i in miss:
        nxt = i + 1
        while nxt < D and not np.isfinite(PC[:, nxt]).any():
            nxt += 1
        recov[dates[i]] = {"next_file": dates[nxt] if nxt < D else None, "values": int(np.isfinite(PC[:, nxt]).sum()) if nxt < D else 0}
        if nxt < D:
            C[:, i] = PC[:, nxt]
    # records
    store_syms = {t[:-3] for t in p.tickers}
    recs = parse_records(store_syms, bp.dates)
    sym_rows = defaultdict(set)                                      # symbol -> panel rows (every symbol the identity carried)
    for a, x in enumerate(info):
        if row_of[a] >= 0:
            for s_y in x["symbols"]:
                sym_rows[s_y].add(int(row_of[a]))
    rec_by = defaultdict(list)
    for r in recs:
        for k in sym_rows.get(r["symbol"], ()):
            rec_by[k].append(r)
    log("records", Counter((r["source"], r["kind"]) for r in recs))
    issued = L.load_issued()
    avail = L.load_avail()
    ixd = {d: i for i, d in enumerate(dates)}
    store_close = p.raw_close
    out_rows = []
    ev_table = []
    for o, iss in issued.items():
        i = ixd[o]
        y0, st0 = avail[o]
        for n_, a in enumerate(iss):
            k = int(row_of[a])
            st = int(st_of[a])
            e1, ex = i + 1, i + H
            if not (np.isfinite(O[k, e1]) and np.isfinite(C[k, ex])):
                continue
            chain = np.log(C[k, e1] / O[k, e1]) + (cumJ[k, ex] - cumJ[k, e1])
            if dates[ex] in recov:                                    # exit on the unarchived session: chain to the last archived close, then the recovered close
                last = ex - 1
                while last > e1 and not np.isfinite(PC[k, last]):
                    last -= 1
                chain = np.log(C[k, e1] / O[k, e1]) + (cumJ[k, last] - cumJ[k, e1]) + np.log(C[k, ex] / C[k, last])
            gap = cumG[k, ex] - cumG[k, e1]
            win = range(e1 + 1, ex + 1)
            evs = []
            for s in win:
                if not np.isfinite(J[k, s]):
                    continue
                rebased = abs(R[k, s] - 1) > REBASE_TOL and (s not in gap_s or s in offmap)
                jump = (J[k, s] <= JUMP_LO or J[k, s] >= JUMP_HI) and not rebased
                if rebased or jump or ISC[k, s]:
                    evs.append({"s": s, "rebase": float(R[k, s]) if rebased else None, "jump": float(J[k, s]) if jump else None, "isin_change": bool(ISC[k, s])})
            rws = [r for r in rec_by.get(k, ()) if e1 < r["s"] <= ex or (r["source"] == "EXCHANGE_NOTICE" and e1 < r["s"] + 1 <= ex)]
            if not evs and not rws and gap == 0.0:
                out_rows.append((o, int(a), k, float(chain), float(chain), "NO_EVENT", 0.0, None))
                continue
            # resolve
            adj, status, alt = 0.0, [], 0.0
            share_recs = [r for r in rws if r["kind"] in ("SPLIT", "BONUS", "SPLIT_OR_BONUS", "CONSOLIDATION")]
            ent_recs = [r for r in rws if r["kind"] in ("RIGHTS", "SCHEME")]
            used = set()
            for ev in evs:
                s = ev["s"]
                near = [r for r in share_recs + ent_recs if abs(r["s"] - s) <= 2]
                termed = [r for r in near if r.get("multiplier")]
                if ev["rebase"] is not None:
                    status.append("RESOLVED_EXCHANGE_REBASE" + ("_TYPED" if near else ""))
                    used |= {id(r) for r in near}
                elif ev["jump"] is not None:
                    best = None
                    for r in sorted(termed, key=lambda r: ("EXCHANGE_CA_LIST", "PROVIDER_RECORD").index(r["source"]) if r["source"] in ("EXCHANGE_CA_LIST", "PROVIDER_RECORD") else 9):
                        if abs(np.log(ev["jump"] * r["multiplier"])) < np.log(1.25):
                            best = r
                            break
                    if best is not None:
                        adj += np.log(best["multiplier"])
                        typed = any(r["source"] == "EXCHANGE_NOTICE" for r in near)
                        status.append(f"RESOLVED_SHARECOUNT_{best['source']}" + ("+NOTICE" if typed else ""))
                        used |= {id(r) for r in near}
                    elif st >= 0 and np.isfinite(store_close[st, s]) and np.isfinite(store_close[st, s - 1]) and abs(np.log((store_close[st, s] / store_close[st, s - 1]) / ev["jump"])) < 0.1 and not near:
                        status.append("GENUINE_MOVE_CORROBORATED")       # the provider's split-adjusted series moved the same way and no action record exists
                    else:
                        status.append("UNRESOLVED_JUMP")
                        alt += -np.log(ev["jump"])                     # bound: the day's move fully neutralised
                elif ev["isin_change"]:
                    status.append("ISIN_CHANGE_ONLY")
            for r in sorted(share_recs + ent_recs, key=lambda q: q["source"] == "EXCHANGE_NOTICE"):
                if id(r) in used:
                    continue
                ex_moves = [abs(np.log(J[k, q])) for q in (r["s"] - 1, r["s"]) if e1 < q <= ex and np.isfinite(J[k, q])]
                if r["kind"] in ("RIGHTS", "SCHEME"):
                    status.append(f"UNRESOLVED_ENTITLEMENT_NO_REBASE_{r['source']}")
                    alt += max(ex_moves, default=0.0)                  # bound: the entitlement is worth at most the ex-date move (assumption, stated)
                elif r.get("multiplier") and abs(r["multiplier"] - 1) > 1e-9:
                    j_ = J[k, r["s"]] if np.isfinite(J[k, r["s"]]) else np.nan
                    if np.isfinite(j_) and abs(np.log(j_ * r["multiplier"])) < np.log(1.25):
                        adj += np.log(r["multiplier"])
                        typed = [q for q in share_recs if q["source"] == "EXCHANGE_NOTICE" and abs(q["s"] - r["s"]) <= 3]
                        used |= {id(q) for q in typed} | {id(r)}
                        status.append(f"RESOLVED_SHARECOUNT_NO_JUMP_{r['source']}" + ("+NOTICE" if typed else ""))
                    else:
                        status.append(f"UNRESOLVED_RECORD_PRICE_CONFLICT_{r['source']}")
                        alt += np.log(r["multiplier"])
                elif r["source"] == "EXCHANGE_NOTICE" and id(r) not in used:
                    status.append(f"UNRESOLVED_TERMS_{r['kind']}_NOTICE_ONLY")
                    alt += max(ex_moves, default=0.0)
            if gap != 0.0:
                if GCONF[k, e1 + 1: ex + 1].any():
                    status.append("UNRESOLVED_GAP_CONFOUNDED")
                    alt += float(np.abs(G[k, e1 + 1: ex + 1][GCONF[k, e1 + 1: ex + 1]]).sum())
                else:
                    status.append("SESSION_GAP_RESTORED")
            rec_val = chain + adj + gap
            unresolved = any(x.startswith("UNRESOLVED") for x in status)
            cls = "UNRESOLVED" if unresolved else ("RESOLVED" if any(x.startswith("RESOLVED") or x.startswith("SESSION") for x in status) else ("GENUINE" if "GENUINE_MOVE_CORROBORATED" in status else ("ISIN_CHANGE_ONLY" if status else "DIVIDEND_RECORDS_ONLY")))
            out_rows.append((o, int(a), k, float(chain), float(rec_val), cls, float(alt), "|".join(sorted(set(status)))))
            ev_table.append({"origin": o, "symbol": info[int(a)]["symbols"][-1], "ident": info[int(a)]["ident"], "store": st >= 0, "class": cls, "status": sorted(set(status)), "events": [{**e, "date": dates[e["s"]]} for e in evs],
                             "records": [{k2: r[k2] for k2 in ("source", "kind", "ex_date", "multiplier", "amount", "announced", "text")} for r in rws], "gap_log": float(gap), "share_log_adj": float(adj), "alt_log_shift": float(alt)})
    df = pd.DataFrame(out_rows, columns=["origin", "a", "k", "chain_raw", "reconciled", "cls", "alt_shift", "status"])
    df.to_csv(OUT / "labels.csv.gz", index=False)
    (OUT / "evidence.json").write_text(json.dumps({"gap_dates": gap_dates, "gap_files_held_off_calendar": sorted(offmap[s][0] for s in offmap), "recovered_sessions": recov, "record_counts": {f"{a}|{b}": v for (a, b), v in Counter((r["source"], r["kind"]) for r in recs).items()},
                                                   "record_symbols": {s_: len({r["symbol"] for r in recs if r["source"] == s_}) for s_ in ("EXCHANGE_CA_LIST", "PROVIDER_RECORD", "EXCHANGE_NOTICE")},
                                                   "classes": Counter(df["cls"]).most_common(), "events": ev_table}, indent=0, default=str))
    # dividend records per panel row for the secondary label
    divs = [(k, r["s"], r["amount"], r["source"]) for k, lst in rec_by.items() for r in lst if r["kind"] == "DIVIDEND" and r.get("amount")]
    pd.DataFrame(divs, columns=["k", "s", "amount", "source"]).to_csv(OUT / "dividends.csv.gz", index=False)
    np.savez_compressed(OUT / "raw-panel.npz", O=O, C=C)
    log("labels", Counter(df["cls"]))
    return {"gap_dates": gap_dates}


# ---- stage: measure ----------------------------------------------------------------------------------------------------------------------------------
def stage_measure() -> dict:
    import liquid250_benchmark_20261125 as L
    from app.forecast import inference as INF
    c = L.ctx()
    bp, row_of, st_of = c["bp"], c["row_of"], c["st_of"]
    dates = list(bp.dates)
    ixd = {d: i for i, d in enumerate(dates)}
    df = pd.read_csv(OUT / "labels.csv.gz")
    issued, avail = L.load_issued(), L.load_avail()
    exp = L.exposed()
    # original labels (the frozen benchmark) and reconciled labels per (origin, identity)
    key = {}
    for o, iss in issued.items():
        y, _ = avail[o]
        for n_, a in enumerate(iss):
            key[(o, int(a))] = [float(y[n_]), np.nan, None, 0.0]
    for r in df.itertuples():
        v = key.setdefault((r.origin, int(r.a)), [np.nan, np.nan, None, 0.0])
        # an UNRESOLVED row keeps its frozen value (no change without evidence); its uncertainty is the bound, not a new value
        v[1] = v[0] if (r.cls == "UNRESOLVED" and np.isfinite(v[0])) else r.reconciled
        v[2], v[3] = r.cls, r.alt_shift
    # dividends (secondary label)
    dv = pd.read_csv(OUT / "dividends.csv.gz")
    dv_by = defaultdict(list)
    for r in dv.itertuples():
        dv_by[int(r.k)].append((int(r.s), float(r.amount)))
    O = np.load(OUT / "raw-panel.npz")["O"]
    groups = ("PREVIOUSLY_COVERED", "NEWLY_COVERED", "UNION")

    def rows_of(o, label_set):
        i = ixd[o]
        iss = issued[o]
        sv = L.saved_rows(i)
        res = []
        for a in iss:
            orig, rec, cls, alt = key[(o, int(a))]
            prev = st_of[a] >= 0 and int(st_of[a]) in sv
            res.append((int(a), prev, orig, rec, cls, alt))
        return res

    # history pools for the comparator on each label set (grid from 2012)
    og = sorted(ixd[o] for o in issued)
    pools = {"ORIGINAL": {}, "RECONCILED_ALL": {}, "RECONCILED_DROP_UNRESOLVED": {}}
    for o in issued:
        i = ixd[o]
        vals = [key[(o, int(a))] for a in issued[o]]
        pools["ORIGINAL"][i] = np.array([v[0] for v in vals if np.isfinite(v[0])])
        pools["RECONCILED_ALL"][i] = np.array([v[1] if np.isfinite(v[1]) else np.nan for v in vals])
        pools["RECONCILED_ALL"][i] = pools["RECONCILED_ALL"][i][np.isfinite(pools["RECONCILED_ALL"][i])]
        pools["RECONCILED_DROP_UNRESOLVED"][i] = np.array([v[1] for v in vals if np.isfinite(v[1]) and v[2] != "UNRESOLVED"])
    hm = {k: L.matured_median(v, og) for k, v in pools.items()}
    variants = {"ORIGINAL": lambda v: v[0] if np.isfinite(v[0]) else np.nan,
                "VALUE_CORRECTED_SAME_ROWS": lambda v: (v[1] if np.isfinite(v[1]) else np.nan) if np.isfinite(v[0]) else np.nan,
                "RECONCILED_ALL": lambda v: v[1] if np.isfinite(v[1]) else np.nan,
                "RECONCILED_DROP_UNRESOLVED": lambda v: v[1] if (np.isfinite(v[1]) and v[2] != "UNRESOLVED") else np.nan}
    pool_of = {"ORIGINAL": "ORIGINAL", "VALUE_CORRECTED_SAME_ROWS": "RECONCILED_ALL", "RECONCILED_ALL": "RECONCILED_ALL", "RECONCILED_DROP_UNRESOLVED": "RECONCILED_DROP_UNRESOLVED"}
    cells = {f"{v}_{g}_{f}": [] for v in variants for g in groups for f in ("ZERO", "HIST_MEDIAN")}
    issuers = defaultdict(set)
    bound = {g: {s: [] for s in SPREADS} for g in groups}
    unres_counts, counts = Counter(), Counter()
    div_cells = {f"{lab}_{g}_{f}": [] for lab in ("PRICE", "SHAREHOLDER_DIV") for g in ("STORE_MAPPED",) for f in ("ZERO", "HIST_MEDIAN")}
    div_cov = Counter()
    for o in exp:
        i = ixd[o]
        rs = rows_of(o, None)
        for g in groups:
            sel = [r for r in rs if g == "UNION" or (g == "PREVIOUSLY_COVERED") == r[1]]
            for vname, fn in variants.items():
                h = hm[pool_of[vname]].get(i)
                vals = np.array([fn((r[2], r[3], r[4], r[5])) for r in sel], float)
                ok = np.isfinite(vals)
                if not ok.any() or h is None or h[1] < 1000:
                    continue
                act = L.pp(vals[ok])
                cells[f"{vname}_{g}_ZERO"].append(L.cell(np.zeros(int(ok.sum())), act))
                cells[f"{vname}_{g}_HIST_MEDIAN"].append(L.cell(np.full(int(ok.sum()), h[0]), act))
                counts[(vname, g)] += int(ok.sum())
                issuers[(vname, g)] |= {r[0] for r, k in zip(sel, ok) if k}
            # unresolved bound on a PAIRED model difference: per row 2 * min(|label shift|, s) / n_t, date-balanced
            ok_rows = [r for r in sel if np.isfinite(r[3])]
            n_t = len(ok_rows)
            if n_t:
                un = [r for r in ok_rows if r[4] == "UNRESOLVED"]
                unres_counts[g] += len(un)
                for s in SPREADS:
                    shifts = [abs(np.expm1(abs(r[5])) * 100.0) * (1.0 + L.pp(r[3]) / 100.0) for r in un]       # size of the unresolved move in return pp at the label's level
                    bound[g][s].append(sum(2 * min(x, s) for x in shifts) / n_t)
        # secondary label: dividend-inclusive, store-mapped rows only (the records exist only there)
        h = hm["RECONCILED_ALL"].get(i)
        if h is None or h[1] < 1000:
            continue
        pr, sh = [], []
        for r in rs:
            a, rec = r[0], r[3]
            if not np.isfinite(rec) or st_of[a] < 0:
                continue
            k = int(row_of[a])
            div = sum(amt for s, amt in dv_by.get(k, ()) if i + 1 < s <= i + H)
            # dividends are per share; shares held at the dividend date relative to one entry share: approximated by 1 (share-count events inside a window that also pays a dividend are counted)
            o1 = O[k, i + 1]
            pr.append(L.pp(rec))
            sh.append(L.pp(rec) + 100.0 * div / o1)
            div_cov["rows"] += 1
            div_cov["rows_with_dividend"] += int(div > 0)
        if pr:
            for lab, v in (("PRICE", np.array(pr)), ("SHAREHOLDER_DIV", np.array(sh))):
                div_cells[f"{lab}_STORE_MAPPED_ZERO"].append(L.cell(np.zeros(len(v)), v))
                div_cells[f"{lab}_STORE_MAPPED_HIST_MEDIAN"].append(L.cell(np.full(len(v), h[0]), v))
    sc = L.summarise(cells)
    res = {"status": "HISTORICAL_REPLAY", "scores": sc, "stock_dates": {f"{a}|{b}": v for (a, b), v in counts.items()}, "issuers": {f"{a}|{b}": len(v) for (a, b), v in issuers.items()},
           "unresolved_stock_dates": dict(unres_counts),
           "paired_bound_pp": {g: {str(s): {"mean_over_dates": float(np.mean(v)), "max_date": float(np.max(v))} for s, v in d.items()} for g, d in bound.items()},
           "decomposition_pp": {}, "dividend_secondary": {"coverage": dict(div_cov), "scores": L.summarise(div_cells)}}
    for g in groups:
        for f in ("ZERO", "HIST_MEDIAN"):
            s0, s1, s2, s3 = (sc[f"{v}_{g}_{f}"]["mae_pp"] for v in variants)
            res["decomposition_pp"][f"{g}_{f}"] = {"original": s0, "value_correction": s1 - s0, "row_change_recovered_and_terminal": s2 - s1, "row_loss_unresolved": s3 - s2, "reconciled_drop_unresolved": s3}
    # paired comparator difference on each label set (the quantity a 0.10 pp model comparison would use)
    res["paired_median_minus_zero"] = {f"{v}_{g}": L.paired(cells[f"{v}_{g}_HIST_MEDIAN"], cells[f"{v}_{g}_ZERO"]) for v in variants for g in groups}
    (OUT / "measure.json").write_text(json.dumps(res, indent=1))
    log("measure", {k: round(v["mae_pp"], 4) for k, v in sc.items() if v and k.endswith("UNION_HIST_MEDIAN")}, res["unresolved_stock_dates"])
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("freeze", "evidence", "measure"))
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    {"freeze": stage_freeze, "evidence": stage_evidence, "measure": stage_measure}[a.stage]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
