"""I03 statistical review: generated histories through the frozen DIST_RISK_v1 decision code (protocol.json in this folder, hashed before any run).
Disposable: writes only to this scratch folder. Usage: python i03_sim.py <backend dir>"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else ".")
from app.forecast import distmetrics as DM            # noqa: E402
from app.forecast import inference as INF             # noqa: E402
from app.forecast.distshadow import MODELS, pinball_matrix   # noqa: E402

N_ORIG, K, H = 26, 200, 20
ZQ = np.array([-1.6448536, -0.6744898, 0.0, 0.6744898, 1.6448536])
EFFECTS = (-0.02, -0.01, 0.0, 0.01, 0.02, 0.03, 0.05)
DGPS = ("IID", "OVERLAP", "CLUSTER")


NOISE = {"LOW": (0.25, 0.0), "REHEARSAL": (0.25, 0.20)}
_ORIG = DM._upper_deterioration


def generate(dgp: str, seed: int, noise: str = "LOW"):
    """per-origin pinball losses of two equal-skill forecasters on one generated market history."""
    rng = np.random.default_rng(seed)
    spacing = 20 if dgp == "IID" else 5
    S = spacing * (N_ORIG - 1) + H + 300
    if dgp == "CLUSTER":
        om, a, b = 1e-4 * (1 - 0.08 - 0.90), 0.08, 0.90
        v = np.empty(S)
        v[0] = 1e-4
        z = rng.standard_normal(S)
        for s in range(1, S):
            v[s] = om + a * v[s - 1] * z[s - 1] ** 2 + b * v[s - 1]
        msd = np.sqrt(v)
        zm = z
    else:
        msd = np.full(S, 0.01)
        zm = rng.standard_normal(S)
    mret = msd * zm
    beta = rng.uniform(0.6, 1.4, K)
    isd = np.exp(rng.normal(np.log(0.018), 0.35, K))
    eps = rng.standard_t(5, (K, S)) / math.sqrt(5 / 3)
    scale = (msd / 0.01)[None, :]
    r = beta[:, None] * mret[None, :] + isd[:, None] * scale * eps
    cum = np.concatenate([np.zeros((K, 1)), np.cumsum(r, axis=1)], axis=1)
    LA, LB, hA, hB = [], [], [], []
    ns, cs = NOISE[noise]
    ca = cb = 0.0
    for t in range(N_ORIG):
        ca = 0.8 * ca + math.sqrt(1 - 0.64) * rng.normal(0, cs) if cs else 0.0
        cb = 0.8 * cb + math.sqrt(1 - 0.64) * rng.normal(0, cs) if cs else 0.0
        o = 300 + t * spacing
        y = cum[:, o + H] - cum[:, o]
        cond = np.sqrt(H * (beta ** 2 * msd[o] ** 2 + isd ** 2 * (msd[o] / 0.01) ** 2))
        sa = cond * np.exp(ca + rng.normal(0, ns, K))
        sb = cond * np.exp(cb + rng.normal(0, ns, K))
        qa, qb = sa[:, None] * ZQ[None, :], sb[:, None] * ZQ[None, :]
        LA.append(float(pinball_matrix(y, qa).mean()))
        LB.append(float(pinball_matrix(y, qb).mean()))
    return np.array(LA), np.array(LB)


def rows_for(LA, LB, r):
    d = r * LB + (LB - LA)
    start = dt.date(2027, 1, 1)
    rows = []
    for t in range(N_ORIG):
        loss = {"D_RISK": float(LB[t] - d[t]), "B_HIST": float(LB[t]), "D_EWMA": float(LB[t]), "B_POOL": float(LB[t])}
        hits = {"D_RISK": (int(0.5 * K), int(0.9 * K)), "B_HIST": (int(0.5 * K), int(0.88 * K)), "D_EWMA": (int(0.5 * K), int(0.9 * K)), "B_POOL": (int(0.5 * K), int(0.9 * K))}
        arm = {"n": K, "models": {m: {"loss": loss[m], "hit50": hits[m][0], "hit90": hits[m][1]} for m in MODELS}}
        rows.append({"origin": (start + dt.timedelta(days=7 * t)).isoformat(), "eligible": K, "forecasted": {m: K for m in MODELS}, "common": K, "unresolved": {}, "unclean": [], "all": arm, "clean": arm})
    return rows


def one(args):
    dgp, r, seed, full, noise = args
    LA, LB = generate(dgp, seed, noise)
    DM._upper_deterioration = _ORIG if full else (lambda d, base, alpha: None)   # reported bounds only; never part of a decision (protocol)
    out = DM.decide(rows_for(LA, LB, r))
    st = out["inference"]
    return {"noise": noise, "dgp": dgp, "r": r, "seed": seed, "verdict": out["verdict"], "superiority": out["superiority"], "reliable": st.get("reliable"), "size": st.get("empirical_size"),
            "p_ni": st.get("p_noninferiority"), "p_sup": st.get("p_superiority"), "mde": st.get("relative_mde_80_one_sided_05"), "rel_r": st.get("relative_r"),
            "noninferior": st.get("noninferior"), "sup_bound": st.get("superior_bound_met"), "bounds": st.get("bounds") if full else None}


def wilson(k, n, z=1.959964):
    if n == 0:
        return [None, None]
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [max(0.0, c - h), min(1.0, c + h)]


def main():
    prot = json.loads((HERE / "protocol.json").read_text())
    body = {k: v for k, v in prot.items() if k not in ("sha256", "written_utc")}
    assert hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == prot["sha256"], "protocol hash"
    amd = json.loads((HERE / "protocol-amendment-1.json").read_text())
    assert amd["amends"] == prot["sha256"]
    jobs = []
    for nz, noise in enumerate(NOISE):
        for g, dgp in enumerate(DGPS):
            for e, r in enumerate(EFFECTS):
                n = 2000 if r in (-0.01, 0.01) else 1000
                jobs += [(dgp, r, 10_000_000 * nz + 1_000_000 * (g + 1) + 10_000 * e + k, False, noise) for k in range(n)]
    t0 = time.time()
    with Pool(9) as pool:
        res = pool.map(one, jobs, chunksize=20)
    print("bulk done", round(time.time() - t0), "s", flush=True)
    # unpatched equivalence subset at the boundaries
    sub = [(dgp, r, 10_000_000 * nz + 1_000_000 * (g + 1) + 10_000 * EFFECTS.index(r) + k, True, noise) for nz, noise in enumerate(NOISE) for g, dgp in enumerate(DGPS) for r in (-0.01, 0.01) for k in range(20)]
    with Pool(9) as pool:
        full = pool.map(one, sub, chunksize=2)
    bulk = {(x["noise"], x["dgp"], x["r"], x["seed"]): x for x in res}
    mism = [x["seed"] for x in full if (bulk[(x["noise"], x["dgp"], x["r"], x["seed"])]["verdict"], bulk[(x["noise"], x["dgp"], x["r"], x["seed"])]["superiority"]) != (x["verdict"], x["superiority"])]
    summ = {}
    for noise in NOISE:
      for dgp in DGPS:
        for r in EFFECTS:
            xs = [x for x in res if x["noise"] == noise and x["dgp"] == dgp and x["r"] == r]
            n = len(xs)
            def rate(pred):
                k = sum(1 for x in xs if pred(x))
                return {"k": k, "n": n, "rate": k / n, "wilson95": wilson(k, n)}
            mde = np.array([x["mde"] for x in xs if x["mde"] is not None])
            summ[f"{noise}|{dgp}|{r:+.2f}"] = {
                "size_gate_passed": rate(lambda x: x["reliable"]),
                "noninferiority_claimed": rate(lambda x: x["noninferior"]),
                "noninferiority_p_below_0025_ignoring_gate": rate(lambda x: x["p_ni"] is not None and x["p_ni"] < 0.025),
                "verdict_CALIBRATED": rate(lambda x: x["verdict"] == "CALIBRATED"),
                "superiority_SUPERIOR": rate(lambda x: x["superiority"] == "SUPERIOR"),
                "superiority_UNDERPOWERED": rate(lambda x: x["superiority"] == "UNDERPOWERED"),
                "superiority_NOT_SUPPORTED": rate(lambda x: x["superiority"] == "NOT_SUPPORTED"),
                "superiority_p_below_0025_ignoring_gates": rate(lambda x: x["p_sup"] is not None and x["p_sup"] < 0.025),
                "mde_median": float(np.median(mde)) if len(mde) else None, "mde_share_le_1pct": float((mde <= 0.01).mean()) if len(mde) else None,
                "size_by_block_mean": {L: float(np.mean([x["size"][str(L)] for x in xs if x["size"]])) for L in (13, 26, 52)},
                "size_by_block_max": {L: float(np.max([x["size"][str(L)] for x in xs if x["size"]])) for L in (13, 26, 52)},
                "realised_relative_r_mean": float(np.mean([x["rel_r"] for x in xs if x["rel_r"] is not None]))}
    # block-length demonstration on one generated series per DGP
    demo = {}
    for g, dgp in enumerate(DGPS):
        LA, LB = generate(dgp, 77 + g, "REHEARSAL")
        d = LB - LA
        rng = np.random.default_rng(0)
        demo[dgp] = {L: float(np.var([INF.circular_null(d, L, rng).mean() for _ in range(2000)])) for L in (6, 8, 13, 26, 52)}
    out = {"protocol_sha256": prot["sha256"], "amendment_1_sha256": amd["sha256"], "replicates": len(res), "unpatched_subset": len(full), "unpatched_verdict_mismatches": mism,
           "unpatched_bounds_example": full[0]["bounds"], "summary": summ, "null_mean_variance_by_block_n26": demo}
    (HERE / "results.json").write_text(json.dumps(out, indent=1))
    print("done", len(res), "mismatches", len(mism))


if __name__ == "__main__":
    main()
