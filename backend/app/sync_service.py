from __future__ import annotations

import math
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Callable, Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database import Problem, ProblemTopic, Submission, SyncState, Topic
from backend.app.difficulty import normalize_difficulty
from backend.app.leetcode_client import LeetCodeAPIError, LeetCodeClient

PROFILE_QUERY = """
query userProfile($username: String!) {
  matchedUser(username: $username) {
    submitStats { acSubmissionNum { difficulty count } }
  }
}
"""
PROBLEM_LIST_QUERY = """
query problemsetQuestionListV2($limit: Int!, $skip: Int!) {
  problemsetQuestionListV2(
    categorySlug: ""
    limit: $limit
    skip: $skip
    filters: { filterCombineType: ALL }
  ) {
    hasMore
    questions {
      title titleSlug difficulty paidOnly acRate
      topicTags { name slug }
    }
  }
}
"""
SUBMISSION_LIST_QUERY = """
query submissionList($offset: Int!, $limit: Int!) {
  submissionList(offset: $offset, limit: $limit) {
    hasNext
    submissions { id title titleSlug statusDisplay lang timestamp }
  }
}
"""
CATALOG_PAGE_SIZE = 100
SUBMISSION_PAGE_SIZE = 20
MAX_RATE_LIMIT_RETRIES = 5


def _normalize_acceptance_rate(value: Any) -> float | None:
    if value is None:
        return None
    try:
        rate = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(rate):
        return None
    if rate > 1:
        rate /= 100
    return min(max(rate, 0), 1)


@dataclass(frozen=True)
class SyncSummary:
    new_submissions: int
    total_submissions: int
    accepted_problems: int
    profile_solved_count: int
    account_start_date: date | None
    account_start_date_source: str | None
    oldest_submission_at_utc: int | None
    newest_submission_at_utc: int | None
    timezone_name: str

    @property
    def solved_count_matches_profile(self) -> bool:
        return self.accepted_problems == self.profile_solved_count


def submission_day(submitted_at_utc: int, timezone_name: str = "Asia/Kolkata") -> date:
    local_timezone = ZoneInfo(timezone_name)
    return datetime.fromtimestamp(submitted_at_utc, timezone.utc).astimezone(
        local_timezone
    ).date()


