"""
Email digest builder and sender.
Supports Gmail SMTP (App Password) and SendGrid.
Sends only if there are qualified, un-emailed jobs.
"""

import os
import smtplib
from datetime import date
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

from sqlalchemy.orm import Session

from src.database import Job, get_session
from src.logger import get_logger

log = get_logger(__name__)


# ---------------------------------------------------------------------------
# HTML template helpers
# ---------------------------------------------------------------------------

def _score_color(score: float) -> tuple:
    """Return (border_color, badge_bg, badge_text) based on score."""
    if score >= 80:
        return "#22863a", "#d4f0dc", "#22863a"
    elif score >= 60:
        return "#e6a817", "#fff4d6", "#9a6d00"
    else:
        return "#cb2431", "#ffdce0", "#86181d"


def _score_bar(score: float) -> str:
    """Render a visual score bar + number."""
    border, bg, text = _score_color(score)
    width = int(score)
    return f"""
    <div style="margin-bottom:10px;">
      <div style="display:flex;align-items:center;gap:10px;">
        <div style="flex:1;background:#eee;border-radius:4px;height:7px;overflow:hidden;">
          <div style="width:{width}%;height:100%;background:{border};border-radius:4px;"></div>
        </div>
        <span style="font-size:13px;font-weight:700;color:{text};min-width:44px;text-align:right;">
          {score:.0f}/100
        </span>
      </div>
    </div>"""


def _job_card(job: Job) -> str:
    """Render a single job as a clean HTML card."""
    score = job.match_score or 0
    border_color, _, _ = _score_color(score)
    apply_url = job.apply_url or "#"

    red_flags_html = (
        f'<div style="background:#fff8e6;border-left:3px solid #e6a817;padding:6px 10px;'
        f'margin-top:8px;border-radius:0 4px 4px 0;font-size:12px;color:#7a5000;">'
        f'⚠&nbsp; {job.red_flags}</div>'
        if job.red_flags and job.red_flags.lower() not in ("none", "") else ""
    )

    tags = []
    if job.location:
        tags.append(job.location)
    if job.work_type:
        tags.append(job.work_type.title())
    if job.employment_type:
        tags.append(job.employment_type)
    tags_html = "".join(
        f'<span style="background:#f0f0f0;color:#555;padding:2px 8px;border-radius:10px;'
        f'font-size:11px;margin-right:4px;">{t}</span>'
        for t in tags
    )

    return f"""
    <div style="border-left:4px solid {border_color};border-radius:0 8px 8px 0;
                padding:16px 18px;margin-bottom:14px;background:#fff;
                box-shadow:0 1px 3px rgba(0,0,0,0.07);">

      <table width="100%" cellpadding="0" cellspacing="0"><tr>
        <td>
          <a href="{apply_url}" style="font-size:16px;font-weight:700;color:#0a3160;
             text-decoration:none;line-height:1.3;">{job.title}</a>
          <div style="font-size:13px;font-weight:600;color:#444;margin-top:2px;">{job.company}</div>
          <div style="margin-top:6px;">{tags_html}</div>
        </td>
      </tr></table>

      {_score_bar(score)}

      <p style="margin:0 0 10px 0;font-size:13px;color:#555;line-height:1.5;">
        {job.match_reason or ''}
      </p>

      {red_flags_html}

      <a href="{apply_url}"
         style="display:inline-block;margin-top:12px;padding:7px 20px;
                background:#0a3160;color:#fff;border-radius:5px;
                text-decoration:none;font-size:12px;font-weight:600;letter-spacing:0.3px;">
        Apply Now →
      </a>
    </div>"""


def _insights_panel(insights: str) -> str:
    """Render the CV insights block. Returns empty string if no insights."""
    if not insights:
        return ""
    # Convert plain bullet lines to styled list items
    lines = [l.strip() for l in insights.splitlines() if l.strip()]
    items = "".join(
        f'<li style="margin-bottom:6px;color:#2d333b;">{l.lstrip("-•*· ").strip()}</li>'
        for l in lines
    )
    return f"""
    <div style="background:#f0f7ff;border:1px solid #c8dff7;border-radius:8px;
                padding:16px 20px;margin-bottom:20px;">
      <div style="font-size:13px;font-weight:700;color:#0a3160;margin-bottom:8px;
                  text-transform:uppercase;letter-spacing:0.5px;">
        📝 CV Improvement Insights
      </div>
      <ul style="margin:0;padding-left:18px;font-size:13px;line-height:1.7;">
        {items}
      </ul>
    </div>"""


def build_html_email(jobs: list, stats: dict, insights: str = "") -> str:
    """
    Build the full HTML email body.
    stats    = {"scraped": int, "matched": int}
    insights = plain-text bullet points from generate_cv_insights()
    """
    cards = "\n".join(_job_card(j) for j in jobs)
    today = date.today().strftime("%d %b %Y")
    insights_html = _insights_panel(insights)

    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
