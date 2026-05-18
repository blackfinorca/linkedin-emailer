"""
Database layer: SQLAlchemy model for the `jobs` table + session factory.
The SQLite file is created automatically at ./data/jobs.db on first run.
"""

import os
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "data", "jobs.db"
)
DATABASE_URL = f"sqlite:///{DB_PATH}"


class Base(DeclarativeBase):
    pass


class Job(Base):
    """One row per unique job posting (deduplicated on title+company+location)."""

    __tablename__ = "jobs"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Core job fields
    title = Column(String(255), nullable=False)
    company = Column(String(255), nullable=False)
    location = Column(String(255))
    work_type = Column(String(64))          # remote / hybrid / on-site
    posted_date = Column(String(64))        # raw string from API
    description = Column(Text)
    seniority = Column(String(64))
    employment_type = Column(String(64))    # full-time / contract / etc.
    apply_url = Column(String(1024))
    source = Column(String(64))             # linkedin / indeed / glassdoor

    # Housekeeping
    scraped_at = Column(DateTime, default=datetime.utcnow)

    # Matching (populated by Phase 2)
    match_score = Column(Float, nullable=True)
    match_reason = Column(Text, nullable=True)
    red_flags = Column(Text, nullable=True)

    # Email tracking (populated by Phase 3)
    emailed = Column(Boolean, default=False)

    def __repr__(self) -> str:
        return f"<Job id={self.id} title={self.title!r} company={self.company!r} score={self.match_score}>"


# Module-level engine and session factory — initialised lazily via init_db()
_engine = None
SessionLocal: Optional[sessionmaker] = None


def init_db() -> None:
    """Create the DB file and tables if they don't exist yet."""
    global _engine, SessionLocal
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    _engine = create_engine(DATABASE_URL, echo=False, connect_args={"check_same_thread": False})
    Base.metadata.create_all(_engine)
    SessionLocal = sessionmaker(bind=_engine, autocommit=False, autoflush=False)


def get_session() -> Session:
    """Return a new SQLAlchemy session. Caller is responsible for closing it."""
    if SessionLocal is None:
        init_db()
    return SessionLocal()
