from __future__ import annotations

import csv
import json
import io
import os
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from backend.app.config import PROJECT_ROOT, load_local_env
from backend.app.difficulty import DIFFICULTIES, normalize_difficulty
from backend.app.database import (
    PatternLabel,
    PracticeTarget,
    Problem,
    ProblemTopic,
    Recommendation,
    Submission,
    SyncState,
    TargetConcept,
    Topic,
    create_database_engine,
    create_schema,
    create_session_factory,
)
from backend.app.leetcode_client import LeetCodeAPIError, LeetCodeClient
from backend.app.pattern_service import (
    correct_patterns,
    load_taxonomy,
    refresh_auto_labels,
)
from backend.app.recommendation_service import (
    CandidateShortage,
    RecommendationService,
)
from backend.app.sync_service import PROFILE_QUERY, SyncService, submission_day

engine = create_database_engine()
SessionFactory = create_session_factory(engine)
_SYNC_LOCK = threading.Lock()
_IN_PROGRESS_SYNC_STATUSES = {"queued", "catalog", "submissions", "incremental"}

app = FastAPI(title="LeetCode Practice Logbook")
cors_origins = {
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "https://nithinreddy0007.github.io",
}
extra_cors_origins = os.environ.get("CORS_ALLOWED_ORIGINS", "")
cors_origins.update(
    origin.strip()
    for origin in extra_cors_origins.split(",")
    if origin.strip()
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type"],
)


