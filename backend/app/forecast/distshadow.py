"""Prospective journal of the named-stock RETURN DISTRIBUTION (candidate DIST_RISK_v1; docs/forecasting/preregistration-long-v13-distribution.json). For every eligible stock at an origin it records five quantiles of the log return
from the NEXT session's open to the close of the 20th session after the origin (target Y_EXEC_LOG_v1; exp(q) - 1 is the simple return), from four models scored side by side: D_RISK (ridge risk-model scale x pooled standardised
quantiles), D_EWMA (same with the EWMA scale), B_POOL (pooled unconditional quantiles) and B_HIST (the stock's own trailing quantiles). Same discipline as shadow.py and riskshadow.py: the origin must be the last session, one
record per (candidate, origin, model, horizon), a record is never edited, the trained parameters are saved content-addressed and hashed into every record, training uses matured labels only, an outcome is a separate record that
inherits the grade of the record it scores, and a record written after the planned entry is never called prospective. A quantile forecast is a conditional return DISTRIBUTION for research; it is not a probability that the
stock rises, a price target, an expected return or advice."""
from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path

import numpy as np

from . import longrun as LR
from . import riskshadow as RS
from .hindcast import Ledger
from .shadow import DEADLINE_PASSED, _read, chain_key, counts_as_prospective, data_hash, exclusion_scopes, issuance_closed

CANDIDATE = "DIST_RISK_v1"
MODELS = ("D_RISK", "D_EWMA", "B_POOL", "B_HIST")
QS = (0.05, 0.25, 0.5, 0.75, 0.95)
H = 20
TARGET_VERSION = "Y_EXEC_LOG_v1"
HIST_SPAN, HIST_STEP, HIST_MIN = 756, 5, 60
MIN_FORECASTED_SHARE = 0.5          # fewer than this share of the eligible securities with a forecast means a dependency failed: nothing is written
REFIT_SESSIONS = 63                 # the v13 study's cadence (long_v13_distribution.REFIT): a fit is reused until 63 sessions after its own origin, then refitted
# The first live issue (origin 2026-11-20) predates the cadence fields. It is the cadence anchor (owner resolution 23 Nov 2026: the live cadence
# starts at the first eligible live issue) and is admitted ONLY by the exact entry hashes of its four records, which later appends cannot change.
# Its fit was independently re-derived from the store as of that close (uncorrected price basis): weights, data hash and every quantile matched.
LEGACY_SEED = {
    "origin_session": "2026-11-20",
    "entry_sha256": {"D_RISK": "3b59744900b007e5ad359c6a31cbc3f6d62f348902907a3cd3c1f79569ca9ce2", "D_EWMA": "2cbb5f78dd82e15928df3c5e31c4f376ea3f92824ee8a8d96070c0ee82345312",
                     "B_POOL": "5db9140f3c7745913fe7101dad41a90584d7dc36c8d65b20ee310842b043467c", "B_HIST": "915cf815aabffd097b3a164c16ed66650a3cfc5ea5977c6e1ff70ef8fb6e6111"},
    "weights_sha256": "1be0343d3384f03d43aba66b901bac689834c52535861816e98c0cf36d7be024",
    "data_sha256": "925bc8410b95e3eb72f51fec51a4fd425a7f84039c2a011c77f12021b6f8ddd7",
}
FIT_UNVERIFIED = "FIT_PROVENANCE_UNVERIFIED"
LEDGER = "distribution-forecasts.ndjson"
OUTCOMES = "distribution-outcomes.ndjson"
UNITS = "natural-log return over the holding period (entry: open of the first session after the origin; exit: close of the 20th session after the origin); the simple return is exp(q) - 1"


def entry_open_utc(origin_date: str) -> datetime.datetime:
    """the earliest the entry open can occur: the next weekday's NSE open (03:45 UTC = 09:15 IST). A holiday only makes the real moment later, so this is conservative about calling a record prospective."""
    d = datetime.date.fromisoformat(origin_date) + datetime.timedelta(days=1)
    while d.weekday() >= 5:
        d += datetime.timedelta(days=1)
    return datetime.datetime(d.year, d.month, d.day, 3, 45, tzinfo=datetime.timezone.utc)