</head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;
             background:#f2f4f7;margin:0;padding:24px 12px;">
  <div style="max-width:660px;margin:0 auto;">

    <!-- Header -->
    <div style="background:linear-gradient(135deg,#0a3160 0%,#1a5fa8 100%);
                color:#fff;padding:24px 28px;border-radius:10px 10px 0 0;">
      <div style="font-size:11px;letter-spacing:1.5px;text-transform:uppercase;
                  opacity:0.7;margin-bottom:4px;">Weekly Digest</div>
      <h1 style="margin:0;font-size:22px;font-weight:700;">Job Match Report</h1>
      <p style="margin:6px 0 0 0;opacity:0.8;font-size:14px;">{today}</p>
    </div>

    <!-- Stats strip -->
    <div style="background:#0a3160;border-top:1px solid rgba(255,255,255,0.15);
                padding:12px 28px;display:flex;">
      <table width="100%" cellpadding="0" cellspacing="0"><tr>
        <td style="font-size:13px;color:rgba(255,255,255,0.75);">
          <strong style="color:#fff;font-size:22px;">{stats['matched']}</strong>
          &nbsp;roles matched &nbsp;·&nbsp;
          {stats['scraped']} jobs scanned this week
        </td>
      </tr></table>
    </div>

    <!-- Body -->
    <div style="background:#f2f4f7;padding:20px 12px;">

      {insights_html}

      <!-- Section label -->
      <div style="font-size:11px;font-weight:700;color:#888;letter-spacing:1px;
                  text-transform:uppercase;margin-bottom:12px;padding:0 4px;">
        Matched Roles — sorted by fit score
      </div>

      {cards}
    </div>

    <!-- Footer -->
    <div style="background:#e8eaed;padding:14px 28px;border-radius:0 0 10px 10px;
                font-size:11px;color:#999;text-align:center;line-height:1.6;">
      Powered by your job scraper &nbsp;·&nbsp;
      Edit queries in <code style="background:#ddd;padding:1px 4px;border-radius:3px;">config/settings.yaml</code>
    </div>

  </div>
