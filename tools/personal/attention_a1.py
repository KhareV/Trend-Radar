#!/usr/bin/env python3
"""ATTN_A1: Wikipedia-attention overlay on the options-informed ranking comparator (free data run, 25 Nov 2026). EXPLORATORY_HISTORICAL (all 407
origins exposed; no promotion without prospective confirmation). Stages:
  feasibility   outcome-blind: coverage, names per origin, novelty vs momentum; gates frozen in this file before any outcome is read
  protocol      freeze the test protocol (only if feasibility passed)
  run           one run under the frozen protocol"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
SRC = R / "attention-wiki-20261125"
OUT = R / "attn-a1"
WEIGHT, MIN_NAMES, LAG = 0.20, 40, 2
GATES = {"F1_row_coverage": ">= 0.35 of issued rows have a defined abn", "F2_names_per_origin": ">= 40 names on >= 80% of origins",
         "F3_novelty": "|median within-origin Spearman(abn, mom21)| <= 0.5", "F4_variation": "share of defined rows with |abn| > 0.1 >= 0.30"}


def canon(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def build() -> pd.DataFrame:
    tags = json.loads((R / "liquid250-benchmark-20261125" / "issuance.json").read_text())["issued"]
    iss = np.load(R / "liquid250-benchmark-20261125" / "issuance.npz")
    exposed = sorted(pd.read_csv(R / "point-combo-c1" / "issued_table.csv.gz", usecols=["origin"]).origin.unique())
    series = {}
    for f in (SRC / "pageviews").glob("*.json"):
        d = json.loads(f.read_text())
        if "views" in d:
            s = pd.Series(d["views"], dtype=float)
            s.index = pd.to_datetime(s.index, format="%Y%m%d")
            series[f.stem] = s.asfreq("D")
    rows = []
    for o in exposed:
        od = pd.Timestamp(o)
        for a, t in zip(iss[f"iss__{o}"], tags[o]):
            sym = t.rsplit("#", 1)[0]
            s = series.get(sym)
            abn = lvl = np.nan
            if s is not None:
                recent = s[od - pd.Timedelta(days=LAG + 4): od - pd.Timedelta(days=LAG)]
                base = s[od - pd.Timedelta(days=LAG + 64): od - pd.Timedelta(days=LAG + 5)]
                if recent.notna().sum() >= 4 and base.notna().sum() >= 40:
                    abn = float(np.log1p(recent.mean()) - np.log1p(base.median()))
                    lvl = float(np.log1p(base.median()))
            rows.append((o, int(a), sym, abn, lvl))
    return pd.DataFrame(rows, columns=["origin", "a", "symbol", "abn", "level"])


def feasibility():
    OUT.mkdir(parents=True, exist_ok=True)
    df = build()
    df.to_csv(OUT / "features.csv.gz", index=False)
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz", usecols=["origin", "a"])
    F = np.load(R / "agg-all-signals-a1" / "features.npz", allow_pickle=True)
    meta["mom21"] = F["X"][:, list(F["names"]).index("mom21")]
    x = df.merge(meta, on=["origin", "a"], how="left")
    per = x.dropna(subset=["abn"]).groupby("origin")
    names = per.size()
    rho = per.apply(lambda g: g.abn.rank().corr(g.mom21.rank()) if len(g) >= 15 else np.nan).dropna()
    r = {"rows": len(df), "row_coverage": float(df.abn.notna().mean()), "origins": int(df.origin.nunique()),
         "share_origins_with_>=40_names": float((names.reindex(df.origin.unique()).fillna(0) >= MIN_NAMES).mean()),
         "median_names_per_origin": float(names.median()), "median_rho_abn_mom21": float(rho.median()),
         "share_|abn|>0.1": float((df.abn.dropna().abs() > 0.1).mean()),
         "mapped_symbols": len(list((SRC / "pageviews").glob("*.json"))), "gates": GATES}
    g = {"F1_row_coverage": r["row_coverage"] >= 0.35, "F2_names_per_origin": r["share_origins_with_>=40_names"] >= 0.80,
         "F3_novelty": abs(r["median_rho_abn_mom21"]) <= 0.5, "F4_variation": r["share_|abn|>0.1"] >= 0.30}
    r["gate_results"] = g
    r["decision"] = "FEASIBLE" if all(g.values()) else "STOP: " + ", ".join(k for k, v in g.items() if not v)
    (OUT / "feasibility.json").write_text(json.dumps(r, indent=1, default=float))
    print(json.dumps(r, indent=1, default=float))


def protocol():
    f = json.loads((OUT / "feasibility.json").read_text())
    if f["decision"] != "FEASIBLE":
        raise SystemExit("feasibility did not pass; no protocol")
    if (OUT / "protocol.json").exists():
        raise SystemExit("frozen")
    p = {"schema": "TR_ATTN_A1_PROTOCOL", "grade": "EXPLORATORY_HISTORICAL (407 exposed origins; ~50 prior registered studies on the same dates)",
         "inputs_sha256": hashlib.sha256((OUT / "features.csv.gz").read_bytes()).hexdigest(), "feasibility": {k: f[k] for k in f if k not in ("gates",)},
         "feature": f"abn = log1p(mean user pageviews over the 5 days ending {LAG} days before the origin) - log1p(median over the prior 60 days); Wikipedia "
                    "(Wikimedia REST, en, user agent); article mapped by Wikidata NSE ticker or validated Indian-company search; MISSING if unmapped or short history",
         "variants": {"ATTN_NEG": f"base - {WEIGHT} x centred rank of abn (attention -> later underperformance)",
                      "ATTN_POS": f"base + {WEIGHT} x centred rank of abn (attention -> short-term continuation)"},
         "comparator": "base = mean of within-origin centred ranks of OPT_RIDGE and OPT_GBT (OPT_A1), identical rows; rows without abn keep the base rank",
         "overlay_rule": f"only on origins with >= {MIN_NAMES} names with abn", "target": "v2 label, within-origin Spearman",
         "multiplicity": "Holm over {ATTN_NEG, ATTN_POS}",
         "decision_v11": "PROMISING_UNCONFIRMED only if mean paired IC gain >= +0.010, Holm p < 0.025, positive origins > 0.55, positive years >= 0.6; FUTILE if the "
                         "one-sided 95% upper block bound < +0.010; else NOT_SUPPORTED",
         "descriptive": ["univariate IC of abn on covered rows", "top-20 paired change"], "no_tuning": "no other window, lag, weight or sign after the result"}
    p["sha256"] = canon(p)
    (OUT / "protocol.json").write_text(json.dumps(p, indent=1))
    print("protocol", p["sha256"])


def run():
    from scipy.stats import spearmanr
    from app.forecast import inference as INF
    p = json.loads((OUT / "protocol.json").read_text())
    assert canon({k: v for k, v in p.items() if k != "sha256"}) == p["sha256"]
    assert hashlib.sha256((OUT / "features.csv.gz").read_bytes()).hexdigest() == p["inputs_sha256"]
    df = pd.read_csv(OUT / "features.csv.gz")
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz", usecols=["origin", "a"])
    O = pd.read_csv(R / "opt-a1" / "predictions.csv.gz")
    assert np.array_equal(O["a"].to_numpy(), meta["a"].to_numpy())
    df = df.merge(pd.concat([meta, O[["OPT_RIDGE", "OPT_GBT"]]], axis=1), on=["origin", "a"], how="left", validate="one_to_one")
    lab = pd.read_csv(R / "benchmark-verify-20261125" / "labels-v2.csv.gz", usecols=["origin", "a", "v2"])
    df = df.merge(lab, on=["origin", "a"], how="left", validate="one_to_one")
    df["y"] = np.expm1(df.v2) * 100
    rk = lambda s: (s.rank(method="average") - 0.5) / s.count() - 0.5          # noqa: E731
    g = df.groupby("origin")
    df["base"] = 0.5 * (g.OPT_RIDGE.transform(rk) + g.OPT_GBT.transform(rk))
    active = g.abn.transform("count") >= MIN_NAMES
    ov = g.abn.transform(rk).fillna(0.0).where(active, 0.0)
    df["ATTN_NEG"], df["ATTN_POS"] = df.base - WEIGHT * ov, df.base + WEIGHT * ov
    per = []
    for o, x in df.dropna(subset=["y"]).groupby("origin"):
        b = spearmanr(x.base, x.y).correlation
        row = {"origin": o, "base": b}
        for c in ("ATTN_NEG", "ATTN_POS"):
            row[c] = spearmanr(x[c], x.y).correlation - b
            row[c + "_top20"] = x.sort_values([c, "a"], ascending=[False, True]).head(20).y.mean() - x.sort_values(["base", "a"], ascending=[False, True]).head(20).y.mean()
        cov = x[x.abn.notna()]
        row["uni"] = spearmanr(cov.abn, cov.y).correlation if len(cov) >= MIN_NAMES else np.nan
        per.append(row)
    d = pd.DataFrame(per)

    def st(s):
        a = s.dropna().to_numpy()
        return {"mean": float(a.mean()), "ci95": [float(v) for v in INF.block_ci_mean(a, 0.95, 26, 3000)],
                "p": float(INF.conservative_stack(a, n_boot=1500, block_len=26)["p_max"]), "n": int(len(a))}
    res = {"protocol": p["sha256"], "origins": len(d), "active_origins": int(df[active].origin.nunique()), "base_ic": st(d.base)}
    ps = {}
    for c in ("ATTN_NEG", "ATTN_POS"):
        s_ = st(d[c])
        yrs = d[c].groupby(d.origin.str[:4]).mean()
        res[c] = {"gain_ic": s_, "futility_vs_0.010": INF.futility(d[c].to_numpy(), 0.010, level=0.95, block_len=26, n_boot=4000),
                  "positive_share": float((d[c] > 0).mean()), "by_year": yrs.round(4).to_dict(), "years_positive_share": float((yrs > 0).mean()),
                  "top20_change_pp": st(d[c + "_top20"])}
        ps[c] = s_["p"]
    order, run_max, holm = sorted(ps, key=ps.get), 0.0, {}
    for k, nm in enumerate(order):
        run_max = max(run_max, min(1.0, (len(order) - k) * ps[nm]))
        holm[nm] = run_max
    for c in ("ATTN_NEG", "ATTN_POS"):
        r_ = res[c]
        r_["holm_p"] = holm[c]
        r_["decision"] = ("PROMISING_UNCONFIRMED" if r_["gain_ic"]["mean"] >= 0.010 and holm[c] < 0.025 and r_["positive_share"] > 0.55 and r_["years_positive_share"] >= 0.6
                          else ("FUTILE" if r_["futility_vs_0.010"]["futile"] else "NOT_SUPPORTED"))
    res["univariate_abn_ic_covered"] = st(d.uni)
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    {"feasibility": feasibility, "protocol": protocol, "run": run}[sys.argv[1]]()
