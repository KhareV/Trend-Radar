#!/usr/bin/env python3
"""POINT_COMBO_C1 record completion (owner instruction 2026-11-25, part A). Reuses the joint LP certificate after verifying its inputs; re-audits the
6,309 rows that point_combo_c1_proxybound.py credited as provider-corroborated (its `same_clock` was inferred from v1 == v2, not from dates); recomputes
both label-sensitivity columns on ISSUED denominators (each stock 1 / (407 x issued at its origin)); adds the block-shared-parameter tightening
(sum the weighted absolute displacements of the untrusted rows first, maximise over the 3 x 16 vertices of the class second). No grid search, no fit.
Offline; nothing live is read or written."""
from __future__ import annotations

import hashlib
import itertools
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402

R = trhome.research()
C1 = R / "point-combo-c1"
OUT = C1 / "finish"
BV = R / "benchmark-verify-20261125"
FAMS = ("PROMOTER_SALE", "PLEDGE_CREATION", "PLEDGE_INVOCATION", "ORDER_Q0")
N_ORIGINS = 407
TOL_PP = 0.10
EXPECT = {"point-combo-c1/spec.json": "e2a76a42e581425c", "point-combo-c1/issued_table.csv.gz": "cb23adccdf9d0a24",
          "agg-all-signals-a1/predictions.csv.gz": "70dd78c4e752f19e", "benchmark-verify-20261125/labels-v2.csv.gz": "9207d0d8a86686e5",
          "point-combo-c1/certify/certificate.json": "25e567a1cc1d85db", "point-combo-c1/certify/blocks-first.csv": "5e880f9d6e5cde7f",
          "point-combo-c1/certify/blocks-persist.csv": "789e5da73eaea3ac", "point-combo-c1/certify/proxy_bound.json": "90b8708938b4c9b1"}
# the class geometry the LP certificate solved (point_combo_c1_certify.solve_block bounds): w1, w2 >= 0, w1 + w2 <= 1; beta_k in [-2, 2]
TRIANGLE = ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0))
BOX = list(itertools.product((-2.0, 2.0), repeat=len(FAMS)))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def vertex_max(w, d1, d2, F):
    """max over the 48 class vertices of sum_r w_r |w1 d1 + w2 d2 + F beta| (convex in the parameters -> attained at a vertex)."""
    if len(w) == 0:
        return 0.0, None
    best, arg = -1.0, None
    for (a, b) in TRIANGLE:
        base = a * d1 + b * d2
        for beta in BOX:
            v = float(np.sum(w * np.abs(base + F @ np.asarray(beta))))
            if v > best:
                best, arg = v, (a, b, beta)
    return best, arg


