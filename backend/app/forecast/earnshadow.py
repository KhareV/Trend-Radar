"""Prospective journal of the EARNINGS candidate EARN_F38E_v1 (docs/forecasting/preregistration-long-v11-earnings.json): the frozen learners (settings from frozen-choices.json, nothing retuned) trained on F30 + eight
as-filed earnings features, matured labels only, H = 20 sessions. Same ledger discipline as shadow.py (origin must be the last session, one record per (origin, model, horizon), predictions never edited, outcomes scored
later by `shadow.score_matured`), same saved-artifact rule (weights hashed into every record). NEW candidate version: records of the price-only candidates never count for it, and these records count for nothing else.
Every record states the parser version, the hash of the exact as-filed documents that were visible at the origin and the share of eligible securities with any earnings feature. A forecast here is a cross-sectional RANK
research output, never a prediction of earnings, a surprise, a price target or advice."""
from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path

import numpy as np

from . import announce as AN
from . import delivery as DV
from . import earnings as EA
from . import modelio as MIO
from . import panelfeat as PF
from . import panelfeat_sector as PS
from .featstudy import FeatureStudy
from .hindcast import Ledger
from .shadow import DEADLINE_PASSED, TARGET_VERSION, _entry_close_utc, _read, _rk, chain_key, counts_as_prospective, data_hash, exclusion_scopes, issuance_closed

CANDIDATE = "EARN_F38E_v1"
FAMILIES = ("RIDGE", "ELASTICNET", "GBT", "NN3")
MODELS = tuple(f"EARN_{m}" for m in (*FAMILIES, "ENSEMBLE"))
H = 20
MIN_MATCHED_SHARE = 0.5      # and at least this share of the eligible stocks (coverage restored, not a handful of names)
MIN_MATCHED = 40            # the registered matching rule (preregistration-long-v11-earnings.json): an origin carries earnings information only when at least this many eligible stocks have any earnings feature
COLS = PF.FEATURES + PS.NEW_FEATURES + DV.NEW_FEATURES + EA.FEATURES
FILL_NEUTRAL = PS.NEW_FEATURES + DV.NEW_FEATURES + EA.FEATURES


def build_features(panel, feat: dict, records: list[dict], sectors: list[str], traded: np.ndarray, delivered: np.ndarray) -> tuple[dict, np.ndarray]:
    """F30 + earnings features as of every session; also the (N, D) coverage mask."""
    e, cov = EA.compute(records, panel.tickers, panel.dates)
    base = {**feat["X"], **PS.compute(panel, feat, sectors), **DV.compute(panel, traded, delivered)}
    return {**feat, "X": {**base, **e}}, cov


def prereg_hash(path: Path) -> str:
    return json.loads(Path(path).read_text())["sha256_of_body_without_hash"]


