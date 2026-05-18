"""
APScheduler daemon: runs the full pipeline daily at the configured time.
Uses a file lock to prevent overlapping runs.
Also schedules a weekly health-check email every Sunday.
"""

import os
import sys
import time
from datetime import date

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from src.database import get_session, Job
from src.logger import get_logger

log = get_logger(__name__)

LOCK_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", ".run.lock")

# Track consecutive scrape failures for alerting
_consecutive_failures = 0
FAILURE_ALERT_THRESHOLD = 3


def _acquire_lock() -> bool:
    """Return True if we got the lock, False if another run is in progress."""
    if os.path.exists(LOCK_FILE):
        log.warning("Another run is already in progress (lock file exists). Skipping.")
        return False
    open(LOCK_FILE, "w").close()
    return True


def _release_lock() -> None:
    try:
        os.remove(LOCK_FILE)
    except FileNotFoundError:
        pass


def run_full_pipeline(cfg: dict) -> None:
    """Scrape → score → email. Called by the scheduler."""
    global _consecutive_failures

    if not _acquire_lock():
        return

    try:
        from src.scraper import scrape_jobs
        from src.dedup import save_jobs, purge_old_jobs
        from src.scorer import score_jobs
        from src.emailer import send_digest

        log.info("=== Scheduled pipeline starting ===")

        # 1. Scrape
        api_key = os.getenv("SERPAPI_KEY", "").strip()
        scraper_cfg = cfg["scraper"]
        jobs_raw = scrape_jobs(
            api_key=api_key,
            queries=scraper_cfg["search_queries"],
            date_filter=scraper_cfg.get("date_filter", "past_24h"),
            max_jobs=scraper_cfg.get("max_jobs_per_run", 150),
        )
        inserted, _ = save_jobs(jobs_raw)
        purge_old_jobs(days=60)

        if inserted == 0 and len(jobs_raw) == 0:
            _consecutive_failures += 1
            log.warning(f"Scraper returned 0 jobs. Consecutive failures: {_consecutive_failures}")
            if _consecutive_failures >= FAILURE_ALERT_THRESHOLD:
                _send_failure_alert(cfg)
        else:
            _consecutive_failures = 0

        # 2. Score
        score_jobs(rescore=False)

        # 3. Email
        result = send_digest(cfg)
        log.info(f"Pipeline complete. Email sent={result['sent']}, jobs={result['job_count']}")

    except Exception as exc:
        _consecutive_failures += 1
        log.error(f"Pipeline failed: {exc}", exc_info=True)
        if _consecutive_failures >= FAILURE_ALERT_THRESHOLD:
            _send_failure_alert(cfg)

    finally:
        _release_lock()


def run_weekly_health_check(cfg: dict) -> None:
    """Send a Sunday health-check email with weekly stats."""
    try:
        from src.emailer import _send_smtp, _send_sendgrid

        s = get_session()
        total = s.query(Job).count()
        matched = s.query(Job).filter(Job.match_score >= cfg["candidate"].get("min_match_score", 60)).count()
        emailed = s.query(Job).filter(Job.emailed == True).count()  # noqa: E712
        s.close()

        subject = f"[Job Scraper] Weekly health check — {date.today().strftime('%d %b %Y')}"
        body = (
            f"Your job scraper is alive.\n\n"
            f"This week's stats:\n"
            f"  Total jobs in DB : {total}\n"
            f"  Matched (>= threshold) : {matched}\n"
            f"  Emailed : {emailed}\n\n"
            f"Scraper is running daily at {cfg['scheduler']['run_time_hour']}:00 SGT.\n"
        )

        provider = cfg["email"].get("provider", "gmail")
        if provider == "sendgrid":
            _send_sendgrid(subject, f"<pre>{body}</pre>", body)
        else:
            _send_smtp(subject, f"<pre>{body}</pre>", body, cfg)

        log.info("Weekly health-check email sent.")

    except Exception as exc:
        log.error(f"Health check email failed: {exc}", exc_info=True)


def _send_failure_alert(cfg: dict) -> None:
    """Alert email when the scraper fails multiple consecutive times."""
    try:
        from src.emailer import _send_smtp, _send_sendgrid

        subject = "[Job Scraper] ⚠ Scraper failure alert"
        body = (
            f"Your job scraper has failed {_consecutive_failures} consecutive times.\n\n"
            f"Please check the logs at ./logs/job_scraper.log for details.\n"
        )
        provider = cfg["email"].get("provider", "gmail")
        if provider == "sendgrid":
            _send_sendgrid(subject, f"<pre>{body}</pre>", body)
        else:
            _send_smtp(subject, f"<pre>{body}</pre>", body, cfg)

        log.warning("Failure alert email sent.")

    except Exception as exc:
        log.error(f"Could not send failure alert: {exc}", exc_info=True)


def start_scheduler(cfg: dict) -> None:
    """Start the APScheduler blocking scheduler."""
    hour = cfg["scheduler"].get("run_time_hour", 7)
    day = cfg["scheduler"].get("run_day_of_week", "mon")
    tz = cfg["scheduler"].get("timezone", "Asia/Singapore")

    scheduler = BlockingScheduler(timezone=tz)

    # Weekly pipeline
    scheduler.add_job(
        run_full_pipeline,
        trigger=CronTrigger(day_of_week=day, hour=hour, minute=0, timezone=tz),
        args=[cfg],
        id="weekly_pipeline",
        name="Weekly scrape → score → email",
        misfire_grace_time=3600,  # allow up to 1h late start
    )

    # Health check — every Sunday at 09:00
    scheduler.add_job(
        run_weekly_health_check,
        trigger=CronTrigger(day_of_week="sun", hour=9, minute=0, timezone=tz),
        args=[cfg],
        id="weekly_health",
        name="Weekly health check email",
    )

    log.info(f"Scheduler started. Pipeline runs every {day.capitalize()} at {hour:02d}:00 {tz}.")
    print(f"\nScheduler running. Pipeline fires every {day.capitalize()} at {hour:02d}:00 {tz}.")
    print("Press Ctrl+C to stop.\n")

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("Scheduler stopped by user.")