def exec_log_returns(close: np.ndarray, open_: np.ndarray) -> np.ndarray:
    """Y_EXEC_LOG_v1 at every origin session: log(close[t+H] / open[t+1]); NaN where either leg is missing."""
    D = close.shape[1]
    out = np.full(close.shape, np.nan)
    with np.errstate(all="ignore"):
        out[:, : max(0, D - H)] = np.log(close[:, H:] / open_[:, 1: D - H + 1])
    return np.where(np.isfinite(out), out, np.nan)


def standardised_quantiles(b: RS.Built, ylog: np.ndarray, elig: np.ndarray, params: dict, origins: list[int], decision: int) -> dict[str, list[float]]:
    """pooled empirical quantiles of Y / sigma_hat (ridge and EWMA scale) and of Y itself over the MATURED training rows of one refit."""
    zr, ze, yy = [], [], []
    for j in RS.train_origins(origins, decision):
        m = elig[:, j] & b.x_ok[:, j] & b.clean[:, j] & np.isfinite(ylog[:, j])
        if not m.any():
            continue
        fc = RS.predict_risk(params, b, elig, j)
        vr, ve = fc["RIDGE_RISK"][m], fc["EWMA"][m]
        good = np.isfinite(vr) & np.isfinite(ve) & (vr > 0) & (ve > 0)
        y = ylog[m, j][good]
        zr.append(y / np.sqrt(H * vr[good]))
        ze.append(y / np.sqrt(H * ve[good]))
        yy.append(y)
    if not yy:
        raise ValueError("no matured training rows")
    zr, ze, yy = np.concatenate(zr), np.concatenate(ze), np.concatenate(yy)
    return {"r": np.quantile(zr, QS).tolist(), "e": np.quantile(ze, QS).tolist(), "pool": np.quantile(yy, QS).tolist(), "n_rows": int(len(yy))}


def hist_quantiles(ylog: np.ndarray, rows: np.ndarray, origin: int) -> tuple[np.ndarray, np.ndarray]:
    """the stock's own trailing quantiles from matured windows only (sessions up to origin - 22, every 5th, trailing 756); returns (Q for `rows`, boolean `enough` over `rows`)."""
    cols = np.arange(max(0, origin - 22 - HIST_SPAN), origin - 22 + 1)[::-1][::HIST_STEP]
    hist = ylog[np.ix_(rows, cols)] if len(cols) else np.empty((len(rows), 0))
    enough = np.isfinite(hist).sum(1) >= HIST_MIN
    Q = np.full((len(rows), len(QS)), np.nan)
    if enough.any():
        Q[enough] = np.nanquantile(hist[enough], QS, axis=1).T
    return Q, enough


def quantiles_from(params: dict, zq: dict, b: RS.Built, elig: np.ndarray, ylog: np.ndarray, origin: int) -> dict[str, np.ndarray]:
    """(N, 5) quantiles of every model at one origin from SAVED parameters (no refit); NaN where a model cannot forecast the stock. Used by emit and by the reproduction check."""
    N = elig.shape[0]
    fc = RS.predict_risk(params, b, elig, origin)
    out = {m: np.full((N, len(QS)), np.nan) for m in MODELS}
    ok = elig[:, origin] & b.x_ok[:, origin] & np.isfinite(fc["RIDGE_RISK"]) & np.isfinite(fc["EWMA"]) & (fc["RIDGE_RISK"] > 0) & (fc["EWMA"] > 0)
    out["D_RISK"][ok] = np.sqrt(H * fc["RIDGE_RISK"][ok])[:, None] * np.array(zq["r"])[None, :]
    out["D_EWMA"][ok] = np.sqrt(H * fc["EWMA"][ok])[:, None] * np.array(zq["e"])[None, :]
    out["B_POOL"][ok] = np.array(zq["pool"])[None, :]
    rows = np.where(ok)[0]
    Q, enough = hist_quantiles(ylog, rows, origin)
    out["B_HIST"][rows[enough]] = Q[enough]
    return out


