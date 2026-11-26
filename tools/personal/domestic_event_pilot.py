#!/usr/bin/env python3
"""RBI policy-shock measurement (docs/forecasting/preregistration-long-v22-rbi-policy-shocks.json): are the Lakdawala-Sengupta OIS-based target and path factors associated with the relative reaction and relative 20-session return of Financial
Services stocks versus the rest? EX_POST_MEASUREMENT, not a forecast input. Reads the stored workbook (news/lakdawala/monetary_shocks_may2026.xlsx) with the standard library; makes no request. Output: news/rbi-policy-shocks.json (inventory) and
domestic-pilot-v22.json."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.data.universe import load_universe              # noqa: E402
from app.forecast import panelfeat as PF                 # noqa: E402
from long_run import BASE                                # noqa: E402
from shadow_run import load_store                        # noqa: E402

PREREG = ROOT / "docs/forecasting/preregistration-long-v22-rbi-policy-shocks.json"
XLSX = BASE / "news" / "lakdawala" / "monetary_shocks_may2026.xlsx"
H = 20
FIRST, LAST = "2010-01-01", "2026-04-08"
NPERM, SEED = 10000, 20261122
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def read_sheet(name: str) -> list[list[str | None]]:
    z = zipfile.ZipFile(XLSX)
    ss = ["".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS)]
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    names = [s.get("name") for s in wb.find("m:sheets", NS)]
    sh = ET.fromstring(z.read(f"xl/worksheets/sheet{names.index(name) + 1}.xml"))
    out = []
    for r in sh.find("m:sheetData", NS).findall("m:row", NS):
        row = []
        for c in r.findall("m:c", NS):
            v = c.find("m:v", NS)
            row.append(None if v is None else (ss[int(v.text)] if c.get("t") == "s" else v.text))
        out.append(row)
    return out


def events() -> list[dict]:
    rows = read_sheet("monetary_shocks_1day")
    out = []
    for r in rows[1:]:
        if len(r) < 7 or r[0] is None:
            continue
        d = dt.datetime.strptime(r[0], "%d-%b-%Y").date().isoformat()
        out.append({"date": d, "target": float(r[4]), "path": float(r[5]), "pc1": float(r[6])})
    return out


def ols(X: np.ndarray, y: np.ndarray):
    n, k = X.shape
    XtX_inv = np.linalg.inv(X.T @ X)
    b = XtX_inv @ X.T @ y
    e = y - X @ b
    h = np.einsum("ij,jk,ik->i", X, XtX_inv, X)
    meat = (X * (e / (1 - h))[:, None]).T @ (X * (e / (1 - h))[:, None])           # HC3
    V = XtX_inv @ meat @ XtX_inv
    r2 = 1 - (e @ e) / (((y - y.mean()) ** 2).sum())
    return b, np.sqrt(np.diag(V)), float(r2)


def design(ctrl: np.ndarray, tgt: np.ndarray, pth: np.ndarray, which: str) -> np.ndarray:
    one = np.ones(len(ctrl))
    if which == "M0":
        return np.column_stack([one, ctrl])
    if which == "M1":
        return np.column_stack([one, tgt, pth])
    return np.column_stack([one, ctrl, tgt, pth])


def analyse(y: np.ndarray, ctrl: np.ndarray, tgt: np.ndarray, pth: np.ndarray, rng) -> dict:
    n = len(y)
    b0, _, r0 = ols(design(ctrl, tgt, pth, "M0"), y)
    b1, s1, r1 = ols(design(ctrl, tgt, pth, "M1"), y)
    b2, s2, r2 = ols(design(ctrl, tgt, pth, "M2"), y)
    t_t, t_p = b2[-2] / s2[-2], b2[-1] / s2[-1]
    cnt_r2 = cnt_t = cnt_p = 0
    for _ in range(NPERM):
        pi = rng.permutation(n)
        bb, ss, rr = ols(design(ctrl, tgt[pi], pth[pi], "M2"), y)
        cnt_r2 += (rr - r0) >= (r2 - r0)
        cnt_t += abs(bb[-2] / ss[-2]) >= abs(t_t)
        cnt_p += abs(bb[-1] / ss[-1]) >= abs(t_p)
    return {"n": int(n), "r2_controls": r0, "r2_content_only": r1, "r2_both": r2, "delta_r2": r2 - r0, "slope_target": float(b2[-2]), "t_target": float(t_t), "slope_path": float(b2[-1]), "t_path": float(t_p), "perm_p_delta_r2": (cnt_r2 + 1) / (NPERM + 1), "perm_p_target": (cnt_t + 1) / (NPERM + 1),
            "perm_p_path": (cnt_p + 1) / (NPERM + 1), "slope_target_content_only": float(b1[1]), "slope_path_content_only": float(b1[2]), "min_detectable_corr_80pct": float(2.8 / np.sqrt(n))}


def main() -> None:
    prereg = json.loads(PREREG.read_text())
    raw = XLSX.read_bytes()
    ev_all = events()
    (BASE / "news" / "rbi-policy-shocks.json").write_text(json.dumps({"schema": "TR_RBI_POLICY_SHOCKS_V1", "source": prereg["source"], "file_sha256": hashlib.sha256(raw).hexdigest(), "retrieved_utc": dt.datetime.fromtimestamp(XLSX.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds"), "events": ev_all}, indent=1))
    p = load_store(BASE / "history-max")
    f = PF.compute(p)
    sec = {u.ticker: (u.sector or "Unknown") for u in load_universe()}
    fin = np.array([sec.get(t, "Unknown") == "Financial Services" for t in p.tickers])
    D = len(p.dates)
    idx = {d: i for i, d in enumerate(p.dates)}
    ylog = np.full(p.close.shape, np.nan)
    with np.errstate(all="ignore"):
        ylog[:, : D - H] = np.log(p.close[:, H:] / p.open[:, 1: D - H + 1])
        day = np.full(p.close.shape, np.nan)
        day[:, 1:] = np.log(p.close[:, 1:] / p.close[:, :-1])
        bench = np.log(p.bench500[1:] / p.bench500[:-1])
    inv = {"in_workbook": len(ev_all), "in_window": 0, "not_a_session": [], "used": 0, "no_outcome": []}
    rows = []
    for e in ev_all:
        if not (FIRST <= e["date"] <= LAST):
            continue
        inv["in_window"] += 1
        i = idx.get(e["date"])
        if i is None:
            inv["not_a_session"].append(e["date"])
            continue
        if i + H >= D or i < 70:
            inv["no_outcome"].append(e["date"])
            continue
        el = f["eligible"][:, i]
        g1, g0 = el & fin & np.isfinite(day[:, i]), el & ~fin & np.isfinite(day[:, i])
        h1, h0 = el & fin & np.isfinite(ylog[:, i]), el & ~fin & np.isfinite(ylog[:, i])
        if min(g1.sum(), g0.sum(), h1.sum(), h0.sum()) < 20:
            inv["no_outcome"].append(e["date"])
            continue
        mkt20 = float(np.log(p.bench500[i + H] / p.bench500[i + 1]))
        mkt1 = float(bench[i - 1])
        if not (np.isfinite(mkt1) and np.isfinite(mkt20) and np.isfinite(np.log(p.bench500[i - 1] / p.bench500[i - 64]))):
            inv["no_outcome"].append(e["date"])
            continue
        rows.append({"i": i, "date": e["date"], "target": e["target"], "path": e["path"], "T1": float(day[g1, i].mean() - day[g0, i].mean()), "T2": float(ylog[h1, i].mean() - ylog[h0, i].mean()), "mkt1": mkt1, "mkt20": mkt20,
                     "mom63": float(np.log(p.bench500[i - 1] / p.bench500[i - 64])), "fs_n": int(h1.sum()), "other_n": int(h0.sum())})
    inv["used"] = len(rows)
    tgt, pth = np.array([r["target"] for r in rows]), np.array([r["path"] for r in rows])
    rng = np.random.default_rng(SEED)
    out: dict = {"schema": "TR_DOMESTIC_PILOT_V22", "prereg": PREREG.name, "prereg_sha256": prereg["sha256_of_body_without_hash"], "grade": "EX_POST_MEASUREMENT", "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "inventory": inv, "events_first_last": [rows[0]["date"], rows[-1]["date"]],
                 "mean_group_sizes": {"financial_services": float(np.mean([r["fs_n"] for r in rows])), "others": float(np.mean([r["other_n"] for r in rows]))}}
    for tag, key, ckey in (("T1_event_day", "T1", "mkt1"), ("T2_20_sessions", "T2", "mkt20")):
        y = np.array([r[key] for r in rows])
        ctrl = np.column_stack([[r[ckey] for r in rows], [r["mom63"] for r in rows]])
        res = analyse(y, ctrl, tgt, pth, rng)
        res["mean_relative_return_pct"] = float(np.expm1(y.mean()) * 100)
        res["sd_relative_return_pct"] = float(y.std() * 100)
        out[tag] = res
        print(tag, {k: (round(v, 4) if isinstance(v, float) else v) for k, v in res.items()}, flush=True)
    # timing placebos: shift every event session, same shock values
    out["placebo_timing"] = {}
    for sh in (-20, -10, 10, 20):
        pr = []
        for r in rows:
            j = r["i"] + sh
            if j < 70 or j + H >= D:
                continue
            el = f["eligible"][:, j]
            g1, g0 = el & fin & np.isfinite(day[:, j]), el & ~fin & np.isfinite(day[:, j])
            h1, h0 = el & fin & np.isfinite(ylog[:, j]), el & ~fin & np.isfinite(ylog[:, j])
            if min(g1.sum(), g0.sum(), h1.sum(), h0.sum()) < 20:
                continue
            if not (np.isfinite(bench[j - 1]) and np.isfinite(p.bench500[j + H]) and np.isfinite(p.bench500[j + 1]) and np.isfinite(p.bench500[j - 64])):
                continue
            pr.append((r["target"], r["path"], float(day[g1, j].mean() - day[g0, j].mean()), float(ylog[h1, j].mean() - ylog[h0, j].mean()), float(np.log(p.bench500[j + H] / p.bench500[j + 1])), float(bench[j - 1]), float(np.log(p.bench500[j - 1] / p.bench500[j - 64]))))
        a = np.array(pr)
        res = {}
        for tag, col, cc in (("T1", 2, 5), ("T2", 3, 4)):
            ctrl = np.column_stack([a[:, cc], a[:, 6]])
            b2, s2, r2 = ols(design(ctrl, a[:, 0], a[:, 1], "M2"), a[:, col])
            res[tag] = {"n": int(len(a)), "t_target": float(b2[-2] / s2[-2]), "t_path": float(b2[-1] / s2[-1])}
        out["placebo_timing"][str(sh)] = res
    real = {"T1": {"t_target": out["T1_event_day"]["t_target"], "t_path": out["T1_event_day"]["t_path"]}, "T2": {"t_target": out["T2_20_sessions"]["t_target"], "t_path": out["T2_20_sessions"]["t_path"]}}
    out["real_vs_placebo"] = {}
    for tag in ("T1", "T2"):
        for fac in ("t_target", "t_path"):
            pl = [abs(out["placebo_timing"][s][tag][fac]) for s in out["placebo_timing"]]
            out["real_vs_placebo"][f"{tag}.{fac}"] = {"real_abs_t": abs(real[tag][fac]), "placebo_abs_t": pl, "real_exceeds_all_placebos": bool(abs(real[tag][fac]) > max(pl))}
    t1, t2 = out["T1_event_day"], out["T2_20_sessions"]
    sup = False
    for fac, pk in (("target", "perm_p_target"), ("path", "perm_p_path")):
        same_sign = np.sign(t1[f"slope_{fac}"]) == np.sign(t2[f"slope_{fac}"])
        if t1[pk] < 0.0125 and t2[pk] < 0.025 and same_sign and out["real_vs_placebo"][f"T1.t_{fac}"]["real_exceeds_all_placebos"]:
            sup = True
    out["decision"] = {"verdict": "SUPPORTED_AS_EX_POST_TRANSMISSION" if sup else ("NOT_SUPPORTED" if min(t1["perm_p_target"], t1["perm_p_path"]) >= 0.0125 else "INCONCLUSIVE"),
                       "note": "an ex-post measurement of transmission only; the shocks cannot be a live input; exposure is a static tag"}
    def nans(o, path=""):
        if isinstance(o, dict):
            for k, v in o.items():
                yield from nans(v, f"{path}.{k}")
        elif isinstance(o, (list, tuple)):
            for k, v in enumerate(o):
                yield from nans(v, f"{path}[{k}]")
        elif isinstance(o, float) and not np.isfinite(o):
            yield path
    bad = list(nans(out))
    if bad:
        print("NON-FINITE VALUES:", bad[:10], file=sys.stderr)
    (BASE / "domestic-pilot-v22.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    print("verdict", out["decision"]["verdict"], "events used", inv["used"], "excluded non-session", len(inv["not_a_session"]))


if __name__ == "__main__":
    main()
