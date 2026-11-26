#!/usr/bin/env python3
"""Extension study, parts B and C (docs/forecasting/preregistration-long-v3.json): zero-shot pretrained scores vs the in-repo models and frozen v1 in the PIT250 universe on a 20-session origin grid, and
rank-average / ridge-stack COMBINATIONS whose weights are chosen on VALIDATION origins (2019-2022) only. Labelled RETROSPECTIVE_PRETRAINED_CHECKPOINT for every pretrained model. Local files only."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.stats import rankdata

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR      # noqa: E402
from long_run import BASE, load_all, v1_cache, model_specs   # noqa: E402
from long_v3 import UStudy, FAMILIES         # noqa: E402

FM = BASE / "fm"
LOCKED, EXPOSED = LR.LOCKED_START, LR.EXPOSED_START


def rk(s: np.ndarray, mask: np.ndarray) -> np.ndarray:
    out = np.full(s.shape, np.nan)
    ok = mask & np.isfinite(s)
    if ok.sum() > 2:
        out[ok] = (rankdata(s[ok]) - 0.5) / ok.sum() - 0.5
    return out


def load_fm(name: str, inputs) -> dict[int, np.ndarray]:
    fn = FM / f"scores_{name}.npz"
    if not fn.exists():
        return {}
    z = np.load(fn)
    out = {}
    for k in z.files:
        i = int(k.split("_")[1])
        v = np.full(len(inputs["tickers"]), np.nan)
        v[inputs[f"idx_{i}"]] = z[k]
        out[i] = v
    return out


def main(run: Path) -> None:
    fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
    p, f = load_all(BASE / "history-max")
    z = np.load(FM / "inputs.npz", allow_pickle=False)
    inputs = {k: z[k] for k in z.files if k.startswith("idx_") or k == "tickers"}
    origins = [int(x) for x in z["origins"]]
    D = len(p.dates)
    origins = [i for i in origins if i + 21 < D]
    st = UStudy(p, f, "combo", D, "PIT250", ())
    v1 = v1_cache(p, f, run, LR.VAL_START) if (run / "v1_composite.npz").exists() else None
    if v1 is None:
        from app.forecast.v1_asof import composite_many
        v1 = composite_many(p, origins, workers=8)
    # in-repo models (frozen settings), trained inside PIT250, walk-forward on the 20-session grid
    specs = {**model_specs(None), **{fam: {"kind": fam, "setting": fr["chosen"][fam]["setting"]} for fam in FAMILIES}}
    sc = st.scores(specs, 20, origins, v1)
    from long_run import ensemble_scores
    sc.update(ensemble_scores(sc, fr["ensemble_members"], origins))
    sig: dict[str, dict[int, np.ndarray]] = {}
    for (n, i), s in sc.items():
        sig.setdefault(n, {})[i] = s
    for name in ("chronos2", "tirex2", "timesfm", "kronos"):
        d = load_fm(name, inputs)
        if d:
            sig[name.upper()] = d
    names_fm = [n for n in ("CHRONOS2", "TIREX2", "TIMESFM", "KRONOS") if n in sig]
    split = lambda i: "validation" if p.dates[i] < LOCKED else ("locked" if p.dates[i] < EXPOSED else "exposed")      # noqa: E731
    lidx = st.date_idx(EXPOSED)
    ok_origin = lambda i: (split(i) != "locked" or i + 21 < lidx)      # noqa: E731
    origins = [i for i in origins if ok_origin(i)]

    def ic_of(score_by_origin: dict[int, np.ndarray], sub: list[int]):
        idxs, vals = [], []
        for i in sub:
            s = score_by_origin.get(i)
            if s is None:
                continue
            m = st.universe_mask(i) & np.isfinite(v1[i]) & np.isfinite(s)
            y = st.label(i, 20)
            ic = LR.spearman(np.where(m, s, np.nan), np.where(m, y, np.nan))
            if ic is not None:
                idxs.append(i)
                vals.append(ic)
        return idxs, vals

    # combinations: rank averages over PIT250 members; ridge stack fitted on validation origins only
    base_names = ["ENSEMBLE", "V1"] + names_fm
    ranks = {n: {i: rk(sig[n][i], st.universe_mask(i) & np.isfinite(v1[i])) for i in origins if i in sig[n]} for n in base_names if n in sig}
    combos = {}
    cand = [("ENSEMBLE", "V1")] + [("ENSEMBLE", n) for n in names_fm] + [tuple(["ENSEMBLE"] + names_fm)] + [tuple(["ENSEMBLE", "V1"] + names_fm)] + [tuple(names_fm)] if names_fm else [("ENSEMBLE", "V1")]
    for c in cand:
        label = "+".join(c)
        combos[label] = {i: np.nanmean(np.stack([ranks[n][i] for n in c]), axis=0) for i in origins if all(i in ranks[n] for n in c)}
    # ridge stack on validation
    val = [i for i in origins if split(i) == "validation" and i + 21 < st.date_idx(LOCKED)]      # labels must end before the locked period (V3-D4: the first run included one origin, 2022-12-05, whose label ended 1 session after it)
    stack_members = [n for n in base_names if n in ranks]
    X, y = [], []
    for i in val:
        if not all(i in ranks[n] for n in stack_members):
            continue
        yy = st.label(i, 20)
        m = np.all([np.isfinite(ranks[n][i]) for n in stack_members], axis=0) & np.isfinite(yy)
        yr = (rankdata(yy[m]) - 0.5) / m.sum() - 0.5
        X.append(np.stack([ranks[n][i][m] for n in stack_members], axis=1))
        y.append(yr)
    w = None
    if X:
        Xa, ya = np.vstack(X), np.concatenate(y)
        w = np.linalg.solve(Xa.T @ Xa / len(Xa) + 1.0 * np.eye(Xa.shape[1]) * 0.01, Xa.T @ ya / len(Xa))
        combos["RIDGE_STACK(" + ",".join(stack_members) + ")"] = {i: np.nansum(np.stack([w[k] * ranks[n][i] for k, n in enumerate(stack_members)]), axis=0) for i in origins if all(i in ranks[n] for n in stack_members)}
    allsig = {**{n: sig[n] for n in ["V1", "MOM12_1", "MOM63", "RANDOM_CONTROL", "RIDGE", "ELASTICNET", "GBT", "NN3", "ENSEMBLE"] + names_fm if n in sig}, **combos}
    out = {"schema": "TR_COMBO_V3", "evidence_grade": "RETROSPECTIVE_PRETRAINED_CHECKPOINT (pretrained models) / RECONSTRUCTED_PRICE_HINDCAST", "universe": "PIT250 (survivors only)", "origins": len(origins), "stack_weights": None if w is None else dict(zip(stack_members, [float(x) for x in w])), "periods": {}}
    for per in ("validation", "locked", "exposed"):
        sub = [i for i in origins if split(i) == per]
        if len(sub) < 3:
            continue
        rows = {}
        ics = {n: ic_of(s, sub) for n, s in allsig.items()}
        for n, (idxs, vals) in ics.items():
            if len(vals) < 3:
                continue
            r = LR.summarise_ic(idxs, vals, 20)
            if n != "V1" and "V1" in ics:
                r["uplift_vs_v1"] = LR.paired(ics[n], ics["V1"], 20)
            rows[n] = r
        out["periods"][per] = {"origins": len(sub), "first": p.dates[sub[0]], "last": p.dates[sub[-1]], "signals": rows}
        print(per, len(sub), {k: round(v["mean_ic"], 4) for k, v in rows.items()})
    (run / "combo-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
