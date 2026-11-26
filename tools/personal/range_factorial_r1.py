#!/usr/bin/env python3
"""RANGE_FACTORIAL_R1: fixed vs time-varying volatility scale x pooled vs stock-specific residuals for the 20-session return range, on
TR_LIQ250_BENCHMARK_V2 (owner instruction 2026-11-25). The protocol (<research>/range-factorial-r1/protocol.json) was frozen and hashed before this
file computed anything; the script refuses to run if the hash does not verify. EXPLORATORY_HISTORICAL on previously exposed data; a separate research
version: DIST_RISK_v1, the Friday issuance and the confirmation contract are not read or changed.

Cells (protocol): F_P fixed/pooled, F_S fixed/own (the reference own-history forecast), T_P EWMA scale/pooled standardised residuals, T_S EWMA scale/own
standardised residuals. Pools are weighted by equal dates; own banks use the stock's matured grid rows within the trailing 756 sessions (>= 60, else
abstain). Every residual is the outcome of a grid row divided by the scale known at that row's origin, and enters only once matured (j + 22 <= i)."""
from __future__ import annotations

import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
OUT = RES / "range-factorial-r1"
QS = np.array([0.05, 0.25, 0.5, 0.75, 0.95])
H, SPAN, MIN_OWN, MARGIN_REL = 20, 756, 60, 0.005
CELLS = ("F_P", "F_S", "T_P", "T_S")


def wquant(v: np.ndarray, w: np.ndarray, qs=QS) -> np.ndarray:
    o = np.argsort(v, kind="mergesort")
    c = np.cumsum(w[o])
    c /= c[-1]
    return v[o][np.minimum(np.searchsorted(c, qs, side="left"), len(v) - 1)]


def pin(y, Q):
    d = y[:, None] - Q
    return np.maximum(QS * d, (QS - 1.0) * d).mean(1)


