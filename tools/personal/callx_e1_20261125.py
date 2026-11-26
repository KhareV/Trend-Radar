#!/usr/bin/env python3
"""CALLX_E1: outcome-blind feasibility of extracting COMPARABLE operating metrics from consecutive earnings-call transcripts filed on NSE
(owner instruction 2026-11-25, the "100-pair call study" recommended by the findings folder of the same date). No price, return, label, journal or
outcome is read. Stages:

  protocol  write and hash the frozen rules (refuses to overwrite)
  sample    choose 100 consecutive-transcript pairs from the held announcement index (metadata only), hash the sample
  fetch     retrieve both transcript PDFs of every pair from the exchange archive (ADR-FC-01 (c) conduct), keep raw bytes and hashes
  extract   text layer -> fixed metric vocabulary -> (family, number, unit, snippet) per document; comparable pairs; timing vs results filing
  sheet     write the verification sheet: a fixed random subset of comparable pairs with both snippets
  score     read the reviewer's judgments and apply the frozen gates"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import io
import json
import logging
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

R = trhome.research()
ANN = R / "nse-announcements"
OUT = R / "callx-e1-20261125"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
HOSTS = {"nsearchives.nseindia.com", "archives.nseindia.com", "nsearchives.nseindia.in", "archives.nseindia.in"}
logging.getLogger("pypdf").setLevel(logging.ERROR)

FAMILIES = {   # frozen vocabulary: operating quantities that are reported as a number with a unit and can change between quarters
    "order_book": r"order ?book|order backlog|unexecuted order",
    "order_inflow": r"order inflows?|new orders?|order intake",
    "volume": r"sales volumes?|volume growth|dispatch(?:es)?|volumes? (?:grew|growth|was|were|of)",
    "capacity_utilisation": r"capacity utili[sz]ation|utili[sz]ation (?:level|rate|was|of|at)",
    "operating_margin": r"ebitda margins?|operating margins?|ebit margins?",
    "net_interest_margin": r"net interest margins?|\bnim\b",
    "credit_cost": r"credit costs?|slippages?|gross npa|gnpa|net npa|nnpa",
    "loan_aum_growth": r"(?:loan book|advances|aum|assets under management|disbursements?)\b.{0,30}?(?:grew|growth|increased|rose|up)",
    "deposit_growth": r"deposits?\b.{0,30}?(?:grew|growth|increased|rose)",
    "realisation": r"realisations?|realizations?|price per (?:tonne|ton|unit)",
    "working_capital_days": r"working capital days|inventory days|receivable days|debtor days|cash conversion cycle",
    "attrition": r"attrition",
    "deal_wins": r"deal wins?|total contract value|\btcv\b",
    "same_store_growth": r"same[- ]store|like[- ]for[- ]like|\blfl\b|\bsssg\b",
}
UNIT = r"(-?\d{1,3}(?:,\d{2,3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*(%|percent|per cent|crores?|cr\b|bps|basis points|days|tonnes|million tonnes|mt\b|x\b|times)"
WINDOW = 120
N_PAIRS, PER_YEAR, MAX_PER_SECTOR_YEAR = 100, 20, 4
VERIFY_N = 30


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def canon(o) -> str:
    return sha(json.dumps(o, sort_keys=True, separators=(",", ":")).encode())


def stage_protocol():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "protocol.json").exists():
        raise SystemExit("protocol already frozen")
    p = {"schema": "TR_CALLX_E1_PROTOCOL", "status": "OUTCOME_BLIND_FEASIBILITY", "frozen_before": "any transcript of this study is fetched or read",
         "question": "How often can the SAME operating quantity (company, metric, unit, period) be extracted from two consecutive NSE-filed earnings-call transcripts, and when did that information first become public relative to the transcript filing?",
         "population": "consecutive transcript filings (45-150 days apart, later one 2022-01-01..2026-10-19 15:30 IST) of symbols that were issued in the liquid-250 benchmark from 2021-06 (nse-shp master list) and have a held NSE announcement file",
         "transcript_filter": "desc/attachment text mentions transcript and earnings/investor/analyst/conference/call/results; PDF on an NSE archive host; not 'will be uploaded'; timestamp = later of an_dt and exchdisstime; 00:00:00 and 15:30:00 placeholders excluded",
         "sample": {"pairs": N_PAIRS, "per_later_year": PER_YEAR, "years": [2022, 2023, 2024, 2025, 2026], "one_pair_per_issuer": True, "max_per_sector_per_year": MAX_PER_SECTOR_YEAR,
                    "order": "sha256('CALLX-E1|' + symbol + '|' + later_date)"},
         "fetch": "both PDFs; honest user agent; 1.25 s pacing; NSE hosts only; <= 15 MB; stop on 401/403/429; raw bytes kept with sha256",
         "extraction": {"families": FAMILIES, "unit_pattern": UNIT, "window_chars": WINDOW, "pages_max": 60,
                        "rule": "lower-cased text layer; first number+unit within WINDOW characters after a family term; whole document (prepared remarks and Q&A)"},
         "comparable_pair": "the same family extracted in both documents of a pair",
         "timing": "for the later transcript: latest financial-results announcement of the same symbol in the 30 days before it (held index; desc/attachment mentions financial result / outcome of board meeting with results); lag in days; also the earliest audio/recording announcement between the two",
         "verification": {"subset": f"{VERIFY_N} comparable pairs drawn with numpy default_rng(612) from all comparable pairs", "reviewer": "one reader (the assistant), not blind double annotation",
                          "joint_correct": "both snippets: the number is the named metric of THIS company, the unit is right, and it refers to the reporting period of that call (not guidance, not another segment's subtotal unless the family is segment-level, not a prior-year comparison)"},
         "gates": {"G1_acquisition": "at least 90% of the 200 PDFs retrieved with a usable text layer (> 2,000 characters)",
                   "G2_comparability": "at least 40% of the 100 pairs have at least one comparable family",
                   "G3_accuracy": "joint correctness on the verified subset >= 90% AND its Wilson 95% lower bound >= 80%",
                   "G4_timing": "report only: median lag from the results filing to the transcript filing; if >= 3 days the transcript is not the first public source and any return test must anchor on the results/call date",
                   "decision": "all of G1-G3 pass -> draft a ranking preregistration on comparable changes (outcomes still sealed); else STOP with the failed gate"},
         "not_done": "no prices, returns, labels, journals or outcomes are read; no model is fitted"}
    p["sha256"] = canon(p)
    (OUT / "protocol.json").write_text(json.dumps(p, indent=1))
    print("protocol", p["sha256"])


def check():
    p = json.loads((OUT / "protocol.json").read_text())
    body = {k: v for k, v in p.items() if k != "sha256"}
    assert canon(body) == p["sha256"], "protocol hash"
    return p


def is_transcript(r, text):
    if not re.search(r"\btranscripts?\b", text) or not re.search(r"\b(earnings?|investors?|analysts?|conference|con\.?\s+call|results?)\b", text):
        return False
    return not re.search(r"\b(will be|shall be|to be) (uploaded|made available|published|provided)", text)


def ts_of(r):
    try:
        return max(dt.datetime.strptime(str(r[k]).strip(), "%d-%b-%Y %H:%M:%S") for k in ("an_dt", "exchdisstime"))
    except (KeyError, ValueError):
        return None


def stage_sample():
    check()
    from app.data.universe import load_universe
    sector = {u.ticker[:-3] if u.ticker.endswith(".NS") else u.ticker: u.sector for u in load_universe()}
    roster = {p.stem for p in (R / "news" / "nse-shp" / "master").glob("*.json")}
    cand = defaultdict(list)
    for p in sorted(ANN.glob("*.json.gz")):
        s = p.name[:-8]
        if s not in roster:
            continue
        docs = {}
        for r in json.loads(gzip.decompress(p.read_bytes())):
            if str(r.get("symbol") or "").strip() != s:
                continue
            u = str(r.get("attchmntFile") or "").strip()
            pu = urlparse(u)
            if pu.scheme != "https" or pu.hostname not in HOSTS or not pu.path.lower().endswith(".pdf"):
                continue
            if not is_transcript(r, " ".join(str(r.get(k) or "") for k in ("desc", "attchmntText")).lower()):
                continue
            t = ts_of(r)
            if t is None or t.strftime("%H:%M:%S") in ("00:00:00", "15:30:00") or not (dt.datetime(2021, 1, 1) <= t <= dt.datetime(2026, 10, 19, 15, 30)):
                continue
            docs[t.date()] = min((t, u), docs.get(t.date(), (t, u)))
        ds = sorted(docs)
        for a, b in zip(ds, ds[1:]):
            if 45 <= (b - a).days <= 150 and 2022 <= b.year <= 2026:
                key = sha(f"CALLX-E1|{s}|{b}".encode())
                cand[b.year].append({"key": key, "symbol": s, "sector": sector.get(s, "Unknown"), "earlier": {"ts": docs[a][0].isoformat(), "url": docs[a][1]},
                                     "later": {"ts": docs[b][0].isoformat(), "url": docs[b][1]}})
    chosen, used = [], set()
    for y in (2022, 2023, 2024, 2025, 2026):
        per_sec, n = Counter(), 0
        for c in sorted(cand[y], key=lambda c: c["key"]):
            if c["symbol"] in used or per_sec[c["sector"]] >= MAX_PER_SECTOR_YEAR:
                continue
            chosen.append({**c, "year": y})
            used.add(c["symbol"])
            per_sec[c["sector"]] += 1
            n += 1
            if n == PER_YEAR:
                break
    assert len(chosen) == N_PAIRS, len(chosen)
    s = {"candidates_by_year": {str(y): len(v) for y, v in cand.items()}, "roster_symbols": len(roster), "pairs": chosen}
    s["sha256"] = canon(s)
    (OUT / "sample.json").write_text(json.dumps(s, indent=1))
    print({"candidates_by_year": s["candidates_by_year"], "chosen": len(chosen), "sectors": Counter(c["sector"] for c in chosen).most_common(8), "sha": s["sha256"][:16]})


def stage_fetch():
    check()
    smp = json.loads((OUT / "sample.json").read_text())
    raw = OUT / "raw"
    raw.mkdir(exist_ok=True)
    man = {}
    if (OUT / "fetch.json").exists():
        man = json.loads((OUT / "fetch.json").read_text())
    for c in smp["pairs"]:
        for side in ("earlier", "later"):
            u = c[side]["url"]
            if u in man and man[u].get("state") == "ok":
                continue
            try:
                with urlopen(Request(u, headers={"User-Agent": UA}), timeout=30) as r:
                    if urlparse(r.geturl()).hostname not in HOSTS:
                        man[u] = {"state": "redirect_off_host"}
                        continue
                    data = r.read(15_000_001)
                if len(data) > 15_000_000 or not data.startswith(b"%PDF"):
                    man[u] = {"state": "size_or_format", "bytes": len(data)}
                else:
                    h = sha(data)
                    (raw / f"{h}.pdf").write_bytes(data)
                    man[u] = {"state": "ok", "sha256": h, "bytes": len(data)}
            except HTTPError as e:
                man[u] = {"state": str(e.code)}
                if e.code in (401, 403, 429):
                    (OUT / "fetch.json").write_text(json.dumps(man, indent=1))
                    raise SystemExit(f"stopping: HTTP {e.code}")
            except Exception as e:      # noqa: BLE001
                man[u] = {"state": type(e).__name__}
            time.sleep(1.25)
        (OUT / "fetch.json").write_text(json.dumps(man, indent=1))
    print(Counter(v["state"] for v in man.values()))


def doc_text(h):
    import pypdf
    pdf = pypdf.PdfReader(io.BytesIO((OUT / "raw" / f"{h}.pdf").read_bytes()))
    return re.sub(r"\s+", " ", " ".join((p.extract_text() or "") for p in pdf.pages[:60])).lower()


def extract_doc(text):
    out = {}
    for fam, pat in FAMILIES.items():
        for m in re.finditer(pat, text):
            n = re.search(UNIT, text[m.end(): m.end() + WINDOW])
            if n:
                st = max(0, m.start() - 80)
                out[fam] = {"value": n.group(1), "unit": n.group(2), "snippet": text[st: m.end() + n.end() + 40]}
                break
    return out


def results_before(symbol, later_ts):
    rows = json.loads(gzip.decompress((ANN / f"{symbol}.json.gz").read_bytes()))
    best, audio = None, None
    for r in rows:
        if str(r.get("symbol") or "").strip() != symbol:
            continue
        t = ts_of(r)
        if t is None or t > later_ts or (later_ts - t).days > 30:
            continue
        txt = " ".join(str(r.get(k) or "") for k in ("desc", "attchmntText")).lower()
        if re.search(r"financial results?|outcome of (?:the )?board meeting.{0,80}results?|results? for the (?:quarter|period)", txt) and not re.search(r"transcript", txt):
            best = t if best is None or t > best else best
        if re.search(r"audio|recording", txt) and not re.search(r"transcript", txt):
            audio = t if audio is None or t < audio else audio
    return best, audio


def stage_extract():
    check()
    smp = json.loads((OUT / "sample.json").read_text())
    man = json.loads((OUT / "fetch.json").read_text())
    res = []
    for c in smp["pairs"]:
        docs = {}
        for side in ("earlier", "later"):
            f = man.get(c[side]["url"], {})
            if f.get("state") != "ok":
                docs[side] = {"state": f.get("state", "missing")}
                continue
            try:
                t = doc_text(f["sha256"])
            except Exception as e:      # noqa: BLE001
                docs[side] = {"state": "parse_" + type(e).__name__}
                continue
            docs[side] = {"state": "ok", "chars": len(t), "text_layer": len(t) > 2000, "qa": bool(re.search(r"question.{0,6}answer|first question|next question", t)),
                          "metrics": extract_doc(t) if len(t) > 2000 else {}}
        lt = dt.datetime.fromisoformat(c["later"]["ts"])
        rb, au = results_before(c["symbol"], lt)
        common = sorted(set(docs["earlier"].get("metrics", {})) & set(docs["later"].get("metrics", {})))
        res.append({"key": c["key"], "symbol": c["symbol"], "sector": c["sector"], "year": c["year"], "docs": docs, "common": common,
                    "results_to_transcript_days": None if rb is None else round((lt - rb).total_seconds() / 86400, 2),
                    "audio_to_transcript_days": None if au is None else round((lt - au).total_seconds() / 86400, 2)})
    (OUT / "extract.json").write_text(json.dumps(res, indent=1))
    ok = [d for r in res for d in r["docs"].values() if d.get("text_layer")]
    fam = Counter(f for r in res for f in r["common"])
    lags = [r["results_to_transcript_days"] for r in res if r["results_to_transcript_days"] is not None]
    summ = {"pdfs": 2 * len(res), "usable_text_layer": len(ok), "pairs_both_usable": sum(all(d.get("text_layer") for d in r["docs"].values()) for r in res),
            "pairs_with_comparable_family": sum(bool(r["common"]) for r in res), "comparable_families": dict(fam.most_common()),
            "comparable_by_year": {y: sum(bool(r["common"]) for r in res if r["year"] == y) for y in (2022, 2023, 2024, 2025, 2026)},
            "results_found": len(lags), "results_to_transcript_days_quantiles": [float(np.quantile(lags, q)) for q in (0.1, 0.25, 0.5, 0.75, 0.9)] if lags else None,
            "audio_found": sum(r["audio_to_transcript_days"] is not None for r in res)}
    (OUT / "extract_summary.json").write_text(json.dumps(summ, indent=1))
    print(json.dumps(summ, indent=1))


def stage_sheet():
    check()
    res = json.loads((OUT / "extract.json").read_text())
    items = [(r["key"], f) for r in res for f in r["common"]]
    rng = np.random.default_rng(612)
    pick = sorted(rng.choice(len(items), size=min(30, len(items)), replace=False).tolist())
    by = {r["key"]: r for r in res}
    sheet = []
    for n, k in enumerate(pick):
        key, fam = items[k]
        r = by[key]
        sheet.append({"id": n, "symbol": r["symbol"], "sector": r["sector"], "year": r["year"], "family": fam,
                      "earlier": r["docs"]["earlier"]["metrics"][fam], "later": r["docs"]["later"]["metrics"][fam]})
    (OUT / "verify_sheet.json").write_text(json.dumps(sheet, indent=1))
    print(f"{len(sheet)} items from {len(items)} comparable family-pairs")


def stage_score():
    p = check()
    sheet = json.loads((OUT / "verify_sheet.json").read_text())
    judg = json.loads((OUT / "verify_judgments.json").read_text())
    summ = json.loads((OUT / "extract_summary.json").read_text())
    ok = sum(1 for j in judg if j["joint_correct"])
    n = len(judg)
    assert n == len(sheet)
    z = 1.959964
    ph = ok / n
    lo = (ph + z * z / (2 * n) - z * np.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n))) / (1 + z * z / n)
    g1 = summ["usable_text_layer"] / summ["pdfs"]
    g2 = summ["pairs_with_comparable_family"] / 100
    lags = summ["results_to_transcript_days_quantiles"]
    gates = {"G1_acquisition": {"value": g1, "pass": g1 >= 0.90}, "G2_comparability": {"value": g2, "pass": g2 >= 0.40},
             "G3_accuracy": {"value": ph, "wilson_lower": lo, "pass": ph >= 0.90 and lo >= 0.80, "correct": ok, "n": n},
             "G4_timing_median_days": lags[2] if lags else None}
    gates["decision"] = "DRAFT_RANKING_PREREGISTRATION" if all(gates[g]["pass"] for g in ("G1_acquisition", "G2_comparability", "G3_accuracy")) else \
        "STOP: " + ", ".join(g for g in ("G1_acquisition", "G2_comparability", "G3_accuracy") if not gates[g]["pass"])
    gates["reasons_incorrect"] = Counter(j.get("reason", "") for j in judg if not j["joint_correct"]).most_common()
    (OUT / "score.json").write_text(json.dumps({"protocol": p["sha256"], **gates}, indent=1))
    print(json.dumps(gates, indent=1))


if __name__ == "__main__":
    {"protocol": stage_protocol, "sample": stage_sample, "fetch": stage_fetch, "extract": stage_extract, "sheet": stage_sheet, "score": stage_score}[sys.argv[1]]()
