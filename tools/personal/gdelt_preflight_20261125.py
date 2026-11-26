#!/usr/bin/env python3
"""GDELT_PREFLIGHT_20261125: outcome-blind feasibility of GDELT GKG company news for the liquid-250 benchmark. No forward return, label, journal or
private record leaves the Mac; nothing is sent to any cloud service. Stages:
  protocol  freeze the sample design, alias rules, definitions and feasibility gates (refuses to overwrite)
  fetch     download the frozen stratified sample of GKG 15-minute files (honest user agent, pacing, byte cap, stop on 401/403/429)
  analyze   coverage, precision/recall proxies, dedup, concentration, burstiness, novelty vs exchange disclosures, prior price moves, column bytes for a
            BigQuery estimate; gates -> FEASIBLE / STOP. Prior-session price moves use only data before the article's batch time."""
from __future__ import annotations

import bisect
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import re
import sys
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
OUT = R / "gdelt-preflight-20261125"
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
BASE = "https://data.gdeltproject.org/gdeltv2/"
SLOTS_UTC = ("013000", "050000", "091500", "160000")          # 07:00, 10:30, 14:45, 21:30 IST
BYTE_CAP = 600 * 2**20
COLS = {"GKGRECORDID": 0, "DATE": 1, "SourceCommonName": 3, "DocumentIdentifier": 4, "V2Themes": 8, "V2Organizations": 14, "V2Tone": 15,
        "TranslationInfo": 25, "Extras": 26}
SUFFIX = r"\b(limited|ltd|the|company|co|corporation|corp|inc|plc|pvt|private)\b"
GATES = {"G1_provenance": "DATE parseable on >= 99% of rows and the English feed present in every sampled year 2019-2026",
         "G2_precision": "title-or-URL confirmed share of matched (doc, issuer) pairs >= 0.60 overall and >= 0.70 for multi-token aliases",
         "G3_reach": "planning estimate of mean 20-session coverage (>= 1 matched doc) across roster issuers >= 0.40",
         "G4_concentration": "top-10 issuers' share of matched docs <= 0.60",
         "G5_novelty": "share of matched docs NOT within 48 h after a same-issuer exchange announcement >= 0.40 (store issuers)",
         "G6_effect": "ranking +0.010 IC needs a mean shift <= 1.0 pp on the covered share q (planning formula 0.010 x 9.4 / sqrt(q(1-q)))",
         "G7_events": "planning estimate of distinct issuer-weeks with >= 1 matched doc over 2019-2026 >= 2,000"}


