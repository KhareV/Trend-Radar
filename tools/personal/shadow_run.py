#!/usr/bin/env python3
"""Prospective shadow journal CLI (local files only).

  emit   : train the FROZEN model forms on labels matured by the latest completed session and append hash-chained predictions for that origin (refuses duplicates), then write the aggregate
           `forecast-current.json` the Forecasts page reads (research ranking, NOT a forecast).
  score  : append outcomes for predictions whose window has matured in the current store.
  status : counts and matured RankIC so far.
The frozen choices come from a long-run directory (--run); their hash and the pre-registration hash are stored in every record."""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402
from app.forecast import longrun as LR        # noqa: E402
from app.forecast import panelfeat as PF      # noqa: E402
from app.forecast import shadow as SH         # noqa: E402
from app.forecast.hindcast import spearman    # noqa: E402
from app.forecast.longhist import load_store  # noqa: E402

BASE = trhome.research()                # fail-closed single root (trhome.py)
JOURNAL = BASE / "shadow"


def frozen_of(run: Path) -> dict:
    fr = json.loads((run / "frozen-choices.json").read_text())
    body = {k: v for k, v in fr.items() if k != "sha256"}
    if LR.sha_of(body) != fr["sha256"]:
        raise SystemExit("frozen-choices.json does not verify")
    return fr


def current_file(panel, feat, frozen, origin: int, v1_scores) -> dict:
    st = LR.Study(panel, feat, "shadow", len(panel.dates))
    idx, Xr, ctx, tv = st.origin(origin)
    specs = {fam: {"kind": fam, "setting": frozen["chosen"][fam]["setting"]} for fam in ("RIDGE", "ELASTICNET", "GBT", "NN3")}
    sc = st.scores(specs, 20, [origin], None)
    parts = {m: PF.rank_norm_cols(sc[(m, origin)][:, None], np.isfinite(sc[(m, origin)]))[:, 0] for m in frozen["ensemble_members"]}
    ens = np.nanmean(np.stack(list(parts.values())), axis=0)
    v1r = PF.rank_norm_cols(v1_scores[:, None], np.isfinite(v1_scores))[:, 0]
    pct = lambda r: np.where(np.isfinite(r), 100 * (r + 0.5), np.nan)      # noqa: E731
    both = np.isfinite(ens) & np.isfinite(v1r)
    cr = PF.rank_norm_cols(np.nanmean(np.stack([np.where(both, ens, np.nan), np.where(both, v1r, np.nan)]), axis=0)[:, None], both)[:, 0]       # pre-registered equal-weight rank average of the ensemble and v1 (preregistration-long-v7.json)
    rows = []
    for a in np.where(np.isfinite(ens))[0]:
        rows.append({"ticker": panel.tickers[a], "combo_pct": None if not np.isfinite(cr[a]) else round(float(pct(cr)[a]), 1), "ensemble_pct": round(float(pct(ens)[a]), 1), "v1_pct": None if not np.isfinite(v1r[a]) else round(float(pct(v1r)[a]), 1), "v1_score": None if not np.isfinite(v1_scores[a]) else round(float(v1_scores[a]), 2),
                     "models_agreeing_top_quintile": int(sum(1 for m in parts.values() if np.isfinite(m[a]) and m[a] > 0.3))})
    rows.sort(key=lambda r: -(r["combo_pct"] if r["combo_pct"] is not None else -1.0))
    agree = float(spearman(ens, np.where(np.isfinite(v1r), v1r, np.nan)) or 0.0)
    return {"schema": "TR_FORECAST_CURRENT_V1", "status": "RESEARCH_ONLY", "evidence_grade": "PROSPECTIVE_SHADOW (predictions are journaled; no outcome has matured yet)", "origin_session": panel.dates[origin],
            "horizon_sessions": 20, "meaning": "cross-sectional RANK of expected 20-session return among eligible stocks, as of the origin close; not a price target, not a probability that a stock rises, not advice",
            "ensemble_members": frozen["ensemble_members"], "frozen_sha256": frozen["sha256"], "eligible_count": int(len(rows)), "rank_correlation_with_v1": agree, "rows": rows}


PARSER_AMENDMENTS = {"e2-2026-11-22": "preregistration-long-v15-amendment-1.json"}        # a registered change of the earnings pipeline after the candidate's own registration (v11)


