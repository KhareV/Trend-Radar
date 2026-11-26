#!/usr/bin/env python3
"""Announcement study (docs/forecasting/preregistration-long-v8.json + amendments): (1) an event study of seven rule-tagged NSE announcement groups at 1/5/20 sessions, and (2) the SAME frozen learners with the 30 earlier features
(F30) versus F30 + six announcement features (F36), ALL and PIT250, weekly origins from 2012. Local files only; no text leaves the machine."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy.stats import norm

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import longrun as LR                      # noqa: E402
from app.forecast import panelfeat as PF                    # noqa: E402
from app.forecast import panelfeat_sector as PS             # noqa: E402
from app.forecast import delivery as DV                     # noqa: E402
from app.forecast import announce as AN                     # noqa: E402
from app.data.universe import load_universe                  # noqa: E402
from long_run import BASE, load_all, ensemble_scores         # noqa: E402
from long_v3 import UStudy, FAMILIES, START, yearly         # noqa: E402

WINDOWS = (1, 5, 20)
EVENT_START = "2013-01-01"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class S30(UStudy):
    COLS = PF.FEATURES + PS.NEW_FEATURES + DV.NEW_FEATURES
    FILL_NEUTRAL = PS.NEW_FEATURES + DV.NEW_FEATURES


class S36(UStudy):
    COLS = PF.FEATURES + PS.NEW_FEATURES + DV.NEW_FEATURES + AN.NEW_FEATURES
    FILL_NEUTRAL = PS.NEW_FEATURES + DV.NEW_FEATURES + AN.NEW_FEATURES


def clustered_p(x: np.ndarray, key: np.ndarray) -> tuple[float, float, float]:
    """mean, standard error with clusters `key`, two-sided normal p."""
    n = len(x)
    m = float(x.mean())
    _, inv = np.unique(key, return_inverse=True)
    s = np.bincount(inv, weights=x - m)
    se = float(np.sqrt((s ** 2).sum())) / n
    return m, se, float(2 * norm.sf(abs(m / se))) if se > 0 else 1.0


def event_study(p, events) -> dict:
    D = len(p.dates)
    C, B = p.close, p.bench
    mon = np.array([int(d[:4]) * 12 + int(d[5:7]) for d in p.dates])
    out: dict = {"groups": {}, "neg_risk": {}}
    first_ok = next(i for i, d in enumerate(p.dates) if d >= EVENT_START)
    for g in AN.GROUPS:
        ev = [(k, e) for k, e, grp in events if g in grp and e >= first_ok]
        res = {}
        for w in WINDOWS:
            kept, last = [], {}
            for k, e in ev:                                      # sorted by security then session
                if k in last and e - last[k] <= w:
                    continue
                last[k] = e
                kept.append((k, e))
            ks = np.array([a for a, _ in kept], dtype=int)
            es = np.array([b for _, b in kept], dtype=int)
            ok = es + 1 + w < D
            ks, es = ks[ok], es[ok]
            with np.errstate(all="ignore"):
                ar = (C[ks, es + 1 + w] / C[ks, es + 1] - 1.0) - (B[es + 1 + w] / B[es + 1] - 1.0)
            good = np.isfinite(ar)
            ks, es, ar = ks[good], es[good], ar[good]
            if len(ar) < 30:
                res[f"W{w}"] = {"n": int(len(ar)), "mean": None, "se": None, "p": None}
                continue
            m, se, p_date = clustered_p(ar, es)
            _, _, p_mon = clustered_p(ar, mon[es])
            yr = {}
            for a_, e_ in zip(ar, es):
                yr.setdefault(p.dates[e_][:4], []).append(a_)
            res[f"W{w}"] = {"n": int(len(ar)), "mean": m, "se": se, "p": max(p_date, p_mon), "p_date": p_date, "p_month": p_mon, "yearly_mean": {y: float(np.mean(v)) for y, v in sorted(yr.items())}}
        out["groups"][g] = res
    # NEG_LEXICON tail share against all stock-sessions
    w = 20
    ev = [(k, e) for k, e, grp in events if "NEG_LEXICON" in grp and e >= first_ok]
    kept, last = [], {}
    for k, e in ev:
        if k in last and e - last[k] <= w:
            continue
        last[k] = e
        kept.append((k, e))
    ks = np.array([a for a, _ in kept]); es = np.array([b for _, b in kept])
    ok = es + 1 + w < D
    ks, es = ks[ok], es[ok]
    with np.errstate(all="ignore"):
        ar = (C[ks, es + 1 + w] / C[ks, es + 1] - 1.0) - (B[es + 1 + w] / B[es + 1] - 1.0)
        allar = (C[:, first_ok + 1 + w: D] / C[:, first_ok + 1: D - w] - 1.0) - (B[first_ok + 1 + w: D] / B[first_ok + 1: D - w] - 1.0)
    sess = np.arange(first_ok + 1, D - w)
    g_ev, g_all = np.isfinite(ar), np.isfinite(allar)
    thr = -0.10
    ev_hit = (ar[g_ev] < thr).astype(float)
    ev_mon = mon[es[g_ev]]
    all_hit = np.where(g_all, allar < thr, False)
    all_cnt = g_all.sum(axis=0)
    all_sum = all_hit.sum(axis=0)
    all_mon = mon[sess]
    rng = np.random.default_rng(8)
    months = np.unique(np.concatenate([ev_mon, all_mon]))
    idx_ev = {m_: np.where(ev_mon == m_)[0] for m_ in months}
    idx_all = {m_: np.where(all_mon == m_)[0] for m_ in months}
    ev_h_m = np.array([ev_hit[idx_ev[m_]].sum() for m_ in months]); ev_n_m = np.array([len(idx_ev[m_]) for m_ in months])
    al_h_m = np.array([all_sum[idx_all[m_]].sum() for m_ in months]); al_n_m = np.array([all_cnt[idx_all[m_]].sum() for m_ in months])
    ratios = []
    for _ in range(2000):
        pick = rng.integers(0, len(months), len(months))
        r_ev = ev_h_m[pick].sum() / max(ev_n_m[pick].sum(), 1)
        r_al = al_h_m[pick].sum() / max(al_n_m[pick].sum(), 1)
        if r_al > 0:
            ratios.append(r_ev / r_al)
    share_ev = float(ev_hit.mean()) if len(ev_hit) else None
    share_all = float(all_sum.sum() / max(all_cnt.sum(), 1))
    out["neg_risk"] = {"n_events": int(len(ev_hit)), "share_below_minus10pct": share_ev, "base_share": share_all, "ratio": (share_ev / share_all) if share_ev is not None and share_all > 0 else None,
                       "ratio_ci95": [float(np.percentile(ratios, 2.5)), float(np.percentile(ratios, 97.5))] if ratios else None}
    return out


def main(run: Path, single_stamp_delay: int = 0) -> None:
    fr = json.loads(sorted(BASE.glob("long-*"))[-1].joinpath("frozen-choices.json").read_text())
    p, f = load_all(BASE / "history-max")
    run.mkdir(parents=True, exist_ok=True)
    events = AN.load_events(BASE / "nse-announcements", p.tickers, p.dates, single_stamp_delay=single_stamp_delay)
    log("announcement events", len(events), "securities with events", len({k for k, _, _ in events}))
    out = {"schema": "TR_LONG_V8", "prereg": "preregistration-long-v8.json", "events_total": len(events), "classifier_version": AN.CLASSIFIER_VERSION, "single_stamp_delay_sessions": single_stamp_delay}
    out["event_study"] = event_study(p, events)
    (run / "v8-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    log("event study written", {g: {w: (round(v["mean"], 4) if v.get("mean") is not None else None, v.get("p") and round(v["p"], 3)) for w, v in r.items()} for g, r in out["event_study"]["groups"].items()})
    sec = {u.ticker: u.sector for u in load_universe()}
    sectors = [sec.get(t, "Unknown") for t in p.tickers]
    traded, deliv = DV.load_arrays(BASE / "nse-mto", p.dates, p.tickers)
    dvf = DV.compute(p, traded, deliv)
    base30 = {**f["X"], **PS.compute(p, f, sectors), **dvf}
    f30 = {**f, "X": base30}
    f36 = {**f, "X": {**base30, **AN.compute(p, events)}}
    D = len(p.dates)
    v1 = {int(k): v for k, v in np.load(sorted(BASE.glob("v3-*"))[-1] / "v1_composite.npz").items()}
    origins = [i for i in LR.Study(p, f, "dev", D).origins if p.dates[i] >= START and i + 21 < D and i in v1]
    log("origins", len(origins), p.dates[origins[0]], p.dates[origins[-1]])
    specs = {**{fam: {"kind": fam, "setting": fr["chosen"][fam]["setting"]} for fam in FAMILIES}, "V1": {"kind": "V1"}}
    out.update({"origins": len(origins), "first": p.dates[origins[0]], "last": p.dates[origins[-1]], "universes": {}})
    for uni in ("ALL", "PIT250"):
        ics = {}
        for tag, cls, feat in (("F30", S30, f30), ("F36", S36, f36)):
            st = cls(p, feat, "dev", D, uni, ())
            sc = st.scores(specs, 20, origins, v1)
            sc.update(ensemble_scores(sc, fr["ensemble_members"], origins))
            names = sorted({n for n, _ in sc})
            um = {i: st.universe_mask(i) & np.isfinite(v1[i]) for i in origins}
            ic = LR.ic_series(st, sc, names, origins, 20, um)
            for n in names:
                if n != "V1" or tag == "F30":
                    ics[(tag, n)] = ic[n]
            log(uni, tag, {n: round(float(np.mean(ic[n][1])), 4) for n in names})
        res = {"models": {f"{t}:{n}": LR.summarise_ic(*v, 20) for (t, n), v in ics.items()}, "yearly_mean_ic": {f"{t}:{n}": yearly(p, origins, {n: v})[n] for (t, n), v in ics.items()}, "paired_vs_F30": {}, "paired_vs_V1": {}}
        for n in [*FAMILIES, "ENSEMBLE"]:
            k = f"F36:{n}"
            res["paired_vs_F30"][k] = LR.paired(ics[("F36", n)], ics[("F30", n)], 20)
            ya, yb = res["yearly_mean_ic"][k], res["yearly_mean_ic"][f"F30:{n}"]
            res["paired_vs_F30"][k]["share_years_positive"] = float(np.mean([ya[y] > yb[y] for y in ya if y in yb]))
            res["paired_vs_V1"][k] = LR.paired(ics[("F36", n)], ics[("F30", "V1")], 20)
        out["universes"][uni] = res
        (run / "v8-results.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    log("done")


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 0)