def canon(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def norm(s: str) -> str:
    s = re.sub(r"[^a-z0-9& ]", " ", str(s).lower())
    return re.sub(r"\s+", " ", re.sub(SUFFIX, " ", s)).strip()


def second_wednesday(y, m):
    d = dt.date(y, m, 1)
    d += dt.timedelta(days=(2 - d.weekday()) % 7)
    return d + dt.timedelta(days=7)


def sample_files():
    out = []
    for y in range(2019, 2027):
        for m in (3, 9):
            d = second_wednesday(y, m)
            for s in SLOTS_UTC:
                stamp = d.strftime("%Y%m%d") + s
                out += [f"{stamp}.gkg.csv.zip", f"{stamp}.translation.gkg.csv.zip"]
    return out


def protocol():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "protocol.json").exists():
        raise SystemExit("frozen")
    p = {"schema": "TR_GDELT_PREFLIGHT_PROTOCOL", "grade": "OUTCOME_BLIND_FEASIBILITY (no forward return or label is read)",
         "source": {"dataset": "GDELT 2.0 GKG (English + translingual 15-minute files)", "terms": "GDELT: unlimited and unrestricted use without fee; redistribution with citation",
                    "bigquery_alternative": "gdelt-bq.gdeltv2.gkg_partitioned (_PARTITIONTIME pruning); not queried: no Google access is authorised on this Mac"},
         "sample": {"years": "2019-2026", "dates": "second Wednesday of March and of September", "slots_utc": list(SLOTS_UTC), "feeds": ["english", "translation"],
                    "files": sample_files(), "byte_cap": BYTE_CAP, "earlier_pilot_files": "the eight 10:30 IST files of 25 Nov informed this design and are excluded"},
         "aliases": "per roster symbol: store universe name, current exchange name (UDiFF FinInstrmNm), names seen in the held SLB files (with first/last date seen); "
                    "normalised (lower case, punctuation removed, suffixes limited/ltd/the/company/co/corporation/corp/inc/plc/pvt/private dropped; 'india' kept); "
                    "an alias mapping to > 1 symbol is AMBIGUOUS and unused; aliases shorter than 4 characters unused. Today's names are not evidence of earlier use.",
         "match": "exact equality between a normalised V2Organizations name and an alias; issuer valid only if in the frozen liquid-250 roster at the latest origin <= the "
                  "article's IST date",
         "event_time": "GKG DATE (15-minute batch in which GDELT first saw the article, UTC); publisher timestamps are not in GKG (gap); a feature at an origin may use "
                       "only articles with DATE < origin 15:30 IST; text is never re-read later (no edited-text use)",
         "dedup": "canonical URL (lower-case host without www/amp, no query/fragment/trailing slash); story clusters = identical normalised page titles across the sample",
         "precision_proxy": "a matched (doc, issuer) is CONFIRMED when the page title (Extras PAGE_TITLE) or the URL path contains the alias tokens or the symbol",
         "recall_proxy": "among docs whose title contains a multi-token alias of a roster issuer, the share with that issuer in V2Organizations",
         "novelty": "a matched doc FOLLOWS A FILING if the issuer (store symbol) has an NSE announcement in the 48 h before DATE",
         "prior_move": "|close/prevclose - 1| >= 4% on the last exchange session before the article's IST date (planning flag)",
         "planning": "per-issuer daily rate = hits / (files sampled x 0.25 h) x 24; coverage over 28 calendar days = 1 - exp(-28 rate); issuer-weeks = sum over issuers "
                     "of (1 - exp(-7 rate)) x 52 x 8; all labelled planning estimates (sparse sample: zero-hit issuers bias coverage down)",
         "gates": GATES,
         "decision": "FEASIBLE only if every gate passes; otherwise STOP with the failing gates named. FEASIBLE means a scored exploratory protocol may be frozen; "
                     "it does not run without the full history (BigQuery by the owner, or a sustained archive transfer the owner approves)"}
    p["sha256"] = canon(p)
    (OUT / "protocol.json").write_text(json.dumps(p, indent=1))
    print("protocol", p["sha256"])


