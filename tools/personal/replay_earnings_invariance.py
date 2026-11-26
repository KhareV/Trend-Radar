#!/usr/bin/env python3
"""Invariance and sensitivity checks of the earnings replay on DISPOSABLE copies of the real stored data (nothing on disk is changed, nothing is written to any journal or to replay-v18/).
 (a) POISON: every filing record (originals AND revisions) published after the origin cutoff is overwritten with absurd values and an extra post-cutoff revision of an already-used quarter is added; every price, volume and
     benchmark value after the origin is overwritten -> the earnings features of the origin (all stocks) and the generated predictions of ALL models must be identical to the clean run.
 (b) SENSITIVITY CONTROL: a deliberately ELIGIBLE change (the displayed filing, published before the cutoff, with its net profit tripled) must change that stock's earnings features and its R_EARN prediction while leaving
     R_BASE untouched -> proves the check is able to fail.
 (c) REVISION: a revision published AFTER the cutoff of a quarter already in the state must not replace the original vintage at the origin; the same revision published BEFORE the cutoff must.
Usage: backend/.venv312/bin/python tools/personal/replay_earnings_invariance.py [--origin YYYY-MM-DD] [--ticker SYMBOL.NS]; defaults to the stored example. Exit code 0 only if every check passes."""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import replay_earnings as RE                              # noqa: E402
from app.forecast import announce as AN                   # noqa: E402
from app.forecast import earnings as EA                   # noqa: E402
from replay_invariance import poison                      # noqa: E402


def same(a: np.ndarray, b: np.ndarray) -> bool:
    return bool(np.array_equal(np.nan_to_num(a, nan=-9e9), np.nan_to_num(b, nan=-9e9)))


def features_at(records, p, i):
    e, cov = EA.compute(records, p.tickers, p.dates)
    return {k: e[k][:, i].copy() for k in EA.FEATURES}, cov[:, i].copy()


