"""
APScheduler-based daily scan scheduler.

The scan runs once per day after market close:
  - Nifty 500: ~15:30 IST = 10:00 UTC
  - S&P 500:   ~16:00 ET  = 21:00 UTC
Adjust SCHEDULER_HOUR_UTC / SCHEDULER_MINUTE_UTC in config.py.
"""

from __future__ import annotations

import logging
from typing import Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

log = logging.getLogger(__name__)
_scheduler: BackgroundScheduler | None = None
_fixture_executor: Callable[[], None] | None = None


def start_scheduler(fixture_executor: Callable[[], None] | None = None) -> None:
    """Start only with an explicitly injected disposable-fixture executor.

    Environment flags and credentials cannot activate a scan.  The caller must
    validate fixture capability and use the job coordinator before injection.
    """
    global _scheduler, _fixture_executor
    if _scheduler is not None and _scheduler.running:
        return
    if fixture_executor is None:
        log.info("Scheduler inactive: no fixture executor supplied.")
        return
    if not callable(fixture_executor):
        raise ValueError("fixture executor must be callable")

    from app.config import (
        DISABLE_SCHEDULER,
        SCHEDULER_HOUR_UTC,
        SCHEDULER_MINUTE_UTC,
        SCHEDULER_TIMEZONE,
    )

    if DISABLE_SCHEDULER:
        log.info("Scheduler disabled via DISABLE_SCHEDULER env var.")
        return

    try:
        _fixture_executor = fixture_executor
        _scheduler = BackgroundScheduler(timezone=SCHEDULER_TIMEZONE)
        _scheduler.add_job(
            _run_scan_job,
            trigger=CronTrigger(
                hour=SCHEDULER_HOUR_UTC,
                minute=SCHEDULER_MINUTE_UTC,
                timezone=SCHEDULER_TIMEZONE,
            ),
            id="daily_scan",
            replace_existing=True,
            misfire_grace_time=3600,  # run even if server was down for up to 1 hour
        )
        _scheduler.start()
        log.info(
            "Scheduler started — daily scan at %02d:%02d UTC",
            SCHEDULER_HOUR_UTC,
            SCHEDULER_MINUTE_UTC,
        )
    except Exception as exc:
        # Never let a scheduler failure prevent the API from booting.
        log.warning("Scheduler unavailable: invalid configuration or startup failure.")
        _scheduler = None
        _fixture_executor = None


def stop_scheduler() -> None:
    global _scheduler, _fixture_executor
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        log.info("Scheduler stopped.")
    _scheduler = None
    _fixture_executor = None


def _run_scan_job() -> None:
    """Only run the prevalidated, injected fixture coordinator callback."""
    executor = _fixture_executor
    if executor is None:
        return
    try:
        executor()
    except Exception:
        log.warning("Fixture scheduler job failed.")


def scheduler_status() -> str:
    return "RUNNING" if _scheduler is not None and _scheduler.running else "DISABLED"
