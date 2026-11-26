#!/usr/bin/env python3
"""Historical comparison dataset, baseline reconciliation and (only if it reconciles) the first two-by-two challenger (owner instruction 2026-11-25).

EXPOSED DEVELOPMENT DATA ONLY: the 407 weekly origins 2019-01-07..2026-10-19 of the replay-v18b generation (already scored and published). Nothing of
the live confirmation stream is read. Output: <research>/baseline-recon-20261125/ (the replay directory is read, never written).

  dataset     inputs + digests; per origin and universe: legacy rows, the STRICT point-in-time roster (pitroster on the exchange bhavcopy archive,
              including later-delisted names), observability (endpoints, full path), saved-forecast support; counts reconciled per origin
  baseline    ZERO / matured HIST_MEAN / matured HIST_MEDIAN / saved R_BASE / saved R_EARN on (a) the published rows (reproduction), (b) common legacy
              rows, (c) strict rows; attribution roster -> missingness -> weighting; paired differences with overlapping-return uncertainty
  refit       the saved R_BASE re-derived from code (must be identical: reconciliation), then the same model with delivery OMITTED (strict timing)
              and with delivery lagged one session (an ASSUMPTION, reported separately)
  protocol    writes and hashes the challenger protocol (before any challenger score exists)
  challenger  2 objectives x 2 weightings vs the matured historical median on identical strict rows; refuses unless the baseline reconciled and the
              protocol hash verifies

Definitions (also in the receipt): information cutoff = the origin session's close (15:30 IST; the frozen F30 input family used day-t delivery,
whose historical receipt time is UNKNOWN); entry = open of t+1; exit = close of t+20 (exec log return, simple return = exp - 1); price basis =
provider-adjusted closes with the exchange-verified price-basis sidecar (the v18b basis); incomplete paths: the legacy rows need only both endpoints,
the strict rows also need every close t+1..t+20; terminal proceeds of a name without an exit close are UNKNOWN (unobservable, counted, never imputed)."""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
SRC = RES / "replay-v18b"
OUT = RES / "baseline-recon-20261125"
H = 20
MARGIN_PP = 0.10
BLOCK = 26
UNIVERSES = {"ALL": {"saved": "ALL", "study": "ALL", "liquid_top": 700}, "TOP250": {"saved": "TOP250", "study": "PIT250", "liquid_top": 250}}
MIN_OBSERVED = 120
ARMS = {"A1_SQLOG_ROWS": ("SQUARED_LOG", "ROWS"), "A2_SQLOG_DATES": ("SQUARED_LOG", "DATES"), "A3_ABSSIMPLE_ROWS": ("ABS_SIMPLE", "ROWS"), "A4_ABSSIMPLE_DATES": ("ABS_SIMPLE", "DATES")}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def sha_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def canon_sha(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def saved_generation(universe: str) -> list[dict]:
    return [json.loads(l)["body"] for l in (SRC / universe / "generation.ndjson").read_text().splitlines() if l.strip()]


# ---- inputs ----------------------------------------------------------------------------------------------------------------------------------------
_INPUTS = None


def inputs():
    global _INPUTS
    if _INPUTS is None:
        import replay_earnings as RE
        log("building the replay inputs (store, features, filings, delivery)")
        _INPUTS = RE.build_inputs()
    return _INPUTS


def bhav_value(p) -> tuple[np.ndarray, list[str], dict]:
    """traded value (identities x panel sessions) from every bhavcopy file, identities as bhavpanel defines them (gap split, ISIN and NSE symbol-change
    joins); `last_symbol` per identity for the mapping to the store's tickers."""
    from app.forecast import bhavpanel as BP
    zdir = RES / "nse-bhavcopy"
    pos = {d: i for i, d in enumerate(p.dates)}
    frames, skipped = [], 0
    for fn in sorted(zdir.glob("2*.zip")):
        i = pos.get(fn.stem)
        if i is None:
            skipped += 1
            continue
        try:
            df = BP.parse_zip(fn.read_bytes())
        except Exception:       # noqa: BLE001
            skipped += 1
            continue
        if len(df) >= 50:
            df = df[["symbol", "value", "isin"]].copy()
            df["s"] = np.int32(i)
            frames.append(df)
    sc = BP.load_symbol_changes(RES / "nse-master" / "symbolchange.csv", p.dates[0])
    renames = []
    for r in sc.itertuples():
        i = pos.get(r.date) if r.date in pos else next((k for k, d in enumerate(p.dates) if d >= r.date), None)
        if i is not None:
            renames.append((str(r.old), str(r.new), i))
    rows, joins = BP.identities(pd.concat(frames, ignore_index=True), renames)
    ids = np.sort(rows["ident"].unique())
    ix = {int(v): k for k, v in enumerate(ids)}
    a = rows["ident"].map(ix).to_numpy()
    V = np.full((len(ids), len(p.dates)), np.nan)
    V[a, rows["s"].to_numpy()] = rows["value"].to_numpy()
    last_sym = rows.sort_values(["ident", "s"]).groupby("ident")["symbol"].last()
    names = [str(last_sym.loc[int(v)]) for v in ids]
    return V, names, {"bhav_files_used": len(frames), "bhav_files_skipped": int(skipped), "identities": int(len(ids)), "rename_joins": int(joins)}


def input_digests(p) -> dict:
    r = RES
    mto = sorted((r / "nse-mto").glob("*.dat.gz"))
    bz = sorted((r / "nse-bhavcopy").glob("*.zip"))
    return {"history_manifest_sha256": sha_file(r / "history-max" / "manifest.ndjson"),
            "price_basis_sidecar_sha256": sha_file(r / "history-max" / "price-basis-corrections.json") if (r / "history-max" / "price-basis-corrections.json").is_file() else None,
            "replay_generation_sha256": {u: sha_file(SRC / u / "generation.ndjson") for u in ("ALL", "TOP250")},
            "replay_accuracy_sha256": sha_file(SRC / "accuracy.json"),
            "earnings_records_sha256": sha_file(r / "earnings" / "records.json.gz"),
            "mto_files": len(mto), "mto_first": mto[0].name[:10], "mto_last": mto[-1].name[:10], "mto_manifests_sha256": canon_sha({f.name: sha_file(f) for f in sorted((r / "nse-mto").glob("manifest*.ndjson"))}),
            "bhav_files": len(bz), "bhav_first": bz[0].stem, "bhav_last": bz[-1].stem, "bhav_manifests_sha256": canon_sha({f.name: sha_file(f) for f in sorted((r / "nse-bhavcopy").glob("manifest*.ndjson"))}),
            "symbolchange_sha256": sha_file(r / "nse-master" / "symbolchange.csv"),
            "panel": {"dates": len(p.dates), "first": p.dates[0], "last": p.dates[-1], "tickers": len(p.tickers)},
            "code_sha256": {f: sha_file(ROOT / f) for f in ("tools/personal/baseline_recon_20261125.py", "tools/personal/replay_earnings.py", "backend/app/forecast/pitroster.py", "backend/app/forecast/bhavpanel.py",
                                                            "backend/app/forecast/earnings.py", "backend/app/forecast/delivery.py", "backend/app/forecast/inference.py")}}


# ---- stage: dataset --------------------------------------------------------------------------------------------------------------------------------
def stage_dataset() -> dict:
    from app.forecast import pitroster as PR
    import replay_earnings as RE
    p = inputs()[0]
    ylog = RE.exec_log(p)
    D = len(p.dates)
    V, names, binfo = bhav_value(p)
    log("bhav identities", binfo)
    med = PR.trailing_value_median(V, 60)
    present = np.isfinite(V)
    obs_cum = np.cumsum(present, axis=1)
    store = {t[:-3] if t.endswith(".NS") else t: k for k, t in enumerate(p.tickers)}
    ident_store = np.array([store.get(n, -1) for n in names])
    # full path observed: open t+1 and every close t+1 .. t+20
    cfin = np.isfinite(p.close)
    full = np.zeros(p.close.shape, bool)
    for i in range(D - H):
        full[:, i] = np.isfinite(p.open[:, i + 1]) & cfin[:, i + 1: i + H + 1].all(axis=1)
    out = {"inputs": input_digests(p), "bhav": binfo, "universes": {}}
    for u, cfg in UNIVERSES.items():
        man = saved_generation(cfg["saved"])
        rec = []
        arrays = {}
        checked = 0
        for r in man:
            i = r["origin_index"]
            assert p.dates[i] == r["origin_session"], "the panel's session index no longer matches the saved generation"
            z = np.load(SRC / cfg["saved"] / "gen" / r["predictions_file"])
            assert sha_file(SRC / cfg["saved"] / "gen" / r["predictions_file"]) == r["predictions_sha256"]
            rows = z["rows"]
            y = ylog[rows, i]
            # strict roster at i: as-of ranks over every identity that traded, observed days, nothing after i
            m = med[:, i]
            fin = np.isfinite(m)
            order = np.argsort(-np.where(fin, m, -np.inf), kind="mergesort")
            rank = np.full(len(m), np.inf)
            rank[order[: int(fin.sum())]] = np.arange(int(fin.sum()))
            member = (rank < cfg["liquid_top"]) & (obs_cum[:, i] >= MIN_OBSERVED)
            if checked < 3 and i % 97 == 0:                                # the fast form equals pitroster.roster_at (which reads nothing after i)
                ref = PR.roster_at(V, i, liquid_top=cfg["liquid_top"], min_observed=MIN_OBSERVED)
                assert set(ref["members"].tolist()) == set(np.where(member)[0].tolist())
                checked += 1
            mem_store = ident_store[member]
            strict_store = set(mem_store[mem_store >= 0].tolist())
            in_strict = np.isin(rows, list(strict_store))
            fin_b, fin_e = np.isfinite(z["pred_R_BASE"]), np.isfinite(z["pred_R_EARN"])
            obs = np.isfinite(y)
            fp = full[rows, i]
            no_pred_in_store = len(strict_store - set(rows.tolist()))
            rec.append({"origin": r["origin_session"], "i": int(i), "legacy_eligible": int(len(rows)), "observable": int(obs.sum()), "terminal_unknown": int((~obs).sum()),
                        "forecast_R_BASE": int(fin_b.sum()), "forecast_R_EARN": int(fin_e.sum()), "shared_both_models_observable": int((obs & fin_b & fin_e).sum()),
                        "strict_roster": int(member.sum()), "strict_in_store": int(len(strict_store)), "strict_not_in_store": int(member.sum() - (mem_store >= 0).sum()),
                        "strict_in_store_without_saved_prediction": int(no_pred_in_store), "strict_with_saved_prediction": int(in_strict.sum()),
                        "legacy_rows_outside_strict_roster": int((~in_strict).sum()), "strict_observable": int((in_strict & obs).sum()),
                        "strict_full_path": int((in_strict & obs & fp).sum()), "strict_interior_gap": int((in_strict & obs & ~fp).sum())})
            arrays[r["origin_session"]] = {"rows": rows, "y": y, "in_strict": in_strict, "full_path": fp, "R_BASE": z["pred_R_BASE"], "R_EARN": z["pred_R_EARN"]}
            # reconciliation identities per origin
            c = rec[-1]
            assert c["observable"] + c["terminal_unknown"] == c["legacy_eligible"]
            assert c["strict_with_saved_prediction"] + c["legacy_rows_outside_strict_roster"] == c["legacy_eligible"]
            assert c["strict_full_path"] + c["strict_interior_gap"] == c["strict_observable"]
            assert c["strict_in_store"] + c["strict_not_in_store"] == c["strict_roster"]
        np.savez_compressed(OUT / f"dataset-{u}.npz", origins=np.array(list(arrays)), **{f"{k}__{o}": v for o, a in arrays.items() for k, v in a.items()})
        dsha = sha_file(OUT / f"dataset-{u}.npz")
        tick = set()
        for a in arrays.values():
            tick |= set(a["rows"][a["in_strict"]].tolist())
        allt = set()
        for a in arrays.values():
            allt |= set(a["rows"].tolist())
        tot = {k: int(sum(x[k] for x in rec)) for k in rec[0] if k not in ("origin", "i")}
        out["universes"][u] = {"origins": len(rec), "first": rec[0]["origin"], "last": rec[-1]["origin"], "dataset_sha256": dsha, "issuers_legacy": len(allt), "issuers_strict_with_prediction": len(tick),
                               "totals": tot, "per_origin": rec}
        log(u, "origins", len(rec), "totals", tot)
    (OUT / "dataset.json").write_text(json.dumps(out, indent=1))
    return out


def load_dataset(u: str) -> dict[str, dict]:
    z = np.load(OUT / f"dataset-{u}.npz")
    res = {}
    for o in z["origins"].tolist():
        res[o] = {k: z[f"{k}__{o}"] for k in ("rows", "y", "in_strict", "full_path", "R_BASE", "R_EARN")}
    return res


# ---- scoring helpers -------------------------------------------------------------------------------------------------------------------------------
def pp(log_r):
    return (np.exp(log_r) - 1.0) * 100.0


def score(cells: dict[str, list]) -> dict:
    """cells[f] = per-date (abs mean, signed mean, squared mean, n): date-balanced MAE, bias, RMSE (sqrt of the date-mean MSE, the published form)."""
    out = {}
    for f, c in cells.items():
        a = np.array(c, dtype=float)
        out[f] = {"dates": int(len(a)), "rows": int(a[:, 3].sum()), "mae_pp": float(a[:, 0].mean()), "bias_pp": float(a[:, 1].mean()), "rmse_pp": float(np.sqrt(a[:, 2].mean())),
                  "row_pooled_mae_pp": float((a[:, 0] * a[:, 3]).sum() / a[:, 3].sum())}
    return out


def paired(cells: dict[str, list], m: str, base: str, margin: float = 0.0) -> dict:
    from app.forecast import inference as INF
    a, b = np.array(cells[m])[:, 0], np.array(cells[base])[:, 0]
    dd = b - a                                                         # positive: m has the smaller error
    lo, hi = INF.block_ci_mean(dd, 0.95, BLOCK, 3000)
    st = INF.conservative_stack(dd - margin, n_boot=1500, block_len=BLOCK)
    return {"mae_improvement_pp": float(dd.mean()), "ci95_block_pp": [float(lo), float(hi)], "p_one_sided_gain_above_margin": st["p_max"], "margin_pp": margin,
            "share_of_dates_better": float((dd > 0).mean()), "effective_n": float(INF.effective_n(dd)), "meets_margin": bool(lo >= MARGIN_PP)}


def hist_stats(ds: dict, mask_fn, origins_sorted: list[str]) -> dict[str, tuple[float, float, int]]:
    """matured pooled history at each origin over the rows selected by mask_fn: (exp(mean log) - 1 in pp, median simple return in pp, rows). Origin
    j counts at i once j + H + 2 <= i (the replay's maturity and embargo rule). Unlike the published HIST_MEAN, the history starts at the first
    evaluation origin's rows, because strict rows exist only for the saved origins; the published form is reproduced separately."""
    by = {o: ds[o]["y"][mask_fn(ds[o]) & np.isfinite(ds[o]["y"])] for o in origins_sorted}
    out, acc, j = {}, [], 0
    for o in origins_sorted:
        i = ds[o]["i"]
        while j < len(origins_sorted) and ds[origins_sorted[j]]["i"] + H + 2 <= i:
            acc.append(by[origins_sorted[j]])
            j += 1
        if acc:
            allv = np.concatenate(acc)
            out[o] = (float(pp(allv.mean())), float(np.median(pp(allv))), int(len(allv)))
    return out


# ---- stage: baseline -------------------------------------------------------------------------------------------------------------------------------
def published_reproduction(u: str, ds: dict) -> dict:
    """the published accuracy cells exactly as replay_earnings.accuracy computes them (legacy rows, expanding pooled log mean over ALL origins from
    START of the study universe, k > 0 and >= 1000 matured rows, >= 40 rows)."""
    import replay_earnings as RE
    from app.forecast import longrun as LR
    p, f30 = inputs()[0], inputs()[1]
    ylog = RE.exec_log(p)
    probe = LR.Study(p, f30, "dev", len(p.dates))
    origins = [i for i in probe.origins if p.dates[i] >= RE.START]
    og, cum_l, cum_s, cum_n = RE.expanding_log_mean(p, u, f30, ylog, origins)
    cells = {f: [] for f in ("R_BASE", "R_EARN", "ZERO", "HIST_MEAN")}
    for o, d in ds.items():
        i = d["i"]
        y = d["y"]
        k = int(np.searchsorted(og, i - H - 2, side="right"))
        if k == 0 or cum_n[k - 1] < 1000:
            continue
        ok = np.isfinite(y) & np.isfinite(d["R_BASE"]) & np.isfinite(d["R_EARN"])
        if ok.sum() < 40:
            continue
        act = pp(y[ok])
        fc = {"R_BASE": pp(d["R_BASE"][ok]), "R_EARN": pp(d["R_EARN"][ok]), "ZERO": np.zeros(int(ok.sum())), "HIST_MEAN": np.full(int(ok.sum()), pp(cum_l[k - 1] / cum_n[k - 1]))}
        for f, v in fc.items():
            e = v - act
            cells[f].append((float(np.abs(e).mean()), float(e.mean()), float((e ** 2).mean()), int(ok.sum())))
    return cells


def cells_on(ds: dict, mask_fn, hist: dict, forecasts=("ZERO", "HIST_MEAN", "HIST_MEDIAN", "R_BASE", "R_EARN"), extra: dict | None = None, min_rows=40) -> tuple[dict, list[str]]:
    cells = {f: [] for f in forecasts}
    used = []
    for o, d in ds.items():
        if o not in hist or hist[o][2] < 1000:
            continue
        m = mask_fn(d) & np.isfinite(d["y"]) & np.isfinite(d["R_BASE"]) & np.isfinite(d["R_EARN"])
        if extra:
            for k in extra:
                m &= np.isfinite(extra[k][o])
        if m.sum() < min_rows:
            continue
        act = pp(d["y"][m])
        fc = {"ZERO": np.zeros(int(m.sum())), "HIST_MEAN": np.full(int(m.sum()), hist[o][0]), "HIST_MEDIAN": np.full(int(m.sum()), hist[o][1]),
              "R_BASE": pp(d["R_BASE"][m]), "R_EARN": pp(d["R_EARN"][m])}
        for k, v in (extra or {}).items():
            fc[k] = v[o][m]
        for f in forecasts:
            e = fc[f] - act
            cells[f].append((float(np.abs(e).mean()), float(e.mean()), float((e ** 2).mean()), int(m.sum())))
        used.append(o)
    return cells, used


def stage_baseline() -> dict:
    acc = json.loads((SRC / "accuracy.json").read_text())["universes"]
    dmeta = json.loads((OUT / "dataset.json").read_text())
    res = {"published_source": "replay-v18b/accuracy.json", "universes": {}}
    for u in UNIVERSES:
        ds = load_dataset(u)
        for r in dmeta["universes"][u]["per_origin"]:
            ds[r["origin"]]["i"] = r["i"]
        keys = sorted(ds, key=lambda o: ds[o]["i"])
        ds = {o: ds[o] for o in keys}
        # (0) published reproduction
        pc = score(published_reproduction(u, ds))
        pub = acc[u]["forecasts"]
        repro = {f: {"published_mae_pp": pub[f]["mae_pp"], "reproduced_mae_pp": pc[f]["mae_pp"], "published_bias_pp": pub[f]["bias_pp"], "reproduced_bias_pp": pc[f]["bias_pp"],
                     "published_rmse_pp": pub[f]["rmse_pp"], "reproduced_rmse_pp": pc[f]["rmse_pp"], "dates": pc[f]["dates"],
                     "exact": abs(pub[f]["mae_pp"] - pc[f]["mae_pp"]) < 1e-9 and abs(pub[f]["bias_pp"] - pc[f]["bias_pp"]) < 1e-9 and abs(pub[f]["rmse_pp"] - pc[f]["rmse_pp"]) < 1e-9}
                 for f in ("R_BASE", "R_EARN", "ZERO", "HIST_MEAN")}
        # the row-set chain; the matured history always comes from the SAME row definition as the evaluation
        sets = {"L1_common_legacy": lambda d: np.ones(len(d["rows"]), bool),
                "L2_plus_strict_roster": lambda d: d["in_strict"],
                "L3_plus_full_path": lambda d: d["in_strict"] & d["full_path"]}
        chain, used_by = {}, {}
        for name, fn in sets.items():
            h = hist_stats(ds, fn, keys)
            c, used = cells_on(ds, fn, h)
            chain[name] = {"scores": score(c), "dates": len(used), "rows": int(sum(x[3] for x in c["ZERO"])),
                           "paired_vs_HIST_MEDIAN": {f: paired(c, f, "HIST_MEDIAN") for f in ("ZERO", "HIST_MEAN", "R_BASE", "R_EARN")},
                           "paired_R_EARN_vs_R_BASE": paired(c, "R_EARN", "R_BASE")}
            used_by[name] = used
        # attribution on common dates of consecutive steps (date sets can differ when a step leaves < 40 rows on a date)
        att = {}
        for f in ("ZERO", "HIST_MEAN", "HIST_MEDIAN", "R_BASE", "R_EARN"):
            s = {k: chain[k]["scores"][f]["mae_pp"] for k in chain}
            att[f] = {"published_to_common_legacy": s["L1_common_legacy"] - repro.get(f, {}).get("reproduced_mae_pp", s["L1_common_legacy"]) if f in repro else None,
                      "roster": s["L2_plus_strict_roster"] - s["L1_common_legacy"], "missingness_full_path": s["L3_plus_full_path"] - s["L2_plus_strict_roster"],
                      "weighting_rows_minus_dates_on_strict": chain["L3_plus_full_path"]["scores"][f]["row_pooled_mae_pp"] - s["L3_plus_full_path"],
                      "timing": "see refit stage (saved forecasts cannot be re-timed; the model is refitted with delivery omitted)"}
        res["universes"][u] = {"published_reproduction": repro, "chain": chain, "attribution_mae_pp": att, "dates_per_step": {k: len(v) for k, v in used_by.items()}}
        log(u, "reproduction exact:", {f: v["exact"] for f, v in repro.items()})
    (OUT / "baseline.json").write_text(json.dumps(res, indent=1))
    return res


# ---- model fitting (shared by refit and challenger) ------------------------------------------------------------------------------------------------
def wridge(X, y, w, penalty):
    """weighted ridge with an unpenalised intercept: minimises sum w (y - c - X b)^2 + penalty |b|^2."""
    xm = (w[:, None] * X).sum(0) / w.sum()
    ym = float((w * y).sum() / w.sum())
    Xc = X - xm
    A = Xc.T @ (w[:, None] * Xc) + penalty * np.eye(X.shape[1])
    return np.linalg.solve(A, Xc.T @ (w * (y - ym))), xm, ym


def dates_ridge(X, y, w, alpha):
    """equal-date weighting: weights normalised to mean 1, the replay's penalty alpha * n / 1000."""
    W = w / w.mean()
    return wridge(X, y, W, alpha * len(y) / 1000.0)


def l1_fit(X, y, w, alpha, scale, iters=50, eps=1e-4):
    """minimises sum W |y - c - X b| + P |b|^2 (W = w normalised to mean 1, P = alpha * n / 1000 * scale) by IRLS: each step solves the weighted
    ridge with weights W / max(|r|, eps) and penalty 2P (the quadratic majoriser of the absolute loss at the current residuals)."""
    W = w / w.mean()
    P = alpha * len(y) / 1000.0 * scale
    b, xm, ym = wridge(X, y, W, P / max(scale, 1e-12) * 1.0)
    for _ in range(iters):
        r = y - ((X - xm) @ b + ym)
        nb, nxm, nym = wridge(X, y, W / np.maximum(np.abs(r), eps), 2.0 * P)
        done = np.max(np.abs(nb - b)) < 1e-9 and abs(nym - ym) < 1e-9
        b, xm, ym = nb, nxm, nym
        if done:
            break
    return b, xm, ym


def predict(model, X):
    w, xm, ym = model
    return (X - xm) @ w + ym


class ArmTrainer:
    """the replay Trainer's split and tuning budget (75% fit / 25% validation by origin, 22-session gap, alphas 1..10000, labels clipped at the training
    0.5% / 99.5% quantiles) with an explicit objective and weighting."""

    def __init__(self, st, ylog, origins):
        self.st, self.ylog, self.origins, self.pairs = st, ylog, origins, {}

    def pair(self, j):
        if j not in self.pairs:
            idx, Xr, _, _ = self.st.origin(j)
            X, y = Xr[idx], self.ylog[idx, j]
            ok = np.isfinite(y) & np.isfinite(X).all(1)
            self.pairs[j] = (X[ok], y[ok])
        return self.pairs[j]

    def stack(self, os_, weighting, objective):
        X = np.concatenate([self.pair(j)[0] for j in os_])
        yl = np.concatenate([self.pair(j)[1] for j in os_])
        y = yl if objective == "SQUARED_LOG" else np.exp(yl) - 1.0
        w = np.concatenate([np.full(len(self.pair(j)[1]), 1.0 if weighting == "ROWS" else 1.0 / max(1, len(self.pair(j)[1]))) for j in os_])
        return X, y, w

    def fit(self, s, objective, weighting):
        import replay_earnings as RE
        tr = [j for j in self.origins if j + H + 2 <= s]
        if len(tr) < 40:
            return None
        cut = int(0.75 * len(tr))
        fit_o = [j for j in tr[:cut] if j + 22 <= tr[cut]]
        val_o = tr[cut:]
        Xf, yf, wf = self.stack(fit_o, weighting, objective)
        Xv, yv, wv = self.stack(val_o, weighting, objective)
        lo, hi = np.quantile(yf, [0.005, 0.995])
        scale = 1.0 if objective == "SQUARED_LOG" else float(np.median(np.abs(yf - np.median(yf))))
        best, bl = None, np.inf
        for a in RE.ALPHAS:
            if objective == "SQUARED_LOG":
                m = RE.ridge_fit(Xf, np.clip(yf, lo, hi), a) if weighting == "ROWS" else dates_ridge(Xf, np.clip(yf, lo, hi), wf, a)
                e = predict(m, Xv) - yv
                loss = float(np.mean(e ** 2)) if weighting == "ROWS" else float((wv * e ** 2).sum() / wv.sum())
            else:
                m = l1_fit(Xf, np.clip(yf, lo, hi), wf, a, scale)
                e = predict(m, Xv) - yv
                loss = float((wv * np.abs(e)).sum() / wv.sum())
            if loss <= bl:
                best, bl = a, loss
        X, y, w = self.stack(tr, weighting, objective)
        lo, hi = np.quantile(y, [0.005, 0.995])
        if objective == "SQUARED_LOG":
            model = RE.ridge_fit(X, np.clip(y, lo, hi), best) if weighting == "ROWS" else dates_ridge(X, np.clip(y, lo, hi), w, best)
        else:
            model = l1_fit(X, np.clip(y, lo, hi), w, best, float(np.median(np.abs(y - np.median(y)))))
        return {"model": model, "alpha": best, "n_rows": int(len(y)), "last_train_origin": tr[-1]}


def run_arm(u: str, feat, ablate, objective, weighting, ds: dict) -> tuple[dict, dict]:
    """per-origin predictions (simple-return pp) on the SAVED legacy rows, refitting every 13 evaluation origins exactly like the replay."""
    import replay_earnings as RE
    from app.forecast import longrun as LR
    p = inputs()[0]
    ylog = RE.exec_log(p)
    D = len(p.dates)
    probe = LR.Study(p, feat, "dev", D)
    origins = [i for i in probe.origins if p.dates[i] >= RE.START]
    ev = [i for i in origins if p.dates[i] >= RE.EVAL_START and i + H <= D - 1]
    st = RE.SBase(p, feat, "dev", D, UNIVERSES[u]["study"], tuple(ablate))
    tr = ArmTrainer(st, ylog, origins)
    want = {ds[o]["i"]: o for o in ds}
    preds, meta, fit = {}, {}, None
    for n, i in enumerate(ev):
        if n % RE.REFIT_EVERY == 0 or fit is None:
            fit = tr.fit(i, objective, weighting)
            if fit is not None:
                meta[p.dates[i]] = {"alpha": fit["alpha"], "n_rows": fit["n_rows"]}
        if i not in want or fit is None:
            continue
        idx, Xr, _, _ = st.origin(i)
        o = want[i]
        assert np.array_equal(idx, ds[o]["rows"]), "rows differ from the saved generation"
        X = Xr[idx]
        ok = np.isfinite(X).all(1)
        pr = np.full(len(idx), np.nan)
        pr[ok] = predict(fit["model"], X[ok])
        preds[o] = pr
    return preds, meta


def to_pp(pr, objective):
    return pp(pr) if objective == "SQUARED_LOG" else pr * 100.0


def lagged_delivery_features(lag: int = 1):
    from app.forecast import delivery as DV
    p, f30 = inputs()[0], inputs()[1]
    traded, deliv = DV.load_arrays(RES / "nse-mto", p.dates, p.tickers)
    t2, d2 = np.full_like(traded, np.nan), np.full_like(deliv, np.nan)
    t2[:, lag:], d2[:, lag:] = traded[:, :-lag], deliv[:, :-lag]
    return {**f30, "X": {**f30["X"], **DV.compute(p, t2, d2)}}


# ---- stage: refit ----------------------------------------------------------------------------------------------------------------------------------
def stage_refit() -> dict:
    from app.forecast import delivery as DV
    dmeta = json.loads((OUT / "dataset.json").read_text())
    f30 = inputs()[1]
    res = {"universes": {}}
    for u in UNIVERSES:
        ds = load_dataset(u)
        for r in dmeta["universes"][u]["per_origin"]:
            ds[r["origin"]]["i"] = r["i"]
        rep, _ = run_arm(u, f30, (), "SQUARED_LOG", "ROWS", ds)
        diffs = [float(np.nanmax(np.abs(rep[o] - ds[o]["R_BASE"]))) for o in rep]
        same_nan = all(np.array_equal(np.isfinite(rep[o]), np.isfinite(ds[o]["R_BASE"])) for o in rep)
        nod, _ = run_arm(u, f30, DV.NEW_FEATURES, "SQUARED_LOG", "ROWS", ds)
        lag, _ = run_arm(u, lagged_delivery_features(1), (), "SQUARED_LOG", "ROWS", ds)
        np.savez_compressed(OUT / f"refit-{u}.npz", **{f"rep__{o}": v for o, v in rep.items()}, **{f"nodeliv__{o}": v for o, v in nod.items()}, **{f"lag1__{o}": v for o, v in lag.items()})
        keys = sorted(ds, key=lambda o: ds[o]["i"])
        ds = {o: ds[o] for o in keys}
        fn = lambda d: d["in_strict"] & d["full_path"]                     # noqa: E731
        h = hist_stats(ds, fn, keys)
        extra = {"R_BASE_REFIT_SAMEDAY_DELIVERY": {o: pp(v) for o, v in rep.items()}, "R_BASE_REFIT_NO_DELIVERY": {o: pp(v) for o, v in nod.items()},
                 "R_BASE_REFIT_DELIVERY_LAG1_ASSUMPTION": {o: pp(v) for o, v in lag.items()}}
        c, used = cells_on(ds, fn, h, forecasts=("ZERO", "HIST_MEAN", "HIST_MEDIAN", "R_BASE", "R_EARN", *extra), extra=extra)
        sc = score(c)
        res["universes"][u] = {"reproduces_saved_R_BASE": {"origins": len(rep), "max_abs_log_diff": max(diffs), "same_missing_pattern": same_nan, "exact": max(diffs) < 1e-12 and same_nan},
                               "strict_rows_scores": sc, "dates": len(used),
                               "timing_attribution_mae_pp": {"no_delivery_minus_sameday": sc["R_BASE_REFIT_NO_DELIVERY"]["mae_pp"] - sc["R_BASE_REFIT_SAMEDAY_DELIVERY"]["mae_pp"],
                                                             "lag1_assumption_minus_sameday": sc["R_BASE_REFIT_DELIVERY_LAG1_ASSUMPTION"]["mae_pp"] - sc["R_BASE_REFIT_SAMEDAY_DELIVERY"]["mae_pp"]},
                               "paired_vs_HIST_MEDIAN": {f: paired(c, f, "HIST_MEDIAN") for f in extra}}
        log(u, "refit reproduces saved R_BASE:", res["universes"][u]["reproduces_saved_R_BASE"])
    (OUT / "refit.json").write_text(json.dumps(res, indent=1))
    return res


# ---- stage: protocol + challenger -------------------------------------------------------------------------------------------------------------------
PROTOCOL = {
    "id": "TR_CHALLENGER_2X2_OBJECTIVE_WEIGHTING_20261125",
    "status": "EXPLORATORY_HISTORICAL: every origin is previously exposed development data (replay-v18b, scored and published); a positive result can only motivate a fresh registration",
    "question": "does the training objective (squared log-return error vs absolute simple-return error) or the weighting (equal stock rows vs equal forecast dates) of the replay's linear model change its date-balanced simple-return MAE relative to the matured historical median?",
    "arms": {k: {"objective": v[0], "weighting": v[1]} for k, v in ARMS.items()},
    "held_fixed": {"features": "the replay's R_BASE feature set (18 price + sector + delivery columns) with the 4 delivery columns OMITTED (historical delivery receipt times unknown; strict rule)",
                   "folds": "the replay Trainer: training origins j + 22 <= s, inner split 75% fit / 25% validation by origin with a 22-session gap, refit every 13 evaluation origins",
                   "embargo": "labels matured: j + H + 2 <= s", "tuning_budget": "alphas (1, 10, 100, 1000, 10000), one selection per refit on the arm's own validation loss and weighting",
                   "label_clipping": "training labels clipped at the training 0.5% / 99.5% quantiles (of the arm's own target)",
                   "l1_solver": "IRLS, eps 1e-4, <= 50 iterations, unpenalised intercept, penalty alpha * sum(weights) / 1000 * MAD(training labels)",
                   "support": "identical stock/date rows for every arm and the comparator: the STRICT rows (point-in-time roster from the exchange archive, saved legacy row, both endpoints and the full path observed, >= 40 rows per date)",
                   "prediction_scale": "squared-log arms: exp(prediction) - 1; absolute arms: the simple return directly"},
    "comparator": "HIST_MEDIAN: the pooled median simple return of the strict rows of every matured saved origin (j + H + 2 <= i; the pool starts at the first saved origin 2019-01-07, so the first dates with fewer than 1000 matured rows are not scored)",
    "universes": ["ALL (strict broad roster: top 700 by as-of traded value, >= 120 observed days)", "TOP250 (strict liquid-250 roster)"],
    "metric": "date-balanced MAE of the simple 20-session return in percentage points; also signed bias, RMSE, row-pooled MAE, row coverage",
    "inference": "paired per-date differences (comparator MAE - arm MAE); 95% moving-block bootstrap interval, block 26 origins (> the 4-5 origin overlap of 20-session returns); conservative stack p of H0 mean gain <= 0.10 pp",
    "margin_pp": MARGIN_PP, "multiplicity": "Holm over the 8 arm x universe tests at family alpha 0.05",
    "decision_rule": "an arm is a candidate for a FRESH registration only if its 95% lower bound >= 0.10 pp in BOTH universes and it survives Holm; otherwise the family is stopped (no tuning on these scores)",
    "frozen_before_scores": True,
}


def stage_protocol() -> dict:
    pfile = OUT / "challenger-protocol.json"
    if pfile.exists():
        raise SystemExit("protocol already written; it is never rewritten")
    if any(OUT.glob("challenger-*.npz")) or (OUT / "challenger.json").exists():
        raise SystemExit("challenger scores already exist: the protocol cannot precede them any more")
    body = {**PROTOCOL, "written_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "baseline_sha256": sha_file(OUT / "baseline.json"), "refit_sha256": sha_file(OUT / "refit.json"),
            "dataset_sha256": {u: sha_file(OUT / f"dataset-{u}.npz") for u in UNIVERSES}}
    body["sha256"] = canon_sha(body)
    pfile.write_text(json.dumps(body, indent=1))
    log("protocol", body["sha256"])
    return body


def reconciled() -> tuple[bool, list[str]]:
    b = json.loads((OUT / "baseline.json").read_text())
    r = json.loads((OUT / "refit.json").read_text())
    why = []
    for u in UNIVERSES:
        for f, v in b["universes"][u]["published_reproduction"].items():
            if not v["exact"]:
                why.append(f"{u} {f}: published {v['published_mae_pp']:.6f} vs reproduced {v['reproduced_mae_pp']:.6f}")
        if not r["universes"][u]["reproduces_saved_R_BASE"]["exact"]:
            why.append(f"{u} R_BASE refit differs from the saved forecasts (max |log diff| {r['universes'][u]['reproduces_saved_R_BASE']['max_abs_log_diff']:.3g})")
    return not why, why


def stage_challenger() -> dict:
    from app.forecast import delivery as DV
    ok, why = reconciled()
    if not ok:
        raise SystemExit("baseline did not reconcile; the model comparison is withheld: " + "; ".join(why))
    prot = json.loads((OUT / "challenger-protocol.json").read_text())
    body = {k: v for k, v in prot.items() if k != "sha256"}
    if canon_sha(body) != prot["sha256"]:
        raise SystemExit("protocol hash does not verify")
    dmeta = json.loads((OUT / "dataset.json").read_text())
    f30 = inputs()[1]
    res = {"protocol_sha256": prot["sha256"], "universes": {}}
    tests = []
    for u in UNIVERSES:
        ds = load_dataset(u)
        for r in dmeta["universes"][u]["per_origin"]:
            ds[r["origin"]]["i"] = r["i"]
        keys = sorted(ds, key=lambda o: ds[o]["i"])
        ds = {o: ds[o] for o in keys}
        extra, fits = {}, {}
        for arm, (obj, wt) in ARMS.items():
            t0 = time.time()
            pr, meta = run_arm(u, f30, DV.NEW_FEATURES, obj, wt, ds)
            extra[arm] = {o: to_pp(v, obj) for o, v in pr.items()}
            fits[arm] = meta
            log(u, arm, "done in", round(time.time() - t0), "s")
        np.savez_compressed(OUT / f"challenger-{u}.npz", **{f"{a}__{o}": v for a, d in extra.items() for o, v in d.items()})
        fn = lambda d: d["in_strict"] & d["full_path"]                     # noqa: E731
        h = hist_stats(ds, fn, keys)
        c, used = cells_on(ds, fn, h, forecasts=("ZERO", "HIST_MEAN", "HIST_MEDIAN", "R_BASE", "R_EARN", *ARMS), extra=extra)
        sc = score(c)
        pr = {arm: paired(c, arm, "HIST_MEDIAN", MARGIN_PP) for arm in ARMS}
        for arm in ARMS:
            tests.append((u, arm, pr[arm]["p_one_sided_gain_above_margin"]))
        res["universes"][u] = {"dates": len(used), "rows": sc["HIST_MEDIAN"]["rows"], "scores": sc, "paired_vs_HIST_MEDIAN": pr, "fits": fits}
    # Holm over the 8 tests
    order = sorted(range(len(tests)), key=lambda k: tests[k][2])
    m = len(tests)
    holm, running = {}, 0.0
    for rank, k in enumerate(order):
        adj = min(1.0, (m - rank) * tests[k][2])
        running = max(running, adj)
        holm[f"{tests[k][0]}/{tests[k][1]}"] = running
    res["holm_adjusted_p"] = holm
    cand = [a for a in ARMS if all(res["universes"][u]["paired_vs_HIST_MEDIAN"][a]["meets_margin"] and holm[f"{u}/{a}"] < 0.05 for u in UNIVERSES)]
    res["decision"] = ("REGISTER_FOR_FRESH_EVALUATION: " + ", ".join(cand)) if cand else "STOP_THIS_MODEL_FAMILY: no arm's 95% lower bound reaches the 0.10 pp margin in both universes after Holm"
    (OUT / "challenger.json").write_text(json.dumps(res, indent=1))
    log("decision:", res["decision"])
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("dataset", "baseline", "refit", "protocol", "challenger"))
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    {"dataset": stage_dataset, "baseline": stage_baseline, "refit": stage_refit, "protocol": stage_protocol, "challenger": stage_challenger}[a.stage]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
