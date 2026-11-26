#!/usr/bin/env python3
"""Renders docs/forecasting/EXTENSION_RESULTS.md and merges an `extension` block into long-summary.json from the v3 run directory (part A: v3a-results.json; parts B/C: combo-results.json), applying the
pre-registered rule of preregistration-long-v3.json mechanically. Pretrained models and combinations are evaluated only on 2019+ on a 20-session grid, so they can never satisfy clause (i) (a long
walk-forward in both universes): they are reported, never promoted."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.forecast.research import holm       # noqa: E402

BASE = Path.home() / "Library/Application Support/TrendRadar/private-data/research"
f = lambda x, d=3: "—" if x is None else f"{x:.{d}f}"           # noqa: E731
MODELS = ("RIDGE", "ELASTICNET", "GBT", "NN3", "ENSEMBLE")


PRE, SEL, POST = ("2012", "2018"), ("2019", "2022"), ("2023", "2025")


def period_uplift(yearly_ens: dict, yearly_v1: dict) -> dict:
    """Mean of (ensemble - v1) yearly RankIC in the pre-selection years, the 2019-22 selection window (in-sample for the settings) and the post-selection years."""
    out = {}
    for name, (lo, hi) in (("pre_selection_2012_18", PRE), ("selection_2019_22", SEL), ("post_selection_2023_25", POST)):
        ys = [y for y in yearly_ens if lo <= y <= hi]
        out[name] = float(np.mean([yearly_ens[y] - yearly_v1[y] for y in ys])) if ys else None
    return out


def main(v3: Path) -> None:
    a = json.loads((v3 / "v3a-results.json").read_text())
    c = json.loads((v3 / "combo-results.json").read_text()) if (v3 / "combo-results.json").exists() else None
    L = ["# Extension study results (19 Nov 2026)", "",
         "Pre-registration `preregistration-long-v3.json` (+ amendments D1, D2). Real NSE data only; every security survives to today (survivor-conditioned) in every universe, PIT250/PIT150 are the 250/150 most liquid names AS OF each origin. "
         "p-values are conservative and one-sided. Hyper-parameters were chosen on 2019-22, so years before 2019 carry a mild look-ahead.", "",
         f"## A. Long walk-forward out-of-sample record, {a['first']} → {a['last']} ({a['origins']} weekly origins, 20-session horizon, frozen hyper-parameters)", ""]
    fam_p = []
    for vname, r in a["variants"].items():
        L += [f"### {vname.replace('_', ' ')}", "", "| signal | mean RankIC | p | uplift over frozen v1 (mean, p) | years better than v1 |", "|---|---|---|---|---|"]
        v1y = r["yearly_mean_ic"]["V1"]
        for n in ("V1", "MOM12_1") + MODELS:
            m = r["models"].get(n)
            if not m:
                continue
            pu = r["paired_vs_v1"].get(n, {})
            yy = r["yearly_mean_ic"][n]
            better = f"{sum(1 for y in yy if yy[y] > v1y[y])}/{len(yy)}" if n != "V1" else "—"
            L.append(f"| {n} | {f(m['mean_ic'], 4)} | {f(m.get('p_conservative'))} | {'—' if n == 'V1' else f(pu.get('mean_diff'), 4) + ', ' + f(pu.get('p_conservative'))} | {better} |")
            if n in MODELS and pu.get("p_conservative") is not None:
                fam_p.append((vname, n, pu["p_conservative"]))
        L += ["", f"Random-score null: 99th percentile of the mean RankIC = {f(r['random_score_mean_ic_p99'], 4)}.", ""]
    prior = 96 + 36
    extra_c = 0
    for fn in ("combo-results-first.json", "combo-results.json"):            # amendment V3-D3: the combination family was run twice and both runs count
        if (v3 / fn).exists():
            for per, pp in json.loads((v3 / fn).read_text())["periods"].items():
                extra_c += sum(1 for s_, v in pp["signals"].items() if "uplift_vs_v1" in v)
    total = len(fam_p) + extra_c + prior
    adj = holm([p for *_, p in fam_p] + [1.0] * (total - len(fam_p)))[: len(fam_p)]
    holm_p = {(v, n): x for (v, n, _), x in zip(fam_p, adj)}
    verdicts = {}
    for n in MODELS:
        va, vp = a["variants"]["ALL"], a["variants"]["PIT250_trained"]
        c1 = holm_p.get(("ALL", n), 1) < 0.05 and holm_p.get(("PIT250_trained", n), 1) < 0.05 and (va["paired_vs_v1"][n].get("mean_diff") or 0) > 0 and (vp["paired_vs_v1"][n].get("mean_diff") or 0) > 0
        ab = a["variants"]["ALL_no_liquidity_feature"]["models"][n]["mean_ic"]
        c2 = ab >= 0.5 * va["models"][n]["mean_ic"]
        yy, v1y = va["yearly_mean_ic"][n], va["yearly_mean_ic"]["V1"]
        keep = [y for y in yy if not (SEL[0] <= y <= SEL[1])]                  # the 2019-22 selection window is in-sample for the settings: excluded from clause (iii)
        c3 = sum(1 for y in keep if yy[y] > v1y[y]) >= 0.6 * len(keep)
        c4 = va["models"][n]["mean_ic"] > va["random_score_mean_ic_p99"] and vp["models"][n]["mean_ic"] > vp["random_score_mean_ic_p99"]
        failed = [k for k, ok in (("(i) Holm-significant uplift over v1 in BOTH ALL and PIT250", c1), ("(ii) survives the liquidity-feature ablation", c2), ("(iii) uplift in >= 60% of the years outside the 2019-22 selection window", c3), ("(iv) beats the random-score 99th percentile", c4)) if not ok]
        verdicts[n] = {"verdict": "PROMISING_LOCAL" if not failed else "NOT_SUPPORTED", "failed": failed, "holm_all": holm_p.get(("ALL", n)), "holm_pit250": holm_p.get(("PIT250_trained", n))}
    L += ["### Pre-registered decision rule (part A models)", "", f"Holm family = {total} ({len(fam_p)} part-A paired tests + {extra_c} part-B/C paired tests + 96 + 36 earlier looks counted as p=1).", "",
          "| model | verdict | Holm p ALL | Holm p PIT250 | failed clauses |", "|---|---|---|---|---|"]
    for n, v in verdicts.items():
        L.append(f"| {n} | {v['verdict']} | {f(v['holm_all'])} | {f(v['holm_pit250'])} | {'; '.join(v['failed']) or 'none'} |")
    L.append("")
    L += ["### Where the uplift comes from: by period (ensemble minus frozen v1, mean of yearly RankIC differences)", "",
          "The 2019-22 window is where the hyper-parameters were chosen (in-sample); only 2023-25 is post-selection. The pooled figures above mix all three.", "", "| universe | 2012-18 (pre-selection) | 2019-22 (selection window, in-sample) | 2023-25 (post-selection) |", "|---|---|---|---|"]
    per_u = {}
    for vname in ("ALL", "PIT250_trained", "PIT150_trained"):
        r = a["variants"][vname]
        per_u[vname] = period_uplift(r["yearly_mean_ic"]["ENSEMBLE"], r["yearly_mean_ic"]["V1"])
        L.append(f"| {vname.replace('_trained', '')} | {f(per_u[vname]['pre_selection_2012_18'], 4)} | {f(per_u[vname]['selection_2019_22'], 4)} | {f(per_u[vname]['post_selection_2023_25'], 4)} |")
    L += ["", "After the settings were chosen the ensemble's edge over v1 is about +0.016 across all surviving stocks and about zero (+0.001) among the 250 most liquid: the recent edge sits in the least-liquid names.", ""]
    try:
        sys.path.insert(0, str(ROOT / "tools/personal"))
        from long_run import BASE as _B, load_all                       # noqa: E402
        _p, _f = load_all(_B / "history-max")
        el = _f["eligible"].sum(axis=0)
        L += ["### Cohort size by year (why ALL and PIT250 are not independent replications)", "", "| year | median eligible names | share of weekly origins with more than 250 eligible (PIT250 actually restricts) | more than 150 |", "|---|---|---|---|"]
        for y in range(2012, 2026):
            idx = [i for i, d in enumerate(_p.dates) if d.startswith(str(y)) and el[i] > 0]
            if idx:
                L.append(f"| {y} | {int(np.median(el[idx]))} | {np.mean([el[i] > 250 for i in idx]):.0%} | {np.mean([el[i] > 150 for i in idx]):.0%} |")
        L += ["", "Before about 2017 PIT250 is identical to ALL for much of the sample, and the eligible pool grows from ~180 to ~470 names as survivors accumulate, so the universe comparison is confounded with era. The 'weaker among liquid stocks' pattern is therefore suggestive, not established.", ""]
    except Exception as exc:       # noqa: BLE001
        L += [f"(cohort-size table unavailable: {type(exc).__name__})", ""]
    ext = {"long_walk_forward": {}, "pretrained": {}, "combos": {}, "verdicts": {n: {"verdict": v["verdict"], "failed": v["failed"]} for n, v in verdicts.items()}, "first": a["first"], "last": a["last"]}
    for vname in ("ALL", "PIT250_trained", "PIT150_trained"):
        r = a["variants"][vname]
        e = r["models"]["ENSEMBLE"]
        ext["long_walk_forward"][vname] = {"ensemble_ic": e["mean_ic"], "v1_ic": r["models"]["V1"]["mean_ic"], "uplift": r["paired_vs_v1"]["ENSEMBLE"].get("mean_diff"), "uplift_p": r["paired_vs_v1"]["ENSEMBLE"].get("p_conservative"),
                                            "uplift_pre": per_u[vname]["pre_selection_2012_18"], "uplift_selection": per_u[vname]["selection_2019_22"], "uplift_post": per_u[vname]["post_selection_2023_25"], "ensemble_ic_without_liquidity": a["variants"][{"ALL": "ALL_no_liquidity_feature", "PIT250_trained": "PIT250_no_liquidity_feature"}[vname]]["models"]["ENSEMBLE"]["mean_ic"] if vname in ("ALL", "PIT250_trained") else None}
    if c:
        L += ["## B/C. Pretrained zero-shot models and combinations (PIT250, 20-session origin grid from 2019)", "",
              f"Evidence grade: {c['evidence_grade']}. Pretrained checkpoints post-date every evaluated origin (retrospective). Ridge-stack weights (fitted on 2019-22 only): {json.dumps({k: round(v, 3) for k, v in (c.get('stack_weights') or {}).items()})}.", ""]
        for per, pp in c["periods"].items():
            note = " **(IN-SAMPLE: the ensemble settings and the stack weights were chosen on these origins; not evidence)**" if per == "validation" else (" (already seen; development data)" if per == "exposed" else " (post-selection but only ~36 origins: very low power, a 95% interval for the uplift is about +/-0.07)")
            L += [f"### {per}: {pp['origins']} origins {pp['first']} → {pp['last']}{note}", "", "| signal | mean RankIC | p (cons., one-sided) | uplift over v1 (mean, p) |", "|---|---|---|---|"]
            for s, v in sorted(pp["signals"].items()):
                u = v.get("uplift_vs_v1") or {}
                L.append(f"| {s} | {f(v['mean_ic'], 4)} | {f(v.get('p_conservative'))} | {'—' if s == 'V1' else f(u.get('mean_diff'), 4) + ', ' + f(u.get('p_conservative'))} |")
            L.append("")
            if per == "locked":
                ext["pretrained"][per] = {s: {"ic": v["mean_ic"], "p": v.get("p_conservative")} for s, v in pp["signals"].items() if s in ("CHRONOS2", "TIREX2", "TIMESFM", "KRONOS", "V1", "ENSEMBLE")}
                ext["combos"][per] = {s: {"ic": v["mean_ic"], "uplift": (v.get("uplift_vs_v1") or {}).get("mean_diff"), "uplift_p": (v.get("uplift_vs_v1") or {}).get("p_conservative")} for s, v in pp["signals"].items() if "+" in s or s.startswith("RIDGE_STACK")}
        L += ["Pretrained and combined signals cover only 2019 onward and cannot satisfy clause (i); they are reported, not promoted. Any promotion beyond RESEARCH_ONLY needs prospective journal evidence.", ""]
    (ROOT / "docs/forecasting/EXTENSION_RESULTS.md").write_text("\n".join(L), encoding="utf-8")
    (v3 / "extension-summary.json").write_text(json.dumps(ext, indent=1, default=float, allow_nan=False))
    # merge into the long-summary that the Forecasts page reads
    ls_path = sorted(BASE.glob("long-2*"))[-1] / "long-summary.json"
    ls = json.loads(ls_path.read_text())
    ls["extension"] = ext
    ls_path.write_text(json.dumps(ls, indent=1, default=float, allow_nan=False))
    (BASE / "hindcast-latest" / "long-summary.json").write_text(ls_path.read_text())
    print(json.dumps({n: v["verdict"] for n, v in verdicts.items()}))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
