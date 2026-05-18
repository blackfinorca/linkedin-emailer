# LinkedIn Job Scraper — Agentic Prompts for Claude Code

> **How to use:** Run these prompts sequentially in Claude Code. Each prompt builds on the previous one. Attach your CV PDF when running Prompt 1. After each prompt completes, verify the deliverables before moving to the next.

---

## Prompt 1 — Scraper + Storage

```
## CONTEXT

You are building a daily job scraper for a senior PLM / Digital Transformation consultant based in Singapore. The system will scrape job postings, score them against the candidate's profile, and email a daily digest. We're building this in phases — this is Phase 1: scraping and storage.

## CANDIDATE PROFILE (use for generating search queries)

Name: Michal Polak
Location: Singapore (PR)
Experience: 12+ years
Current role: Industry 4.0 Engineering Consultant at Accenture

Core domains:
- PLM strategy, implementation, and transformation (Siemens Teamcenter, Aras, PTC, Dassault)
- Digital transformation / Industry 4.0 consulting
- Product lifecycle management in regulated industries (MedTech, semiconductor, automotive)
- Manufacturing process assessment and automation
- Engineering change management, BOM structuring (EBOM/MBOM)

Target role types (in priority order):
1. PLM Director / Head of PLM
2. PLM Transformation Lead / Program Manager
3. Digital Transformation Manager / Director (manufacturing focus)
4. Industry 4.0 / Smart Manufacturing Lead
5. Senior PLM Consultant / Principal Consultant
6. Engineering / Product Development Director

Target companies: Manufacturing companies, MedTech, semiconductor, consulting firms (Big 4, Accenture-tier), PLM software vendors (Siemens, PTC, Dassault)

Location preferences: Singapore, Remote, APAC (flexible on relocation for Director+ roles)
Work type: Open to remote, hybrid, or on-site

## DATA SOURCE — IMPORTANT

Do NOT use Playwright or Selenium to scrape LinkedIn directly. LinkedIn aggressively blocks scrapers and this approach will break within days.

Instead, use one of these approaches (pick the most reliable):

**Option A (preferred): SerpAPI**
- Use SerpAPI's Google Jobs engine to search for jobs
- This returns LinkedIn, Indeed, Glassdoor postings via Google's index
- Requires a SerpAPI API key (free tier: 100 searches/month)
- Endpoint: google_jobs

**Option B: Apify LinkedIn Jobs Scraper**
- Use Apify's pre-built LinkedIn actor
- Handles anti-bot measures on their infrastructure
- Requires Apify API key

**Option C: Indeed/Glassdoor API or scraping**
- More scrape-tolerant than LinkedIn
- Good overlap in job postings

Put the choice in config so the user can switch later.

## SEARCH QUERIES TO GENERATE

Auto-generate a set of 8-12 search queries from the candidate profile above. Examples:
- "PLM Director Singapore"
- "PLM Transformation Lead APAC"
- "Digital Transformation Manager manufacturing Singapore"
- "Head of PLM MedTech"
- "Industry 4.0 consultant Singapore"
- "PLM Teamcenter Singapore"
- "Engineering Director manufacturing APAC"
- "Product Lifecycle Management remote"

Store these in config so the user can add/remove.

## DATE FILTER

Only return jobs posted in the last 24 hours. If using SerpAPI, use the date_posted parameter. If using another source, filter by posted date after retrieval.

## DATA TO EXTRACT PER JOB

For each posting, extract and store:
- Job title
- Company name
- Location (city, country, remote/hybrid/on-site if available)
- Posted date
- Full job description text
- Seniority level (if available)
- Employment type (full-time, contract, etc.)
- Direct apply URL
- Source (LinkedIn, Indeed, etc.)

## STORAGE

- Use SQLite via SQLAlchemy
- Table: jobs (id, title, company, location, work_type, posted_date, description, seniority, employment_type, apply_url, source, scraped_at, match_score, match_reason, emailed)
- Deduplication: match on (title + company + location) — skip if already exists
- Auto-purge records older than 60 days

## CONFIGURATION

Create config/settings.yaml:

```yaml
candidate:
  name: "Michal Polak"
  cv_path: "./data/cv.pdf"
  locations:
    - "Singapore"
    - "Remote"
    - "APAC"
  min_match_score: 60

scraper:
  provider: "serpapi"  # or "apify" or "indeed"
  search_queries:
    - "PLM Director Singapore"
    - "PLM Transformation Lead APAC"
    - "Digital Transformation Manager manufacturing Singapore"
    - "Head of PLM MedTech"
    - "Industry 4.0 consultant Singapore"
    - "PLM Teamcenter Singapore"
    - "Engineering Director manufacturing APAC"
    - "Product Lifecycle Management remote"
    - "Senior PLM Consultant Singapore"
    - "Manufacturing Transformation Lead"
  max_jobs_per_run: 150
  date_filter: "past_24h"

scheduler:
  run_time_hour: 7
  timezone: "Asia/Singapore"
