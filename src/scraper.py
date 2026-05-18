"""
Job scraper: fetches postings via SerpAPI (Google Jobs engine).
Supports retry with exponential backoff on transient API failures.
"""

import time
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.logger import get_logger

log = get_logger(__name__)

SERPAPI_BASE_URL = "https://serpapi.com/search"

# How long to wait between queries to avoid hammering the API
QUERY_DELAY_SECONDS = 1.5


def _make_session() -> requests.Session:
    """HTTP session with automatic retries on 5xx errors."""
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=2,         # waits 2s, 4s, 8s between attempts
        status_forcelist=[500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def _fetch_serpapi(
    session: requests.Session,
    api_key: str,
    query: str,
    date_filter: str = "past_24h",
    location: str = "Singapore",
) -> list[dict[str, Any]]:
    """
    Call SerpAPI's Google Jobs engine for one query.
    Returns a list of raw job result dicts.
    """
    params = {
        "engine": "google_jobs",
        "q": query,
        "api_key": api_key,
        "hl": "en",
        "location": location,
        "chips": f"date_posted:{date_filter}",  # e.g. past_24h, past_week
    }

    log.debug(f"Fetching SerpAPI: query={query!r} date_filter={date_filter!r} location={location!r}")

    try:
        resp = session.get(SERPAPI_BASE_URL, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except requests.exceptions.RequestException as exc:
        log.error(f"SerpAPI request failed for query {query!r}: {exc}")
        return []

    jobs_results = data.get("jobs_results", [])
    log.debug(f"  → {len(jobs_results)} results for {query!r}")
    return jobs_results


def _parse_job(raw: dict[str, Any], query: str) -> dict[str, Any]:
    """
    Normalise a single SerpAPI job_result into our internal schema.
    All fields are strings; missing values become empty strings.
    """
    # Work type and seniority live inside extensions / highlights / detected_extensions
    extensions = raw.get("detected_extensions", {})
    highlights = raw.get("job_highlights", [])

    # Flatten highlights into a single text blob for the description supplement
    highlight_text = "\n".join(
        item.get("title", "") + ": " + ", ".join(item.get("items", []))
        for item in highlights
    )

    description = raw.get("description", "")
    if highlight_text:
        description = description + "\n\n" + highlight_text

    # Try to determine work type from extensions or title
    work_type = extensions.get("work_from_home", "")
    if work_type is True:
        work_type = "remote"
    elif not work_type:
        work_type = ""

    # Source is the platform name (e.g. LinkedIn, Indeed)
    via = raw.get("via", "")
    source = via.replace("via ", "").strip() if via else "google_jobs"

    return {
        "title": raw.get("title", "").strip(),
        "company": raw.get("company_name", "").strip(),
        "location": raw.get("location", "").strip(),
        "work_type": work_type,
        "posted_date": extensions.get("posted_at", raw.get("detected_extensions", {}).get("posted_at", "")),
        "description": description.strip(),
        "seniority": "",   # Google Jobs rarely provides this; Phase 2 infers it
        "employment_type": extensions.get("schedule_type", ""),
        "apply_url": raw.get("job_id", ""),   # will be enriched below
        "source": source,
        "_search_query": query,  # for debug logging; stripped before DB insert
    }


def _extract_apply_url(raw: dict[str, Any]) -> str:
    """
    Best-effort extraction of a direct apply URL from SerpAPI result.
    Falls back to a Google Jobs share link.
    """
    # related_links sometimes contains the direct posting URL
    for link in raw.get("related_links", []):
        href = link.get("link", "")
        if href.startswith("http"):
            return href

    # apply_options is the most reliable source when present
    for option in raw.get("apply_options", []):
        href = option.get("link", "")
        if href.startswith("http"):
            return href

    # Fallback: construct a Google Jobs search URL from job_id
    job_id = raw.get("job_id", "")
    if job_id:
        return f"https://www.google.com/search?q=apply+job&ibp=htl;jobs#htivrt=jobs&htidocid={job_id}"

    return ""


def scrape_jobs(
    api_key: str,
    queries: list[str],
    date_filter: str = "past_24h",
    max_jobs: int = 150,
    location: str = "Singapore",
) -> list[dict[str, Any]]:
    """
    Run all queries against SerpAPI and return a flat list of normalised job dicts.
    Stops collecting once max_jobs is reached.
    """
    session = _make_session()
    all_jobs: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    for query in queries:
        if len(all_jobs) >= max_jobs:
            log.info(f"Reached max_jobs={max_jobs}, stopping early.")
            break

        raw_results = _fetch_serpapi(session, api_key, query, date_filter, location)
        time.sleep(QUERY_DELAY_SECONDS)

        for raw in raw_results:
            if len(all_jobs) >= max_jobs:
                break

            job = _parse_job(raw, query)
            job["apply_url"] = _extract_apply_url(raw)

            # Light de-dupe within this run (full DB dedup happens in dedup.py)
            dedup_key = f"{job['title']}|{job['company']}|{job['location']}"
            if dedup_key in seen_titles:
                continue
            seen_titles.add(dedup_key)

            all_jobs.append(job)

    log.info(f"Scraper collected {len(all_jobs)} jobs across {len(queries)} queries.")
    return all_jobs
