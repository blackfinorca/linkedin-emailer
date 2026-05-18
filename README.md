# LinkedIn Job Scraper

A self-hosted, three-phase pipeline that:

1. **Scrapes** job postings via SerpAPI's Google Jobs engine.
2. **Scores** each posting (0–100) against a candidate profile using Claude Sonnet.
3. **Emails** a ranked HTML digest of qualified jobs via Gmail SMTP (or SendGrid).

Designed to run weekly (Monday 07:00 SGT by default) via either an APScheduler daemon or system cron. Jobs are stored in a local SQLite file (`data/jobs.db`); duplicates are skipped on insert.

---

## Repo map

```
Linkedin-jobs/
├── main.py                 # CLI entrypoint (argparse) — orchestrates the 3 phases
├── requirements.txt        # Pinned Python deps
├── config/
│   └── settings.yaml       # Search queries, schedule, scoring threshold, email provider
├── src/
│   ├── database.py         # SQLAlchemy `Job` model + init_db / get_session
│   ├── scraper.py          # SerpAPI client (Google Jobs engine) with retry
│   ├── dedup.py            # save_jobs() — insert + de-dup; purge_old_jobs()
│   ├── scorer.py           # Claude Sonnet scoring + weekly CV-insights call
│   ├── emailer.py          # HTML digest builder; Gmail SMTP / SendGrid senders
│   ├── scheduler.py        # APScheduler daemon (weekly pipeline + Sun health-check)
│   └── logger.py           # Rotating file logger (logs/job_scraper.log)
├── data/                   # SQLite DB + lock file (created at runtime, gitignored)
└── logs/                   # Rotating logs (gitignored)
```

---

## Prerequisites

- **Python 3.10+** (uses `list[dict]` syntax, `DeclarativeBase`, etc.)
- **macOS / Linux / Windows** — tested on macOS. Cron section below assumes Unix.
- **A Gmail account with 2-Step Verification enabled** (for App Passwords).
- **A funded Anthropic console account** (Claude Sonnet is pay-per-use).
- **A SerpAPI account** (free tier covers ~100 searches/month).

---

## API keys you need to obtain

