#!/usr/bin/env python3
"""CPEER_A1: point-in-time peer groups from trailing return correlations, as an overlay on the options-informed ranking comparator
(26 Nov 2026, Phase 2 screen D of the owner's principal quant-ML prompt). EXPLORATORY_HISTORICAL: all 407 origins are exposed and about 50
registered studies have used them; no promotion without prospective confirmation. Mirrors ATTN_A1 (fixed weight, same comparator, same
decision rule) so the result is comparable with the other overlays. Stages:
  feasibility   outcome-blind gates (coverage, names, novelty) + a placebo MDE (within-origin shuffled feature; labels read only with it)
  protocol      freeze and hash the protocol (only if feasibility passed)
  run           one run under the frozen protocol, with shuffled-label, placebo-peer and planted-signal controls

Peers (causal, at the origin close): among the as-of issued liquid-250 names of the origin, daily log returns of the exchange panel over the
252 sessions ending at the origin (|log return| > 0.4 set missing; a name needs >= 230 finite days), minus the equal-weight mean of those names
(market residual), standardised per name; the 10 names with the highest residual correlation are its peers. No sector label is used."""
from __future__ import annotations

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
OUT = R / "cpeer-a1"
WEIGHT, K, WIN, MINOBS, JUMP, MIN_NAMES = 0.20, 10, 252, 230, 0.4, 40
SEED = 20261126
GATES = {"F1_row_coverage": ">= 0.90 of issued rows have cpeer_mom", "F2_names_per_origin": ">= 200 names on >= 80% of origins",
         "F3_novelty": "|median within-origin Spearman(cpeer_mom, sec_mom63)| <= 0.6 and |...(cpeer_mom, mom63)| <= 0.7",
         "F4_power": "placebo (within-origin shuffled cpeer_mom) one-sided 80% MDE of the IC gain <= 0.010"}


