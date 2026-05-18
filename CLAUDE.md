# CLAUDE.md

Working notes for Claude Code (and future humans) maintaining this repo. This file is loaded into context automatically — keep it tight and load-bearing. User-facing setup lives in [README.md](README.md); this file is about *how the code works*, not how to install it.

---

## What this is

Three-phase job-digest pipeline:

```
SerpAPI  →  SQLite  →  Claude Sonnet  →  Gmail SMTP
(scrape)   (dedup)      (score 0–100)      (HTML digest)
```

Single-tenant, single-user. Hard-codes one candidate profile (Michal Polak) inside `src/scorer.py`. Runs weekly via APScheduler daemon or system cron.

---

## Entry point and orchestration

[main.py](main.py) is the only entrypoint. It:

1. Loads `.env` via `python-dotenv` at module import (so cron works without extra setup).
2. Loads `config/settings.yaml`.
3. Calls `init_db()` (idempotent — creates the SQLite file + table if missing).
4. Dispatches on argparse flags.

Each flag maps to one phase or a combo (see CLI table in [README.md](README.md#cli-reference)). The default (no flag) is the full pipeline.

The full pipeline always runs in this order: **scrape → score → generate CV insights → email**. CV insights is a single extra Claude call (`generate_cv_insights()` in `src/scorer.py`) that summarises this week's qualified jobs into bullet points appended to the email.

---

## Module map

| File | Role | Notes |
|---|---|---|
| [src/database.py](src/database.py) | SQLAlchemy `Job` ORM + `init_db()` / `get_session()` | SQLite at `data/jobs.db`. `init_db()` is lazy — `get_session()` calls it if `SessionLocal` is None. |
| [src/scraper.py](src/scraper.py) | SerpAPI Google Jobs client | One HTTP call per search query, 1.5s delay between, retries 5xx with backoff. Within-run dedup on `title|company|location`. |
| [src/dedup.py](src/dedup.py) | DB-level dedup + housekeeping | `save_jobs()` uses case-insensitive `ilike` on the three-tuple. `purge_old_jobs(days=60)` runs after every scrape. |
| [src/scorer.py](src/scorer.py) | Claude Sonnet scoring | Hard-codes candidate profile + rubric in `SYSTEM_PROMPT`. Model: `claude-sonnet-4-20250514`. Temp 0. 1s sleep between calls. |
| [src/emailer.py](src/emailer.py) | HTML digest builder + Gmail SMTP / SendGrid senders | Skips send when zero qualified, un-emailed jobs. Marks `Job.emailed=True` after successful send. |
| [src/scheduler.py](src/scheduler.py) | APScheduler daemon | Weekly pipeline + Sunday health-check email. File lock at `data/.run.lock` prevents overlap. Tracks consecutive failures, alerts after 3. |
| [src/logger.py](src/logger.py) | Rotating file logger | Writes to `logs/job_scraper.log`. |

---

## Data model

One table, `jobs`, defined in [src/database.py:32](src/database.py#L32). Columns worth knowing:

- `title`, `company`, `location` — the dedup key (case-insensitive).
- `description` — full job text, fed to Claude in the scoring prompt.
- `match_score: Float | None` — `NULL` means "not yet scored". `--score-only` filters on this; `--rescore` ignores it.
- `match_reason`, `red_flags` — Claude's JSON response, parsed and stored.
- `emailed: bool` — flipped True after a successful digest send. The emailer filters on `emailed == False AND match_score >= min_match_score`.
- `scraped_at` — used by `purge_old_jobs()` (60-day retention).

There are **no migrations**. Schema changes require dropping `data/jobs.db` or adding columns manually. If you add a column, also update `_parse_job()` in `scraper.py` so new rows populate it.

---

## Configuration sources (precedence)

There are three places config lives — be aware which one a given value comes from:

1. **`.env`** (secrets only): API keys, SMTP creds, recipient. Loaded by `python-dotenv`.
2. **`config/settings.yaml`** (behavior knobs): search queries, schedule, threshold, email provider/host/port.
3. **`src/scorer.py:22` `SYSTEM_PROMPT`** (candidate profile + rubric): hard-coded Python string. **This is the single source of truth for who the candidate is** — `settings.yaml.candidate.name` is cosmetic.

When re-targeting the scorer for a different candidate, edit the prompt in `scorer.py` and run `python main.py --rescore`.

---

## Important behaviors / gotchas

- **`data/cv.pdf` is not read.** The candidate profile is described in `SYSTEM_PROMPT`. The path in YAML is a placeholder for future enrichment.
- **Only SerpAPI is implemented.** `scraper.provider` in YAML accepts `"apify" | "indeed"` syntactically, but `main.py` calls `scrape_jobs()` unconditionally — it's SerpAPI-only.
- **Default schedule is weekly, not daily.** The README comment about "daily run" is legacy — `scheduler.run_day_of_week: "mon"` and `date_filter: "past_week"` make this a Monday-morning weekly job. Switching to daily means changing both values *and* upgrading the SerpAPI plan.
- **`init_db()` is called every CLI invocation.** Idempotent — safe to call repeatedly. The DB file is created on first call.
- **`Job.match_score` is a `Float` but Claude returns an integer.** SQLAlchemy coerces — don't be surprised by `60.0` in logs.
- **Email send is skipped silently when no qualified jobs exist.** This is intentional (`result['sent'] = False`, exit code 0). Don't add error-handling around it expecting a failure signal.
- **The scoring summary's `qualified` / `below_threshold` counts come from a second DB query** that uses a hard-coded threshold of 60 ([src/scorer.py:160](src/scorer.py#L160)). If you change `min_match_score` in YAML, these summary counts will lie until the constant is fixed. The email digest itself uses the YAML value correctly.
- **Lock file at `data/.run.lock`.** Only the daemon uses it. A crashed daemon leaves it behind; delete manually.

---

## Common dev workflows

**Inspect the DB:**
```bash
sqlite3 data/jobs.db
.schema jobs
SELECT id, title, company, match_score FROM jobs ORDER BY match_score DESC LIMIT 20;
```

**Re-score after editing the rubric:**
```bash
python main.py --rescore
```

**Preview the email without sending:**
```bash
python main.py --email-only --dry-run    # prints HTML to stdout
```

**Force a fresh scrape ignoring dedup:** there is no flag for this. Either delete `data/jobs.db` (nukes scoring) or manually `DELETE FROM jobs WHERE scraped_at > ...` in sqlite3.

**Tail logs while the daemon runs:**
```bash
tail -f logs/job_scraper.log
```

---

## When making changes

- **Adding a CLI flag** → update `parse_args()` in [main.py](main.py), add a branch in `main()`, document it in the [README CLI table](README.md#cli-reference).
- **Adding a column to `Job`** → no migration system exists. Either drop the DB or `ALTER TABLE` by hand, then update `_parse_job()` in `scraper.py` and any consumers in `scorer.py` / `emailer.py`.
- **Changing the email template** → it's all string-built HTML in [src/emailer.py](src/emailer.py). No template engine. Use `--dry-run` or `--test-email` to iterate.
- **Switching email provider to SendGrid** → set `email.provider: "sendgrid"` in YAML, populate `SENDGRID_API_KEY` in `.env`, and uncomment `sendgrid` in [requirements.txt](requirements.txt).
- **Bumping the Claude model** → change `MODEL` at the top of [src/scorer.py](src/scorer.py). Re-score with `--rescore` so old scores don't mix with new ones.

---

## What this repo deliberately does *not* do

- No web UI, no API, no auth — it's a cron-driven script.
- No multi-user support — one candidate, one inbox.
- No retry queue for failed Claude calls — they're logged and skipped; re-run with `--score-only` to retry (since failed rows stay `match_score IS NULL`).
- No structured tests. Smoke-test via the per-phase CLI flags listed in the README.
