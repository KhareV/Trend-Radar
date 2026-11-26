"""Forecast status for the pinned generation: what is, and is not, honestly available. Read-only; computes from the saved history only."""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path

from app.scans import orchestrator  # noqa: F401  (keeps the import graph explicit: forecasts are built from published generations)
from app.serving import legacy_view as LV

from .evaluation import evaluate_signal, mom, sufficiency
from app.scans.sessions import phantom_dates

from .targets import HORIZON_TEXT, HORIZONS, WARMUP_SESSIONS, build_panel

SCHEMA = "TR_FORECAST_STATUS_V1"
STOCK_SCHEMA = "TR_STOCK_FORECAST_V2"          # V2 (2026-11-24): public projection (publicview), per-head clocks, tri-state range verification
CURRENT_MAX_BYTES = 2_000_000          # the full research ranking (every eligible stock) is read for the per-stock view
_cache: dict = {}


def status(store=None) -> dict:
    store = store or LV.configured_store()
    pin, manifest, items, published = LV._pinned(store)
    key = (pin.scan_run_id, pin.manifest_digest, _mtimes())
    if _cache.get("k") == key:
        return _cache["v"]
    panel = build_panel({i["legacy_ticker"]: (i["legacy_v1"] or {}).get("chart") for i in items if i.get("legacy_v1")})
    names = sum(1 for t in panel.closes if any(c is not None for c in panel.closes[t]))
    horizons = []
    for hid, h in HORIZONS.items():
        suff = sufficiency(len(panel.dates), names, h)
        horizons.append({"id": hid, "sessions": h, "definition": f"universe-relative return over {HORIZON_TEXT[hid]}: from the next session's open after the decision close to the close of session +{h}",
                         "forecast_state": "NO_VALID_FORECAST", "reasons": suff["reasons"] or ["no model has been estimated, validated and registered for this horizon"], "history_sessions": suff["sessions"],
                         "required_sessions": suff["required_sessions"]})
    exploratory = []
    if len(panel.dates) > 90:
        for hid in ("H5", "H20"):
            for sig in (mom(63), mom(126, 21)):
                first = 126 + 1
                exploratory.append(evaluate_signal(panel, sig, hid, first))
    result = {
        "schema": SCHEMA, "view": "FORECAST_STATUS", "generation": {"scan_run_id": pin.scan_run_id, "manifest_sha256": pin.manifest_digest, "session_date": manifest["session_date"]},
        "price_basis": "provider-adjusted OHLC (the original fetcher used auto_adjust=True); returns on this basis are return labels where the provider adjusts splits and dividends; other corporate actions are not adjusted (windows crossing an overnight move above 35% are left out); it is not exchange quote history",
        "comparisons": {"count": len(exploratory), "adjustment": "none: every row is one of this many comparisons; none is corrected for multiple testing"},
        "history": {"aligned_sessions": len(panel.dates), "holiday_sessions_removed": len(phantom_dates(((i["legacy_v1"] or {}).get("chart") or {}).get("candles", []) for i in items if i.get("legacy_v1"))), "securities": names, "first_session": panel.dates[0] if panel.dates else None, "last_session": panel.dates[-1] if panel.dates else None},
        "horizons": horizons,
        "baseline": {"model": "legacy_v1 composite (frozen ten-factor score)", "role": "permanent benchmark", "meaning": "a historical technical ranking, not a forecast and not a calibrated expected return",
                     "as_of_evaluable": False, "why": f"its features need about {WARMUP_SESSIONS} sessions of lookback at every historical date, and only the {len(panel.dates)} saved sessions exist: it cannot be recomputed as-of past dates"},
        "exploratory": exploratory,
        "data_requirements": ["at least 3 years (about 800 sessions for a 60-day horizon) of adjusted daily history for the full universe (provider history depth)", "historical index membership and delisted securities (survivorship)",
                              "index history for benchmark-relative outcomes", "point-in-time fundamentals only if fundamentals are used as features"],
        "hindcast": _hindcast_summary(),
        "long_study": _long_summary(),
        "research_ranking": _research_ranking(),
        "shadow": _shadow_status(),
        "risk_shadow": _risk_shadow_status(),
        "earnings_candidate": _earnings_candidate(),
        "context_studies": _context_studies(),
        "freshness": _freshness(),
        "prediction_log": {"enabled": False, "genuine_forward_records": 0, "note": "disabled until the owner approves recording real forward predictions; nothing is recorded"},
    }
    _cache["k"], _cache["v"] = key, result
    return result


_STR_MAX = 600
_STATES = ("INSUFFICIENT_HISTORY", "RESEARCH_ONLY", "NOT_EVALUABLE", "NO_VALID_FORECAST")


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) != float("inf") else None


def _txt(x):
    return x[:_STR_MAX] if isinstance(x, str) else None


def _reject_constant(name):
    raise ValueError(name)


def _mtimes() -> tuple:
    out = []
    for env in ("TR_HINDCAST_SUMMARY", "TR_LONG_SUMMARY", "TR_FORECAST_CURRENT", "TR_SHADOW_JOURNAL", "TR_SYNC_STATUS", "TR_CONTEXT_STUDIES", "TR_FED_EVENTS", "TR_REPLAY_SUMMARY", "TR_REPLAY_EXAMPLE"):
        p = os.getenv(env)
        try:
            out.append(Path(p).stat().st_mtime_ns if p else None)
        except OSError:
            out.append(None)
    return tuple(out)


def _hindcast_file(env: str = "TR_HINDCAST_SUMMARY", max_bytes: int = 200_000) -> Path | None:
    p = os.getenv(env)
    if not p:
        return None
    try:
        path = Path(p)
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            return None
        st = path.stat()
        if st.st_size > max_bytes or st.st_uid != os.getuid():
            return None
        return path
    except OSError:
        return None


