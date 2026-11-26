#!/usr/bin/env python3
"""FLOW_EVENT_A1: announced-but-not-yet-effective Nifty index inclusions / exclusions (passive-demand events) on the liquid-250 benchmark
(owner's research-reset blueprint, work package 3; 26 Nov 2026). EXPLORATORY_HISTORICAL: all 407 origins are exposed.

Source: aditya-jha/nse-historical-membership (CC0 data) parsed NSE Indices press releases, archived at research/index-membership with sha256.
Announcement date = the press release's own date (file name ind_prs<DDMMYYYY>); NSE Indices issues these after market hours, so an event is
known from the FIRST session AFTER that date. An event is pending at origin o if it is known by o and the last session before its stated
effective date is after o (the index funds trade at that close, after the origin). No future membership is used.

Stages: events | feasibility | protocol | run (run refuses to repeat)."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/personal"))
sys.path.insert(0, str(ROOT / "backend"))
import trhome  # noqa: E402

R = trhome.research()
SRC = R / "index-membership"
OUT = R / "flow-event-a1"
A1 = R / "agg-all-signals-a1"
SEED = 20261126
WEIGHT, K_MATCH = 0.20, 5
# passive-demand tiers (fixed before any outcome): Nifty 50 > Next 50 > Midcap 150 > Smallcap 250; Nifty 100 / 500 are unions of these
IDX_W = {217: 4.0, 218: 2.0, 223: 1.0, 227: 0.5}


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def canon(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def ann_date(pdf_name: str) -> dt.date | None:
    m = re.match(r"ind_prs(\d{8})", pdf_name)
    if not m:
        return None
    try:
        return dt.datetime.strptime(m.group(1), "%d%m%Y").date()
    except ValueError:
        return None


def load_events(archive: Path) -> pd.DataFrame:
    """one row per (press release, index, symbol, sign) for the tiered indices, read from the archived JSON files only."""
    rows = []
    with tarfile.open(archive) as tf:
        for m in tf.getmembers():
            if not (m.isfile() and "/index_history/data/parsed/" in m.name and m.name.endswith(".json")):
                continue
            d = json.load(tf.extractfile(m))
            a = ann_date(d.get("source_pdf") or "")
            eff = d.get("effective_date")
            if a is None or not eff:
                continue
            for e in d.get("events") or []:
                if e.get("index_id") not in IDX_W:
                    continue
                for sym in e.get("included") or []:
                    rows.append((d["source_pdf"], a.isoformat(), eff, e["index_id"], sym.strip().upper(), 1))
                for sym in e.get("excluded") or []:
                    rows.append((d["source_pdf"], a.isoformat(), eff, e["index_id"], sym.strip().upper(), -1))
    return pd.DataFrame(rows, columns=["pr", "ann", "eff", "index_id", "symbol", "sign"])


def pending_scores(ev: pd.DataFrame, origins: list[str], dates: tuple[str, ...], sym_to_a: dict[str, list[int]]) -> pd.DataFrame:
    """(origin, a, score, first) for issuers with a pending event at the origin. score = sum over indices of tier weight x sign, using for each
    (issuer, index) the latest press release known at the origin; `first` = the event's first pending origin (for the event-level test)."""
    dates_arr = np.array(dates)
    ixp = {d: i for i, d in enumerate(dates)}
    ev = ev.copy()
    ev["known_i"] = np.searchsorted(dates_arr, ev.ann.to_numpy(), side="right")            # first session strictly after the release date
    ev["trade_i"] = np.searchsorted(dates_arr, ev.eff.to_numpy(), side="left") - 1          # last session before the effective date
    out, seen = [], set()
    for o in origins:
        i = ixp[o]
        k = ev[(ev.known_i <= i)]
        if k.empty:
            continue
        k = k.sort_values(["ann", "pr"]).groupby(["symbol", "index_id"], as_index=False).last()   # latest known release per (symbol, index)
        k = k[k.trade_i > i]
        if k.empty:
            continue
        k = k.assign(w=k.index_id.map(IDX_W) * k.sign)
        for sym, g in k.groupby("symbol"):
            sc = float(g.w.sum())
            if sc == 0:
                continue
            key = (sym, g.ann.min(), int(np.sign(sc)))
            first = key not in seen
            seen.add(key)
            for a in sym_to_a.get(sym, ()):
                out.append((o, a, sc, first, g.ann.min()))
    return pd.DataFrame(out, columns=["origin", "a", "score", "first", "cluster"])


