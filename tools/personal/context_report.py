#!/usr/bin/env python3
"""Aggregates the HISTORICAL studies shown beside the forecasts (announcements v8 re-run under the corrected timing rule, scheduled-FOMC risk pilot v10, as-filed earnings candidate v11, top-selection objective v12, return-distribution v13) into one small allow-listed file the Forecasts page
reads (backend/app/forecast/service.py::_context_studies). Verdicts are copied from the studies' own mechanical rules; nothing is judged here. Every row carries its evidence grade and its pre-registration hash.
Output: private-data/research/context-studies.json. Local files only."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from long_run import BASE                                  # noqa: E402

FAMILY = 413          # 393 + 2 (v10) + 2 (v11) + 8 (v12) + 2 (v13) + 4 (v14) + 2 (v15)
EXPL = "EXPLORATORY_HISTORICAL"


def load(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def prereg(name: str) -> str | None:
    d = load(ROOT / "docs/forecasting" / name)
    return d.get("sha256_of_body_without_hash") if d else None


def f(x, nd=4, plus=True):
    return "n/a" if x is None else (f"{x:+.{nd}f}" if plus else f"{x:.{nd}f}")


def v8_row(main: dict, d2: dict | None) -> dict:
    ev = main["event_study"]["groups"]
    res20 = ev["RESULTS"]["W20"]
    head = [{"label": "announcements analysed", "value": f"{main['events_total']:,} (classifier {main.get('classifier_version', '?')})"},
            {"label": "RESULTS announcements, 20-session return over the index (survivor drift not subtracted; the same drift appears after any date)", "value": f"{f(res20.get('mean'))} (n {res20.get('n')}, p {f(res20.get('p'), 3, False)})"}]
    ok = True
    for u in ("ALL", "PIT250"):
        r = (main.get("universes") or {}).get(u)
        if not r:
            ok = False
            continue
        pv = r["paired_vs_F30"]["F36:ENSEMBLE"]
        head.append({"label": f"{u}: ensemble with announcement features minus without", "value": f"{f(pv.get('mean_diff'))} RankIC (p {f(pv.get('p_conservative'), 3, False)}, years positive {f(pv.get('share_years_positive'), 2, False)})"})
        ok = ok and (pv.get("p_conservative") or 1) * FAMILY < 0.05 and (pv.get("mean_diff") or 0) > 0 and (pv.get("share_years_positive") or 0) >= 0.6
    if d2 and d2.get("universes"):
        a = d2["universes"].get("ALL", {}).get("paired_vs_F30", {}).get("F36:ENSEMBLE", {})
        head.append({"label": "sensitivity: single-stamped announcements delayed 2 sessions (ALL)", "value": f"{f(a.get('mean_diff'))} RankIC (p {f(a.get('p_conservative'), 3, False)})"})
    return {"id": "announcements_v8_1", "title": "Company announcements (rule-tagged), re-run under the corrected publication-time rule", "target": "20-session cross-sectional rank and event returns",
            "verdict": "PROMISING_UNCONFIRMED" if ok else "NOT_SUPPORTED", "evidence_grade": EXPL, "prereg_sha256": prereg("preregistration-long-v8.json"), "headline": head,
            "note": "Registered rule applied with a Bonferroni bound on the 397-test family (an upper bound of the Holm p). Nothing was sent to any AI. Survivor-conditioned panel."}


def v10_row(d: dict) -> dict:
    head = []
    for u, r in d["universes"].items():
        head.append({"label": f"{u}: scheduled-FOMC features, share of origins better", "value": f"{f(r['share_G_better'], 3, False)} (winsorised mean QLIKE gain {f(r['winsorised_mean_diff'])}, sign p {f(r['sign_p'], 3, False)})"})
    return {"id": "news_fomc_risk_v10", "title": "Scheduled global macro news (FOMC statements) on the risk forecast", "target": "next-20-session variance (risk), not returns", "verdict": d["verdict"], "evidence_grade": EXPL,
            "prereg_sha256": d.get("prereg_sha256"), "headline": head, "note": "Scheduled-meeting proximity is not news content. Ranking use of global news needs company exposure data (NOT_RUN)."}


def v11_row(d: dict) -> dict:
    prim = d["variants"]["primary"]
    head = []
    for u, r in prim["universes"].items():
        s = r.get("ens_F38E_minus_F30", {})
        if s.get("n", 0) < 3:
            head.append({"label": f"{u}: matched origins", "value": str(s.get("n", 0))})
            continue
        head.append({"label": f"{u}: earnings candidate minus price baseline (matched)", "value": f"{f(s['mean_diff'])} RankIC over {s['n']} origins (p {f(s['stack']['p_max'], 3, False)}, size gate {s['gate']['status']}, share positive {f(s['share_positive'], 2, False)})"})
        cov = r.get("coverage_by_year") or {}
        if cov:
            head.append({"label": f"{u}: matched share of eligible names (first to last year)", "value": f"{100 * list(cov.values())[0]:.0f}% ({list(cov)[0]}) to {100 * list(cov.values())[-1]:.0f}% ({list(cov)[-1]})"})
    for k in ("delay2", "cons_only"):
        if k in d["variants"]:
            head.append({"label": f"robustness {k}", "value": d["variants"][k]["decision"]["verdict"]})
    return {"id": "earnings_v11", "title": "As-filed quarterly earnings features (growth, acceleration, margin, loss, own-history proxy)", "target": "20-session cross-sectional rank, matched observations", "verdict": d["verdict"],
            "evidence_grade": EXPL, "prereg_sha256": d.get("prereg_sha256"), "headline": head,
            "note": "No analyst consensus exists before release: the surprise-like feature is an own-history PROXY, never called a surprise. Filings of delisted securities were not collected. Prospective records exist under the separate candidate version EARN_F38E_v1."}


def v12_row(d: dict) -> dict:
    head = []
    for u, ur in d["universes"].items():
        pk = ur["picks"]["kept"]
        head.append({"label": f"{u}: mean 20-session return of the top 20 (open next day to close of session 20; gross), v1 / momentum / frozen ensemble / top-objective model", "value": " / ".join(f"{100 * pk[m]['mean_m1']:.2f}%" for m in ("V1", "MOM12_1", "C0", "T1"))})
        head.append({"label": f"{u}: share of the top 20 that land in the realised top decile (chance 10%), v1 / momentum / ensemble / top-objective", "value": " / ".join(f"{100 * pk[m]['mean_p10']:.0f}%" for m in ("V1", "MOM12_1", "C0", "T1"))})
        t = ur["paired_m1"]["E1 minus C0"]
        head.append({"label": f"{u}: ensemble trained on the executable target instead of the journal target, top-20 gain over the control (one-sided 95% upper bound)", "value": f"{100 * t['mean_diff']:+.2f} points ({100 * t['futility_upper95']:+.2f}); worthwhile margin +0.25"})
    head.append({"label": "reading", "value": "the ensemble's picks are reliably above median but rarely extreme winners, so its top 20 earns less than v1 or 12-minus-1 momentum; the top-objective model helps only in the full universe"})
    verdicts = {a: b["verdict"] for a, b in d["decision"].items()}
    return {"id": "topselect_v12", "title": "Top-20 selection: does training on the executable target or a top-focused objective close the gap to momentum?", "target": "executable 20-session return of the 20 highest-ranked stocks (open next session to close of session 20)",
            "verdict": "INCONCLUSIVE" if all(v == "INCONCLUSIVE" for v in verdicts.values()) else "; ".join(f"{k}: {v}" for k, v in verdicts.items()), "evidence_grade": EXPL, "prereg_sha256": d.get("prereg_sha256"), "headline": head[:8],
            "note": "Development data only (2012-2026 fully exposed, ended listings included, residual panel defects apply); two arms against two incumbents in two universes, Bonferroni 0.00625; the target mismatch between the journal label (close to close) and the executable simulator is versioned (Y_CC_v1 / Y_EXEC_v1) and tested; nothing was tuned."}


def v13_row(d: dict) -> dict:
    head = []
    for u, ur in d["universes"].items():
        c = ur["clean"]
        t, m, h = c["paired"]["D_RISK vs B_HIST"], c["models"]["D_RISK"], c["models"]["B_HIST"]
        head.append({"label": f"{u}: risk-scaled range minus the stock's own 3-year history, mean pinball loss", "value": f"{100 * t['relative_improvement']:+.2f}% (p {t['stack']['p_max']:.3f}, better in {100 * t['share_positive']:.0f}% of weeks and {100 * t['years_positive']:.0f}% of years)"})
        head.append({"label": f"{u}: share of outcomes inside the 90% / 50% range (nominal 90 / 50), risk-scaled; own history", "value": f"{100 * m['pooled_cov90']:.1f}% / {100 * m['pooled_cov50']:.1f}%; history {100 * h['pooled_cov90']:.1f}% / {100 * h['pooled_cov50']:.1f}%"})
        head.append({"label": f"{u}: mean 90% range width (log return), risk-scaled / history", "value": f"{m['mean_width90']:.4f} / {h['mean_width90']:.4f}"})
    a = d["universes"]["ALL"]["clean"]["paired"]
    head.append({"label": "ALL: ridge risk scale minus EWMA scale; median minus predicting zero (mean absolute error)", "value": f"{100 * a['D_RISK vs D_EWMA']['relative_improvement']:+.2f}% (p {a['D_RISK vs D_EWMA']['stack']['p_max']:.3f}); median {100 * a['median: D_RISK vs zero-return (MAE, positive = model better)']['relative']:+.2f}% (no skill)"})
    return {"id": "distribution_v13", "title": "Named-stock return range for the next 20 sessions (quantiles)", "target": "log return from the next open to the close of session 20, five quantiles (5/25/50/75/95%)", "verdict": d["decision"]["verdict"],
            "evidence_grade": EXPL, "prereg_sha256": d.get("prereg_sha256"), "headline": head[:8],
            "note": "Mechanical verdict INCONCLUSIVE: the registered width criterion (range no wider than the history baseline's) failed by 0.1% (all) and 1.2% (top 250) although the history baseline's 90% range only held 88% of outcomes; the rule was not changed after the result. The median carries no supported direction. Survivorship-reduced panel, development data; prospective records (candidate DIST_RISK_v1) are the only possible confirmation."}


def v14_row(d: dict) -> dict:
    pr = d["variants"]["primary"]
    head = [{"label": "official table of target-rate changes (central bank's own page); exact-change events used (announced change in basis points, not a surprise)", "value": f"{d['events_total']} from 2015-12 to 2026-09; {d['events_primary']} confirmed against scheduled meetings, 2 emergency cuts excluded"}]
    for u, ur in pr["universes"].items():
        t1, t2 = ur["T1"], ur["T2"]
        head.append({"label": f"{u}: does a stock's past sensitivity predict the direction of its reaction to the next change (rank correlation, per event)", "value": f"{t1['mean']:+.3f} over {t1['n_events']} events (p {t1['p_max']:.3f}; worthwhile +0.05; detectable {t1['mde_80pct_one_sided_05']:.3f})"})
        head.append({"label": f"{u}: does that exposure rank the next 20 sessions after the entry open", "value": f"{t2['mean']:+.3f} (p {t2['p_max']:.2f}; worthwhile +0.03; detectable {t2['mde_80pct_one_sided_05']:.3f})"})
    return {"id": "fed_policy_v14", "title": "Official US rate decisions with measured content (announced change, learned stock exposure)", "target": "reaction direction and 20-session cross-sectional rank after an announced change", "verdict": f"exposure persistence: {d['decision']['T1_exposure_persistence']}; drift: {d['decision']['T2_drift']}",
            "evidence_grade": EXPL, "prereg_sha256": d.get("prereg_sha256"), "headline": head[:8],
            "note": "Only about two dozen testable events, so the drift test cannot rule small effects in or out; the history of release times is reconstructed (standard 14:00 US Eastern practice, confirmed against the scheduled-meeting calendar), the table was first seen locally on 21 Nov 2026. A common market shock is removed with each stock's own market beta. Domestic (RBI) announcements, expectations-based surprises and feature-set comparisons with company-only variants were NOT run."}


def v15_row(d: dict, cov: dict | None) -> dict:
    a = d["A_pooled"]
    head = []
    if cov and cov.get("gate"):
        qs = cov.get("quarters", {})
        last = sorted(qs)[-1] if qs else None
        if last:
            head.append({"label": "as-filed results coverage, March 2025 to September 2026 quarters: usable share of issuers expected (latest quarter; range over the seven)", "value": f"{100 * qs[last]['usable_share_of_expected']:.1f}% ({100 * min(v['usable_share_of_expected'] for v in qs.values()):.1f}-{100 * max(v['usable_share_of_expected'] for v in qs.values()):.1f}%); gate for current earnings output {'OPEN' if cov['gate'].get('open') else 'CLOSED'}"})
    for u, r in a["universes"].items():
        s = r.get("ens_F38E_minus_F30", {})
        if s.get("n", 0) >= 3:
            head.append({"label": f"{u}: earnings candidate minus the same price baseline, all matched origins since 2012 (restored coverage included)", "value": f"{f(s['mean_diff'])} RankIC over {s['n']} origins (p {f(s['stack']['p_max'], 3, False)}; worthwhile +0.010)"})
    for u, w in d["B_restored_window"].items():
        if w.get("n", 0) >= 10 and "mean_diff" in w:
            head.append({"label": f"{u}: restored window only (origins from April 2025), difference with 95% interval; matched share of eligible stocks", "value": f"{f(w['mean_diff'])} [{f(w['ci95_block'][0])}, {f(w['ci95_block'][1])}] over {w['n']} origins; detectable {w['mde_80pct_one_sided_05']:.3f}; matched {100 * (w.get('matched_share_mean') or 0):.0f}%; {w['state']}"})
        else:
            head.append({"label": f"{u}: restored window only", "value": str(w.get("state"))})
    return {"id": "earnings_restored_v15", "title": "As-filed earnings features with the restored 2025-26 filings (same candidate, frozen baseline)", "target": "20-session cross-sectional rank, matched observations", "verdict": f"pooled: {d['verdict_A']}; restored window: " + ", ".join(f"{u} {s}" for u, s in d["verdict_B"].items()),
            "evidence_grade": EXPL, "prereg_sha256": d.get("prereg_sha256"), "headline": head[:8],
            "note": "The candidate and its frozen learners are unchanged (earlier verdict FUTILE); only the data changed. The restored window holds about 75 weekly origins, so a small effect cannot be ruled in or out there. Banks are read from the exchange's bank template; insurers stay missing. Filings of delisted securities were not collected."}


def main() -> None:
    rows = []
    v8, v8d = load(BASE / "v8r/v8-results.json"), load(BASE / "v8r-delay2/v8-results.json")
    if v8 and v8.get("universes", {}).get("PIT250"):
        rows.append(v8_row(v8, v8d))
    v10 = load(BASE / "v10/v10-results.json")
    if v10:
        rows.append(v10_row(v10))
    v11 = load(BASE / "v11/v11-results.json")
    if v11 and "verdict" in v11:
        rows.append(v11_row(v11))
    v12 = load(BASE / "v12/v12-results.json")
    if v12 and "decision" in v12:
        rows.append(v12_row(v12))
    v13 = load(BASE / "v13/v13-results.json")
    if v13 and "decision" in v13:
        rows.append(v13_row(v13))
    v15 = load(BASE / "v15/v15-results.json")
    if v15 and v15.get("grade") == "EXPLORATORY_HISTORICAL":
        rows.append(v15_row(v15, load(BASE / "earnings/integrated-coverage.json")))
    v14 = load(BASE / "v14/v14-results.json")
    if v14 and "decision" in v14:
        rows.append(v14_row(v14))
    out = {"schema": "TR_CONTEXT_STUDIES_V1", "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "studies": rows,
           "separation_note": "Historical context studies are exploratory (local, survivor-conditioned, uncorrected for the full test family) and do not influence the default ranking. Prospective journal evidence and any validated forecast are reported separately."}
    (BASE / "context-studies.json").write_text(json.dumps(out, indent=1, allow_nan=False))
    print(json.dumps([{k: r[k] for k in ("id", "verdict")} for r in rows]))


if __name__ == "__main__":
    main()
