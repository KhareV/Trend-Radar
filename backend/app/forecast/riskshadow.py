"""Prospective shadow journal for RISK forecasts (docs/forecasting/preregistration-long-v9.json; docs/forecasting/final-plan/FORECAST_VALIDATION_AND_PROMOTION_STANDARD.md). The retrospective study found that a fixed ridge
model forecasts the next 20 sessions' variance much better than EWMA/NAIVE and better than HAR in all stocks, but its edge over HAR among the most liquid names fell short of the pre-registered Holm rule (NOT_SUPPORTED).
This module records its forecasts, with the three baselines, from NOW on in a separate hash-chained ledger, and scores them when the window has matured, so the only evidence that can promote it is out of sample.
Same discipline as shadow.py: the origin must be the last session, one record per (origin, model), a prediction is never edited, training uses only matured labels (origin + 1 + 20 + 1 <= decision session), outcomes are
separate records. A forecast is a conditional variance proxy for risk; it is not a return forecast, a probability, a price target or advice."""
from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path

import numpy as np

from . import riskfeat as RF
from .hindcast import Ledger, spearman
from .shadow import DEADLINE_PASSED, _entry_close_utc, _read, data_hash, issuance_closed

MODELS = ("RIDGE_RISK", "HAR", "EWMA", "NAIVE")
H = RF.H
MIN_TRAIN_ORIGINS = 52
ALPHA = 10.0                      # fixed by the pre-registration; never tuned


class Built:
    """arrays derived from a panel (features at t use sessions <= t only)."""

    def __init__(self, panel):
        ret = RF.daily_log_returns(panel.close)
        fe = RF.features(panel, ret)
        self.var20, _, self.clean = RF.targets(ret)
        self.ew, self.nv = RF.ewma(ret), RF.naive(ret)
        self.F = np.stack([fe[k] for k in RF.FEATURES], axis=2)
        iv = RF.FEATURES.index("lvr21")
        self.F[:, :, iv] = np.where(np.isfinite(self.F[:, :, iv]), self.F[:, :, iv], 0.0)       # the registered neutral value
        self.Hf = np.stack([fe[k] for k in RF.HAR_FEATURES], axis=2)
        self.x_ok = np.isfinite(self.F).all(axis=2) & np.isfinite(self.Hf).all(axis=2) & np.isfinite(self.ew) & np.isfinite(self.nv)


def train_origins(origins: list[int], decision: int) -> list[int]:
    """origins whose 20-session target window is fully observed strictly before `decision`, with one session of embargo."""
    return [s for s in origins if s + 1 + H + 1 <= decision]


def fit_risk(b: Built, eligible: np.ndarray, origin: int, origins: list[int]) -> dict:
    """fit RIDGE_RISK and HAR on matured origins only; returns the complete set of trained parameters (small, JSON-serialisable)."""
    tr = train_origins(origins, origin)
    rows = []
    for s in tr:
        m = eligible[:, s] & b.x_ok[:, s] & b.clean[:, s] & np.isfinite(b.var20[:, s])
        if m.any():
            rows.append((b.F[m, s], b.Hf[m, s], np.log(b.var20[m, s])))
    if len(rows) < MIN_TRAIN_ORIGINS:
        raise ValueError("too few matured origins to fit the risk model")
    X, Hh, y = np.vstack([r[0] for r in rows]), np.vstack([r[1] for r in rows]), np.concatenate([r[2] for r in rows])
    mu, sd = X.mean(0), X.std(0) + 1e-9
    from sklearn.linear_model import Ridge
    rid = Ridge(alpha=ALPHA).fit((X - mu) / sd, y)
    res_r = float(np.var(y - rid.predict((X - mu) / sd)))
    Ha = np.c_[np.ones(len(Hh)), Hh]
    beta = np.linalg.lstsq(Ha, y, rcond=None)[0]
    res_h = float(np.var(y - Ha @ beta))
    return {"schema": "TR_RISK_WEIGHTS_V1", "features": list(RF.FEATURES), "har_features": list(RF.HAR_FEATURES), "alpha": ALPHA, "mu": mu.tolist(), "sd": sd.tolist(), "ridge_coef": rid.coef_.tolist(), "ridge_intercept": float(rid.intercept_),
            "ridge_resid_var": res_r, "har_beta": beta.tolist(), "har_resid_var": res_h, "n_train_rows": int(len(y)), "n_train_origins": len(rows), "last_train_origin": int(max(tr))}


