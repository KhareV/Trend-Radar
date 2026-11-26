#!/usr/bin/env python3
"""The single refresh lifecycle (docs/forecasting/final-plan/DATA_REFRESH_AND_ANNOUNCEMENTS_PLAN.md). Called by `./trendradar refresh` AFTER the scan succeeded, so "latest data" and "everything the forecast needs" are one
owner-triggered action: prices (done) -> research history (only if behind) -> NSE delivery files (new days) -> NSE announcements (incremental) -> as-filed results (incremental, triggered by the announcements) -> prospective journal (only on fresh prices) -> status file. The failure
policy is backend/app/forecast/refresh_plan.py (tested): announcements/MTO never block the rest, stale history blocks the journal, a failed scan stops everything. No scheduler, no login item, no AI provider.
Network conduct (each sub-step): honest User-Agent, paced requests, stop on 401/403/429; the owner's residual terms-of-use risk is recorded in docs/RISK_REGISTER.md (R-FC-11, R-FC-13)."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import json
import os
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome                                   # noqa: E402
from app.forecast import refresh_plan as RP      # noqa: E402
from app.forecast import sessions as SE          # noqa: E402
from app.forecast import tradingcal as TC        # noqa: E402


def expected_session(now=None):
    """shared with the service (session-aware freshness, amendment AMD-05); exchange holidays are respected when the stored calendar exists (a holiday Friday makes Thursday the expected session)."""
    return SE.expected_session(now, TC.load_default())

RESEARCH = trhome.research()          # fail-closed single root (trhome.py)
HIST = RESEARCH / "history-max"
MTO = RESEARCH / "nse-mto"
STATUS = RESEARCH / "sync-status.json"
PY = ROOT / "backend" / ".venv312" / "bin" / "python"
IST = ZoneInfo("Asia/Kolkata")


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def last_bar(store: Path = HIST) -> dt.date | None:
    fn = store / "^NSEI.csv.gz"
    try:
        with gzip.open(fn, "rt") as fh:
            last = None
            for row in csv.reader(fh):
                last = row
        return dt.date.fromisoformat(last[0][:10]) if last else None
    except (OSError, ValueError, IndexError):
        return None


def _json_tail(text: str) -> dict:
    """the last top-level JSON object printed by a script (history_backfill / shadow_run print indented JSON at the end)."""
    start = text.rfind("\n{")
    start = 0 if start < 0 and text.startswith("{") else start + 1
    try:
        return json.loads(text[start:])
    except ValueError:
        return {}


SCAN_EXPORT = trhome.root() / "private-data/fresh-scan/export"


def scan_latest_session(export: Path = SCAN_EXPORT) -> tuple[dt.date | None, float | None, dict]:
    """(latest candle date over the published scan, share of stocks that reach it, scan status). Read from the scan's own export, never from a caller-supplied timestamp."""
    try:
        status = json.loads((export / "status.json").read_text())
    except (OSError, ValueError):
        return None, None, {}
    last: list[dt.date] = []
    for f in sorted((export / "stocks").glob("*.json")):
        if f.name == "index.json":                                        # the exporter's list of tickers, not a stock payload
            continue
        try:
            payload = json.loads(f.read_text())
            c = payload.get("chart", {}).get("candles") if isinstance(payload, dict) else None
            d = dt.date.fromisoformat(str((c[-1] if isinstance(c, list) else c)["time"])[:10]) if c else None
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            d = None
        if d:
            last.append(d)
    if not last:
        return None, None, status
    top = max(last)
    return top, sum(1 for d in last if d == top) / len(last), status


def step_prices() -> RP.StepResult:
    """prices are fresh only if the completed scan's own export reaches the expected session for (almost) every stock."""
    top, share, status = scan_latest_session()
    if top is None or status.get("status") != "completed":
        return RP.StepResult("FAILED", error="the scan export is missing, unreadable or did not complete")
    exp = expected_session()
    if top < exp:
        return RP.StepResult("STALE", last_event_time=top.isoformat(), coverage_through=top.isoformat(), coverage=share, error=f"scan reaches {top.isoformat()}, expected session {exp.isoformat()}")
    if share is not None and share < 0.9:
        return RP.StepResult("STALE", last_event_time=top.isoformat(), coverage_through=top.isoformat(), coverage=share, error=f"only {share:.0%} of stocks reach {top.isoformat()}")
    return RP.StepResult("OK", last_event_time=top.isoformat(), coverage_through=top.isoformat(), coverage=share, version=f"scan finished {status.get('finished_at', '?')}")