def main() -> int:
    import liquid250_benchmark_20261125 as L
    from app.forecast import inference as INF
    from app.forecast import riskfeat as RF
    prot = json.loads((OUT / "protocol.json").read_text())
    body = {k: v for k, v in prot.items() if k not in ("sha256_of_body", "registered_utc")}
    if hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != prot["sha256_of_body"]:
        raise SystemExit("protocol hash does not verify")
    c = L.ctx()
    bp, row_of = c["bp"], c["row_of"]
    panel = list(bp.dates)
    ixp = {d: i for i, d in enumerate(panel)}
    with np.errstate(all="ignore"):
        lr = np.full(bp.close.shape, np.nan)
        lr[:, 1:] = np.log(bp.close[:, 1:] / bp.close[:, :-1])
    S = np.sqrt(H * RF.ewma(lr))                                       # scale known at each session (returns up to and including it)
    lab = pd.read_csv(RES / "benchmark-verify-20261125" / "labels-v2.csv.gz")
    lab = lab[np.isfinite(lab.v2)]
    lab["i"] = lab.origin.map(ixp)
    lab["k"] = row_of[lab.a.to_numpy()]
    lab["s"] = S[lab.k.to_numpy(), lab.i.to_numpy()]
    lab["sens_drop"] = (lab.cls == "UNRESOLVED") | lab.status.astype(str).str.contains("PROVIDER_RECORD")
    by_o = {i: g for i, g in lab.groupby("i")}
    grid = sorted(by_o)
    exposed = sorted(ixp[o] for o in L.exposed())
    own = defaultdict(list)                                            # a -> [(i, y, u)]
    for r in lab.itertuples():
        own[int(r.a)].append((int(r.i), float(r.v2), float(r.v2 / r.s) if np.isfinite(r.s) and r.s > 0 else np.nan))
    for a in own:
        own[a].sort()
    rows, per = [], []
    for i in exposed:
        mat = [j for j in grid if j + 22 <= i]
        yv = np.concatenate([by_o[j].v2.to_numpy() for j in mat])
        wv = np.concatenate([np.full(len(by_o[j]), 1.0 / len(by_o[j])) for j in mat])
        uv = np.concatenate([(by_o[j].v2 / by_o[j].s).to_numpy() for j in mat])
        ok = np.isfinite(uv)
        qFP, qTP = wquant(yv, wv), wquant(uv[ok], wv[ok])
        g = by_o[i]
        for r in g.itertuples():
            hist = [(j, y, u) for j, y, u in own[int(r.a)] if j + 22 <= i and j >= i - 22 - SPAN]
            hy = np.array([h[1] for h in hist])
            hu = np.array([h[2] for h in hist])
            hu = hu[np.isfinite(hu)]
            Q = {"F_P": qFP, "F_S": np.quantile(hy, QS) if len(hy) >= MIN_OWN else None,
                 "T_P": r.s * qTP if np.isfinite(r.s) and r.s > 0 else None,
                 "T_S": r.s * np.quantile(hu, QS) if (np.isfinite(r.s) and r.s > 0 and len(hu) >= MIN_OWN) else None}
            rows.append((i, panel[i][:4], float(r.v2), bool(r.sens_drop), Q))
    log_rows = len(rows)
    rows_by = defaultdict(list)
    for r in rows:
        rows_by[r[0]].append(r)
    # per-origin metrics on identical rows, and full population with fallback
    def agg(sel_fn, fallback=False):
        out = {cell: defaultdict(list) for cell in CELLS}
        abst = defaultdict(int)
        for i in exposed:
            R = [r for r in rows_by[i] if sel_fn(r)]
            if not R:
                continue
            for cell in CELLS:
                ys, Qs = [], []
                for r in R:
                    q = r[4][cell]
                    if q is None:
                        if not fallback:
                            continue
                        abst[cell] += 1
                        q = r[4]["T_P"] if (cell == "T_S" and r[4]["T_P"] is not None) else r[4]["F_P"]
                    ys.append(r[2])
                    Qs.append(q)
                y, Q = np.array(ys), np.array(Qs)
                o = out[cell]
                o["i"].append(i)
                o["year"].append(R[0][1])
                o["pin"].append(float(pin(y, Q).mean()))
                o["n"].append(len(y))
                o["in90"].append(int(((y >= Q[:, 0]) & (y <= Q[:, 4])).sum()))
                o["in50"].append(int(((y >= Q[:, 1]) & (y <= Q[:, 3])).sum()))
                o["w90"].append(float((Q[:, 4] - Q[:, 0]).mean()))
        return out, dict(abst)
    ident = lambda r: all(r[4][cell] is not None for cell in CELLS)            # noqa: E731
    res = {"research_version": "RANGE_FACTORIAL_R1", "protocol_sha256": prot["sha256_of_body"], "grade": prot["grade"], "rows_scored_exposed": log_rows}

    def summarise(out):
        s = {}
        for cell, o in out.items():
            n, in90, in50 = np.array(o["n"]), np.array(o["in90"]), np.array(o["in50"])
            yrs = sorted(set(o["year"]))
            cy = {y: float(in90[np.array(o["year"]) == y].sum() / n[np.array(o["year"]) == y].sum()) for y in yrs}
            s[cell] = {"origins": len(n), "rows": int(n.sum()), "mean_pinball": float(np.mean(o["pin"])), "cov90": float(in90.sum() / n.sum()), "cov50": float(in50.sum() / n.sum()),
                       "mean_width90": float(np.mean(o["w90"])), "cov90_by_year": cy,
                       "calibrated": bool(0.87 <= in90.sum() / n.sum() <= 0.93 and 0.46 <= in50.sum() / n.sum() <= 0.54 and np.mean([abs(v - 0.90) <= 0.05 for v in cy.values()]) >= 0.8)}
        return s

    def contrasts(out, base):
        assert all(out[cell]["i"] == out["F_P"]["i"] for cell in CELLS)
        Lc = {cell: np.array(out[cell]["pin"]) for cell in CELLS}
        m = MARGIN_REL * base
        series = {"SCALE": 0.5 * ((Lc["F_P"] - Lc["T_P"]) + (Lc["F_S"] - Lc["T_S"])), "STOCK": 0.5 * ((Lc["F_P"] - Lc["F_S"]) + (Lc["T_P"] - Lc["T_S"])),
                  "INTERACTION": (Lc["F_P"] - Lc["T_P"]) - (Lc["F_S"] - Lc["T_S"]),
                  "T_P_vs_F_P": Lc["F_P"] - Lc["T_P"], "F_S_vs_F_P": Lc["F_P"] - Lc["F_S"], "T_S_vs_F_P": Lc["F_P"] - Lc["T_S"],
                  "T_P_vs_F_S_reference": Lc["F_S"] - Lc["T_P"], "T_S_vs_F_S_reference": Lc["F_S"] - Lc["T_S"],
                  }
        best_single = "T_P" if Lc["T_P"].mean() <= Lc["F_S"].mean() else "F_S"
        series["T_S_vs_best_single_change"] = Lc[best_single] - Lc["T_S"]
        out2 = {}
        for k, d in series.items():
            lo, hi = INF.block_ci_mean(d, 0.95, 26, 3000)
            p = INF.conservative_stack(d - m, n_boot=1500, block_len=26)["p_max"] if k != "INTERACTION" else INF.conservative_stack(d, n_boot=1500, block_len=26)["p_max"]
            out2[k] = {"mean": float(d.mean()), "relative_to_F_P": float(d.mean() / base), "ci95": [float(lo), float(hi)], "ci95_relative": [float(lo / base), float(hi / base)],
                       "p_one_sided_vs_margin" if k != "INTERACTION" else "p_one_sided_vs_zero": float(p), "effective_n": float(INF.effective_n(d)), "share_dates_positive": float((d > 0).mean())}
        out2["best_single_change"] = best_single
        ps = sorted([("SCALE", out2["SCALE"]["p_one_sided_vs_margin"]), ("STOCK", out2["STOCK"]["p_one_sided_vs_margin"])], key=lambda x: x[1])
        holm, run = {}, 0.0
        for r_, (k, p) in enumerate(ps):
            run = max(run, min(1.0, (2 - r_) * p))
            holm[k] = run
        out2["holm"] = holm
        return out2

    out_id, _ = agg(ident)
    s_id = summarise(out_id)
    res["identical_rows"] = {"summary": s_id, "contrasts": contrasts(out_id, s_id["F_P"]["mean_pinball"])}
    out_sens, _ = agg(lambda r: ident(r) and not r[3])
    s_sens = summarise(out_sens)
    res["label_sensitivity"] = {"summary": s_sens, "contrasts": contrasts(out_sens, s_sens["F_P"]["mean_pinball"])}
    out_full, abst = agg(lambda r: True, fallback=True)
    res["full_population_with_fallback"] = {"summary": summarise(out_full), "abstained_rows": abst, "rows": int(sum(out_full["F_P"]["n"])),
                                            "identical_row_share": float(sum(out_id["F_P"]["n"]) / sum(out_full["F_P"]["n"]))}
    (OUT / "results.json").write_text(json.dumps(res, indent=1))
    for k in ("identical_rows", "label_sensitivity"):
        print(k, {c_: (round(v["mean_pinball"], 6), round(v["cov90"], 4), round(v["cov50"], 4), round(v["mean_width90"], 4), v["calibrated"], v["rows"]) for c_, v in res[k]["summary"].items()})
        print("  ", {c_: (round(v["relative_to_F_P"] * 100, 3) if isinstance(v, dict) else v) for c_, v in res[k]["contrasts"].items() if c_ not in ("holm",)}, res[k]["contrasts"]["holm"])
    print("full", {c_: (round(v["mean_pinball"], 6), round(v["cov90"], 4), v["rows"]) for c_, v in res["full_population_with_fallback"]["summary"].items()}, res["full_population_with_fallback"]["abstained_rows"], res["full_population_with_fallback"]["identical_row_share"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