def predict_risk(params: dict, b: Built, eligible: np.ndarray, origin: int) -> dict[str, np.ndarray]:
    """forecasts from SAVED parameters only (no refit): this is what makes a stored weights file reproducible."""
    N = eligible.shape[0]
    m = eligible[:, origin] & b.x_ok[:, origin]
    mu, sd, coef = np.array(params["mu"]), np.array(params["sd"]), np.array(params["ridge_coef"])
    out = {k: np.full(N, np.nan) for k in MODELS}
    out["RIDGE_RISK"][m] = np.exp(((b.F[m, origin] - mu) / sd) @ coef + params["ridge_intercept"] + 0.5 * params["ridge_resid_var"])
    out["HAR"][m] = np.exp(np.c_[np.ones(int(m.sum())), b.Hf[m, origin]] @ np.array(params["har_beta"]) + 0.5 * params["har_resid_var"])
    out["EWMA"][m], out["NAIVE"][m] = b.ew[m, origin], b.nv[m, origin]
    return out


def forecast(b: Built, eligible: np.ndarray, origin: int, origins: list[int]) -> dict[str, np.ndarray]:
    return predict_risk(fit_risk(b, eligible, origin, origins), b, eligible, origin)


def params_sha(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def save_weights(journal: Path, origin_date: str, params: dict) -> tuple[Path, str]:
    """persist the trained parameters next to the journal (deterministic JSON, content-addressed); returns (path, sha256). An identical refit writes the identical file."""
    sha = params_sha(params)
    path = journal / "artifacts" / f"risk-{origin_date}-{sha[:12]}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(json.dumps(params, sort_keys=True, separators=(",", ":")))
    return path, sha


def load_weights(path: Path) -> dict:
    return json.loads(Path(path).read_text())


def emit(panel, eligible: np.ndarray, origins: list[int], journal: Path, origin: int, prereg_sha: str, now: datetime.datetime | None = None, deadline: datetime.datetime | None = None, extra: dict | None = None) -> dict:
    if origin != len(panel.dates) - 1:
        raise ValueError("a journal entry must use the LAST session in the data as its origin")
    if np.isfinite(panel.close[:, origin]).mean() < 0.5:
        raise ValueError("the last session looks like a partial bar")
    journal.mkdir(parents=True, exist_ok=True)
    led = Ledger(journal / "risk-predictions.ndjson")
    have = {(b["origin_session"], b["model"]) for b in _read(journal / "risk-predictions.ndjson") if b.get("kind") == "RISK_PREDICTION"}
    built = Built(panel)
    params = fit_risk(built, eligible, origin, origins)
    fc = predict_risk(params, built, eligible, origin)
    wpath, wsha = save_weights(journal, panel.dates[origin], params)
    now_ = now or datetime.datetime.now(datetime.timezone.utc)
    grade = "PROSPECTIVE_SHADOW" if now_ < _entry_close_utc(panel.dates[origin]) else "SHADOW_ENTRY_KNOWN"
    dh = data_hash(panel, origin)
    wrote = skipped = 0
    for m in MODELS:
        if (panel.dates[origin], m) in have:
            skipped += 1
            continue
        keep = np.where(np.isfinite(fc[m]))[0]
        if issuance_closed(deadline):
            return {"origin": panel.dates[origin], "records_written": wrote, "skipped_duplicates": skipped, "abstained": DEADLINE_PASSED, "head": led.head}
        led.append({"kind": "RISK_PREDICTION", "evidence_grade": grade, "model": m, "horizon": H, "origin_session": panel.dates[origin], "written_utc": now_.isoformat(timespec="seconds"),
                    "prereg_sha256": prereg_sha, "data_sha256": dh, "weights_sha256": wsha, "weights_file": wpath.name, "target": "mean squared daily log return over sessions t+2..t+21 (variance proxy)",
                    "tickers": [panel.tickers[k] for k in keep], "variance_forecast": [float(f"{fc[m][k]:.6g}") for k in keep], **(extra or {})})
        wrote += 1
    return {"origin": panel.dates[origin], "records_written": wrote, "skipped_duplicates": skipped, "head": led.head}


def score(panel, journal: Path) -> dict:
    """append an outcome for every risk prediction whose target window has matured in `panel`; never touches a prediction."""
    outs = Ledger(journal / "risk-outcomes.ndjson")
    done = {b["prediction_chain_key"] for b in _read(journal / "risk-outcomes.ndjson") if b.get("kind") == "RISK_OUTCOME"}
    pos = {d: i for i, d in enumerate(panel.dates)}
    tick = {t: a for a, t in enumerate(panel.tickers)}
    ret = RF.daily_log_returns(panel.close)
    var20, _, clean = RF.targets(ret)
    written = pending = 0
    for b in _read(journal / "risk-predictions.ndjson"):
        if b.get("kind") != "RISK_PREDICTION":
            continue
        key = f"{b['origin_session']}|{b['model']}"
        if key in done:
            continue
        i = pos.get(b["origin_session"])
        if i is None or i + H + 1 >= len(panel.dates):
            pending += 1
            continue
        a = np.array([tick.get(t, -1) for t in b["tickers"]])
        f = np.array(b["variance_forecast"])
        ok = (a >= 0)
        h = np.full(len(a), np.nan)
        h[ok] = np.where(clean[a[ok], i], var20[a[ok], i], np.nan)
        good = np.isfinite(h) & np.isfinite(f)
        if not good.any():
            pending += 1
            continue
        outs.append({"kind": "RISK_OUTCOME", "prediction_chain_key": key, "model": b["model"], "origin_session": b["origin_session"], "evidence_grade": b["evidence_grade"], "n": int(good.sum()),
                     "qlike": float(np.mean(RF.qlike(h[good], f[good]))), "mean_realised_var": float(h[good].mean()), "mean_forecast_var": float(f[good].mean()),
                     "rank_ic": spearman(f[good], h[good]), "scored_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")})
        written += 1
    return {"outcomes_written": written, "pending": pending, "head": outs.head}


