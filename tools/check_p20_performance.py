#!/usr/bin/env python3
"""Check the measured, provisional local P20 lab regression budget.

This is not a field INP, production SLA or cross-hardware performance claim.
"""
import argparse
import json
import math
from pathlib import Path


def check(report, budget):
    failures, unavailable = [], []
    if not isinstance(report,dict) or not isinstance(budget,dict):
        return {"status":"FAIL", "failures":["INVALID_CONTRACT"], "unavailable":[]}
    if report.get("schema") != "P20_CORE_BROWSER_PERF_V1" or budget.get("schema") != "P20_LAB_BUDGET_V1":
        return {"status":"FAIL", "failures":["INVALID_CONTRACT"], "unavailable":[]}
    samples = report.get("samples", [])
    expected = {"response_bytes","ttfb_ms","lcp_ms","cls","inp_ms","interaction_ready_ms","storage_keys"}
    maximums = budget.get("maximums")
    if not isinstance(maximums,dict) or set(maximums)!=expected or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0 for v in maximums.values()):
        return {"status":"FAIL", "failures":["INVALID_BUDGET"], "unavailable":[]}
    if not isinstance(samples,list) or any(not isinstance(s,dict) for s in samples):
        return {"status":"FAIL", "failures":["INVALID_SAMPLE_MATRIX"], "unavailable":[]}
    modes = ("cold", "warm", "outage_cached", "outage_snapshot")
    if len(samples) != 12 or any(sum(s.get("mode")==m for s in samples)!=3 for m in modes):
        failures.append("INCOMPLETE_SAMPLE_MATRIX")
    for index, sample in enumerate(samples):
        for field, maximum in budget["maximums"].items():
            value = sample.get(field)
            if value is None:
                unavailable.append({"sample":index,"field":field})
                if field != "inp_ms" and not (field == "response_bytes" and str(sample.get("mode","")).startswith("outage")):
                    failures.append(f"{index}:{field}:UNMEASURED")
                continue
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0 or value>maximum:
                failures.append(f"{index}:{field}:OUTSIDE_LAB_BUDGET")
        if sample.get("mode") in ("cold","warm") and sample.get("population") != 601:
            failures.append(f"{index}:INVALID_POPULATION")
        if str(sample.get("mode","")).startswith("outage") and not any(t in sample.get("ui_state","").lower() for t in ("offline","unavailable","blocked")):
            failures.append(f"{index}:OUTAGE_PROVENANCE_MISSING")
    return {"status":"FAIL" if failures else "PASS", "scope":"PROVISIONAL_LOCAL_SYNTHETIC_LAB_ONLY",
            "failures":failures,"unavailable":unavailable,"samples":len(samples),"field_inp":"NOT_MEASURED","production_sla":"NOT_ESTABLISHED"}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input",type=Path,required=True)
    parser.add_argument("--budget",type=Path,required=True)
    args=parser.parse_args()
    try: result=check(json.loads(args.input.read_text()),json.loads(args.budget.read_text()))
    except (ValueError,KeyError,TypeError,OSError): result={"status":"FAIL","failures":["MISSING_OR_INVALID_EVIDENCE"]}
    print(json.dumps(result,indent=2))
    return result["status"]!="PASS"

if __name__=="__main__":raise SystemExit(main())