def fixture():
    """two untrusted rows: d1 = [1, 0], d2 = [0, 1], one event on row 2. Independent-row bound: (1 + 0... ) see asserts. Also brute-force the polytope."""
    w = np.array([1.0, 1.0])
    d1, d2 = np.array([1.0, 0.0]), np.array([0.0, 1.0])
    F = np.zeros((2, len(FAMS)))
    F[1, 0] = 1.0
    indep = float(np.sum(w * (np.maximum(np.abs(d1), np.abs(d2)) + 2 * F.sum(1))))         # 1 + 3 = 4
    vm, arg = vertex_max(w, d1, d2, F)                                                      # (1,0) beta0 = +-2: |1| + |2| = 3; (0,1) beta0 = 2: 0 + 3 = 3
    rng = np.random.default_rng(612)
    brute = 0.0
    for _ in range(20000):
        u = rng.dirichlet([1, 1, 1])
        beta = rng.uniform(-2, 2, len(FAMS))
        brute = max(brute, float(np.sum(w * np.abs(u[0] * d1 + u[1] * d2 + F @ beta))))
    assert abs(indep - 4.0) < 1e-12 and abs(vm - 3.0) < 1e-12 and brute <= vm + 1e-12 and vm <= indep
    return {"independent_row_bound": indep, "shared_parameter_vertex_bound": vm, "random_interior_max": brute, "argmax": [arg[0], arg[1], list(arg[2])]}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    got = {k: sha(R / k)[:16] for k in EXPECT}
    assert got == EXPECT, {k: (got[k], EXPECT[k]) for k in EXPECT if got[k] != EXPECT[k]}
    cert = json.loads((C1 / "certify" / "certificate.json").read_text())
    assert abs(cert["variants"]["first"]["certified_upper_gain_pp"] - 0.05808) < 5e-6 and abs(cert["variants"]["persist"]["certified_upper_gain_pp"] - 0.06871) < 5e-6
    import liquid250_benchmark_20261125 as L
    import replay_earnings as RE
    import point_combo_c1_certify as PC
    c = L.ctx()
    p, info, st_of = c["p"], c["info"], c["st_of"]
    panel = list(p.dates)
    ixp = {d: i for i, d in enumerate(panel)}
    yP = RE.exec_log(p)
    clock = json.loads((BV / "clock.json").read_text())
    per_origin = clock.get("per_origin", {})
    lab = pd.read_csv(BV / "labels-v2.csv.gz")
    tab = pd.read_csv(C1 / "issued_table.csv.gz").merge(lab[["origin", "a", "v1", "v2"]], on=["origin", "a"], validate="one_to_one")
    assert len(tab) == 95927
    tab["y"] = np.expm1(tab.v2) * 100.0
    tab["scored"] = np.isfinite(tab.y)
    assert int(tab.scored.sum()) == 95893
    tab["n_iss"] = tab.groupby("i").a.transform("size")
    tab["w"] = 1.0 / (N_ORIGINS * tab.n_iss)
    assert abs(tab.w.sum() - 1.0) < 1e-9
    sc = tab[tab.scored]
    assert abs(sc.assign(e=np.abs(sc.y - sc.m)).groupby("i").e.mean().mean() - 8.2362) < 5e-5

    # --- 1. reproduce the earlier credited set exactly (proxybound.py logic) ---
    unc = ((tab.cls == "UNRESOLVED") | (tab.clock_tag == "CLOCK_UNRESOLVED_KEPT_V1")).to_numpy()
    prox = PC.proxy_mask(tab) & ~unc
    st = tab.status.astype(str)
    provider_terms = prox & st.str.contains("PROVIDER_RECORD").to_numpy()
    gap_proxy = prox & ~provider_terms
    s_idx = st_of[tab.a.to_numpy()]
    prov = np.array([yP[k, ixp[o]] if k >= 0 else np.nan for k, o in zip(s_idx, tab.origin)])
    same_v = (np.abs(tab.v2 - tab.v1) < 1e-12).to_numpy()
    agree_val = np.isfinite(prov) & (np.abs(np.expm1(tab.v1) * 100 - np.expm1(prov) * 100) <= TOL_PP)
    credited = gap_proxy & same_v & agree_val & tab.scored.to_numpy()
    assert int(credited.sum()) == 6309, int(credited.sum())

    # --- 2. date, identity and source audit of the credited rows ---
    sidecar = json.loads((R / "history-max" / "price-basis-corrections.json").read_text())["corrections"]
    side = {}
    for cor in sidecar:
        side.setdefault(cor["ticker"], []).append(cor["date"])
    tickers = list(p.tickers)
    owners = Counter(int(k) for k in st_of if k >= 0)
    rows = []
    for r in tab[credited].itertuples():
        i = ixp[r.origin]
        k = int(st_of[r.a])
        tk = tickers[k] if k >= 0 else None
        root = tk[:-3] if tk and tk.endswith(".NS") else tk
        syms = list(info[r.a]["symbols"])
        po = per_origin.get(r.origin)
        if r.clock_tag == "SAME_CLOCK":
            v2_entry, v2_exit = panel[i + 1], panel[i + 20]
            if po is not None and (po.get("entry_differs") or po.get("exit_differs")):
                v2_entry = v2_exit = None                                   # tag and clock record disagree: cannot verify
        elif r.clock_tag == "CLOCK_CORRECTED":
            v2_entry, v2_exit = (po["policy_entry"], po["policy_exit"]) if po else (None, None)
        else:
            v2_entry = v2_exit = None
        pv_entry, pv_exit = panel[i + 1], panel[i + 20]
        bars_ok = k >= 0 and np.isfinite(p.open[k, i + 1]) and np.isfinite(p.close[k, i + 20])
        ident_ok = root is not None and root in syms and owners[k] == 1
        if v2_entry is None or not bars_ok or not ident_ok:
            dates = "UNVERIFIABLE"
            why = "clock record missing or inconsistent" if v2_entry is None else ("provider bar missing" if not bars_ok else ("provider ticker shared by several identities" if root in syms else "provider ticker not an exchange symbol of this identity"))
        elif (v2_entry, v2_exit) == (pv_entry, pv_exit):
            dates, why = "MATCH", ""
        else:
            dates, why = "MISMATCH", f"v2 {v2_entry}..{v2_exit} vs provider {pv_entry}..{pv_exit}"
        win = [d for d in side.get(tk, ()) if pv_entry < d <= pv_exit] if tk else []
        status = str(r.status)
        inherits = []
        if win:
            inherits.append("PROVIDER_SERIES_CORRECTED_FROM_EXCHANGE_BARS_IN_WINDOW")
        if "GENUINE_MOVE_CORROBORATED" in status:
            inherits.append("LABEL_CLASSIFIED_USING_PROVIDER_SERIES")
        if "PROVIDER_RECORD" in status:
            inherits.append("LABEL_ADJUSTED_WITH_PROVIDER_RECORD")
        rows.append({"origin": r.origin, "a": int(r.a), "ident": info[r.a]["ident"], "symbols": "|".join(syms), "provider_ticker": tk, "clock_tag": r.clock_tag,
                     "v2_entry": v2_entry, "v2_exit": v2_exit, "provider_entry": pv_entry, "provider_exit": pv_exit, "dates": dates, "reason": why,
                     "status": status, "inherits": "|".join(inherits), "v2_pp": float(r.y), "provider_pp": float(np.expm1(prov[r.Index]) * 100)})
    au = pd.DataFrame(rows)
    au["independent"] = au.inherits == ""
    au["verified"] = (au.dates == "MATCH") & au.independent
    au.to_csv(OUT / "credited_audit.csv.gz", index=False)
    examples = {}
    for cls_ in ("MISMATCH", "UNVERIFIABLE"):
        g = au[au.dates == cls_]
        if len(g):
            examples[cls_] = g.iloc[0].to_dict()
    g = au[(au.dates == "MATCH") & ~au.independent]
    if len(g):
        examples["MATCH_BUT_INHERITED"] = g.iloc[0].to_dict()
    examples["MATCH_INDEPENDENT"] = au[au.verified].iloc[0].to_dict() if au.verified.any() else None
    audit = {"credited_rows": int(len(au)), "dates": au.dates.value_counts().to_dict(), "clock_tag_of_credited": au.clock_tag.value_counts().to_dict(),
             "mismatch_reasons": au[au.dates == "UNVERIFIABLE"].reason.value_counts().to_dict(),
             "inherited_among_matching": au[(au.dates == "MATCH")].inherits.replace("", "NONE").value_counts().to_dict(),
             "verified_independent_matching": int(au.verified.sum()), "examples": examples,
             "sources": {"v2_label": "exchange bhavcopy chain (raw daily CM files in nse-bhavcopy), corporate-action adjustment per reconciliation status; the unarchived session's close restored from the next file's PREVCLOSE; entry/exit = panel[i+1] open / panel[i+20] close on SAME_CLOCK rows, the policy-clock sessions on CLOCK_CORRECTED rows",
                         "provider_return": "provider (Yahoo) history-max adjusted open/close through replay_earnings.exec_log = log(close[i+20] / open[i+1]) on the provider-derived panel calendar, with the price-basis sidecar (exchange-verified split dates for 5 securities) applied; the provider has no bar on the unarchived gap session and never uses the PREVCLOSE restoration"}}
    verified_mask = np.zeros(len(tab), bool)
    key = {(o, a) for o, a in au.loc[au.verified, ["origin", "a"]].itertuples(index=False)}
    verified_mask[[n for n, (o, a) in enumerate(zip(tab.origin, tab.a)) if (o, a) in key]] = True

    # --- 3. sensitivity on issued denominators ---
    origins = sorted(tab.i.unique())
    blocks = [origins[k: k + 13] for k in range(0, len(origins), 13)]
    scored = tab.scored.to_numpy()
    documentary = scored & ~unc & ~prox
    cases = {"recorded_labels_issued_denominators": scored,
             "no_proxy_trusted": documentary,
             "documentary_plus_verified_provider_support": documentary | verified_mask}
    res = {"fixture": fixture(), "audit": audit, "variants": {}}
    for pers in ("first", "persist"):
        out_v = {}
        for name, trusted in cases.items():
            tot = Counter()
            per_block = []
            for b in blocks:
                ix = np.flatnonzero(tab.i.isin(b).to_numpy())
                t_ = ix[trusted[ix]]
                u_ = ix[~trusted[ix]]
                d = tab.iloc[ix]
                F_all = np.column_stack([tab[f"{k}_{pers}"].to_numpy(float) for k in FAMS])
                d1_all, d2_all = (tab.PRICE_RIDGE - tab.m).to_numpy(), (tab.ALL_RIDGE - tab.m).to_numpy()
                w_all = tab.w.to_numpy()
                r_all = np.nan_to_num((tab.y - tab.m).to_numpy())
                j = PC.solve_block(d1_all[t_], d2_all[t_], F_all[t_], r_all[t_], w_all[t_])
                base_t = float(np.sum(w_all[t_] * np.abs(r_all[t_])))
                g_t = base_t - j["dual_lower_bound"]
                indep = float(np.sum(w_all[u_] * (np.maximum(np.abs(d1_all[u_]), np.abs(d2_all[u_])) + 2 * F_all[u_].sum(1))))
                vm, _ = vertex_max(w_all[u_], d1_all[u_], d2_all[u_], F_all[u_])
                assert vm <= indep + 1e-12
                tot["trusted_certified"] += g_t
                tot["untrusted_independent_rows"] += indep
                tot["untrusted_shared_vertex"] += vm
                tot["weight_trusted"] += float(w_all[t_].sum())
                tot["weight_untrusted"] += float(w_all[u_].sum())
                tot["max_gap"] = max(tot["max_gap"], j["gap"])
                per_block.append({"first_origin": int(b[0]), "trusted_gain": g_t, "untrusted_indep": indep, "untrusted_vertex": vm})
                del d
            assert abs(tot["weight_trusted"] + tot["weight_untrusted"] - 1.0) < 1e-9                 # every issued row counted once
            out_v[name] = {"trusted_rows": int(trusted.sum()), "untrusted_rows": int((~trusted).sum()), "weights_trusted_plus_untrusted": tot["weight_trusted"] + tot["weight_untrusted"],
                           "trusted_certified_gain_pp": tot["trusted_certified"], "untrusted_independent_row_add_pp": tot["untrusted_independent_rows"],
                           "untrusted_shared_parameter_add_pp": tot["untrusted_shared_vertex"],
                           "upper_bound_independent_pp": tot["trusted_certified"] + tot["untrusted_independent_rows"],
                           "upper_bound_shared_parameter_pp": tot["trusted_certified"] + tot["untrusted_shared_vertex"], "max_duality_gap": tot["max_gap"]}
            pd.DataFrame(per_block).to_csv(OUT / f"blocks-{pers}-{name}.csv", index=False)
        out_v["unscored_only_rows"] = int((~scored).sum())
        res["variants"][pers] = out_v
    res["inputs_sha16"] = got
    (OUT / "finish.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