def _artifact_sha(obj: dict) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def save_artifact(journal: Path, origin_date: str, params: dict, zq: dict, fit_origin: str | None = None) -> tuple[Path, str]:
    art = {"schema": "TR_DIST_WEIGHTS_V1", "risk_params": params, "standardised_quantiles": zq, "quantile_levels": list(QS), "target": TARGET_VERSION}
    if fit_origin is not None:
        art["refit_cadence"] = {"sessions": REFIT_SESSIONS, "fit_origin_session": fit_origin}
    sha = _artifact_sha(art)
    path = journal / "artifacts" / f"dist-{origin_date}-{sha[:12]}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(json.dumps(art, sort_keys=True, separators=(",", ":")))
    return path, sha


def load_artifact(path: Path, sha256: str) -> dict:
    raw = Path(path).read_text()
    art = json.loads(raw)
    if _artifact_sha(art) != sha256:
        raise ValueError("the saved distribution weights do not match the hash recorded in the journal")
    return art


def pinball_matrix(y: np.ndarray, Q: np.ndarray) -> np.ndarray:
    """(n, 5) pinball losses of realised log returns `y` (n,) against quantiles `Q` (n, 5): the one primitive used by the per-record scorer and the confirmation endpoint."""
    d = np.asarray(y, float)[:, None] - np.asarray(Q, float)
    qs = np.array(QS)
    return np.maximum(qs * d, (qs - 1.0) * d)


def _entries(path: Path) -> list[tuple[dict, str]]:
    if not path.exists():
        return []
    return [(e["body"], e["sha256"]) for e in (json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip())]


def legacy_seed_ok(journal: Path) -> bool:
    """True only for the exact first live quartet (LEGACY_SEED) in an intact chain with its recorded fit artifact on disk."""
    from .hindcast import verify_ledger
    try:
        ok, _, _ = verify_ledger(journal / LEDGER)
        if not ok:
            return False
        got = [(b, h) for b, h in _entries(journal / LEDGER) if b.get("kind") == "DIST_PREDICTION" and b.get("candidate_version") == CANDIDATE and b.get("origin_session") == LEGACY_SEED["origin_session"]]
        if sorted((b.get("model"), h) for b, h in got) != sorted(LEGACY_SEED["entry_sha256"].items()):
            return False
        ref = got[0][0]
        if ref.get("weights_sha256") != LEGACY_SEED["weights_sha256"] or ref.get("data_sha256") != LEGACY_SEED["data_sha256"]:
            return False
        art = load_artifact(journal / "artifacts" / ref["weights_file"], LEGACY_SEED["weights_sha256"])
        return art.get("schema") == "TR_DIST_WEIGHTS_V1" and art.get("target") == TARGET_VERSION and art.get("quantile_levels") == list(QS)
    except (KeyError, OSError, ValueError, TypeError, IndexError):
        return False