def _hindcast_summary() -> dict | None:
    """Aggregate hindcast summary written by tools/personal/hindcast_run.py (env TR_HINDCAST_SUMMARY). The READER enforces 'aggregates only': the dict is rebuilt from an allow-list with type and length
    checks, so an extra key (a ticker, a score), NaN, deep nesting or a hostile string never reaches the browser or the copilot. Anything malformed means no hindcast section; it never breaks the status."""
    path = _hindcast_file()
    if path is None:
        return None
    try:
        d = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
        if not isinstance(d, dict) or d.get("schema") != "TR_HINDCAST_SUMMARY_V1":
            return None
        hz = {}
        for hid in ("H5", "H20", "H60"):
            h = (d.get("horizons") or {}).get(hid)
            if not isinstance(h, dict):
                continue
            tb = h.get("track_b") if isinstance(h.get("track_b"), dict) else None
            freq = (tb or {}).get("mean_predicted_vs_realised_frequency")
            hz[hid] = {"state": _txt(h.get("state")), "reason": _txt(h.get("reason")), "origins": int(_num(h.get("origins")) or 0), "effective_blocks": None if _num(h.get("effective_blocks")) is None else int(h["effective_blocks"]),
                       "mean_cohort": _num(h.get("mean_cohort")),
                       "models": [{"model": _txt(m.get("model")), "mean_rank_ic": _num(m.get("mean_rank_ic")), "hac_t": _num(m.get("hac_t")), "p_thinned_median": _num(m.get("p_thinned_median")), "holm_p": _num(m.get("holm_p"))}
                                  for m in (h.get("models") or [])[:20] if isinstance(m, dict)],
                       "track_b": None if tb is None else {"brier_skill_vs_base_rate": _num(tb.get("brier_skill_vs_base_rate")), "state": _txt(tb.get("state")),
                                                           "mean_predicted_vs_realised_frequency": {"predicted": _num(freq.get("predicted")), "realised": _num(freq.get("realised"))} if isinstance(freq, dict) else None}}
        ov = d.get("overall") if isinstance(d.get("overall"), dict) else {}
        ec = d.get("economics") if isinstance(d.get("economics"), dict) else {}
        return {"schema": "TR_HINDCAST_SUMMARY_V1", "evidence_grade": _txt(d.get("evidence_grade")), "universe": _txt(d.get("universe")), "sessions": int(_num(d.get("sessions")) or 0), "securities": int(_num(d.get("securities")) or 0),
                "first_session": _txt(d.get("first_session")), "last_session": _txt(d.get("last_session")), "locked_test": _txt(d.get("locked_test")), "benchmark": _txt(d.get("benchmark")),
                "overall": {"track_a": _txt(ov.get("track_a")), "track_b": _txt(ov.get("track_b")), "reason": _txt(ov.get("reason"))}, "family_size": int(_num(d.get("family_size")) or 0), "horizons": hz,
                "preregistration_sha256": _txt(d.get("preregistration_sha256")), "economics": {"state": _txt(ec.get("state")), "periods": None if _num(ec.get("periods")) is None else int(ec["periods"]), "note": _txt(ec.get("note"))}}
    except Exception:       # noqa: BLE001  (RecursionError, ValueError for NaN, OSError, bad types: all mean 'no hindcast section')
        return None


def _read_env_json(env: str, schema: str, max_bytes: int = 200_000) -> dict | None:
    path = _hindcast_file(env, max_bytes)
    if path is None:
        return None
    try:
        d = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except Exception:       # noqa: BLE001
        return None
    return d if isinstance(d, dict) and d.get("schema") == schema else None


def _long_summary() -> dict | None:
    """Aggregate of the pre-registered long-history study (tools/personal/long_report.py). Rebuilt from an allow-list; per-security data never appears."""
    d = _read_env_json("TR_LONG_SUMMARY", "TR_LONG_SUMMARY_V1")
    if d is None:
        return None
    try:
        stages = {}
        for st in ("locked", "exposed"):
            s_ = (d.get("stages") or {}).get(st)
            if not isinstance(s_, dict):
                continue
            hz = {}
            for hid in ("H5", "H20", "H60"):
                h = (s_.get("horizons") or {}).get(hid)
                if isinstance(h, dict):
                    hz[hid] = {"origins": int(_num(h.get("origins")) or 0), "first": _txt(h.get("first")), "last": _txt(h.get("last")),
                               "models": [{k: (_txt(m.get(k)) if k == "model" else _num(m.get(k))) for k in ("model", "mean_ic", "p_conservative", "blocks", "uplift_vs_v1", "uplift_p")} for m in (h.get("models") or [])[:20] if isinstance(m, dict)]}
            tb = s_.get("track_b") if isinstance(s_.get("track_b"), dict) else None
            stages[st] = {"horizons": hz, "track_b": None if tb is None else {k: _num(tb.get(k)) for k in ("brier_skill_boosted", "brier_skill_logistic", "calibration_slope")}}
        ver = {str(k)[:30]: {"verdict": _txt((v or {}).get("verdict")), "failed": [_txt(x) for x in ((v or {}).get("failed") or [])[:6]]} for k, v in list((d.get("verdicts") or {}).items())[:12] if isinstance(v, dict)}
        ph = d.get("posthoc") if isinstance(d.get("posthoc"), dict) else None
        post = None if ph is None else {k: _num(ph.get(k)) for k in ("ridge_ic_all_features", "ridge_ic_without_liquidity_feature", "ridge_p_without_liquidity_feature", "random_ic_p99", "ew_survivor_universe_gross", "nsei_price_index_same_periods")}
        return {"schema": "TR_LONG_SUMMARY_V1", "evidence_grade": _txt(d.get("evidence_grade")), "universe": _txt(d.get("universe")), "frozen_utc": _txt(d.get("frozen_utc")), "stages": stages, "verdicts": ver, "posthoc": post, "extension": _extension(d.get("extension"))}
    except Exception:       # noqa: BLE001
        return None