def canon(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def rk(s: pd.Series) -> pd.Series:
    return (s.rank(method="average") - 0.5) / s.count() - 0.5


def build() -> pd.DataFrame:
    import liquid250_benchmark_20261125 as L
    c = L.ctx()
    bp, row_of = c["bp"], c["row_of"]
    ixp = {d: i for i, d in enumerate(bp.dates)}
    with np.errstate(all="ignore"):
        lr = np.full(bp.close.shape, np.nan)
        lr[:, 1:] = np.log(bp.close[:, 1:] / bp.close[:, :-1])
    lr[np.abs(lr) > JUMP] = np.nan
    iss = np.load(R / "liquid250-benchmark-20261125" / "issuance.npz")
    exposed = sorted(pd.read_csv(R / "point-combo-c1" / "issued_table.csv.gz", usecols=["origin"]).origin.unique())
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz", usecols=["origin", "a"])
    F = np.load(R / "agg-all-signals-a1" / "features.npz", allow_pickle=True)
    nm = list(F["names"])
    for f in ("mom63", "sec_mom63", "rel_mom63"):
        meta[f] = F["X"][:, nm.index(f)]
    rows = []
    for o in exposed:
        i = ixp[o]
        ids = np.array([int(a) for a in iss[f"iss__{o}"]])
        pr = row_of[ids]
        W = np.full((len(ids), WIN), np.nan)
        okr = pr >= 0
        W[okr] = lr[pr[okr], i - WIN + 1: i + 1]
        good = np.isfinite(W).sum(1) >= MINOBS
        g = np.where(good)[0]
        m63 = meta[meta.origin == o].set_index("a").mom63.reindex(ids).to_numpy()
        cm = np.full(len(ids), np.nan)
        if len(g) > K + 1:
            Wg = W[g]
            mkt = np.nanmean(Wg, axis=0)
            E = Wg - mkt[None, :]
            mu, sd = np.nanmean(E, axis=1, keepdims=True), np.nanstd(E, axis=1, keepdims=True)
            Z = np.nan_to_num((E - mu) / sd, nan=0.0)
            n_ok = np.isfinite(E).astype(float)
            C = (Z @ Z.T) / np.maximum(n_ok @ n_ok.T, 1.0)
            np.fill_diagonal(C, -np.inf)
            peers = np.argsort(-C, axis=1, kind="mergesort")[:, :K]
            pm = m63[g][peers]
            cm[g] = np.nanmean(pm, axis=1)
        for k, a in enumerate(ids):
            rows.append((o, int(a), cm[k], m63[k] - cm[k] if np.isfinite(cm[k]) else np.nan))
    df = pd.DataFrame(rows, columns=["origin", "a", "cpeer_mom", "cpeer_rel"])
    return df.merge(meta, on=["origin", "a"], how="left", validate="one_to_one")


def frame(df: pd.DataFrame) -> pd.DataFrame:
    meta = pd.read_csv(R / "agg-all-signals-a1" / "rows.csv.gz", usecols=["origin", "a"])
    O = pd.read_csv(R / "opt-a1" / "predictions.csv.gz")
    assert np.array_equal(O["a"].to_numpy(), meta["a"].to_numpy())
    x = df.merge(pd.concat([meta, O[["OPT_RIDGE", "OPT_GBT"]]], axis=1), on=["origin", "a"], how="left", validate="one_to_one")
    lab = pd.read_csv(R / "benchmark-verify-20261125" / "labels-v2.csv.gz", usecols=["origin", "a", "v2"])
    x = x.merge(lab, on=["origin", "a"], how="left", validate="one_to_one")
    x["y"] = np.expm1(x.v2) * 100
    g = x.groupby("origin")
    x["base"] = 0.5 * (g.OPT_RIDGE.transform(rk) + g.OPT_GBT.transform(rk))
    return x


def gains(x: pd.DataFrame, col: str, sign: float = 1.0) -> pd.Series:
    from scipy.stats import spearmanr
    g = x.groupby("origin")
    active = g[col].transform("count") >= MIN_NAMES
    ov = g[col].transform(rk).fillna(0.0).where(active, 0.0)
    cand = x.base + sign * WEIGHT * ov
    out = {}
    for o, idx in x.dropna(subset=["y"]).groupby("origin").groups.items():
        yy = x.y.loc[idx]
        out[o] = spearmanr(cand.loc[idx], yy).correlation - spearmanr(x.base.loc[idx], yy).correlation
    return pd.Series(out).sort_index()


def mde80(s: pd.Series) -> float:
    from scipy.stats import norm
    from app.forecast import inference as INF
    lo, hi = INF.block_ci_mean(s.to_numpy(), 0.90, 26, 3000)
    return float((hi - lo) / (2 * 1.645) * (norm.ppf(0.95) + norm.ppf(0.80)))


def feasibility():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "protocol.json").exists():
        raise SystemExit("protocol already frozen")
    df = build()
    df.to_csv(OUT / "features.csv.gz", index=False)
    per = df.dropna(subset=["cpeer_mom"]).groupby("origin")
    names = per.size().reindex(df.origin.unique()).fillna(0)
    rs = per.apply(lambda g: g.cpeer_mom.rank().corr(g.sec_mom63.rank()) if g.sec_mom63.notna().sum() >= 15 else np.nan).dropna()
    ro = per.apply(lambda g: g.cpeer_mom.rank().corr(g.mom63.rank())).dropna()
    rr = per.apply(lambda g: g.cpeer_rel.rank().corr(g.rel_mom63.rank()) if g.rel_mom63.notna().sum() >= 15 else np.nan).dropna()
    x = frame(df)
    rng = np.random.default_rng(SEED)
    x["placebo"] = x.groupby("origin").cpeer_mom.transform(lambda s: pd.Series(rng.permutation(s.to_numpy()), index=s.index))
    pl = gains(x, "placebo")
    r = {"rows": len(df), "row_coverage": float(df.cpeer_mom.notna().mean()), "origins": int(df.origin.nunique()),
         "share_origins_with_>=200_names": float((names >= 200).mean()), "median_names_per_origin": float(names.median()),
         "median_rho_cpeer_sec_mom63": float(rs.median()), "median_rho_cpeer_mom63": float(ro.median()),
         "median_rho_cpeer_rel_vs_rel_mom63": float(rr.median()),
         "placebo_gain_mean": float(pl.mean()), "placebo_mde80": mde80(pl), "seed": SEED, "gates": GATES}
    g = {"F1_row_coverage": r["row_coverage"] >= 0.90, "F2_names_per_origin": r["share_origins_with_>=200_names"] >= 0.80,
         "F3_novelty": abs(r["median_rho_cpeer_sec_mom63"]) <= 0.6 and abs(r["median_rho_cpeer_mom63"]) <= 0.7,
         "F4_power": r["placebo_mde80"] <= 0.010}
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
    p = {"schema": "TR_CPEER_A1_PROTOCOL", "grade": "EXPLORATORY_HISTORICAL (407 exposed origins; ~50 prior registered studies on the same dates)",
         "inputs_sha256": hashlib.sha256((OUT / "features.csv.gz").read_bytes()).hexdigest(),
         "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
         "feasibility": {k: f[k] for k in f if k not in ("gates",)},
         "feature": f"peers = top-{K} market-residual return correlations over the {WIN} sessions ending at the origin among the as-of issued "
                    f"liquid-250 (|log return| > {JUMP} missing, >= {MINOBS} finite days); cpeer_mom = mean A1 mom63 of the peers; cpeer_rel = own mom63 - cpeer_mom",
         "variants": {"CPEER_MOM": f"base + {WEIGHT} x centred rank of cpeer_mom (peer momentum / lead-lag continuation)",
                      "CPEER_REL": f"base + {WEIGHT} x centred rank of cpeer_rel (own momentum relative to data-derived peers)"},
         "comparator": "base = mean of within-origin centred ranks of OPT_RIDGE and OPT_GBT (OPT_A1), identical rows; rows without the feature keep the base rank",
         "overlay_rule": f"only on origins with >= {MIN_NAMES} names with the feature", "target": "v2 label, within-origin Spearman",
         "multiplicity": "Holm over {CPEER_MOM, CPEER_REL}; inference = ADR-FC-02 conservative stack, 26-origin block bootstrap",
         "decision_v11": "PROMISING_UNCONFIRMED only if mean paired IC gain >= +0.010, Holm p < 0.025, positive origins > 0.55, positive years >= 0.6; FUTILE if the "
                         "one-sided 95% upper block bound < +0.010; else NOT_SUPPORTED",
         "controls": {"shuffled_label": "y permuted within origin: gains must centre on 0",
                      "placebo_peers": "cpeer_mom recomputed with 10 random peers per name (same seed): gain must centre on 0",
                      "planted_signal": "feature replaced by a Gaussian-copula signal with rank corr 0.15 to the within-origin label: the overlay must recover a positive gain with lower bound > 0"},
         "descriptive": ["univariate IC of each feature", "top-20 paired change"], "no_tuning": "no other K, window, weight or sign after the result",
         "trial_count": "family of 2 variants; about 50 earlier registered looks at these 407 origins (CONSOLIDATION_20261126.md)"}
    p["sha256"] = canon(p)
    (OUT / "protocol.json").write_text(json.dumps(p, indent=1))
    print("protocol", p["sha256"])