def fit_plan(journal: Path, dates, origin: int) -> dict:
    """Decide, from issuance metadata only (the outcome ledger is never opened), which fit the issue at `origin` must use:
    ANCHOR (no earlier issue: fit here), RETRY (this origin already has records: reuse their fit exactly), REUSE (the latest earlier
    issue's fit is younger than REFIT_SESSIONS sessions at this origin) or REFIT (it is REFIT_SESSIONS or more sessions old).
    Anything that cannot be verified returns {"error": reason}: the caller abstains instead of silently refitting off cadence."""
    groups: dict[str, list[dict]] = {}
    for b in _read(journal / LEDGER):
        if b.get("kind") == "DIST_PREDICTION" and b.get("candidate_version") == CANDIDATE:
            groups.setdefault(b["origin_session"], []).append(b)
    for d, g in groups.items():
        models = [r.get("model") for r in g]
        if len(set(models)) != len(models) or not set(models) <= set(MODELS):
            return {"error": f"duplicate or unknown model record at {d}"}
        if len({(r.get("weights_file"), r.get("weights_sha256"), r.get("fit_origin_session")) for r in g}) != 1:
            return {"error": f"inconsistent fit references at {d}"}
    dates = list(dates)
    date = dates[origin]
    prior = sorted(d for d in groups if d <= date)
    if not prior:
        return {"error": "the journal holds distribution issues only after this origin"} if groups else {"mode": "ANCHOR"}
    last = prior[-1]
    ref = groups[last][0]
    fit = ref.get("fit_origin_session")
    try:
        if fit is None:
            if last != LEGACY_SEED["origin_session"] or not legacy_seed_ok(journal):
                return {"error": f"the issue at {last} carries no cadence provenance and is not the verified first live issue"}
            fit = last
        if fit not in dates or last not in dates:
            return {"error": "the fit or the latest issue is not on this panel's session grid"}
        fi, li = dates.index(fit), dates.index(last)
        if fi > li or li - fi >= REFIT_SESSIONS:
            return {"error": f"the issue at {last} used a fit outside the {REFIT_SESSIONS}-session cadence"}
        art = load_artifact(journal / "artifacts" / ref["weights_file"], ref["weights_sha256"])
        if art.get("schema") != "TR_DIST_WEIGHTS_V1" or art.get("target") != TARGET_VERSION or art.get("quantile_levels") != list(QS):
            return {"error": "the saved fit artifact has an incompatible schema"}
        cad = art.get("refit_cadence")
        if cad is None and fit != LEGACY_SEED["origin_session"]:
            return {"error": "the saved fit artifact has no cadence record"}
        if cad is not None and (cad.get("fit_origin_session") != fit or cad.get("sessions") != REFIT_SESSIONS):
            return {"error": "the saved fit artifact and the issuance cadence metadata disagree"}
    except (KeyError, OSError, ValueError, TypeError) as e:
        return {"error": f"the saved fit cannot be verified: {type(e).__name__}: {e}"}
    keep = {"art": art, "fit_origin": fit, "weights_file": ref["weights_file"], "weights_sha256": ref["weights_sha256"]}
    if last == date:
        return {"mode": "RETRY", **keep}
    age = origin - fi
    if age < REFIT_SESSIONS:
        return {"mode": "REUSE", **keep}
    return {"mode": "REFIT", "prior_fit_origin": fit, "sessions_since_prior_fit": age}