def _extension(e) -> dict | None:
    """Allow-list of the extension study (long walk-forward by universe, zero-shot pretrained models, combinations)."""
    if not isinstance(e, dict):
        return None
    try:
        lw = {str(k)[:20]: {kk: _num(v.get(kk)) for kk in ("ensemble_ic", "v1_ic", "uplift", "uplift_p", "uplift_pre", "uplift_selection", "uplift_post", "ensemble_ic_without_liquidity")} for k, v in list((e.get("long_walk_forward") or {}).items())[:6] if isinstance(v, dict)}
        pre = {str(per)[:12]: {str(s)[:30]: {"ic": _num(v.get("ic")), "p": _num(v.get("p"))} for s, v in list(d.items())[:12] if isinstance(v, dict)} for per, d in list((e.get("pretrained") or {}).items())[:4] if isinstance(d, dict)}
        cb = {str(per)[:12]: {str(s)[:80]: {"ic": _num(v.get("ic")), "uplift": _num(v.get("uplift")), "uplift_p": _num(v.get("uplift_p"))} for s, v in list(d.items())[:12] if isinstance(v, dict)} for per, d in list((e.get("combos") or {}).items())[:4] if isinstance(d, dict)}
        ver = {str(k)[:20]: {"verdict": _txt((v or {}).get("verdict")), "failed": [_txt(x) for x in ((v or {}).get("failed") or [])[:6]]} for k, v in list((e.get("verdicts") or {}).items())[:8] if isinstance(v, dict)}
        st = e.get("studies") if isinstance(e.get("studies"), dict) else None
        studies = None
        if st is not None:
            studies = {"family_size": int(_num(st.get("family_size")) or 0), "tests_completed": int(_num(st.get("tests_completed")) or 0),
                       "rows": [{"study": _txt(r.get("study"))[:40] if _txt(r.get("study")) else None, "universe": _txt(r.get("universe")), "signal": _txt(r.get("signal"))[:40] if _txt(r.get("signal")) else None, "ic": _num(r.get("ic")), "uplift": _num(r.get("uplift")),
                                 "p": _num(r.get("p")), "holm_p": _num(r.get("holm_p")), "years_positive": _num(r.get("years_positive"))} for r in (st.get("rows") or [])[:160] if isinstance(r, dict)],
                       "verdicts": {str(k)[:40]: {"verdict": _txt((v or {}).get("verdict")), "failed": [_txt(x) for x in ((v or {}).get("failed") or [])[:6]]} for k, v in list((st.get("verdicts") or {}).items())[:40] if isinstance(v, dict)}}
        return {"first": _txt(e.get("first")), "last": _txt(e.get("last")), "long_walk_forward": lw, "pretrained": pre, "combos": cb, "verdicts": ver, "studies": studies}
    except Exception:       # noqa: BLE001
        return None


def _research_ranking() -> dict | None:
    """The engine's current cross-sectional RANK (research only). Percentiles only: no return number, no probability, no price target."""
    d = _read_env_json("TR_FORECAST_CURRENT", "TR_FORECAST_CURRENT_V1", CURRENT_MAX_BYTES)
    if d is None:
        return None
    try:
        rows = [{"ticker": _txt(r.get("ticker")), "combo_pct": _num(r.get("combo_pct")), "risk_pct": _num(r.get("risk_pct")), "ensemble_pct": _num(r.get("ensemble_pct")), "v1_pct": _num(r.get("v1_pct")), "v1_score": _num(r.get("v1_score")), "earn_pct": _num(r.get("earn_pct")), "earn_status": _txt(r.get("earn_status")), "earnings_context": _earn_ctx(r.get("earnings_context")), "models_agreeing_top_quintile": int(_num(r.get("models_agreeing_top_quintile")) or 0)}
                for r in (d.get("rows") or [])[:30] if isinstance(r, dict)]
        return {"schema": "TR_FORECAST_CURRENT_V1", "status": "RESEARCH_ONLY", "evidence_grade": _txt(d.get("evidence_grade")), "origin_session": _txt(d.get("origin_session")), "meaning": _txt(d.get("meaning")),
                "eligible_count": int(_num(d.get("eligible_count")) or 0), "rank_correlation_with_v1": _num(d.get("rank_correlation_with_v1")), "risk_note": _txt(d.get("risk_note")), "earnings_note": _txt(d.get("earnings_note")), "earnings_input": _earn_input(d.get("earnings_input")), "rows": rows}
    except Exception:       # noqa: BLE001
        return None


def _earn_ctx(c) -> dict | None:
    """facts about the latest as-filed quarter of one security (display only): allow-listed, typed, length-limited."""
    if not isinstance(c, dict):
        return None
    return {"period_end": _txt(c.get("period_end")), "published": _txt(c.get("published")), "basis": _txt(c.get("basis")), "rev_yoy": _num(c.get("rev_yoy")), "np_yoy": _num(c.get("np_yoy")), "margin": _num(c.get("margin")), "loss": _num(c.get("loss"))}