def build():
    import liquid250_benchmark_20261125 as L
    c = L.ctx()
    info, dates = c["info"], tuple(c["bp"].dates)
    arch = sorted(SRC.glob("nse-historical-membership-*.tar.gz"))[-1]
    ev = load_events(arch)
    sym_to_a: dict[str, list[int]] = {}
    for a, x in enumerate(info):
        for s in x["symbols"]:
            sym_to_a.setdefault(s.strip().upper(), []).append(a)
    meta = pd.read_csv(A1 / "rows.csv.gz", usecols=["origin", "a"])
    origins = sorted(set(L.exposed()))
    sc = pending_scores(ev, origins, dates, sym_to_a)
    x = meta[meta.origin.isin(origins)].merge(sc.drop_duplicates(["origin", "a"]), on=["origin", "a"], how="left")
    x["score"] = x.score.fillna(0.0)
    x["first"] = x["first"].fillna(False).astype(bool)
    A = np.load(A1 / "features.npz", allow_pickle=True)
    nm = list(A["names"])
    full = pd.read_csv(A1 / "rows.csv.gz", usecols=["origin", "a"])
    for f in ("log_traded_value", "mom63"):
        full[f] = A["X"][:, nm.index(f)]
    x = x.merge(full, on=["origin", "a"], how="left")
    return ev, x, arch


def rk(s: pd.Series) -> pd.Series:
    return (s.rank(method="average") - 0.5) / s.count() - 0.5


def frame(x: pd.DataFrame) -> pd.DataFrame:
    P = pd.read_csv(A1 / "predictions.csv.gz", usecols=["STACK"])
    meta = pd.read_csv(A1 / "rows.csv.gz", usecols=["origin", "a"])
    x = x.merge(pd.concat([meta, P], axis=1), on=["origin", "a"], how="left", validate="one_to_one")
    lab = pd.read_csv(R / "benchmark-verify-20261125" / "labels-v2.csv.gz", usecols=["origin", "a", "v2"])
    x = x.merge(lab, on=["origin", "a"], how="left", validate="one_to_one")
    x["y"] = np.expm1(x.v2) * 100
    g = x.groupby("origin")
    x["base"] = g.STACK.transform(rk)
    x["r_liq"], x["r_mom"] = g.log_traded_value.transform(rk), g.mom63.transform(rk)
    return x


def event_ar(x: pd.DataFrame, flag: str = "first", score: str = "score") -> pd.DataFrame:
    """signed abnormal H20 return per event row: y minus the mean y of the K nearest same-origin non-event rows in (liquidity rank, momentum rank)."""
    out = []
    for o, g in x.dropna(subset=["y", "r_liq", "r_mom"]).groupby("origin"):
        evr = g[g[flag] & (g[score] != 0)]
        if evr.empty:
            continue
        ctl = g[g[score] == 0]
        if len(ctl) < K_MATCH:
            continue
        C = ctl[["r_liq", "r_mom"]].to_numpy()
        for r in evr.itertuples():
            d = (C[:, 0] - r.r_liq) ** 2 + (C[:, 1] - r.r_mom) ** 2
            nn = np.argsort(d, kind="mergesort")[:K_MATCH]
            out.append((o, r.a, r.cluster, float(np.sign(getattr(r, score))), r.y - float(ctl.y.to_numpy()[nn].mean())))
    return pd.DataFrame(out, columns=["origin", "a", "cluster", "sign", "ar"])


