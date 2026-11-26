"""Prospective shadow journal: predictions emitted NOW from the frozen model forms, appended to a hash-chained ledger, scored LATER when their label window has matured. This is the only evidence in the study
that is genuinely out of sample, because nothing after the origin existed when the prediction was written.

Rules: one record per (origin, model, horizon) -- a second emit for the same key is refused; a prediction is never edited; an outcome is a separate record written only once close(t+1+H) exists in the panel;
the training set contains only labels matured by the origin (Study.train); the record stores the frozen-choices hash, the pre-registration hash and a hash of the data it was trained on, so the exact setup is
auditable. Nothing here trades, notifies or leaves the machine."""
from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path

import numpy as np

from . import longrun as LR
from . import modelio as MIO
from .hindcast import Ledger, spearman

MODELS = ("MOM63", "RIDGE", "ELASTICNET", "GBT", "NN3", "ENSEMBLE", "V1", "COMBO_ENS_V1")
TARGET_VERSION = "Y_CC_v1"            # adjusted close(t+1) -> close(t+1+H): the label of training, scoring and every record here. The executable simulator's target (open t+1 -> close t+H) is a different, separately versioned quantity (Y_EXEC_v1).


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l)["body"] for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def issuance_closed(deadline: datetime.datetime | None) -> bool:
    """True once the issuance deadline has passed (real clock). The weekly policy hands a deadline (next entry open minus a margin) to every emitter; each refuses to append a record after it, whatever launched it."""
    return deadline is not None and datetime.datetime.now(datetime.timezone.utc) >= deadline


DEADLINE_PASSED = "ISSUANCE_DEADLINE_PASSED"


def chain_key(b: dict) -> str:
    """identity of one forecast: (candidate version, origin, model, horizon). A record without a candidate version (the price candidates) keeps the original `origin|model|horizon` key; a versioned candidate can never collide with it."""
    base = f"{b['origin_session']}|{b['model']}|{b['horizon']}"
    c = b.get("candidate_version")
    return f"{c}|{base}" if c else base


def exclusion_scopes(raw: list[dict]) -> list[tuple[str, str | None]]:
    """(origin, candidate_version or None) of every ledger NOTE that marks records as not usable evidence (a NOTE with `"exclude": false` is informational: it records an exception or a remark and excludes nothing). A NOTE without `about_candidate_version` covers EVERY candidate at that origin (the original behaviour); with one it covers only that candidate."""
    return [(b["about_origin_session"], b.get("about_candidate_version")) for b in raw if b.get("kind") == "NOTE" and b.get("about_origin_session") and b.get("exclude", True) is not False]


def counts_as_prospective(b: dict, scopes: list[tuple[str, str | None]]) -> bool:
    """a prediction or an outcome is strictly prospective evidence only if ITS OWN grade says so and no NOTE excludes its (origin, candidate)."""
    return b.get("evidence_grade") == "PROSPECTIVE_SHADOW" and not any(o == b["origin_session"] and (c is None or c == b.get("candidate_version")) for o, c in scopes)


def data_hash(panel, origin: int) -> str:
    """Hash of the data visible at the origin (closes up to and including it), so a later re-adjustment of history is detectable."""
    h = hashlib.sha256()
    h.update(np.ascontiguousarray(np.nan_to_num(panel.close[:, : origin + 1], nan=-1.0)).tobytes())
    return h.hexdigest()


