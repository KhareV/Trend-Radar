#!/usr/bin/env python3
"""Phase B (owner precision-first directive, 26 Nov 2026): SEC original-vintage management guidance, bounded source feasibility.
NOT a predictive study: no price or return is read. Fixed sample before any outcome: the 12 quarterly results releases each of Accenture
(8-K item 2.02), Cognizant (8-K item 2.02) and Wipro (6-K) filed 2019-01-01..2021-12-31, plus Infosys' FY2019 20-F (exposure table).

Conduct: documented public endpoints only (data.sec.gov submissions; www.sec.gov/Archives filing indexes named by accession); exhibit names are
read from the filing index, never guessed; one request at a time, >= 3.6 s apart; stop on 401/403/429; byte cap; raw kept in the private store
(research/sec-guidance/raw, content-addressed) with a manifest (url, status, bytes, sha256, fetched UTC, response Date).

Stages: fetch | extract | report."""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome  # noqa: E402

R = trhome.research()
OUT = R / "sec-guidance"
RAW = OUT / "raw"
import os
import shutil
# SEC's fair-access policy asks for a declared contact; it is read from the environment at run time and never stored in the repository
UA = f"TrendRadar Personal Research {os.environ['SEC_UA_CONTACT']}" if os.environ.get("SEC_UA_CONTACT") else "TrendRadar-personal-research/1.0 (local, single-user)"
DISK_FLOOR = 15 * 1024 ** 3
DELAY, CAP_BYTES = 3.6, 100 * 1024 * 1024
ISSUERS = {"ACN": ("0001467373", "8-K"), "CTSH": ("0001058290", "8-K"), "WIT": ("0001123799", "6-K"), "INFY": ("0001067491", "20-F")}
WINDOW = ("2019-01-01", "2021-12-31")
_last = [0.0]


