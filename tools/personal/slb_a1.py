#!/usr/bin/env python3
"""SLB_A1: securities-lending short-interest overlay on the options-informed ranking comparator (owner breakthrough mandate, cycle 3 pilot).
EXPLORATORY_HISTORICAL (exposed origins). Mirrors the margin-funding pilot design so the two are comparable: one fixed overlay, fixed sign and weight,
no tuning after the result. Stages: protocol | run."""
import bisect, csv, hashlib, json, sys, zipfile, io
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal")); sys.path.insert(0, str(ROOT / "backend"))
import trhome
R = trhome.research(); OUT = R / "slb-a1"; SLB = R / "nse-slb"
WEIGHT, MIN_NAMES = 0.20, 40

def canon(o): return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def protocol():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "protocol.json").exists(): raise SystemExit("frozen")
    p = {"schema": "TR_SLB_A1_PROTOCOL", "grade": "EXPLORATORY_HISTORICAL (all 407 origins were inspected by earlier studies)",
         "feasibility_basis": "nse-slb census: open positions on 70.8% and a traded lending fee on 20.4% of issued rows; files for the session before each origin (EOD files are posted after the 15:30 cutoff of their own day)",
         "feature": "SI = total outstanding SLB quantity across series at the previous session's end / median cash traded quantity (EQ/BE) over the 20 held cash files up to that session; missing when no open position file row or < 10 cash observations",
         "hypothesis": "heavily borrowed (high SI) stocks underperform over the next 20 sessions (fixed negative sign)",
         "comparator": "base = average of the within-origin centred ranks of OPT_RIDGE and OPT_GBT (OPT_A1 walk-forward predictions)",
         "candidate": f"base - {WEIGHT} x centred within-covered rank of SI (missing -> 0); overlay only on origins with >= {MIN_NAMES} covered names",
         "target": "v2 label (next regular open -> 20th regular close), Spearman within origin",
         "decision_v11": "PROMISING only if mean paired IC gain >= +0.010, conservative stack p < 0.025, share of positive origins > 0.55, positive in >= 60% of calendar years; FUTILE if the one-sided 95% upper block bound < +0.010",
         "secondary": ["univariate IC of -SI on covered rows", "top-20 paired return change (same cost both sides)"],
         "no_tuning": "no alternative sign, weight, denominator or window after the result"}
    p["sha256"] = canon(p); (OUT / "protocol.json").write_text(json.dumps(p, indent=1)); print("protocol", p["sha256"])

@lru_cache(maxsize=64)
def cash_qty(day):
    from app.forecast import bhavpanel as BP
    df = BP.parse_zip((R / "nse-bhavcopy" / f"{day}.zip").read_bytes())
    return dict(zip(df["symbol"], df["qty"]))

