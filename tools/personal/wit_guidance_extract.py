#!/usr/bin/env python3
"""Extract Wipro's next-quarter IT Services revenue guidance range and the reported IT Services revenue from the 12 exchange-disseminated
results press releases (research/sec-guidance, fetched by sec_guidance_preflight.py wit_nse). Text evidence spans kept; ambiguous -> missing.
Needs pypdf (system python3); reads the private store only; no price or return is read."""
import datetime as dt, gzip, io, json, re, sys
from pathlib import Path

R = Path.home() / "Library/Application Support/TrendRadar/private-data/research/sec-guidance"
NUM = r"\$?\s?([0-9][0-9,]*(?:\.[0-9]+)?)\s*(million|billion|Mn|Bn)?"


def txt_of(sha):
    import pypdf
    b = gzip.decompress((R / "raw" / f"{sha}.gz").read_bytes())
    return re.sub(r"\s+", " ", " ".join((p.extract_text() or "") for p in pypdf.PdfReader(io.BytesIO(b)).pages))


def val(s, unit):
    v = float(s.replace(",", ""))
    return v * 1000 if unit and unit.lower() in ("billion", "bn") else v


SECTION = re.compile(r"Results for the (Quarter|Year) ended ([A-Za-z]+ \d{1,2}, \d{4})\s*:", re.I)
ACTUAL = re.compile(r"IT Services Segment (?:Reported )?Revenue (?:was at|was|of|stood at)\s*\$\s?([0-9][0-9,]*(?:\.[0-9]+)?)\s*(million|billion|Mn|Bn)?", re.I)
OUTLOOK = re.compile(r"Outlook for the (?:Q|q)uarter ending ([A-Za-z]+ \d{1,2}, \d{4})(.{0,400})", re.S)
RANGE = re.compile(r"range of \$\s?([0-9][0-9,]*(?:\.[0-9]+)?)\s*(million|billion|Mn|Bn)?\s*(?:to|-|–)\s*\$\s?([0-9][0-9,]*(?:\.[0-9]+)?)\s*(million|billion|Mn|Bn)?", re.I)


def iso(label):
    return dt.datetime.strptime(label.replace("  ", " "), "%B %d, %Y").date().isoformat()


def quarter_actuals(t):
    """{quarter end ISO: [values]} for the IT Services revenue stated inside a section explicitly labelled 'Results for the Quarter ended ...'
    (year sections ignored). The period comes from the label, never from the number's size."""
    cuts = [(m.start(), m.group(1).lower(), iso(m.group(2))) for m in SECTION.finditer(t)]
    out = {}
    for k, (pos, kind, pe) in enumerate(cuts):
        end = cuts[k + 1][0] if k + 1 < len(cuts) else len(t)
        if kind != "quarter":
            continue
        m = ACTUAL.search(t, pos, end)
        if m:
            out.setdefault(pe, set()).add(val(m.group(1), m.group(2)))
    return out


def outlook(t):
    """(target quarter end ISO, (low, high)) from 'Outlook for the Quarter ending <date> ... range of $X to $Y'; (None, None) if absent."""
    m = OUTLOOK.search(t)
    if not m:
        return None, None
    r = RANGE.search(m.group(2))
    if not r:
        return iso(m.group(1)), None
    return iso(m.group(1)), (val(r.group(1), r.group(2) or r.group(4)), val(r.group(3), r.group(4) or r.group(2)))


def main():
    sample = json.loads((R / "wit_nse_sample.json").read_text())
    docs = []
    for o in sample:
        if o.get("status") != "OK":
            docs.append({**o, "extract": "NOT_FETCHED"})
            continue
        t = txt_of(o["sha256"])
        tgt, rng = outlook(t)
        withheld = bool(re.search(r"(not (?:be )?(?:able to )?provid\w* (?:a |any )?(?:revenue )?guidance|refrain\w* from (?:giving|providing) guidance|no guidance)", t, re.I))
        qa = quarter_actuals(t)
        docs.append({"results_day": o["results_day"], "an_dt": o["an_dt"], "sha256": o["sha256"], "outlook_target": tgt, "guidance_low_high_usd_m": rng,
                     "guidance_status": "STATED" if rng else ("WITHHELD_STATED" if withheld else "NOT_STATED"),
                     "quarter_actuals": {k: sorted(v) for k, v in qa.items()},
                     "scope_excludes_acquisitions": "does not include revenue from our recently announced acquisition" in t})
    (R / "wit_extract.json").write_text(json.dumps(docs, indent=1))
    # pairing by explicit period: guidance target quarter == the quarter label of a LATER release's actual (first such release = first actual)
    pairs = []
    for k, g in enumerate(docs[:-1]):
        a = docs[k + 1]
        tgt = g.get("outlook_target")
        nxt = sorted(a.get("quarter_actuals", {}))
        target = tgt or (nxt[-1] if nxt else None)
        vals = a.get("quarter_actuals", {}).get(target) if target else None
        act = vals[0] if vals and len(vals) == 1 else None
        if g["guidance_status"] != "STATED":
            status = g["guidance_status"]
        elif act is None:
            status = "ACTUAL_NOT_FOUND_FOR_TARGET_PERIOD" if not vals else "ACTUAL_AMBIGUOUS"
        elif g["scope_excludes_acquisitions"]:
            status = "NOT_COMPARABLE_SCOPE"
        else:
            status = "COMPARABLE"
        lo_hi = g.get("guidance_low_high_usd_m")
        dev = 100 * (act / ((lo_hi[0] + lo_hi[1]) / 2) - 1) if status == "COMPARABLE" else None
        pairs.append({"guidance_release": g["results_day"], "guidance_an_dt": g["an_dt"], "target_quarter_end": target, "actual_release": a["results_day"],
                      "actual_an_dt": a["an_dt"], "guidance_low_high_usd_m": lo_hi, "first_actual_usd_m": act, "status": status,
                      "period_rule": "explicit labels: 'Outlook for the Quarter ending' == 'Results for the Quarter ended'",
                      "midpoint_deviation_pct": round(dev, 2) if dev is not None else None})
    (R / "wit_pairs.json").write_text(json.dumps(pairs, indent=1))
    n_ok = sum(p["status"] == "COMPARABLE" for p in pairs)
    print(json.dumps({"scheduled_pairs": len(pairs), "comparable": n_ok, "share": round(n_ok / len(pairs), 3),
                      "by_status": {k: sum(p["status"] == k for p in pairs) for k in sorted({p["status"] for p in pairs})}}, indent=1))
    for p_ in pairs:
        print(p_["guidance_release"], "->", p_["actual_release"], p_["target_quarter_end"], p_["status"], p_["guidance_low_high_usd_m"], p_["first_actual_usd_m"], p_["midpoint_deviation_pct"])


if __name__ == "__main__":
    main()