def _earnings_candidate() -> dict | None:
    """aggregate state of the EXPERIMENTAL earnings candidate journal (own candidate version; counts, origins, matched coverage, matured rank IC). No per-stock value, no return number."""
    p = os.getenv("TR_SHADOW_JOURNAL")
    if not p or not Path(p).is_absolute() or not Path(p).is_dir():
        return None
    try:
        from . import earnshadow
        s = earnshadow.status(Path(p))
        if s is None:
            return None
        return {"candidate_version": _txt(s["candidate_version"]), "status": "EXPERIMENTAL", "predictions": int(s["predictions"]), "predictions_prospective": int(s["predictions_prospective"]), "origins": [str(x)[:12] for x in s["origins"]],
                "latest_origin": _txt(s["latest_origin"]), "latest_matched_share": _num(s["latest_matched_share"]), "parser_version": _txt(s["parser_version"]), "matured_ensemble_origins": int(s["matured_ensemble_origins"]),
                "matured_ensemble_mean_rank_ic": _num(s["matured_ensemble_mean_rank_ic"])}
    except Exception:       # noqa: BLE001
        return None


def _context_studies() -> dict | None:
    """Historical CONTEXT studies (announcements, scheduled macro news, as-filed earnings): mechanical verdicts and a few headline numbers, written by tools/personal/context_report.py. Strictly separated from validated forecasts
    and from prospective evidence: every row carries its evidence grade."""
    d = _read_env_json("TR_CONTEXT_STUDIES", "TR_CONTEXT_STUDIES_V1")
    if d is None:
        return None
    try:
        rows = []
        for r in (d.get("studies") or [])[:10]:
            if not isinstance(r, dict):
                continue
            rows.append({"id": _txt(r.get("id")), "title": _txt(r.get("title")), "target": _txt(r.get("target")), "verdict": _txt(r.get("verdict")), "evidence_grade": _txt(r.get("evidence_grade")), "prereg_sha256": _txt(r.get("prereg_sha256")),
                         "headline": [{"label": _txt(h.get("label")), "value": _txt(h.get("value"))} for h in (r.get("headline") or [])[:8] if isinstance(h, dict)], "note": _txt(r.get("note"))})
        return {"schema": "TR_CONTEXT_STUDIES_V1", "generated_utc": _txt(d.get("generated_utc")), "rows": rows, "separation_note": _txt(d.get("separation_note"))}
    except Exception:       # noqa: BLE001
        return None


def _risk_shadow_status() -> dict | None:
    """Aggregate state of the EXPERIMENTAL risk-forecast journal (counts, matured origins, mean QLIKE advantage over the baselines). No per-stock value, no return number."""
    p = os.getenv("TR_SHADOW_JOURNAL")
    if not p or not Path(p).is_absolute() or not Path(p).is_dir():
        return None
    try:
        from . import riskshadow
        s = riskshadow.status(Path(p))

        def d(x):
            return None if not x else {"n": int(x["n"]), "mean_qlike_advantage": _num(x["mean_qlike_advantage"])}
        return {"predictions": int(s["predictions"]), "predictions_prospective": int(s["predictions_prospective"]), "outcomes": int(s["outcomes"]), "outcomes_prospective": int(s["outcomes_prospective"]),
                "matured_origins_prospective": int(s["matured_origins_prospective"]), "ridge_vs_har": d(s["ridge_vs_har"]), "ridge_vs_ewma": d(s["ridge_vs_ewma"]), "ridge_vs_naive": d(s["ridge_vs_naive"])}
    except Exception:       # noqa: BLE001
        return None


def _now():
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc)


def _freshness() -> dict | None:
    """Which inputs of the forecast are fresh (docs/forecasting/final-plan/DATA_REFRESH_AND_ANNOUNCEMENTS_PLAN.md). Allow-listed fields only; a missing or damaged status file reads as UNKNOWN for every input, so the page can never present a
    forecast as fully refreshed because a file was lost."""
    p = os.getenv("TR_SYNC_STATUS")
    if not p or not Path(p).is_absolute():
        return None
    from . import refresh_plan, syncstatus
    from . import tradingcal
    st = syncstatus.apply_freshness(syncstatus.read(Path(p)), _now(), tradingcal.load_default())
    summary = refresh_plan.summarize(st)
    return {"schema": syncstatus.SCHEMA, "updated_utc": st["updated_utc"], "steps": st["steps"], "default_ranking_fresh": summary["default_ranking_fresh"], "research_ranking_fresh": summary["research_ranking_fresh"],
            "stale_optional_inputs": summary["stale_optional_inputs"], "fully_refreshed": summary["fully_refreshed"]}


def _replay_status(origin: str | None) -> dict | None:
    """can the forecast of this origin be rebuilt from retained inputs? (replaystatus.py); None when no journal is configured."""
    p = os.getenv("TR_SHADOW_JOURNAL")
    if not origin or not p or not Path(p).is_absolute() or not Path(p).is_dir():
        return None
    try:
        from . import replaystatus
        r = replaystatus.for_origin(Path(p), origin)
        return {"status": _txt(r.get("status")), "detail": _txt(r.get("detail")), "manifest_sha256": _txt(r.get("manifest_sha256"))}
    except Exception:       # noqa: BLE001
        return None


def _shadow_status() -> dict | None:
    """Counts and matured RankIC of the prospective journal (aggregate only)."""
    p = os.getenv("TR_SHADOW_JOURNAL")
    if not p or not Path(p).is_absolute() or not Path(p).is_dir():
        return None
    try:
        from . import shadow
        s = shadow.status(Path(p))
        from . import replaystatus
        rs = replaystatus.summary(Path(p))
        return {"replay_status_by_origin": {"counts": rs["counts"], "origins": rs["origins"]}, "predictions": int(s["predictions"]), "predictions_prospective": int(s["predictions_prospective"]), "outcomes": int(s["outcomes"]), "outcomes_prospective": int(s["outcomes_prospective"]), "origins": [str(x)[:12] for x in s["origins"][-5:]],
                "matured_mean_rank_ic": {str(k)[:24]: {"n": int(v["n"]), "mean": _num(v["mean"])} for k, v in list(s["matured_mean_rank_ic"].items())[:20]}}
    except Exception:       # noqa: BLE001
        return None


