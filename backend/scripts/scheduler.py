"""Run the catalogue refresh every day (APScheduler).

A separate, long-running process: the API stays free of the scraping and
embedding work, and runs with several workers can never start the refresh
twice. The schedule is in .env (REFRESH_HOUR, REFRESH_MINUTE,
REFRESH_TIMEZONE, REFRESH_MODELS; see app/config.py).

Missed runs: if the machine was asleep at the scheduled time, the run starts
when it wakes up, as long as that is within MISFIRE_GRACE; several missed
days give a single run (coalesce). At start-up, a refresh runs at once when
the last successful one is older than CATCH_UP_AFTER, so a laptop that was
switched off does not wait until the next day.

Usage (from the backend folder):
    python -m scripts.scheduler
    python -m scripts.scheduler --run-now      # one refresh at start-up, then the schedule
    python -m scripts.scheduler --no-catch-up
"""
from __future__ import annotations

import argparse
import logging
from datetime import datetime, timedelta, timezone

from app.config import settings
from scripts.refresh_offers import AlreadyRunning, refresh, setup_logging

log = logging.getLogger("scheduler")

MISFIRE_GRACE = timedelta(hours=6)
CATCH_UP_AFTER = timedelta(hours=20)

LAST_SUCCESS = """
SELECT max(finished_at) FROM scrape_runs WHERE status IN ('ok', 'partial')
"""


def needs_catch_up(last_success: datetime | None, now: datetime,
                   after: timedelta = CATCH_UP_AFTER) -> bool:
    """True when no refresh succeeded within `after` before `now`."""
    return last_success is None or now - last_success > after


def last_success() -> datetime | None:
    import psycopg
    with psycopg.connect(settings.database_url) as conn:
        return conn.execute(LAST_SUCCESS).fetchone()[0]


def scheduled_refresh(trigger: str = "schedule") -> None:
    """One refresh; never raises, so a failed day does not stop the scheduler."""
    try:
        run_id, result = refresh(trigger=trigger, models=settings.refresh_models)
        log.info("run %d: %s", run_id, result.status)
    except AlreadyRunning:
        log.warning("skipped: a refresh is already running")
    except Exception:
        log.exception("refresh failed before it could start (database unreachable?)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-now", action="store_true", help="refresh once at start-up")
    parser.add_argument("--no-catch-up", action="store_true",
                        help="do not refresh at start-up even if the last run is old")
    args = parser.parse_args()
    setup_logging()

    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger

    scheduler = BlockingScheduler(timezone=settings.refresh_timezone)
    trigger = CronTrigger(hour=settings.refresh_hour, minute=settings.refresh_minute,
                          timezone=settings.refresh_timezone)
    scheduler.add_job(scheduled_refresh, trigger, id="refresh", max_instances=1, coalesce=True,
                      misfire_grace_time=int(MISFIRE_GRACE.total_seconds()))

    start_now = args.run_now
    if not start_now and not args.no_catch_up:
        try:
            last = last_success()
        except Exception:
            log.exception("cannot read the last run; no catch-up")
        else:
            start_now = needs_catch_up(last, datetime.now(timezone.utc))
            log.info("last successful refresh: %s", last or "never")
    if start_now:
        scheduler.add_job(scheduled_refresh, id="start-up", kwargs={"trigger": "schedule"},
                          max_instances=1)

    log.info("daily refresh at %02d:%02d (%s), models %s%s", settings.refresh_hour,
             settings.refresh_minute, settings.refresh_timezone, settings.refresh_models,
             "; one refresh now" if start_now else "")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("scheduler stopped")


if __name__ == "__main__":
    main()