def cluster_stat(ar: pd.DataFrame, n_boot: int = 4000, seed: int = 0) -> dict:
    """mean over announcement clusters of the cluster-mean signed AR; one-sided bootstrap p (resampling clusters)."""
    if ar.empty:
        return {"n_clusters": 0}
    cm = (ar.assign(s=ar.sign * ar.ar).groupby("cluster").s.mean()).to_numpy()
    rng = np.random.default_rng(seed)
    bs = np.array([rng.choice(cm, len(cm)).mean() for _ in range(n_boot)])
    m = float(cm.mean())
    return {"mean_signed_ar_pp": m, "ci95": [float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], "p_one_sided": float(np.mean(bs - m + 0.0 >= m) if m > 0 else 1.0),
            "n_clusters": int(len(cm)), "n_events": int(len(ar)), "t": float(m / (cm.std(ddof=1) / np.sqrt(len(cm)))) if len(cm) > 2 else None}


def gains(x: pd.DataFrame, origins=None) -> pd.Series:
    from scipy.stats import spearmanr
    cand = x.base + WEIGHT * 0.5 * np.sign(x.score)                    # fixed tilt: +/- 0.1 in centred-rank units for pending events
    out = {}
    for o, idx in x.dropna(subset=["y", "base"]).groupby("origin").groups.items():
        if origins is not None and o not in origins:
            continue
        yy = x.y.loc[idx]
        out[o] = spearmanr(cand.loc[idx], yy).correlation - spearmanr(x.base.loc[idx], yy).correlation
    return pd.Series(out).sort_index()


def stage_events():
    OUT.mkdir(parents=True, exist_ok=True)
    ev, x, arch = build()
    ev.to_csv(OUT / "events.csv.gz", index=False)
    x.to_csv(OUT / "rows.csv.gz", index=False)
    log("events", len(ev), "pending rows", int((x.score != 0).sum()), "first-pending rows", int(x["first"].sum()), "archive", arch.name)


def stage_feasibility():
    if (OUT / "protocol.json").exists():
        raise SystemExit("frozen")
    x = pd.read_csv(OUT / "rows.csv.gz")
    first = x[x["first"] & (x.score != 0)]
    clusters = first.cluster.nunique()
    active = x[x.score != 0].origin.nunique()
    r = {"pending_rows": int((x.score != 0).sum()), "first_rows": int(len(first)), "clusters": int(clusters), "active_origins": int(active),
         "inclusions_first": int((first.score > 0).sum()), "exclusions_first": int((first.score < 0).sum()),
         "by_year_first": first.origin.str[:4].value_counts().sort_index().to_dict()}
    # placebo: same counts of pseudo-events among non-event rows of the same origins (labels read only with pseudo-events)
    xf = frame(x)
    rng = np.random.default_rng(SEED)
    sims = []
    for b in range(200):
        xp = xf.copy()
        xp["pscore"], xp["pfirst"] = 0.0, False
        for o, g in xf[xf["first"] & (xf.score != 0)].groupby("origin"):
            cand = xf.index[(xf.origin == o) & (xf.score == 0)]
            pick = rng.choice(cand, size=min(len(g), len(cand)), replace=False)
            xp.loc[pick, "pscore"] = g.score.to_numpy()[: len(pick)]
            xp.loc[pick, "pfirst"] = True
            xp.loc[pick, "cluster"] = g.cluster.to_numpy()[: len(pick)]
        xp2 = xp.assign(score=np.where(xp.pfirst, xp.pscore, 0.0), first=xp.pfirst)
        a = event_ar(xp2)
        if len(a):
            sims.append(a.assign(s=a.sign * a.ar).groupby("cluster").s.mean().mean())
    sims = np.array(sims)
    r["placebo_mean"] = float(sims.mean())
    r["placebo_sd"] = float(sims.std(ddof=1))
    r["mde80_pp"] = float(sims.std(ddof=1) * (1.645 + 0.842))
    g = {"F1_clusters": clusters >= 25, "F2_events": len(first) >= 100, "F3_power": r["mde80_pp"] <= 2.0}
    r["gates"] = {"F1_clusters": ">= 25 announcement clusters with a first-pending issued row", "F2_events": ">= 100 first-pending event rows",
                  "F3_power": "placebo 80% MDE of the cluster-mean signed abnormal H20 return <= 2.0 pp"}
    r["gate_results"] = g
    r["decision"] = "FEASIBLE" if all(g.values()) else "STOP: " + ", ".join(k for k, v in g.items() if not v)
    (OUT / "feasibility.json").write_text(json.dumps(r, indent=1, default=float))
    print(json.dumps(r, indent=1, default=float))


