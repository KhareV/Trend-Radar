#!/usr/bin/env python3
"""Audit of the historical (bhavcopy-built) panel BEFORE it may be called survivorship-free: session coverage, identifier reliability, corporate-action handling and terminal outcomes, using NSE's own master files
(delisted.csv, symbolchange.csv, EQUITY_L.csv) as independent evidence. It records unresolved gaps explicitly; it never repairs the panel silently. Output: private-data/research/pit/pit-audit.json and
docs/forecasting/final-plan/PIT_PANEL_AUDIT.md. Local files only."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import bhavpanel as BP         # noqa: E402
from long_run import BASE                        # noqa: E402

PIT = BASE / "pit"
MASTER = BASE / "nse-master"


def parse_d(s):
    for f in ("%d-%b-%y", "%d-%b-%Y", "%d-%B-%Y"):
        try:
            return dt.datetime.strptime(str(s).strip(), f).date()
        except ValueError:
            continue
    return None


def main() -> None:
    sc_ = BP.load_symbol_changes(MASTER / "symbolchange.csv", "2007-06-01")
    panel, info, aud = BP.build_panel(BASE / "nse-bhavcopy", BASE / "history-max", audit=True, symbol_changes=sc_)
    dates = aud["dates"]
    pos = {d: i for i, d in enumerate(dates)}
    out: dict = {"build": info}
    # 1. session coverage: sessions of the benchmark calendar (Yahoo ^NSEI) without a parsed bhavcopy file
    files = {p.stem for p in (BASE / "nse-bhavcopy").glob("2*.zip")}
    absent = {json.loads(l)["date"] for f in (BASE / "nse-bhavcopy").glob("manifest-*.ndjson") for l in f.read_text().splitlines() if l.strip() and json.loads(l).get("status") == "absent"}
    missing = [d for d in dates if d not in files]
    extra_files = sorted(files - set(dates))
    out["coverage"] = {"benchmark_sessions": len(dates), "files": len(files), "benchmark_sessions_without_a_file": len(missing), "missing_sample": missing[:15], "files_on_non_benchmark_days": len(extra_files),
                       "extra_sample": extra_files[:10], "weekdays_recorded_absent": len(absent), "absent_that_are_benchmark_sessions": sorted(d for d in absent if d in pos)[:15]}
    # 2. identifiers
    tab = aud["identities"]
    sym_multi = tab.groupby("symbol").size()
    out["identifiers"] = {"isin_share_of_rows_by_year": {y: round(float(v), 3) for y, v in aud["isin_share_by_year"].items()}, "securities_with_bars_by_year": {y: int(v) for y, v in aud["symbols_by_year"].items()},
                          "identities": int(len(tab)), "symbols_with_more_than_one_identity": int((sym_multi > 1).sum()), "rename_joins_made": info["rename_joins"],
                          "identities_without_any_isin": int(tab["first_isin"].isna().sum())}
    sc = pd.read_csv(MASTER / "symbolchange.csv", encoding="latin-1")
    sc.columns = [c.strip() for c in sc.columns]
    sc["d"] = sc["EFFECTIVE DATE"].map(parse_d)
    name = sc["NAME OF THE COMPANY"].astype(str)
    sc = sc[~name.str.contains(r"\bMF\b|FTF|ETF|FUND|SERIES|PLAN", case=False, regex=True) & sc["d"].notna()]
    sc = sc[sc["d"] >= dt.date.fromisoformat(dates[0])]
    by_sym_end = {}
    for r in tab.itertuples():
        for s in str(r.symbols).split("|"):
            by_sym_end.setdefault(s, []).append((int(r.Index), int(r.start), int(r.end)))
    joined = unjoined = not_found = 0
    for r in sc.itertuples():
        old, new = str(r[2]).strip(), str(r[3]).strip()
        a, b = by_sym_end.get(old), by_sym_end.get(new)
        if not a or not b:
            not_found += 1
            continue
        if any(x[0] == y[0] for x in a for y in b):
            joined += 1
        else:
            unjoined += 1
    out["identifiers"]["symbol_changes_in_nse_master_since_panel_start"] = int(len(sc))
    out["identifiers"]["symbol_change_events_both_symbols_in_panel"] = {"joined_into_one_identity": joined, "NOT_joined": unjoined, "one_symbol_not_in_panel": not_found}
    # 3. corporate actions (exchange PREVCLOSE re-base)
    ex = aud["exdates"]
    ex["year"] = ex["date"].str[:4]
    ratios = ex["rebase_ratio"].round(2).value_counts().head(12)
    out["corporate_actions"] = {"rebase_events_total": int(len(ex)), "by_year": {y: int(v) for y, v in ex.groupby("year").size().items()}, "most_common_ratios": {str(k): int(v) for k, v in ratios.items()},
                                "events_with_abs_adjusted_daily_move_over_35pct": None}
    C = panel.close
    with np.errstate(all="ignore"):
        r = C[:, 1:] / C[:, :-1] - 1.0
    big = np.argwhere(np.isfinite(r) & (np.abs(r) > 0.35))
    out["corporate_actions"]["events_with_abs_adjusted_daily_move_over_35pct"] = int(len(big))
    out["corporate_actions"]["big_move_examples"] = [{"ticker": panel.tickers[i], "date": panel.dates[j + 1], "move": round(float(r[i, j]), 3)} for i, j in big[:12]]
    # 4. terminal outcomes
    last = len(dates) - 1
    ended = tab[tab["end"] < last - 5].copy()
    dl = pd.read_csv(MASTER / "delisted.csv", encoding="latin-1").iloc[:, :4]
    dl.columns = ["symbol", "company", "date", "type"]
    dl["d"] = dl["date"].map(parse_d)
    dl_by = {s: d for s, d in zip(dl["symbol"].astype(str).str.strip(), dl["d"])}
    types = {s: str(t).strip() for s, t in zip(dl["symbol"].astype(str).str.strip(), dl["type"])}
    expl = {"delisted_csv": 0, "symbol_change_old": 0, "unexplained": 0}
    sc_old = set(sc["OLD SYMBOL"].astype(str).str.strip())
    by_cause = {"delisted_csv": [], "symbol_change_old": [], "unexplained": []}
    for r_ in ended.itertuples():
        end_d = dt.date.fromisoformat(dates[int(r_.end)])
        syms = str(r_.symbols).split("|")
        d_hit = next((dl_by[s] for s in syms if s in dl_by and dl_by[s] and abs((dl_by[s] - end_d).days) <= 120), None)
        if d_hit:
            expl["delisted_csv"] += 1
            by_cause["delisted_csv"].append(r_.last20_return)
        elif any(s in sc_old for s in syms):
            expl["symbol_change_old"] += 1
            by_cause["symbol_change_old"].append(r_.last20_return)
        else:
            expl["unexplained"] += 1
            by_cause["unexplained"].append(r_.last20_return)
    # exits that are really series moves: does an ended identity's symbol keep trading in ANOTHER series (BZ, SM, ST, T, ...) after its last EQ/BE session?
    import io
    import zipfile
    last_other: dict[str, int] = {}
    for fn in sorted((BASE / "nse-bhavcopy").glob("2*.zip")):
        s_i = pos.get(fn.stem)
        if s_i is None:
            continue
        try:
            z = zipfile.ZipFile(fn)
            df = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), encoding="latin-1", low_memory=False)
        except Exception:                                   # noqa: BLE001
            continue
        df.columns = [c.strip() for c in df.columns]
        sym_c, ser_c = ("TckrSymb", "SctySrs") if "TckrSymb" in df.columns else ("SYMBOL", "SERIES")
        other = df.loc[~df[ser_c].astype(str).str.strip().isin(BP.SERIES), sym_c].astype(str).str.strip()
        for sname in other.unique():
            last_other[sname] = s_i
    moved_series = 0
    for r_ in ended.itertuples():
        syms = str(r_.symbols).split("|")
        if any(last_other.get(s_, -1) > int(r_.end) for s_ in syms):
            moved_series += 1
    expl["moved_to_another_series_after_exit"] = moved_series
    ended["year"] = [dates[int(e)][:4] for e in ended["end"]]
    out["terminal_outcomes"] = {"identities_ended_before_the_last_session": int(len(ended)), "by_end_year": {y: int(v) for y, v in ended.groupby("year").size().items()}, "explained_by": expl,
                                "median_last20_return_by_cause": {k: (round(float(np.nanmedian(v)), 3) if v else None) for k, v in by_cause.items()},
                                "share_ending_with_last20_return_below_minus_30pct": round(float((ended["last20_return"] < -0.30).mean()), 3), "delisted_csv_last_entry": str(dl["d"].dropna().max()),
                                "note": "delisted.csv stops in Nov 2020: exits after that date can only be inferred from the last trade; no delisting payoff exists in any file"}
    kept = set(aud["kept_idents"])
    out["panel_scope"] = {"identities_in_bhavcopy": int(len(tab)), "identities_kept_in_panel_liquid_top700_ever": int(len(kept)), "kept_that_ended_before_the_last_session": int(sum(1 for i in kept if tab.loc[i, "end"] < last - 5))}
    (PIT / "pit-audit.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, indent=1, default=str)[:6000])


if __name__ == "__main__":
    main()
