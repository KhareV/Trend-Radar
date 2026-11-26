#!/usr/bin/env python3
"""Renders docs/forecasting/NEURAL_AND_FEATURE_RESULTS.md and merges a compact `studies` block into the long-summary the Forecasts page reads. Inputs (whichever exist): v4 neural (nn-results-{base,long}.json), v5 sector
features, v6 delivery features, v7 final combination. Applies the pre-registered decision rules mechanically; Holm over the family of preregistration-long-v7.json (282 + 36 + 12 + 20 + 4 + 10 + 21 + 8 = 393) with tests that were
not completed counted as p = 1."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.forecast.research import holm       # noqa: E402

BASE = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
FAMILY = 393
NN_NAMES = ("SM", "SM_NOSTOCK", "SM_NOLIQ", "MASTER", "GRU", "DIVINE_STYLE", "COMBO_ENS_V1", "COMBO_ALLNN_ENS_V1", "COMBO_ALLNN")
US = ("ALL", "PIT250")


def f(x, d=3):
    return "—" if x is None else f"{x:.{d}f}"


def load(fn: Path):
    return json.loads(fn.read_text()) if fn.exists() else None


def main() -> None:
    v4 = {"base": load(BASE / "v4/nn-results-base.json"), "long": load(BASE / "v4/nn-results-long.json")}
    v5, v6, v7 = load(BASE / "v5/v5-results.json"), load(BASE / "v6/v6-results.json"), load(BASE / "v4/final-combo-results.json")
    v8, v8b = load(BASE / "v8/v8-results.json"), load(BASE / "v8/v8-baseline.json")
    v9 = load(BASE / "v9/v9-results.json")
    tests: list[tuple[tuple, float]] = []
    for prof, d in v4.items():
        if d:
            for u in US:
                r = d["universes"].get(u)
                for n in NN_NAMES:
                    if r and n in r["paired_vs_v1"] and r["paired_vs_v1"][n].get("p_conservative") is not None:
                        tests.append((("v4", prof, u, n), r["paired_vs_v1"][n]["p_conservative"]))
    if v5:
        for u in US:
            r = v5["universes"].get(u)
            if r:
                for n, pv in r["paired_F26_vs_F18"].items():
                    tests.append((("v5", "F26", u, n), pv["p_conservative"]))
                tests.append((("v5", "F26", u, "ENSEMBLE_vs_V1"), r["paired_F26_vs_V1"]["ENSEMBLE"]["p_conservative"]))
    if v6:
        for u in US:
            r = v6["universes"].get(u)
            if r:
                for k, pv in r["paired_vs_F18"].items():
                    tests.append((("v6", k.split(":")[0], u, k.split(":")[1]), pv["p_conservative"]))
    if v7:
        for u in US:
            pr = (v7["universes"].get(u) or {}).get("POOLED_2023_onward")
            if pr:
                tests.append((("v7", "FINAL_COMBO", u, "vs_V1"), pr["uplift_vs_V1"]["p_conservative"]))
                tests.append((("v7", "FINAL_COMBO", u, "vs_ENSEMBLE"), pr["uplift_vs_ENSEMBLE"]["p_conservative"]))
    if v8:
        for g, wr in v8["event_study"]["groups"].items():
            for w, v in wr.items():
                if v.get("p") is not None:
                    tests.append((("v8", "event", g, w), v["p"]))
        for u in US:
            r = (v8.get("universes") or {}).get(u)
            for k, pv in ((r or {}).get("paired_vs_F30") or {}).items():
                tests.append((("v8", "F36", u, k.split(":")[1]), pv["p_conservative"]))
    V9PAIRS = ("RIDGE:VAR20 vs HAR:VAR20", "RIDGE:VAR20 vs EWMA:VAR20", "GBT:VAR20 vs HAR:VAR20", "RIDGE:DOWN20 vs HAR:DOWN20")
    if v9:
        for u in US:
            for k in V9PAIRS:
                pv = ((v9["universes"].get(u) or {}).get("paired") or {}).get(k)
                if pv and pv.get("p_conservative") is not None:
                    tests.append((("v9", k, u), pv["p_conservative"]))
    adj = holm([p for _, p in tests] + [1.0] * max(0, FAMILY - len(tests)))[: len(tests)]
    hp = {k: a for (k, _), a in zip(tests, adj)}
    L = ["# Neural candidates, sector features, delivery data and the final combination (19 Nov 2026)", "",
         "Pre-registrations `preregistration-long-v4.json` (+ amendment V4-A1), `-v5.json`, `-v6.json`, `-v7.json`, `-v8.json` (+ amendments). Real NSE data only; 499 survivors in every universe (PIT250 = the 250 most liquid names AS OF each origin). "
         "One-sided conservative p-values; Holm family 385 with unfinished tests counted as p = 1. Nothing was tuned. Independent local re-implementations; not the authors' code or results.", ""]
    rows: list[dict] = []
    verdict: dict[str, dict] = {}
    for prof, d in v4.items():
        if not d:
            continue
        L += [f"## v4 — neural candidates, profile `{prof}` ({d['first']} → {d['last']}, {d['origins']} weekly origins, H20)", "", "| signal | universe | mean RankIC | uplift over v1 | p | Holm p | years better than v1 |", "|---|---|---|---|---|---|---|"]
        for n in ("V1", "ENSEMBLE", *NN_NAMES):
            for u in US:
                r = d["universes"][u]
                s = r["signals"].get(n)
                if not s:
                    continue
                pv = r["paired_vs_v1"].get(n, {})
                key = ("v4", prof, u, n)
                L.append(f"| {n} | {u} | {f(s['mean_ic'], 4)} | {f(pv.get('mean_diff'), 4) if n != 'V1' else '—'} | {f(pv.get('p_conservative')) if n != 'V1' else '—'} | {f(hp.get(key)) if key in hp else '—'} | {f(pv.get('share_years_positive'), 2) if n != 'V1' else '—'} |")
                rows.append({"study": f"neural/{prof}", "universe": u, "signal": n, "ic": s["mean_ic"], "uplift": None if n == "V1" else pv.get("mean_diff"), "p": None if n == "V1" else pv.get("p_conservative"), "holm_p": hp.get(key), "years_positive": None if n == "V1" else pv.get("share_years_positive")})
        L += ["", "Random-score 99th percentile of the mean RankIC: " + ", ".join(f"{u} {f(d['universes'][u]['random_score_mean_ic_p99'], 4)}" for u in US) + ".", "",
              "Seed spread of the mean RankIC (three seeds, before rank-averaging): " + "; ".join(f"{a} {[round(x, 3) for x in v]}" for a, v in d["universes"]["ALL"]["seed_mean_ic"].items()) + ".", ""]
        for n in NN_NAMES:
            ok = {}
            for u in US:
                r = d["universes"][u]
                pv, s = r["paired_vs_v1"].get(n, {}), r["signals"].get(n, {})
                ok[u] = (pv, s, r["random_score_mean_ic_p99"])
            c1 = all(hp.get(("v4", prof, u, n), 1) < 0.05 and (ok[u][0].get("mean_diff") or 0) > 0 for u in US)
            c2 = all((ok[u][0].get("share_years_positive") or 0) >= 0.6 for u in US)
            c3 = (ok["PIT250"][1].get("mean_ic") or 0) >= 0.03
            c4 = all((ok[u][1].get("mean_ic") or 0) > ok[u][2] for u in US)
            c5 = True
            if n == "SM":
                nl = d["universes"]
                c5 = all((nl[u]["signals"].get("SM_NOLIQ", {}).get("mean_ic") or 0) >= 0.5 * (nl[u]["signals"]["SM"]["mean_ic"]) for u in US)
            failed = [t for t, ok_ in (("(i) Holm-significant uplift over v1 in BOTH universes", c1), ("(ii) uplift in >= 60% of years", c2), ("(iii) PIT250 RankIC >= 0.03", c3), ("(iv) beats random-score p99", c4), ("(v) keeps >= half its RankIC without the liquidity channel", c5)) if not ok_]
            verdict[f"{prof}:{n}"] = {"verdict": "PROMISING_LOCAL" if not failed else "NOT_SUPPORTED", "failed": failed}
        L += ["| candidate | verdict | failed clauses |", "|---|---|---|"] + [f"| {n} | {verdict[f'{prof}:{n}']['verdict']} | {'; '.join(verdict[f'{prof}:{n}']['failed']) or 'none'} |" for n in NN_NAMES] + [""]
    for tag, d, pre in (("v5", v5, "sector-relative and market-residual features (26 features)"), ("v6", v6, "NSE delivery-percentage features")):
        if not d:
            continue
        L += [f"## {tag} — {pre}", "", f"{d['first']} → {d['last']}, {d['origins']} weekly origins, frozen learners, H20.", "", "| feature set | model | universe | mean RankIC | uplift over the 18-feature twin | p | Holm p | years better |", "|---|---|---|---|---|---|---|---|"]
        for u in US:
            r = d["universes"][u]
            pv_all = r["paired_F26_vs_F18"] if tag == "v5" else r["paired_vs_F18"]
            for k, pv in pv_all.items():
                tagk, n = (("F26", k) if tag == "v5" else (k.split(":")[0], k.split(":")[1]))
                m = r["models"].get(f"{tagk}:{n}")
                key = (tag, tagk, u, n)
                L.append(f"| {tagk} | {n} | {u} | {f(m['mean_ic'], 4)} | {f(pv.get('mean_diff'), 4)} | {f(pv.get('p_conservative'))} | {f(hp.get(key))} | {f(pv.get('share_years_positive'), 2)} |")
                rows.append({"study": f"features/{tagk}", "universe": u, "signal": n, "ic": m["mean_ic"], "uplift": pv.get("mean_diff"), "p": pv.get("p_conservative"), "holm_p": hp.get(key), "years_positive": pv.get("share_years_positive")})
            L.append(f"| F18 | ENSEMBLE / V1 | {u} | {f(r['models']['F18:ENSEMBLE']['mean_ic'], 4)} / {f(r['models']['F18:V1']['mean_ic'], 4)} | — | — | — | — |")
        sets = ("F26",) if tag == "v5" else ("F22", "F30")
        for s_ in sets:
            c = True
            for u in US:
                r = d["universes"][u]
                pv = r["paired_F26_vs_F18"]["ENSEMBLE"] if tag == "v5" else r["paired_vs_F18"][f"{s_}:ENSEMBLE"]
                pvv = r["paired_F26_vs_V1"]["ENSEMBLE"] if tag == "v5" else r["paired_vs_V1"][f"{s_}:ENSEMBLE"]
                c = c and hp.get((tag, s_, u, "ENSEMBLE"), 1) < 0.05 and (pv.get("mean_diff") or 0) > 0 and (pvv.get("mean_diff") or 0) > 0 and (pv.get("share_years_positive") or 0) >= 0.6 and r["models"][f"{s_}:ENSEMBLE"]["mean_ic"] >= 0.03 * (u == "PIT250")
            verdict[f"{tag}:{s_}"] = {"verdict": "PROMISING_LOCAL" if c else "NOT_SUPPORTED", "failed": [] if c else ["decision rule of the pre-registration not met (Holm-significant uplift over the 18-feature ensemble and v1 in both universes, >= 60% of years, PIT250 RankIC >= 0.03)"]}
        L += ["", "| feature set | verdict |", "|---|---|"] + [f"| {s_} | {verdict[f'{tag}:{s_}']['verdict']} |" for s_ in sets] + [""]
    if v7:
        L += ["## v7 — final combination (members chosen only from origins before 2019)", "", f"Members chosen by the pre-registered rule: **{', '.join(v7['members'])}** (selection mean RankIC before 2019, ALL: " + ", ".join(f"{k} {f(v, 4)}" for k, v in v7["selection_mean_ic_ALL_before_2019"].items()) + ").", "",
              "| period | universe | combo | v1 | ensemble | uplift vs v1 (p) | years better than v1 | uplift vs ensemble (p) |", "|---|---|---|---|---|---|---|---|"]
        for u in US:
            for per, r in v7["universes"][u].items():
                s = r["signals"]
                L.append(f"| {per} | {u} | {f(s['FINAL_COMBO']['mean_ic'], 4)} | {f(s['V1']['mean_ic'], 4)} | {f(s['ENSEMBLE']['mean_ic'], 4)} | {f(r['uplift_vs_V1']['mean_diff'], 4)} ({f(r['uplift_vs_V1']['p_conservative'])}) | {f(r['share_years_positive_vs_V1'], 2)} | {f(r['uplift_vs_ENSEMBLE']['mean_diff'], 4)} ({f(r['uplift_vs_ENSEMBLE']['p_conservative'])}) |")
                if per == "POOLED_2023_onward":
                    rows.append({"study": "final_combo/pooled_2023_onward", "universe": u, "signal": "FINAL_COMBO", "ic": s["FINAL_COMBO"]["mean_ic"], "uplift": r["uplift_vs_V1"]["mean_diff"], "p": r["uplift_vs_V1"]["p_conservative"], "holm_p": hp.get(("v7", "FINAL_COMBO", u, "vs_V1")), "years_positive": r["share_years_positive_vs_V1"]})
        ok = all(((v7["universes"][u].get("POOLED_2023_onward") or {}).get("uplift_vs_V1", {}).get("p_conservative") or 1) < 0.05 and ((v7["universes"][u].get("POOLED_2023_onward") or {}).get("share_years_positive_vs_V1") or 0) >= 0.6
                 and ((v7["universes"][u].get("POOLED_2023_onward") or {}).get("signals", {}).get("FINAL_COMBO", {}).get("mean_ic") or 0) >= 0.03 for u in US)
        verdict["v7:FINAL_COMBO"] = {"verdict": "RESEARCH_PRIMARY_LOCAL" if ok else "NOT_SUPPORTED", "failed": [] if ok else ["pooled 2023-onward uplift over v1 not significant (p < 0.05) / not positive in >= 60% of years / RankIC below 0.03 in both universes"]}
        L += ["", f"Verdict: **{verdict['v7:FINAL_COMBO']['verdict']}**.", ""]
    if v8:
        L += ["## v8 — NSE corporate announcements (rule-tagged; no AI reads any text)", "", f"{v8['events_total']:,} announcements, 499 securities, exact time stamps (later of announcement and dissemination time; after-close and date-only stamps go to the next session). "
              "Event study: mean return in excess of ^NSEI from the close of the session after the announcement session; p = max(date-clustered, month-clustered), two-sided; Holm family 385.", "",
              "| group | window | events | mean excess return | p | Holm p |", "|---|---|---|---|---|---|"]
        sig = {}
        for g, wr in v8["event_study"]["groups"].items():
            for w, v in wr.items():
                key = ("v8", "event", g, w)
                L.append(f"| {g} | {w} | {v['n']} | {f(None if v.get('mean') is None else 100 * v['mean'], 2)}% | {f(v.get('p'), 4)} | {f(hp.get(key), 3)} |")
                rows.append({"study": "announcements/event", "universe": "ALL", "signal": f"{g}/{w}", "ic": None, "uplift": v.get("mean"), "p": v.get("p"), "holm_p": hp.get(key), "years_positive": None})
                if hp.get(key, 1) < 0.05:
                    sig[g] = True
        if v8b:
            L += ["", "Unconditional survivor drift (all stock-sessions, same entry convention): " + ", ".join(f"{w} {100 * x['mean']:.2f}%" for w, x in v8b.items()) + ". An event group's excess return only means something relative to this."]
        for g in v8["event_study"]["groups"]:
            verdict[f"v8:{g}"] = {"verdict": "SIGNAL_LOCAL" if sig.get(g) else "NO_DETECTED_EFFECT", "failed": [] if sig.get(g) else ["no window with Holm p < 0.05"]}
        nr = v8["event_study"]["neg_risk"]
        ci = nr.get("ratio_ci95") or [None, None]
        flag = nr.get("ratio") is not None and nr["ratio"] >= 1.3 and ci[0] is not None and ci[0] > 1.0
        verdict["v8:NEG_RISK_FLAG"] = {"verdict": "RISK_FLAG_LOCAL" if flag else "NOT_SUPPORTED", "failed": [] if flag else ["share of 20-session excess returns below -10% is not >= 1.3x the base share with an interval excluding 1.0"]}
        L += ["", f"NEG_LEXICON risk flag: {nr['n_events']} events, {100 * nr['share_below_minus10pct']:.1f}% fell more than 10% below the index within 20 sessions against a base of {100 * nr['base_share']:.1f}% (ratio {nr['ratio']:.2f}, 95% interval {ci[0]:.2f}-{ci[1]:.2f}): **{verdict['v8:NEG_RISK_FLAG']['verdict']}**.", ""]
        if v8.get("universes"):
            L += ["| feature set | model | universe | mean RankIC | uplift over F30 twin | p | Holm p | years better |", "|---|---|---|---|---|---|---|---|"]
            ok = True
            for u in US:
                r = (v8["universes"].get(u) or {})
                for k, pv in (r.get("paired_vs_F30") or {}).items():
                    n = k.split(":")[1]
                    m = r["models"][k]
                    L.append(f"| F36 | {n} | {u} | {f(m['mean_ic'], 4)} | {f(pv.get('mean_diff'), 4)} | {f(pv.get('p_conservative'))} | {f(hp.get(('v8', 'F36', u, n)))} | {f(pv.get('share_years_positive'), 2)} |")
                    rows.append({"study": "features/F36", "universe": u, "signal": n, "ic": m["mean_ic"], "uplift": pv.get("mean_diff"), "p": pv.get("p_conservative"), "holm_p": hp.get(("v8", "F36", u, n)), "years_positive": pv.get("share_years_positive")})
                if r.get("paired_vs_F30"):
                    pv, pvv = r["paired_vs_F30"]["F36:ENSEMBLE"], r["paired_vs_V1"]["F36:ENSEMBLE"]
                    ok = ok and hp.get(("v8", "F36", u, "ENSEMBLE"), 1) < 0.05 and (pv.get("mean_diff") or 0) > 0 and (pvv.get("mean_diff") or 0) > 0 and (pv.get("share_years_positive") or 0) >= 0.6 and r["models"]["F36:ENSEMBLE"]["mean_ic"] >= 0.03 * (u == "PIT250")
                else:
                    ok = False
            verdict["v8:F36"] = {"verdict": "PROMISING_LOCAL" if ok else "NOT_SUPPORTED", "failed": [] if ok else ["decision rule of the pre-registration not met (Holm-significant uplift over the F30 ensemble and v1 in both universes, >= 60% of years, PIT250 RankIC >= 0.03)"]}
            L += ["", f"Feature set F36: **{verdict['v8:F36']['verdict']}**.", ""]
    if v9:
        L += ["## v9 — risk targets (next-20-session variance and downside semivariance)", "", f"{v9['first']} → {v9['last']}, {v9['origins']} weekly origins; QLIKE (lower is better); paired difference = baseline minus candidate (positive = candidate better); p one-sided conservative; Holm family 393.", "",
              "| universe | candidate vs baseline | mean QLIKE (cand / base) | mean paired diff | p | Holm p | years better | 2019-22 | 2023-25 | 2025-10→ |", "|---|---|---|---|---|---|---|---|---|---|"]
        for u in US:
            r = v9["universes"].get(u) or {}
            for k, pv in (r.get("paired") or {}).items():
                a, b = k.split(" vs ")
                pm = pv.get("period_mean_diff") or {}
                L.append(f"| {u} | {k} | {f((r['mean_qlike']).get(a), 4)} / {f((r['mean_qlike']).get(b), 4)} | {f(pv.get('mean_diff'), 4)} | {f(pv.get('p_conservative'))} | {f(hp.get(('v9', k, u)))} | {f(pv.get('share_years_positive'), 2)} | "
                         + " | ".join(f((pm.get(q) or {}).get('mean'), 4) for q in ("B_2019_2022", "C_2023_2025_09", "D_exposed")) + " |")
                if k in V9PAIRS:
                    rows.append({"study": "risk/" + k.split(" vs ")[0].split(":")[1], "universe": u, "signal": k, "ic": None, "uplift": pv.get("mean_diff"), "p": pv.get("p_conservative"), "holm_p": hp.get(("v9", k, u)), "years_positive": pv.get("share_years_positive")})
        ok = True
        for u in US:
            r = v9["universes"].get(u) or {}
            for k in ("RIDGE:VAR20 vs HAR:VAR20", "RIDGE:VAR20 vs EWMA:VAR20"):
                pv = (r.get("paired") or {}).get(k)
                if not pv:
                    ok = False
                    continue
                pm = pv.get("period_mean_diff") or {}
                ok = ok and hp.get(("v9", k, u), 1) < 0.05 and (pv.get("mean_diff") or 0) > 0 and (pv.get("share_years_positive") or 0) >= 0.6 and all(((pm.get(q) or {}).get("mean") or 0) > 0 for q in ("B_2019_2022", "C_2023_2025_09", "D_exposed"))
        verdict["v9:RISK_RIDGE"] = {"verdict": "RISK_PROMISING_LOCAL" if ok else "NOT_SUPPORTED", "failed": [] if ok else ["decision rule of the pre-registration not met (RIDGE_RISK beats HAR and EWMA, Holm p < 0.05 in both universes, >= 60% of years, positive in each period)"]}
        L += ["", f"Risk model RIDGE_RISK: **{verdict['v9:RISK_RIDGE']['verdict']}**. Descriptive (rank correlation of forecast vs realised variance): " + "; ".join(f"{u} " + ", ".join(f"{k} {v:.2f}" for k, v in sorted((v9['universes'][u].get('cross_sectional_rank_ic') or {}).items())) for u in US if u in v9["universes"]) + ".", ""]
    L += ["## Reading", "", "Nothing here is a validated edge. Verdicts are the pre-registered rules applied mechanically; a Holm p of 1.000 means the test cannot survive the multiple-testing correction, not that the effect is zero. "
          "All results use survivor-only data; RankIC values near 0.03-0.06 are the realistic ceiling for this kind of signal and are not returns. The frozen v1 composite stays the primary ranking.", ""]
    (ROOT / "docs/forecasting/NEURAL_AND_FEATURE_RESULTS.md").write_text("\n".join(L), encoding="utf-8")
    studies = {"family_size": FAMILY, "tests_completed": len(tests), "rows": rows[:160], "verdicts": verdict}
    (BASE / "v4/studies-summary.json").write_text(json.dumps(studies, indent=1, default=float, allow_nan=False))
    ls_path = sorted(BASE.glob("long-2*"))[-1] / "long-summary.json"
    ls = json.loads(ls_path.read_text())
    ls.setdefault("extension", {})["studies"] = studies
    ls_path.write_text(json.dumps(ls, indent=1, default=float, allow_nan=False))
    (BASE / "hindcast-latest" / "long-summary.json").write_text(ls_path.read_text())
    print("tests", len(tests), "verdicts", {k: v["verdict"] for k, v in verdict.items()})


if __name__ == "__main__":
    main()