def emit(panel, eligible: np.ndarray, origins: list[int], journal: Path, origin: int, prereg_sha: str, now: datetime.datetime | None = None, deadline: datetime.datetime | None = None, extra: dict | None = None) -> dict:
    if origin != len(panel.dates) - 1:
        raise ValueError("a journal entry must use the LAST session in the data as its origin")
    if np.isfinite(panel.close[:, origin]).mean() < 0.5:
        raise ValueError("the last session looks like a partial bar")
    journal.mkdir(parents=True, exist_ok=True)
    led = Ledger(journal / LEDGER)
    have = {chain_key(b) for b in _read(journal / LEDGER) if b.get("kind") == "DIST_PREDICTION"}
    plan = fit_plan(journal, panel.dates, origin)                # the 63-session refit cadence, decided from issuance metadata only
    if "error" in plan:                                           # never refit off cadence to paper over an unverifiable fit: abstain, say why
        return {"origin": panel.dates[origin], "records_written": 0, "skipped_duplicates": 0, "candidate_version": CANDIDATE, "abstained": FIT_UNVERIFIED, "reason": plan["error"], "head": led.head}
    built = RS.Built(panel)
    ylog = exec_log_returns(panel.close, panel.open)
    if plan["mode"] in ("REUSE", "RETRY"):                        # parameters and standardised quantiles persist between refits; features, eligibility and own-history quantiles update at every issue
        params, zq = plan["art"]["risk_params"], plan["art"]["standardised_quantiles"]
        wname, wsha, fit_origin = plan["weights_file"], plan["weights_sha256"], plan["fit_origin"]
    else:
        try:
            params = RS.fit_risk(built, eligible, origin, origins)
            zq = standardised_quantiles(built, ylog, eligible, params, origins, origin)
        except ValueError as e:                                   # a failed dependency is an explicit abstention, never an empty or default forecast
            return {"origin": panel.dates[origin], "records_written": 0, "skipped_duplicates": 0, "candidate_version": CANDIDATE, "abstained": "TRAINING_UNAVAILABLE", "reason": str(e), "head": led.head}
        fit_origin = panel.dates[origin]
        wpath, wsha = save_artifact(journal, panel.dates[origin], params, zq, fit_origin=fit_origin)
        wname = wpath.name
    cadence = {"fit_origin_session": fit_origin, "fit_age_sessions": origin - list(panel.dates).index(fit_origin), "refit_cadence_sessions": REFIT_SESSIONS,
               "sessions_since_prior_fit": plan.get("sessions_since_prior_fit")}
    out = quantiles_from(params, zq, built, eligible, ylog, origin)
    n_elig = int(eligible[:, origin].sum())
    n_fc = int(np.isfinite(out["D_RISK"][:, 0]).sum())
    if n_fc < LR.MIN_COHORT or n_fc / max(1, n_elig) < MIN_FORECASTED_SHARE:        # a cross-section too small to carry a pooled scale, or most eligible stocks unforecastable: abstain
        return {"origin": panel.dates[origin], "records_written": 0, "skipped_duplicates": 0, "candidate_version": CANDIDATE, "abstained": "INSUFFICIENT_COVERAGE", "eligible": n_elig, "forecasted": n_fc, "head": led.head}
    now_ = now or datetime.datetime.now(datetime.timezone.utc)
    entry = entry_open_utc(panel.dates[origin])
    grade = "PROSPECTIVE_SHADOW" if now_ < entry else "SHADOW_ENTRY_KNOWN"
    dh = data_hash(panel, origin)
    wrote = skipped = 0
    for m in MODELS:
        key = chain_key({"candidate_version": CANDIDATE, "origin_session": panel.dates[origin], "model": m, "horizon": H})
        if key in have:
            skipped += 1
            continue
        keep = np.where(np.isfinite(out[m][:, 0]))[0]
        if issuance_closed(deadline):
            return {"origin": panel.dates[origin], "records_written": wrote, "skipped_duplicates": skipped, "candidate_version": CANDIDATE, "abstained": DEADLINE_PASSED, "head": led.head}
        led.append({"kind": "DIST_PREDICTION", "evidence_grade": grade, "candidate_version": CANDIDATE, "model": m, "horizon": H, "origin_session": panel.dates[origin], "information_cutoff_session": panel.dates[origin],
                    "written_utc": now_.isoformat(timespec="seconds"), "planned_entry_not_before_utc": entry.isoformat(timespec="minutes"), "prereg_sha256": prereg_sha, "data_sha256": dh, "weights_sha256": wsha, "weights_file": wname,
                    **cadence, "target_version": TARGET_VERSION, "quantile_levels": list(QS), "units": UNITS, "eligible_count": n_elig, "forecasted_count": int(len(keep)), "tickers": [panel.tickers[k] for k in keep],
                    "quantiles": [[float(f"{out[m][k, q]:.6g}") for q in range(len(QS))] for k in keep], **(extra or {})})
        wrote += 1
    return {"origin": panel.dates[origin], "records_written": wrote, "skipped_duplicates": skipped, "candidate_version": CANDIDATE, "eligible": n_elig, "forecasted": n_fc, "grade": grade,
            "fit_mode": plan["mode"], "fit_origin_session": fit_origin, "fit_age_sessions": cadence["fit_age_sessions"], "head": led.head}