# ---- one named stock: ranking percentile, return distribution, forecast history and the evidence behind them ---------------------------------------------------------------------------------------------------
_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9&\-]{0,19}(\.NS)?$")
_DIST_LEVELS = ("5%", "25%", "50%", "75%", "95%")


def _pct(q) -> list | None:
    """natural-log return quantiles -> simple-return percentages (exp(q) - 1); None unless all five are finite."""
    try:
        v = [float(x) for x in q]
    except (TypeError, ValueError):
        return None
    return [round((math.exp(x) - 1.0) * 100.0, 2) for x in v] if len(v) == 5 and all(math.isfinite(x) and abs(x) < 20 for x in v) else None


def _study_row(rows, study_id: str) -> dict | None:
    for r in rows or []:
        if r.get("id") == study_id:
            return {"id": r["id"], "title": r["title"], "verdict": r["verdict"], "evidence_grade": r["evidence_grade"], "prereg_sha256": r["prereg_sha256"], "headline": r["headline"][:6], "note": r["note"]}
    return None


def _policy_event() -> dict | None:
    """the latest official rate-change event WITH content (context only: not an input of any displayed forecast). Allow-listed; the file is the local copy of the central bank's own table (policyevents.py)."""
    d = _read_env_json("TR_FED_EVENTS", "TR_FED_RATE_EVENTS_V1", 400_000)
    if d is None:
        return None
    try:
        ev = [e for e in (d.get("events") or []) if isinstance(e, dict) and _num(e.get("change_bp")) is not None and _txt(e.get("effective_date"))]
        if not ev:
            return None
        e = max(ev, key=lambda x: x["effective_date"])
        return {"source": "US Federal Reserve, official table of federal funds target-rate changes", "source_url": _txt(d.get("source")), "effective_date": _txt(e.get("effective_date")), "announcement_date": _txt(e.get("announcement_date")),
                "announcement_quality": _txt(e.get("announcement_quality")), "change_bp": _num(e.get("change_bp")), "range_low": _num(e.get("range_low")), "range_high": _num(e.get("range_high")), "units": "basis points; ranges in percent",
                "released_about": "14:00 US Eastern on the announcement date (standard practice for scheduled meetings)", "first_seen_locally_utc": _txt(d.get("first_seen_utc")), "last_checked_utc": _txt(d.get("last_checked_utc")),
                "label": "An announced change, not a surprise; shown as context only and not an input of the range or the ranking"}
    except Exception:       # noqa: BLE001
        return None


def _timeline_view(latest, origin) -> dict | None:
    """the five moments of the latest distribution record, allow-listed: origin close, data cutoff, candidate freeze, issuance, first executable entry (backend/app/forecast/timeline.py)."""
    if not latest or not origin:
        return None
    try:
        from . import timeline as TL
        from . import tradingcal
        v = TL.issuance_view(latest.get("timeline"), origin, latest["written_utc"], tradingcal.load_default())
        cut = v.get("data_cutoff_utc") or {}
        return {"origin_close_ist": _txt(v.get("origin_close_ist")), "data_cutoff_utc": {"prices_last_fetch_utc": _txt(cut.get("prices_last_fetch_utc")), "filings_last_fetch_utc": _txt(cut.get("filings_last_fetch_utc"))},
                "candidate_frozen_utc": _txt(v.get("candidate_frozen_utc")), "pipeline_amendments_utc": [{"id": _txt(a.get("id")), "registered_utc": _txt(a.get("registered_utc"))} for a in (v.get("pipeline_amendments_utc") or [])[:5] if isinstance(a, dict)],
                "issued_ist": _txt(v.get("issued_ist")), "issued_hours_before_entry": _num(v.get("issued_hours_before_entry")), "first_entry_open_ist": _txt(v.get("first_entry_open_ist")), "first_entry_open_basis": _txt(v.get("first_entry_open_basis")),
                "recorded_in_record": bool(v.get("recorded_in_record")), "not_recorded": [_txt(x) for x in (v.get("not_recorded") or [])[:4]]}
    except Exception:       # noqa: BLE001
        return None


def _earn_input(x) -> dict | None:
    """aggregate of the earnings-input status over the eligible stocks of the latest origin (counts only)."""
    if not isinstance(x, dict):
        return None
    bs = x.get("by_status") if isinstance(x.get("by_status"), dict) else {}
    return {"eligible": int(_num(x.get("eligible")) or 0), "used": int(_num(x.get("used")) or 0), "by_status": {str(k)[:40]: int(_num(v) or 0) for k, v in list(bs.items())[:10]}}


def _ctx_age(c, origin) -> int | None:
    """days between the publication of the stock's latest stored as-filed quarter and the forecast origin (None when either is unknown); the earnings features expire after 200 days."""
    import datetime as _dt
    try:
        return (_dt.date.fromisoformat(str(origin)[:10]) - _dt.date.fromisoformat(str(c["published"])[:10])).days
    except (KeyError, TypeError, ValueError):
        return None


def research_universe() -> dict | None:
    """every stock in the current research ranking (ticker and percentiles only), so a user can find any eligible NSE stock; None when the ranking file is missing or damaged."""
    d = _read_env_json("TR_FORECAST_CURRENT", "TR_FORECAST_CURRENT_V1", CURRENT_MAX_BYTES)
    if d is None:
        return None
    rows = [{"ticker": _txt(r.get("ticker")), "combo_pct": _num(r.get("combo_pct")), "risk_pct": _num(r.get("risk_pct"))} for r in (d.get("rows") or [])[:2000] if isinstance(r, dict) and _txt(r.get("ticker"))]
    return {"schema": "TR_FORECAST_UNIVERSE_V1", "origin_session": _txt(d.get("origin_session")), "eligible_count": len(rows), "rows": rows}


