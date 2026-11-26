#!/usr/bin/env python3
"""Domestic (India) policy-event pilot, part 1 (22 Nov 2026): the two PIB source checks, a coverage inventory, a mechanics-only descriptive reaction and the power diagnosis. Reads only the stored PIB documents
(private-data/research/news/pib/*.html, fetched once each with the honest User-Agent on 22 Nov 2026); makes NO request. Output: news/pib-policy-events.json and domestic-pilot.json. NO INFERENCE: two events cannot support any test."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
from app.data.universe import load_universe              # noqa: E402
from app.forecast import pibpolicy as PP                 # noqa: E402
from long_run import BASE                                # noqa: E402
from shadow_run import load_store                        # noqa: E402

SOURCES = {"2120509": "https://www.pib.gov.in/Pressreleaseshare.aspx?PRID=2120509&lang=2&reg=48", "154573": "https://www.pib.gov.in/PressNoteDetails.aspx?ModuleId=3&NoteId=154573&lang=2&reg=3"}
H = 20


def main() -> None:
    d = BASE / "news" / "pib"
    events = []
    for pid, url in SOURCES.items():
        raw = (d / f"{pid}.html").read_bytes()
        e = {"source": "Press Information Bureau, Government of India", "document_id": pid, "url": url, "document_sha256": PP.sha256(raw), "retrieved_utc": dt.datetime.fromtimestamp((d / f"{pid}.html").stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds"), **PP.parse(raw)}
        e["availability_evidence"] = "the PIB publication stamp of this document (earliest demonstrated availability FROM THIS DOCUMENT); the central bank announced the decision earlier the same day, which this archive does not timestamp"
        events.append(e)
    (BASE / "news" / "pib-policy-events.json").write_text(json.dumps({"schema": "TR_PIB_POLICY_EVENTS_V1", "events": events}, indent=1))
    p = load_store(BASE / "history-max")
    sec = {u.ticker: (u.sector or "Unknown") for u in load_universe()}
    fin = np.array([sec.get(t, "Unknown") == "Financial Services" for t in p.tickers])
    ylog = np.full(p.close.shape, np.nan)
    D = len(p.dates)
    with np.errstate(all="ignore"):
        ylog[:, : D - H] = np.log(p.close[:, H:] / p.open[:, 1: D - H + 1])
    rows = []
    for e in events:
        k = PP.first_reacting_session(e["published_ist"], p.dates) if e["published_ist"] else None
        r = {"document_id": e["document_id"], "published_ist": e["published_ist"], "change_bp": e["change_bp"], "repo_after": e["repo_rate_after_percent"], "meeting": e["meeting_number"], "stance": e["stance"]}
        if k is not None and k + H < D:
            # the reacting session is the entry session; the forecast origin is the session before it (a pre-open forecast made after the publication)
            o = k - 1
            y = ylog[:, o]                                           # open(o+1) -> close(o+H): open of the reacting session to the 20th session after the origin
            ok = np.isfinite(y)
            rel = y - np.nanmean(y[ok])
            one_day = np.log(p.close[:, k] / p.open[:, k])
            r.update({"reacting_session": p.dates[k], "origin_session": p.dates[o], "financial_services_stocks": int((fin & ok).sum()), "other_stocks": int((~fin & ok).sum()),
                      "H20_mean_log_return_vs_universe_mean_financial_services": float(np.nanmean(rel[fin & ok])), "H20_mean_log_return_vs_universe_mean_other": float(np.nanmean(rel[~fin & ok])),
                      "reacting_day_mean_log_return_open_to_close_financial_services": float(np.nanmean(one_day[fin])), "reacting_day_mean_log_return_open_to_close_other": float(np.nanmean(one_day[~fin]))})
        rows.append(r)
    out = {"schema": "TR_DOMESTIC_PILOT_V1", "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "grade": "SOURCE_CHECK_AND_MECHANICS_ONLY",
           "events": events, "mechanics_descriptive_no_inference": rows,
           "inventory": {"allowed_releases_verified": len(events), "meetings_defined_by_an_allowed_source": 0, "unchanged_decisions_inventoried": 0, "missing_releases": "not enumerable: the central bank's own site refuses automated access (HTTP 418, 22 Nov 2026) and no other publisher's list was enumerated; the two named PIB documents are the only sources",
                         "exposure_coverage": {"securities_with_a_sector_tag": int(sum(1 for t in p.tickers if sec.get(t, 'Unknown') != 'Unknown')), "of": len(p.tickers), "financial_services": int(fin.sum()), "dating": "STATIC current sector tags: not dated, so a historical exposure would use today's classification (look-ahead); no filed rate-sensitive balance-sheet measure with a timestamp has been extracted"},
                         "stance": "not stated in either PIB document: missing, not guessed"},
           "power": {"events_available": len(events), "note": "a hit-rate test over n announced-change events needs a hit rate near 0.5 + 2.8 * 0.5 / sqrt(n) for 80% power at 2.5% one-sided (n = 2: impossible; about 0.86 at n = 15; the 32-event Fed pilot was NOT_SUPPORTED); the Indian cycle since 2025 has only a handful of rate changes, so the pilot is UNDERPOWERED for any plausible effect", "verdict": "NOT_TESTABLE_WITH_THE_AVAILABLE_SOURCES"}}
    (BASE / "domestic-pilot.json").write_text(json.dumps(out, indent=1, default=float))
    print(json.dumps({"events": [{k: e[k] for k in ("document_id", "published_ist", "meeting_number", "change_bp", "repo_rate_after_percent", "stance", "flags")} for e in events], "mechanics": rows, "exposure": out["inventory"]["exposure_coverage"]}, indent=1, default=float))


if __name__ == "__main__":
    main()