| Variable | Purpose | Where to get |
|---|---|---|
| `SERPAPI_KEY` | Job scraping (Google Jobs engine) | [serpapi.com/manage-api-key](https://serpapi.com/manage-api-key) |
| `ANTHROPIC_API_KEY` | Claude Sonnet job scoring + CV insights | [console.anthropic.com](https://console.anthropic.com/settings/keys) — starts with `sk-ant-` |
| `SMTP_USER` | Gmail address used to send the digest | Your Gmail account |
| `SMTP_PASSWORD` | Gmail **App Password** (16 chars, not your normal password) | See [Gmail App Password](#gmail-app-password) below |
| `EMAIL_RECIPIENT` | Where the digest is delivered | Any email address |
| `SENDGRID_API_KEY` | Optional — alternative to Gmail | [sendgrid.com](https://sendgrid.com) |

---

## Rebuild on a fresh machine — full procedure

### 1. Clone and enter the directory

```bash
git clone <your-remote-url> Linkedin-jobs
cd Linkedin-jobs
```

### 2. Create a virtual environment and install deps

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

This installs: `requests`, `urllib3`, `SQLAlchemy`, `python-dotenv`, `PyYAML`, `anthropic`, `APScheduler`. (SendGrid is commented out — uncomment in `requirements.txt` if you switch providers.)

### 3. Create `.env`

There is **no `.env.example` shipped** in the repo (it's gitignored). Create the file at the repo root with this exact shape:

```bash
# --- Phase 1: SerpAPI (job scraping) ---
SERPAPI_KEY=your_serpapi_key_here

# --- Phase 2: Anthropic Claude API (job scoring) ---
ANTHROPIC_API_KEY=sk-ant-api03-your_key_here

# --- Phase 3: Email delivery (Gmail) ---
SMTP_USER=youraddress@gmail.com
SMTP_PASSWORD=xxxx xxxx xxxx xxxx
EMAIL_RECIPIENT=delivery@example.com

# Optional — SendGrid (leave blank if using Gmail)
SENDGRID_API_KEY=
```

`.env` is loaded by `python-dotenv` at the top of `main.py`. Missing keys are detected per-phase: scrape aborts on missing `SERPAPI_KEY`, score aborts on missing `ANTHROPIC_API_KEY`, email aborts on missing SMTP creds.

### 4. Customise `config/settings.yaml`

The committed config is tuned for Michal Polak's profile (Singapore, manufacturing / R&D program management). At minimum, replace:

- `candidate.name` and the `SYSTEM_PROMPT` at the top of `src/scorer.py` (the candidate profile and scoring rubric are **hard-coded in Python**, not in YAML — see [Customising the candidate profile](#customising-the-candidate-profile)).
- `scraper.search_queries` — list of search terms passed verbatim to Google Jobs.
- `scheduler.run_time_hour`, `scheduler.run_day_of_week`, `scheduler.timezone`.
- `candidate.min_match_score` — only jobs ≥ this score get emailed.

### 5. (Optional) Drop in a CV

```bash
mkdir -p data
cp /path/to/your/cv.pdf data/cv.pdf
```

The CV path is referenced by `candidate.cv_path` in settings but the current pipeline does **not** ingest the PDF — the candidate profile is described inline in `SYSTEM_PROMPT` in `src/scorer.py`. The file is kept for future-use placeholder only.

### 6. Smoke-test each phase in isolation

Run these in order; each one validates a separate credential and writes to the DB so the next phase has something to operate on:

```bash
python main.py --scrape-only      # validates SERPAPI_KEY, populates data/jobs.db
python main.py --score-only       # validates ANTHROPIC_API_KEY, fills match_score column
python main.py --email-only --dry-run   # prints the HTML email to stdout, no send
python main.py --test-email       # sends a dummy email (validates SMTP creds)
```

If all four pass, run the full pipeline once manually:

```bash
python main.py --run-now
```

### 7. Wire up recurring execution

Pick **one** of:

**A. APScheduler daemon (in-process)** — runs the pipeline weekly + a Sunday health-check email:

```bash
nohup python main.py --daemon > logs/daemon.out 2>&1 &
```

Stops when the shell exits unless backgrounded. For production prefer a `launchd` plist (macOS) or `systemd` unit (Linux).

**B. System cron** — simpler, more robust:

```bash
crontab -e
```

Add (adjust path + hour for your timezone):

```cron
0 7 * * 1 cd /absolute/path/to/Linkedin-jobs && /absolute/path/to/.venv/bin/python main.py --run-now >> logs/cron.log 2>&1
```

`0 7 * * 1` = every Monday at 07:00 local time. Cron does **not** read `.env` — `python-dotenv` does that via the `load_dotenv()` call in `main.py`, so the cron line above is sufficient.

---

## Gmail App Password

Gmail SMTP rejects normal passwords. You need an App Password:

1. Visit [myaccount.google.com](https://myaccount.google.com) → **Security**.
2. Enable **2-Step Verification** if it isn't already.
3. Open **App passwords** (search the settings page if the link isn't visible).
4. App: **Mail**, Device: any label (e.g. "JobScraper"). Click **Generate**.
5. Copy the 16-character password (formatted as 4 groups of 4) into `SMTP_PASSWORD` in `.env`. Spaces are fine — SMTP accepts them.

---

## Customising the candidate profile

The matching rubric and candidate description live in `src/scorer.py:22` (constant `SYSTEM_PROMPT`). To re-target the scorer for a different person:

1. Edit `SYSTEM_PROMPT` — replace the candidate description and adjust the four scoring buckets (domain fit / seniority / skills / location) and their max points (currently 35/25/25/15 = 100).
2. Run `python main.py --rescore` to re-score everything in the DB under the new rubric.

The weekly CV-insights paragraph (sent at the bottom of the digest) is generated by `generate_cv_insights()` in the same file — update its prompt text too if you change personas.

---

## CLI reference

| Command | What it does |
|---|---|
| `python main.py` | Full pipeline: scrape → score → CV insights → email |
| `python main.py --run-now` | Alias for the full pipeline |
| `python main.py --scrape-only` | Phase 1 only |
| `python main.py --score-only` | Phase 2 only — scores rows where `match_score IS NULL` |
| `python main.py --rescore` | Phase 2 — re-scores **all** jobs (use after editing `SYSTEM_PROMPT`) |
| `python main.py --email-only` | Phase 3 only — also generates CV insights |
| `python main.py --dry-run` | Full pipeline but prints email instead of sending |
| `python main.py --test-email` | Sends a dummy email with hard-coded sample data |
| `python main.py --daemon` | Starts APScheduler — blocks; use `nohup` to background |

---

## Configuration reference (`config/settings.yaml`)

```yaml
candidate:
  name: "Michal Polak"
  cv_path: "./data/cv.pdf"         # placeholder, not read by pipeline
  locations: ["Singapore"]         # display-only
  location_filter: "Singapore"     # passed to SerpAPI `location` param
  min_match_score: 60              # threshold for "qualified" → email

scraper:
  provider: "serpapi"              # only serpapi is implemented today
  search_queries: [...]            # one SerpAPI call per query
  max_jobs_per_run: 300            # stops scraping once hit
  date_filter: "past_week"         # past_24h | past_3days | past_week | past_month

scheduler:
  run_time_hour: 7
  run_day_of_week: "mon"           # APScheduler cron day token
  timezone: "Asia/Singapore"

email:
  provider: "gmail"                # gmail | sendgrid
  smtp_host: "smtp.gmail.com"
  smtp_port: 587
  sender: ""                       # left blank → falls back to SMTP_USER in .env
  recipient: ""                    # left blank → falls back to EMAIL_RECIPIENT
  subject_prefix: "[Job Match]"
```

---

## Cost estimate

| Service | Usage at default config | Approx cost |
|---|---|---|
| SerpAPI | ~25 queries × 1 run/week × 4 weeks ≈ 100 calls/mo | Free tier covers it; otherwise $50/mo |
| Claude Sonnet | ~100–300 jobs/week × ~$0.003/job | ~$1–4/mo |
| Gmail SMTP | Unlimited (within Gmail's daily quota) | Free |

Switching to a **daily** run with `date_filter: "past_24h"` multiplies SerpAPI usage by 7× — you'll need a paid plan.

---

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `SERPAPI_KEY not set` | `.env` missing or not in repo root. `python-dotenv` looks for `./.env` relative to CWD when running `main.py`. |
| `invalid x-api-key` from Anthropic | Wrong `ANTHROPIC_API_KEY`; keys start with `sk-ant-`. |
| `Username and Password not accepted` (Gmail) | You used your real password instead of an App Password. See [Gmail App Password](#gmail-app-password). |
| `No jobs to score` | All current rows already have `match_score`. Use `--rescore` or scrape new jobs first. |
| `0 jobs scored, N errors` | Anthropic key missing/invalid. Fix `.env`, then `python main.py --rescore`. |
| `Another run is already in progress` | Stale lock at `data/.run.lock` from a crashed run. Delete manually. |
| Scheduler fires but no email arrives | Check `logs/job_scraper.log`. The digest is skipped when there are zero qualified, un-emailed jobs — that's expected behavior, not a bug. |
| `KeyError: 'scraper'` etc. | `config/settings.yaml` was edited and lost a required key. Compare against the [config reference](#configuration-reference-configsettingsyaml) above. |

---

## Security note

`.env` is gitignored. **Never** commit it — it carries the Anthropic key (billed per token), the SerpAPI key (limited budget), and a Gmail App Password (full Gmail send access). If you've ever pushed a `.env` to a remote, rotate all three immediately.
