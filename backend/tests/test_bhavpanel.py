from __future__ import annotations

import datetime as dt
import gzip
import io
import zipfile

import numpy as np
import pandas as pd

from app.forecast import bhavpanel as BP


def zip_of(rows: list[dict], fmt: str = "old") -> bytes:
    if fmt == "old":
        df = pd.DataFrame([{"SYMBOL": r["symbol"], "SERIES": r.get("series", "EQ"), "OPEN": r["open"], "HIGH": r["high"], "LOW": r["low"], "CLOSE": r["close"], "LAST": r["close"], "PREVCLOSE": r["prev"],
                            "TOTTRDQTY": r.get("qty", 1000), "TOTTRDVAL": r.get("value", 1e6), "TIMESTAMP": "x", "ISIN": r.get("isin")} for r in rows])
    else:
        df = pd.DataFrame([{"TckrSymb": r["symbol"], "SctySrs": r.get("series", "EQ"), "OpnPric": r["open"], "HghPric": r["high"], "LwPric": r["low"], "ClsPric": r["close"], "PrvsClsgPric": r["prev"],
                            "TtlTradgVol": r.get("qty", 1000), "TtlTrfVal": r.get("value", 1e6), "ISIN": r.get("isin")} for r in rows])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x.csv", df.to_csv(index=False))
    return buf.getvalue()


