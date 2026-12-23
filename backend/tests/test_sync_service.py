from datetime import date

import pytest
from sqlalchemy import func, select, text

from backend.app.database import (
    Problem,
    ProblemTopic,
    Submission,
    SyncState,
    Topic,
    create_database_engine,
    create_schema,
    create_session_factory,
)
from backend.app.leetcode_client import LeetCodeAPIError
from backend.app.sync_service import (
    PROFILE_QUERY,
    PROBLEM_LIST_QUERY,
    SUBMISSION_LIST_QUERY,
    SyncService,
    submission_day,
)


class FakeLeetCodeClient:
    def __init__(
        self,
        questions: list[dict[str, object]],
        submissions: list[dict[str, object]],
        solved_count: int,
    ) -> None:
        self.questions = questions
        self.submissions = submissions
        self.solved_count = solved_count
        self.catalog_calls = 0
        self.fail_submission_offset: int | None = None
        self.fail_rate_limit = False

    def query(
        self,
        query: str,
        variables: dict[str, object],
        *,
        cookies: dict[str, str] | None = None,
    ) -> dict[str, object]:
        if query == PROBLEM_LIST_QUERY:
            if self.fail_rate_limit:
                self.fail_rate_limit = False
                raise LeetCodeAPIError("rate limited", status_code=429)
            self.catalog_calls += 1
            start = int(variables["skip"])
            limit = int(variables["limit"])
            page = self.questions[start : start + limit]
            return {
                "problemsetQuestionListV2": {
                    "hasMore": start + len(page) < len(self.questions),
                    "questions": page,
                }
            }
        if query == SUBMISSION_LIST_QUERY:
            assert cookies is not None
            offset = int(variables["offset"])
            if self.fail_submission_offset == offset:
                self.fail_submission_offset = None
                raise LeetCodeAPIError("temporary error", status_code=503)
            limit = int(variables["limit"])
            page = self.submissions[offset : offset + limit]
            return {
                "submissionList": {
                    "hasNext": offset + len(page) < len(self.submissions),
                    "submissions": page,
                }
            }
        if query == PROFILE_QUERY:
            return {
                "matchedUser": {
                    "submitStats": {
                        "acSubmissionNum": [
                            {"difficulty": "All", "count": self.solved_count}
                        ]
                    }
                }
            }
        raise AssertionError("Unexpected GraphQL operation")


def question(slug: str, *topics: tuple[str, str]) -> dict[str, object]:
    return {
        "title": slug.replace("-", " ").title(),
        "titleSlug": slug,
        "difficulty": "EASY",
        "paidOnly": False,
        "topicTags": [{"slug": slug, "name": name} for slug, name in topics],
    }


def submission(
    submission_id: str,
    slug: str,
    status: str,
    timestamp: int,
) -> dict[str, object]:
    return {
        "id": submission_id,
        "title": slug.replace("-", " ").title(),
        "titleSlug": slug,
        "statusDisplay": status,
        "lang": "python3",
        "timestamp": str(timestamp),
    }


def make_service(
    client: FakeLeetCodeClient,
    *,
    sleep=lambda _: None,
) -> tuple[SyncService, object]:
    engine = create_database_engine("sqlite:///:memory:")
    create_schema(engine)
    factory = create_session_factory(engine)
    service = SyncService(
        factory,
        client,  # type: ignore[arg-type]
        {"LEETCODE_SESSION": "session", "csrftoken": "csrf"},
        sleep=sleep,
        retry_base_seconds=1,
    )
    return service, engine