def timeline_extra(origin_date: str, prereg: str | None = None, frozen_utc: str | None = None, parser_version: str | None = None) -> dict:
    """the moments a record can know at issuance (backend/app/forecast/timeline.py): origin close, first executable entry open, the data cutoff (last retrieval of the price store and of the filing documents), the candidate
    freeze and any registered later change of its pipeline. Stored in every NEW record; older records are shown with what can be derived."""
    from app.forecast import timeline as TL
    from app.forecast import tradingcal as TC
    docs = ROOT / "docs/forecasting"
    cutoff = {"prices_last_fetch_utc": TL.latest_fetch(BASE / "history-max" / "manifest.ndjson"), "filings_last_fetch_utc": TL.latest_fetch(BASE / "nse-results-docs" / "manifest.ndjson")}
    frozen = frozen_utc or (TL.registered_utc(docs / prereg) if prereg else None)
    amend = []
    if parser_version in PARSER_AMENDMENTS:
        amend = [{"id": PARSER_AMENDMENTS[parser_version], "registered_utc": TL.registered_utc(docs / PARSER_AMENDMENTS[parser_version]), "change": f"pipeline parser {parser_version}"}]
    from app.forecast import pricebasis as PB
    return {"timeline": TL.build(origin_date, TC.load_default(), cutoff, frozen, amend), **PB.version(BASE / "history-max")}          # every NEW record states which price-data version it was built on


def issue_deadline() -> "datetime.datetime | None":
    """the issuance deadline handed over by the weekly scheduler (TR_ISSUE_DEADLINE_UTC, ISO with offset): every emitter refuses to append after it. Absent = no deadline (manual use)."""
    v = os.environ.get("TR_ISSUE_DEADLINE_UTC")
    try:
        return datetime.datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


