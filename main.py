"""
main.py — CLI entrypoint for the LinkedIn Job Scraper.

Usage:
    python main.py                  Full pipeline: scrape → score → email
    python main.py --scrape-only    Fetch and store jobs only
    python main.py --score-only     Score unscored jobs via Claude API
    python main.py --rescore        Force re-score all jobs
    python main.py --email-only     Send digest with whatever is ready
    python main.py --dry-run        Full pipeline, print email to console (no send)
    python main.py --test-email     Send a test email with dummy data
    python main.py --run-now        Alias for full pipeline
    python main.py --daemon         Start APScheduler for daily runs
"""

import argparse
import os
import sys

import yaml
from dotenv import load_dotenv

from src.database import init_db
from src.dedup import purge_old_jobs, save_jobs
from src.emailer import send_digest
from src.logger import get_logger
from src.scorer import score_jobs, generate_cv_insights
from src.scraper import scrape_jobs

load_dotenv()
log = get_logger("main")

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config", "settings.yaml")


def load_config() -> dict:
    with open(CONFIG_PATH, "r") as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------------------
# Phase 1: Scrape
# ---------------------------------------------------------------------------

def run_scrape(cfg: dict) -> dict:
    """Fetch jobs from SerpAPI and persist new ones. Returns counts."""
    api_key = os.getenv("SERPAPI_KEY", "").strip()
    if not api_key:
        log.error("SERPAPI_KEY not set in .env — cannot scrape. Aborting.")
        sys.exit(1)

    scraper_cfg = cfg["scraper"]
    queries = scraper_cfg["search_queries"]
    date_filter = scraper_cfg.get("date_filter", "past_24h")
    max_jobs = scraper_cfg.get("max_jobs_per_run", 150)
    location = cfg["candidate"].get("location_filter", "Singapore")

    log.info(f"Starting scrape: {len(queries)} queries, date_filter={date_filter}, location={location}")
    jobs = scrape_jobs(api_key=api_key, queries=queries, date_filter=date_filter, max_jobs=max_jobs, location=location)
    inserted, skipped = save_jobs(jobs)
    purge_old_jobs(days=60)

    return {"found": len(jobs), "inserted": inserted, "skipped": skipped}


# ---------------------------------------------------------------------------
# Phase 2: Score
# ---------------------------------------------------------------------------

def run_score(cfg: dict, rescore: bool = False) -> dict:
    """Score unscored jobs via Claude Sonnet. Returns summary counts."""
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        log.error("ANTHROPIC_API_KEY not set in .env — cannot score. Aborting.")
        sys.exit(1)

    log.info(f"Starting scoring (rescore={rescore})")
    return score_jobs(rescore=rescore)


# ---------------------------------------------------------------------------
# Phase 3: Email
# ---------------------------------------------------------------------------

def run_email(cfg: dict, dry_run: bool = False, test_mode: bool = False, insights: str = "") -> dict:
    """Build and send the email digest. Returns send result."""
    return send_digest(cfg, dry_run=dry_run, test_mode=test_mode, insights=insights)


# ---------------------------------------------------------------------------
# Printers
# ---------------------------------------------------------------------------

def print_scrape_summary(result: dict) -> None:
    print(f"\n{'='*50}")
    print(f"  Scrape complete")
    print(f"  Found    : {result['found']} jobs from API")
    print(f"  Inserted : {result['inserted']} new into DB")
    print(f"  Skipped  : {result['skipped']} duplicates")
    print(f"{'='*50}\n")


def print_score_summary(result: dict, min_score: int) -> None:
    top = result.get("top")
    top_str = (
        f"{top['title']!r} at {top['company']!r} (score: {top['score']:.0f})"
        if top else "n/a"
    )
    print(f"\n{'='*50}")
    print(f"  Scoring complete")
    print(f"  Scored          : {result['scored']} jobs")
    print(f"  Qualified (>={min_score}) : {result['qualified']}")
    print(f"  Below threshold : {result['below_threshold']}")
    print(f"  Errors          : {result['errors']}")
    print(f"  Top match       : {top_str}")
    print(f"{'='*50}\n")


def print_email_summary(result: dict) -> None:
    status = "Sent" if result["sent"] else "Skipped (no qualified jobs or dry-run)"
    print(f"\n{'='*50}")
    print(f"  Email digest")
    print(f"  Status    : {status}")
    print(f"  Jobs sent : {result['job_count']}")
    print(f"{'='*50}\n")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="LinkedIn Job Scraper — daily job digest for Michal Polak"
    )
    parser.add_argument("--scrape-only", action="store_true", help="Fetch and store jobs only")
    parser.add_argument("--score-only", action="store_true", help="Score unscored jobs via Claude API")
    parser.add_argument("--rescore", action="store_true", help="Force re-score all jobs")
    parser.add_argument("--email-only", action="store_true", help="Send digest with whatever is ready")
    parser.add_argument("--dry-run", action="store_true", help="Full pipeline, print email to console")
    parser.add_argument("--test-email", action="store_true", help="Send a test email with dummy data")
    parser.add_argument("--run-now", action="store_true", help="Alias for full pipeline")
    parser.add_argument("--daemon", action="store_true", help="Start APScheduler for daily runs")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cfg = load_config()
    min_score = cfg["candidate"].get("min_match_score", 60)

    init_db()

    if args.scrape_only:
        result = run_scrape(cfg)
        print_scrape_summary(result)

    elif args.score_only:
        result = run_score(cfg, rescore=False)
        print_score_summary(result, min_score)

    elif args.rescore:
        result = run_score(cfg, rescore=True)
        print_score_summary(result, min_score)

    elif args.email_only:
        # Generate insights from current qualified jobs then send
        from src.emailer import get_qualified_jobs
        qualified = get_qualified_jobs(min_score=min_score)
        insights = generate_cv_insights(qualified)
        result = run_email(cfg, insights=insights)
        print_email_summary(result)

    elif args.test_email:
        result = run_email(cfg, test_mode=True, insights=(
            "• Add specific Teamcenter version experience (e.g., Teamcenter 12/14) to differentiate\n"
            "• Highlight any cloud PLM experience (AWS/Azure) — increasingly required at Director level\n"
            "• Mention semiconductor-specific tools (e.g., Arena PLM) if applicable\n"
            "• Quantify transformation outcomes: 'reduced ECO cycle time by X%'"
        ))
        print_email_summary(result)

    elif args.daemon:
        from src.scheduler import start_scheduler
        start_scheduler(cfg)

    else:
        # Full pipeline: --run-now or no flag
        log.info("Running full pipeline: scrape → score → CV insights → email")

        scrape_result = run_scrape(cfg)
        print_scrape_summary(scrape_result)

        score_result = run_score(cfg, rescore=False)
        print_score_summary(score_result, min_score)

        # Generate CV insights from this week's qualified jobs (single Claude call)
        from src.emailer import get_qualified_jobs
        qualified = get_qualified_jobs(min_score=min_score)
        log.info("Generating CV insights…")
        insights = generate_cv_insights(qualified)

        dry_run = args.dry_run
        email_result = run_email(cfg, dry_run=dry_run, insights=insights)
        print_email_summary(email_result)


if __name__ == "__main__":
    main()