def run():
    from scipy.stats import norm, spearmanr
    from app.forecast import inference as INF
    p = json.loads((OUT / "protocol.json").read_text())
    assert canon({k: v for k, v in p.items() if k != "sha256"}) == p["sha256"], "protocol hash"
    assert hashlib.sha256((OUT / "features.csv.gz").read_bytes()).hexdigest() == p["inputs_sha256"], "inputs hash"
    if (OUT / "results.json").exists():
        raise SystemExit("already run (one run only)")
    x = frame(pd.read_csv(OUT / "features.csv.gz"))
    rng = np.random.default_rng(SEED + 1)

    def st(s):
        a = s.dropna().to_numpy()
        return {"mean": float(a.mean()), "ci95": [float(v) for v in INF.block_ci_mean(a, 0.95, 26, 3000)],
                "p": float(INF.conservative_stack(a, n_boot=1500, block_len=26)["p_max"]), "n": int(len(a))}
    res = {"protocol": p["sha256"], "origins": int(x.origin.nunique())}
    base_ic = pd.Series({o: spearmanr(g.base, g.y).correlation for o, g in x.dropna(subset=["y"]).groupby("origin")})
    res["base_ic"] = st(base_ic)
    ps, G = {}, {}
    for c, col in (("CPEER_MOM", "cpeer_mom"), ("CPEER_REL", "cpeer_rel")):
        gs = gains(x, col)
        G[c] = gs
        s_ = st(gs)
        yrs = gs.groupby(gs.index.str[:4]).mean()
        res[c] = {"gain_ic": s_, "futility_vs_0.010": INF.futility(gs.to_numpy(), 0.010, level=0.95, block_len=26, n_boot=4000),
                  "positive_share": float((gs > 0).mean()), "by_year": yrs.round(4).to_dict(), "years_positive_share": float((yrs > 0).mean())}
        cov = x.dropna(subset=[col, "y"])
        res[c]["univariate_ic"] = st(pd.Series({o: spearmanr(g[col], g.y).correlation for o, g in cov.groupby("origin") if len(g) >= MIN_NAMES}))
        ps[c] = s_["p"]
    order, run_max, holm = sorted(ps, key=ps.get), 0.0, {}
    for k, nm in enumerate(order):
        run_max = max(run_max, min(1.0, (len(order) - k) * ps[nm]))
        holm[nm] = run_max
    for c in ("CPEER_MOM", "CPEER_REL"):
        r_ = res[c]
        r_["holm_p"] = holm[c]
        r_["decision"] = ("PROMISING_UNCONFIRMED" if r_["gain_ic"]["mean"] >= 0.010 and holm[c] < 0.025 and r_["positive_share"] > 0.55 and r_["years_positive_share"] >= 0.6
                          else ("FUTILE" if r_["futility_vs_0.010"]["futile"] else "NOT_SUPPORTED"))
    # controls
    xs = x.copy()
    xs["y"] = xs.groupby("origin").y.transform(lambda s: pd.Series(rng.permutation(s.to_numpy()), index=s.index))
    res["control_shuffled_label"] = {c: st(gains(xs, col)) for c, col in (("CPEER_MOM", "cpeer_mom"), ("CPEER_REL", "cpeer_rel"))}
    xr = x.copy()
    xr["rand_peer"] = xr.groupby("origin").mom63.transform(
        lambda s: pd.Series([np.nanmean(s.to_numpy()[rng.choice(len(s), K, replace=False)]) for _ in range(len(s))], index=s.index))
    res["control_placebo_peers"] = st(gains(xr, "rand_peer"))

    def plant(s):
        u = (s.rank(method="average") - 0.5) / s.count()
        z = norm.ppf(u.clip(1e-6, 1 - 1e-6))
        rho = 2 * np.sin(np.pi * 0.15 / 6)
        return rho * z + np.sqrt(1 - rho ** 2) * rng.standard_normal(len(s))
    xp = x.copy()
    xp["planted"] = xp.groupby("origin").y.transform(plant)
    res["control_planted_ic0.15"] = st(gains(xp, "planted"))
    res["controls_pass"] = {"shuffled_label": all(abs(v["mean"]) < 0.003 for v in res["control_shuffled_label"].values()),
                            "placebo_peers": abs(res["control_placebo_peers"]["mean"]) < 0.003,
                            "planted": res["control_planted_ic0.15"]["ci95"][0] > 0}
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    {"feasibility": feasibility, "protocol": protocol, "run": run}[sys.argv[1]]()
