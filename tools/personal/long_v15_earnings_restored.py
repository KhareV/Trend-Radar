#!/usr/bin/env python3
"""Restored-coverage evaluation of the UNCHANGED earnings candidate F38E (docs/forecasting/preregistration-long-v15-earnings-restored.json): the registered v11 machinery (long_v11_earnings.py) on the extended records (integrated
filings from the March 2025 quarter), test A = the v11 decision rule on the full matched sample, test B = the restored window alone (origins from 2025-04-01): paired IC difference with block interval, conservative p, effective
independent origins, minimum detectable difference, matched share by origin quarter, and the executable top-20 difference. EXPLORATORY_HISTORICAL; local files only. Output: <run>/v15-results.json.
TR_V15_SMOKE_RANGE='YYYY-MM-DD:YYYY-MM-DD' limits the origins for a MECHANICS check only (never a result)."""
from __future__ import annotations

import gzip
import json
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import long_v11_earnings as L11                              # noqa: E402
from app.data.universe import load_universe                  # noqa: E402
from app.forecast import delivery as DV                      # noqa: E402
from app.forecast import earnings as EA                      # noqa: E402
from app.forecast import inference as INF                    # noqa: E402
from app.forecast import longrun as LR                       # noqa: E402
from app.forecast import panelfeat as PF                     # noqa: E402
from app.forecast import panelfeat_sector as PS              # noqa: E402
from long_run import BASE, ensemble_scores, load_all         # noqa: E402
from long_v3 import FAMILIES, START                          # noqa: E402

WINDOW_START = "2025-04-01"
MARGIN = L11.MARGIN
MIN_SHARE = 0.5
log = L11.log


def window_stats(p, idx: list[int], d: np.ndarray) -> dict:
    sel = [k for k, i in enumerate(idx) if p.dates[i] >= WINDOW_START]
    if len(sel) < 10:
        return {"n": len(sel), "state": "TOO_FEW_ORIGINS"}
    w = d[sel]
    sd, neff = float(w.std(ddof=1)), INF.effective_n(w)
    lo, hi = INF.block_ci_mean(w, 0.95, 26, 3000)
    mde = float((1.645 + 0.84) * sd / np.sqrt(max(neff, 1.0)))
    fut = INF.futility(w, MARGIN, 0.95, 26, 3000)
    st = INF.conservative_stack(w, n_boot=1500, block_len=26)
    out = {"n": len(w), "first": p.dates[idx[sel[0]]], "last": p.dates[idx[sel[-1]]], "mean_diff": float(w.mean()), "ci95_block": [float(lo), float(hi)], "sd": sd, "effective_n": neff, "mde_80pct_one_sided_05": mde,
           "stack": st, "futility": fut, "share_positive": float((w > 0).mean())}
    out["state"] = "UNDERPOWERED" if mde > MARGIN else ("FUTILE" if fut["futile"] else ("SUPPORTED_IN_WINDOW_UNCONFIRMED" if lo > 0 and w.mean() >= MARGIN else "NOT_SUPPORTED"))
    return out


def main(run: Path) -> None:
    prereg = json.loads((ROOT / "docs/forecasting/preregistration-long-v15-earnings-restored.json").read_text())
    fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
    p, f = load_all(BASE / "history-max")
    run.mkdir(parents=True, exist_ok=True)
    records = json.loads(gzip.decompress((L11.EARN_DIR / "records.json.gz").read_bytes()))
    log("records", len(records), "usable", sum(1 for r in records if EA.usable(r)), "integrated", sum(1 for r in records if str(r["seq"]).startswith("I")))
    sec = {u.ticker: u.sector for u in load_universe()}
    traded, deliv = DV.load_arrays(BASE / "nse-mto", p.dates, p.tickers)
    f30 = {**f, "X": {**f["X"], **PS.compute(p, f, [sec.get(t, "Unknown") for t in p.tickers]), **DV.compute(p, traded, deliv)}}
    D = len(p.dates)
    v1 = {int(k): v for k, v in np.load(sorted(BASE.glob("v3-*"))[-1] / "v1_composite.npz").items()}
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D and i in v1]
    smoke = os.environ.get("TR_V15_SMOKE_RANGE")
    if smoke:
        lo, hi = smoke.split(":")
        origins = [i for i in origins if lo <= p.dates[i] <= hi]
    specs = {**{fam: {"kind": fam, "setting": fr["chosen"][fam]["setting"]} for fam in FAMILIES}, "V1": {"kind": "V1"}}
    study = {u: L11.S30(p, f30, "dev", D, u, ()) for u in ("ALL", "PIT250")}
    scores30 = {}
    for u, st in study.items():
        sc = st.scores(specs, 20, origins, v1)
        sc.update(ensemble_scores(sc, fr["ensemble_members"], origins))
        scores30[u] = sc
        log("F30 scored", u)
    captured: list = []
    orig_ps, orig_ex = L11.paired_stats, L11.executable
    L11.paired_stats = lambda pp, idx, d: (captured.append(("diff", list(idx), np.array(d))), orig_ps(pp, idx, d))[1]
    exec_args: list = []
    L11.executable = lambda *a: (exec_args.append(a), orig_ex(*a))[1]
    primary = L11.run_variant("primary", p, f30, v1, origins, fr, specs, records, 0, scores30, study)
    L11.paired_stats, L11.executable = orig_ps, orig_ex
    out = {"schema": "TR_LONG_V15_EARNINGS_RESTORED", "prereg": "preregistration-long-v15-earnings-restored.json", "prereg_sha256": prereg["sha256_of_body_without_hash"], "grade": "EXPLORATORY_HISTORICAL" if not smoke else "MECHANICS_SMOKE_NOT_A_RESULT",
           "records": len(records), "integrated_records": sum(1 for r in records if str(r["seq"]).startswith("I")), "A_pooled": primary, "B_restored_window": {}}
    e, cov = EA.compute(records, p.tickers, p.dates)
    for (kind, idx, d), uni in zip([c for c in captured if c[0] == "diff"], ("ALL", "PIT250")):
        w = window_stats(p, idx, d)
        og = [i for i in origins if p.dates[i] >= WINDOW_START]
        shares, by_q = [], {}
        for i in og:
            um = study[uni].universe_mask(i) & np.isfinite(v1[i])
            if um.sum():
                s = float((cov[:, i] & um).sum() / um.sum())
                shares.append(s)
                by_q.setdefault(p.dates[i][:4] + "Q" + str((int(p.dates[i][5:7]) - 1) // 3 + 1), []).append(s)
        w["matched_share_mean"] = float(np.mean(shares)) if shares else None
        w["matched_share_by_origin_quarter"] = {q: float(np.mean(v)) for q, v in sorted(by_q.items())}
        if w.get("state") != "TOO_FEW_ORIGINS" and (w["matched_share_mean"] or 0) < MIN_SHARE:
            w["state"] = "COVERAGE_INSUFFICIENT"
        out["B_restored_window"][uni] = w
    for a, uni in zip(exec_args, ("ALL", "PIT250")):
        p_, sc38, sc30, v1_, matched, og = a
        ogw = [i for i in og if p.dates[i] >= WINDOW_START]
        if len(ogw) >= 20:
            out["B_restored_window"][uni]["executable"] = L11.executable(p_, sc38, sc30, v1_, matched, ogw)
    out["verdict_A"] = primary["decision"]["verdict"]
    out["verdict_B"] = {u: v.get("state") for u, v in out["B_restored_window"].items()}
    (run / "v15-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    log("done", out["verdict_A"], out["verdict_B"])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