class SyncService:
    def __init__(
        self,
        session_factory: sessionmaker,
        client: LeetCodeClient,
        cookies: dict[str, str],
        *,
        sleep: Callable[[float], None] = time.sleep,
        retry_base_seconds: float = 1.0,
    ) -> None:
        self.session_factory = session_factory
        self.client = client
        self.cookies = cookies
        self.sleep = sleep
        self.retry_base_seconds = retry_base_seconds

    def _query(
        self,
        query: str,
        variables: dict[str, Any],
        *,
        authenticated: bool = False,
    ) -> dict[str, Any]:
        for attempt in range(MAX_RATE_LIMIT_RETRIES):
            try:
                return self.client.query(
                    query,
                    variables,
                    cookies=self.cookies if authenticated else None,
                )
            except LeetCodeAPIError as exc:
                if exc.status_code != 429 or attempt == MAX_RATE_LIMIT_RETRIES - 1:
                    raise
                fallback = self.retry_base_seconds * (2**attempt)
                delay = min(max(exc.retry_after or fallback, 0), 60)
                self.sleep(delay)
        raise RuntimeError("Rate-limit retry loop exited unexpectedly")

    @staticmethod
    def _store_catalog_page(session: Session, questions: list[dict[str, Any]]) -> None:
        problem_rows: dict[str, dict[str, Any]] = {}
        topic_rows: dict[str, dict[str, str]] = {}
        problem_topic_rows: set[tuple[str, str]] = set()
        desired_topics_by_problem: dict[str, set[str]] = {}

        for question in questions:
            slug = question.get("titleSlug")
            title = question.get("title")
            if not isinstance(slug, str) or not slug or not isinstance(title, str):
                raise LeetCodeAPIError("Problem catalog contains an invalid entry")

            problem_rows[slug] = {
                "slug": slug,
                "title": title,
                "difficulty": normalize_difficulty(question.get("difficulty")),
                "is_premium": bool(question.get("paidOnly", False)),
                "acceptance_rate": _normalize_acceptance_rate(
                    question.get("acRate")
                ),
            }
            desired_topics_by_problem.setdefault(slug, set())
            tags = question.get("topicTags", [])
            if not isinstance(tags, list):
                raise LeetCodeAPIError("Problem catalog returned invalid topic tags")
            for tag in tags:
                if not isinstance(tag, dict):
                    continue
                topic_slug = tag.get("slug")
                topic_name = tag.get("name")
                if isinstance(topic_slug, str) and topic_slug and isinstance(
                    topic_name, str
                ):
                    topic_rows[topic_slug] = {
                        "slug": topic_slug,
                        "name": topic_name,
                    }
                    problem_topic_rows.add((slug, topic_slug))
                    desired_topics_by_problem.setdefault(slug, set()).add(topic_slug)

        if problem_rows:
            statement = sqlite_insert(Problem).values(list(problem_rows.values()))
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[Problem.slug],
                    set_={
                        "title": statement.excluded.title,
                        "difficulty": statement.excluded.difficulty,
                        "is_premium": statement.excluded.is_premium,
                        "acceptance_rate": statement.excluded.acceptance_rate,
                    },
                )
            )
        if topic_rows:
            statement = sqlite_insert(Topic).values(list(topic_rows.values()))
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[Topic.slug],
                    set_={"name": statement.excluded.name},
                )
            )
        if problem_topic_rows:
            session.execute(
                sqlite_insert(ProblemTopic)
                .values(
                    [
                        {"problem_slug": problem_slug, "topic_slug": topic_slug}
                        for problem_slug, topic_slug in problem_topic_rows
                    ]
                )
                .on_conflict_do_nothing(
                    index_elements=[ProblemTopic.problem_slug, ProblemTopic.topic_slug]
                )
            )
        for problem_slug, desired_topics in desired_topics_by_problem.items():
            existing_topics = set(
                session.scalars(
                    select(ProblemTopic.topic_slug).where(
                        ProblemTopic.problem_slug == problem_slug
                    )
                )
            )
            stale_topics = existing_topics - desired_topics
            if stale_topics:
                session.execute(
                    delete(ProblemTopic).where(
                        ProblemTopic.problem_slug == problem_slug,
                        ProblemTopic.topic_slug.in_(stale_topics),
                    )
                )

    @staticmethod
    def _store_submissions(session: Session, submissions: list[dict[str, Any]]) -> int:
        rows: dict[str, dict[str, Any]] = {}
        problem_rows: dict[str, dict[str, Any]] = {}
        for item in submissions:
            submission_id = item.get("id")
            slug = item.get("titleSlug")
            title = item.get("title")
            timestamp = item.get("timestamp")
            status = item.get("statusDisplay")
            if (
                submission_id is None
                or not isinstance(slug, str)
                or not slug
                or not isinstance(title, str)
                or not isinstance(status, str)
            ):
                raise LeetCodeAPIError("Submission page contains an invalid entry")
            try:
                timestamp_utc = int(timestamp)
            except (TypeError, ValueError) as exc:
                raise LeetCodeAPIError(
                    "Submission page contains an invalid timestamp"
                ) from exc

            problem_rows[slug] = {
                "slug": slug,
                "title": title,
                "difficulty": None,
                "is_premium": False,
            }
            rows[str(submission_id)] = {
                "id": str(submission_id),
                "problem_slug": slug,
                "submitted_at_utc": timestamp_utc,
                "status": status,
                "language": item.get("lang"),
            }

        if problem_rows:
            existing_slugs = set(
                session.scalars(
                    select(Problem.slug).where(Problem.slug.in_(problem_rows))
                )
            )
            missing = [
                row for slug, row in problem_rows.items() if slug not in existing_slugs
            ]
            if missing:
                session.execute(
                    sqlite_insert(Problem).values(missing).on_conflict_do_nothing(
                        index_elements=[Problem.slug]
                    )
                )

        if not rows:
            return 0
        result = session.execute(
            sqlite_insert(Submission)
            .values(list(rows.values()))
            .on_conflict_do_nothing(index_elements=[Submission.id])
        )
        return max(result.rowcount or 0, 0)

    def _sync_catalog(self, session: Session, state: SyncState) -> None:
        state.sync_status = "catalog"
        session.commit()

        while not state.catalog_complete:
            data = self._query(
                PROBLEM_LIST_QUERY,
                {"limit": CATALOG_PAGE_SIZE, "skip": state.catalog_offset},
            )
            page = data.get("problemsetQuestionListV2")
            questions = page.get("questions") if isinstance(page, dict) else None
            has_more = page.get("hasMore") if isinstance(page, dict) else None
            if not isinstance(questions, list) or not isinstance(has_more, bool):
                raise LeetCodeAPIError("Problem catalog response has an invalid page shape")
            if has_more and not questions:
                raise LeetCodeAPIError("Problem catalog pagination made no progress")

            self._store_catalog_page(session, questions)
            state.catalog_offset += len(questions)
            if not has_more:
                state.catalog_complete = True
                state.sync_status = "submissions"
            session.commit()

    def _sync_full_history(self, session: Session, state: SyncState) -> None:
        state.sync_status = "submissions"
        session.commit()

        while not state.history_complete:
            data = self._query(
                SUBMISSION_LIST_QUERY,
                {"offset": state.submission_offset, "limit": SUBMISSION_PAGE_SIZE},
                authenticated=True,
            )
            page = data.get("submissionList")
            submissions = page.get("submissions") if isinstance(page, dict) else None
            has_next = page.get("hasNext") if isinstance(page, dict) else None
            if not isinstance(submissions, list) or not isinstance(has_next, bool):
                raise LeetCodeAPIError(
                    "Submission history response has an invalid page shape"
                )
            if has_next and not submissions:
                raise LeetCodeAPIError("Submission history pagination made no progress")

            self._store_submissions(session, submissions)
            state.submission_offset += len(submissions)
            if not has_next:
                state.history_complete = True
                state.sync_status = "complete"
            session.commit()
            if has_next:
                self.sleep(0.25)

    def _sync_new_submissions(self, session: Session, state: SyncState) -> int:
        state.sync_status = "incremental"
        session.commit()
        inserted = 0
        offset = 0
        while True:
            data = self._query(
                SUBMISSION_LIST_QUERY,
                {"offset": offset, "limit": SUBMISSION_PAGE_SIZE},
                authenticated=True,
            )
            page = data.get("submissionList")
            submissions = page.get("submissions") if isinstance(page, dict) else None
            has_next = page.get("hasNext") if isinstance(page, dict) else None
            if not isinstance(submissions, list) or not isinstance(has_next, bool):
                raise LeetCodeAPIError(
                    "Submission history response has an invalid page shape"
                )
            if has_next and not submissions:
                raise LeetCodeAPIError(
                    "Incremental submission pagination made no progress"
                )

            timestamps: list[int] = []
            for item in submissions:
                if not isinstance(item, dict):
                    raise LeetCodeAPIError("Submission page contains an invalid entry")
                try:
                    timestamps.append(int(item.get("timestamp")))
                except (TypeError, ValueError):
                    raise LeetCodeAPIError(
                        "Submission page contains an invalid timestamp"
                    )
            newest_first = all(
                left >= right
                for left, right in zip(timestamps, timestamps[1:])
            )

            page_to_store = submissions
            found_boundary = False
            if newest_first:
                ids = [
                    str(item["id"])
                    for item in submissions
                    if isinstance(item, dict) and item.get("id") is not None
                ]
                existing = set(
                    session.scalars(
                        select(Submission.id).where(Submission.id.in_(ids))
                    )
                ) if ids else set()
                page_to_store = []
                for item in submissions:
                    submission_id = item.get("id")
                    if submission_id is not None and str(submission_id) in existing:
                        found_boundary = True
                        break
                    page_to_store.append(item)
                if not page_to_store and existing:
                    break

            inserted += self._store_submissions(session, page_to_store)
            session.commit()
            if found_boundary or not has_next:
                break
            offset += len(submissions)
            self.sleep(0.25)
        state.sync_status = "complete"
        session.commit()
        return inserted

    def sync(
        self,
        username: str,
        *,
        account_start_date: date | None = None,
        timezone_name: str = "Asia/Kolkata",
    ) -> SyncSummary:
        if not username.strip():
            raise ValueError("LeetCode username is required")
        ZoneInfo(timezone_name)

        with self.session_factory() as session:
            state = session.get(SyncState, 1)
            if state is None:
                state = SyncState(id=1, username=username)
                session.add(state)
            elif state.username != username:
                raise ValueError(
                    "Local database belongs to another username; use a separate database."
                )

            state.timezone_name = timezone_name
            if account_start_date is not None:
                state.account_start_date = account_start_date
                state.account_start_date_source = "user"
            session.commit()

            previous_total = session.scalar(select(func.count()).select_from(Submission)) or 0
            if not state.catalog_complete:
                self._sync_catalog(session, state)
            if not state.history_complete:
                self._sync_full_history(session, state)
            else:
                self._sync_new_submissions(session, state)

            profile_data = self._query(PROFILE_QUERY, {"username": username})
            matched_user = profile_data.get("matchedUser")
            accepted_stats = (
                matched_user.get("submitStats", {}).get("acSubmissionNum", [])
                if isinstance(matched_user, dict)
                else []
            )
            profile_count = next(
                (
                    int(item["count"])
                    for item in accepted_stats
                    if isinstance(item, dict) and item.get("difficulty") == "All"
                ),
                None,
            )
            if profile_count is None:
                raise LeetCodeAPIError(
                    "Profile response did not include total accepted problem count"
                )

            accepted_problems = session.scalar(
                select(func.count(func.distinct(Submission.problem_slug))).where(
                    Submission.status == "Accepted"
                )
            ) or 0
            total_submissions = session.scalar(
                select(func.count()).select_from(Submission)
            ) or 0
            oldest = session.scalar(select(func.min(Submission.submitted_at_utc)))
            newest = session.scalar(select(func.max(Submission.submitted_at_utc)))

            if state.account_start_date is None and oldest is not None:
                state.account_start_date = submission_day(oldest, timezone_name)
                state.account_start_date_source = "oldest_submission"
            elif state.account_start_date is None:
                state.account_start_date_source = "unavailable"

            state.oldest_submission_at_utc = oldest
            state.newest_submission_at_utc = newest
            state.last_sync_at_utc = int(datetime.now(timezone.utc).timestamp())
            state.profile_solved_count = profile_count
            state.synced_solved_count = accepted_problems
            state.sync_status = "complete"
            session.commit()

            return SyncSummary(
                new_submissions=total_submissions - previous_total,
                total_submissions=total_submissions,
                accepted_problems=accepted_problems,
                profile_solved_count=profile_count,
                account_start_date=state.account_start_date,
                account_start_date_source=state.account_start_date_source,
                oldest_submission_at_utc=oldest,
                newest_submission_at_utc=newest,
                timezone_name=timezone_name,
            )