class Refused(Exception):
    pass


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def get(url: str) -> bytes | None:
    """one paced GET; cached by URL in the manifest; 404 -> None; 401/403/429 -> Refused (stop)."""
    OUT.mkdir(parents=True, exist_ok=True)
    RAW.mkdir(parents=True, exist_ok=True)
    man = OUT / "manifest.ndjson"
    if man.exists():
        for line in man.read_text().splitlines():
            m = json.loads(line)
            if m["url"] == url and m["status"] == 200:
                return gzip.decompress((RAW / f"{m['sha256']}.gz").read_bytes())
    used = sum(json.loads(x).get("bytes", 0) for x in man.read_text().splitlines()) if man.exists() else 0
    if used > CAP_BYTES:
        raise Refused(f"byte cap reached ({used})")
    if shutil.disk_usage("/").free < DISK_FLOOR:
        raise Refused("free disk below the 15 GiB floor")
    wait = DELAY - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
    rec = {"url": url, "fetched_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            rec.update(status=r.status, content_type=r.headers.get("Content-Type"), date=r.headers.get("Date"))
    except urllib.error.HTTPError as e:
        rec.update(status=e.code, bytes=0)
        _last[0] = time.time()
        with man.open("a") as fh:
            fh.write(json.dumps(rec) + "\n")
        if e.code in (401, 403, 429):
            raise Refused(f"{e.code} {url}")
        return None
    _last[0] = time.time()
    h = hashlib.sha256(body).hexdigest()
    (RAW / f"{h}.gz").write_bytes(gzip.compress(body))
    rec.update(bytes=len(body), sha256=h)
    with man.open("a") as fh:
        fh.write(json.dumps(rec) + "\n")
    return body


def filings(cik: str) -> list[dict]:
    """all filings of a CIK from the submissions JSON and its older pages (filings.files) that overlap the window."""
    base = json.loads(get(f"https://data.sec.gov/submissions/CIK{cik}.json"))
    out = []

    def add(r):
        for i in range(len(r["form"])):
            out.append({k: r[k][i] for k in ("accessionNumber", "filingDate", "acceptanceDateTime", "form", "items", "primaryDocument", "primaryDocDescription") if k in r})
    add(base["filings"]["recent"])
    for f in base["filings"].get("files", []):
        if f["filingTo"] >= WINDOW[0] and f["filingFrom"] <= WINDOW[1]:
            add(json.loads(get(f"https://data.sec.gov/submissions/{f['name']}")))
    return [x for x in out if WINDOW[0] <= x["filingDate"] <= WINDOW[1]]


def index_url(cik: str, acc: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{acc}-index.htm"


def parse_index(b: bytes) -> dict:
    t = b.decode("utf8", "replace")
    acc = re.search(r"Accepted</div>\s*<div class=\"info\">([^<]+)</div>", t)
    docs = re.findall(r'<td scope="row">\d*</td>\s*<td scope="row">([^<]*)</td>\s*<td scope="row"><a href="([^"]+)">([^<]+)</a>(?:[^<]*)</td>\s*<td scope="row">([^<]*)</td>', t)
    return {"accepted_et": acc.group(1).strip() if acc else None, "docs": [{"description": d[0].strip(), "href": d[1], "name": d[2], "type": d[3].strip()} for d in docs]}


def stage_fetch():
    plan = {}
    try:
        for tk, (cik, form) in ISSUERS.items():
            if tk == "WIT":
                continue                                            # Wipro's releases come from the exchange route (stage wit_nse)
            fl = filings(cik)
            if tk in ("ACN", "CTSH"):
                cand = [f for f in fl if f["form"] == "8-K" and "2.02" in (f.get("items") or "")]
            elif tk == "WIT":
                cand = [f for f in fl if f["form"] == "6-K" and f["filingDate"][5:7] in ("01", "04", "07", "10") and 8 <= int(f["filingDate"][8:]) <= 28]
            else:
                cand = [f for f in fl if f["form"] == "20-F" and f["filingDate"][:4] == "2019"]
            log(tk, "filings in window", len(fl), "candidates", len(cand))
            got = []
            for f in sorted(cand, key=lambda f: f["filingDate"]):
                ix = get(index_url(cik, f["accessionNumber"]))
                if ix is None:
                    continue
                p = parse_index(ix)
                exh = [d for d in p["docs"] if re.match(r"EX-99", d["type"]) or (tk == "INFY" and d["type"] == "20-F")]
                if tk == "WIT":
                    # a results 6-K carries the quarterly press release; screened by the exhibit description and later by its text
                    exh = [d for d in exh if re.search(r"press|release|result", d["description"] + d["name"], re.I)] or exh[:1]
                docs = []
                for d in exh[:2]:
                    b = get("https://www.sec.gov" + d["href"])
                    docs.append({**d, "sha256": hashlib.sha256(b).hexdigest() if b else None})
                got.append({**f, "accepted_et": p["accepted_et"], "exhibits": docs})
            plan[tk] = got
    except Refused as e:
        plan["_refused"] = str(e)
        log("REFUSED", e)
    (OUT / "sample.json").write_text(json.dumps(plan, indent=1))
    log("done", {k: len(v) for k, v in plan.items() if isinstance(v, list)})


# ------------------------------------------------------------------------------------------------------------------------------- pure rules
def midpoint_deviation(actual: float | None, low: float | None, high: float | None) -> float | None:
    """100 x (actual / midpoint - 1); withheld / missing guidance or a non-positive midpoint -> None (unknown, never zero)."""
    if actual is None or low is None or high is None or high < low:
        return None
    mid = (low + high) / 2.0
    return None if mid <= 0 else 100.0 * (actual / mid - 1.0)


def accepted_to_ist(accepted_utc_iso: str) -> dt.datetime:
    """SEC acceptance (UTC, as in the submissions JSON and verified against the filing index for ACN 2020-03-19) -> IST."""
    from zoneinfo import ZoneInfo
    t = dt.datetime.fromisoformat(accepted_utc_iso.replace("Z", "+00:00"))
    return t.astimezone(ZoneInfo("Asia/Kolkata"))


def first_usable_session(accepted_utc_iso: str, sessions: list[str], buffer_min: int = 30, extra_sessions: int = 0) -> str | None:
    """conservative availability: acceptance + buffer; usable from the close of the first regular session whose 15:30 IST close is at or after
    that moment (+ optional sensitivity sessions). A release after 15:30 IST is never usable at that day's close."""
    t = accepted_to_ist(accepted_utc_iso) + dt.timedelta(minutes=buffer_min)
    for k, d in enumerate(sessions):
        close = dt.datetime.fromisoformat(d + "T15:30:00").replace(tzinfo=t.tzinfo)
        if close >= t:
            j = k + extra_sessions
            return sessions[j] if j < len(sessions) else None
    return None


def stage_clock():
    """clock census of the cached submissions metadata (no new request): IST acceptance of each results filing in the window."""
    out = {}
    for tk, (cik, form) in ISSUERS.items():
        man = OUT / "manifest.ndjson"
        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        if not any(json.loads(x)["url"] == url and json.loads(x)["status"] == 200 for x in man.read_text().splitlines()):
            out[tk] = "NOT_FETCHED (stopped after the www.sec.gov 403)"
            continue
        fl = filings(cik)                                                  # served from cache only for fetched pages
        c = [f for f in fl if f["form"] == form and (form != "8-K" or "2.02" in (f.get("items") or ""))]
        rows = []
        for f in c:
            ist = accepted_to_ist(f["acceptanceDateTime"])
            rows.append({"filed": f["filingDate"], "accession": f["accessionNumber"], "accepted_utc": f["acceptanceDateTime"], "accepted_ist": ist.strftime("%Y-%m-%d %H:%M:%S"),
                         "after_1530_ist": ist.time() >= dt.time(15, 30)})
        out[tk] = {"n": len(rows), "all_after_1530_ist": all(r["after_1530_ist"] for r in rows), "rows": rows}
    (OUT / "clock_census.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: (v if isinstance(v, str) else {"n": v["n"], "all_after_1530_ist": v["all_after_1530_ist"], "first": v["rows"][0]["accepted_ist"] if v["rows"] else None}) for k, v in out.items()}, indent=1))


def stage_wit_nse():
    """Wipro's quarterly results press release as disseminated on the exchange (same document as its 6-K), for the fixed 12 results days
    filed 2019-01-01..2021-12-31: the first 'Press Release' announcement on each 'Financial Result Updates' day. Exchange archive under
    ADR-FC-01 (c) conduct; attachment URL taken from the held announcement record, never guessed."""
    from collections import OrderedDict
    recs = json.loads(gzip.decompress((R / "nse-announcements" / "WIPRO.json.gz").read_bytes()))
    day = lambda r: str(r.get("an_dt", ""))[:11]  # noqa: E731
    res_days = OrderedDict()
    for r in sorted(recs, key=lambda r: dt.datetime.strptime(r["an_dt"], "%d-%b-%Y %H:%M:%S")):
        t = dt.datetime.strptime(r["an_dt"], "%d-%b-%Y %H:%M:%S")
        if WINDOW[0] <= t.strftime("%Y-%m-%d") <= WINDOW[1] and r.get("desc", "").startswith("Financial Result") and "period ended" in (r.get("attchmntText") or ""):
            res_days.setdefault(day(r), r)
    plan = []
    for d, rr in res_days.items():
        pr = sorted([r for r in recs if day(r) == d and r.get("desc") == "Press Release"], key=lambda r: r["an_dt"])
        plan.append({"results_day": d, "results_record": rr.get("attchmntText"), "press_release": pr[0] if pr else None})
    out = []
    try:
        for p_ in plan:
            r = p_["press_release"]
            if r is None:
                out.append({**p_, "status": "NO_PRESS_RELEASE_RECORD"})
                continue
            b = get(r["attchmntFile"])
            out.append({"results_day": p_["results_day"], "an_dt": r["an_dt"], "exchdisstime": r.get("exchdisstime"), "url": r["attchmntFile"],
                        "sha256": hashlib.sha256(b).hexdigest() if b else None, "status": "OK" if b else "404"})
    except Refused as e:
        out.append({"_refused": str(e)})
    (OUT / "wit_nse_sample.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps([{k: v for k, v in o.items() if k in ("results_day", "an_dt", "status")} for o in out], indent=0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("fetch", "clock", "wit_nse"))
    globals()["stage_" + ap.parse_args().stage]()


if __name__ == "__main__":
    main()