```

## PROJECT STRUCTURE

Let the project structure emerge naturally. Don't over-engineer. A flat `src/` with 4-5 modules is fine.

## DELIVERABLES FOR THIS PHASE

- [ ] `pip install -r requirements.txt` works cleanly
- [ ] `python main.py --scrape-only` runs the scraper and stores results in SQLite
- [ ] Duplicate jobs are not re-inserted
- [ ] All API keys in .env only (create .env.example)
- [ ] Print a summary: "Found X new jobs, Y duplicates skipped"
- [ ] Logs to both console and file

## CONSTRAINTS

- Python 3.10+
- SQLAlchemy for DB
- Proper logging (rotating file handler)
- Retry logic with exponential backoff on API failures
- All credentials via .env (python-dotenv)

Build this phase, test it, and confirm it works before I give you the next prompt.
```

---

## Prompt 2 — Matching Engine

```
## CONTEXT

This is Phase 2 of the LinkedIn job scraper. Phase 1 (scraper + storage) is complete and working. Now build the matching engine that scores each job against the candidate's profile.

## MATCHING APPROACH

Use the Claude API (Anthropic) to score each job. Do NOT build a TF-IDF fallback — the Claude-based scoring is the only engine we need.

For each unscored job in the database, send a structured prompt to Claude Sonnet asking it to evaluate the fit.

## SCORING PROMPT (send to Claude API per job)

Use this system prompt for the scoring API calls:

```
You are a career matching assistant. You will receive a candidate profile and a job posting. Score the match from 0-100 and explain why.

CANDIDATE PROFILE:
- 12+ years experience in manufacturing, PLM, and digital transformation consulting
- Currently: Industry 4.0 Engineering Consultant at Accenture, Singapore
- Core expertise: PLM strategy & implementation (Teamcenter, Aras, PTC), MedTech/semiconductor/automotive regulated environments, manufacturing process assessment, BOM management, engineering change management
- Certifications: PMP, Agile
- Education: MSc Mechanical Engineering
- Background: hands-on engineering (CAD, fixtures, robotic systems) evolved into consulting and program management
- Seeking: PLM leadership, digital transformation leadership, or senior consulting roles in APAC

SCORING RUBRIC:
- Domain fit (0-35): Does the role match PLM, digital transformation, manufacturing consulting, or Industry 4.0? MedTech/regulated industry is a bonus.
- Seniority alignment (0-25): Is this a senior/lead/director/principal level role? Penalize junior roles heavily.
- Skills overlap (0-25): Does the job require skills the candidate has? (PLM platforms, consulting delivery, stakeholder management, process improvement, BOM/change management)
- Location fit (0-15): Singapore, Remote, or APAC-accessible? Penalize if requires relocation to US/Europe unless Director+ level.

Respond ONLY in this JSON format:
{
  "score": <integer 0-100>,
  "domain_fit": <integer 0-35>,
  "seniority_alignment": <integer 0-25>,
  "skills_overlap": <integer 0-25>,
  "location_fit": <integer 0-15>,
  "reason": "<2-3 sentences explaining the match>",
  "red_flags": "<any concerns, or 'none'>"
}
```

## IMPLEMENTATION DETAILS

- Use `anthropic` Python SDK
- Model: claude-sonnet-4-20250514
- Temperature: 0
- Max tokens: 500
- Send each job's full description as the user message
- Parse the JSON response and store score + reason in the DB
- If API call fails, log the error and skip (don't crash the pipeline)
- Rate limit: add a 1-second delay between calls to avoid hitting limits
- Only score jobs where match_score IS NULL (don't re-score)

## FILTERING

- After scoring, mark jobs with score >= min_match_score (from config, default 60) as "qualified"
- Jobs below threshold are kept in DB but won't be emailed

## DELIVERABLES

- [ ] `python main.py --score-only` scores all unscored jobs
- [ ] Scores and reasons are persisted in SQLite
- [ ] Already-scored jobs are not re-scored
- [ ] Print summary: "Scored X jobs. Y qualified (>= threshold), Z below threshold. Top match: [title] at [company] (score: N)"
- [ ] Claude API key in .env
- [ ] Graceful handling of API errors (log + skip)

## CONSTRAINTS

- Use claude-sonnet-4-20250514 (fast and cheap enough for 100+ daily scores)
- JSON response parsing with fallback if Claude doesn't return valid JSON
- Add --rescore flag to force re-scoring all jobs

Build this phase and test it. Show me a sample of scored results before I give you Phase 3.
```

---

## Prompt 3 — Email Digest + Full Pipeline + Scheduler