def stage_protocol():
    f = json.loads((OUT / "feasibility.json").read_text())
    if f["decision"] != "FEASIBLE":
        raise SystemExit("feasibility did not pass")
    if (OUT / "protocol.json").exists():
        raise SystemExit("frozen")
    p = {"schema": "TR_FLOW_EVENT_A1_PROTOCOL", "grade": "EXPLORATORY_HISTORICAL (407 exposed origins)",
         "inputs_sha256": {n: hashlib.sha256((OUT / n).read_bytes()).hexdigest() for n in ("events.csv.gz", "rows.csv.gz")},
         "archive": json.loads((SRC / "manifest.json").read_text()), "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
         "feasibility": {k: v for k, v in f.items() if k != "gates"},
         "event": "pending Nifty 50 / Next 50 / Midcap 150 / Smallcap 250 inclusion (+) or exclusion (-), known from the first session after the release "
                  "date, pending while the last session before the effective date is after the origin; score = sum of tier weights x sign " + json.dumps(IDX_W),
         "primary": {"H1_mechanism": "mean over announcement clusters of the cluster-mean signed abnormal v2 return at each event's FIRST pending origin; "
                                     f"abnormal = y - mean y of the {K_MATCH} nearest same-origin non-event issued rows in (traded-value rank, mom63 rank); "
                                     "SUPPORTED if mean > 0 and one-sided cluster-bootstrap p < 0.025, else NOT_SUPPORTED",
                     "H2_benchmark": f"paired IC gain of base + {WEIGHT}x0.5xsign(score) over STACK on all 407 origins; v11 rule (PROMISING_UNCONFIRMED / FUTILE if upper < 0.010 / NOT_SUPPORTED)"},
         "multiplicity": "H1 and H2 answer different questions (mechanism vs benchmark utility); each reported with its own rule; Holm over the two p-values also reported",
         "descriptive": ["inclusions vs exclusions separately", "by tier (Nifty 50 / Next 50 vs mid/small)", "by year"],
         "controls": {"shuffled_label": "y permuted within origin: H1 mean ~ 0", "placebo_year": "release dates shifted back one year (same season, other names): H1 mean ~ 0",
                      "planted": "y of event rows shifted by +2 pp x sign: H1 recovers > 0"},
         "no_tuning": "no other weights, matching, horizon or index set after the result", "seed": SEED}
    p["sha256"] = canon(p)
    (OUT / "protocol.json").write_text(json.dumps(p, indent=1, default=str))
    print("protocol", p["sha256"])