def step_history(force: bool) -> RP.StepResult:
    exp, have = expected_session(), last_bar()
    if not force and have is not None and have >= exp:
        return RP.StepResult("OK", last_event_time=have.isoformat(), coverage_through=have.isoformat(), version="current")
    print(f"history: last bar {have}, expected {exp}: re-fetching the research history (about 40-60 minutes, paced) ...", flush=True)
    r = subprocess.run([str(PY), str(ROOT / "tools/personal/history_backfill.py"), "--mode", "backfill", "--refresh"], capture_output=True, text=True)
    tail = _json_tail(r.stdout)
    have2 = last_bar()
    if r.returncode != 0 or tail.get("stopped") or tail.get("failed"):
        return RP.StepResult("STALE", last_event_time=have2.isoformat() if have2 else None, error=f"partial or stopped: stopped={tail.get('stopped')} failed={len(tail.get('failed') or [])} rc={r.returncode}")
    note = "refreshed" if have2 and have2 >= exp else "refreshed; no newer bar published (holiday or not yet available)"
    return RP.StepResult("OK", rows_added=tail.get("fetched"), last_event_time=have2.isoformat() if have2 else None, coverage_through=have2.isoformat() if have2 else None, version=note)


def step_mto() -> RP.StepResult:
    before = len(list(MTO.glob("*.dat.gz")))
    dates = [dt.date.fromisoformat(p.name[:10]) for p in MTO.glob("*.dat.gz")]
    start = (max(dates) - dt.timedelta(days=5)) if dates else dt.date.today() - dt.timedelta(days=30)
    r = subprocess.run([str(PY), str(ROOT / "tools/personal/nse_delivery_backfill.py"), start.isoformat(), dt.date.today().isoformat()], capture_output=True, text=True)
    after_dates = [dt.date.fromisoformat(p.name[:10]) for p in MTO.glob("*.dat.gz")]
    if r.returncode != 0 or "stopping" in r.stdout:
        return RP.StepResult("FAILED", rows_added=len(after_dates) - before, last_event_time=max(after_dates).isoformat() if after_dates else None, error=(r.stdout.strip().splitlines() or ["stopped"])[-1][:160])
    return RP.StepResult("OK", rows_added=len(after_dates) - before, last_event_time=max(after_dates).isoformat() if after_dates else None, coverage_through=max(after_dates).isoformat() if after_dates else None)


def step_announcements() -> RP.StepResult:
    import nse_announcements_sync as NS
    s = NS.run()
    return RP.StepResult("OK", rows_added=s["new"] + s["corrections"], last_event_time=s.get("last_event_date"), coverage_through=s.get("to"), coverage=s.get("coverage_90d"), version=f"classifier-{_classifier_version()}")


EARN_STALE_DAYS = 120                  # a quarter is published about 45-75 days after its period end: no filing for 120 days means the source has stopped delivering new quarters


def earnings_newest_publication(path: Path | None = None) -> dt.date | None:
    """publication date of the newest parsed as-filed result in the local store (None when the store is missing or unreadable)."""
    import gzip
    try:
        recs = json.loads(gzip.decompress((path or RESEARCH / "earnings" / "records.json.gz").read_bytes()))
    except (OSError, ValueError, EOFError):
        return None
    best = None
    for r in recs:
        try:
            d = dt.date.fromisoformat(str(r["publish"])[:10])
        except (KeyError, ValueError, TypeError):
            continue
        best = d if best is None or d > best else best
    return best


def step_earnings(today: dt.date | None = None, records: Path | None = None) -> RP.StepResult:
    """the fetch pass can succeed while the SOURCE delivers nothing new (the exchange listing returned no quarter after 31 Dec 2024): freshness is the age of the newest filing in the store, not the success of the pass."""
    import nse_results_incremental as NR
    s = NR.run()
    if s["stopped"]:
        return RP.StepResult("STALE", rows_added=s["docs_fetched"], coverage_through=s["watermark"], error=f"stopped: {s['stopped']}", version=f"parser-{s['parser']}")
    import integrated_coverage as IC                                   # the gate for CURRENT earnings output is re-measured every week (a failure closes it)
    IC.run(today)
    newest, today = earnings_newest_publication(records), today or dt.date.today()
    if newest is None or (today - newest).days > EARN_STALE_DAYS:
        return RP.StepResult("STALE", rows_added=s["docs_fetched"], last_event_time=newest.isoformat() if newest else None, coverage_through=newest.isoformat() if newest else None,
                             error=f"newest filing in the store was published {newest}; the exchange returns no newer quarter, so the earnings candidate abstains", version=f"parser-{s['parser']}")
    return RP.StepResult("OK", rows_added=s["docs_fetched"], last_event_time=s["watermark"], coverage_through=s["watermark"], version=f"parser-{s['parser']}")


def _classifier_version() -> str:
    from app.forecast import announce as AN
    return getattr(AN, "CLASSIFIER_VERSION", "unversioned")


