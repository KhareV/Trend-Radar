"""Control flow of the single refresh lifecycle (docs/forecasting/final-plan/DATA_REFRESH_AND_ANNOUNCEMENTS_PLAN.md). Pure: the step runners are injected (tools/personal/refresh_all.py supplies the real ones, tests supply
fakes), so the FAILURE POLICY is testable without a network:
  prices (the scan, already done by `./trendradar refresh`) fails            -> nothing else runs;
  history fails or is stale                                                    -> the journal is skipped (research ranking STALE); announcements and MTO still run;
  MTO or announcements fail                                                    -> everything else continues, those inputs are reported STALE, the default model is unaffected (it uses neither);
  earnings (results filings) needs fresh announcements as its trigger list; if it fails the earnings candidate stays on its last documents and is reported STALE, nothing else changes;
  any runner raises                                                            -> recorded as FAILED, never propagated.
ISSUE PREREQUISITES (audit 2026-11-24 I12): the journal (the only step that issues forecasts) runs only when prices AND history are verified for the
expected completed exchange session of THIS invocation: either the step ran now and returned OK with coverage through that session, or (a partial run
that did not request the step) its recorded state is OK, covers that session and was written for it. An old OK flag can never satisfy a new issue;
without an expected session a recorded state cannot be verified, so the journal is skipped and the reason recorded. Every step written by an
invocation carries its id and expected session, and the summary says which steps ran, were left as recorded, degraded or prevented the issue.
The status file is rewritten after every step (atomic), so an interrupted refresh leaves an honest record."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import syncstatus as SS

ORDER = SS.STEPS                      # prices, history, mto, announcements, earnings, journal
OPTIONAL = ("mto", "announcements", "earnings")


@dataclass
class StepResult:
    status: str                       # OK | STALE | FAILED | SKIPPED
    rows_added: int | None = None
    last_event_time: str | None = None
    coverage_through: str | None = None
    coverage: float | None = None
    error: str | None = None
    version: str | None = None


def run_plan(path: Path, runners: dict[str, Callable[[], StepResult]], now: Callable[[], str], expected_session: str | None = None, invocation: str | None = None) -> dict:
    results: dict[str, StepResult] = {}
    inv = invocation or now()

    def record(step: str, started: str, res: StepResult) -> None:
        SS.write_step(path, step, now(), status=res.status, started_utc=started, finished_utc=now(), rows_added=res.rows_added, last_event_time=res.last_event_time,
                      coverage_through=res.coverage_through, coverage=res.coverage, error=res.error, version=res.version, invocation=inv, expected_session=expected_session)
        results[step] = res

    def unverified(step: str, res: StepResult) -> str | None:
        """why `step` cannot support an issue in this invocation (None: verified for the expected session)."""
        if res.status != "OK":
            return f"{step} is {res.status}"
        if step in results:                                           # ran now
            cov = res.coverage_through
        else:                                                         # left as recorded by an earlier invocation
            if expected_session is None:
                return f"{step} was not refreshed in this run and no expected session was given to verify its recorded state"
            rec = SS.read(path)["steps"][step]
            if rec.get("expected_session") != expected_session:
                return f"{step} was recorded for session {rec.get('expected_session') or 'unknown'}, not the expected session {expected_session}"
            cov = rec.get("coverage_through")
        if expected_session is not None and (cov is None or str(cov)[:10] < expected_session):
            return f"{step} covers {cov or 'nothing'}, the expected completed session is {expected_session}"
        return None

    def skipped(step: str, why: str) -> None:
        record(step, now(), StepResult("SKIPPED", error=why))

    def run(step: str) -> StepResult:
        started = now()
        runner = runners.get(step)
        if runner is None:                                            # not requested in this run: the recorded state is left exactly as it was
            return StepResult(SS.read(path)["steps"][step]["status"])
        try:
            res = runner()
        except BaseException as e:                                    # noqa: BLE001 - a runner must never break the lifecycle
            if isinstance(e, KeyboardInterrupt):
                record(step, started, StepResult("FAILED", error="interrupted"))
                raise
            res = StepResult("FAILED", error=f"{type(e).__name__}: {e}")
        record(step, started, res)
        return res

    if "prices" in runners:                                           # a standalone partial run (no scan) leaves the recorded prices state untouched and is not gated on it
        prices = run("prices")
        if prices.status != "OK":
            for s in ORDER[1:]:
                if s in runners:
                    skipped(s, "prices were not refreshed")
            return _with_invocation(summarize(SS.read(path)), runners, results, inv, expected_session, {"journal": "prices were not refreshed"} if "journal" in runners else {})
    else:
        prices = StepResult(SS.read(path)["steps"]["prices"]["status"])
    history = run("history")
    run("mto")
    ann = run("announcements")
    if "earnings" in runners:
        if ann.status == "OK":
            run("earnings")                                           # triggered by the announcements the previous step brought up to date
        else:
            skipped("earnings", "announcements are stale: the results trigger list is incomplete")
    prevented = {}
    if "journal" in runners:
        why = unverified("prices", prices) or unverified("history", history)
        if why is None:
            run("journal")
        else:
            prevented["journal"] = why
            skipped("journal", ("history is stale: no origin is emitted on stale prices; " if history.status != "OK" else "") + why)
    return _with_invocation(summarize(SS.read(path)), runners, results, inv, expected_session, prevented)


def _with_invocation(summary: dict, runners: dict, results: dict, inv: str, expected: str | None, prevented: dict) -> dict:
    """what THIS invocation did: steps run (with their result), steps left as recorded, optional inputs that degraded, and what prevented an issue."""
    summary["invocation"] = {"id": inv, "expected_session": expected, "ran": {k: v.status for k, v in results.items()}, "left_as_recorded": [s for s in ORDER if s not in runners],
                             "degraded_optional": [s for s in OPTIONAL if s in results and results[s].status != "OK"], "issue_prevented_by": prevented}
    return summary


def summarize(status: dict) -> dict:
    """what the UI and the report may claim. `default_ranking_fresh` needs only prices; `research_ranking_fresh` needs prices, history and the journal step."""
    st = {k: v["status"] for k, v in status["steps"].items()}
    stale_optional = [s for s in OPTIONAL if st[s] != "OK"]
    return {"default_ranking_fresh": st["prices"] == "OK",
            "research_ranking_fresh": all(st[s] == "OK" for s in ("prices", "history", "journal")),
            "stale_optional_inputs": stale_optional,
            "fully_refreshed": all(v == "OK" for v in st.values()),
            "steps": st}