def score(panel, journal: Path) -> dict:
    """append an outcome for every distribution record whose window has matured; per stock the realised log return (null with a reason when the entry or exit price is missing: suspended, ended or failed fill)."""
    outs = Ledger(journal / OUTCOMES)
    done = {b["prediction_chain_key"] for b in _read(journal / OUTCOMES) if b.get("kind") == "DIST_OUTCOME"}
    pos = {d: i for i, d in enumerate(panel.dates)}
    tick = {t: a for a, t in enumerate(panel.tickers)}
    ylog = exec_log_returns(panel.close, panel.open)
    written = pending = 0
    for b in _read(journal / LEDGER):
        if b.get("kind") != "DIST_PREDICTION":
            continue
        key = chain_key(b)
        if key in done:
            continue
        i = pos.get(b["origin_session"])
        end = None if i is None else i + H
        if end is None or end >= len(panel.dates) or np.isfinite(panel.close[:, end]).mean() < 0.5:
            pending += 1
            continue
        a = np.array([tick.get(t, -1) for t in b["tickers"]])
        Q = np.array(b["quantiles"])
        y = np.where(a >= 0, ylog[np.maximum(a, 0), i], np.nan)
        ok = np.isfinite(y)
        reason = [None if ok[k] else ("NOT_IN_PANEL" if a[k] < 0 else ("NO_ENTRY_OPEN" if not np.isfinite(panel.open[a[k], i + 1]) else "NO_EXIT_CLOSE")) for k in range(len(a))]
        pb = pinball_matrix(y[ok], Q[ok])
        outs.append({"kind": "DIST_OUTCOME", "prediction_chain_key": key, "candidate_version": b.get("candidate_version"), "model": b["model"], "horizon": b["horizon"], "origin_session": b["origin_session"],
                     "evidence_grade": b.get("evidence_grade", "UNGRADED"), "target_version": b.get("target_version", TARGET_VERSION), "n": int(ok.sum()), "n_predicted_names": len(a), "n_unresolved": int((~ok).sum()),
                     "mean_pinball": float(pb.mean()) if ok.any() else None, "cov90": float(((y[ok] >= Q[ok, 0]) & (y[ok] <= Q[ok, 4])).mean()) if ok.any() else None,
                     "cov50": float(((y[ok] >= Q[ok, 1]) & (y[ok] <= Q[ok, 3])).mean()) if ok.any() else None, "mean_width90": float((Q[ok, 4] - Q[ok, 0]).mean()) if ok.any() else None,
                     "realised_log_return": [None if not ok[k] else float(f"{y[k]:.6g}") for k in range(len(a))], "unresolved_reason": reason, "tickers": b["tickers"],
                     "scored_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")})
        written += 1
    return {"outcomes_written": written, "pending": pending, "head": outs.head}


def status(journal: Path) -> dict | None:
    """COUNTS of the candidate's own records; only strictly prospective, non-excluded records count as evidence. None when it has never been journaled.
    Performance is deliberately absent: preregistration-confirm-dist-v1.json allows ONE decision and no interim look, so loss and coverage are produced
    only by distconfirm.confirm at the registered endpoint. Counting matured outcome records reads their identity fields, never their values."""
    raw = _read(journal / LEDGER)
    preds = [b for b in raw if b.get("kind") == "DIST_PREDICTION" and b.get("candidate_version") == CANDIDATE]
    if not preds:
        return None
    scopes = exclusion_scopes(raw)
    prosp = [b for b in preds if counts_as_prospective(b, scopes)]
    by: dict[str, set] = {}
    for o in _read(journal / OUTCOMES):
        if o.get("kind") == "DIST_OUTCOME" and o.get("candidate_version") == CANDIDATE and counts_as_prospective(o, scopes):
            by.setdefault(o["origin_session"], set()).add(o.get("model"))
    last = max(preds, key=lambda b: b["origin_session"])
    return {"candidate_version": CANDIDATE, "predictions": len(preds), "predictions_prospective": len(prosp), "distinct_prospective_origins": len({b["origin_session"] for b in prosp}), "latest_origin": last["origin_session"],
            "latest_forecasted": last.get("forecasted_count"), "latest_eligible": last.get("eligible_count"), "matured_origins_prospective": sum(1 for v in by.values() if set(MODELS) <= v),
            "performance": "SEALED until the single registered decision (preregistration-confirm-dist-v1.json; distconfirm.confirm)"}