def run():
    from scipy.stats import spearmanr
    from app.forecast import inference as INF
    import liquid250_benchmark_20261125 as L
    p = json.loads((OUT / "protocol.json").read_text()); assert canon({k: v for k, v in p.items() if k != "sha256"}) == p["sha256"]
    info = L.ctx()["info"]; issued = L.load_issued()
    held = sorted(f.stem for f in (R / "nse-bhavcopy").glob("2*.zip"))
    tab = pd.read_csv(R / "point-combo-c1" / "issued_table.csv.gz", usecols=["origin", "a", "i"])
    rows = []
    for o in sorted(tab.origin.unique()):
        k = bisect.bisect_left(held, o) - 1; d = held[k]; dd = d[8:10] + d[5:7] + d[:4]
        pos = defaultdict(float)
        f = SLB / f"slb_openpos_{dd}.csv"
        if f.exists():
            for r in list(csv.reader(open(f, encoding="latin-1")))[1:]:
                try: pos[r[1].strip()] += float(r[-1])
                except (ValueError, IndexError): pass
        qs = [cash_qty(x) for x in held[max(0, k - 19): k + 1]]
        for a in issued[o]:
            syms = info[int(a)]["symbols"]
            q = [v for qd in qs for s in syms if (v := qd.get(s)) and v > 0]
            si = next((pos[s] for s in reversed(syms) if pos.get(s)), None)
            rows.append((o, int(a), (si / np.median(q)) if (si and len(q) >= 10) else np.nan))
    df = pd.DataFrame(rows, columns=["origin", "a", "si"]).merge(tab, on=["origin", "a"], how="left", validate="one_to_one")
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz", usecols=["origin", "a"])
    O = pd.read_csv(R / "opt-a1" / "predictions.csv.gz")
    O = pd.concat([meta, O[["OPT_RIDGE", "OPT_GBT"]]], axis=1)
    df = df.merge(O, on=["origin", "a"], how="left", validate="one_to_one")
    lab = pd.read_csv(R / "benchmark-verify-20261125" / "labels-v2.csv.gz", usecols=["origin", "a", "v2"])
    df = df.merge(lab, on=["origin", "a"], how="left", validate="one_to_one"); df["y"] = np.expm1(df.v2) * 100
    rk = lambda s: (s.rank(method="average") - 0.5) / s.count() - 0.5          # noqa: E731
    g = df.groupby("origin")
    df["base"] = 0.5 * (g.OPT_RIDGE.transform(rk) + g.OPT_GBT.transform(rk))
    cnt = g.si.transform("count")
    df["ov"] = (-g.si.transform(rk)).fillna(0.0).where(cnt >= MIN_NAMES, 0.0)
    df["cand"] = df.base + WEIGHT * df.ov
    per = []
    for o, x in df.dropna(subset=["y"]).groupby("origin"):
        b, c = spearmanr(x.base, x.y).correlation, spearmanr(x.cand, x.y).correlation
        cov = x[x.si.notna()]
        u = spearmanr(-cov.si, cov.y).correlation if len(cov) >= MIN_NAMES else np.nan
        t_old = x.sort_values(["base", "a"], ascending=[False, True]).head(20).y.mean()
        t_new = x.sort_values(["cand", "a"], ascending=[False, True]).head(20).y.mean()
        per.append((o, b, c, c - b, u, t_new - t_old, len(cov) / len(x)))
    d = pd.DataFrame(per, columns=["origin", "base", "cand", "gain", "uni", "top20", "coverage"])
    st = lambda s: {"mean": float(s.mean()), "ci95": [float(v) for v in INF.block_ci_mean(s.to_numpy(), 0.95, 26, 3000)], "p": float(INF.conservative_stack(s.to_numpy(), n_boot=1500, block_len=26)["p_max"])}  # noqa: E731
    fu = INF.futility(d.gain.to_numpy(), 0.010, level=0.95, block_len=26, n_boot=4000)
    yrs = d.gain.groupby(d.origin.str[:4]).mean()
    gs = st(d.gain)
    res = {"protocol": p["sha256"], "origins": int(len(d)), "mean_coverage": float(d.coverage.mean()), "active_origins": int((df.groupby("origin").si.count() >= MIN_NAMES).sum()),
           "base_ic": st(d.base), "cand_ic": st(d.cand), "gain_ic": gs, "futility_vs_0.010": fu, "positive_share": float((d.gain > 0).mean()),
           "by_year": yrs.round(4).to_dict(), "years_positive_share": float((yrs > 0).mean()), "univariate_neg_si_ic_covered": st(d.uni.dropna()), "top20_change_pp": st(d.top20)}
    res["decision"] = ("PROMISING_UNCONFIRMED" if gs["mean"] >= 0.010 and gs["p"] < 0.025 and res["positive_share"] > 0.55 and res["years_positive_share"] >= 0.6
                       else ("FUTILE" if fu.get("futile") else "NOT_SUPPORTED"))
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float)); print(json.dumps(res, indent=1, default=float))

if __name__ == "__main__":
    {"protocol": protocol, "run": run}[sys.argv[1]]()