def emit(panel, feat, frozen: dict, prereg_sha: str, journal: Path, origin: int, horizons=(5, 20, 60), now: datetime.datetime | None = None, v1_scores: np.ndarray | None = None, deadline: datetime.datetime | None = None, extra: dict | None = None) -> dict:
    if origin != len(panel.dates) - 1:
        raise ValueError("a journal entry must use the LAST session in the data as its origin (an earlier origin would have its outcome already known)")
    if np.isfinite(panel.close[:, origin]).mean() < 0.5:
        raise ValueError("the last session looks like a partial bar (fewer than half of the securities have a close)")
    journal.mkdir(parents=True, exist_ok=True)
    pred = Ledger(journal / "predictions.ndjson")
    have = {chain_key(b) for b in _read(journal / "predictions.ndjson") if b.get("kind") == "PREDICTION"}
    st = LR.Study(panel, feat, "shadow", len(panel.dates))
    idx, Xr, ctx, tv = st.origin(origin)
    if len(idx) < LR.MIN_COHORT:
        raise ValueError("fewer eligible securities than the minimum cohort at this origin")
    specs = {"MOM63": {"kind": "BASELINE", "name": "MOM63"}}
    for fam in ("RIDGE", "ELASTICNET", "GBT", "NN3"):
        specs[fam] = {"kind": fam, "setting": frozen["chosen"][fam]["setting"]}
    wrote = skipped = 0
    dh = data_hash(panel, origin)
    now_ = now or datetime.datetime.now(datetime.timezone.utc)
    grade = "PROSPECTIVE_SHADOW" if now_ < _entry_close_utc(panel.dates[origin]) else "SHADOW_ENTRY_KNOWN"
    for h in horizons:
        cap: dict = {}
        sc = st.scores(specs, h, [origin], None, capture=cap)
        wsha = {name: MIO.save(journal / "artifacts", f"rank-{panel.dates[origin]}-H{h}-{name}", pred.artifact)[1] for name, pred in cap.items() if hasattr(pred, "artifact")}
        members = frozen["ensemble_members"]
        if members and all((m, origin) in sc for m in members):
            sc[("ENSEMBLE", origin)] = np.nanmean(np.stack([_rk(sc[(m, origin)]) for m in members]), axis=0)
        if v1_scores is not None:
            sc[("V1", origin)] = np.where(np.isfinite(v1_scores), v1_scores, np.nan)
            if ("ENSEMBLE", origin) in sc:
                both = np.isfinite(sc[("ENSEMBLE", origin)]) & np.isfinite(v1_scores)           # the pre-registered combination (preregistration-long-v7.json): equal-weight rank average over names both can score
                sc[("COMBO_ENS_V1", origin)] = np.nanmean(np.stack([_rk(np.where(both, sc[("ENSEMBLE", origin)], np.nan)), _rk(np.where(both, v1_scores, np.nan))]), axis=0)
        for m in MODELS:
            s = sc.get((m, origin))
            if s is None:
                continue
            key = chain_key({"origin_session": panel.dates[origin], "model": m, "horizon": h})
            if key in have:
                skipped += 1
                continue
            keep = np.where(np.isfinite(s))[0]
            if issuance_closed(deadline):
                return {"origin": panel.dates[origin], "records_written": wrote, "skipped_duplicates": skipped, "abstained": DEADLINE_PASSED, "head": pred.head}
            pred.append({"kind": "PREDICTION", "evidence_grade": grade, "model": m, "horizon": h, "origin_session": panel.dates[origin], "information_cutoff_session": panel.dates[origin],
                         "written_utc": now_.isoformat(timespec="seconds"), "frozen_sha256": frozen["sha256"], "prereg_sha256": prereg_sha, "data_sha256": dh,
                         "label": "close(t+1)->close(t+1+H), adjusted", "target_version": TARGET_VERSION, "tickers": [panel.tickers[k] for k in keep], "scores": [round(float(s[k]), 6) for k in keep],
                         **({"weights_sha256": wsha[m]} if m in wsha else {}),
                         **({"member_weights_sha256": {mm: wsha[mm] for mm in members if mm in wsha}} if m in ("ENSEMBLE", "COMBO_ENS_V1") else {}), **(extra or {})})
            wrote += 1
    return {"origin": panel.dates[origin], "records_written": wrote, "skipped_duplicates": skipped, "head": pred.head}


def _entry_close_utc(origin_date: str) -> datetime.datetime:
    """When close(t+1) happens: the next weekday's NSE close (10:00 UTC). A holiday would only make the real moment later, so this is conservative about calling a record prospective."""
    d = datetime.date.fromisoformat(origin_date) + datetime.timedelta(days=1)
    while d.weekday() >= 5:
        d += datetime.timedelta(days=1)
    return datetime.datetime(d.year, d.month, d.day, 10, 0, tzinfo=datetime.timezone.utc)


def _rk(s: np.ndarray) -> np.ndarray:
    from . import panelfeat as PF
    return PF.rank_norm_cols(s[:, None], np.isfinite(s))[:, 0]


