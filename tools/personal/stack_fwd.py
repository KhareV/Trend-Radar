#!/usr/bin/env python3
"""STACK_FWD_v1: forward-only prospective ranking record of the A1 STACK (mean of the ALL_RIDGE and ALL_GBT 20-session point predictions; A1 E2 claim
IC 0.0518 on exposed history). Separately registered (docs/forecasting/preregistration-stack-fwd-v1.json); own hash-chained journal under
private-data/research/stack-fwd/; never reads or writes DIST_RISK_v1, RANGE_IV_v1, the refresh or the scheduler. Manual, like RANGE_IV_v1.

  register   write the frozen registration (refuses to overwrite)
  emit       after the weekly origin's data are refreshed: rebuild the A1 features through the latest held session (A1 code, output redirected),
             refit the two A1 models on matured rows when due, write one record per issued stock with its grade
  score      matured outcomes from the exchange files (RANGE_IV_v1's scorer: next regular open -> 20th regular close, share multiplier)
  status     counts only (no IC, no loss, no outcome value is shown before the registered evaluation)"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import pickle
import shutil
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
OUT = RES / "stack-fwd"
REG = ROOT / "docs" / "forecasting" / "preregistration-stack-fwd-v1.json"
IST = ZoneInfo("Asia/Kolkata")
A1DIR = RES / "agg-all-signals-a1"
EXCH = RES / "nse-bhavcopy"
SECTOR_TABLE = ROOT / "backend" / "data" / "nifty500.csv"
REFIT_EVERY = 13
AMEND = ROOT / "docs" / "forecasting" / "preregistration-stack-fwd-v1-amendment-1.json"


def canon(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def register():
    if REG.exists():
        raise SystemExit("registration exists; never rewritten")
    r = {"schema": "TR_PREREGISTRATION", "candidate_version": "STACK_FWD_v1", "registered_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
         "status": "PROSPECTIVE_RECORD (no forward record exists at registration)",
         "question": "Does the A1 STACK rank stocks by their next-20-session return on genuinely fresh weekly origins?",
         "candidate": {"score": "STACK = 0.5 x (ALL_RIDGE + ALL_GBT) point predictions (pp)", "features": "the A1 53-feature design (tools/personal/agg_all_signals_a1.py stage_features/design, unchanged code, output redirected)",
                       "models": "A1 ridge (alpha by A1 inner validation on ALPHAS) and HistGradientBoosting(absolute_error, A1 GBT params), trained on all matured grid rows (origin j with j + 22 <= the live panel index) with A1's 1/99 percentile clip",
                       "refit": f"at the first emit and then every {REFIT_EVERY} counted origins; model bytes hashed into every record",
                       "roster": "as-of liquid-250 members at the origin (app.forecast.pitroster.roster_at on the exchange traded value, liquid_top 250, min_observed 120) with a finite exchange close at the origin",
                       "known_deviation": "features use A1's provider-derived panel calendar, as in the claim being tested (CLOCKFIX_R1 showed the regular-session rebuild moves members by ~0.02 pp)"},
         "origin_and_grade": "origin = the last regular session of the ISO week (app.forecast.tradingcal week_origin); a record is PROSPECTIVE only if written for that origin before the next regular open (09:15 IST); otherwise LATE (kept, never counted); any other session is PILOT (kept, never counted); one issue per origin",
         "target": "log(exchange close at the 20th regular session after the origin x share multiplier / exchange open of the first regular session after it) (RANGE_IV_v1 scorer); unresolved outcomes recorded as such and excluded",
         "evaluation": {"when": "once, after 156 counted origins have matured (about three years; not before 2029-11-26)",
                        "primary": "mean within-origin Spearman IC of STACK vs the realised target over counted origins; CLAIM if the conservative stack p (app.forecast.inference.conservative_stack, block 26) < 0.025 and the mean is > 0",
                        "secondary": "paired IC increment over MOM12_1 (A1 momentum feature) and over PRICE_RIDGE-free baseline zero; descriptive",
                        "power_stated_in_advance": "with the A1 per-origin uncertainty (SE 0.0139 at 407 overlapping origins), power is about 0.61 if the true IC is 0.05 and about 0.27 if it is 0.03 at 156 origins",
                        "no_interim_look": "status shows counts only; no IC, loss or outcome is displayed or used before the evaluation"},
         "separation": "own journal (private-data/research/stack-fwd/); DIST_RISK_v1, RANGE_IV_v1, the refresh and the scheduler are not read or written"}
    r["sha256"] = canon(r)
    REG.write_text(json.dumps(r, indent=1))
    print("registered", r["sha256"])


def amend():
    """Amendment 1, recorded before any PROSPECTIVE record: the v1 file is never rewritten; this file is hash-linked to it."""
    if AMEND.exists():
        raise SystemExit("amendment exists; never rewritten")
    a = {"schema": "TR_PREREGISTRATION_AMENDMENT", "candidate_version": "STACK_FWD_v1", "amendment": 1, "parent_sha256": registration()["sha256"],
         "recorded_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
         "state_at_amendment": "no PROSPECTIVE record exists; the live journal holds only the 2026-11-20 pipeline test (LATE, never counted)",
         "reason": "isolated scratch test T7: a crash part-way through an issue left a partial origin graded PROSPECTIVE, and the one-issue-per-origin rule then blocked a complete retry; v1 does not say that an issue must be complete to count",
         "change_counting": "an origin counts only when its issue is complete: every FORECAST record carries an issue_id and the issue ends with an ISSUE_COMPLETE record (origin, issue_id, records, grade, model hash); records of an issue without ISSUE_COMPLETE are closed by an ISSUE_ABANDONED record at the next attempt for that origin, are never counted and never scored; a retry for the same origin is allowed only while no complete issue exists for it, and its grade follows the unchanged v1 rule at its own write time",
         "change_scoring": "the scorer reads FORECAST records of complete issues only; legacy records without issue_id (the 2026-11-20 LATE pipeline test) are kept and never scored",
         "clarification_comparators": "the only claim is the v1 primary: absolute within-origin Spearman IC of STACK vs zero. The increment over MOM12_1 (and over a zero score) is descriptive; a CLAIM is not evidence that STACK beats momentum. 'PRICE_RIDGE-free baseline zero' in v1 means a constant (zero) score",
         "clarification_power": "A1 STACK IC 0.0518, effective n 126 of 407 overlapping origins (ratio 0.31) -> about 48 effective origins at 156 counted; absolute-IC power 0.61 at a true IC 0.05 and 0.27 at 0.03 (unchanged from v1); the increment over price-only (+0.018, SE ~0.014 at 407) would have power ~0.12 at 156 origins: the incremental comparison is not powered",
         "unchanged": "score, features, models, refit every 13 counted origins, roster, origin and grade rules, target, evaluation timing and decision rule"}
    a["sha256"] = canon(a)
    AMEND.write_text(json.dumps(a, indent=1))
    print("amendment", a["sha256"])


def amendment() -> dict:
    a = json.loads(AMEND.read_text())
    assert canon({k: v for k, v in a.items() if k != "sha256"}) == a["sha256"], "amendment hash"
    assert a["parent_sha256"] == registration()["sha256"], "amendment parent"
    return a


def registration() -> dict:
    r = json.loads(REG.read_text())
    assert canon({k: v for k, v in r.items() if k != "sha256"}) == r["sha256"], "registration hash"
    return r


def map_frozen_ids(info, row_of, close, ix, issued: dict, tags: dict):
    """The issuer id `a` is the rank of an identity among all identities in the HELD exchange files (streams are numbered after sorting by symbol), so a
    new listing in newly added files shifts `a` for every alphabetically later issuer (closure audit, 25 Nov 2026). Map each frozen (origin, a) to the
    current id by its frozen symbol tag and the rule 'trading at that origin' (finite exchange close at the origin); fail closed on any ambiguity."""
    from collections import defaultdict
    by_sym = defaultdict(list)
    for a, x in enumerate(info):
        for s_ in set(x["symbols"]):
            by_sym[s_].append(a)
    out, rows = {}, []
    if set(issued) != set(tags):
        raise SystemExit("IDENTITY_UNRESOLVED: frozen issuance and its tags cover different origins; nothing issued")
    for o, arr in issued.items():
        if o not in ix:
            raise SystemExit(f"IDENTITY_UNRESOLVED: frozen origin {o} is not a panel session; nothing issued")
        if len(arr) != len(tags[o]) or len(set(int(x) for x in arr)) != len(arr):
            raise SystemExit(f"IDENTITY_UNRESOLVED: origin {o} has {len(arr)} ids for {len(tags[o])} tags or duplicate ids; nothing issued")
        i = ix[o]
        now = []
        for a0, t in zip(arr, tags[o]):
            sym = t.rsplit("#", 1)[0]
            cand = [a for a in by_sym.get(sym, ()) if row_of[a] >= 0 and np.isfinite(close[row_of[a], i])]
            if len(cand) != 1:
                raise SystemExit(f"IDENTITY_UNRESOLVED: origin {o} tag {t} has {len(cand)} current candidates; nothing issued")
            now.append(cand[0])
            rows.append((o, cand[0], int(a0)))
        if len(set(now)) != len(now):
            raise SystemExit(f"IDENTITY_UNRESOLVED: origin {o} maps two frozen issuers to one current id; nothing issued")
        out[o] = np.array(now)
    m = pd.DataFrame(rows, columns=["origin", "a", "a_frozen"])
    return out, m, bool((m["a"] == m["a_frozen"]).all())


def rekey_labels(meta: pd.DataFrame, m: pd.DataFrame, lab: pd.DataFrame) -> pd.DataFrame:
    """labels are keyed by the FROZEN ids; attach them to rows keyed by current ids through the map (live-origin rows keep no label)."""
    if meta.duplicated(["origin", "a"]).any() or m.duplicated(["origin", "a"]).any() or m.duplicated(["origin", "a_frozen"]).any():
        raise SystemExit("LABEL_REKEY_FAILED: duplicate (origin, id) in rows or map")
    x = meta.drop(columns=[c for c in ("v2", "cls", "y") if c in meta.columns]).merge(m, on=["origin", "a"], how="left", validate="one_to_one")
    mapped = set(m["origin"])
    if x.loc[x["origin"].isin(mapped), "a_frozen"].isna().any():
        raise SystemExit("LABEL_REKEY_FAILED: a frozen-origin row has no frozen id")
    x = x.merge(lab[["origin", "a", "v2", "cls"]].rename(columns={"a": "a_frozen"}), on=["origin", "a_frozen"], how="left", validate="many_to_one")
    if len(x) != len(meta) or x.loc[~x["origin"].isin(mapped), "v2"].notna().any():
        raise SystemExit("LABEL_REKEY_FAILED: rows dropped/added or a live-origin row received a label")
    x["y"] = np.expm1(x["v2"]) * 100.0
    return x.drop(columns=["a_frozen"])


def build_features(live_origin: str, live_members: list[int]):
    """A1 stage_features, unchanged, with its output redirected to OUT/work and the frozen issuance (mapped to the current ids) plus the live origin."""
    import agg_all_signals_a1 as A
    import liquid250_benchmark_20261125 as L
    work = OUT / "work"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy(A1DIR / "protocol.json", work / "protocol.json")
    c = L.ctx()
    tags = json.loads((L.OUT / "issuance.json").read_text())["issued"]
    frozen, idmap, same = map_frozen_ids(c["info"], c["row_of"], c["bp"].close, {d: k for k, d in enumerate(c["bp"].dates)}, L.load_issued(), tags)
    idmap.to_csv(work / "identity_map.csv.gz", index=False)
    A.OUT = work
    L.load_issued = lambda: {**frozen, live_origin: np.array(live_members)}
    A.stage_features()
    if not same:
        meta = pd.read_csv(work / "rows.csv.gz")
        lab = pd.read_csv(RES / "benchmark-verify-20261125" / "labels-v2.csv.gz")
        rekey_labels(meta, idmap, lab).to_csv(work / "rows.csv.gz", index=False)
    (work / "identity_map.json").write_text(json.dumps({"ids_unchanged": same, "pairs": int(len(idmap)), "moved": int((idmap["a"] != idmap["a_frozen"]).sum())}))
    return work


def fit_models(work: Path, s_live: int):
    from sklearn.ensemble import HistGradientBoostingRegressor
    import agg_all_signals_a1 as A
    d = np.load(work / "features.npz", allow_pickle=True)
    X, names = d["X"], list(d["names"])
    meta = pd.read_csv(work / "rows.csv.gz")
    fam = json.loads((work / "families.json").read_text())
    Z, _ = A.design(X, meta, fam, names, list(fam))
    y, iv = meta["y"].to_numpy(), meta["i"].to_numpy()
    grid = sorted(set(iv.tolist()))
    tr_o = [j for j in grid if j + 22 <= s_live]
    tr = np.isin(iv, tr_o) & np.isfinite(y)
    cut = tr_o[int(0.75 * len(tr_o))]
    fit_m, val_m = tr & (iv + 22 <= cut), tr & (iv >= cut)
    lo, hi = np.nanpercentile(y[tr], [1, 99])
    yc = np.clip(y, lo, hi)
    best, bl = None, np.inf
    for a in A.ALPHAS:
        m = A.ridge(Z[fit_m], yc[fit_m], a)
        e = float(np.mean((A.rpred(m, Z[val_m]) - y[val_m]) ** 2))
        if e <= bl:
            best, bl = a, e
    ridge = A.ridge(Z[tr], yc[tr], best)
    gbt = HistGradientBoostingRegressor(loss="absolute_error", **A.GBT).fit(Z[tr], yc[tr])
    blob = pickle.dumps({"ridge": ridge, "gbt": gbt, "alpha": best, "train_rows": int(tr.sum()), "last_train_origin_i": int(max(tr_o))})
    return blob, Z, meta


def insider_feed_status() -> dict:
    """provenance only (closure follow-up, 26 Nov 2026): the exchange insider-disclosure feed (news/nse-pit) returns nothing after ~May 2026, so the
    A1 INSIDER family decays towards zero for live origins; every issue records the newest broadcast held so the evaluation can stratify by it."""
    import gzip
    d = RES / "news" / "nse-pit"
    newest, n = None, 0
    for f in d.glob("*.json.gz") if d.exists() else ():
        n += 1
        for r in json.loads(gzip.decompress(f.read_bytes())):
            try:
                t = dt.datetime.strptime(str(r.get("date", "")).strip(), "%d-%b-%Y %H:%M").date().isoformat()
            except ValueError:
                continue
            newest = t if newest is None or t > newest else newest
    return {"files": n, "newest_broadcast": newest}


def sector_table_in_use() -> Path:
    """the file app.data.universe.load_universe reads (its rule: the configured path relative to the working directory if present, else under backend/)."""
    from app.config import NIFTY500_CSV
    p = Path(NIFTY500_CSV)
    return p if p.exists() else ROOT / "backend" / NIFTY500_CSV


@contextlib.contextmanager
def run_lock():
    """one emit or score at a time: Ledger reads the chain head once and locks only each write, so two concurrent runs could both pass the
    one-issue-per-origin check and fork the chain (closure-audit follow-up, 25 Nov 2026). Non-blocking: a second run is refused, nothing written."""
    OUT.mkdir(parents=True, exist_ok=True)
    fh = open(OUT / ".run.lock", "a")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        yield False
        return
    try:
        yield True
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def emit() -> dict:
    with run_lock() as got:
        if not got:
            return {"records_written": 0, "reason": "LOCKED: another stack_fwd emit or score is running"}
        return _emit()


def score() -> dict:
    with run_lock() as got:
        if not got:
            return {"scored": 0, "reason": "LOCKED: another stack_fwd emit or score is running"}
        return _score()


def _emit() -> dict:
    import liquid250_benchmark_20261125 as L
    import range_iv_shadow as RV
    from app.forecast import pitroster as PR
    from app.forecast.hindcast import Ledger
    reg = registration(); am = amendment()
    OUT.mkdir(parents=True, exist_ok=True)
    c = L.ctx()
    dates = list(c["bp"].dates)
    origin = dates[-1]
    od = dt.date.fromisoformat(origin)
    led_p = OUT / "predictions.ndjson"
    prior = [json.loads(l)["body"] for l in led_p.read_text().splitlines() if l.strip()] if led_p.exists() else []
    complete = {(r["origin"], r["issue_id"]) for r in prior if r.get("kind") == "ISSUE_COMPLETE"}
    if any(o_ == origin for o_, _ in complete) or any(r.get("origin") == origin and r.get("kind") == "FORECAST" and "issue_id" not in r for r in prior):
        return {"origin": origin, "records_written": 0, "reason": "already issued for this origin"}
    partial = sorted({r["issue_id"] for r in prior if r.get("origin") == origin and r.get("kind") == "FORECAST" and "issue_id" in r} - {i_ for _, i_ in complete})
    cal = RV.cal()
    # input preconditions (closure audit, 25 Nov 2026): refuse and write nothing rather than issue on stale or missing inputs.
    # The panel calendar comes from the provider index history (Friday refresh); the exchange files come from RANGE_IV_v1's emit.
    expected = cal.last_final_session(dt.datetime.now(dt.timezone.utc))
    if od < expected:
        return {"origin": origin, "records_written": 0, "reason": f"STALE_INPUTS: panel ends {origin} but the last final session is {expected}; finish the Friday refresh and the RANGE_IV_v1 emit, then retry"}
    if sector_table_in_use().resolve() != SECTOR_TABLE.resolve():
        return {"origin": origin, "records_written": 0, "reason": f"SECTOR_TABLE_MISMATCH: the build would read {sector_table_in_use()}, provenance records {SECTOR_TABLE}; run from the repository"}
    if not (EXCH / f"{origin}.zip").exists():
        return {"origin": origin, "records_written": 0, "reason": f"STALE_INPUTS: exchange file for {origin} not held; run the RANGE_IV_v1 emit first"}
    i = len(dates) - 1
    ros = PR.roster_at(c["V"], i, liquid_top=L.TOP, min_observed=L.MIN_OBS)
    row_of, bp, info = c["row_of"], c["bp"], c["info"]
    members = [int(a) for a in ros["members"] if row_of[a] >= 0 and np.isfinite(bp.close[row_of[a], i])]
    if not members:
        return {"origin": origin, "records_written": 0, "reason": "EMPTY_ROSTER: no member has an exchange close at the origin"}
    work = build_features(origin, members)
    # refit rule (registration): fit at the first emit, then reuse until REFIT_EVERY counted origins have been issued since that fit
    idx_p = OUT / "models" / "index.json"
    idx = json.loads(idx_p.read_text()) if idx_p.exists() else []
    counted_now = len({r["origin"] for r in prior if r.get("kind") == "ISSUE_COMPLETE" and r.get("grade") == "PROSPECTIVE"})
    if idx and counted_now - idx[-1]["counted_at_fit"] < REFIT_EVERY:
        h = idx[-1]["sha256"]
        blob = (OUT / "models" / f"{h}.pkl").read_bytes()
        assert hashlib.sha256(blob).hexdigest() == h, "model bytes changed"
        import agg_all_signals_a1 as A
        d_ = np.load(work / "features.npz", allow_pickle=True)
        meta = pd.read_csv(work / "rows.csv.gz")
        fam = json.loads((work / "families.json").read_text())
        Z, _ = A.design(d_["X"], meta, fam, list(d_["names"]), list(fam))
    else:
        blob, Z, meta = fit_models(work, i)
        h = hashlib.sha256(blob).hexdigest()
        (OUT / "models").mkdir(exist_ok=True)
        (OUT / "models" / f"{h}.pkl").write_bytes(blob)
        idx.append({"sha256": h, "fitted_for_origin": origin, "counted_at_fit": counted_now, "fitted_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")})
        idx_p.write_text(json.dumps(idx, indent=1))
    mdl = pickle.loads(blob)
    import agg_all_signals_a1 as A
    live = (meta["origin"] == origin).to_numpy()
    ridge = A.rpred(mdl["ridge"], Z[live])
    gbt = mdl["gbt"].predict(Z[live])
    stack = 0.5 * (ridge + gbt)
    F = np.load(work / "features.npz", allow_pickle=True)
    mom = F["X"][live, list(F["names"]).index("mom12_1")]
    a_live = meta.loc[live, "a"].to_numpy()
    rk = pd.Series(stack).rank(pct=True).to_numpy()
    win = cal.planned_window(od, 20)
    deadline = cal.open_after(od)
    written = dt.datetime.now(dt.timezone.utc)
    counted = cal.week_origin(od) == od
    grade = ("PROSPECTIVE" if written < deadline.astimezone(dt.timezone.utc) else "LATE") if counted else "PILOT"
    led = Ledger(led_p)
    issue_id = hashlib.sha256(f"{origin}|{written.isoformat()}".encode()).hexdigest()[:16]
    for pid in partial:                                         # amendment 1: an interrupted issue is closed, never counted, never scored
        led.append({"kind": "ISSUE_ABANDONED", "origin": origin, "issue_id": pid, "noted_utc": written.isoformat(timespec="seconds")})
    for k in range(len(a_live)):
        led.append({"kind": "FORECAST", "candidate_version": "STACK_FWD_v1", "registration_sha256": reg["sha256"], "amendment_sha256": am["sha256"], "issue_id": issue_id, "origin": origin, "a": int(a_live[k]),
                    "ident": info[int(a_live[k])]["ident"], "symbol": info[int(a_live[k])]["symbols"][-1], "stack_pp": float(stack[k]), "stack_rank_pct": float(rk[k]),
                    "all_ridge_pp": float(ridge[k]), "all_gbt_pp": float(gbt[k]), "mom12_1": float(mom[k]) if np.isfinite(mom[k]) else None,
                    "entry_session": str(win.get("entry")), "exit_session": str(win.get("exit")), "model_sha256": h, "grade": grade,
                    "written_utc": written.isoformat(timespec="seconds"), "next_open_ist": deadline.isoformat()})
    xf = EXCH / f"{origin}.zip"
    idm = json.loads((work / "identity_map.json").read_text()) if (work / "identity_map.json").exists() else None
    st_bytes = SECTOR_TABLE.read_bytes()                          # provenance only (v1 method unchanged): start a dated vintage of the sector table
    st_sha = hashlib.sha256(st_bytes).hexdigest()
    (OUT / "inputs").mkdir(exist_ok=True)
    if not (OUT / "inputs" / f"sector-table-{st_sha}.csv").exists():
        (OUT / "inputs" / f"sector-table-{st_sha}.csv").write_bytes(st_bytes)
    inputs = {"panel_last_session": origin, "frozen_id_map": idm, "insider_feed": insider_feed_status(), "sector_table": {"path": "backend/data/nifty500.csv", "sha256": st_sha}, "exchange_file": xf.name, "exchange_sha256": hashlib.sha256(xf.read_bytes()).hexdigest(),
              "exchange_file_mtime_utc": dt.datetime.fromtimestamp(xf.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds")}
    led.append({"kind": "ISSUE_COMPLETE", "origin": origin, "issue_id": issue_id, "records": int(len(a_live)), "grade": grade, "model_sha256": h, "amendment_sha256": am["sha256"],
                "inputs": inputs})
    return {"origin": origin, "records_written": int(len(a_live)), "grade": grade, "model_sha256": h[:16], "alpha": mdl["alpha"], "train_rows": mdl["train_rows"],
            "entry": str(win.get("entry")), "exit": str(win.get("exit"))}


def _score() -> dict:
    import range_iv_shadow as RV
    from app.forecast.hindcast import Ledger
    p = OUT / "predictions.ndjson"
    if not p.exists():
        return {"scored": 0}
    allr = [json.loads(l)["body"] for l in p.read_text().splitlines() if l.strip()]
    done_issues = {r["issue_id"] for r in allr if r.get("kind") == "ISSUE_COMPLETE"}
    recs = [r for r in allr if r.get("kind") == "FORECAST" and r.get("issue_id") in done_issues]     # amendment 1: complete issues only
    op = OUT / "outcomes.ndjson"
    done = {(json.loads(l)["body"]["origin"], json.loads(l)["body"]["symbol"]) for l in op.read_text().splitlines() if l.strip()} if op.exists() else set()
    held = {f.stem for f in EXCH.glob("2*.zip")}
    led = Ledger(op)
    n = 0
    import math
    for r in recs:
        if r.get("kind") != "FORECAST" or (r["origin"], r["symbol"]) in done or r["exit_session"] not in held or r["entry_session"] not in held:
            continue
        e, x = RV.cm_frame(r["entry_session"]), RV.cm_frame(r["exit_session"])
        if r["symbol"] not in e.index or r["symbol"] not in x.index:
            led.append({"kind": "OUTCOME", "origin": r["origin"], "symbol": r["symbol"], "state": "UNRESOLVED_NO_BAR", "y": None})
        else:
            mult, unres = RV.share_effect(r["symbol"], r["entry_session"], r["exit_session"])
            y = math.log(float(x.loc[r["symbol"], "close"]) * mult / float(e.loc[r["symbol"], "open"]))
            led.append({"kind": "OUTCOME", "origin": r["origin"], "symbol": r["symbol"], "state": "UNRESOLVED_ENTITLEMENT" if unres else "SCORED", "y": None if unres else y})
        n += 1
    return {"scored": n}


def status() -> dict:
    p, o = OUT / "predictions.ndjson", OUT / "outcomes.ndjson"
    recs = [json.loads(l)["body"] for l in p.read_text().splitlines() if l.strip()] if p.exists() else []
    outs = sum(1 for l in o.read_text().splitlines() if l.strip()) if o.exists() else 0
    by = {}
    for r in recs:
        if r.get("kind") == "FORECAST":
            by[(r["origin"], r["grade"])] = by.get((r["origin"], r["grade"]), 0) + 1
    comp = [r for r in recs if r.get("kind") == "ISSUE_COMPLETE"]
    return {"origins": [{"origin": k[0], "grade": k[1], "records": v} for k, v in sorted(by.items())],
            "complete_issues": [{"origin": r["origin"], "grade": r["grade"], "records": r["records"]} for r in comp],
            "abandoned_issues": sum(1 for r in recs if r.get("kind") == "ISSUE_ABANDONED"),
            "counted_origins": len({r["origin"] for r in comp if r["grade"] == "PROSPECTIVE"}), "needed": 156, "outcomes_recorded": outs,
            "evaluation": "once, after 156 counted origins have matured; not before 2029-11-26; no IC or outcome is shown before then"}


if __name__ == "__main__":
    cmd = sys.argv[1]
    out = {"register": register, "amend": amend, "emit": emit, "score": score, "status": status}[cmd]()
    if out is not None:
        print(json.dumps(out, default=str))