class ProfileInput(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    account_start_date: date | None = None
    timezone_name: str = "Asia/Kolkata"


class SyncInput(BaseModel):
    username: str | None = None
    account_start_date: date | None = None
    timezone_name: str | None = None


class TargetInput(BaseModel):
    easy_count: int = Field(ge=0, le=100)
    medium_count: int = Field(ge=0, le=100)
    hard_count: int = Field(ge=0, le=100)
    concepts: list[str] = Field(default_factory=list)
    include_premium: bool = False


class PatternInput(BaseModel):
    pattern_slugs: list[str] = Field(default_factory=list)


class FeedbackInput(BaseModel):
    feedback: str


def get_session():
    with SessionFactory() as session:
        yield session


def _read_cookies() -> dict[str, str] | None:
    values = load_local_env(PROJECT_ROOT / ".env")
    session_cookie = os.environ.get("LEETCODE_SESSION") or values.get(
        "LEETCODE_SESSION", ""
    )
    csrf_cookie = os.environ.get("LEETCODE_CSRF") or values.get("LEETCODE_CSRF", "")
    if not session_cookie or not csrf_cookie:
        return None
    return {"LEETCODE_SESSION": session_cookie, "csrftoken": csrf_cookie}


def _import_timestamp(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("Submission timestamp must be UTC epoch seconds or ISO datetime.")
    if isinstance(value, int):
        timestamp = value
    elif isinstance(value, str) and value.strip().isdigit():
        timestamp = int(value.strip())
    else:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Submission timestamp must be UTC epoch seconds or ISO datetime.")
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Submission timestamp is not a valid ISO datetime.") from exc
        if parsed.tzinfo is None:
            raise ValueError("ISO submission timestamps must include a timezone.")
        timestamp = int(parsed.astimezone(timezone.utc).timestamp())
    if timestamp < 0 or timestamp > 253402300799:
        raise ValueError("Submission timestamp is outside the supported UTC date range.")
    return timestamp


def _import_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.lower() in {"true", "false", "1", "0"}:
        return value.lower() in {"true", "1"}
    raise ValueError("Problem premium status must be true or false.")


def _display_problem(session: Session, slug: str) -> dict[str, Any]:
    problem = session.get(Problem, slug)
    if problem is None:
        return {"slug": slug, "title": slug, "difficulty": "Unknown"}
    labels = list(
        session.execute(
            select(
                PatternLabel.pattern_slug,
                PatternLabel.source,
                PatternLabel.confidence,
            ).where(
                PatternLabel.problem_slug == slug
            )
        )
    )
    return {
        "slug": problem.slug,
        "title": problem.title,
        "difficulty": normalize_difficulty(problem.difficulty) or "Unknown",
        "is_premium": bool(problem.is_premium),
        "patterns": [
            {"slug": pattern_slug, "source": source, "confidence": confidence}
            for pattern_slug, source, confidence in labels
        ],
    }


def _active_target(session: Session, timezone_name: str) -> dict[str, Any] | None:
    target = session.scalars(
        select(PracticeTarget)
        .where(PracticeTarget.status == "active")
        .order_by(PracticeTarget.created_at_utc.desc())
    ).first()
    if target is None:
        return None
    total = target.easy_count + target.medium_count + target.hard_count
    solved = session.scalar(
        select(func.count(func.distinct(Recommendation.problem_slug)))
        .join(Submission, Submission.problem_slug == Recommendation.problem_slug)
        .where(
            Recommendation.target_id == target.id,
            Recommendation.status == "active",
            Submission.status == "Accepted",
        )
    ) or 0
    return {
        "id": target.id,
        "easy_count": target.easy_count,
        "medium_count": target.medium_count,
        "hard_count": target.hard_count,
        "total": total,
        "solved": solved,
        "timezone_name": timezone_name,
    }


def _pattern_summary(session: Session, timezone_name: str) -> list[dict[str, Any]]:
    definitions = load_taxonomy()
    rows = session.execute(
        select(
            PatternLabel.pattern_slug,
            PatternLabel.problem_slug,
            Submission.status,
            Submission.submitted_at_utc,
        )
        .outerjoin(Submission, Submission.problem_slug == PatternLabel.problem_slug)
    ).all()
    summary: dict[str, dict[str, Any]] = {
        pattern["slug"]: {
            "slug": pattern["slug"],
            "name": pattern["name"],
            "solved": set(),
            "failed_attempts": 0,
            "last_practised": None,
        }
        for pattern in definitions
    }
    for pattern_slug, problem_slug, status, timestamp in rows:
        item = summary.get(pattern_slug)
        if item is None:
            continue
        if status == "Accepted":
            item["solved"].add(problem_slug)
        elif status is not None:
            item["failed_attempts"] += 1
        if timestamp is not None:
            local_date = submission_day(timestamp, timezone_name)
            if item["last_practised"] is None or local_date > item["last_practised"]:
                item["last_practised"] = local_date
    results = []
    for item in summary.values():
        results.append(
            {
                "slug": item["slug"],
                "name": item["name"],
                "solve_count": len(item["solved"]),
                "failed_attempts": item["failed_attempts"],
                "last_practised": (
                    item["last_practised"].isoformat()
                    if item["last_practised"]
                    else None
                ),
            }
        )
    return results


@app.on_event("startup")
def initialize_database() -> None:
    create_schema(engine)
    with SessionFactory() as session:
        state = session.get(SyncState, 1)
        if state is not None and state.sync_status in _IN_PROGRESS_SYNC_STATUSES:
            state.sync_status = "error"
            session.commit()
        refresh_auto_labels(session)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/profile")
def get_profile(session: Session = Depends(get_session)) -> dict[str, Any]:
    state = session.get(SyncState, 1)
    if state is None:
        return {
            "configured": False,
            "username": None,
            "cookies_configured": _read_cookies() is not None,
        }
    return {
        "configured": True,
        "username": state.username,
        "cookies_configured": _read_cookies() is not None,
        "account_start_date": (
            state.account_start_date.isoformat() if state.account_start_date else None
        ),
        "account_start_date_source": state.account_start_date_source,
        "timezone_name": state.timezone_name,
        "last_sync_at_utc": state.last_sync_at_utc,
    }


@app.put("/api/profile")
def save_profile(
    payload: ProfileInput,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        ZoneInfo(payload.timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Unknown timezone name.") from exc
    if payload.account_start_date and payload.account_start_date > date.today():
        raise HTTPException(status_code=422, detail="Account start date cannot be in the future.")
    state = session.get(SyncState, 1)
    if state is not None and state.username != payload.username:
        raise HTTPException(
            status_code=409,
            detail="This local database belongs to another username.",
        )
    if state is None:
        state = SyncState(id=1, username=payload.username)
        session.add(state)
    state.timezone_name = payload.timezone_name
    if payload.account_start_date is not None:
        state.account_start_date = payload.account_start_date
        state.account_start_date_source = "user"
    session.commit()
    return get_profile(session)


def _run_sync(username: str, account_date: date | None, timezone_name: str) -> None:
    try:
        cookies = _read_cookies()
        if cookies is None:
            with SessionFactory() as session:
                state = session.get(SyncState, 1)
                if state is not None:
                    state.sync_status = "auth_error"
                    session.commit()
            return
        with LeetCodeClient() as client:
            SyncService(SessionFactory, client, cookies).sync(
                username,
                account_start_date=account_date,
                timezone_name=timezone_name,
            )
        with SessionFactory() as session:
            refresh_auto_labels(session)
    except LeetCodeAPIError as exc:
        with SessionFactory() as session:
            state = session.get(SyncState, 1)
            if state is not None:
                state.sync_status = (
                    "auth_error" if exc.status_code in (401, 403) else "error"
                )
                session.commit()
    except Exception:
        with SessionFactory() as session:
            state = session.get(SyncState, 1)
            if state is not None:
                state.sync_status = "error"
                session.commit()


@app.post("/api/sync", status_code=202)
def start_sync(
    payload: SyncInput,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    state = session.get(SyncState, 1)
    username = payload.username or (state.username if state else None)
    if not username:
        raise HTTPException(status_code=422, detail="Enter your LeetCode username first.")
    cookies = _read_cookies()
    if cookies is None:
        raise HTTPException(
            status_code=503,
            detail="Configure LEETCODE_SESSION and LEETCODE_CSRF in the local .env file.",
        )
    timezone_name = payload.timezone_name or (
        state.timezone_name if state else "Asia/Kolkata"
    )
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Unknown timezone name.") from exc
    if payload.account_start_date and payload.account_start_date > date.today():
        raise HTTPException(status_code=422, detail="Account start date cannot be in the future.")

    with _SYNC_LOCK:
        state = session.get(SyncState, 1)
        if state is not None and state.sync_status in _IN_PROGRESS_SYNC_STATUSES:
            raise HTTPException(status_code=409, detail="A sync is already running.")
        if state is None:
            state = SyncState(id=1, username=username)
            session.add(state)
        state.sync_status = "queued"
        session.commit()
        background_tasks.add_task(
            _run_sync,
            username,
            payload.account_start_date or state.account_start_date,
            timezone_name,
        )
    return {"status": "queued"}


@app.get("/api/sync/status")
def sync_status(session: Session = Depends(get_session)) -> dict[str, Any]:
    state = session.get(SyncState, 1)
    if state is None:
        return {"status": "not_started"}
    errors = {
        "auth_error": "LeetCode rejected the local cookies. Update .env and retry.",
        "error": "Sync stopped with an error. Retry to resume from the saved cursor.",
    }
    return {
        "status": state.sync_status,
        "catalog_offset": state.catalog_offset,
        "catalog_complete": bool(state.catalog_complete),
        "submission_offset": state.submission_offset,
        "history_complete": bool(state.history_complete),
        "error": errors.get(state.sync_status),
        "last_sync_at_utc": state.last_sync_at_utc,
        "profile_solved_count": state.profile_solved_count,
        "synced_solved_count": state.synced_solved_count,
        "solved_count_difference": (
            state.synced_solved_count - state.profile_solved_count
            if state.profile_solved_count is not None
            and state.synced_solved_count is not None
            else None
        ),
    }


@app.post("/api/import")
async def import_history(
    request: Request,
    history_complete: bool = False,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    state = session.get(SyncState, 1)
    if state is None:
        raise HTTPException(status_code=409, detail="Save your profile before importing history.")
    body = await request.body()
    if len(body) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Import file exceeds 10 MB.")
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    try:
        if content_type in {"text/csv", "application/csv"}:
            decoded = body.decode("utf-8-sig")
            reader = csv.DictReader(io.StringIO(decoded))
            if reader.fieldnames is None:
                raise ValueError("CSV header row is missing.")
            required_csv_fields = {"id", "titleSlug", "statusDisplay", "timestamp"}
            missing_fields = sorted(required_csv_fields - set(reader.fieldnames))
            if missing_fields:
                raise ValueError(
                    "CSV missing required columns: " + ", ".join(missing_fields)
                )
            submissions = list(reader)
            problems = []
            confirmed_complete = history_complete
        else:
            payload = json.loads(body.decode("utf-8"))
            if isinstance(payload, list):
                submissions = payload
                problems = []
                confirmed_complete = history_complete
            elif isinstance(payload, dict):
                submissions = payload.get("submissions")
                problems = payload.get("problems", [])
                payload_complete = payload.get("history_complete", False)
                if not isinstance(payload_complete, bool):
                    raise ValueError("JSON history_complete must be true or false.")
                confirmed_complete = history_complete or payload_complete
            else:
                raise ValueError("JSON import must contain submissions.")
    except (UnicodeDecodeError, json.JSONDecodeError, csv.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Could not parse import: {exc}") from exc

    if not isinstance(submissions, list) or not submissions:
        raise HTTPException(status_code=422, detail="Import must contain submissions.")
    if len(submissions) > 50000:
        raise HTTPException(status_code=413, detail="Import exceeds 50,000 submissions.")
    if not isinstance(problems, list):
        raise HTTPException(status_code=422, detail="Problems must be a JSON list.")

    problem_metadata: dict[str, dict[str, Any]] = {}
    for item in problems:
        if not isinstance(item, dict):
            raise HTTPException(status_code=422, detail="Problem metadata must be objects.")
        slug = item.get("titleSlug") or item.get("problem_slug") or item.get("slug")
        if not isinstance(slug, str) or not slug:
            raise HTTPException(status_code=422, detail="Problem metadata needs a slug.")
        if slug in problem_metadata:
            raise HTTPException(status_code=422, detail=f"Duplicate problem metadata for '{slug}'.")
        problem_metadata[slug] = item

    submission_rows: list[dict[str, Any]] = []
    seen_submission_ids: set[str] = set()
    for item in submissions:
        if not isinstance(item, dict):
            raise HTTPException(status_code=422, detail="Submission rows must be objects.")
        if None in item:
            raise HTTPException(status_code=422, detail="Submission row contains extra CSV columns.")
        submission_id = item.get("id") or item.get("submission_id")
        slug = item.get("titleSlug") or item.get("problem_slug") or item.get("slug")
        status = item.get("statusDisplay") or item.get("status")
        if isinstance(submission_id, bool) or not isinstance(submission_id, (str, int)):
            raise HTTPException(status_code=422, detail="Each submission needs a valid ID.")
        submission_id = str(submission_id).strip()
        if not submission_id:
            raise HTTPException(status_code=422, detail="Each submission needs a valid ID.")
        if submission_id in seen_submission_ids:
            raise HTTPException(status_code=422, detail=f"Duplicate submission ID '{submission_id}'.")
        seen_submission_ids.add(submission_id)
        if not isinstance(slug, str) or not slug.strip():
            raise HTTPException(status_code=422, detail="Each submission needs an ID and problem slug.")
        slug = slug.strip()
        if not isinstance(status, str) or not status.strip():
            raise HTTPException(status_code=422, detail="Each submission needs a status.")
        status = status.strip()
        try:
            timestamp = _import_timestamp(
                item.get("timestamp", item.get("submitted_at_utc", item.get("submitted_at")))
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        language = item.get("lang") or item.get("language")
        if language is not None and not isinstance(language, str):
            raise HTTPException(status_code=422, detail="Submission language must be text.")
        submission_rows.append(
            {
                "id": str(submission_id),
                "problem_slug": slug,
                "submitted_at_utc": timestamp,
                "status": status,
                "language": language.strip() if isinstance(language, str) else None,
            }
        )
        if slug not in problem_metadata and item.get("title"):
            problem_metadata[slug] = item

    referenced_slugs = {row["problem_slug"] for row in submission_rows}
    existing_slugs = set(
        session.scalars(
            select(Problem.slug).where(Problem.slug.in_(referenced_slugs))
        )
    )
    for slug in sorted(referenced_slugs - existing_slugs):
        item = problem_metadata.get(slug, {})
        title = item.get("title")
        difficulty = normalize_difficulty(item.get("difficulty"))
        premium_value = item.get("is_premium", item.get("paidOnly"))
        if (
            not isinstance(title, str)
            or not title.strip()
            or difficulty not in DIFFICULTIES
            or premium_value is None
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Problem '{slug}' is not in the local catalog. Include its title, "
                    "difficulty, and premium status in the import."
                ),
            )
        try:
            premium = _import_bool(premium_value)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        session.execute(
            sqlite_insert(Problem)
            .values(
                slug=slug,
                title=title,
                difficulty=difficulty,
                is_premium=premium,
            )
            .on_conflict_do_nothing(index_elements=[Problem.slug])
        )
        tags = item.get("topicTags", item.get("topic_tags", []))
        if isinstance(tags, list):
            for tag in tags:
                if isinstance(tag, dict):
                    tag_slug = tag.get("slug")
                    tag_name = tag.get("name")
                else:
                    tag_slug = tag_name = None
                if isinstance(tag_slug, str) and tag_slug and isinstance(tag_name, str):
                    session.execute(
                        sqlite_insert(Topic)
                        .values(slug=tag_slug, name=tag_name)
                        .on_conflict_do_nothing(index_elements=[Topic.slug])
                    )
                    session.execute(
                        sqlite_insert(ProblemTopic)
                        .values(problem_slug=slug, topic_slug=tag_slug)
                        .on_conflict_do_nothing(
                            index_elements=[
                                ProblemTopic.problem_slug,
                                ProblemTopic.topic_slug,
                            ]
                        )
                    )

    result = session.execute(
        sqlite_insert(Submission)
        .values(submission_rows)
        .on_conflict_do_nothing(index_elements=[Submission.id])
    )
    state.history_complete = bool(state.history_complete or confirmed_complete)
    state.sync_status = "imported"
    state.oldest_submission_at_utc = session.scalar(
        select(func.min(Submission.submitted_at_utc))
    )
    state.newest_submission_at_utc = session.scalar(
        select(func.max(Submission.submitted_at_utc))
    )
    if state.account_start_date is None and state.oldest_submission_at_utc is not None:
        state.account_start_date = submission_day(
            state.oldest_submission_at_utc, state.timezone_name
        )
        state.account_start_date_source = "oldest_submission"
    session.commit()
    with SessionFactory() as label_session:
        refresh_auto_labels(label_session)
    return {
        "inserted_submissions": max(result.rowcount or 0, 0),
        "total_submissions": session.scalar(
            select(func.count()).select_from(Submission)
        )
        or 0,
        "history_complete": state.history_complete,
        "account_start_date": (
            state.account_start_date.isoformat() if state.account_start_date else None
        ),
        "account_start_date_source": state.account_start_date_source,
    }


@app.get("/api/statistics")
def statistics(session: Session = Depends(get_session)) -> dict[str, Any]:
    state = session.get(SyncState, 1)
    timezone_name = state.timezone_name if state else "Asia/Kolkata"
    accepted = session.execute(
        select(
            Submission.problem_slug,
            func.min(Submission.submitted_at_utc),
        )
        .where(Submission.status == "Accepted")
        .group_by(Submission.problem_slug)
    ).all()
    solved_by_difficulty = {difficulty: 0 for difficulty in DIFFICULTIES}
    solve_dates: set[date] = set()
    for slug, timestamp in accepted:
        problem = session.get(Problem, slug)
        difficulty = normalize_difficulty(problem.difficulty) if problem else None
        if difficulty in solved_by_difficulty:
            solved_by_difficulty[difficulty] += 1
        solve_dates.add(submission_day(timestamp, timezone_name))

    total_submissions = session.scalar(
        select(func.count()).select_from(Submission)
    ) or 0
    accepted_submissions = session.scalar(
        select(func.count())
        .select_from(Submission)
        .where(Submission.status == "Accepted")
    ) or 0
    today = datetime.now(ZoneInfo(timezone_name)).date()
    current_streak = 0
    cursor = today if today in solve_dates else today - timedelta(days=1)
    while cursor in solve_dates:
        current_streak += 1
        cursor -= timedelta(days=1)
    longest_streak = 0
    running_streak = 0
    previous_day: date | None = None
    for solve_date in sorted(solve_dates):
        running_streak = (
            running_streak + 1
            if previous_day is not None and solve_date == previous_day + timedelta(days=1)
            else 1
        )
        longest_streak = max(longest_streak, running_streak)
        previous_day = solve_date

    patterns = _pattern_summary(session, timezone_name)
    weak_patterns = sorted(
        patterns,
        key=lambda item: (
            -item["failed_attempts"],
            item["solve_count"],
            item["name"],
        ),
    )[:3]
    stale_patterns = sorted(
        (
            item
            for item in patterns
            if item["last_practised"]
            and (today - date.fromisoformat(item["last_practised"])).days >= 14
        ),
        key=lambda item: item["last_practised"],
    )[:3]
    return {
        "total_solved": len(accepted),
        "difficulty": solved_by_difficulty,
        "total_submissions": total_submissions,
        "acceptance_rate": (
            round(accepted_submissions / total_submissions * 100, 1)
            if total_submissions
            else None
        ),
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "active_target": _active_target(session, timezone_name),
        "weak_patterns": weak_patterns,
        "stale_patterns": stale_patterns,
        "timezone_name": timezone_name,
    }


@app.get("/api/timeline")
def timeline(
    year: int | None = Query(default=None, ge=2000, le=2100),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    state = session.get(SyncState, 1)
    timezone_name = state.timezone_name if state else "Asia/Kolkata"
    selected_year = year or datetime.now(ZoneInfo(timezone_name)).year
    solved = session.execute(
        select(
            Submission.problem_slug,
            func.min(Submission.submitted_at_utc),
        )
        .where(Submission.status == "Accepted")
        .group_by(Submission.problem_slug)
    ).all()
    by_day: dict[str, dict[str, int]] = {}
    for slug, timestamp in solved:
        local_day = submission_day(timestamp, timezone_name)
        if local_day.year != selected_year:
            continue
        problem = session.get(Problem, slug)
        if problem is None:
            continue
        day = by_day.setdefault(
            local_day.isoformat(), {"Easy": 0, "Medium": 0, "Hard": 0}
        )
        difficulty = normalize_difficulty(problem.difficulty)
        if difficulty in day:
            day[difficulty] += 1
    return {
        "year": selected_year,
        "timezone_name": timezone_name,
        "days": [
            {
                "date": day.isoformat(),
                "counts": by_day.get(
                    day.isoformat(), {"Easy": 0, "Medium": 0, "Hard": 0}
                ),
            }
            for day in (
                date(selected_year, 1, 1) + timedelta(days=index)
                for index in range(
                    (date(selected_year + 1, 1, 1) - date(selected_year, 1, 1)).days
                )
            )
        ],
    }


@app.get("/api/history-strip")
def history_strip(session: Session = Depends(get_session)) -> dict[str, Any]:
    state = session.get(SyncState, 1)
    timezone_name = state.timezone_name if state else "Asia/Kolkata"
    local_today = datetime.now(ZoneInfo(timezone_name)).date()
    start_date = state.account_start_date if state else None
    if start_date is None and state and state.oldest_submission_at_utc is not None:
        start_date = submission_day(state.oldest_submission_at_utc, timezone_name)
    start_date = start_date or local_today
    accepted = session.execute(
        select(Submission.problem_slug, func.min(Submission.submitted_at_utc))
        .where(Submission.status == "Accepted")
        .group_by(Submission.problem_slug)
    ).all()
    by_day: dict[date, dict[str, int]] = {}
    for slug, timestamp in accepted:
        solved_day = submission_day(timestamp, timezone_name)
        if not start_date <= solved_day <= local_today:
            continue
        problem = session.get(Problem, slug)
        difficulty = normalize_difficulty(problem.difficulty) if problem else None
        if problem is None or difficulty is None:
            continue
        counts = by_day.setdefault(
            solved_day, {"Easy": 0, "Medium": 0, "Hard": 0}
        )
        counts[difficulty] += 1
    return {
        "start_date": start_date.isoformat(),
        "end_date": local_today.isoformat(),
        "timezone_name": timezone_name,
        "days": [
            {
                "date": (start_date + timedelta(days=index)).isoformat(),
                "counts": by_day.get(
                    start_date + timedelta(days=index),
                    {"Easy": 0, "Medium": 0, "Hard": 0},
                ),
            }
            for index in range((local_today - start_date).days + 1)
        ],
    }


@app.get("/api/timeline/{day}")
def timeline_day(
    day: date,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    state = session.get(SyncState, 1)
    timezone_name = state.timezone_name if state else "Asia/Kolkata"
    local_timezone = ZoneInfo(timezone_name)
    start = datetime.combine(day, datetime.min.time(), local_timezone)
    end = start + timedelta(days=1)
    start_utc = int(start.astimezone(timezone.utc).timestamp())
    end_utc = int(end.astimezone(timezone.utc).timestamp())
    rows = session.scalars(
        select(Submission)
        .where(
            Submission.submitted_at_utc >= start_utc,
            Submission.submitted_at_utc < end_utc,
        )
        .order_by(Submission.submitted_at_utc)
    ).all()
    grouped: dict[str, list[Submission]] = {}
    for row in rows:
        grouped.setdefault(row.problem_slug, []).append(row)
    problems = []
    for slug, attempts in grouped.items():
        item = _display_problem(session, slug)
        first_accepted = session.scalar(
            select(func.min(Submission.submitted_at_utc)).where(
                Submission.problem_slug == slug,
                Submission.status == "Accepted",
            )
        )
        item["attempts"] = [
            {
                "status": attempt.status,
                "language": attempt.language,
                "submitted_at_utc": attempt.submitted_at_utc,
            }
            for attempt in attempts
        ]
        item["attempt_count"] = len(attempts)
        item["first_solved_today"] = first_accepted is not None and (
            start_utc <= first_accepted < end_utc
        )
        problems.append(item)
    return {
        "date": day.isoformat(),
        "timezone_name": timezone_name,
        "problems": problems,
    }


@app.get("/api/concepts")
def concepts(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    accepted_slugs = set(
        session.scalars(
            select(Submission.problem_slug)
            .where(Submission.status == "Accepted")
            .distinct()
        )
    )
    topic_rows = session.execute(
        select(
            Topic.slug,
            Topic.name,
            ProblemTopic.problem_slug,
            Problem.is_premium,
        )
        .join(ProblemTopic, ProblemTopic.topic_slug == Topic.slug)
        .join(Problem, Problem.slug == ProblemTopic.problem_slug)
    ).all()
    grouped: dict[str, dict[str, Any]] = {}
    for topic_slug, name, problem_slug, is_premium in topic_rows:
        row = grouped.setdefault(
            topic_slug,
            {"slug": topic_slug, "name": name, "solved": set(), "available": set()},
        )
        if problem_slug in accepted_slugs:
            row["solved"].add(problem_slug)
        elif not is_premium:
            row["available"].add(problem_slug)

    last_practised: dict[str, int] = {}
    for topic_slug, problem_slug, timestamp in session.execute(
        select(
            ProblemTopic.topic_slug,
            Submission.problem_slug,
            func.max(Submission.submitted_at_utc),
        )
        .join(Submission, Submission.problem_slug == ProblemTopic.problem_slug)
        .where(Submission.status == "Accepted")
        .group_by(ProblemTopic.topic_slug, Submission.problem_slug)
    ):
        last_practised[topic_slug] = max(
            last_practised.get(topic_slug, 0), timestamp
        )

    pattern_names = {
        pattern["slug"]: pattern["name"] for pattern in load_taxonomy()
    }
    patterns_by_concept: dict[str, dict[str, dict[str, Any]]] = {}
    pattern_rows = session.execute(
        select(
            ProblemTopic.topic_slug,
            PatternLabel.pattern_slug,
            Submission.problem_slug,
            func.max(Submission.submitted_at_utc),
        )
        .join(PatternLabel, PatternLabel.problem_slug == ProblemTopic.problem_slug)
        .join(Submission, Submission.problem_slug == ProblemTopic.problem_slug)
        .where(Submission.status == "Accepted")
        .group_by(
            ProblemTopic.topic_slug,
            PatternLabel.pattern_slug,
            Submission.problem_slug,
        )
    ).all()
    for topic_slug, pattern_slug, problem_slug, timestamp in pattern_rows:
        pattern = patterns_by_concept.setdefault(topic_slug, {}).setdefault(
            pattern_slug,
            {
                "slug": pattern_slug,
                "name": pattern_names.get(pattern_slug, pattern_slug),
                "problem_slugs": set(),
                "last_practised_utc": 0,
            },
        )
        pattern["problem_slugs"].add(problem_slug)
        pattern["last_practised_utc"] = max(
            pattern["last_practised_utc"], timestamp
        )

    return [
        {
            "slug": row["slug"],
            "name": row["name"],
            "solved": len(row["solved"]),
            "available": len(row["available"]),
            "last_practised_utc": last_practised.get(row["slug"]),
            "patterns": [
                {
                    "slug": pattern["slug"],
                    "name": pattern["name"],
                    "solve_count": len(pattern["problem_slugs"]),
                    "last_practised_utc": pattern["last_practised_utc"] or None,
                }
                for pattern in sorted(
                    patterns_by_concept.get(row["slug"], {}).values(),
                    key=lambda item: item["name"].lower(),
                )
            ],
        }
        for row in sorted(grouped.values(), key=lambda item: item["name"].lower())
    ]


@app.get("/api/patterns")
def patterns(session: Session = Depends(get_session)) -> dict[str, Any]:
    definitions = load_taxonomy()
    labels = session.execute(
        select(PatternLabel.pattern_slug, PatternLabel.problem_slug, PatternLabel.source)
    ).all()
    grouped: dict[str, set[str]] = {}
    sources: dict[str, set[str]] = {}
    for pattern_slug, problem_slug, source in labels:
        grouped.setdefault(pattern_slug, set()).add(problem_slug)
        sources.setdefault(pattern_slug, set()).add(source)
    labelled_problems = {problem_slug for _, problem_slug, _ in labels}
    accepted_slugs = set(
        session.scalars(
            select(Submission.problem_slug).where(Submission.status == "Accepted")
        )
    )
    total_problems = session.scalar(select(func.count()).select_from(Problem)) or 0
    return {
        "patterns": [
            {
                **definition,
                "solve_count": len(
                    grouped.get(definition["slug"], set()) & accepted_slugs
                ),
                "sources": sorted(sources.get(definition["slug"], set())),
            }
            for definition in definitions
        ],
        "unlabelled_count": max(total_problems - len(labelled_problems), 0),
    }


@app.put("/api/problems/{slug}/patterns")
def update_problem_patterns(
    slug: str,
    payload: PatternInput,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        labels = correct_patterns(session, slug, payload.pattern_slugs)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "problem_slug": slug,
        "patterns": [
            {
                "slug": label.pattern_slug,
                "source": label.source,
                "confidence": label.confidence,
            }
            for label in labels
        ],
    }


def _target_json(session: Session, target: PracticeTarget) -> dict[str, Any]:
    concepts_selected = list(
        session.scalars(
            select(TargetConcept.topic_slug).where(TargetConcept.target_id == target.id)
        )
    )
    recommendations = session.scalars(
        select(Recommendation).where(Recommendation.target_id == target.id)
    ).all()
    recommendation_rows = []
    solved = 0
    for recommendation in recommendations:
        problem = _display_problem(session, recommendation.problem_slug)
        has_solved = (
            session.scalar(
                select(func.count())
                .select_from(Submission)
                .where(
                    Submission.problem_slug == recommendation.problem_slug,
                    Submission.status == "Accepted",
                )
            )
            > 0
        )
        solved += int(has_solved and recommendation.status == "active")
        has_solved = has_solved and recommendation.status == "active"
        reason = (
            _display_problem(session, recommendation.reason_problem_slug)
            if recommendation.reason_problem_slug
            else None
        )
        recommendation_rows.append(
            {
                "id": recommendation.id,
                "concept_slug": recommendation.concept_slug,
                "problem": problem,
                "score": recommendation.score,
                "score_breakdown": json.loads(recommendation.score_breakdown_json),
                "reason_problem": reason,
                "status": recommendation.status,
                "feedback": recommendation.feedback,
                "solved": has_solved,
            }
        )
    total = target.easy_count + target.medium_count + target.hard_count
    return {
        "id": target.id,
        "created_at_utc": target.created_at_utc,
        "easy_count": target.easy_count,
        "medium_count": target.medium_count,
        "hard_count": target.hard_count,
        "include_premium": target.include_premium,
        "status": target.status,
        "concepts": concepts_selected,
        "progress": {"solved": solved, "total": total},
        "completion_rate": round(solved / total * 100, 1) if total else 0,
        "recommendations": recommendation_rows,
    }


@app.get("/api/targets")
def list_targets(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    targets = session.scalars(
        select(PracticeTarget).order_by(PracticeTarget.created_at_utc.desc())
    ).all()
    return [_target_json(session, target) for target in targets]


@app.post("/api/targets", status_code=201)
def create_target(
    payload: TargetInput,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    state = session.get(SyncState, 1)
    if state is None or not state.history_complete:
        raise HTTPException(status_code=409, detail="Sync submission history first.")
    counts = {
        "Easy": payload.easy_count,
        "Medium": payload.medium_count,
        "Hard": payload.hard_count,
    }
    if sum(counts.values()) == 0:
        raise HTTPException(status_code=422, detail="Choose at least one problem.")
    target = PracticeTarget(
        created_at_utc=int(datetime.now(timezone.utc).timestamp()),
        easy_count=payload.easy_count,
        medium_count=payload.medium_count,
        hard_count=payload.hard_count,
        include_premium=payload.include_premium,
    )
    session.add(target)
    session.flush()
    known_topics = set(session.scalars(select(Topic.slug)))
    unknown = sorted(set(payload.concepts) - known_topics)
    if unknown:
        session.rollback()
        raise HTTPException(status_code=422, detail=f"Unknown concepts: {', '.join(unknown)}")
    session.add_all(
        [
            TargetConcept(target_id=target.id, topic_slug=concept)
            for concept in dict.fromkeys(payload.concepts)
        ]
    )
    session.commit()
    try:
        with LeetCodeClient() as client:
            RecommendationService(SessionFactory, client).generate_for_target(
                target.id,
                selected_concepts=payload.concepts,
                difficulty_counts=counts,
                include_premium=payload.include_premium,
            )
    except CandidateShortage as exc:
        target = session.get(PracticeTarget, target.id)
        target.status = "shortage"
        session.commit()
        raise HTTPException(
            status_code=409,
            detail={"message": str(exc), "shortages": exc.shortages},
        ) from exc
    except LeetCodeAPIError as exc:
        target = session.get(PracticeTarget, target.id)
        if target is not None:
            target.status = "error"
            session.commit()
        status_code = 401 if exc.status_code in (401, 403) else 502
        raise HTTPException(
            status_code=status_code,
            detail="Could not fetch recommendation data from LeetCode.",
        ) from exc
    except Exception as exc:
        target = session.get(PracticeTarget, target.id)
        if target is not None:
            target.status = "error"
            session.commit()
        raise HTTPException(
            status_code=500,
            detail="Could not generate recommendations.",
        ) from exc
    target = session.get(PracticeTarget, target.id)
    return _target_json(session, target)


@app.get("/api/recommendations/preview")
def recommendation_preview(
    easy_count: int = Query(default=0, ge=0, le=100),
    medium_count: int = Query(default=0, ge=0, le=100),
    hard_count: int = Query(default=0, ge=0, le=100),
    concepts_selected: list[str] = Query(default=[]),
    include_premium: bool = False,
) -> dict[str, Any]:
    with LeetCodeClient() as client:
        return RecommendationService(SessionFactory, client).preview(
            selected_concepts=concepts_selected,
            difficulty_counts={
                "Easy": easy_count,
                "Medium": medium_count,
                "Hard": hard_count,
            },
            include_premium=include_premium,
        )


@app.post("/api/targets/{target_id}/recommendations/{recommendation_id}/dismiss")
def dismiss_recommendation(
    target_id: int,
    recommendation_id: int,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    recommendation = session.get(Recommendation, recommendation_id)
    if recommendation is None or recommendation.target_id != target_id:
        raise HTTPException(status_code=404, detail="Recommendation not found.")
    recommendation.status = "dismissed"
    session.commit()
    return {"status": "dismissed"}


@app.post("/api/targets/{target_id}/recommendations/{recommendation_id}/feedback")
def recommendation_feedback(
    target_id: int,
    recommendation_id: int,
    payload: FeedbackInput,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    if payload.feedback not in {"too_easy", "too_hard", "not_relevant"}:
        raise HTTPException(status_code=422, detail="Choose a supported feedback value.")
    recommendation = session.get(Recommendation, recommendation_id)
    if recommendation is None or recommendation.target_id != target_id:
        raise HTTPException(status_code=404, detail="Recommendation not found.")
    recommendation.feedback = payload.feedback
    session.commit()
    return {"status": "saved"}


@app.post("/api/targets/{target_id}/recommendations/{recommendation_id}/replace")
def replace_recommendation(
    target_id: int,
    recommendation_id: int,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    recommendation = session.get(Recommendation, recommendation_id)
    if recommendation is None or recommendation.target_id != target_id:
        raise HTTPException(status_code=404, detail="Recommendation not found.")
    try:
        with LeetCodeClient() as client:
            RecommendationService(
                SessionFactory, client
            ).replace_recommendation(target_id, recommendation_id)
    except CandidateShortage as exc:
        raise HTTPException(
            status_code=409,
            detail={"message": str(exc), "shortages": exc.shortages},
        ) from exc
    except LeetCodeAPIError as exc:
        status_code = 401 if exc.status_code in (401, 403) else 502
        raise HTTPException(
            status_code=status_code,
            detail="Could not fetch replacement candidate data from LeetCode.",
        ) from exc
    except ValueError as exc:
        status_code = 404 if str(exc) == "Problem was not found" else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="Could not replace the recommendation.",
        ) from exc
    session.expire_all()
    target = session.get(PracticeTarget, target_id)
    return _target_json(session, target)


frontend_dist = PROJECT_ROOT / "frontend" / "dist"
if frontend_dist.is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=frontend_dist / "assets"),
        name="frontend-assets",
    )

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found.")
        root = frontend_dist.resolve()
        requested = (root / full_path).resolve()
        if requested != root and root not in requested.parents:
            raise HTTPException(status_code=404, detail="File not found.")
        if requested.is_file():
            return FileResponse(requested)
        return FileResponse(root / "index.html")