def row(sym, c, prev, isin=None, value=1e6, series="EQ", qty=1000):
    return {"symbol": sym, "open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "prev": prev, "isin": isin, "value": value, "series": series, "qty": qty}


def test_parse_handles_both_formats_and_drops_bad_rows():
    rows = [row("AAA", 10, 9.9, "INE000A01011"), row("BBB", 20, 20, series="SM"), row("CCC", 0, 5), row("DDD", 5, 5, series="BE"), {**row("EEE", 5, 5), "high": 4, "low": 6}, row("ZZZ", 7, 7, series="BZ")]
    for fmt in ("old", "udiff"):
        df = BP.parse_zip(zip_of(rows, fmt))
        assert sorted(df["symbol"]) == ["AAA", "DDD", "ZZZ"], fmt                      # EQ, BE and BZ (a surveillance move is not a delisting) are kept; SME series, bad rows are not
        assert df.loc[df["symbol"] == "AAA", "isin"].iloc[0] == "INE000A01011" and list(df.columns) == list(BP.COLS)


def make_world(tmp_path, D=200):
    dates = []
    d = dt.date(2015, 1, 1)
    while len(dates) < D:
        if d.weekday() < 5:
            dates.append(d)
        d += dt.timedelta(days=1)
    store = tmp_path / "hist"
    store.mkdir()
    idx = pd.DatetimeIndex(dates)
    bench = pd.DataFrame({"Open": 1000.0, "High": 1010.0, "Low": 990.0, "Close": np.linspace(1000, 1100, D), "Adj Close": np.linspace(1000, 1100, D), "Volume": 1e6}, index=idx)
    with gzip.open(store / "^NSEI.csv.gz", "wt") as fh:
        bench.to_csv(fh)
    zdir = tmp_path / "zips"
    zdir.mkdir()
    return dates, store, zdir


def test_survivorship_free_panel_identities_splits_gaps_and_delistings(tmp_path):
    dates, store, zdir = make_world(tmp_path)
    prices = {}
    for i, d in enumerate(dates):
        rows = []
        for k in range(60):                                                    # 60 filler liquid names so every file passes the size guard
            rows.append(row(f"F{k:02d}", 100 + k, 100 + k, f"INE{k:03d}F01010", value=5e6 + k))
        rows.append(row("SURV", 100.0, 100.0, "INE111S01010", value=9e6))
        if i < 120:                                                            # DEAD stops trading at session 120 (delisted)
            rows.append(row("DEAD", 50.0, 50.0, "INE222D01010", value=8e6))
        if i < 90:                                                             # OLDN renamed to NEWN at session 95 (ISIN carries over)
            rows.append(row("OLDN", 70.0, 70.0, "INE333R01010", value=7e6))
        elif i >= 95:
            rows.append(row("NEWN", 70.0, 70.0, "INE333R01010", value=7e6))
        if i < 40 or i >= 150:                                                 # REUSE: ticker REUSE used by two different companies with a 110-session gap
            rows.append(row("REUSE", 30.0 if i < 40 else 400.0, 30.0 if i < 40 else 400.0, "INE555A01010" if i < 40 else "INE666B01010", value=5.5e6))
        (zdir / f"{d.isoformat()}.zip").write_bytes(zip_of(rows))
    p, info = BP.build_panel(zdir, store, min_sessions=20, liquid_top=200, trailing=10)
    t = {s: k for k, s in enumerate(p.tickers)}
    # survivorship: DEAD is in the panel before its delisting and NaN after
    k = t["DEAD"]
    assert np.isfinite(p.close[k, :120]).all() and np.isnan(p.close[k, 120:]).all()
    # rename joined: OLDN and NEWN form ONE identity (last symbol name), continuous over the gap of 5 sessions
    assert "OLDN" not in t and "NEWN" in t and info["rename_joins"] >= 1
    kn = t["NEWN"]
    assert np.isfinite(p.close[kn, :90]).all() and np.isnan(p.close[kn, 90:95]).all() and np.isfinite(p.close[kn, 95:]).all()
    # reused ticker: two identities
    assert "REUSE" in t and "REUSE#2" in t
    assert np.allclose(np.diff(p.close[t["SURV"]]), 0.0)
    assert info["zip_files"] == len(dates) and info["skipped_files"] == 0


def test_a_real_ex_date_prevclose_rebase_gives_a_flat_adjusted_series(tmp_path):
    dates, store, zdir = make_world(tmp_path, D=80)
    for i, d in enumerate(dates):
        rows = [row(f"F{k:02d}", 100 + k, 100 + k, f"INE{k:03d}F01010", value=5e6 + k) for k in range(60)]
        close = 100.0 if i < 40 else 50.0
        prev = close                                                           # on the ex-date (i == 40) NSE shows PREVCLOSE already re-based to 50, so close/prevclose = 1 on every day
        rows.append(row("SPLT", close, prev, "INE444S01010", value=6e6))
        (zdir / f"{d.isoformat()}.zip").write_bytes(zip_of(rows))
    p, _, aud = BP.build_panel(zdir, store, min_sessions=20, liquid_top=200, trailing=10, audit=True)
    k = list(p.tickers).index("SPLT")
    assert np.allclose(np.diff(p.close[k]), 0.0, atol=1e-9)                    # no spurious -50% return
    assert p.raw_close[k, 39] == 100.0 and p.raw_close[k, 40] == 50.0
    ex = aud["exdates"]
    assert list(ex["symbol"]) == ["SPLT"] and abs(float(ex["rebase_ratio"].iloc[0]) - 0.5) < 1e-9 and ex["date"].iloc[0] == dates[40].isoformat()     # the exchange re-based PREVCLOSE on the ex-date: detected, with its ratio
    tab = aud["identities"]
    assert int(tab.loc[tab["symbol"] == "SPLT", "n_days"].iloc[0]) == 80 and aud["isin_share_by_year"].iloc[0] == 1.0


def test_liquidity_inclusion_drops_a_name_that_never_ranks_high(tmp_path):
    dates, store, zdir = make_world(tmp_path, D=100)
    for i, d in enumerate(dates):
        rows = [row(f"F{k:02d}", 100, 100, f"INE{k:03d}F01010", value=1e7 + k * 1e5) for k in range(60)]
        rows.append(row("TINY", 10, 10, "INE999T01010", value=1.0))
        (zdir / f"{d.isoformat()}.zip").write_bytes(zip_of(rows))
    p, info = BP.build_panel(zdir, store, min_sessions=20, liquid_top=40, trailing=10)
    assert "TINY" not in p.tickers and info["identities_kept"] <= 41


def _filler(i, D=None):
    return [row(f"F{k:02d}", 100 + k, 100 + k, f"INE{k:03d}F01010", value=5e6 + k) for k in range(60)]


def test_unadjusted_split_is_detected_by_the_volume_signature_but_a_real_crash_is_not(tmp_path):
    dates, store, zdir = make_world(tmp_path, D=120)
    for i, d in enumerate(dates):
        rows = _filler(i)
        # SPLIT: raw close halves on session 60 and PREVCLOSE is NOT re-based (prev = previous raw close); quantity doubles (the share count doubled)
        rows.append({**row("SPLT", 100.0 if i < 60 else 50.0, 100.0 if i <= 60 else 50.0, "INE444S01010", value=6e6), "qty": 1000 if i < 60 else 2000})
        # CRASH: raw close halves on session 60, PREVCLOSE is the previous close, quantity unchanged: a real -50% move
        rows.append({**row("CRSH", 100.0 if i < 60 else 50.0, 100.0 if i <= 60 else 50.0, "INE555C01010", value=6e6), "qty": 1000})
        (zdir / f"{d.isoformat()}.zip").write_bytes(zip_of(rows))
    p, info = BP.build_panel(zdir, store, min_sessions=20, liquid_top=200, trailing=10)
    t = {s: k for k, s in enumerate(p.tickers)}
    # on the split day the exchange file's PREVCLOSE is the old price: without the signature the series would drop 50%
    assert abs(p.close[t["SPLT"], 60] / p.close[t["SPLT"], 59] - 1.0) < 1e-9 and info["split_signature_events"] >= 1
    assert abs(p.close[t["CRSH"], 60] / p.close[t["CRSH"], 59] - 0.5) < 1e-9                     # the genuine crash stays a -50% return
    off, _ = BP.build_panel(zdir, store, min_sessions=20, liquid_top=200, trailing=10, split_signature=False)
    assert abs(off.close[list(off.tickers).index("SPLT"), 60] / off.close[list(off.tickers).index("SPLT"), 59] - 0.5) < 1e-9      # the artefact the signature removes


def test_symbol_change_file_joins_a_rename_without_isin_but_not_across_conflicting_isins(tmp_path):
    import pandas as pd
    dates, store, zdir = make_world(tmp_path, D=160)
    for i, d in enumerate(dates):
        rows = _filler(i)
        if i < 80:
            rows.append(row("OLDA", 70.0, 70.0, None, value=7e6))                              # pre-ISIN era: no ISIN, so the ISIN rule cannot join it
        else:
            rows.append(row("NEWA", 70.0, 70.0, None, value=7e6))
        if i < 80:
            rows.append(row("OLDB", 70.0, 70.0, "INE901B01010", value=7e6))
        else:
            rows.append(row("NEWB", 70.0, 70.0, "INE902B01010", value=7e6))                   # a different ISIN: a rename is not assumed
        (zdir / f"{d.isoformat()}.zip").write_bytes(zip_of(rows))
    sc = pd.DataFrame({"old": ["OLDA", "OLDB"], "new": ["NEWA", "NEWB"], "date": [dates[80].isoformat(), dates[80].isoformat()]})
    p, info = BP.build_panel(zdir, store, min_sessions=20, liquid_top=200, trailing=10, symbol_changes=sc)
    t = {s: k for k, s in enumerate(p.tickers)}
    assert "OLDA" not in t and "NEWA" in t and np.isfinite(p.close[t["NEWA"], :]).all()          # joined into one identity through the symbol-change evidence
    assert "OLDB" in t and "NEWB" in t and np.isnan(p.close[t["OLDB"], 80:]).all()               # conflicting ISINs: kept apart
    p0, _ = BP.build_panel(zdir, store, min_sessions=20, liquid_top=200, trailing=10)
    assert "OLDA" in list(p0.tickers) and "NEWA" in list(p0.tickers)                             # without the file the pre-ISIN rename stays fragmented


def test_neutralise_threshold_bracket_removes_unresolved_big_moves_but_the_default_keeps_them(tmp_path):
    dates, store, zdir = make_world(tmp_path, D=120)
    for i, d in enumerate(dates):
        rows = _filler(i)
        rows.append({**row("BIG", 100.0 if i < 60 else 40.0, 100.0 if i <= 60 else 40.0, "INE777B01010", value=6e6), "qty": 1000})        # -60% with unchanged quantity: no split signature
        (zdir / f"{d.isoformat()}.zip").write_bytes(zip_of(rows))
    keep, _ = BP.build_panel(zdir, store, min_sessions=20, liquid_top=200, trailing=10)
    neut, _ = BP.build_panel(zdir, store, min_sessions=20, liquid_top=200, trailing=10, neutralize_threshold=0.35)
    k = list(keep.tickers).index("BIG")
    assert abs(keep.close[k, 60] / keep.close[k, 59] - 0.4) < 1e-9                           # kept: pessimistic bound
    assert abs(neut.close[k, 60] / neut.close[k, 59] - 1.0) < 1e-9                           # neutralised: optimistic bound