def stage_run():
    from app.forecast import inference as INF
    p = json.loads((OUT / "protocol.json").read_text())
    assert canon({k: v for k, v in p.items() if k != "sha256"}) == p["sha256"]
    for n, h in p["inputs_sha256"].items():
        assert hashlib.sha256((OUT / n).read_bytes()).hexdigest() == h, n
    assert hashlib.sha256(Path(__file__).read_bytes()).hexdigest() == p["script_sha256"], "script changed after freeze"
    if (OUT / "results.json").exists():
        raise SystemExit("already run")
    x = frame(pd.read_csv(OUT / "rows.csv.gz"))
    res = {"protocol": p["sha256"]}
    ar = event_ar(x)
    h1 = cluster_stat(ar)
    h1["decision"] = "SUPPORTED" if h1.get("mean_signed_ar_pp", 0) > 0 and h1.get("p_one_sided", 1) < 0.025 else "NOT_SUPPORTED"
    res["H1_mechanism"] = h1
    res["H1_inclusions"] = cluster_stat(ar[ar.sign > 0])
    res["H1_exclusions"] = cluster_stat(ar[ar.sign < 0])
    big = x[x.score.abs() >= 2]
    res["H1_tier_50_next50"] = cluster_stat(event_ar(x.assign(first=x["first"] & (x.score.abs() >= 2))))
    res["H1_tier_mid_small"] = cluster_stat(event_ar(x.assign(first=x["first"] & (x.score.abs() < 2))))
    res["H1_by_year"] = ar.assign(s=ar.sign * ar.ar).groupby(ar.origin.str[:4]).s.agg(["mean", "size"]).round(3).to_dict()
    gs = gains(x)
    a = gs.to_numpy()
    yrs = gs.groupby(gs.index.str[:4]).mean()
    h2 = {"mean": float(a.mean()), "ci95": [float(v) for v in INF.block_ci_mean(a, 0.95, 26, 3000)],
          "p": float(INF.conservative_stack(a, n_boot=1500, block_len=26)["p_max"]), "n": int(len(a)),
          "futility_vs_0.010": INF.futility(a, 0.010, level=0.95, block_len=26, n_boot=4000), "positive_share": float((gs > 0).mean()),
          "years_positive_share": float((yrs > 0).mean()), "active_origin_mean": float(gs[gs.index.isin(x[x.score != 0].origin.unique())].mean())}
    h2["decision"] = ("PROMISING_UNCONFIRMED" if h2["mean"] >= 0.010 and h2["p"] < 0.025 and h2["positive_share"] > 0.55 and h2["years_positive_share"] >= 0.6
                      else ("FUTILE" if h2["futility_vs_0.010"]["futile"] else "NOT_SUPPORTED"))
    res["H2_benchmark"] = h2
    ps = {"H1": h1.get("p_one_sided", 1.0), "H2": h2["p"]}
    o_ = sorted(ps, key=ps.get)
    res["holm"] = {o_[0]: min(1.0, 2 * ps[o_[0]]), o_[1]: max(min(1.0, 2 * ps[o_[0]]), ps[o_[1]])}
    rng = np.random.default_rng(SEED + 1)
    xs = x.copy()
    xs["y"] = xs.groupby("origin").y.transform(lambda s: pd.Series(rng.permutation(s.to_numpy()), index=s.index))
    res["control_shuffled_label"] = cluster_stat(event_ar(xs))
    # placebo year: rebuild pending scores with release and effective dates moved back 365 days
    import liquid250_benchmark_20261125 as L
    c = L.ctx()
    ev = pd.read_csv(OUT / "events.csv.gz")
    shift = lambda s: (pd.to_datetime(s) - pd.Timedelta(days=365)).dt.strftime("%Y-%m-%d")  # noqa: E731
    evp = ev.assign(ann=shift(ev.ann), eff=shift(ev.eff))
    sym_to_a: dict[str, list[int]] = {}
    for a_, inf in enumerate(c["info"]):
        for s_ in inf["symbols"]:
            sym_to_a.setdefault(s_.strip().upper(), []).append(a_)
    scp = pending_scores(evp, sorted(x.origin.unique()), tuple(c["bp"].dates), sym_to_a).drop_duplicates(["origin", "a"])
    xp = x.drop(columns=["score", "first", "cluster"]).merge(scp, on=["origin", "a"], how="left")
    xp["score"], xp["first"] = xp.score.fillna(0.0), xp["first"].fillna(False).astype(bool)
    res["control_placebo_year"] = cluster_stat(event_ar(xp))
    xq = x.copy()
    m = xq["first"] & (xq.score != 0)
    xq.loc[m, "y"] = xq.loc[m, "y"] + 2.0 * np.sign(xq.loc[m, "score"])
    res["control_planted_2pp"] = cluster_stat(event_ar(xq))
    res["controls_pass"] = {"shuffled_label": abs(res["control_shuffled_label"].get("mean_signed_ar_pp", 0)) < 0.75,
                            "placebo_year": res["control_placebo_year"].get("p_one_sided", 1) >= 0.025,
                            "planted": res["control_planted_2pp"].get("ci95", [0])[0] > 0}
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("events", "feasibility", "protocol", "run"))
    globals()["stage_" + ap.parse_args().stage]()


if __name__ == "__main__":
    main()