</body>
</html>"""


def build_plain_text(jobs: list, stats: dict, insights: str = "") -> str:
    """Plain-text fallback for the email body."""
    today = date.today().strftime("%d %b %Y")
    lines = [
        f"JOB MATCH DIGEST — {today}",
        f"Scanned: {stats['scraped']} jobs | Matched: {stats['matched']}",
        "=" * 60,
    ]
    if insights:
        lines += ["", "CV IMPROVEMENT INSIGHTS", "-" * 40, insights, ""]
    lines.append("MATCHED ROLES")
    lines.append("-" * 40)
    for job in jobs:
        lines += [
            f"\n[{job.match_score:.0f}/100] {job.title} @ {job.company}",
            f"  {job.location}",
            f"  {job.match_reason or ''}",
            f"  Apply: {job.apply_url or 'n/a'}",
        ]
    lines.append("\nPowered by your job scraper. Adjust settings in config/settings.yaml")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Fetch jobs ready to email
# ---------------------------------------------------------------------------

def get_qualified_jobs(min_score: float = 60) -> list:
    """Return qualified, un-emailed jobs sorted by score descending."""
    session: Session = get_session()
    try:
        jobs = (
            session.query(Job)
            .filter(Job.match_score >= min_score, Job.emailed == False)  # noqa: E712
            .order_by(Job.match_score.desc())
            .all()
        )
        # Eagerly load all attributes before session closes
        result = []
        for j in jobs:
            session.refresh(j)
            result.append(j)
        return result
    finally:
        session.expunge_all()  # detach cleanly — attributes already loaded
        session.close()


def mark_as_emailed(job_ids: list) -> None:
    """Set emailed=True for the given job IDs."""
    if not job_ids:
        return
    session: Session = get_session()
    try:
        session.query(Job).filter(Job.id.in_(job_ids)).update(
            {"emailed": True}, synchronize_session=False
        )
        session.commit()
    except Exception as exc:
        session.rollback()
        log.error(f"Failed to mark jobs as emailed: {exc}", exc_info=True)
    finally:
        session.close()


# ---------------------------------------------------------------------------
# SMTP sender (Gmail)
# ---------------------------------------------------------------------------

def _send_smtp(subject: str, html_body: str, plain_body: str, cfg: dict) -> None:
    smtp_host = cfg["email"]["smtp_host"]
    smtp_port = cfg["email"]["smtp_port"]
    sender = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "").strip()
    recipient = os.getenv("EMAIL_RECIPIENT", "").strip()

    if not all([sender, password, recipient]):
        raise ValueError("SMTP_USER, SMTP_PASSWORD, and EMAIL_RECIPIENT must be set in .env")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient
    msg.attach(MIMEText(plain_body, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    log.info(f"Sending email via SMTP ({smtp_host}:{smtp_port}) → {recipient}")
    with smtplib.SMTP(smtp_host, smtp_port) as server:
        server.ehlo()
        server.starttls()
        server.login(sender, password)
        server.sendmail(sender, recipient, msg.as_string())
    log.info("Email sent successfully.")


# ---------------------------------------------------------------------------
# SendGrid sender
# ---------------------------------------------------------------------------

def _send_sendgrid(subject: str, html_body: str, plain_body: str) -> None:
    try:
        import sendgrid
        from sendgrid.helpers.mail import Content, Email, Mail, To
    except ImportError:
        raise ImportError("sendgrid package not installed. Run: pip install sendgrid")

    api_key = os.getenv("SENDGRID_API_KEY", "").strip()
    sender = os.getenv("SMTP_USER", "").strip()
    recipient = os.getenv("EMAIL_RECIPIENT", "").strip()

    if not all([api_key, sender, recipient]):
        raise ValueError("SENDGRID_API_KEY, SMTP_USER, and EMAIL_RECIPIENT must be set in .env")

    sg = sendgrid.SendGridAPIClient(api_key=api_key)
    mail = Mail(
        from_email=Email(sender),
        to_emails=To(recipient),
        subject=subject,
        html_content=Content("text/html", html_body),
    )
    mail.plain_text_content = Content("text/plain", plain_body)
    response = sg.client.mail.send.post(request_body=mail.get())
    log.info(f"SendGrid response: {response.status_code}")


# ---------------------------------------------------------------------------
# Public send function
# ---------------------------------------------------------------------------

def send_digest(
    cfg: dict,
    dry_run: bool = False,
    test_mode: bool = False,
    insights: str = "",
) -> dict:
    """
    Build and send the weekly digest email.

    dry_run=True  → prints email to console, does not send
    test_mode=True → sends with dummy data (ignores DB)
    insights      → CV improvement bullet points from generate_cv_insights()

    Returns {"sent": bool, "job_count": int}
    """
    min_score = cfg["candidate"].get("min_match_score", 60)
    subject_prefix = cfg["email"].get("subject_prefix", "[Job Match]")
    provider = cfg["email"].get("provider", "gmail")

    if test_mode:
        jobs = _dummy_jobs()
    else:
        jobs = get_qualified_jobs(min_score=min_score)

    if not jobs and not test_mode:
        log.info("No qualified jobs to email this week. Skipping.")
        return {"sent": False, "job_count": 0}

    # Pull total scraped count for the stats bar
    try:
        s = get_session()
        total_scraped = s.query(Job).count()
        s.close()
    except Exception:
        total_scraped = len(jobs)

    stats = {"scraped": total_scraped, "matched": len(jobs)}
    today = date.today().strftime("%d %b %Y")
    subject = f"{subject_prefix} {len(jobs)} role{'s' if len(jobs) != 1 else ''} matched — {today}"

    html_body = build_html_email(jobs, stats, insights=insights)
    plain_body = build_plain_text(jobs, stats, insights=insights)

    if dry_run:
        print("\n" + "=" * 60)
        print(f"DRY RUN — would send: {subject}")
        print("=" * 60)
        print(plain_body)
        print("=" * 60 + "\n")
        return {"sent": False, "job_count": len(jobs)}

    try:
        if provider == "sendgrid":
            _send_sendgrid(subject, html_body, plain_body)
        else:
            _send_smtp(subject, html_body, plain_body, cfg)

        if not test_mode:
            mark_as_emailed([j.id for j in jobs])

        return {"sent": True, "job_count": len(jobs)}

    except Exception as exc:
        log.error(f"Failed to send email: {exc}", exc_info=True)
        return {"sent": False, "job_count": 0}


# ---------------------------------------------------------------------------
# Dummy data for --test-email
# ---------------------------------------------------------------------------

def _dummy_jobs() -> list:
    """Return fake Job objects for the test email."""
    jobs = []
    for title, company, location, score, reason in [
        (
            "PLM Director – Manufacturing",
            "Siemens Digital Industries",
            "Singapore",
            88,
            "Strong alignment with PLM leadership scope and Teamcenter expertise. MedTech vertical matches regulated-industry background.",
        ),
        (
            "Digital Transformation Lead",
            "Accenture",
            "Singapore (Hybrid)",
            75,
            "Consulting delivery and Industry 4.0 focus match well. Seniority level aligns with 12+ years experience.",
        ),
        (
            "Senior PLM Consultant",
            "PTC Inc.",
            "Remote / APAC",
            62,
            "PLM platform skills are a direct match. Role is senior but lacks leadership scope.",
        ),
    ]:
        j = Job()
        j.id = 0
        j.title = title
        j.company = company
        j.location = location
        j.work_type = "hybrid"
        j.seniority = "Director"
        j.match_score = score
        j.match_reason = reason
        j.red_flags = "none"
        j.apply_url = "https://example.com/apply"
        jobs.append(j)
    return jobs
