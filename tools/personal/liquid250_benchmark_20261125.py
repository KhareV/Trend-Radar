#!/usr/bin/env python3
"""Liquid-250 benchmark on ONE price basis, the held exchange archive (owner instruction 2026-11-25, following COVERAGE_AUDIT_20261125.md).
HISTORICAL REPLAY: every result is a reconstruction on previously exposed data. The saved replay-v18b predictions, the retired four-arm study, the
confirmation contract and the scheduler are not touched; no model is fitted (the comparators are ZERO and the matured historical median).

  freeze        per weekly origin from 2012: the strict as-of liquid-250 roster (pitroster over every exchange identity), the replay's feature eligibility
                on the exchange-adjusted archive panel, the issued set (roster AND eligible) and the as-of peer breadth over the roster, all from
                sessions <= the origin; written and hashed BEFORE any bar after an origin is read. Also verifies breadth against truncation and an
                injected future entrant.
  availability  afterwards: entry bar, exit bar, interior path gaps, terminal consideration (ended identity, continuation under the same ISIN,
                delisting record) per issued row; exchange-basis executable returns log(close t+20 / open t+1)
  basis         identical stock-dates of both sources (exchange archive vs the provider-adjusted store with the price-basis sidecar): inputs,
                executable returns and ZERO / matured-median errors, ordinary vs dividend-like vs corporate-action windows; the largest
                discrepancies traced to exchange re-basing records and provider adjustment factors
  benchmark     the 407 exposed origins on the exchange basis: previously covered names (a saved v18b TOP250 prediction exists), newly covered
                names, and their union; date-balanced MAE, bias, RMSE, scored dates, issuers and coverage with terminal-unknown rows kept in the
                issuance denominator
Delivery is omitted throughout (historical receipt times unknown); no feature uses it."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

RES = trhome.research()
SRC = RES / "replay-v18b"
OUT = RES / "liquid250-benchmark-20261125"
H, TOP, MIN_OBS, START = 20, 250, 120, "2012-01-02"
BLOCK = 26
JUMPS = ("NO_JUMP", "EXCHANGE_ONLY_JUMP", "PROVIDER_ONLY_JUMP", "BOTH_JUMP")
GROUPS = ("ALL", "ORDINARY", "DIVIDEND_LIKE", "CORPORATE_ACTION", *JUMPS, "ORDINARY+NO_JUMP", "DIVIDEND_LIKE+NO_JUMP")


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def sha_file(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def canon(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


_CTX = {}


def ctx():
    """store panel (provider basis + sidecar), exchange identities, archive panel with as-of eligibility; identity <-> panel row <-> store ticker maps."""
    if _CTX:
        return _CTX
    import coverage_audit_20261125 as CA
    import replay_earnings as RE
    from app.forecast import bhavpanel as BP
    from app.forecast import panelfeat as PF
    p, f30 = RE.build_inputs()[:2]
    V, ER, info, sc = CA.bhav(p)
    bp, binfo, aud = BP.build_panel(RES / "nse-bhavcopy", RES / "history-max", symbol_changes=sc, audit=True)
    assert tuple(bp.dates) == tuple(p.dates)
    bf = PF.compute(bp)
    pos_ident = {x["ident"]: a for a, x in enumerate(info)}
    n = len(info)
    row_of = np.full(n, -1)
    for kk, idv in enumerate(aud["kept_idents"]):
        row_of[pos_ident[int(idv)]] = kk
    store = {t[:-3] if t.endswith(".NS") else t: k for k, t in enumerate(p.tickers)}
    st_last = np.array([store.get(x["symbols"][-1], -1) for x in info])
    st_any = np.array([next((store[s_] for s_ in reversed(x["symbols"]) if s_ in store), -1) for x in info])
    st_of = np.where(st_last >= 0, st_last, st_any)
    _CTX.update(p=p, f30=f30, V=V, info=info, bp=bp, binfo=binfo, aud=aud, bf=bf, row_of=row_of, st_of=st_of, n=n, D=len(p.dates))
    return _CTX


def grid(dates) -> list[int]:
    from app.forecast import panelfeat as PF
    first = next(k for k, d in enumerate(dates) if d >= START)
    return [i for i in PF.weekly_origins(dates, first) if i + H < len(dates)]


# ---- stage: freeze ---------------------------------------------------------------------------------------------------------------------------------
def roster_fast(med, obs_cum, i, n):
    m = med[:, i]
    fin = np.isfinite(m)
    order = np.argsort(-np.where(fin, m, -np.inf), kind="mergesort")
    rank = np.full(n, np.inf)
    rank[order[: int(fin.sum())]] = np.arange(int(fin.sum()))
    return np.where((rank < TOP) & (obs_cum[:, i] >= MIN_OBS))[0], rank


def stage_freeze() -> dict:
    from app.forecast import pitroster as PR
    c = ctx()
    V, n, D, row_of, bf, bp = c["V"], c["n"], c["D"], c["row_of"], c["bf"], c["bp"]
    med = PR.trailing_value_median(V, 60)
    obs_cum = np.cumsum(np.isfinite(V), axis=1)
    elig_b = bf["eligible"]
    mom = np.full((n, D), np.nan)                                       # identity-indexed momentum for the as-of breadth
    ok = row_of >= 0
    mom[ok] = bf["X"]["mom63"][row_of[ok]]
    legacy_breadth = bf["context"]["breadth_mom63"]                      # the panel-wide statistic: members chosen with the whole history
    origins, issued, out_rows = grid(bp.dates), {}, []
    checks = []
    for i in origins:
        mem, rank = roster_fast(med, obs_cum, i, n)
        if len(checks) < 6 and i % 151 == 0:                             # equals pitroster.roster_at (reads nothing after i)
            ref = PR.roster_at(V, i, liquid_top=TOP, min_observed=MIN_OBS)
            assert set(ref["members"].tolist()) == set(mem.tolist())
            checks.append(bp.dates[i])
        unmapped = [int(a) for a in mem if row_of[a] < 0]
        el = np.array([row_of[a] >= 0 and bool(elig_b[row_of[a], i]) for a in mem], bool)
        iss = mem[el]
        br = PR.peer_breadth(mom, {"origin_session": i, "members": mem})
        issued[bp.dates[i]] = iss
        out_rows.append({"origin": bp.dates[i], "i": int(i), "roster": int(len(mem)), "roster_not_in_archive_panel": len(unmapped), "issued": int(len(iss)),
                         "not_issued_ineligible_at_cutoff": int((~el).sum()), "asof_breadth_mom63": br, "panel_breadth_mom63": float(legacy_breadth[i]) if np.isfinite(legacy_breadth[i]) else None})
    # breadth: truncation and an injected future entrant cannot change an earlier origin
    sample = origins[::97][:8]
    trunc_ok = all(PR.peer_breadth(mom[:, : i + 1], PR.roster_at(V[:, : i + 1], i, liquid_top=TOP, min_observed=MIN_OBS)) == next(r["asof_breadth_mom63"] for r in out_rows if r["i"] == i) for i in sample)
    k = origins[len(origins) // 2]
    V2 = np.vstack([V, np.full((1, D), np.nan)])
    V2[-1, k:] = np.nanmax(V) * 10                                       # a new listing at session k that is immediately the most liquid name
    mom2 = np.vstack([mom, np.full((1, D), np.nan)])
    mom2[-1, k:] = 1.0
    before = [i for i in origins if i < k][-40:]
    entrant_ok = all(PR.peer_breadth(mom2, PR.roster_at(V2, i, liquid_top=TOP, min_observed=MIN_OBS)) == next(r["asof_breadth_mom63"] for r in out_rows if r["i"] == i) for i in before)
    after = [i for i in origins if i >= k + MIN_OBS][:3]
    entrant_enters = [int(n in PR.roster_at(V2, i, liquid_top=TOP, min_observed=MIN_OBS)["members"]) for i in after]
    lb = np.array([[r["asof_breadth_mom63"], r["panel_breadth_mom63"]] for r in out_rows if r["asof_breadth_mom63"] is not None and r["panel_breadth_mom63"] is not None])
    body = {"schema": "TR_LIQUID250_ISSUANCE_V1", "basis": "EXCHANGE_ARCHIVE (bhavpanel.build_panel, prevclose chain, split-signature neutralised)", "status": "HISTORICAL_REPLAY",
            "written_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "rule": {"roster": f"top {TOP} by as-of 60-session median traded value, >= {MIN_OBS} observed sessions, every exchange identity",
            "eligibility": "panelfeat.compute on the archive panel at the origin (>= 250 of 253 bars, 63-session median traded value >= Rs 1 crore, no |daily simple return| > 35% in the window, every F18 feature finite)",
            "delivery": "omitted", "peer_breadth": "share of the as-of roster with mom63 > 0 (pitroster.peer_breadth)"},
            "origins": len(out_rows), "first": out_rows[0]["origin"], "last": out_rows[-1]["origin"], "roster_at_equivalence_checked": checks,
            "breadth_checks": {"truncated_arrays_identical": bool(trunc_ok), "future_entrant_cannot_change_earlier": bool(entrant_ok), "entrant_session": bp.dates[k], "origins_checked_before": len(before),
                               "entrant_in_roster_after_min_observed": entrant_enters, "asof_vs_panel_breadth_mean_abs_diff": float(np.abs(lb[:, 0] - lb[:, 1]).mean()), "asof_vs_panel_breadth_max_abs_diff": float(np.abs(lb[:, 0] - lb[:, 1]).max())},
            "per_origin": out_rows, "issued": {o: [c["info"][int(a)]["symbols"][-1] + "#" + str(c["info"][int(a)]["ident"]) for a in iss] for o, iss in issued.items()}}
    body["sha256"] = canon({k_: v for k_, v in body.items() if k_ != "written_utc"})
    (OUT / "issuance.json").write_text(json.dumps(body, indent=1))
    np.savez_compressed(OUT / "issuance.npz", origins=np.array(list(issued)), **{f"iss__{o}": v for o, v in issued.items()})
    log("issuance frozen", body["sha256"], "origins", len(out_rows), body["breadth_checks"])
    return body


def load_issued() -> dict[str, np.ndarray]:
    z = np.load(OUT / "issuance.npz")
    return {o: z[f"iss__{o}"] for o in z["origins"].tolist()}


# ---- stage: availability ---------------------------------------------------------------------------------------------------------------------------
def stage_availability() -> dict:
    meta = json.loads((OUT / "issuance.json").read_text())
    if canon({k: v for k, v in meta.items() if k not in ("written_utc", "sha256")}) != meta["sha256"]:
        raise SystemExit("issuance hash does not verify")
    c = ctx()
    bp, row_of, info, D = c["bp"], c["row_of"], c["info"], c["D"]
    dl = pd.read_csv(RES / "nse-master" / "delisted.csv", encoding="latin-1")
    delisted = {str(r["Symbol"]).strip() for _, r in dl.iterrows()}
    C, O = bp.close, bp.open
    present = np.isfinite(C)
    last = np.where(present.any(1), D - 1 - np.argmax(present[:, ::-1], axis=1), -1)
    first = np.where(present.any(1), present.argmax(1), -1)
    isin_rows = defaultdict(list)
    for a, x in enumerate(info):
        if row_of[a] >= 0:
            for z_ in x["isins"]:
                isin_rows[z_].append(int(row_of[a]))
    issued = load_issued()
    ix = {d: k for k, d in enumerate(bp.dates)}
    res, ydict, tot = [], {}, Counter()
    for o, iss in issued.items():
        i = ix[o]
        rows = row_of[iss]
        ent = np.isfinite(O[rows, i + 1])
        ext = np.isfinite(C[rows, i + H])
        full = present[rows, i + 1: i + H + 1].all(axis=1)
        y = np.full(len(rows), np.nan)
        both = ent & ext
        with np.errstate(all="ignore"):
            y[both] = np.log(C[rows[both], i + H] / O[rows[both], i + 1])
        status = []
        for k, (a, r) in enumerate(zip(iss, rows)):
            if both[k]:
                status.append("SCORED_FULL_PATH" if full[k] else "SCORED_INTERIOR_GAP")
            elif last[r] < i + H:
                syms = info[int(a)]["symbols"]
                cont = any(b != r and first[b] >= last[r] - 5 for z_ in info[int(a)]["isins"] for b in isin_rows[z_])
                status.append("TERMINAL_CONTINUES_UNDER_SAME_ISIN" if cont else ("TERMINAL_DELISTING_RECORD" if any(s_ in delisted for s_ in syms) else "TERMINAL_CONSIDERATION_UNKNOWN"))
            elif not ent[k]:
                status.append("ENTRY_BAR_MISSING")
            else:
                status.append("EXIT_BAR_MISSING_STILL_TRADING")
        cnt = Counter(status)
        tot.update(cnt)
        res.append({"origin": o, "issued": int(len(iss)), **{k: int(v) for k, v in cnt.items()}})
        ydict[o] = (y, np.array(status))
    np.savez_compressed(OUT / "availability.npz", **{f"y__{o}": v[0] for o, v in ydict.items()}, **{f"st__{o}": v[1] for o, v in ydict.items()})
    body = {"issuance_sha256": meta["sha256"], "totals": dict(tot), "per_origin": res}
    (OUT / "availability.json").write_text(json.dumps(body, indent=1))
    log("availability", dict(tot))
    return body


def load_avail():
    z = np.load(OUT / "availability.npz")
    return {k[3:]: (z[k], z["st__" + k[3:]]) for k in z.files if k.startswith("y__")}


# ---- scoring helpers -------------------------------------------------------------------------------------------------------------------------------
def pp(x):
    return (np.exp(x) - 1.0) * 100.0


def matured_median(by_origin: dict[int, np.ndarray], origins: list[int]) -> dict[int, tuple[float, int]]:
    """pooled median simple return (pp) of every row of origins j with j + H + 2 <= i (the replay's maturity and embargo rule)."""
    out, acc, j = {}, [], 0
    for i in origins:
        while j < len(origins) and origins[j] + H + 2 <= i:
            acc.append(by_origin[origins[j]])
            j += 1
        if acc:
            v = np.concatenate(acc)
            out[i] = (float(np.median(pp(v))), int(len(v)))
    return out


def summarise(cells: dict[str, list]) -> dict:
    out = {}
    for f, c in cells.items():
        if not c:
            out[f] = None
            continue
        a = np.array(c, float)
        out[f] = {"dates": int(len(a)), "rows": int(a[:, 3].sum()), "mae_pp": float(a[:, 0].mean()), "bias_pp": float(a[:, 1].mean()), "rmse_pp": float(np.sqrt(a[:, 2].mean())),
                  "row_pooled_mae_pp": float((a[:, 0] * a[:, 3]).sum() / a[:, 3].sum())}
    return out


def cell(fc, act):
    e = fc - act
    return (float(np.abs(e).mean()), float(e.mean()), float((e ** 2).mean()), int(len(e)))


def paired(a_cells, b_cells):
    from app.forecast import inference as INF
    dd = np.array(b_cells)[:, 0] - np.array(a_cells)[:, 0]
    lo, hi = INF.block_ci_mean(dd, 0.95, BLOCK, 3000)
    return {"mean_pp": float(dd.mean()), "ci95_block_pp": [float(lo), float(hi)]}


def exposed() -> list[str]:
    return [json.loads(l)["body"]["origin_session"] for l in (SRC / "TOP250" / "generation.ndjson").read_text().splitlines() if l.strip()]


def saved_rows(o_idx: int) -> set[int]:
    for l in (SRC / "TOP250" / "generation.ndjson").read_text().splitlines():
        if l.strip():
            b = json.loads(l)["body"]
            if b["origin_index"] == o_idx:
                return set(np.load(SRC / "TOP250" / "gen" / b["predictions_file"])["rows"].tolist())
    return set()


# ---- stage: basis ----------------------------------------------------------------------------------------------------------------------------------
def factor_events(adj, raw, rows, i):
    """largest relative change of the adjustment factor adj/raw on sessions i+1 .. i+H (a re-basing / provider adjustment inside the return window)."""
    with np.errstate(all="ignore"):
        f = adj[rows, i: i + H + 1] / raw[rows, i: i + H + 1]
        ch = np.abs(f[:, 1:] / f[:, :-1] - 1.0)
    return np.nan_to_num(np.nanmax(np.where(np.isfinite(ch), ch, 0.0), axis=1), nan=0.0)


def jump_in_window(close, rows, i):
    """True where the adjusted series has a single-day ratio <= 0.65 or >= 1.6 between the entry session and the exit (an unadjusted corporate action
    or a genuine extreme move; the archive cannot tell them apart without a corporate-action record)."""
    with np.errstate(all="ignore"):
        w = close[rows, i: i + H + 1]
        r = w[:, 1:] / w[:, :-1]
    return np.any((r <= 0.65) | (r >= 1.6), axis=1)


def stage_basis() -> dict:
    import replay_earnings as RE
    from app.forecast import panelfeat as PF
    c = ctx()
    p, bp, row_of, st_of, info, f30, bf = c["p"], c["bp"], c["row_of"], c["st_of"], c["info"], c["f30"], c["bf"]
    yP = RE.exec_log(p)
    issued, avail = load_issued(), load_avail()
    ix = {d: k for k, d in enumerate(bp.dates)}
    origins = [ix[o] for o in issued]
    common, cls_of, feat_diff, elig_agree = {}, {}, defaultdict(list), Counter()
    ret_rows = []
    for o, iss in issued.items():
        i = ix[o]
        y, stt = avail[o]
        rows, st = row_of[iss], st_of[iss]
        has = st >= 0
        for k in np.where(has)[0]:
            elig_agree[(True, bool(f30["eligible"][st[k], i]))] += 1
        yp = np.where(has, yP[np.where(has, st, 0), i], np.nan)
        m = has & np.isfinite(y) & np.isfinite(yp)
        if not m.any():
            continue
        fx = factor_events(bp.close, bp.raw_close, rows[m], i)
        fp = factor_events(p.close, p.raw_close, st[m], i)
        big = np.maximum(fx, fp)
        cl = np.where(big > 0.05, "CORPORATE_ACTION", np.where(big > 0.001, "DIVIDEND_LIKE", "ORDINARY"))
        jx, jp = jump_in_window(bp.close, rows[m], i), jump_in_window(p.close, st[m], i)
        jcl = np.where(jx & ~jp, "EXCHANGE_ONLY_JUMP", np.where(jp & ~jx, "PROVIDER_ONLY_JUMP", np.where(jx & jp, "BOTH_JUMP", "NO_JUMP")))
        common[i] = (y[m], yp[m], cl, jcl)
        if o in set(exposed()):
            for fn in PF.FEATURES:
                a_, b_ = bf["X"][fn][rows[m], i], f30["X"][fn][st[m], i]
                ok = np.isfinite(a_) & np.isfinite(b_)
                feat_diff[fn].append((a_[ok], b_[ok]))
            for k, kk in enumerate(np.where(m)[0]):
                ret_rows.append((o, info[int(iss[kk])]["symbols"][-1], p.tickers[st[kk]], float(pp(y[m][k]) - pp(yp[m][k])), cl[k] + "/" + jcl[k], float(fx[k]), float(fp[k]), int(rows[kk]), int(st[kk]), int(i)))
    # history pools on the common rows of each basis (all grid origins), then scores on the exposed origins
    by_x = {i: v[0] for i, v in common.items()}
    by_p = {i: v[1] for i, v in common.items()}
    og = sorted(common)
    hx, hp = matured_median(by_x, og), matured_median(by_p, og)
    ex_idx = {ix[o] for o in exposed()}
    cells = {f"{b}_{f}_{g}": [] for b in ("EXCHANGE", "PROVIDER") for f in ("ZERO", "HIST_MEDIAN") for g in GROUPS}
    rdiff = defaultdict(list)
    for i in og:
        if i not in ex_idx or i not in hx or hx[i][1] < 1000:
            continue
        yx, yp, cl, jcl = common[i]
        for g in GROUPS:
            s = np.ones(len(cl), bool) if g == "ALL" else ((cl == g) if g in ("ORDINARY", "DIVIDEND_LIKE", "CORPORATE_ACTION") else ((jcl == g) if g in JUMPS else ((cl == g.split("+")[0]) & (jcl == "NO_JUMP"))))
            if s.sum() == 0:
                continue
            rdiff[g].append(pp(yx[s]) - pp(yp[s]))
            for b, yy, hh in (("EXCHANGE", yx, hx), ("PROVIDER", yp, hp)):
                act = pp(yy[s])
                cells[f"{b}_ZERO_{g}"].append(cell(np.zeros(int(s.sum())), act))
                cells[f"{b}_HIST_MEDIAN_{g}"].append(cell(np.full(int(s.sum()), hh[i][0]), act))
    sc = summarise(cells)
    feats = {}
    for fn, lst in feat_diff.items():
        a_ = np.concatenate([x[0] for x in lst])
        b_ = np.concatenate([x[1] for x in lst])
        feats[fn] = {"rows": int(len(a_)), "median_abs_diff": float(np.median(np.abs(a_ - b_))), "p99_abs_diff": float(np.quantile(np.abs(a_ - b_), 0.99)), "corr": float(np.corrcoef(a_, b_)[0, 1])}
    rd = {g: (lambda v: {"rows": int(len(v)), "mean_pp": float(v.mean()), "median_pp": float(np.median(v)), "mean_abs_pp": float(np.abs(v).mean()), "share_abs_gt_0_5pp": float((np.abs(v) > 0.5).mean()),
                         "share_abs_gt_5pp": float((np.abs(v) > 5).mean())})(np.concatenate(l)) for g, l in rdiff.items()}
    ret_rows.sort(key=lambda r: -abs(r[3]))
    ex = c["aud"]["exdates"]
    kept = c["aud"]["kept_idents"]
    traces = []
    pick = [r for r in ret_rows if r[4].endswith("EXCHANGE_ONLY_JUMP")][:8] + [r for r in ret_rows if r[4].endswith("PROVIDER_ONLY_JUMP")][:6] + [r for r in ret_rows if r[4].endswith("/NO_JUMP")][:6]
    for o, sym, tick, d, cl, fx, fp, r, s_, i in pick:
        idv = int(kept[r])
        evs = ex[(ex["ident"] == idv) & (ex["s"] > i) & (ex["s"] <= i + H)]
        with np.errstate(all="ignore"):
            pf = p.close[s_, i: i + H + 1] / p.raw_close[s_, i: i + H + 1]
            pch = [(bp.dates[i + 1 + k], round(float(v), 4)) for k, v in enumerate(pf[1:] / pf[:-1]) if np.isfinite(v) and abs(v - 1) > 0.001]
        traces.append({"origin": o, "exchange_symbol": sym, "store_ticker": tick, "exchange_minus_provider_pp": round(d, 3), "class": cl,
                       "exchange_rebasing_records": [(str(e.date), round(float(e.rebase_ratio), 4)) for e in evs.itertuples()], "provider_factor_changes": pch,
                       "raw_close_exchange_vs_store_at_entry": [float(bp.raw_close[r, i + 1]) if np.isfinite(bp.raw_close[r, i + 1]) else None, float(p.raw_close[s_, i + 1]) if np.isfinite(p.raw_close[s_, i + 1]) else None]})
    cls_counts = Counter(r[4].split("/")[0] for r in ret_rows)
    jump_counts = Counter()
    for i in og:
        if i in ex_idx:
            jump_counts.update(common[i][3].tolist())
    body = {"status": "HISTORICAL_REPLAY", "common_rows_exposed": len(ret_rows), "class_counts_exposed": dict(cls_counts), "jump_counts_exposed": dict(jump_counts), "eligibility_agreement_store_given_exchange_issued": {f"{k[0]}|{k[1]}": v for k, v in elig_agree.items()},
            "feature_inputs": feats, "executable_return_diff_exchange_minus_provider": rd, "scores": sc,
            "paired_exchange_minus_provider_mae": {g: {f: paired(cells[f"EXCHANGE_{f}_{g}"], cells[f"PROVIDER_{f}_{g}"]) if len(cells[f"EXCHANGE_{f}_{g}"]) > 30 else None for f in ("ZERO", "HIST_MEDIAN")} for g in GROUPS},
            "largest_discrepancies": traces}
    (OUT / "basis.json").write_text(json.dumps(body, indent=1, default=str))
    log("basis", {g: round(v["mean_pp"], 4) for g, v in rd.items()}, dict(cls_counts))
    return body


# ---- stage: benchmark ------------------------------------------------------------------------------------------------------------------------------
def stage_benchmark() -> dict:
    c = ctx()
    bp, row_of, st_of, info = c["bp"], c["row_of"], c["st_of"], c["info"]
    issued, avail = load_issued(), load_avail()
    ix = {d: k for k, d in enumerate(bp.dates)}
    og = sorted(ix[o] for o in issued)
    pool = {ix[o]: avail[o][0][np.isfinite(avail[o][0])] for o in issued}
    hm = matured_median(pool, og)
    exp = exposed()
    groups = ("PREVIOUSLY_COVERED", "NEWLY_COVERED", "UNION")
    variants = ("AS_BUILT", "SCREENED_NO_JUMP")
    cells = {f"{v}_{g}_{f}": [] for v in variants for g in groups for f in ("ZERO", "HIST_MEDIAN")}
    screened_out = Counter()
    cov = {g: {"issued": 0, "scored": 0, "terminal_unknown": 0, "issuers": set(), "date_cov": []} for g in groups}
    for o in exp:
        i = ix[o]
        iss = issued[o]
        y, st = avail[o]
        sv = saved_rows(i)
        prev = np.array([st_of[a] >= 0 and int(st_of[a]) in sv for a in iss], bool)
        jx = jump_in_window(bp.close, row_of[iss], i)
        for g, msk in (("PREVIOUSLY_COVERED", prev), ("NEWLY_COVERED", ~prev), ("UNION", np.ones(len(iss), bool))):
            sc = msk & np.isfinite(y)
            cov[g]["issued"] += int(msk.sum())
            cov[g]["scored"] += int(sc.sum())
            cov[g]["terminal_unknown"] += int((msk & np.char.startswith(st.astype(str), "TERMINAL")).sum())
            cov[g]["issuers"] |= {int(a) for a in iss[sc]}
            if msk.sum():
                cov[g]["date_cov"].append(sc.sum() / msk.sum())
            if sc.sum() == 0 or i not in hm or hm[i][1] < 1000:
                continue
            screened_out[g] += int((sc & jx).sum())
            for v, sel in (("AS_BUILT", sc), ("SCREENED_NO_JUMP", sc & ~jx)):
                if sel.sum() == 0:
                    continue
                act = pp(y[sel])
                cells[f"{v}_{g}_ZERO"].append(cell(np.zeros(int(sel.sum())), act))
                cells[f"{v}_{g}_HIST_MEDIAN"].append(cell(np.full(int(sel.sum()), hm[i][0]), act))
    s = summarise(cells)
    covo = {g: {"issued_stock_dates": v["issued"], "scored_stock_dates": v["scored"], "coverage": v["scored"] / max(1, v["issued"]), "terminal_unknown_in_denominator": v["terminal_unknown"],
                "issuers_scored": len(v["issuers"]), "min_date_coverage": float(min(v["date_cov"])), "median_date_coverage": float(np.median(v["date_cov"]))} for g, v in cov.items()}
    body = {"status": "HISTORICAL_REPLAY", "basis": "EXCHANGE_ARCHIVE", "comparator": "HIST_MEDIAN: pooled median simple return of every issued-and-scored row of matured grid origins from 2012 (j + 22 <= i)",
            "exposed_origins": len(exp), "scores": s, "coverage": covo,
            "rows_with_a_jump_in_the_return_window": dict(screened_out),
            "paired_median_minus_zero_mae": {f"{v}_{g}": paired(cells[f"{v}_{g}_HIST_MEDIAN"], cells[f"{v}_{g}_ZERO"]) for v in variants for g in groups}}
    (OUT / "benchmark.json").write_text(json.dumps(body, indent=1))
    log("benchmark", {k: (round(v["mae_pp"], 4), v["dates"]) for k, v in s.items() if v})
    return body


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("freeze", "availability", "basis", "benchmark", "all"))
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    stages = {"freeze": stage_freeze, "availability": stage_availability, "basis": stage_basis, "benchmark": stage_benchmark}
    for s_ in (stages if a.stage == "all" else [a.stage]):
        stages[s_]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