def coverage_gate_open(path: Path | None = None) -> bool:
    """the registered gate for current earnings output (tools/personal/integrated_coverage.py): false when the coverage file is missing, unreadable or says closed."""
    try:
        return bool(json.loads((path or BASE / "earnings" / "integrated-coverage.json").read_text())["gate"]["open"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


class Sources:
    """the inputs of the weekly emit that live OUTSIDE the price panel: filing versions, delivery arrays, sector labels and the registered coverage gate. `live_sources` reads the working files; `snapshot_sources` (reproduction) reads only a retained snapshot."""

    def __init__(self, records, traded, deliv, sectors, gate_open):
        self.records, self.traded, self.deliv, self.sectors, self.gate_open = records, traded, deliv, sectors, gate_open


def live_sources(p) -> "Sources | None":
    import gzip

    from app.data.universe import load_universe
    from app.forecast import delivery as DV
    fn = BASE / "earnings" / "records.json.gz"
    if not fn.exists():
        return None
    records = json.loads(gzip.decompress(fn.read_bytes()))
    sec = {u.ticker: u.sector for u in load_universe()}
    traded, deliv = DV.load_arrays(BASE / "nse-mto", p.dates, p.tickers)
    return Sources(records, traded, deliv, [sec.get(t, "Unknown") for t in p.tickers], coverage_gate_open())


def emit_earnings(p, feat, fr, origin, deadline=None, journal=None, src: "Sources | None" = None, now=None, extra_for=None):
    """journal the earnings candidate when parsed records exist; returns the emit summary (with the ensemble scores and display context) or None. Never raises into the main emit: a failure is reported, the other journals stand."""
    from app.forecast import earnshadow as ES
    journal = journal or JOURNAL
    extra_for = extra_for or timeline_extra
    if src is None:
        src = live_sources(p)
    if src is None:
        return None
    try:
        records = src.records
        feat38, cov = ES.build_features(p, feat, records, src.sectors, src.traded, src.deliv)
        if src.gate_open:
            res = ES.emit(p, feat38, cov, records, fr, ES.prereg_hash(ROOT / "docs/forecasting/preregistration-long-v11-earnings.json"), journal, origin, now=now, deadline=deadline, extra=extra_for(p.dates[origin], prereg="preregistration-long-v11-earnings.json", parser_version=ES.EA.PARSER_VERSION))
        else:                                                     # CURRENT earnings output stays closed until the measured coverage gate (integrated_coverage.py) is open: nothing is written, the reason is explicit
            res = {"origin": p.dates[origin], "records_written": 0, "skipped_duplicates": 0, "candidate_version": ES.CANDIDATE, "abstained": "COVERAGE_GATE_CLOSED", "_ensemble_scores": None}
        res["_context"] = ES.context_rows(records, p, origin, feat38["X"])
        res["_status"] = ES.input_status(records, p, origin, cov[:, origin], feat38["eligible"][:, origin])
        return res
    except Exception as e:                                        # noqa: BLE001
        print("earnings candidate NOT journaled:", type(e).__name__, e, file=sys.stderr)
        return {"error": f"{type(e).__name__}: {e}"}


def emit_all(p, feat, fr, journal: Path, src: "Sources | None", origin: int, v1_now, prereg: str, deadline=None, now=None, extra_for=None) -> dict:
    """the whole weekly emit (price, risk, distribution and earnings candidates and the display file) into `journal`, from the given panel, features and sources. The normal command and the offline reproduction run THIS function."""
    extra_for = extra_for or timeline_extra
    from app.forecast import riskshadow as RS
    res = SH.emit(p, feat, fr, prereg, journal, origin, v1_scores=v1_now, now=now, deadline=deadline, extra=extra_for(p.dates[origin], frozen_utc=fr.get("frozen_utc")))
    cur = current_file(p, feat, fr, origin, v1_now)
    risk_origins = [i for i in LR.Study(p, feat, "shadow", len(p.dates)).origins if p.dates[i] >= "2012-01-01"]
    risk_prereg = RS.prereg_hash(ROOT / "docs/forecasting/preregistration-long-v9.json")
    rres = RS.emit(p, feat["eligible"], risk_origins, journal, origin, risk_prereg, now=now, deadline=deadline, extra=extra_for(p.dates[origin], prereg="preregistration-long-v9.json"))
    rpct = RS.risk_percentile(RS.forecast(RS.Built(p), feat["eligible"], origin, risk_origins))
    byt = {t: (None if not np.isfinite(rpct[k]) else round(float(rpct[k]), 1)) for k, t in enumerate(p.tickers)}
    for row in cur["rows"]:
        row["risk_pct"] = byt.get(row["ticker"])
    cur["risk_note"] = "risk_pct: percentile (100 = highest) of the EXPERIMENTAL forecast of the next 20 sessions' variance; a risk measure, not a return forecast; not validated"
    res = {**res, "risk": {"records_written": rres["records_written"], "skipped_duplicates": rres["skipped_duplicates"]}}
    try:                                                          # EXPERIMENTAL named-stock return distribution (preregistration-long-v13-distribution.json), journaled under candidate DIST_RISK_v1; a failure is reported, the other journals stand
        from app.forecast import distshadow as DSH
        dres = DSH.emit(p, feat["eligible"], risk_origins, journal, origin, RS.prereg_hash(ROOT / "docs/forecasting/preregistration-long-v13-distribution.json"), now=now, deadline=deadline, extra=extra_for(p.dates[origin], prereg="preregistration-confirm-dist-v1.json"))
        res = {**res, "distribution": {k: v for k, v in dres.items() if k != "head"}}
    except Exception as e:                                        # noqa: BLE001
        print("distribution candidate NOT journaled:", type(e).__name__, e, file=sys.stderr)
        res = {**res, "distribution": {"error": f"{type(e).__name__}: {e}"}}
    earn = emit_earnings(p, feat, fr, origin, deadline, journal=journal, src=src, now=now, extra_for=extra_for)                     # EXPERIMENTAL candidate EARN_F38E_v1 (preregistration-long-v11-earnings.json), journaled under its own version
    if earn is not None:
        ens = earn.pop("_ensemble_scores", None)
        ctx = earn.pop("_context", {})
        status = earn.pop("_status", {})
        earn.pop("_matched_mask", None)
        if ens is not None:
            er = PF.rank_norm_cols(ens[:, None], np.isfinite(ens))[:, 0]
            ep = {t: (None if not np.isfinite(er[k]) else round(float(100 * (er[k] + 0.5)), 1)) for k, t in enumerate(p.tickers)}
            for row in cur["rows"]:
                st = status.get(row["ticker"], {})
                # the model emits a score for EVERY eligible stock (earnings columns neutral-filled); it is shown as an earnings-based percentile only where earnings information was actually used
                row["earn_pct"] = ep.get(row["ticker"]) if st.get("status") == "EARNINGS_USED" else None
        if status:
            import collections
            for row in cur["rows"]:
                row["earn_status"] = (status.get(row["ticker"]) or {}).get("status")
                row["earn_status_detail"] = (status.get(row["ticker"]) or {}).get("detail")
            n_el = len(status)
            cur["earnings_input"] = {"origin_session": cur.get("origin_session"), "eligible": n_el, "used": sum(1 for v in status.values() if v["status"] == "EARNINGS_USED"),
                                     "by_status": dict(collections.Counter(v["status"] for v in status.values()))}
        for row in cur["rows"]:
            row["earnings_context"] = ctx.get(row["ticker"])
        cur["earnings_note"] = "earn_pct: percentile of the EXPERIMENTAL earnings-augmented ranking (candidate EARN_F38E_v1); earnings_context: facts from the latest as-filed quarter (display only, not part of the default score); neither is validated"
        res = {**res, "earnings": {k: v for k, v in earn.items() if k != "head"}}
    txt = json.dumps(cur, indent=1, allow_nan=False)
    (journal / "forecast-current.json").write_text(txt)
    (journal / "displays").mkdir(parents=True, exist_ok=True)                       # the displayed values of EVERY origin are kept (the 'current' file is overwritten by the next origin)
    keep = journal / "displays" / f"forecast-{p.dates[origin]}.json"
    if not keep.exists():
        keep.write_text(txt)
    parts = [res, res.get("risk", {}), res.get("distribution", {}), res.get("earnings", {})]
    res["deadline_passed"] = any(isinstance(x, dict) and x.get("abstained") == "ISSUANCE_DEADLINE_PASSED" for x in parts)
    return res


def cut_panel(p, date: str):
    """the panel as it stood at the close of `date` (research / reproduction use: an earlier origin of the same store)."""
    import dataclasses
    i = p.dates.index(date)
    return dataclasses.replace(p, dates=tuple(p.dates[: i + 1]), open=p.open[:, : i + 1].copy(), high=p.high[:, : i + 1].copy(), low=p.low[:, : i + 1].copy(), close=p.close[:, : i + 1].copy(), raw_close=p.raw_close[:, : i + 1].copy(),
                               volume=p.volume[:, : i + 1].copy(), bench=p.bench[: i + 1].copy(), bench500=p.bench500[: i + 1].copy(), first_valid=np.where(p.first_valid <= i, p.first_valid, -1))


CODE_PATTERNS = ("backend/app/forecast/*.py", "backend/app/data/universe.py", "tools/personal/shadow_run.py", "tools/personal/long_run.py")
DOCS = ("preregistration-long.json", "preregistration-long-v9.json", "preregistration-long-v11-earnings.json", "preregistration-long-v13-distribution.json", "preregistration-confirm-dist-v1.json", "preregistration-long-v15-amendment-1.json")


def provider_actions(store_dir: Path, p) -> dict:
    """the provider's dividend and split columns per security (sparse), exactly as stored in its files."""
    import gzip

    import pandas as pd
    out = {}
    for t in p.tickers:
        fn = store_dir / f"{t}.csv.gz"
        acts = {"dividends": [], "splits": []}
        try:
            with gzip.open(fn, "rt", encoding="utf-8") as fh:
                df = pd.read_csv(fh, index_col=0, parse_dates=True)
            df = df[~df.index.duplicated(keep="last")]
            for col, key in (("Dividends", "dividends"), ("Stock Splits", "splits")):
                if col in df.columns:
                    sr = df[col].fillna(0.0)
                    acts[key] = [[d.strftime("%Y-%m-%d"), float(v)] for d, v in sr[sr != 0].items()]
        except (OSError, ValueError):
            acts["unreadable"] = True
        out[t] = acts
    return out


def feature_config() -> dict:
    """every simple module-level constant of the feature, model and journal code (names in capitals), so the configuration behind a score is retained."""
    import importlib
    cfg = {}
    for m in ("panelfeat", "panelfeat_sector", "delivery", "earnings", "longrun", "riskshadow", "distshadow", "shadow", "earnshadow", "v1_asof", "riskfeat"):
        try:
            mod = importlib.import_module(f"app.forecast.{m}")
        except ImportError:
            continue
        cfg[m] = {k: (list(v) if isinstance(v, tuple) else v) for k, v in vars(mod).items() if k.isupper() and isinstance(v, (int, float, str, tuple, list, bool)) and not k.startswith("_")}
    return cfg


def environment() -> dict:
    """the interpreter and library versions behind a retrained model (retraining is deterministic only for the same versions)."""
    import importlib
    out = {"python": sys.version.split()[0]}
    for m in ("numpy", "scipy", "sklearn", "pandas"):
        try:
            out[m] = importlib.import_module(m).__version__
        except ImportError:
            out[m] = None
    return out


def snapshot_origin(journal: Path, p, feat, fr, origin: int, src, store_dir: Path) -> tuple[str, dict]:
    """retain the inputs behind this origin's hashes in `<journal>/inputs` (content-addressed; unchanged bytes are shared with earlier origins) and return (manifest sha256, incremental disk cost)."""
    import hashlib

    from app.forecast import inputstore as IS
    from app.forecast import pricebasis as PB
    store = IS.Store(journal / "inputs")
    blobs = {"panel": IS.snapshot_panel(store, p, origin)}
    if src is not None:
        blobs["traded"] = IS.snapshot_matrix(store, src.traded, p.dates, origin)
        blobs["deliv"] = IS.snapshot_matrix(store, src.deliv, p.dates, origin)
        blobs["records"] = IS.snapshot_records(store, src.records, p.dates[origin])
        blobs["sectors"] = store.put_json(list(src.sectors))
    blobs["eligible"] = store.put(IS.array_bytes(np.asarray(feat["eligible"][:, origin], dtype=np.uint8)))
    blobs["config"] = store.put_json(feature_config())
    blobs["frozen"] = store.put_json(fr)
    blobs["provider_actions"] = {t: store.put_json(a) for t, a in provider_actions(store_dir, p).items()}
    sc = store_dir / PB.SIDECAR
    blobs["price_basis_sidecar"] = store.put(sc.read_bytes()) if sc.is_file() else None
    code = IS.code_snapshot(store, ROOT, CODE_PATTERNS)
    blobs["code"] = code["files"]
    hashes = {"data_sha256": SH.data_hash(p, origin), "frozen_sha256": fr["sha256"], "code_sha256": code["code_sha256"], "price_basis": PB.version(store_dir), "environment": environment(), "gate_open": bool(src.gate_open) if src is not None else None,
              "docs": {d: hashlib.sha256((ROOT / "docs/forecasting" / d).read_bytes()).hexdigest() for d in DOCS if (ROOT / "docs/forecasting" / d).exists()}}
    sha = IS.put_manifest(store, {"origin_session": p.dates[origin], "origin_index": origin, "blobs": blobs, "hashes": hashes, "created_utc": IS.utc_now()})
    cost = IS.disk_cost(store)
    with (journal / "inputs" / "manifests.ndjson").open("a") as f:
        f.write(json.dumps({"origin_session": p.dates[origin], "manifest_sha256": sha, **cost}) + "\n")
    return sha, cost


def snapshot_sources(store, man: dict, p) -> "Sources | None":
    from app.forecast import inputstore as IS
    b = man["blobs"]
    if "records" not in b:
        return None
    n = len(p.dates)
    return Sources(IS.rebuild_records(store, b["records"]), IS.rebuild_matrix(store, b["traded"], n), IS.rebuild_matrix(store, b["deliv"], n), store.get_json(b["sectors"]), bool(man["hashes"]["gate_open"]))


REPRO_IGNORE = {"written_utc", "timeline", "prev", "price_basis", "price_basis_sidecar_sha256", "price_basis_corrections", "price_basis_securities", "input_manifest_sha256", "sha256"}


def _bodies(journal: Path, fn: str, origin_date: str) -> dict:
    f = journal / fn
    out = {}
    if f.exists():
        for line in f.read_text().splitlines():
            if not line.strip():
                continue
            b = json.loads(line)["body"]
            if b.get("origin_session") == origin_date and b.get("kind") in ("PREDICTION", "RISK_PREDICTION", "DIST_PREDICTION"):
                out[(b["kind"], b.get("candidate_version"), b.get("model"), b.get("horizon"))] = {k: v for k, v in b.items() if k not in REPRO_IGNORE}
    return out


def reproduce(journal: Path, origin_date: str, workdir: Path, forbid: list[Path]) -> dict:
    """rebuild the features and re-issue the forecasts of one origin from the RETAINED snapshot only (offline guard: no read under `forbid`), into a scratch journal, and compare with what was issued."""
    from app.forecast import inputstore as IS
    store = IS.Store(journal / "inputs")
    pred = [json.loads(l)["body"] for l in (journal / "predictions.ndjson").read_text().splitlines() if l.strip()]
    mine = [b for b in pred if b.get("origin_session") == origin_date and b.get("kind") == "PREDICTION" and b.get("input_manifest_sha256")]
    if not mine:
        raise SystemExit(f"no record of origin {origin_date} carries an input manifest")
    sha = mine[0]["input_manifest_sha256"]
    IS.offline_guard(forbid, allowed=[journal, workdir])
    man = IS.verify_manifest(store, sha)
    p = IS.rebuild_panel(store, man["blobs"]["panel"])
    origin = man["origin_index"]
    rep = {"origin": origin_date, "manifest_sha256": sha[:16], "blobs_verified": True, "checks": {}}
    rep["checks"]["input_hash_matches_manifest"] = SH.data_hash(p, origin) == man["hashes"]["data_sha256"]
    rep["checks"]["input_hash_matches_every_issued_record"] = all(b["data_sha256"] == man["hashes"]["data_sha256"] for b in pred if b.get("origin_session") == origin_date and b.get("data_sha256"))
    feat = PF.compute(p)
    elig_saved = IS.array_from_bytes(store.get(man["blobs"]["eligible"])).astype(bool)
    rep["checks"]["eligibility_identical"] = bool(np.array_equal(feat["eligible"][:, origin], elig_saved))
    rep["eligible_count"] = int(elig_saved.sum())
    rep["checks"]["artifacts_resolve"] = all((journal / "artifacts" / f).is_file() for b in pred if b.get("origin_session") == origin_date for f in ([b["weights_file"]] if b.get("weights_file") else []))
    import hashlib
    arts = [b for b in pred if b.get("origin_session") == origin_date and b.get("weights_sha256")]
    have = {hashlib.sha256(f.read_bytes()).hexdigest() for f in (journal / "artifacts").glob("*") if f.is_file()}
    rep["checks"]["model_artifact_hashes_resolve"] = all(b["weights_sha256"] in have for b in arts)
    fr = store.get_json(man["blobs"]["frozen"])
    src = snapshot_sources(store, man, p)
    prereg = json.loads((ROOT / "docs/forecasting/preregistration-long.json").read_text())["sha256_of_body_without_hash"]
    from app.forecast.v1_asof import composite_at
    v1_now = composite_at(p, origin)
    now = datetime.datetime.fromisoformat(mine[0]["written_utc"])
    j2 = workdir / "reproduced-journal"
    if j2.exists():
        import shutil
        shutil.rmtree(j2)
    emit_all(p, feat, fr, j2, src, origin, v1_now, prereg, now=now, extra_for=lambda od, **kw: {})
    code_now = hashlib.sha256(json.dumps({str(f.relative_to(ROOT)): store.put(f.read_bytes()) for pat in CODE_PATTERNS for f in sorted(ROOT.glob(pat)) if f.is_file() and "__pycache__" not in f.parts}, sort_keys=True).encode()).hexdigest()
    rep["code_hash_equals_issuance"] = code_now == man["hashes"]["code_sha256"]
    rep["environment_equals_issuance"] = environment() == man["hashes"].get("environment")
    cmp = {}
    for fn in ("predictions.ndjson", "risk-predictions.ndjson", "distribution-forecasts.ndjson"):
        a_, b_ = _bodies(journal, fn, origin_date), _bodies(j2, fn, origin_date)
        diff = [k for k in set(a_) | set(b_) if a_.get(k) != b_.get(k)]
        cmp[fn] = {"issued": len(a_), "reproduced": len(b_), "identical": len(a_) == len(b_) and not diff, "differing_records": [list(map(str, k)) for k in diff][:6]}
    rep["records"] = cmp
    rep["checks"]["all_issued_records_reproduced_field_for_field"] = all(v["identical"] and v["issued"] > 0 for v in cmp.values() if v["issued"] or v["reproduced"])
    kept = journal / "displays" / f"forecast-{origin_date}.json"
    cur_b = json.loads((j2 / "forecast-current.json").read_text())
    if kept.is_file():
        cur_a = json.loads(kept.read_text())
    else:
        cur_a = json.loads((journal / "forecast-current.json").read_text())
        if cur_a.get("origin_session") != origin_date:
            cur_a = None                                                              # an origin issued before per-origin retention: its display file was overwritten
    if cur_a is not None:
        rep["checks"]["displayed_values_identical"] = cur_a == cur_b
        rep["displayed_rows"] = len(cur_a.get("rows", []))
    else:
        rep["displayed_values_not_retained_for_this_origin"] = True
    rep["reproduced_journal"] = str(j2)
    rep["all_pass"] = all(rep["checks"].values())
    rep["restore"] = IS.restore_claim(rep["checks"], rep["code_hash_equals_issuance"], rep["environment_equals_issuance"], man["hashes"].get("price_basis"), None)     # the provider basis cannot be read offline: stated, never assumed
    return rep


def status_payload(journal: Path) -> dict:
    """the status command's output for `journal` (the --journal path is honoured; it used to read the weekly journal whatever was supplied)."""
    from app.forecast import distshadow as DSH
    from app.forecast import earnshadow as ES
    return {**SH.status(journal), "earnings_candidate": ES.status(journal), "distribution_candidate": DSH.status(journal)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("emit", "score", "status", "note", "reproduce", "confirm", "ops"))
    ap.add_argument("--run", type=Path)
    ap.add_argument("--origin", help="note: the origin session the correction is about")
    ap.add_argument("--candidate", help="note: restrict the exclusion to this candidate version (omit to cover every candidate at the origin)")
    ap.add_argument("--text", help="note: the correction text")
    ap.add_argument("--no-exclude", action="store_true", help="note: informational only (records an exception or a remark; excludes nothing from any evidence counter)")
    ap.add_argument("--store", type=Path, default=BASE / "history-max")
    ap.add_argument("--journal", type=Path, help="journal directory (default: the weekly journal); a disposable directory for tests and reproduction")
    ap.add_argument("--asof", help="emit: use the store as it stood at the close of this session (research/test use only)")
    ap.add_argument("--no-snapshot", action="store_true", help="emit: do not retain the input snapshot")
    ap.add_argument("--workdir", type=Path, help="reproduce: scratch directory for the reproduced journal")
    ap.add_argument("--forbid", type=Path, nargs="*", default=[], help="reproduce: roots that the offline reproduction must not read (the provider working copy, the research store)")
    ap.add_argument("--log", type=Path, help="ops: the scheduler decision log (default: the weekly one)")
    ap.add_argument("--sync-status", type=Path, help="ops: the refresh status file (default: the weekly one)")
    ap.add_argument("--rehearsal", action="store_true", help="confirm: software rehearsal on a disposable journal of pre-registration development records")
    a = ap.parse_args()
    journal = a.journal or JOURNAL
    if a.cmd == "status":
        print(json.dumps(status_payload(journal), indent=1))
        return 0
    if a.cmd == "ops":                                            # read-only operational receipt: scheduled weeks, attempts, issues, abstentions, misses, issue-time support (no outcome is read)
        from app.forecast import opsreceipt as OR
        log = a.log or BASE / "scheduled-refresh-log.ndjson"
        print(json.dumps(OR.build(journal, log, a.sync_status or BASE / "sync-status.json", datetime.datetime.now(datetime.timezone.utc)), indent=1))
        return 0
    if a.cmd == "confirm":                                        # the single registered DIST_RISK_v1 decision: WAITING (counts only) until the gate, then one immutable receipt
        from app.forecast import distconfirm as DC
        print(json.dumps(DC.confirm(journal, rehearsal=a.rehearsal), indent=1, default=str))
        return 0
    if a.cmd == "note":                                           # append-only correction: classifies records as not usable evidence, deletes and edits nothing
        if not (a.origin and a.text):
            raise SystemExit("note needs --origin and --text")
        from app.forecast.hindcast import Ledger
        led = Ledger(journal / "predictions.ndjson")
        led.append({"kind": "NOTE", "about_origin_session": a.origin, **({"about_candidate_version": a.candidate} if a.candidate else {}), **({"exclude": False} if a.no_exclude else {}), "text": a.text,
                    "written_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")})
        print(json.dumps(SH.status(journal), indent=1))
        return 0
    if a.cmd == "reproduce":
        if not (a.origin and a.journal and a.workdir):
            raise SystemExit("reproduce needs --journal, --origin and --workdir")
        rep = reproduce(a.journal, a.origin, a.workdir, [BASE, *a.forbid])
        print(json.dumps(rep, indent=1))
        return 0 if rep["all_pass"] else 1
    p = load_store(a.store)
    if a.asof:
        p = cut_panel(p, a.asof)
    if a.cmd == "score":
        from app.forecast import distshadow as DSH
        from app.forecast import riskshadow as RS
        from app.forecast import distconfirm as DC
        out = {**SH.score_matured(p, journal), "risk": RS.score(p, journal), "distribution": DSH.score(p, journal)}
        try:                                                      # confirmation scoring vintages (mechanical capture, no metric) and the range's drift state; a failure is reported, the scores stand
            out["distribution_vintages"] = DC.capture_vintages(p, journal)
            out["distribution_range_state"] = DC.write_drift_state(journal)["state"]
        except Exception as e:                                    # noqa: BLE001
            print("distribution vintages or range state NOT updated:", type(e).__name__, file=sys.stderr)       # the class only: a message could carry scored numbers
            out["distribution_vintages"] = {"error": type(e).__name__}
        print(json.dumps(out, indent=1))
        return 0
    if not a.run:
        raise SystemExit("--run (the long-run directory holding frozen-choices.json) is required for emit")
    fr = frozen_of(a.run)
    feat = PF.compute(p)
    prereg = json.loads((ROOT / "docs/forecasting/preregistration-long.json").read_text())["sha256_of_body_without_hash"]
    origin = len(p.dates) - 1
    print("origin", p.dates[origin], "eligible", int(feat["eligible"][:, origin].sum()))
    from app.forecast.v1_asof import composite_at
    v1_now = composite_at(p, origin)
    deadline = issue_deadline()
    if deadline is not None and datetime.datetime.now(datetime.timezone.utc) >= deadline:
        print(json.dumps({"origin": p.dates[origin], "records_written": 0, "abstained": "ISSUANCE_DEADLINE_PASSED", "deadline_utc": deadline.isoformat(timespec="seconds"), "deadline_passed": True}, indent=1))
        return 0
    src = live_sources(p)
    extra_for = timeline_extra
    snap_status = {"status": "NOT_ATTEMPTED"}
    if not a.no_snapshot:                                         # retain the inputs behind this origin's hashes (content-addressed, shared with every other origin): app/forecast/inputstore.py
        try:
            sha, cost = snapshot_origin(journal, p, feat, fr, origin, src, a.store)
            extra_for = lambda od, **kw: {**timeline_extra(od, **kw), "input_manifest_sha256": sha}          # noqa: E731
            print("input snapshot", sha[:16], json.dumps(cost))
            snap_status = {"status": "RETAINED", "manifest_sha256": sha[:16], "cost": cost}
        except Exception as e:                                    # noqa: BLE001  (retention must never block the weekly recording: the failure is stated in every record and reported)
            msg = f"FAILED: {type(e).__name__}: {str(e)[:200]}"
            print("input snapshot NOT retained:", msg, file=sys.stderr)
            extra_for = lambda od, **kw: {**timeline_extra(od, **kw), "input_manifest_sha256": None, "input_snapshot": msg}          # noqa: E731
            snap_status = {"status": "FAILED", "error": msg}
    res = emit_all(p, feat, fr, journal, src, origin, v1_now, prereg, deadline=deadline, extra_for=extra_for)
    res["input_snapshot"] = snap_status
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