def snapshot_note(out: dict) -> str:
    """what the operating status says about the input snapshot of the origin just issued: a retention failure NEVER blocks or stales the forecast (it was issued and stands), but it is stated here and on every record."""
    sn = out.get("input_snapshot") or {}
    if sn.get("status") == "RETAINED":
        return f"input snapshot retained {sn.get('manifest_sha256')}"
    if sn.get("status") == "FAILED":
        kind = str(sn.get("error", "")).removeprefix("FAILED:").strip().split(":")[0][:24] or "error"          # the status field keeps 64 characters; the full text is in every record
        return f"INPUT SNAPSHOT NOT RETAINED ({kind})"
    return "input snapshot not attempted"


def journal_note(out: dict) -> str:
    """the snapshot note, preceded by an explicit flag when the return range (DIST_RISK_v1) was not issued this week, for example an abstention because its
    saved fit could not be verified against the 63-session cadence: the other journals stand and the step stays OK, but the gap is never silent."""
    note = snapshot_note(out)
    d = out.get("distribution") or {}
    why = d.get("abstained") or ("ERROR" if d.get("error") else None)
    return f"RANGE NOT ISSUED ({str(why)[:26]}); {note}" if why else note


def step_journal() -> RP.StepResult:
    run = sorted(RESEARCH.glob("long-2*"))[-1]
    r = subprocess.run([str(PY), str(ROOT / "tools/personal/shadow_run.py"), "emit", "--run", str(run)], capture_output=True, text=True)
    if r.returncode != 0:
        return RP.StepResult("FAILED", error=(r.stderr.strip().splitlines() or ["emit failed"])[-1][:160])
    out = _json_tail(r.stdout)
    if out.get("deadline_passed"):                                      # the issuance deadline passed during the run: nothing after it was written, and the step says so (never OK)
        return RP.StepResult("STALE", rows_added=out.get("records_written"), last_event_time=out.get("origin"), error="issuance deadline passed: records written after it are refused")
    sc = subprocess.run([str(PY), str(ROOT / "tools/personal/shadow_run.py"), "score"], capture_output=True, text=True)
    if sc.returncode != 0:
        return RP.StepResult("FAILED", rows_added=out.get("records_written"), error=f"score failed (exit code {sc.returncode}); the terminal output has the detail")      # never the stderr text: it reaches the website and could carry scored numbers
    ctx = subprocess.run([str(PY), str(ROOT / "tools/personal/stock_context.py")], capture_output=True, text=True)      # the stock pages' measured inputs; context only, never blocks the journal
    note = journal_note(out) if ctx.returncode == 0 else f"STOCK CONTEXT NOT REBUILT; {journal_note(out)}"
    return RP.StepResult("OK", rows_added=out.get("records_written"), last_event_time=out.get("origin"), coverage_through=out.get("origin"), version=note)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prices-at", default=None, help="DEPRECATED and ignored: freshness is read from the scan's own export, never from a caller-supplied timestamp")
    ap.add_argument("--prices-failed", action="store_true")
    ap.add_argument("--no-prices-step", action="store_true", help="standalone partial run: do not touch or depend on the recorded prices state")
    ap.add_argument("--force-history", action="store_true")
    ap.add_argument("--skip", nargs="*", default=[], choices=("history", "mto", "announcements", "earnings", "journal"))
    ap.add_argument("--status", type=Path, default=STATUS)
    a = ap.parse_args()
    runners = {
        "prices": (lambda: RP.StepResult("FAILED", error="the scan did not complete")) if a.prices_failed else step_prices,
        "history": lambda: step_history(a.force_history),
        "mto": step_mto,
        "announcements": step_announcements,
        "earnings": step_earnings,
        "journal": step_journal,
    }
    for s in a.skip:
        runners.pop(s, None)
    if a.no_prices_step:
        runners.pop("prices", None)
    out = RP.run_plan(a.status, runners, now_utc, expected_session=expected_session().isoformat(), invocation=f"{now_utc()}-pid{os.getpid()}")
    print("\nrefresh summary")
    for k, v in out["steps"].items():
        print(f"  {k:14s} {v}")
    inv = out.get("invocation") or {}
    print(f"  invocation {inv.get('id')} for session {inv.get('expected_session')}: ran {inv.get('ran')}; left as recorded {inv.get('left_as_recorded')}; degraded {inv.get('degraded_optional') or 'none'}; issue prevented by {inv.get('issue_prevented_by') or 'nothing'}")
    print(f"  default ranking fresh: {out['default_ranking_fresh']}   research ranking fresh: {out['research_ranking_fresh']}   stale optional inputs: {out['stale_optional_inputs'] or 'none'}")
    return 0 if out["default_ranking_fresh"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
