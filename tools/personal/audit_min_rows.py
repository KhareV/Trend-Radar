#!/usr/bin/env python3
"""Minimum number of rows whose outcomes would have to be wrong, in the most favourable way, for the earnings model's gain over a baseline to reach the 0.10 pp margin (audit follow-up, 23 Nov 2026).
For fixed forecasts a row's contribution c can move to at most +d (d = |model - baseline|), a change of up to (d - c) (exact range in app/forecast/auditbounds.py). With date weights w (1 / (T n_t)) the most helpful rows are those with the largest w * (d - c):
sort descending, add until G + sum >= margin. Reports the minimum count, its share of rows, and for comparison the loose 'share of the possible upward change' (needed gain / total possible upward change). Uses the SAVED predictions of replay v18 (original) with TR_PRICE_BASIS=off semantics:
the audit's own collection (accuracy_audit.collect), no outcome is changed on disk."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np

os.environ.setdefault("TR_PRICE_BASIS", "off")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import accuracy_audit as AA                               # noqa: E402
import replay_earnings as RE                              # noqa: E402
from app.forecast import auditbounds as AB                # noqa: E402

MARGIN = 0.10


def main() -> None:
    inputs = RE.build_inputs()
    p, f30 = inputs[0], inputs[1]
    ylog = RE.exec_log(p)
    fl = AA.Flags(p)
    out = {}
    for u in RE.UNIVERSES:
        probe = [i for i in RE.LR.Study(p, f30, "dev", len(p.dates)).origins if p.dates[i] >= RE.START]
        og, cum_l, _, cum_n = RE.expanding_log_mean(p, u, f30, ylog, probe)
        hm = {}
        for l in (RE.OUT / u / "generation.ndjson").read_text().splitlines():
            i = json.loads(l)["body"]["origin_index"]
            k = int(np.searchsorted(og, i - RE.H - 2, side="right"))
            if k and cum_n[k - 1] >= 1000:
                hm[i] = (np.exp(cum_l[k - 1] / cum_n[k - 1]) - 1.0) * 100.0
        recs = AA.collect(u, p, ylog, hm, fl)["recs"]
        T = len(recs)
        model = np.concatenate([r["fc"]["R_EARN"] for r in recs])
        w = np.concatenate([np.full(len(r["act"]), 1.0 / (T * len(r["act"]))) for r in recs])
        act = np.concatenate([r["act"] for r in recs])
        out[u] = {"rows": int(len(w)), "baselines": {}}
        for base in ("R_BASE", "ZERO", "HIST_MEAN"):
            b = np.concatenate([r["fc"][base] for r in recs])
            c = AB.contribution(model, b, act)
            d = np.abs(model - b)
            G = float((w * c).sum())
            gain_possible = w * (d - c)                       # each row's largest possible increase of the gain
            total_up = float(gain_possible.sum())
            order = np.argsort(-gain_possible)
            csum = np.cumsum(gain_possible[order])
            need = MARGIN - G
            n_min = int(np.searchsorted(csum, need) + 1) if csum[-1] >= need else None
            out[u]["baselines"][base] = {"gain_pp": G, "needed_increase_pp": need, "total_possible_upward_change_pp": total_up, "share_of_possible_upward_change_needed": None if total_up <= 0 else need / total_up,
                                         "minimum_rows": n_min, "minimum_rows_share_of_all": None if n_min is None else n_min / len(w), "reachable": n_min is not None,
                                         "rows_if_picked_by_flag_only": None}
    (RE.BASE / "replay-v18" / "audit" / "min-rows.json").write_text(json.dumps(out, indent=1))
    for u, v in out.items():
        for b, x in v["baselines"].items():
            print(u, b, "gain %.5f" % x["gain_pp"], "| needed +%.4f" % x["needed_increase_pp"], "| total possible up %.4f" % x["total_possible_upward_change_pp"], "| share of possible upward change %.3f" % (x["share_of_possible_upward_change_needed"] or float("nan")), "| MIN ROWS", x["minimum_rows"], "of", v["rows"], "(%.3f%%)" % (100 * (x["minimum_rows_share_of_all"] or float("nan"))))


if __name__ == "__main__":
    main()