def score_matured(panel, journal: Path) -> dict:
    """Append an outcome for every prediction whose window has matured in `panel`; never touches a prediction record."""
    outs = Ledger(journal / "outcomes.ndjson")
    done = {b["prediction_chain_key"] for b in _read(journal / "outcomes.ndjson") if b.get("kind") == "OUTCOME"}
    pos = {d: i for i, d in enumerate(panel.dates)}
    tick = {t: a for a, t in enumerate(panel.tickers)}
    written = pending = 0
    raw = _read(journal / "predictions.ndjson")
    price_driven: dict[tuple, set] = {}                                          # (candidate, origin) -> tickers whose score did not use the candidate's extra input (machine-readable informational notes)
    for n in raw:
        if n.get("kind") == "NOTE" and n.get("earnings_unmatched_tickers"):
            price_driven.setdefault((n.get("about_candidate_version"), n.get("about_origin_session")), set()).update(n["earnings_unmatched_tickers"])
    for b in raw:
        if b.get("kind") != "PREDICTION":
            continue
        key = chain_key(b)
        if key in done:
            continue
        i = pos.get(b["origin_session"])
        end = None if i is None else i + 1 + b["horizon"]
        if end is None or end >= len(panel.dates) or np.isfinite(panel.close[:, end]).mean() < 0.5:
            pending += 1
            continue
        a = np.array([tick.get(t, -1) for t in b["tickers"]])
        ok = a >= 0
        with np.errstate(invalid="ignore", divide="ignore"):
            y = panel.close[a[ok], end] / panel.close[a[ok], i + 1] - 1.0
        s = np.array(b["scores"])[ok]
        used = None                                                               # the candidate is scored on the stocks where its extra input was actually used (the registered matched-observation convention); the full universe is reported beside it
        if b.get("earnings_used_tickers") is not None:
            used = set(b["earnings_used_tickers"])
        elif price_driven.get((b.get("candidate_version"), b["origin_session"])):
            used = set(b["tickers"]) - price_driven[(b.get("candidate_version"), b["origin_session"])]
        extra = {}
        if used is not None:
            sel = np.array([t in used for t in np.array(b["tickers"])[ok]])
            extra = {"rank_ic_all_names": spearman(s, y), "n_input_used": int(sel.sum()), "n_price_driven": int((~sel).sum()), "scored_on": "names where the candidate's extra input was used"}
            s, y = s[sel], y[sel]
        outs.append({"kind": "OUTCOME", **extra, "prediction_chain_key": key, "model": b["model"], "horizon": b["horizon"], "origin_session": b["origin_session"],
                     "evidence_grade": b.get("evidence_grade", "UNGRADED"),       # inherited from the prediction: an outcome can never be more prospective than the record it scores
                     **({"candidate_version": b["candidate_version"]} if b.get("candidate_version") else {}), "target_version": b.get("target_version", TARGET_VERSION),
                     "rank_ic": spearman(s, y), "n": int(np.isfinite(y).sum()), "n_predicted_names": len(b["tickers"]), "n_unresolved": int(len(b["tickers"]) - np.isfinite(y).sum()),
                     "mean_realised_return": float(np.nanmean(y)) if np.isfinite(y).any() else None,
                     "scored_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")})
        written += 1
    return {"outcomes_written": written, "pending": pending, "head": outs.head}


def status(journal: Path) -> dict:
    """Counts of the PRICE candidates (records without a candidate version), split into strictly prospective records and those a ledger NOTE (or the SHADOW_ENTRY_KNOWN grade) marks as not strictly prospective."""
    raw = _read(journal / "predictions.ndjson")
    scopes = exclusion_scopes(raw)
    preds = [b for b in raw if b.get("kind") == "PREDICTION" and not b.get("candidate_version")]          # the PRICE candidates only: a versioned candidate (earnings, ...) has its own status and never inflates this one
    prosp = [b for b in preds if counts_as_prospective(b, scopes)]
    outs = [b for b in _read(journal / "outcomes.ndjson") if b.get("kind") == "OUTCOME" and not b.get("candidate_version")]
    pouts = [o for o in outs if counts_as_prospective(o, scopes)]
    by: dict = {}
    for o in pouts:
        if o["rank_ic"] is not None:
            by.setdefault((o["model"], o["horizon"]), []).append(o["rank_ic"])
    return {"predictions": len(preds), "predictions_prospective": len(prosp), "outcomes": len(outs), "outcomes_prospective": len(pouts), "origins": sorted({b["origin_session"] for b in preds}),
            "distinct_prospective_origins": len({b["origin_session"] for b in prosp}),
            "matured_mean_rank_ic": {f"{m}/H{h}": {"n": len(v), "mean": float(np.mean(v))} for (m, h), v in sorted(by.items())}}