def fetch():
    p = json.loads((OUT / "protocol.json").read_text())
    assert canon({k: v for k, v in p.items() if k != "sha256"}) == p["sha256"]
    raw = OUT / "raw"
    raw.mkdir(exist_ok=True)
    man_p = OUT / "manifest.json"
    man = json.loads(man_p.read_text()) if man_p.exists() else {}
    total = sum(v.get("bytes", 0) for v in man.values())
    cap = p["sample"]["byte_cap"]
    am = OUT / "amendment-1.json"
    if am.exists():                                                   # recorded before any analysis; hash-linked to the protocol
        a1 = json.loads(am.read_text())
        assert a1["parent_sha256"] == p["sha256"] and canon({k: v for k, v in a1.items() if k != "sha256"}) == a1["sha256"]
        cap = a1["byte_cap"]
        for f in list(man):
            if man[f]["state"] == "SKIPPED_BYTE_CAP":
                del man[f]
    for f in p["sample"]["files"]:
        if f in man and man[f]["state"] in ("ok", "404"):
            continue
        if total > cap:
            man[f] = {"state": "SKIPPED_BYTE_CAP"}
            continue
        try:
            with urlopen(Request(BASE + f, headers={"User-Agent": UA}), timeout=120) as r:
                data = r.read()
            (raw / f).write_bytes(data)
            total += len(data)
            man[f] = {"state": "ok", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "fetched_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
        except HTTPError as e:
            man[f] = {"state": str(e.code)}
            if e.code in (401, 403, 429):
                man_p.write_text(json.dumps(man, indent=1))
                raise SystemExit(f"stopping: HTTP {e.code}")
        except Exception as e:  # noqa: BLE001
            man[f] = {"state": type(e).__name__}
        man_p.write_text(json.dumps(man, indent=1))
        time.sleep(1.5)
    print(Counter(v["state"] for v in man.values()), round(total / 2**20, 1), "MB")


def amend():
    p = json.loads((OUT / "protocol.json").read_text())
    if (OUT / "amendment-1.json").exists() or (OUT / "results.json").exists():
        raise SystemExit("amendment exists or analysis already ran")
    a = {"schema": "TR_GDELT_PREFLIGHT_AMENDMENT", "amendment": 1, "parent_sha256": p["sha256"], "recorded_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
         "reason": "the 600 MB cap was applied in chronological file order and stopped after 78 files, leaving 2024-2026 unsampled; files are larger than planned",
         "change": "byte cap 1,000 MB to complete the SAME frozen file list; no design, alias, definition or gate change; no analysis had run",
         "byte_cap": 1000 * 2**20}
    a["sha256"] = canon(a)
    (OUT / "amendment-1.json").write_text(json.dumps(a, indent=1))
    print("amendment", a["sha256"])


def aliases():
    from app.data.universe import load_universe
    tags = json.loads((R / "liquid250-benchmark-20261125" / "issuance.json").read_text())["issued"]
    roster_syms = {t.rsplit("#", 1)[0] for v in tags.values() for t in v}
    names = defaultdict(set)
    first_seen = {}
    for u in load_universe():
        s = u.ticker[:-3] if u.ticker.endswith(".NS") else u.ticker
        names[s].add(("store", u.name))
    latest = sorted((R / "nse-bhavcopy").glob("2*.zip"))[-1]
    with zipfile.ZipFile(latest) as z:
        rows = csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8"))
        for r in rows:
            if r.get("FinInstrmNm"):
                names[r["TckrSymb"]].add(("exchange_current", r["FinInstrmNm"]))
    for f in sorted((R / "nse-slb").glob("SLBM_BC_*.DAT")):
        d = f.stem[-8:]
        day = f"{d[4:]}-{d[2:4]}-{d[:2]}"
        for line in f.read_text(encoding="latin-1").splitlines():
            p = [x.strip() for x in line.split(",")]
            if len(p) > 2 and p[0] and p[1]:
                names[p[1]].add(("slb_dated", p[0]))
                k = (p[1], norm(p[0]))
                first_seen[k] = min(first_seen.get(k, day), day)
    alias_to = defaultdict(set)
    for s in roster_syms:
        for src, nm in names.get(s, ()):
            a = norm(nm)
            if len(a) >= 4:
                alias_to[a].add(s)
    usable = {a: next(iter(v)) for a, v in alias_to.items() if len(v) == 1}
    ambiguous = {a: sorted(v) for a, v in alias_to.items() if len(v) > 1}
    return tags, roster_syms, usable, ambiguous, first_seen


def canon_url(u: str) -> str:
    m = re.match(r"https?://([^/]+)([^?#]*)", u.strip().lower())
    if not m:
        return u.strip().lower()
    host = re.sub(r"^(www\.|amp\.|m\.)", "", m.group(1))
    return host + re.sub(r"/(amp/?)?$", "", m.group(2)).rstrip("/")


def prior_moves():
    """session date -> {symbol: |close/prevclose - 1|} from the held exchange files (read lazily)."""
    from functools import lru_cache
    files = sorted(f.stem for f in (R / "nse-bhavcopy").glob("2*.zip"))

    @lru_cache(maxsize=None)
    def day(d):
        with zipfile.ZipFile(R / "nse-bhavcopy" / f"{d}.zip") as z:
            df = list(csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8")))
        out = {}
        for r in df:
            sym = r.get("TckrSymb") or r.get("SYMBOL")
            c = r.get("ClsPric") or r.get("CLOSE")
            pc = r.get("PrvsClsgPric") or r.get("PREVCLOSE")
            ser = r.get("SctySrs") or r.get("SERIES")
            try:
                if ser and ser.strip() in ("EQ", "BE", "BZ") and float(pc) > 0:
                    out[sym.strip()] = abs(float(c) / float(pc) - 1)
            except (TypeError, ValueError):
                pass
        return out

    def before(ist_date: str):
        k = bisect.bisect_left(files, ist_date) - 1
        return day(files[k]) if k >= 0 else {}
    return before


def announcements(sym, cache={}):
    if sym not in cache:
        p = R / "nse-announcements" / f"{sym}.json.gz"
        ts = []
        if p.exists():
            for r in json.loads(gzip.decompress(p.read_bytes())):
                for k in ("an_dt", "exchdisstime"):
                    try:
                        ts.append(dt.datetime.strptime(str(r[k]).strip(), "%d-%b-%Y %H:%M:%S"))
                        break
                    except (KeyError, ValueError):
                        continue
        cache[sym] = sorted(ts)
    return cache[sym]


def analyze():
    p = json.loads((OUT / "protocol.json").read_text())
    assert canon({k: v for k, v in p.items() if k != "sha256"}) == p["sha256"]
    man = json.loads((OUT / "manifest.json").read_text())
    tags, roster_syms, usable, ambiguous, first_seen = aliases()
    origins = sorted(tags)
    store = {f.name[:-8] for f in (R / "nse-announcements").glob("*.json.gz")}
    moved = prior_moves()
    csv.field_size_limit(10**9)
    col_bytes = Counter()
    rows_total = date_ok = 0
    files_by_year = defaultdict(lambda: defaultdict(int))
    pairs, recall_n, recall_hit = [], 0, 0
    urls, titles = Counter(), Counter()
    per_issuer_file = defaultdict(Counter)
    multi_alias = {a for a in usable if " " in a}
    for f, meta in sorted(man.items()):
        if meta.get("state") != "ok":
            continue
        feed = "translation" if ".translation." in f else "english"
        stamp = f[:14]
        files_by_year[stamp[:4]][feed] += 1
        with zipfile.ZipFile(OUT / "raw" / f) as z:
            text = z.read(z.namelist()[0]).decode("utf-8", "ignore")
        for row in csv.reader(io.StringIO(text), delimiter="\t"):
            if len(row) < 16:
                continue
            rows_total += 1
            for c, ix in COLS.items():
                if ix < len(row):
                    col_bytes[c] += len(row[ix].encode())
            try:
                t_utc = dt.datetime.strptime(row[1], "%Y%m%d%H%M%S")
                date_ok += 1
            except ValueError:
                continue
            ist = t_utc + dt.timedelta(hours=5, minutes=30)
            k = bisect.bisect_right(origins, ist.date().isoformat()) - 1
            if k < 0:
                continue
            ros = {t.rsplit("#", 1)[0] for t in tags[origins[k]]}
            extras = row[26] if len(row) > 26 else ""
            m_ = re.search(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", extras)
            title = norm(m_.group(1)) if m_ else ""
            url = row[4]
            path = norm(re.sub(r"[-_/.]", " ", url))
            orgs = {norm(o.split(",")[0]) for o in (row[14] or row[13]).split(";") if o}
            hit = {usable[o] for o in orgs if o in usable and usable[o] in ros}
            for a in multi_alias:                                     # recall proxy: title names a roster issuer by a multi-token alias
                s_ = usable[a]
                if s_ in ros and title and re.search(r"\b" + re.escape(a) + r"\b", title):
                    recall_n += 1
                    recall_hit += s_ in hit
            for s_ in hit:
                al = [a for a, v in usable.items() if v == s_ and a in orgs]
                conf = bool(title) and any(re.search(r"\b" + re.escape(a) + r"\b", title) or re.search(r"\b" + re.escape(a) + r"\b", path) for a in al) \
                    or bool(re.search(r"\b" + re.escape(s_.lower()) + r"\b", title + " " + path))
                fol = None
                if s_ in store:
                    ts = announcements(s_)
                    j = bisect.bisect_right(ts, ist)
                    fol = j > 0 and (ist - ts[j - 1]) <= dt.timedelta(hours=48)
                pm = moved(ist.date().isoformat()).get(s_)
                pairs.append({"file": f, "feed": feed, "year": stamp[:4], "slot": stamp[8:], "symbol": s_, "multi_token": any(" " in a for a in al),
                              "has_title": bool(title), "confirmed": conf, "follows_filing": fol, "prior_move_4pct": (pm is not None and pm >= 0.04),
                              "curl": canon_url(url), "title": title[:120]})
                per_issuer_file[s_][f] += 1
            urls[canon_url(url)] += 1
            if title:
                titles[title] += 1
    files_ok = [f for f, m in man.items() if m.get("state") == "ok"]
    nfiles = len(files_ok)
    hits = Counter(x["symbol"] for x in pairs)
    roster_last = {t.rsplit("#", 1)[0] for t in tags[origins[-1]]}
    rate = {s_: hits.get(s_, 0) / (nfiles * 0.25) * 24 for s_ in roster_last}          # per day, planning
    cov = float(np.mean([1 - np.exp(-28 * r) for r in rate.values()]))
    weeks = float(sum(1 - np.exp(-7 * r) for r in rate.values()) * 52 * 8)
    tw = [x for x in pairs if x["has_title"]]
    prec = float(np.mean([x["confirmed"] for x in tw])) if tw else None
    prec_multi = float(np.mean([x["confirmed"] for x in tw if x["multi_token"]])) if any(x["multi_token"] for x in tw) else None
    nov = [x["follows_filing"] for x in pairs if x["follows_filing"] is not None]
    top10 = sum(c for _, c in hits.most_common(10)) / max(1, sum(hits.values()))
    q = cov
    need = 0.010 * 9.4 / np.sqrt(q * (1 - q)) if 0 < q < 1 else None
    disp = [np.var(list(c.values()) + [0] * (nfiles - len(c))) / max(1e-9, np.mean(list(c.values()) + [0] * (nfiles - len(c)))) for c in per_issuer_file.values()]
    res = {"protocol": p["sha256"], "files_ok": nfiles, "files_by_year_feed": {y: dict(v) for y, v in sorted(files_by_year.items())},
           "rows": rows_total, "date_parse_share": date_ok / max(1, rows_total),
           "aliases": {"usable": len(usable), "ambiguous": len(ambiguous), "roster_symbols_ever": len(roster_syms),
                       "roster_symbols_with_alias": len(set(usable.values())), "ambiguous_examples": dict(list(ambiguous.items())[:10])},
           "matched_pairs": len(pairs), "distinct_issuers_matched": len(hits), "by_feed": Counter(x["feed"] for x in pairs),
           "by_year": dict(sorted(Counter(x["year"] for x in pairs).items())), "by_slot": dict(sorted(Counter(x["slot"] for x in pairs).items())),
           "top_issuers": hits.most_common(15), "top10_share": top10,
           "precision_proxy": {"pairs_with_title": len(tw), "confirmed_share": prec, "multi_token_confirmed_share": prec_multi},
           "recall_proxy": {"title_mentions": recall_n, "matched_share": (recall_hit / recall_n) if recall_n else None},
           "dedup": {"duplicate_canonical_urls_within_sample": int(sum(c - 1 for c in urls.values() if c > 1)),
                     "matched_docs_in_title_clusters": int(sum(1 for x in pairs if x["title"] and titles[x["title"]] > 1))},
           "novelty": {"store_issuer_pairs": len(nov), "follows_filing_48h_share": float(np.mean(nov)) if nov else None},
           "prior_move_4pct_share": float(np.mean([x["prior_move_4pct"] for x in pairs])) if pairs else None,
           "burstiness_var_over_mean_median": float(np.median(disp)) if disp else None,
           "planning": {"roster_coverage_28d_mean": cov, "issuer_weeks_2019_2026": weeks, "needed_mean_shift_pp_for_ic_0.010": need,
                        "point_mae_needed_shift_pp": float(np.sqrt(0.2 * 8.24 / q)) if q > 0 else None},
           "bigquery_column_bytes_per_15min_file_mean": {c: col_bytes[c] / max(1, nfiles) for c in COLS}}
    eng_years = {y for y, v in files_by_year.items() if v.get("english")}
    g = {"G1_provenance": res["date_parse_share"] >= 0.99 and all(str(y) in eng_years for y in range(2019, 2027)),
         "G2_precision": (prec or 0) >= 0.60 and (prec_multi or 0) >= 0.70,
         "G3_reach": cov >= 0.40, "G4_concentration": top10 <= 0.60,
         "G5_novelty": (1 - (res["novelty"]["follows_filing_48h_share"] or 1)) >= 0.40,
         "G6_effect": need is not None and need <= 1.0, "G7_events": weeks >= 2000}
    res["gates"] = g
    res["decision"] = "FEASIBLE" if all(g.values()) else "STOP: " + ", ".join(k for k, v in g.items() if not v)
    (OUT / "pairs.json").write_text(json.dumps(pairs))
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps({k: v for k, v in res.items() if k not in ("aliases",)}, indent=1, default=float)[:7000])
    print("aliases", {k: v for k, v in res["aliases"].items() if k != "ambiguous_examples"})


if __name__ == "__main__":
    {"protocol": protocol, "amend": amend, "fetch": fetch, "analyze": analyze}[sys.argv[1]]()