def _clean_tree(x, depth: int = 0):
    """rebuild a stored replay record from primitives only: bounded depth, size and string length; NaN, objects and anything else never reach the browser."""
    if depth > 6:
        return None
    if isinstance(x, bool) or x is None:
        return x
    if isinstance(x, (int, float)):
        return _num(x)
    if isinstance(x, str):
        return x[:900]
    if isinstance(x, (list, tuple)):
        return [_clean_tree(v, depth + 1) for v in list(x)[:40]]
    if isinstance(x, dict):
        return {str(k)[:80]: _clean_tree(v, depth + 1) for k, v in list(x.items())[:60]}
    return None


def _replay_view(ticker: str) -> dict | None:
    """HISTORICAL REPLAY of the as-filed earnings features inside a simple return model (tools/personal/replay_earnings.py, preregistration-long-v18): the aggregate over all eligible origins is shown on every stock page;
    the dated example only on its own stock. Everything is labelled historical; none of it is a forecast, a prospective record or a confirmation."""
    s = _read_env_json("TR_REPLAY_SUMMARY", "TR_REPLAY_SUMMARY_V1", 400_000)
    if s is None:
        return None
    ex = _read_env_json("TR_REPLAY_EXAMPLE", "TR_REPLAY_EXAMPLE_V1", 200_000)
    if ex:                                                                   # an example can only come from before the first live origin of the sealed stream (audit review finding 7)
        import datetime as _d
        try:
            if _d.date.fromisoformat(str(ex.get("origin_session"))[:10]) >= _d.date(2026, 11, 20):
                ex = None
        except ValueError:
            pass
    out = {"aggregate": _clean_tree(s), "example_ticker": _txt(ex.get("ticker")) if ex else None, "example_origin": _txt(ex.get("origin_session")) if ex else None, "example": None}
    if ex and _txt(ex.get("ticker")) == ticker:
        out["example"] = _clean_tree(ex)
    return out


