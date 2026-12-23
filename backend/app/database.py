from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import declarative_base, sessionmaker

from backend.app.config import PROJECT_ROOT

DEFAULT_DATABASE_PATH = PROJECT_ROOT / "backend" / "data" / "leetcode.db"

Base = declarative_base()


class Problem(Base):
    __tablename__ = "problems"

    slug = Column(String, primary_key=True)
    title = Column(String, nullable=False)
    difficulty = Column(String)
    is_premium = Column(Boolean, nullable=False, default=False)
    acceptance_rate = Column(Float)


class Topic(Base):
    __tablename__ = "topics"

    slug = Column(String, primary_key=True)
    name = Column(String, nullable=False)


class ProblemTopic(Base):
    __tablename__ = "problem_topics"

    problem_slug = Column(
        ForeignKey("problems.slug", ondelete="CASCADE"), primary_key=True
    )
    topic_slug = Column(
        ForeignKey("topics.slug", ondelete="CASCADE"), primary_key=True
    )


class Submission(Base):
    __tablename__ = "submissions"

    id = Column(String, primary_key=True)
    problem_slug = Column(
        ForeignKey("problems.slug"), nullable=False, index=True
    )
    submitted_at_utc = Column(Integer, nullable=False, index=True)
    status = Column(String, nullable=False, index=True)
    language = Column(String)


class SyncState(Base):
    __tablename__ = "sync_state"

    id = Column(Integer, primary_key=True, default=1)
    username = Column(String, nullable=False)
    timezone_name = Column(
        String, nullable=False, default="Asia/Kolkata"
    )
    catalog_offset = Column(Integer, nullable=False, default=0)
    catalog_complete = Column(
        Boolean, nullable=False, default=False
    )
    submission_offset = Column(Integer, nullable=False, default=0)
    history_complete = Column(
        Boolean, nullable=False, default=False
    )
    sync_status = Column(
        String,
        nullable=False,
        default="not_started",
        server_default=text("'not_started'"),
    )
    account_start_date = Column(Date)
    account_start_date_source = Column(String)
    oldest_submission_at_utc = Column(Integer)
    newest_submission_at_utc = Column(Integer)
    last_sync_at_utc = Column(Integer)
    profile_solved_count = Column(Integer)
    synced_solved_count = Column(Integer)


class PatternLabel(Base):
    __tablename__ = "pattern_labels"

    problem_slug = Column(
        ForeignKey("problems.slug", ondelete="CASCADE"), primary_key=True
    )
    pattern_slug = Column(String, primary_key=True)
    source = Column(String, nullable=False)
    confidence = Column(Float, nullable=False)


class PatternCorrection(Base):
    __tablename__ = "pattern_corrections"

    problem_slug = Column(
        ForeignKey("problems.slug", ondelete="CASCADE"), primary_key=True
    )


class ProblemTextFeatures(Base):
    __tablename__ = "problem_text_features"

    problem_slug = Column(
        ForeignKey("problems.slug", ondelete="CASCADE"), primary_key=True
    )
    term_counts_json = Column(Text, nullable=False)
    content_available = Column(Boolean, nullable=False, default=False)
    fetched_at_utc = Column(Integer, nullable=False)


class SimilarQuestionLink(Base):
    __tablename__ = "similar_question_links"

    problem_slug = Column(
        ForeignKey("problems.slug", ondelete="CASCADE"), primary_key=True
    )
    similar_slug = Column(
        ForeignKey("problems.slug", ondelete="CASCADE"), primary_key=True
    )


class PracticeTarget(Base):
    __tablename__ = "practice_targets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at_utc = Column(Integer, nullable=False)
    easy_count = Column(Integer, nullable=False)
    medium_count = Column(Integer, nullable=False)
    hard_count = Column(Integer, nullable=False)
    include_premium = Column(Boolean, nullable=False, default=False)
    status = Column(String, nullable=False, default="active")


class TargetConcept(Base):
    __tablename__ = "target_concepts"

    target_id = Column(
        ForeignKey("practice_targets.id", ondelete="CASCADE"), primary_key=True
    )
    topic_slug = Column(
        ForeignKey("topics.slug", ondelete="CASCADE"), primary_key=True
    )


class Recommendation(Base):
    __tablename__ = "recommendations"
    __table_args__ = (
        UniqueConstraint("target_id", "problem_slug", name="uq_target_problem"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    target_id = Column(
        ForeignKey("practice_targets.id", ondelete="CASCADE"), nullable=False
    )
    problem_slug = Column(
        ForeignKey("problems.slug", ondelete="CASCADE"), nullable=False
    )
    concept_slug = Column(ForeignKey("topics.slug"), nullable=False)
    score = Column(Float, nullable=False)
    score_breakdown_json = Column(Text, nullable=False)
    reason_problem_slug = Column(ForeignKey("problems.slug"))
    status = Column(String, nullable=False, default="active")
    feedback = Column(String)


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def create_database_engine(url: str | None = None) -> Engine:
    if url is None:
        sqlite_path = os.environ.get("SQLITE_PATH")
        database_path = (
            Path(sqlite_path).expanduser()
            if sqlite_path
            else DEFAULT_DATABASE_PATH
        )
        database_path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{database_path.as_posix()}"
    engine = create_engine(url, connect_args={"check_same_thread": False})
    event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    return engine


def create_schema(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE problems SET difficulty = 'Easy' WHERE lower(difficulty) = 'easy'")
        )
        connection.execute(
            text("UPDATE problems SET difficulty = 'Medium' WHERE lower(difficulty) = 'medium'")
        )
        connection.execute(
            text("UPDATE problems SET difficulty = 'Hard' WHERE lower(difficulty) = 'hard'")
        )
    problem_columns = {
        column["name"] for column in inspect(engine).get_columns("problems")
    }
    if "acceptance_rate" not in problem_columns:
        with engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE problems ADD COLUMN acceptance_rate FLOAT")
            )
    sync_state_columns = {
        column["name"] for column in inspect(engine).get_columns("sync_state")
    }
    if "sync_status" not in sync_state_columns:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE sync_state ADD COLUMN sync_status "
                    "VARCHAR NOT NULL DEFAULT 'not_started'"
                )
            )


def create_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, expire_on_commit=False)
