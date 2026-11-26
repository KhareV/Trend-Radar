#!/usr/bin/env python3
"""Fed rate-change content pilot (docs/forecasting/preregistration-long-v14-fed-content.json). Event content = the ANNOUNCED change in basis points (official table, fed_events_sync.py), never a surprise. Exposure of each stock is
learned from strictly EARLIER events only; the reaction is market-adjusted so the common shock stays separate from the cross-sectional reason. T1: does past exposure predict the direction of the next reaction? T2: does it rank
the next 20 sessions after the entry open of the reacting session? EXPLORATORY_HISTORICAL; local files only. Output: private-data/research/v14/v14-results.json."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR                   # noqa: E402
from app.forecast import newsfeat as NF                  # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from long_run import BASE                                # noqa: E402
from long_v3 import UStudy                               # noqa: E402
from pit_rescore import load_panel                       # noqa: E402

OUT = BASE / "v14"
PREREG = ROOT / "docs/forecasting/preregistration-long-v14-fed-content.json"
EVENTS = BASE / "news" / "fed-rate-events.json"
FIRST_EFFECTIVE = "2015-12-17"
MIN_PRIOR, MIN_SHARE, MIN_STOCKS = 6, 0.80, 40
CAP = 0.35
MARGIN = {"T1": 0.05, "T2": 0.03}
ALPHA = 0.025


def summarise(v: list[float], margin: float) -> dict:
    a = np.array([x for x in v if x is not None and np.isfinite(x)])
    n = len(a)
    if n < 5:
        return {"n_events": int(n)}
    t = stats.ttest_1samp(a, 0.0, alternative="greater").pvalue
    sg = stats.binomtest(int((a > 0).sum()), n, 0.5, alternative="greater").pvalue
    sd = float(a.std(ddof=1))
    return {"n_events": int(n), "mean": float(a.mean()), "sd": sd, "share_positive": float((a > 0).mean()), "p_t": float(t), "p_sign": float(sg), "p_max": float(max(t, sg)), "mde_80pct_one_sided_05": float((1.645 + 0.84) * sd / np.sqrt(n)), "margin": margin}


def verdict(res: dict, test: str) -> str:
    ok, under = True, False
    for ur in res.values():
        s = ur[test]
        if s.get("n_events", 0) < 5:
            return "NOT_EVALUABLE"
        ok &= s["mean"] >= s["margin"] and s["share_positive"] > 0.60 and s["p_max"] < ALPHA
        under |= s["mde_80pct_one_sided_05"] > s["margin"]
    if ok:
        return "EXPOSURE_PERSISTS_UNCONFIRMED" if test == "T1" else "DRIFT_PROMISING_UNCONFIRMED"
    return "UNDERPOWERED" if under else "NOT_SUPPORTED"


def run_variant(p, f, events: list[dict]) -> dict:
    D = len(p.dates)
    C, O = p.close, p.open
    beta = f["X"]["beta63"]
    ev = []
    for e in events:
        r = NF.reacting_session(e["announcement_date"], p.dates)
        if r is None or r < 2 or r + 19 >= D:
            continue
        with np.errstate(all="ignore"):
            ret = C[:, r] / C[:, r - 1] - 1.0
            mkt = p.bench[r] / p.bench[r - 1] - 1.0
            x = ret - beta[:, r - 1] * mkt
            y = np.log(C[:, r + 19] / O[:, r])
        x = np.where(np.isfinite(x) & (np.abs(ret) < CAP), x, np.nan)
        ev.append({"date": e["effective_date"], "react": r, "delta": float(e["change_bp"]), "x": x, "y": np.where(np.isfinite(y), y, np.nan), "mean_x": float(np.nanmean(x))})
    res: dict = {}
    for uni in ("ALL", "PIT250"):
        st = UStudy(p, f, "dev", D, uni, ())
        rows, t1, t2 = [], [], []
        X = np.stack([e["x"] for e in ev])                                 # events x N
        dl = np.array([e["delta"] for e in ev])
        for k in range(MIN_PRIOR, len(ev)):
            prior = slice(0, k)
            valid = np.isfinite(X[prior])
            cnt = valid.sum(0)
            num = np.nansum(dl[prior, None] * np.where(valid, X[prior], 0.0), axis=0)
            den = ((dl[prior, None] ** 2) * valid).sum(0)
            with np.errstate(all="ignore"):
                beta_hat = np.where((cnt >= MIN_PRIOR) & (cnt >= MIN_SHARE * k) & (den > 0), num / den, np.nan)
            e = ev[k]
            um = st.universe_mask(e["react"] - 1) & np.isfinite(beta_hat) & np.isfinite(e["x"])
            if um.sum() < MIN_STOCKS:
                continue
            rho = LR.spearman(np.where(um, beta_hat, np.nan), np.where(um, e["x"] * np.sign(e["delta"]), np.nan))
            m2 = um & np.isfinite(e["y"])
            ic = LR.spearman(np.where(m2, beta_hat * e["delta"], np.nan), np.where(m2, e["y"], np.nan)) if m2.sum() >= MIN_STOCKS else None
            rows.append({"date": e["date"], "delta_bp": e["delta"], "stocks": int(um.sum()), "rho_T1": rho, "ic_T2": ic, "common_move_mean_adjusted_reaction": e["mean_x"]})
            t1.append(rho)
            t2.append(ic)
        res[uni] = {"events": rows, "T1": summarise(t1, MARGIN["T1"]), "T2": summarise(t2, MARGIN["T2"])}
    return {"events_in_series": len(ev), "universes": res, "verdict_T1": verdict(res, "T1"), "verdict_T2": verdict(res, "T2")}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    prereg = json.loads(PREREG.read_text())
    doc = json.loads(EVENTS.read_text())
    ev = [e for e in doc["events"] if e["change_bp"] is not None and e["effective_date"] >= FIRST_EFFECTIVE]
    primary = [e for e in ev if e["announcement_quality"].startswith("SCHEDULED")]
    p = load_panel()
    f = PF.compute(p)
    out = {"schema": "TR_LONG_V14_FED_CONTENT", "prereg": PREREG.name, "prereg_sha256": prereg["sha256_of_body_without_hash"], "grade": "EXPLORATORY_HISTORICAL", "event_table_sha256": doc["raw_sha256"], "event_source": doc["source"],
           "events_total": len(ev), "events_primary": len(primary), "coverage": {"unverified_excluded_from_primary": [e["effective_date"] for e in ev if e not in primary]}, "variants": {}}
    out["variants"]["primary"] = run_variant(p, f, primary)
    out["variants"]["with_unverified_emergency"] = run_variant(p, f, ev)
    out["decision"] = {"T1_exposure_persistence": out["variants"]["primary"]["verdict_T1"], "T2_drift": out["variants"]["primary"]["verdict_T2"]}
    (OUT / "v14-results.json").write_text(json.dumps(out, indent=1, default=float))
    print(json.dumps(out["decision"]))


if __name__ == "__main__":
    main()