def test_first_sync_incremental_sync_and_duplicate_prevention(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("backend.app.sync_service.CATALOG_PAGE_SIZE", 2)
    monkeypatch.setattr("backend.app.sync_service.SUBMISSION_PAGE_SIZE", 2)
    client = FakeLeetCodeClient(
        [
            question("two-sum", ("array", "Array"), ("hash-table", "Hash Table")),
            question("reverse-string", ("string", "String")),
            question("valid-palindrome", ("string", "String")),
        ],
        [
            submission("3", "two-sum", "Accepted", 1735689600),
            submission("2", "two-sum", "Wrong Answer", 1735689601),
            submission("1", "reverse-string", "Accepted", 1735689602),
        ],
        solved_count=2,
    )
    service, engine = make_service(client)
    try:
        first = service.sync("learner")
        assert first.new_submissions == 3
        assert first.total_submissions == 3
        assert first.accepted_problems == first.profile_solved_count == 2
        assert first.solved_count_matches_profile
        assert first.account_start_date == date(2025, 1, 1)
        assert first.account_start_date_source == "oldest_submission"
        assert client.catalog_calls == 2
        assert submission_day(1735761600) == date(2025, 1, 2)

        client.submissions.insert(
            0, submission("4", "two-sum", "Accepted", 1735770000)
        )
        second = service.sync("learner")
        third = service.sync("learner")

        assert second.new_submissions == 1
        assert second.total_submissions == 4
        assert third.new_submissions == 0
        assert third.total_submissions == 4
        assert client.catalog_calls == 2

        with create_session_factory(engine)() as session:
            assert session.scalar(select(func.count()).select_from(Problem)) == 3
            assert session.get(Problem, "two-sum").difficulty == "Easy"
            assert session.scalar(select(func.count()).select_from(Topic)) == 3
            assert session.scalar(
                select(func.count()).select_from(ProblemTopic)
            ) == 4
            assert session.scalar(select(func.count()).select_from(Submission)) == 4
            assert session.get(SyncState, 1).history_complete
    finally:
        engine.dispose()


def test_interrupted_history_resumes_from_committed_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("backend.app.sync_service.SUBMISSION_PAGE_SIZE", 1)
    client = FakeLeetCodeClient(
        [question("two-sum", ("array", "Array"))],
        [
            submission("2", "two-sum", "Accepted", 1735689600),
            submission("1", "two-sum", "Wrong Answer", 1735689601),
        ],
        solved_count=1,
    )
    client.fail_submission_offset = 1
    service, engine = make_service(client)
    try:
        with pytest.raises(LeetCodeAPIError, match="temporary error"):
            service.sync("learner")

        with create_session_factory(engine)() as session:
            state = session.get(SyncState, 1)
            assert state.submission_offset == 1
            assert not state.history_complete
            assert session.scalar(select(func.count()).select_from(Submission)) == 1

        result = service.sync("learner")
        assert result.total_submissions == 2
        with create_session_factory(engine)() as session:
            assert session.scalar(select(func.count()).select_from(Submission)) == 2
            assert session.get(SyncState, 1).history_complete
    finally:
        engine.dispose()


def test_rate_limit_retries_with_exponential_backoff() -> None:
    client = FakeLeetCodeClient(
        [question("two-sum", ("array", "Array"))],
        [submission("1", "two-sum", "Accepted", 1735689600)],
        solved_count=1,
    )
    client.fail_rate_limit = True
    delays: list[float] = []
    service, engine = make_service(client, sleep=delays.append)
    try:
        result = service.sync("learner")
        assert result.total_submissions == 1
        assert delays[0] == 1
    finally:
        engine.dispose()


def test_incremental_sync_stops_at_existing_newest_first_page(monkeypatch) -> None:
    monkeypatch.setattr("backend.app.sync_service.SUBMISSION_PAGE_SIZE", 2)
    client = FakeLeetCodeClient(
        [question("two-sum", ("array", "Array"))],
        [
            submission("existing", "two-sum", "Accepted", 1735689700),
            submission("older", "two-sum", "Accepted", 1735689600),
        ],
        solved_count=1,
    )
    service, engine = make_service(client)
    try:
        with create_session_factory(engine)() as session:
            session.add(
                SyncState(
                    id=1,
                    username="learner",
                    catalog_complete=True,
                    history_complete=True,
                )
            )
            session.add(
                Problem(
                    slug="two-sum",
                    title="Two Sum",
                    difficulty="Easy",
                    is_premium=False,
                )
            )
            session.flush()
            session.add(
                Submission(
                    id="existing",
                    problem_slug="two-sum",
                    submitted_at_utc=1735689700,
                    status="Accepted",
                )
            )
            session.commit()

        result = service.sync("learner")
        assert result.new_submissions == 0
    finally:
        engine.dispose()


def test_incremental_sync_scans_unordered_existing_rows_without_skipping_new() -> None:
    client = FakeLeetCodeClient(
        [question("two-sum", ("array", "Array"))],
        [
            submission("existing", "two-sum", "Accepted", 1735689600),
            submission("new", "two-sum", "Accepted", 1735689700),
        ],
        solved_count=1,
    )
    service, engine = make_service(client)
    try:
        with create_session_factory(engine)() as session:
            session.add(
                SyncState(
                    id=1,
                    username="learner",
                    catalog_complete=True,
                    history_complete=True,
                )
            )
            session.add(
                Problem(
                    slug="two-sum",
                    title="Two Sum",
                    difficulty="Easy",
                    is_premium=False,
                )
            )
            session.flush()
            session.add(
                Submission(
                    id="existing",
                    problem_slug="two-sum",
                    submitted_at_utc=1735689600,
                    status="Accepted",
                )
            )
            session.commit()

        result = service.sync("learner")
        assert result.new_submissions == 1
        with create_session_factory(engine)() as session:
            assert session.scalar(select(func.count()).select_from(Submission)) == 2
            assert session.get(Submission, "new") is not None
    finally:
        engine.dispose()


def test_catalog_refresh_removes_stale_problem_topics() -> None:
    engine = create_database_engine("sqlite:///:memory:")
    create_schema(engine)
    factory = create_session_factory(engine)
    try:
        with factory() as session:
            session.add_all([
                Problem(
                    slug="tagged-problem",
                    title="Tagged",
                    difficulty="Easy",
                    is_premium=False,
                ),
                Topic(slug="array", name="Array"),
                Topic(slug="string", name="String"),
            ])
            session.flush()
            session.add_all([
                ProblemTopic(problem_slug="tagged-problem", topic_slug="array"),
                ProblemTopic(problem_slug="tagged-problem", topic_slug="string"),
            ])
            session.commit()

            SyncService._store_catalog_page(
                session,
                [
                    {
                        "titleSlug": "tagged-problem",
                        "title": "Tagged",
                        "difficulty": "Easy",
                        "paidOnly": False,
                        "acRate": 50,
                        "topicTags": [{"slug": "array", "name": "Array"}],
                    }
                ],
            )
            session.commit()

            topics = set(
                session.scalars(
                    select(ProblemTopic.topic_slug).where(
                        ProblemTopic.problem_slug == "tagged-problem"
                    )
                )
            )
            assert topics == {"array"}
    finally:
        engine.dispose()


def test_sqlite_path_environment_creates_persistent_database(tmp_path, monkeypatch) -> None:
    from backend.app.database import create_database_engine

    database_path = tmp_path / "persistent" / "leetcode.db"
    monkeypatch.setenv("SQLITE_PATH", str(database_path))
    engine = create_database_engine()
    create_schema(engine)
    assert database_path.exists()
    engine.dispose()


def test_schema_migration_adds_sync_status_without_losing_existing_state() -> None:
    engine = create_database_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE problems (slug VARCHAR PRIMARY KEY, title VARCHAR "
                "NOT NULL, difficulty VARCHAR, is_premium BOOLEAN NOT NULL DEFAULT 0)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE sync_state (id INTEGER PRIMARY KEY, username VARCHAR "
                "NOT NULL, timezone_name VARCHAR NOT NULL, catalog_offset INTEGER "
                "NOT NULL DEFAULT 0, catalog_complete BOOLEAN NOT NULL DEFAULT 0, "
                "submission_offset INTEGER NOT NULL DEFAULT 0, history_complete "
                "BOOLEAN NOT NULL DEFAULT 0)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO sync_state (id, username, timezone_name) "
                "VALUES (1, 'learner', 'Asia/Kolkata')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO problems (slug, title, difficulty, is_premium) "
                "VALUES ('legacy-medium', 'Legacy Medium', 'MEDIUM', 0)"
            )
        )

    create_schema(engine)
    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT username, sync_status FROM sync_state WHERE id = 1")
        ).one()
        difficulty = connection.execute(
            text("SELECT difficulty FROM problems WHERE slug = 'legacy-medium'")
        ).scalar_one()
    assert row == ("learner", "not_started")
    assert difficulty == "Medium"
    engine.dispose()