def poison_records(records, p, i):
    out = copy.deepcopy(records)
    n = 0
    for r in out:
        s = AN.assign_session(dt.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S"), p.dates)
        if s is not None and s > i:
            for k in ("sales", "total_income", "net_profit", "pbt", "expenses"):
                if r["items"].get(k) is not None:
                    r["items"][k] = r["items"][k] * 9.0 + 7e9
            n += 1
    # a post-cutoff REVISION of an already-used quarter for every stock that has one
    seen = {}
    for r in records:
        s = AN.assign_session(dt.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S"), p.dates)
        if s is not None and s <= i:
            seen[(r["symbol"], r["basis"], r["period_end"])] = r
    cut_t = dt.datetime.strptime(p.dates[i] + " 15:30:00", "%Y-%m-%d %H:%M:%S")
    for key, r in list(seen.items())[:4000]:
        rv = copy.deepcopy(r)
        rv["seq"] = "ZREV" + rv["seq"]
        rv["publish"] = (cut_t + dt.timedelta(days=2, hours=3)).strftime("%Y-%m-%d %H:%M:%S")
        rv["items"] = {k: (None if v is None else v * 5.0 + 1e9) for k, v in rv["items"].items()}
        out.append(rv)
        n += 1
    return out, n


def predictions(origin_date: str, panel_hook=None, records_hook=None):
    RE.SMOKE = f"{origin_date}:{origin_date}"
    with tempfile.TemporaryDirectory() as td:
        RE.OUT = Path(td)
        inputs = RE.build_inputs(panel_hook, records_hook)
        RE.generate("ALL", inputs)
        d = Path(td) / "ALL" / "gen"
        z = np.load(next(d.iterdir()))
        return {k: z[k].copy() for k in z.files}, inputs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--origin")
    ap.add_argument("--ticker")
    a = ap.parse_args()
    ex = json.loads((RE.BASE / "replay-v18" / "replay-example.json").read_text())
    origin_date, tick = a.origin or ex["origin_session"], a.ticker or ex["ticker"]
    clean, inputs = predictions(origin_date)
    p, records = inputs[0], inputs[2]
    i = p.dates.index(origin_date)
    ok = True
    # (a) poison every post-cutoff input
    holder = {}

    def rec_hook(recs, pp):
        out, n = poison_records(recs, pp, i)
        holder["n"] = n
        return out
    pois, _ = predictions(origin_date, panel_hook=lambda pp: poison(pp, i + 1), records_hook=rec_hook)
    for k in clean:
        if k.startswith("pred_") or k in ("rows", "matched", "recent", "tv"):
            good = same(clean[k], pois[k])
            ok &= good
            print(f"(a) poisoned post-cutoff filings/revisions ({holder['n']} records) and prices: {k:14s} identical = {good}")
    # feature level, all stocks
    f0, c0 = features_at(records, p, i)
    f1, c1 = features_at(poison_records(records, p, i)[0], p, i)
    good = all(same(f0[k], f1[k]) for k in EA.FEATURES) and bool((c0 == c1).all())
    ok &= good
    print(f"(a) earnings features of all {len(p.tickers)} stocks at the origin identical after poisoning = {good}")
    # (b) sensitivity control: an eligible change must be detected
    sym = tick[:-3] if tick.endswith(".NS") else tick
    k = p.tickers.index(tick)

    def eligible_change(recs):
        out = copy.deepcopy(recs)
        st = RE.latest_state_record(out, sym, p, i, True)[1]
        for r in out:
            if r["seq"] == st["seq"]:
                r["items"]["net_profit"] = r["items"]["net_profit"] * 3.0
        return out
    f2, _ = features_at(eligible_change(records), p, i)
    changed = any(not same(f0[kk][k:k + 1], f2[kk][k:k + 1]) for kk in EA.FEATURES)
    ok &= changed
    print(f"(b) eligible change of the displayed filing changes {tick}'s feature: {changed}  (np_yoy {f0['e_np_yoy'][k]:.4f} -> {f2['e_np_yoy'][k]:.4f})")
    ch, _ = predictions(origin_date, records_hook=lambda recs, pp: eligible_change(recs))
    row = list(ch["tickers"]).index(tick)
    ok &= bool(ch["pred_R_EARN"][row] != clean["pred_R_EARN"][row]) and bool(ch["pred_R_BASE"][row] == clean["pred_R_BASE"][row])
    print(f"(b) {tick} predicted log return: R_EARN {clean['pred_R_EARN'][row]:.6f} -> {ch['pred_R_EARN'][row]:.6f} (must change); R_BASE {clean['pred_R_BASE'][row]:.6f} -> {ch['pred_R_BASE'][row]:.6f} (must not)")
    # (c) revision timing
    st = RE.latest_state_record(records, sym, p, i, True)[1]

    def with_revision(published: str):
        out = copy.deepcopy(records)
        rv = copy.deepcopy(st)
        rv["seq"], rv["publish"] = "ZREVTEST", published
        rv["items"] = {kk: (None if v is None else v * 3.0) for kk, v in rv["items"].items()}
        out.append(rv)
        return out
    after = (dt.datetime.strptime(p.dates[i] + " 15:30:00", "%Y-%m-%d %H:%M:%S") + dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    before = (dt.datetime.strptime(st["publish"], "%Y-%m-%d %H:%M:%S") + dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    fa, _ = features_at(with_revision(after), p, i)
    fb, _ = features_at(with_revision(before), p, i)
    keep = all(same(f0[kk][k:k + 1], fa[kk][k:k + 1]) for kk in EA.FEATURES)
    repl = any(not same(f0[kk][k:k + 1], fb[kk][k:k + 1]) for kk in EA.FEATURES)
    ok &= keep and repl
    print(f"(c) a revision published AFTER the cutoff leaves the original vintage in force: {keep}; the same revision published BEFORE the cutoff replaces it: {repl}")
    print("INVARIANT; the sensitivity control can fail" if ok else "CHECK FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