def stock_issues(journal: Path, ticker: str, limit: int = 12) -> list[dict]:
    """ISSUE-TIME fields only of ONE stock's records (newest first): the outcome ledger is never opened. `record` is the D_RISK record (else the first
    model's) whose metadata classifies the issue; `chain_key` identifies that record's outcome for the caller allowed to look (publicview)."""
    by: dict[str, dict] = {}
    for b in _read(journal / LEDGER):
        if b.get("kind") != "DIST_PREDICTION" or ticker not in (b.get("tickers") or []):
            continue
        k = b["tickers"].index(ticker)
        row = by.setdefault(b["origin_session"], {"origin_session": b["origin_session"], "written_utc": b["written_utc"], "evidence_grade": b.get("evidence_grade"), "quantiles": {}, "record": b, "chain_key": chain_key(b)})
        row["quantiles"][b["model"]] = b["quantiles"][k]
        if b["model"] == "D_RISK":
            row["record"], row["chain_key"], row["written_utc"], row["evidence_grade"] = b, chain_key(b), b["written_utc"], b.get("evidence_grade")
    return sorted(by.values(), key=lambda r: r["origin_session"], reverse=True)[:limit]


def stock_outcomes(journal: Path, ticker: str, chain_keys: list[str]) -> dict[str, dict]:
    """the scored outcome of ONE stock for the named prediction records only (called by publicview for records whose disclosure class allows it)."""
    want = set(chain_keys)
    res = {}
    for o in _read(journal / OUTCOMES):
        if o.get("kind") == "DIST_OUTCOME" and o.get("prediction_chain_key") in want and ticker in o.get("tickers", []):
            j = o["tickers"].index(ticker)
            res[o["prediction_chain_key"]] = {"realised_log_return": o["realised_log_return"][j], "unresolved_reason": o["unresolved_reason"][j], "scored_utc": o.get("scored_utc")}
    return res


def stock_history(journal: Path, ticker: str, limit: int = 12) -> list[dict]:
    """OPERATOR USE ONLY (never served): the immutable forecasts of ONE stock (newest first) with its matured outcome when one exists. Public pages use
    publicview.history, which applies the disclosure class of each issue before any outcome is read."""
    preds = [b for b in _read(journal / LEDGER) if b.get("kind") == "DIST_PREDICTION" and ticker in b["tickers"]]
    outs = {b["prediction_chain_key"]: b for b in _read(journal / OUTCOMES) if b.get("kind") == "DIST_OUTCOME" and ticker in b["tickers"]}
    by: dict[str, dict] = {}
    for b in preds:
        k = b["tickers"].index(ticker)
        row = by.setdefault(b["origin_session"], {"origin_session": b["origin_session"], "written_utc": b["written_utc"], "planned_entry_not_before_utc": b.get("planned_entry_not_before_utc"), "evidence_grade": b["evidence_grade"],
                                                  "weights_sha256": b["weights_sha256"], "data_sha256": b["data_sha256"], "target_version": b["target_version"], "timeline": b.get("timeline"), "quantiles": {}, "outcome": None})
        row["quantiles"][b["model"]] = b["quantiles"][k]
        o = outs.get(chain_key(b))
        if o is not None and row["outcome"] is None:
            j = o["tickers"].index(ticker)
            row["outcome"] = {"realised_log_return": o["realised_log_return"][j], "unresolved_reason": o["unresolved_reason"][j], "scored_utc": o["scored_utc"]}
    return sorted(by.values(), key=lambda r: r["origin_session"], reverse=True)[:limit]
