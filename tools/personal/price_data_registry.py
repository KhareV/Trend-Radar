#!/usr/bin/env python3
"""Registry of the PRICE-DATA VERSION behind every existing prospective journal record (audit follow-up, 23 Nov 2026), written OUTSIDE the hash chains (shadow/price-data-versions.json) so no journal file changes.
The records were written before the exchange-verified price-basis sidecar existed (sidecar generated 2026-11-22T08:..Z), so every one of them was built on the UNCORRECTED provider series. Where the record's own data hash (sha256 of the adjusted closes visible at its origin) can still be
reproduced, the registry states which version reproduces it; the hash covers all history, so a later provider re-adjustment (a new dividend) makes older hashes irreproducible under BOTH versions: that is stated, not hidden. For each affected security the record's own value is listed
(the frozen-v1 / ranking score or the range quantiles) together with the value that would result from the corrected series for the deterministic frozen v1 composite, as an interpretation aid; these recomputed values are NOT journal records.
Usage: backend/.venv312/bin/python tools/personal/price_data_registry.py"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.forecast import shadow as SH                    # noqa: E402
from app.forecast.v1_asof import composite_at            # noqa: E402
from long_run import BASE                                # noqa: E402
from shadow_run import load_store                        # noqa: E402

JOURNAL = BASE / "shadow"
FILES = ("predictions.ndjson", "risk-predictions.ndjson", "distribution-forecasts.ndjson")


def main() -> None:
    side = json.loads((BASE / "history-max" / "price-basis-corrections.json").read_text())
    affected = sorted({c["ticker"] for c in side["corrections"]})
    os.environ["TR_PRICE_BASIS"] = "off"
    p0 = load_store(BASE / "history-max")
    os.environ["TR_PRICE_BASIS"] = ""
    p1 = load_store(BASE / "history-max")
    recs = []
    for fn in FILES:
        for n, line in enumerate((JOURNAL / fn).read_text().splitlines()):
            if not line.strip():
                continue
            r = json.loads(line)
            b = r["body"]
            if b.get("kind") == "NOTE" or "data_sha256" not in b:
                continue
            o = p0.dates.index(b["origin_session"])
            h0, h1 = SH.data_hash(p0, o), SH.data_hash(p1, o)
            match = "REPRODUCES_UNCORRECTED_SERIES" if b["data_sha256"] == h0 else ("REPRODUCES_CORRECTED_SERIES" if b["data_sha256"] == h1 else "NOT_REPRODUCIBLE_NOW (the provider re-adjusted history after the record was written)")
            entry = {"file": fn, "line": n + 1, "record_sha256": r["sha256"][:16], "kind": b["kind"], "candidate_version": b.get("candidate_version"), "model": b.get("model"), "origin_session": b["origin_session"], "written_utc": b["written_utc"], "data_sha256": b["data_sha256"][:16],
                     "price_data_version": "UNCORRECTED_PROVIDER_SERIES (written before the sidecar existed)", "hash_check": match, "affected_securities": {}}
            for t in affected:
                if t in b.get("tickers", []):
                    k = b["tickers"].index(t)
                    sec = {"in_record": True}
                    if "scores" in b and isinstance(b["scores"], list) and k < len(b["scores"]):
                        sec["recorded_value"] = b["scores"][k]
                    if "quantiles" in b and k < len(b["quantiles"]):
                        sec["recorded_quantiles_log"] = b["quantiles"][k]
                    entry["affected_securities"][t] = sec
                else:
                    entry["affected_securities"][t] = {"in_record": False}
            recs.append(entry)
    interp = {}
    for o_date in sorted({r["origin_session"] for r in recs}):
        o = p0.dates.index(o_date)
        v0, v1 = composite_at(p0, o), composite_at(p1, o)
        for t in affected:
            k = p0.tickers.index(t)
            interp.setdefault(o_date, {})[t] = {"frozen_v1_composite_uncorrected": None if not np.isfinite(v0[k]) else round(float(v0[k]), 4), "frozen_v1_composite_with_sidecar": None if not np.isfinite(v1[k]) else round(float(v1[k]), 4),
                                               "note": "deterministic frozen-v1 recomputation on the store as it is now, for interpretation only; not a journal record"}
    out = {"schema": "TR_PRICE_DATA_VERSIONS_V1", "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "sidecar_generated_utc": side["generated_utc"],
           "versions": {"UNCORRECTED_PROVIDER_SERIES": "the stored provider series without any exchange-verified price-basis correction: every record written before 2026-11-22", "SIDECAR_V1": "the same series with the five exchange-verified price-basis corrections (CDSL 2017-07-03, CGCL/GPIL/MOTILALOFS 2024-01-01, TRENT 2026-01-01); used by records written after the sidecar, which state it in their own `price_basis` fields"},
           "affected_securities": {c["ticker"]: {"break_session": c["date"], "ratio": c["ratio"], "what": "the provider adjusted the corporate action one session early, creating a false one-session fall in the older series (verified against the exchange's own bars)"} for c in side["corrections"]},
           "how_to_read": "TRENT's inputs in every record below contain a false -33% session on 2026-01-01 (it was below the pipeline's 35% break threshold, so TRENT was not excluded): its 12-1 momentum, volatility, drawdown features and frozen-v1 composite are distorted until the break leaves the lookback windows (about 253 sessions); the other four securities' breaks (2017, 2024-01-01) lie outside every feature window of the records. The 20-session OUTCOME of TRENT in these records will be measured on the ORIGINAL price series by the journal's scorer unless the sidecar is applied at scoring time: outcomes crossing the break do not exist yet (all windows start after 2026-11-17).",
           "records": recs, "interpretation_aid": interp}
    (JOURNAL / "price-data-versions.json").write_text(json.dumps(out, indent=1, default=float, allow_nan=False))
    import collections
    print(len(recs), "records;", collections.Counter(r["hash_check"][:30] for r in recs))
    print(json.dumps(interp, indent=1)[:900])


if __name__ == "__main__":
    main()
