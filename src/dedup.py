"""
Deduplication and housekeeping utilities:
- save_jobs(): inserts new jobs, skips duplicates, returns (inserted, skipped) counts
- purge_old_jobs(): deletes jobs scraped more than `days` ago
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from src.database import Job, get_session
from src.logger import get_logger

log = get_logger(__name__)


def _dedup_key(job: dict[str, Any]) -> tuple[str, str, str]:
    """Canonical key for identifying duplicate postings."""
    return (
        (job.get("title") or "").strip().lower(),
        (job.get("company") or "").strip().lower(),
        (job.get("location") or "").strip().lower(),
    )


def save_jobs(jobs: list[dict[str, Any]]) -> tuple[int, int]:
    """
    Persist a list of normalised job dicts to the database.
    Skips any job whose (title, company, location) already exists.

    Returns:
        (inserted, skipped) counts
    """
    if not jobs:
        return 0, 0

    session: Session = get_session()
    inserted = 0
    skipped = 0

    try:
        for job_data in jobs:
            title, company, location = _dedup_key(job_data)

            # Check whether this posting already exists
            exists = (
                session.query(Job)
                .filter(
                    Job.title.ilike(title),
                    Job.company.ilike(company),
                    Job.location.ilike(location),
                )
                .first()
            )

            if exists:
                log.debug(f"Duplicate skipped: {job_data.get('title')!r} @ {job_data.get('company')!r}")
                skipped += 1
                continue

            # Strip internal-only fields before inserting
            clean = {k: v for k, v in job_data.items() if not k.startswith("_")}

            session.add(Job(**clean))
            inserted += 1

        session.commit()
        log.info(f"DB save complete: {inserted} inserted, {skipped} duplicates skipped.")

    except Exception as exc:
        session.rollback()
        log.error(f"Error saving jobs to DB: {exc}", exc_info=True)
        raise

    finally:
        session.close()

    return inserted, skipped


def purge_old_jobs(days: int = 60) -> int:
    """
    Delete jobs scraped more than `days` ago.
    Returns the number of rows deleted.
    """
    cutoff = datetime.utcnow() - timedelta(days=days)
    session: Session = get_session()

    try:
        deleted = (
            session.query(Job)
            .filter(Job.scraped_at < cutoff)
            .delete(synchronize_session=False)
        )
        session.commit()
        if deleted:
            log.info(f"Purged {deleted} jobs older than {days} days.")
        return deleted

    except Exception as exc:
        session.rollback()
        log.error(f"Error purging old jobs: {exc}", exc_info=True)
        raise

    finally:
        session.close()