def status(journal: Path) -> dict:
    """aggregate only. Only PROSPECTIVE_SHADOW records count towards the evidence."""
    preds = [b for b in _read(journal / "risk-predictions.ndjson") if b.get("kind") == "RISK_PREDICTION"]
    outs = [b for b in _read(journal / "risk-outcomes.ndjson") if b.get("kind") == "RISK_OUTCOME"]
    prosp = [o for o in outs if o["evidence_grade"] == "PROSPECTIVE_SHADOW"]
    by: dict[str, dict[str, float]] = {}
    for o in prosp:
        by.setdefault(o["origin_session"], {})[o["model"]] = o["qlike"]
    full = {k: v for k, v in by.items() if all(m in v for m in MODELS)}

    def diff(base: str) -> dict | None:
        d = [v[base] - v["RIDGE_RISK"] for v in full.values()]
        return {"n": len(d), "mean_qlike_advantage": float(np.mean(d))} if d else None
    return {"predictions": len(preds), "predictions_prospective": sum(1 for p in preds if p["evidence_grade"] == "PROSPECTIVE_SHADOW"), "outcomes": len(outs), "outcomes_prospective": len(prosp),
            "origins": sorted({p["origin_session"] for p in preds}), "matured_origins_prospective": len(full), "ridge_vs_har": diff("HAR"), "ridge_vs_ewma": diff("EWMA"), "ridge_vs_naive": diff("NAIVE")}


def risk_percentile(fc: dict[str, np.ndarray]) -> np.ndarray:
    """0-100 percentile of the ridge variance forecast among forecastable stocks (100 = highest forecast risk); display helper."""
    v = fc["RIDGE_RISK"]
    out = np.full(v.shape, np.nan)
    ok = np.isfinite(v)
    if ok.sum() >= 2:
        from scipy.stats import rankdata
        out[ok] = 100.0 * (rankdata(v[ok], method="average") - 0.5) / ok.sum()
    return out


def prereg_hash(path: Path) -> str:
    d = json.loads(Path(path).read_text())
    body = {k: v for k, v in d.items() if k != "sha256_of_body_without_hash"}
    calc = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if calc != d.get("sha256_of_body_without_hash"):
        raise ValueError("the pre-registration file does not match its recorded hash")
    return calc