def _price_data_note(ticker: str) -> dict | None:
    """for a security whose earlier journal records were built on a price series with a verified price-basis defect: which version those records used and what the deterministic frozen-v1 score would have been on the corrected series (shadow/price-data-versions.json, written outside the journal's hash chain)."""
    p = os.getenv("TR_SHADOW_JOURNAL")
    if not p:
        return None
    d = None
    try:
        fn = Path(p) / "price-data-versions.json"
        if fn.is_file() and fn.stat().st_size <= 600_000 and fn.stat().st_uid == os.getuid():
            d = json.loads(fn.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except Exception:       # noqa: BLE001
        return None
    if not isinstance(d, dict) or d.get("schema") != "TR_PRICE_DATA_VERSIONS_V1":
        return None
    aff = (d.get("affected_securities") or {}).get(ticker)
    if not isinstance(aff, dict):
        return None
    recs = [r for r in (d.get("records") or []) if isinstance(r, dict) and ((r.get("affected_securities") or {}).get(ticker) or {}).get("in_record")]
    aid = {o: v.get(ticker) for o, v in (d.get("interpretation_aid") or {}).items() if isinstance(v, dict) and isinstance(v.get(ticker), dict)}
    return _clean_tree({"break_session": aff.get("break_session"), "ratio": aff.get("ratio"), "what": aff.get("what"), "records_in_journal": len(recs), "price_data_version": "UNCORRECTED_PROVIDER_SERIES", "versions": d.get("versions"), "how_to_read": d.get("how_to_read"),
                        "frozen_v1_by_origin": {o: {"recorded_basis_uncorrected": v.get("frozen_v1_composite_uncorrected"), "with_corrected_series": v.get("frozen_v1_composite_with_sidecar")} for o, v in aid.items()}})


def _norm_ticker(ticker: str) -> str:
    t = (ticker or "").strip().upper()
    if not _TICKER.match(t):
        raise ValueError("invalid ticker")
    return t if t.endswith(".NS") else t + ".NS"


def operations(now=None) -> dict:
    """the operational receipt (opsreceipt.build) from the configured journal, scheduler log and refresh status; absolute paths only."""
    from . import opsreceipt
    def env_path(name):
        p = os.getenv(name)
        return Path(p) if p and Path(p).is_absolute() else None
    j = env_path("TR_SHADOW_JOURNAL")
    return opsreceipt.build(j if j and j.is_dir() else None, env_path("TR_SCHEDULER_LOG"), env_path("TR_SYNC_STATUS"), now or _now())


def stock_context(ticker: str) -> dict:
    """measured inputs, recent exchange announcements and the anonymous insider summary of ONE stock (app.forecast.stockcontext; built by
    tools/personal/stock_context.py). Context only: none of it is a forecast. UNAVAILABLE when the file or the stock is absent."""
    from . import stockcontext as SC
    t = _norm_ticker(ticker)
    p = os.getenv("TR_STOCK_CONTEXT")
    row = SC.read(Path(p), t) if p else None
    if row is None:
        return {"schema": "TR_STOCK_CONTEXT_VIEW_V1", "ticker": t, "state": "UNAVAILABLE", "reason": "no measured-input file for this stock on this machine (run ./trendradar refresh, or tools/personal/stock_context.py)"}
    return {"schema": "TR_STOCK_CONTEXT_VIEW_V1", "ticker": t, "state": "AVAILABLE", **row}


def stock_price_history(ticker: str) -> dict:
    """the stock's full daily history from the local research store, provider-adjusted with the exchange-verified price-basis corrections the research
    uses (longhist.load_symbol): what the long chart ranges show. UNAVAILABLE when the store or the stock is absent."""
    from .longhist import load_symbol
    t = _norm_ticker(ticker)
    p = os.getenv("TR_PRICE_STORE")
    one = load_symbol(Path(p), t) if p and Path(p).is_dir() else None
    if one is None or one.first_valid[0] < 0:
        return {"schema": "TR_PRICE_HISTORY_V1", "ticker": t, "state": "UNAVAILABLE", "bars": []}
    k = int(one.first_valid[0])
    r2 = lambda x: None if not math.isfinite(x) else round(float(x), 4)                     # noqa: E731
    bars = [{"time": one.dates[i], "open": r2(one.open[0, i]), "high": r2(one.high[0, i]), "low": r2(one.low[0, i]), "close": r2(one.close[0, i]),
             "volume": None if not math.isfinite(one.volume[0, i]) else int(one.volume[0, i])} for i in range(k, len(one.dates)) if math.isfinite(one.close[0, i])]
    return {"schema": "TR_PRICE_HISTORY_V1", "ticker": t, "state": "AVAILABLE", "first_session": bars[0]["time"], "last_session": bars[-1]["time"], "bars": bars,
            "basis": "provider-adjusted daily bars of the local research store with exchange-verified price-basis corrections (the prices the research used); not live prices"}


def stock_forecast(ticker: str, now=None) -> dict:
    """What the research workstation can honestly say about ONE stock: its ranking percentile (a rank, not an expected return), the experimental return DISTRIBUTION for the stated entry and exit (quantiles in percent), the immutable
    older forecasts, and the evidence behind each. Every state is explicit: AVAILABLE, EXPIRED (every head's exit has passed), NOT_IN_RESEARCH_UNIVERSE, UNAVAILABLE (a dependency is missing).
    Everything about issued return-range records passes through publicview (the single public projection): outcomes of the registered confirmation
    study stay sealed until its receipt, the range is shown only under a verified AVAILABLE drift state, and each head carries its own clock."""
    from . import publicview as PV
    from . import tradingcal as TC
    t = _norm_ticker(ticker)
    now = now or _now()
    cal = TC.load_default() or TC.WEEKDAY_ONLY
    cur = _read_env_json("TR_FORECAST_CURRENT", "TR_FORECAST_CURRENT_V1", CURRENT_MAX_BYTES)
    jp = os.getenv("TR_SHADOW_JOURNAL")
    journal = Path(jp) if jp and Path(jp).is_absolute() and Path(jp).is_dir() else None
    hist_out: list[dict] = []
    latest = None
    dcount = pstat = None
    receipt = PV.receipt_scope(journal, now)
    rstate = None
    if journal is not None:                                       # each part fails on its own: an unreadable ledger of one kind never rewrites the others
        from . import distshadow, shadow
        try:
            issues = distshadow.stock_issues(journal, t, 1)
            latest = issues[0] if issues else None
        except Exception:       # noqa: BLE001
            latest = None
        rstate = PV.range_state(journal, now) if latest is not None else None
        try:
            hist_out = PV.history(journal, t, now, 8, receipt=receipt, cal=cal, range_ok=bool(rstate and rstate["state"] == "AVAILABLE"))
        except Exception:       # noqa: BLE001
            hist_out = []
        try:
            dcount = PV.issue_counts(journal, now, cal=cal)
        except Exception:       # noqa: BLE001
            dcount = None
        try:
            pstat = shadow.status(journal)
        except Exception:       # noqa: BLE001
            pstat = None
    row = next((r for r in (cur.get("rows") or []) if isinstance(r, dict) and r.get("ticker") == t), None) if cur else None
    studies = None
    cs = _context_studies()
    if cs:
        studies = cs["rows"]
    reasons: list[str] = []
    origin = _txt(cur.get("origin_session")) if cur else None
    dist_origin = latest["origin_session"] if latest else None
    heads = {"ranking": PV.head(origin, now, cal=cal) if row is not None else None, "distribution": PV.head(dist_origin, now, cal=cal)}
    present = [h for h in heads.values() if h]
    if cur is None and latest is None:
        state = "UNAVAILABLE"
        reasons.append("no research ranking or distribution journal is available on this machine (run ./trendradar refresh)")
    elif row is None and latest is None:
        state = "NOT_IN_RESEARCH_UNIVERSE"
        reasons.append("this stock was not among the securities eligible for the research ranking at the latest origin (not in the configured universe, too little history, or failed the eligibility rules)")
    elif present and all(h["lifecycle"] == "EXPIRED" for h in present):
        state = "EXPIRED"
        newest = max(h["origin_session"] for h in present)
        reasons.append(f"the latest forecast is from origin {newest}: its exit date has passed (the close of the 20th exchange session) for every forecast head. Run ./trendradar refresh for a new origin")
    else:
        state = "AVAILABLE"
    if heads["ranking"] and heads["distribution"] and heads["ranking"]["origin_session"] != heads["distribution"]["origin_session"]:
        reasons.append(f"the ranking is from origin {heads['ranking']['origin_session']} and the return range from origin {heads['distribution']['origin_session']}: each has its own entry, exit and expiry below")
    ref = heads["distribution"] or heads["ranking"] or PV.head(origin, now, cal=cal)
    ref_origin = ref["origin_session"] if ref else None
    dist = None
    if latest is not None and latest["quantiles"].get("D_RISK"):
        q = latest["quantiles"]
        pr, ph = _pct(q["D_RISK"]), _pct(q.get("B_HIST") or [])
        if pr and not ph:
            reasons.append("this stock has too little history (fewer than 60 usable 20-session windows in the last 3 years) for the own-history comparison; only the risk-scaled range is shown")
        if pr and rstate["state"] == "AVAILABLE":
            dist = {"status": "EXPERIMENTAL", "model": "D_RISK", "target": _txt(latest["record"].get("target_version")), "quantile_levels": list(_DIST_LEVELS), "return_percent": pr, "interval90_percent": [pr[0], pr[4]], "interval50_percent": [pr[1], pr[3]],
                    "history_baseline_percent": ph, "evidence_grade": _txt(latest.get("evidence_grade")), "weights_sha256": _txt(latest["record"].get("weights_sha256")), "data_sha256": _txt(latest["record"].get("data_sha256")),
                    "origin_session": dist_origin, "lifecycle": heads["distribution"]["lifecycle"] if heads["distribution"] else None,
                    "units": "percent return over the holding period, from the open of the first session after the origin to the close of the 20th session after it",
                    "median_note": "The middle quantile is the distribution's centre, not a supported expected-return forecast: it was not better than predicting zero change in the historical test"}
        elif pr:
            reasons.append(rstate["reason"])
    elif state in ("AVAILABLE", "EXPIRED"):
        reasons.append("no return distribution was journaled for this stock at the latest origin (not enough history for the baseline or the risk model)")
    ranking = None
    if row is not None:
        ranking = {"status": "RESEARCH_ONLY", "combo_pct": _num(row.get("combo_pct")), "ensemble_pct": _num(row.get("ensemble_pct")), "v1_pct": _num(row.get("v1_pct")), "risk_pct": _num(row.get("risk_pct")),
                   "earnings_context": _earn_ctx(row.get("earnings_context")), "earnings_context_age_days": _ctx_age(row.get("earnings_context"), origin), "earnings_input": {"status": _txt(row.get("earn_status")), "detail": _txt(row.get("earn_status_detail")), "aggregate": _earn_input(cur.get("earnings_input")) if cur else None}, "origin_session": origin, "eligible_count": int(_num(cur.get("eligible_count")) or 0),
                   "lifecycle": heads["ranking"]["lifecycle"] if heads["ranking"] else None,
                   "meaning": "a percentile of this stock among the eligible stocks (100 = ranked best): not an expected return, not a probability and not a price target"}
    on_cal = bool(ref and ref["calendar_basis"] == "EXCHANGE_CALENDAR")
    exit_rule = ("close of the 20th exchange session after the origin (NSE trading-holiday calendar)" if on_cal
                 else "close of the 20th session after the origin (about: the stored exchange calendar does not cover this window, so a holiday can make it later)")
    fresh = None
    try:
        fr = _freshness()
        fresh = None if fr is None else {"updated_utc": fr["updated_utc"], "fully_refreshed": fr["fully_refreshed"], "stale_optional_inputs": fr["stale_optional_inputs"]}
    except Exception:       # noqa: BLE001
        fresh = {"updated_utc": None, "fully_refreshed": None, "stale_optional_inputs": None, "state": "UNKNOWN"}
    return {"schema": STOCK_SCHEMA, "ticker": t, "state": state, "reasons": reasons,
            "projection": {"schema": PV.SCHEMA, "confirmation_receipt": "PRESENT" if receipt else "ABSENT", "range_state": rstate,
                           "outcome_policy": "outcomes of the registered return-range study stay sealed until its single confirmation decision; development rehearsals are labelled historical. The sealing is presentational: this page does not compute or show any outcome, hit or coverage, but daily prices are public, so it is not information-theoretic blinding"},
            "heads": heads, "feed_freshness": fresh,
            "as_of": {"replay_status": _replay_status(ref_origin), "timeline": _timeline_view(latest["record"] if latest else None, ref_origin), "origin_session": ref_origin, "forecast_created_utc": _txt(latest["written_utc"]) if latest else None,
                      "input_age_days": ref["age_days"] if ref else None, "horizon_sessions": 20, "entry_not_before": ref["entry_session"] if ref else None, "exit_about": ref["exit_session"] if ref else None,
                      "entry_rule": "open of the first session after the origin", "exit_rule": exit_rule, "exit_planned": ref["exit_session"] if ref else None,
                      "session_calendar": {"basis": ref["calendar_basis"], "holidays_in_window": ref["holidays_in_window"]} if ref else None, "method_version": "DIST_RISK_v1 / frozen ranking models",
                      "eligible_count": int(_num(cur.get("eligible_count")) or 0) if cur else None, "distribution_forecasted_count": int(dcount["latest_forecasted"]) if dcount and dcount.get("latest_forecasted") is not None else None},
            "ranking": ranking, "distribution": dist, "history": hist_out, "context_event": _policy_event(), "replay": _replay_view(t), "price_data": _price_data_note(t),
            "evidence": {"distribution_study": _study_row(studies, "distribution_v13"), "ranking_study": _study_row(studies, "topselect_v12"),
                         "prospective": {"price_journal": None if not pstat else {"predictions_prospective": int(pstat["predictions_prospective"]), "distinct_prospective_origins": int(pstat.get("distinct_prospective_origins", 0)), "outcomes_prospective": int(pstat["outcomes_prospective"])},
                                         "distribution_journal": None if not dcount else {"predictions_prospective": int(dcount["predictions_prospective"]), "distinct_prospective_origins": int(dcount["distinct_prospective_origins"]),
                                                                                          "windows_ended_prospective": int(dcount["windows_ended_prospective"]), "performance": dcount["performance"]}},
                         "validated": False, "label": "No forecast of this workstation is validated: historical tests are exploratory and prospective records have not matured."},
            "not_claims": ["not an expected return", "not a probability that the stock rises", "not a price target", "not advice"]}