```
## CONTEXT

This is Phase 3 (final) of the LinkedIn job scraper. Phase 1 (scraper) and Phase 2 (matcher) are complete. Now build the email digest, wire everything together, and add scheduling.

## EMAIL DIGEST

Build an HTML email that gets sent daily with matched jobs.

### Email content:
- Subject: "[Job Match] X new roles found — <today's date>"
- Header: Date range, total jobs scraped, jobs matched
- Body: Each matched job as a card, sorted by match score (highest first)
- Per job card:
  - Job title (linked to apply URL)
  - Company name
  - Location | Work type | Seniority
  - Match score (display as colored badge: green >= 80, yellow >= 60, red < 60)
  - Match reason (the 2-3 sentence explanation from Phase 2)
  - Red flags if any
  - "Apply" button linking to the job URL
- Footer: "Powered by your job scraper. Adjust settings in config/settings.yaml"

### Email delivery:
- Use SMTP (Gmail compatible — App Password flow)
- Add SendGrid as an alternative (configurable in settings.yaml)
- Plain text fallback if HTML rendering fails
- Only send if there are qualified matches (skip empty days)
- Log every send attempt

### Configuration addition to settings.yaml:
```yaml
email:
  provider: "gmail"  # or "sendgrid"
  smtp_host: "smtp.gmail.com"
  smtp_port: 587
  sender: ""  # from .env
  recipient: ""  # from .env
  subject_prefix: "[Job Match]"
```

Credentials (SMTP_USER, SMTP_PASSWORD, SENDGRID_API_KEY) in .env only.

## FULL PIPELINE

Wire everything together so `python main.py` runs the full pipeline:
1. Scrape new jobs
2. Score unscored jobs
3. Send email digest (only qualified, un-emailed jobs)
4. Mark emailed jobs as sent

### CLI flags:
- `python main.py` — full pipeline
- `python main.py --scrape-only` — just scrape
- `python main.py --score-only` — just score
- `python main.py --email-only` — just email (with whatever is ready)
- `python main.py --dry-run` — full pipeline but don't send email (print to console)
- `python main.py --test-email` — send a test email with dummy data
- `python main.py --rescore` — re-score all jobs
- `python main.py --run-now` — alias for full pipeline (for cron clarity)

## SCHEDULER

- Use APScheduler to run the full pipeline daily at the configured time
- `python main.py --daemon` starts the scheduler as a long-running process
- Include a simple cron alternative in the README
- Locking: prevent overlapping runs (use a file lock or DB flag)

## ERROR HANDLING & ALERTING

- If scraper fails 3 consecutive days, send an alert email
- Log all errors with full stack traces
- Never crash silently
- Weekly health check email (Sunday): "Your job scraper is alive. This week: X jobs scraped, Y matched, Z emailed."

## README

Generate a complete README.md:
- What this project does (2 sentences)
- Prerequisites (Python 3.10+, API keys needed)
- Installation (step by step, assume non-technical user)
- Configuration guide (settings.yaml + .env)
- How to get a Gmail App Password
- How to get a SerpAPI key
- How to get a Claude API key
- Running for the first time
- Setting up as a daily cron job (Linux/Mac) or scheduled task (Windows)
- CLI reference (all flags)
- Troubleshooting common issues
- Cost estimate (SerpAPI free tier + Claude Sonnet API cost per day)

## FINAL DELIVERABLES CHECKLIST

- [ ] `python main.py --test-email` sends a formatted test email
- [ ] `python main.py --dry-run` runs full pipeline, prints results to console
- [ ] `python main.py` runs end-to-end: scrape → score → email
- [ ] `python main.py --daemon` starts the scheduler
- [ ] Duplicate jobs never re-sent
- [ ] All credentials in .env only
- [ ] README is clear enough for a non-technical person
- [ ] All phases work together seamlessly

## CONSTRAINTS

- Keep it simple — no Docker, no cloud deployment, just a Python script that runs locally or on a $5 VPS
- Prioritize reliability over features
- Comment the code — I may need to maintain this myself
```

---

## Quick Reference — API Script Fix

Your original API script had a few issues. Here's the corrected version for running these prompts via the API (if you want to trigger them programmatically rather than through Claude Code directly):

```python
import anthropic

client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env

message = client.messages.create(
    model="claude-sonnet-4-20250514",  # Sonnet is fine for code gen, much faster
    max_tokens=16000,
    temperature=0,  # deterministic for code generation (was 1.0 — way too high)
    system="You are a senior full-stack developer specializing in agentic AI and Python automation. Write clean, well-commented, production-ready code. Explain decisions briefly in comments, not in prose.",
    messages=[
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": "<paste the prompt from above here>"
                },
                {
                    "type": "document",
                    "source": {
                        "type": "base64",
                        "media_type": "application/pdf",
                        "data": "<your CV base64>"
                    }
                }
            ]
        }
    ]
)
print(message.content[0].text)
```

---

## Assumptions & Risks

| Assumption | Risk if wrong | Mitigation |
|---|---|---|
| SerpAPI returns LinkedIn postings via Google Jobs | Google may not index all LinkedIn jobs | Add Indeed as a secondary source |
| Claude Sonnet scoring is accurate enough | May miss nuance in job descriptions | Review first week of results, tune the rubric |
| 100 searches/month on SerpAPI free tier is enough | 10 queries × 30 days = 300 calls needed | Upgrade to paid ($50/mo) or reduce query count |
| Gmail App Password works for SMTP | Some corporate email configs block it | SendGrid fallback already built in |
| Job descriptions contain enough signal | Some postings are vague | Lower threshold for vague postings, flag them |
