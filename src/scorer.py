"""
Matching engine: scores each unscored job against Michal's profile using
Claude Sonnet. Stores score + breakdown + reason back into the DB.
"""

import json
import time

import anthropic
from sqlalchemy.orm import Session

from src.database import Job, get_session
from src.logger import get_logger

log = get_logger(__name__)

MODEL = "claude-sonnet-4-20250514"
MAX_TOKENS = 500
TEMPERATURE = 0
DELAY_BETWEEN_CALLS = 1.0  # seconds — avoids hitting rate limits

SYSTEM_PROMPT = """You are a career matching assistant. You will receive a candidate profile and a job posting. Score the match from 0-100 and explain why.

CANDIDATE PROFILE:
- 12+ years experience in manufacturing, Design Engineering, 3 year in consulting focusing on PLM, and digital transformation consulting
- Currently: Industry 4.0 Engineering Consultant at Accenture, Singapore
- Core expertise: Manufacturing negineering, Design Engineering, product developement, Design and manufacturing strategy, PLM high level and detail design, manufacturing process assessment
- Certifications: PMP, Agile
- Education: MSc Mechanical Engineering and production automation
- Background: hands-on engineering (CAD, fixtures, robotic systems) evolved into consulting and program management
- Seeking: Mechanical design senior position, Manufacturing engineering senior design role, digital transformation role, or senior technical roles in Singapore

SCORING RUBRIC:
- Domain fit (0-35): Does the role match mechanical/manufacturing/design engineering, product development, NPI, automation, or digital transformation? Hands-on engineering with a path to senior/management is a bonus.
- Seniority alignment (0-25): Is this a senior, manager, head-of, or lead-level role? Penalize purely junior or graduate roles heavily. Mid-level is acceptable if scope is broad.
- Skills overlap (0-25): Does the job require skills the candidate has? (CAD/design engineering, manufacturing process, NPI/productionisation, PLM, programme management, robotic/automation systems, product development lifecycle)
- Location fit (0-15): Singapore, Remote, or APAC-accessible? Penalize if requires relocation to US/Europe unless Head-of / Director level.

Respond ONLY in this JSON format:
{
  "score": <integer 0-100>,
  "domain_fit": <integer 0-35>,
  "seniority_alignment": <integer 0-25>,
  "skills_overlap": <integer 0-25>,
  "location_fit": <integer 0-15>,
  "reason": "<2-3 sentences explaining the match>",
  "red_flags": "<any concerns, or 'none'>"
}"""


def _build_user_message(job: Job) -> str:
    """Format a job record into the message Claude will score."""
    return f"""JOB POSTING:
Title: {job.title}
Company: {job.company}
Location: {job.location}
Work type: {job.work_type or 'not specified'}
Employment type: {job.employment_type or 'not specified'}
Seniority: {job.seniority or 'not specified'}

Description:
{job.description or '(no description available)'}"""


def _parse_response(text: str) -> dict:
    """
    Extract JSON from Claude's response.
    Falls back to a zero-score dict if parsing fails.
    """
    # Claude should return pure JSON, but sometimes wraps it in markdown fences
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1])  # strip ```json ... ```

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        log.warning(f"Could not parse Claude response as JSON: {text[:200]!r}")
        return {
            "score": 0,
            "domain_fit": 0,
            "seniority_alignment": 0,
            "skills_overlap": 0,
            "location_fit": 0,
            "reason": "Scoring failed — could not parse Claude response.",
            "red_flags": "parse error",
        }


def score_jobs(rescore: bool = False) -> dict:
    """
    Score all unscored jobs (or all jobs if rescore=True) via Claude Sonnet.

    Returns a summary dict with counts for logging.
    """
    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env

    session: Session = get_session()
    try:
        query = session.query(Job)
        if not rescore:
            query = query.filter(Job.match_score.is_(None))
        jobs_to_score = query.all()
    finally:
        pass  # keep session open — we'll update rows in the same session

    if not jobs_to_score:
        log.info("No jobs to score.")
        session.close()
        return {"scored": 0, "qualified": 0, "below_threshold": 0, "errors": 0, "top": None}

    log.info(f"Scoring {len(jobs_to_score)} jobs (rescore={rescore})…")

    scored = 0
    errors = 0
    qualified = 0
    below_threshold = 0
    top_job = None  # stored as plain dict to avoid DetachedInstanceError
    top_score = -1

    for job in jobs_to_score:
        log.debug(f"Scoring job id={job.id}: {job.title!r} @ {job.company!r}")

        try:
            message = client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                temperature=TEMPERATURE,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": _build_user_message(job)}],
            )
            result = _parse_response(message.content[0].text)

            job.match_score = result.get("score", 0)
            job.match_reason = result.get("reason", "")
            job.red_flags = result.get("red_flags", "")
            session.commit()

            scored += 1

            if job.match_score >= top_score:
                top_score = job.match_score
                # Capture plain values now — ORM object will be detached after session closes
                top_job = {"title": job.title, "company": job.company, "score": job.match_score}

            log.debug(f"  → score={job.match_score} reason={job.match_reason[:60]!r}")

        except Exception as exc:
            log.error(f"Failed to score job id={job.id} ({job.title!r}): {exc}", exc_info=True)
            errors += 1

        time.sleep(DELAY_BETWEEN_CALLS)

    # Count qualified vs below threshold (using default 60 — main.py passes the real value)
    try:
        from src.database import get_session as _gs
        s2 = _gs()
        all_scored = s2.query(Job).filter(Job.match_score.isnot(None)).all()
        qualified = sum(1 for j in all_scored if j.match_score >= 60)
        below_threshold = sum(1 for j in all_scored if j.match_score < 60)
        s2.close()
    except Exception:
        pass

    session.close()

    return {
        "scored": scored,
        "qualified": qualified,
        "below_threshold": below_threshold,
        "errors": errors,
        "top": top_job,
    }


def generate_cv_insights(qualified_jobs: list) -> str:
    """
    Single Claude call: given this week's qualified jobs, return 4-5 bullet points
    on what the candidate's CV could add or improve. Kept short and token-efficient.

    qualified_jobs: list of Job ORM objects (already loaded, not detached)
    Returns a plain string with bullet points, or empty string on failure.
    """
    if not qualified_jobs:
        return ""

    # Summarise each job in one line to keep the prompt small
    job_lines = "\n".join(
        f"- {j.title} @ {j.company} ({j.location}) | score {j.match_score:.0f} | {j.red_flags or 'no flags'}"
        for j in qualified_jobs[:20]  # cap at 20 to save tokens
    )

    prompt = (
        "Here are this week's best-matching job postings for a senior PLM / Digital Transformation "
        "consultant (12 yrs exp, Accenture Singapore, Teamcenter/Aras/PTC, MedTech/semiconductor):\n\n"
        f"{job_lines}\n\n"
        "In 4-5 short bullet points, what specific skills, certifications, or experiences should "
        "this candidate add or highlight in their CV to improve their match rate? "
        "Be concrete and actionable. No preamble."
    )

    try:
        client = anthropic.Anthropic()
        message = client.messages.create(
            model=MODEL,
            max_tokens=350,
            temperature=0,
            messages=[{"role": "user", "content": prompt}],
        )
        insights = message.content[0].text.strip()
        log.info("CV insights generated successfully.")
        return insights
    except Exception as exc:
        log.error(f"CV insights generation failed: {exc}", exc_info=True)
        return ""