def context_rows(records: list[dict], panel, origin: int, feats: dict[str, np.ndarray]) -> dict[str, dict]:
    """per security (ticker -> facts) about the latest as-filed quarter visible at the origin: period, publication time, basis and the reported growth / margin / loss figures. DISPLAY CONTEXT ONLY (not a score, not
    a forecast); the figures come from the same point-in-time feature arrays the candidate is trained on."""
    best: dict[str, dict] = {}
    for r in records:
        if not EA.usable(r):
            continue
        s = AN.assign_session(datetime.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S"), panel.dates)
        if s is None or s > origin:
            continue
        cur = best.get(r["symbol"])
        key = (EA.month_index(r["period_end"]), r["basis"] == "CONSOLIDATED", r["publish"])
        if cur is None or key > cur["_key"]:
            best[r["symbol"]] = {"_key": key, "period_end": r["period_end"], "published": r["publish"][:10], "basis": r["basis"]}
    out: dict[str, dict] = {}
    for k, t in enumerate(panel.tickers):
        b = best.get(t[:-3] if t.endswith(".NS") else t)
        if b is None:
            continue
        num = lambda f: (None if not np.isfinite(feats[f][k, origin]) else round(float(feats[f][k, origin]), 4))     # noqa: E731
        out[t] = {"period_end": b["period_end"], "published": b["published"], "basis": b["basis"], "rev_yoy": num("e_rev_yoy"), "np_yoy": num("e_np_yoy"), "margin": num("e_margin"), "loss": num("e_loss")}
    return out


STATUSES = ("EARNINGS_USED", "NO_FILING_IN_STORE", "NO_USABLE_FILING", "NO_COMPARABLE_TOP_LINE", "RECONCILIATION_MISMATCH", "EXPIRED", "NO_FEATURE_COMPUTED")


def input_status(records: list[dict], panel, origin: int, cov: np.ndarray, eligible: np.ndarray) -> dict[str, dict]:
    """per ELIGIBLE stock, whether earnings information really entered the earnings-augmented score at this origin, and if not, why. The model emits a score for every stock because the earnings columns are neutral-filled
    when missing: for a stock that is not EARNINGS_USED that score is driven by the price, sector and delivery features alone and must never be presented as an earnings-based percentile.
    EARNINGS_USED: at least one earnings feature is finite. Otherwise: NO_FILING_IN_STORE (no record at all), NO_USABLE_FILING (records exist but none is usable: unit, quarter-column or template problems, for example insurers),
    NO_COMPARABLE_TOP_LINE (readable filing whose template has no comparable top line, for example insurers), RECONCILIATION_MISMATCH (the latest visible quarter does not reconcile with its year-to-date figures, which the registered rule blanks, often a prior-quarter restatement), EXPIRED (older than the 200-day limit),
    NO_FEATURE_COMPUTED (anything else)."""
    by: dict[str, list[dict]] = {}
    for r in records:
        by.setdefault(r["symbol"], []).append(r)
    out: dict[str, dict] = {}
    for k, t in enumerate(panel.tickers):
        if not eligible[k]:
            continue
        if cov[k]:
            out[t] = {"status": "EARNINGS_USED", "detail": None}
            continue
        rs = by.get(t[:-3] if t.endswith(".NS") else t, [])
        if not rs:
            out[t] = {"status": "NO_FILING_IN_STORE", "detail": "no filing of this security is stored (the exchange list returned none)"}
            continue
        use = []
        for r in rs:
            if not EA.usable(r):
                continue
            s = AN.assign_session(datetime.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S"), panel.dates)
            if s is not None and s <= origin:
                use.append(r)
        if not use:
            out[t] = {"status": "NO_USABLE_FILING", "detail": "filings are stored but none is usable at this origin (template without a comparable top line, unit or quarter-column problem)"}
            continue
        latest = max(use, key=lambda r: (EA.month_index(r["period_end"]), r["basis"] == "CONSOLIDATED", r["publish"]))
        same = {EA.month_index(r["period_end"]): r for r in use if r["basis"] == latest["basis"]}
        if latest["sales_key"] is None:
            out[t] = {"status": "NO_COMPARABLE_TOP_LINE", "detail": f"the latest filing ({latest['publish'][:10]}) is readable but its template has no top line comparable across quarters (for example insurers: premium income): no growth or margin feature can be computed"}
        elif EA.reconcile(same).get(EA.month_index(latest["period_end"])) == "MISMATCH":
            out[t] = {"status": "RECONCILIATION_MISMATCH", "detail": f"the quarter ended {latest['period_end']} (filed {latest['publish'][:10]}) does not reconcile with its year-to-date figures: left missing by rule"}
        elif (datetime.date.fromisoformat(panel.dates[origin]) - datetime.date.fromisoformat(latest["publish"][:10])).days > 200:
            out[t] = {"status": "EXPIRED", "detail": f"latest usable filing was published {latest['publish'][:10]}, more than 200 days before the origin"}
        else:
            out[t] = {"status": "NO_FEATURE_COMPUTED", "detail": f"latest usable filing {latest['publish'][:10]} produced no feature"}
    return out


def status(journal: Path) -> dict | None:
    """aggregate of the candidate's own records (counts, origins, matured rank IC); None when it has never been journaled."""
    preds = [b for b in _read(journal / "predictions.ndjson") if b.get("kind") == "PREDICTION" and b.get("candidate_version") == CANDIDATE]
    if not preds:
        return None
    scopes = exclusion_scopes(_read(journal / "predictions.ndjson"))
    outs = [b for b in _read(journal / "outcomes.ndjson") if b.get("kind") == "OUTCOME" and b.get("candidate_version") == CANDIDATE]
    prosp = [b for b in preds if counts_as_prospective(b, scopes)]
    pouts = [o for o in outs if counts_as_prospective(o, scopes) and o.get("rank_ic") is not None and o["model"] == "EARN_ENSEMBLE"]
    last = max(preds, key=lambda b: b["origin_session"])
    return {"candidate_version": CANDIDATE, "predictions": len(preds), "predictions_prospective": len(prosp), "distinct_prospective_origins": len({b["origin_session"] for b in prosp}), "origins": sorted({b["origin_session"] for b in preds})[-5:], "latest_origin": last["origin_session"],
            "latest_matched_share": last.get("earnings_matched_share_of_eligible"), "parser_version": last.get("parser_version"), "matured_ensemble_origins": len(pouts),
            "matured_ensemble_mean_rank_ic": (float(np.mean([o["rank_ic"] for o in pouts])) if pouts else None)}


def visible_records_sha(records: list[dict], panel, origin: int) -> str:
    """hash of the (document id, document sha256, publication session) of every usable record published at or before the origin session."""
    h = hashlib.sha256()
    rows = []
    for r in records:
        if not EA.usable(r):
            continue
        s = AN.assign_session(datetime.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S"), panel.dates)
        if s is not None and s <= origin:
            rows.append((r["seq"], r["doc_sha256"], s))
    for row in sorted(rows):
        h.update(json.dumps(row).encode())
    return h.hexdigest()


def emit(panel, feat38: dict, cov: np.ndarray, records: list[dict], frozen: dict, prereg_sha: str, journal: Path, origin: int, now: datetime.datetime | None = None,
         cols: tuple[str, ...] = COLS, fill_neutral: tuple[str, ...] = FILL_NEUTRAL, deadline: datetime.datetime | None = None, extra: dict | None = None) -> dict:
    if origin != len(panel.dates) - 1:
        raise ValueError("a journal entry must use the LAST session in the data as its origin")
    if np.isfinite(panel.close[:, origin]).mean() < 0.5:
        raise ValueError("the last session looks like a partial bar")
    journal.mkdir(parents=True, exist_ok=True)
    pred = Ledger(journal / "predictions.ndjson")
    have = {chain_key(b) for b in _read(journal / "predictions.ndjson") if b.get("kind") == "PREDICTION"}
    st = FeatureStudy(panel, feat38, "shadow", len(panel.dates), cols, fill_neutral)
    idx, _, _, _ = st.origin(origin)
    from .longrun import MIN_COHORT
    if len(idx) < MIN_COHORT:
        raise ValueError("fewer eligible securities than the minimum cohort at this origin")
    specs = {fam: {"kind": fam, "setting": frozen["chosen"][fam]["setting"]} for fam in FAMILIES}
    cap: dict = {}
    sc = st.scores(specs, H, [origin], None, capture=cap)
    wsha = {name: MIO.save(journal / "artifacts", f"earn-{panel.dates[origin]}-H{H}-{name}", pred_.artifact)[1] for name, pred_ in cap.items()}
    members = frozen["ensemble_members"]
    if members and all((m, origin) in sc for m in members):
        sc[("ENSEMBLE", origin)] = np.nanmean(np.stack([_rk(sc[(m, origin)]) for m in members]), axis=0)
    elig = feat38["eligible"][:, origin]
    matched_n = int((cov[:, origin] & elig).sum())
    matched = float(matched_n / max(1, int(elig.sum())))
    if matched_n < MIN_MATCHED or matched < MIN_MATCHED_SHARE:                        # no earnings information at this origin: the candidate would only repeat the price baseline, so NOTHING is written (an explicit abstention, never a record that looks like an earnings forecast)
        return {"origin": panel.dates[origin], "records_written": 0, "skipped_duplicates": 0, "candidate_version": CANDIDATE, "matched_share": matched, "matched_count": matched_n, "abstained": "INSUFFICIENT_EARNINGS_COVERAGE",
                "head": pred.head, "_ensemble_scores": None}
    now_ = now or datetime.datetime.now(datetime.timezone.utc)
    grade = "PROSPECTIVE_SHADOW" if now_ < _entry_close_utc(panel.dates[origin]) else "SHADOW_ENTRY_KNOWN"
    wrote = skipped = 0
    for fam in (*FAMILIES, "ENSEMBLE"):
        s = sc.get((fam, origin))
        if s is None:
            continue
        model = f"EARN_{fam}"
        if chain_key({"candidate_version": CANDIDATE, "origin_session": panel.dates[origin], "model": model, "horizon": H}) in have:
            skipped += 1
            continue
        keep = np.where(np.isfinite(s))[0]
        if issuance_closed(deadline):
            return {"origin": panel.dates[origin], "records_written": wrote, "skipped_duplicates": skipped, "candidate_version": CANDIDATE, "abstained": DEADLINE_PASSED, "head": pred.head, "_ensemble_scores": None}
        pred.append({"kind": "PREDICTION", "evidence_grade": grade, "candidate_version": CANDIDATE, "model": model, "horizon": H, "origin_session": panel.dates[origin], "information_cutoff_session": panel.dates[origin],
                     "written_utc": now_.isoformat(timespec="seconds"), "frozen_sha256": frozen["sha256"], "prereg_sha256": prereg_sha, "data_sha256": data_hash(panel, origin),
                     "parser_version": EA.PARSER_VERSION, "earnings_documents_sha256": visible_records_sha(records, panel, origin), "feature_columns_sha256": hashlib.sha256(json.dumps(list(cols)).encode()).hexdigest(),
                     "earnings_matched_share_of_eligible": round(matched, 4), "earnings_matched_count": matched_n, "earnings_used_tickers": [panel.tickers[k] for k in keep if cov[k, origin]], "label": "close(t+1)->close(t+1+H), adjusted", "target_version": TARGET_VERSION, "tickers": [panel.tickers[k] for k in keep], "scores": [round(float(s[k]), 6) for k in keep],
                     **({"weights_sha256": wsha[fam]} if fam in wsha else {}), **({"member_weights_sha256": {m: wsha[m] for m in members if m in wsha}} if fam == "ENSEMBLE" else {}), **(extra or {})})
        wrote += 1
    return {"origin": panel.dates[origin], "records_written": wrote, "skipped_duplicates": skipped, "candidate_version": CANDIDATE, "matched_share": matched, "matched_count": matched_n, "head": pred.head,
            "_ensemble_scores": sc.get(("ENSEMBLE", origin)), "_matched_mask": cov[:, origin] & elig}
