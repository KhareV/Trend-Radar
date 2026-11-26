#!/usr/bin/env python3
"""Insider-trading disclosures from the exchange's current endpoint (26 Nov 2026, Phase 2 screen F). DATA REPAIR, not a prediction study.

Finding: the exchange moved its insider-trading listing to /api/corporates-pit-gg (filing metadata + an XBRL file per filing, broadcast time to
the second); the old /api/corporates-pit, read by nse_pit_sync.py, became an archive and returns nothing after ~1 May 2026.

This tool writes ONLY to research/news/nse-pit-gg/ (a sibling of news/nse-pit). Every reader of the old store globs news/nse-pit/*.json.gz
non-recursively, so nothing here reaches STACK_FWD_v1/v2, the A1 code or the stock page (owner decision 26 Nov 2026: restore the store, v1
unchanged). Records are written in the OLD JSON field names the A1 INSIDER features read (date, symbol, personCategory, acqMode,
tdpTransactionType, befAcqSharesPer, afterAcqSharesPer) plus provenance.

Conduct (ADR-FC-01 (c)): honest User-Agent, no cookies, >= DELAY s between requests, stop on HTTP 401/403/429 or a non-JSON listing.
Subcommands:
  equivalence N   parse the XBRL linked from N old (pre-May 2026) records and compare with the old JSON fields (no-shift proof)
  list A B        filing listings for [A, B] (dd-mm-yyyy) in 7-day windows -> nse-pit-gg/listings/
  fetch           XBRL for listed filings of symbols held in the old store -> nse-pit-gg/raw/<sha256>.xml
  build           parse raw XBRL -> nse-pit-gg/<SYMBOL>.json.gz + manifest"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import random
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome  # noqa: E402

R = trhome.research()
OLD = R / "news" / "nse-pit"
OUT = R / "news" / "nse-pit-gg"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
LIST_URL = "https://www.nseindia.in/api/corporates-pit-gg?index=equities&from_date={a}&to_date={b}"
DELAY = 3.5
PARSER_VERSION = "PIT_GG_XBRL_V2"
NS_I = "{http://www.xbrl.org/2003/instance}"
NS_D = "{http://xbrl.org/2006/xbrldi}"


def get(url: str, accept: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept}), timeout=90) as r:
        return r.read()


def _pct(v: str | None) -> str | None:
    """XBRL holds shareholding as a fraction (0.0016); the old JSON as a percent string ('0.16')."""
    if v is None or v.strip() == "":
        return None
    try:
        return f"{float(v) * 100:.2f}"
    except ValueError:
        return None


def _f(v) -> float | None:
    try:
        x = float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return x if np.isfinite(x) else None


def resolve_pct(row: dict, issue_size: float | None) -> dict:
    """Filers enter the shareholding either as a percent (10.67) or as a fraction (0.1067); the old JSON is always a percent. Per filing:
    a value > 1 is a percent; otherwise the scale (1 or 100) whose implied holding best matches shares / issue size x 100 is taken when that
    match is within a factor of 1.5 for the post-trade holding (pre-trade if post is missing); else the percent fields stay MISSING."""
    pre, post = _f(row.get("befAcqSharesPer_raw")), _f(row.get("afterAcqSharesPer_raw"))
    sh_post, sh_pre = _f(row.get("afterAcqSharesNo")), _f(row.get("befAcqSharesNo"))
    vals = [v for v in (pre, post) if v is not None]
    scale, how = None, None
    if vals and max(vals) > 1.0:
        scale, how = 1.0, "value>1"
    elif vals and issue_size and issue_size > 0:
        ref = [(v, s) for v, s in ((post, sh_post), (pre, sh_pre)) if v is not None and v > 0 and s is not None and s > 0]
        if ref:
            v, s = ref[0]
            implied = s / issue_size * 100.0
            best = min((1.0, 100.0), key=lambda k: abs(np.log(v * k / implied)))
            if abs(np.log(v * best / implied)) <= np.log(1.5):
                scale, how = best, "shares/issue_size"
        elif all(v == 0 for v in vals):
            scale, how = 1.0, "zero"
    out = dict(row)
    out["pct_scale"], out["pct_rule"] = scale, how
    out["befAcqSharesPer"] = f"{pre * scale:.2f}" if scale is not None and pre is not None else None
    out["afterAcqSharesPer"] = f"{post * scale:.2f}" if scale is not None and post is not None else None
    return out


_SIZES: dict | None = None


def issue_size(symbol: str, date_iso: str) -> float | None:
    """issue size (shares) from the latest held exchange MCAP file on or before the date (research/nse-pr/*-mcap.csv.gz, from 2024-02)."""
    global _SIZES
    if _SIZES is None:
        import pandas as pd
        _SIZES = {}
        for f in sorted((R / "nse-pr").glob("*-mcap.csv.gz")):
            d = f.name[:10]
            try:
                df = pd.read_csv(f, usecols=["Symbol", "Series", "Issue Size"])
            except (ValueError, OSError):
                continue
            for s, v in zip(df.Symbol[df.Series == "EQ"], df["Issue Size"][df.Series == "EQ"]):
                _SIZES.setdefault(str(s), []).append((d, float(v)))
    hist = _SIZES.get(symbol)
    if not hist:
        return None
    cand = [v for d, v in hist if d <= date_iso]
    return cand[-1] if cand else None


def parse_xbrl(blob: bytes) -> list[dict]:
    """one row per disclosure context of an insider-trading XBRL (in-bse-co taxonomy). Unknown structure -> [] (never guess)."""
    root = ET.fromstring(blob)
    main, rows = {}, {}
    disc = set()
    for c in root.iter(NS_I + "context"):
        if any(True for _ in c.iter(NS_D + "typedMember")):
            disc.add(c.get("id"))
    for e in root:
        tag = e.tag.split("}")[-1]
        ns = e.tag[1:].split("}")[0] if e.tag.startswith("{") else ""
        if not any(k in ns for k in ("in-bse-co", "in-capmkt", "in-nse")):
            continue
        cref, txt = e.get("contextRef"), (e.text or "").strip()
        if cref in disc:
            rows.setdefault(cref, {})[tag] = txt
        else:
            main[tag] = txt
    out = []
    for cref in sorted(rows, key=lambda s: (len(s), s)):
        d = rows[cref]
        out.append({"symbol": main.get("Symbol"), "isin": main.get("ISINCode"), "regulation": main.get("DisclosureUnderRegulation"),
                    "revised": main.get("RevisedFilling"), "date_of_filing": main.get("DateOfFiling"), "context": cref,
                    "personCategory": d.get("CategoryOfPerson"), "acqMode": d.get("ModeOfAcquisitionOrDisposal"),
                    "tdpTransactionType": d.get("SecuritiesAcquiredOrDisposedTransactionType"),
                    "befAcqSharesPer_raw": d.get("SecuritiesHeldPriorToAcquisitionOrDisposalPercentageOfShareholding"),
                    "afterAcqSharesPer_raw": d.get("SecuritiesHeldPostAcquistionOrDisposalPercentageOfShareholding"),
                    "befAcqSharesPer": None, "afterAcqSharesPer": None, "pct_scale": None,
                    "befAcqSharesNo": d.get("SecuritiesHeldPriorToAcquisitionOrDisposalNumberOfSecurity"),
                    "afterAcqSharesNo": d.get("SecuritiesHeldPostAcquistionOrDisposalNumberOfSecurity"),
                    "secAcq": d.get("SecuritiesAcquiredOrDisposedNumberOfSecurity"), "secVal": d.get("SecuritiesAcquiredOrDisposedValueOfSecurity"),
                    "secType": d.get("TypeOfInstrument"), "acqfromDt": d.get("DateOfAllotmentAdviceOrAcquisitionOfSharesOrSaleOfSharesSpecifyFromDate"),
                    "acqtoDt": d.get("DateOfAllotmentAdviceOrAcquisitionOfSharesOrSaleOfSharesSpecifyToDate"),
                    "intimDt": d.get("DateOfIntimationToCompany"), "exchange": d.get("ExchangeOnWhichTheTradeWasExecuted")})
    return out


FIELDS = ("personCategory", "acqMode", "tdpTransactionType", "befAcqSharesPer", "afterAcqSharesPer")


def _norm(f: str, v):
    if v is None or str(v).strip() in ("", "-", "NA", "None"):
        return None
    s = str(v).strip().replace(",", "")
    if f in ("befAcqSharesPer", "afterAcqSharesPer"):
        try:
            return round(float(s), 2)
        except ValueError:
            return None
    return " ".join(s.lower().split())


def equivalence(n: int) -> int:
    old, cutoff, start = [], dt.datetime(2026, 5, 1), dt.datetime(2024, 2, 1)
    for f in sorted(OLD.glob("*.json.gz")):
        for x in json.loads(gzip.decompress(f.read_bytes())):
            u = str(x.get("xbrl") or "")
            try:
                t = dt.datetime.strptime(str(x.get("date", "")).strip(), "%d-%b-%Y %H:%M")
            except ValueError:
                continue
            if u.startswith("https://nsearchives.nseindia.in/") and u.lower().endswith(".xml") and start <= t < cutoff:
                old.append(x)
    old.sort(key=lambda x: (x.get("xbrl"), x.get("pid") or "", x.get("did") or ""))
    random.Random(20261126).shuffle(old)
    by_url = {}
    for x in old:
        by_url.setdefault(x["xbrl"], []).append(x)
    urls = list(by_url)[:n]
    eq_dir = OUT / "equivalence-v2"
    eq_dir.mkdir(parents=True, exist_ok=True)
    res, cmp_rows = {"files_requested": 0, "files_ok": 0, "unparsed": 0, "records": 0, "matched": 0, "field_agree": {f: 0 for f in FIELDS}}, []
    for k, u in enumerate(urls):
        if k:
            time.sleep(DELAY)
        res["files_requested"] += 1
        try:
            blob = get(u, "application/xml")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                print(f"STOP: HTTP {e.code} on {u}", flush=True)
                break
            continue
        except OSError:
            continue
        (eq_dir / "raw").mkdir(exist_ok=True)
        (eq_dir / "raw" / f"{hashlib.sha256(blob).hexdigest()}.xml").write_bytes(blob)
        try:
            parsed = parse_xbrl(blob)
        except ET.ParseError:
            parsed = []
        x0 = by_url[u][0]
        d_iso = dt.datetime.strptime(str(x0.get("date")).strip(), "%d-%b-%Y %H:%M").date().isoformat()
        parsed = [resolve_pct(p_, issue_size(x0.get("symbol"), d_iso)) for p_ in parsed]
        if not parsed:
            res["unparsed"] += 1
            continue
        res["files_ok"] += 1
        for x in by_url[u]:
            res["records"] += 1
            cands = [p for p in parsed if _norm("befAcqSharesPer", p["befAcqSharesPer"]) == _norm("befAcqSharesPer", x.get("befAcqSharesPer"))
                     and _norm("afterAcqSharesPer", p["afterAcqSharesPer"]) == _norm("afterAcqSharesPer", x.get("afterAcqSharesPer"))] or parsed
            best = max(cands, key=lambda p: sum(_norm(f, p[f]) == _norm(f, x.get(f)) for f in FIELDS))
            ok = {f: _norm(f, best[f]) == _norm(f, x.get(f)) for f in FIELDS}
            res["matched"] += 1
            for f in FIELDS:
                res["field_agree"][f] += int(ok[f])
            cmp_rows.append({"xbrl": u, "symbol": x.get("symbol"), "date": x.get("date"), **{f"old_{f}": x.get(f) for f in FIELDS},
                             **{f"new_{f}": best[f] for f in FIELDS}, "n_contexts": len(parsed)})
    res["field_agree_share"] = {f: (v / res["matched"] if res["matched"] else None) for f, v in res["field_agree"].items()}
    res["all_fields_agree_share"] = (sum(all(_norm(f, r[f"old_{f}"]) == _norm(f, r[f"new_{f}"]) for f in FIELDS) for r in cmp_rows) / len(cmp_rows)) if cmp_rows else None
    res["parser_version"], res["seed"], res["written_utc"] = PARSER_VERSION, 20261126, dt.datetime.now(dt.timezone.utc).isoformat()
    (eq_dir / "equivalence.json").write_text(json.dumps(res, indent=1))
    with gzip.open(eq_dir / "pairs.json.gz", "wt") as fh:
        json.dump(cmp_rows, fh)
    print(json.dumps(res, indent=1))
    return 0


def list_filings(a: str, b: str) -> int:
    d0, d1 = dt.datetime.strptime(a, "%d-%m-%Y").date(), dt.datetime.strptime(b, "%d-%m-%Y").date()
    ld = OUT / "listings"
    ld.mkdir(parents=True, exist_ok=True)
    cur, n = d0, 0
    while cur <= d1:
        end = min(cur + dt.timedelta(days=6), d1)
        if n:
            time.sleep(DELAY)
        n += 1
        url = LIST_URL.format(a=cur.strftime("%d-%m-%Y"), b=end.strftime("%d-%m-%Y"))
        try:
            raw = get(url, "application/json")
            rows = json.loads(raw)["data"]
        except urllib.error.HTTPError as e:
            print(f"STOP: HTTP {e.code} for {cur}..{end}", flush=True)
            return 1
        except (ValueError, KeyError) as e:
            print(f"STOP: non-JSON listing {cur}..{end} ({type(e).__name__})", flush=True)
            return 1
        fn = ld / f"{cur.isoformat()}_{end.isoformat()}.json"
        fn.write_bytes(raw)
        with open(ld / "manifest.ndjson", "a") as fh:
            fh.write(json.dumps({"from": cur.isoformat(), "to": end.isoformat(), "rows": len(rows), "sha256": hashlib.sha256(raw).hexdigest(),
                                 "fetched_utc": dt.datetime.now(dt.timezone.utc).isoformat()}) + "\n")
        print(cur, end, len(rows), flush=True)
        cur = end + dt.timedelta(days=1)
    return 0


def _listed() -> list[dict]:
    seen, out = set(), []
    for f in sorted((OUT / "listings").glob("*.json")):
        for x in json.loads(f.read_bytes())["data"]:
            k = (x.get("appId"), x.get("xmlFileName"))
            if k not in seen:
                seen.add(k)
                out.append(x)
    return out


def fetch() -> int:
    held = {f.name[:-8] for f in OLD.glob("*.json.gz")}
    raw = OUT / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    idx_f = raw / "index.ndjson"
    done = {json.loads(l)["url"] for l in idx_f.read_text().splitlines()} if idx_f.exists() else set()
    todo = [x for x in _listed() if x.get("symbol") in held and x.get("xmlFileName") and x["xmlFileName"] not in done]
    print(f"to fetch: {len(todo)} XBRL files (symbols held in the old store)", flush=True)
    for k, x in enumerate(todo):
        if k:
            time.sleep(DELAY)
        try:
            blob = get(x["xmlFileName"], "application/xml")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                print(f"STOP: HTTP {e.code}", flush=True)
                return 1
            continue
        except OSError:
            continue
        h = hashlib.sha256(blob).hexdigest()
        (raw / f"{h}.xml").write_bytes(blob)
        with open(idx_f, "a") as fh:
            fh.write(json.dumps({"url": x["xmlFileName"], "sha256": h, "appId": x.get("appId"), "symbol": x.get("symbol"),
                                 "broadcastDateTime": x.get("broadcastDateTime"), "exchdisstime": x.get("exchdisstime"),
                                 "typeOfSubmission": x.get("typeOfSubmission"), "first_seen_utc": dt.datetime.now(dt.timezone.utc).isoformat()}) + "\n")
        if k % 100 == 0:
            print(k, flush=True)
    return 0


def build() -> int:
    raw = OUT / "raw"
    by_sym, n_files, n_unparsed = {}, 0, 0
    for l in (raw / "index.ndjson").read_text().splitlines():
        m = json.loads(l)
        n_files += 1
        try:
            rows = parse_xbrl((raw / f"{m['sha256']}.xml").read_bytes())
        except (ET.ParseError, OSError):
            rows = []
        if not rows:
            n_unparsed += 1
            continue
        bt = dt.datetime.strptime(m["broadcastDateTime"], "%d-%b-%Y %H:%M:%S")
        rows = [resolve_pct(r, issue_size(m.get("symbol") or r["symbol"], bt.date().isoformat())) for r in rows]
        for r in rows:
            r.update({"date": bt.strftime("%d-%b-%Y %H:%M"), "broadcast_seconds": m["broadcastDateTime"], "exchdisstime": m.get("exchdisstime"),
                      "appId": m.get("appId"), "typeOfSubmission": m.get("typeOfSubmission"), "xbrl": m["url"], "xbrl_sha256": m["sha256"],
                      "first_seen_utc": m["first_seen_utc"], "parser_version": PARSER_VERSION, "source": "corporates-pit-gg"})
            r["symbol"] = m.get("symbol") or r["symbol"]
            by_sym.setdefault(r["symbol"], []).append(r)
    for s, rows in by_sym.items():
        (OUT / f"{s}.json.gz").write_bytes(gzip.compress(json.dumps(rows).encode()))
    man = {"parser_version": PARSER_VERSION, "files": n_files, "unparsed": n_unparsed, "symbols": len(by_sym), "records": sum(map(len, by_sym.values())),
           "written_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
    (OUT / "build-manifest.json").write_text(json.dumps(man, indent=1))
    print(json.dumps(man, indent=1))
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "equivalence":
        raise SystemExit(equivalence(int(sys.argv[2])))
    if cmd == "list":
        raise SystemExit(list_filings(sys.argv[2], sys.argv[3]))
    raise SystemExit({"fetch": fetch, "build": build}[cmd]())
