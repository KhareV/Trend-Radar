"""Survivorship-free research panel rebuilt from the NSE daily CM bhavcopy archive (docs/forecasting/final-plan work item 5; owner decision ADR-FC-01). Every EQ/BE security that traded on a session is present on that
session, including names that were later delisted, merged or suspended, so membership never depends on surviving to 2026.

Identity. A SYMBOL stream is the sequence of sessions on which one symbol traded; a gap of more than MAX_GAP sessions starts a NEW identity (a reused ticker is a different company). Two streams are joined when the
earlier one's last ISIN equals the later one's first ISIN and the later one starts within MAX_GAP sessions of the earlier one's end (a rename). A face-value change that alters the ISIN under the same symbol stays inside
one stream. Old files (before about 2013) carry no ISIN: those streams are never joined by ISIN, so pre-ISIN renames fragment (disclosed, counted).

Prices. Raw closes are kept as `raw_close`. Daily returns use the EXCHANGE-ADJUSTED previous close of the same file (PREVCLOSE: NSE re-bases it on a corporate-action ex-date), so splits and bonuses do not create jumps; the
adjusted close is the cumulative product of close/prevclose, and open/high/low are scaled by adjusted/raw close of the same day. Dividend treatment depends on the exchange's PREVCLOSE adjustment and is NOT verified here.
A security's last traded price is not its payoff when it leaves (mergers, schemes, liquidations): delisting returns are a sensitivity scenario, never a measurement. Volume = traded quantity."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from .longhist import BENCH, BENCH500, LongPanel, _read

MAX_GAP = 60
SERIES = ("EQ", "BE", "BZ")          # BZ = trade-for-trade surveillance series: a stock moved there keeps trading and is not a delisting
_UDIFF = {"TckrSymb": "symbol", "SctySrs": "series", "OpnPric": "open", "HghPric": "high", "LwPric": "low", "ClsPric": "close", "PrvsClsgPric": "prevclose", "TtlTradgVol": "qty", "TtlTrfVal": "value", "ISIN": "isin"}
_OLD = {"SYMBOL": "symbol", "SERIES": "series", "OPEN": "open", "HIGH": "high", "LOW": "low", "CLOSE": "close", "PREVCLOSE": "prevclose", "TOTTRDQTY": "qty", "TOTTRDVAL": "value", "ISIN": "isin"}
COLS = ("symbol", "series", "open", "high", "low", "close", "prevclose", "qty", "value", "isin")


def parse_zip(raw: bytes) -> pd.DataFrame:
    """one day's EQ/BE rows in a common schema (old and UDiFF formats); rows with non-positive prices or quantity, or high < low, are dropped."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    df = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), encoding="latin-1", low_memory=False)
    df.columns = [c.strip() for c in df.columns]
    m = _UDIFF if "TckrSymb" in df.columns else _OLD
    df = df[[c for c in m if c in df.columns]].rename(columns=m)
    for c in COLS:
        if c not in df.columns:
            df[c] = np.nan if c != "isin" else None
    df["symbol"] = df["symbol"].astype(str).str.strip()
    df["series"] = df["series"].astype(str).str.strip()
    df = df[df["series"].isin(SERIES)].copy()
    for c in ("open", "high", "low", "close", "prevclose", "qty", "value"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["isin"] = df["isin"].map(lambda x: x.strip() if isinstance(x, str) and x.strip() else None)
    df = df[(df["close"] > 0) & (df["prevclose"] > 0) & (df["open"] > 0) & (df["high"] >= df["low"]) & (df["qty"] > 0)]
    return df[list(COLS)].drop_duplicates(subset=["symbol"], keep="last").reset_index(drop=True)      # EQ and BE of one symbol never both trade the same day in practice; keep the last


def identities(all_rows: pd.DataFrame, renames: list[tuple[str, str, int]] | None = None) -> tuple[pd.DataFrame, int]:
    """adds an `ident` column (int) to rows sorted by (symbol, s): streams split at gaps > MAX_GAP, then rename joins by ISIN. Returns (rows, number of joins)."""
    df = all_rows.sort_values(["symbol", "s"], kind="mergesort").reset_index(drop=True)
    new = (df["symbol"] != df["symbol"].shift()) | (df["s"].diff() > MAX_GAP)
    df["stream"] = new.cumsum() - 1
    g = df.groupby("stream", sort=True)
    tab = pd.DataFrame({"start": g["s"].min(), "end": g["s"].max(), "symbol": g["symbol"].first(),
                        "first_isin": g["isin"].agg(lambda x: next((v for v in x if isinstance(v, str) and v), None)), "last_isin": g["isin"].agg(lambda x: next((v for v in reversed(x.tolist()) if isinstance(v, str) and v), None))})
    parent = list(range(len(tab)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    starts = tab.sort_values("start")
    by_first: dict[str, list[int]] = {}
    for k, r in starts.iterrows():
        if isinstance(r["first_isin"], str) and r["first_isin"]:
            by_first.setdefault(r["first_isin"], []).append(int(k))
    joins = 0
    for k, r in tab.iterrows():
        if not (isinstance(r["last_isin"], str) and r["last_isin"]):
            continue
        for j in by_first.get(r["last_isin"], []):
            e = tab.loc[j]
            if j != k and e["symbol"] != r["symbol"] and 0 <= e["start"] - r["end"] <= MAX_GAP and find(j) != find(int(k)):
                parent[find(j)] = find(int(k))
                joins += 1
                break
    # independent evidence: NSE's symbol-change file (old symbol, new symbol, effective session index). Join the old symbol's stream that ends near the date to the new symbol's stream that starts near it, unless both
    # carry different ISINs (an ISIN change under a rename is possible but is not assumed).
    by_sym: dict[str, list[int]] = {}
    for k, r in tab.iterrows():
        by_sym.setdefault(r["symbol"], []).append(int(k))
    for old, new, s_eff in renames or []:
        a = [k for k in by_sym.get(old, []) if s_eff - 45 <= tab.loc[k, "end"] <= s_eff + 15]
        b = [k for k in by_sym.get(new, []) if s_eff - 15 <= tab.loc[k, "start"] <= s_eff + 45]
        for x in a:
            for y in b:
                ia, ib = tab.loc[x, "last_isin"], tab.loc[y, "first_isin"]
                if find(x) != find(y) and (not isinstance(ia, str) or not isinstance(ib, str) or ia == ib):
                    parent[find(y)] = find(x)
                    joins += 1
    df["ident"] = df["stream"].map(lambda s: find(int(s)))
    return df, joins


def build_panel(zip_dir: Path, bench_store: Path, min_sessions: int = 120, liquid_top: int = 700, trailing: int = 60, audit: bool = False, symbol_changes: pd.DataFrame | None = None, split_signature: bool = True, neutralize_threshold: float | None = None):
    bench = _read(bench_store / (BENCH + ".csv.gz"))
    cal = bench["Close"].dropna()
    cal = cal[cal > 0].index
    dates = tuple(d.strftime("%Y-%m-%d") for d in cal)
    pos = {d: i for i, d in enumerate(dates)}
    frames, skipped = [], 0
    for fn in sorted(zip_dir.glob("2*.zip")):
        i = pos.get(fn.stem)
        if i is None:
            skipped += 1
            continue
        try:
            df = parse_zip(fn.read_bytes())
        except (zipfile.BadZipFile, KeyError, ValueError, OSError):
            skipped += 1
            continue
        if len(df) >= 50:
            df["s"] = np.int32(i)
            frames.append(df.drop(columns=["series"]))
    renames = None
    if symbol_changes is not None:
        renames = []
        for r in symbol_changes.itertuples():
            i = pos.get(r.date) if r.date in pos else next((k for k, d in enumerate(dates) if d >= r.date), None)
            if i is not None:
                renames.append((str(r.old).strip(), str(r.new).strip(), i))
    rows, joins = identities(pd.concat(frames, ignore_index=True), renames)
    rows["ex_ratio"] = rows["close"] / rows["prevclose"]
    rows["split_flag"] = False
    if split_signature:
        rows = rows.sort_values(["ident", "s"], kind="mergesort").reset_index(drop=True)
        med = rows.groupby("ident")["qty"].transform(lambda x: x.shift(1).rolling(20, min_periods=10).median())
        vr = rows["qty"] / med
        moved = (rows["ex_ratio"] <= 0.65) | (rows["ex_ratio"] >= 1.6)
        sig = moved & np.isfinite(vr) & (np.abs(np.log(vr) - np.log(1.0 / rows["ex_ratio"])) < np.log(1.6))       # traded quantity scales with the inverse price ratio: the share count changed
        rows["split_flag"] = sig
        rows.loc[sig, "prevclose"] = rows.loc[sig, "close"]                                                         # treated as a corporate action: no return on that day
    if neutralize_threshold is not None:
        # BRACKET variant: every remaining single-day move beyond the threshold is treated as an unresolved corporate action (no return). This also erases GENUINE collapses (for example a fraud revelation), so it is an
        # optimistic bound; the variant without it keeps residual unadjusted splits as fake collapses, a pessimistic bound. Both are reported.
        big = (rows["close"] / rows["prevclose"] - 1.0).abs() > neutralize_threshold
        rows.loc[big, "prevclose"] = rows.loc[big, "close"]
    D = len(dates)
    audit_tables = _audit_tables(rows, dates) if audit else None
    ids = np.sort(rows["ident"].unique())
    n = len(ids)
    ix = {int(v): k for k, v in enumerate(ids)}
    a_idx = rows["ident"].map(ix).to_numpy()
    s_idx = rows["s"].to_numpy()
    val = np.full((n, D), np.nan)
    val[a_idx, s_idx] = rows["value"].to_numpy()
    med = pd.DataFrame(val.T).rolling(trailing, min_periods=int(0.67 * trailing)).median().shift(1).to_numpy().T
    rank = np.where(np.isfinite(med), (-np.nan_to_num(med, nan=-1.0)).argsort(axis=0).argsort(axis=0), np.inf)
    span = pd.DataFrame({"a": a_idx, "s": s_idx}).groupby("a")["s"].agg(["min", "max"])
    keep = np.array([a for a in range(n) if (rank[a] < liquid_top).any() and (span.loc[a, "max"] - span.loc[a, "min"]) >= min_sessions])
    sel = np.isin(a_idx, keep)
    r = rows.loc[sel].copy()
    r["a"] = pd.Series(np.searchsorted(keep, a_idx[sel]), index=r.index)
    r = r.sort_values(["a", "s"], kind="mergesort")
    ratio = (r["close"] / r["prevclose"]).to_numpy()
    first_row = (r["a"] != r["a"].shift()).to_numpy()
    ratio = np.where(first_row, 1.0, ratio)
    adj = 100.0 * pd.Series(ratio, index=r.index).groupby(r["a"]).cumprod().to_numpy()
    f = adj / r["close"].to_numpy()
    N = len(keep)
    O, H, L, C, RC, V = (np.full((N, D), np.nan) for _ in range(6))
    ai, si = r["a"].to_numpy(), r["s"].to_numpy()
    O[ai, si], H[ai, si], L[ai, si], C[ai, si] = r["open"].to_numpy() * f, r["high"].to_numpy() * f, r["low"].to_numpy() * f, adj
    RC[ai, si], V[ai, si] = r["close"].to_numpy(), r["qty"].to_numpy()
    first = np.array([int(np.argmax(np.isfinite(C[k]))) if np.isfinite(C[k]).any() else -1 for k in range(N)])
    sym_last = r.groupby("a")["symbol"].last().to_numpy()
    seen: dict[str, int] = {}
    tick = []
    for k, s in enumerate(sym_last):
        seen[s] = seen.get(s, 0) + 1
        tick.append(s if seen[s] == 1 else f"{s}#{seen[s]}")
    b500 = _read(bench_store / (BENCH500 + ".csv.gz"))
    b500c = b500["Close"].reindex(cal).to_numpy(float) if b500 is not None else np.full(D, np.nan)
    info = {"zip_files": len(frames), "skipped_files": skipped, "identities_all": int(n), "identities_kept": int(N), "rename_joins": int(joins), "split_signature_events": int(rows["split_flag"].sum()), "first": dates[0], "last": dates[-1]}
    panel = LongPanel(dates, tuple(tick), O, H, L, C, RC, V, bench["Close"].reindex(cal).to_numpy(float), b500c, first)
    if audit:
        audit_tables["kept_idents"] = [int(ids[k]) for k in keep]
        return panel, info, audit_tables
    return panel, info


def _audit_tables(rows: pd.DataFrame, dates: tuple[str, ...]) -> dict:
    """tables for the survivorship / identifier / corporate-action / terminal-outcome audit (tools/personal/pit_audit.py): one row per identity, and every session on which the exchange re-based PREVCLOSE."""
    r = rows.sort_values(["ident", "s"], kind="mergesort").reset_index(drop=True)
    g = r.groupby("ident", sort=True)
    tab = pd.DataFrame({"symbol": g["symbol"].last(), "symbols": g["symbol"].agg(lambda x: "|".join(dict.fromkeys(x))), "first_isin": g["isin"].agg(lambda x: next((v for v in x if isinstance(v, str) and v), None)),
                        "last_isin": g["isin"].agg(lambda x: next((v for v in reversed(x.tolist()) if isinstance(v, str) and v), None)), "start": g["s"].min(), "end": g["s"].max(), "n_days": g["s"].count(),
                        "last_close": g["close"].last(), "median_value": g["value"].median()})
    tail = r.groupby("ident").tail(21)
    tr = tail.groupby("ident")["close"].agg(["first", "last"])
    tab["last20_return"] = (tr["last"] / tr["first"] - 1.0)
    prev_close = r.groupby("ident")["close"].shift(1)
    same = r["ident"] == r["ident"].shift(1)
    ratio = (r["prevclose"] / prev_close).where(same)
    ex = r.loc[(ratio - 1.0).abs() > 0.01, ["ident", "symbol", "s", "close", "prevclose"]].copy()
    ex["rebase_ratio"] = ratio[ex.index]
    ex["date"] = [dates[s] for s in ex["s"]]
    isin_share = r.assign(year=[dates[s][:4] for s in r["s"]]).groupby("year")["isin"].agg(lambda x: float(np.mean([v is not None for v in x])))
    rows_per_year = r.assign(year=[dates[s][:4] for s in r["s"]]).groupby("year")["symbol"].nunique()
    return {"identities": tab, "exdates": ex, "isin_share_by_year": isin_share, "symbols_by_year": rows_per_year, "dates": list(dates)}


def load_symbol_changes(path: Path, first_date: str) -> pd.DataFrame:
    """equity rows of NSE's symbol-change file (mutual-fund / ETF series dropped) as (old, new, date ISO) from `first_date` on."""
    import datetime as dt
    sc = pd.read_csv(path, encoding="latin-1")
    sc.columns = [c.strip() for c in sc.columns]
    name = sc["NAME OF THE COMPANY"].astype(str)
    sc = sc[~name.str.contains(r"\bMF\b|FTF|ETF|FUND|SERIES|PLAN", case=False, regex=True)]

    def pd_(s):
        for f in ("%d-%b-%y", "%d-%b-%Y", "%d-%B-%Y"):
            try:
                return dt.datetime.strptime(str(s).strip(), f).date().isoformat()
            except ValueError:
                continue
        return None
    out = pd.DataFrame({"old": sc["OLD SYMBOL"].astype(str).str.strip(), "new": sc["NEW SYMBOL"].astype(str).str.strip(), "date": sc["EFFECTIVE DATE"].map(pd_)})
    return out[out["date"].notna() & (out["date"] >= first_date)].reset_index(drop=True)
