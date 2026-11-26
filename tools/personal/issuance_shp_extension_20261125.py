import sys, json, gzip, re, datetime as dt
from pathlib import Path
from collections import defaultdict
from zoneinfo import ZoneInfo
sys.path.insert(0, "tools/personal"); sys.path.insert(0, "backend")
import trhome
import numpy as np
R = trhome.research(); IST = ZoneInfo("Asia/Kolkata")
raw = {f.name.split(".")[0] for f in (R / "news/nse-shp/raw").glob("*.xml.gz")}
tot = {}
for rid in raw:
    t = gzip.decompress((R / "news/nse-shp/raw" / f"{rid}.xml.gz").read_bytes()).decode("utf-8", "ignore")
    v = [int(x) for x in re.findall(r"<in-bse-shp:NumberOfFullyPaidUpEquityShares[^>]*>(\d+)<", t)]
    if v:
        tot[rid] = max(v)
fil = defaultdict(list)
for f in (R / "news/nse-shp/master").glob("*.json"):
    for r in json.loads(f.read_text()):
        try:
            b = dt.datetime.strptime(r["broadcastDate"], "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
            per = dt.datetime.strptime(r["date"], "%d-%b-%Y").date()
        except (KeyError, TypeError, ValueError):
            continue
        fil[f.stem].append((b, per, r.get("recordId")))
import liquid250_benchmark_20261125 as L
info = L.ctx()["info"]; issued = L.load_issued()
ex = sorted(o for o in L.exposed() if "2022-09-01" <= o < "2024-02-01")
cov = []
for o in ex:
    cut = dt.datetime.fromisoformat(o + "T15:30:00").replace(tzinfo=IST)
    ok = n = 0
    for a in issued[o]:
        n += 1
        fl = [x for s in info[int(a)]["symbols"] for x in fil.get(s, ()) if x[0] <= cut]
        if not fl:
            continue
        cur = max(fl, key=lambda x: (x[1], x[0]))
        tgt = [x for x in fl if 330 <= (cur[1] - x[1]).days <= 400]
        if cur[2] in tot and any(x[2] in tot for x in tgt):
            ok += 1
    cov.append(ok / n)
print(json.dumps({"raw_filings": len(raw), "raw_with_total": len(tot), "origins_2022-09..2024-01": len(ex), "mean_share_with_current_and_4q_earlier_total": float(np.mean(cov)), "min": float(np.min(cov)), "max": float(np.max(cov))}))
