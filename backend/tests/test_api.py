from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app import api
from backend.app.database import (
    PracticeTarget,
    Problem,
    Recommendation,
    SyncState,
    Topic,
    create_database_engine,
    create_session_factory,
)


def test_json_and_csv_imports_are_idempotent_and_preserve_explicit_completion(
    monkeypatch, tmp_path,
) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'api.db').as_posix()}")
    factory = create_session_factory(engine)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "SessionFactory", factory)

    try:
        with TestClient(api.app) as client:
            profile_response = client.put(
                "/api/profile",
                json={
                    "username": "learner",
                    "account_start_date": None,
                    "timezone_name": "Asia/Kolkata",
                },
            )
            assert profile_response.status_code == 200

            payload = {
                "history_complete": True,
                "problems": [
                    {
                        "slug": "one-problem",
                        "title": "One Problem",
                        "difficulty": "EASY",
                        "is_premium": False,
                        "topicTags": [{"slug": "array", "name": "Array"}],
                    }
                ],
                "submissions": [
                    {
                        "id": "101",
                        "titleSlug": "one-problem",
                        "statusDisplay": "Accepted",
                        "timestamp": 1735689600,
                        "lang": "python3",
                    }
                ],
            }
            first = client.post("/api/import", json=payload)
            assert first.status_code == 200
            assert first.json()["inserted_submissions"] == 1
            assert first.json()["history_complete"] is True

            duplicate = client.post("/api/import", json=payload)
            assert duplicate.status_code == 200
            assert duplicate.json()["inserted_submissions"] == 0

            stats = client.get("/api/statistics").json()
            assert stats["total_solved"] == 1
            assert stats["difficulty"]["Easy"] == 1
            history = client.get("/api/history-strip").json()
            solved_day = next(day for day in history["days"] if day["date"] == "2025-01-01")
            assert solved_day["counts"]["Easy"] == 1
            timeline = client.get("/api/timeline?year=2025").json()
            first_day = next(day for day in timeline["days"] if day["date"] == "2025-01-01")
            assert first_day["counts"]["Easy"] == 1

            csv_import = client.post(
                "/api/import",
                params={"history_complete": "false"},
                headers={"Content-Type": "text/csv"},
                content=(
                    "id,titleSlug,statusDisplay,timestamp,lang\n"
                    "102,one-problem,Wrong Answer,1735689700,python3\n"
                ),
            )
            assert csv_import.status_code == 200
            assert csv_import.json()["inserted_submissions"] == 1
            assert csv_import.json()["history_complete"] is True
    finally:
        engine.dispose()


def test_hosted_cors_origin_is_allowed() -> None:
    with TestClient(api.app) as client:
        response = client.get(
            "/api/health",
            headers={"Origin": "https://nithinreddy0007.github.io"},
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == (
            "https://nithinreddy0007.github.io"
        )


def test_create_target_marks_error_when_recommendation_fetch_fails(monkeypatch, tmp_path) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'target-error.db').as_posix()}")
    factory = create_session_factory(engine)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "SessionFactory", factory)

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    class BrokenRecommendationService:
        def __init__(self, *_args):
            pass

        def generate_for_target(self, *_args, **_kwargs):
            raise api.LeetCodeAPIError("temporarily unavailable", status_code=503)

    monkeypatch.setattr(api, "LeetCodeClient", FakeClient)
    monkeypatch.setattr(api, "RecommendationService", BrokenRecommendationService)

    try:
        with TestClient(api.app) as client:
            client.put(
                "/api/profile",
                json={
                    "username": "learner",
                    "account_start_date": None,
                    "timezone_name": "Asia/Kolkata",
                },
            )
            with factory() as session:
                state = session.get(SyncState, 1)
                state.history_complete = True
                session.add(Topic(slug="array", name="Array"))
                session.commit()

            response = client.post(
                "/api/targets",
                json={
                    "easy_count": 1,
                    "medium_count": 0,
                    "hard_count": 0,
                    "concepts": ["array"],
                    "include_premium": False,
                },
            )
            assert response.status_code == 502
            with factory() as session:
                target = session.scalar(
                    select(PracticeTarget).order_by(PracticeTarget.id.desc())
                )
                assert target.status == "error"
    finally:
        engine.dispose()


def test_replace_response_refreshes_recommendation_state(
    monkeypatch, tmp_path
) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'replace.db').as_posix()}")
    factory = create_session_factory(engine)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "SessionFactory", factory)

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    class FakeRecommendationService:
        def __init__(self, session_factory, _client):
            self.session_factory = session_factory

        def replace_recommendation(self, _target_id, recommendation_id):
            with self.session_factory() as session:
                session.get(Recommendation, recommendation_id).status = "replaced"
                session.commit()

    monkeypatch.setattr(api, "LeetCodeClient", FakeClient)
    monkeypatch.setattr(api, "RecommendationService", FakeRecommendationService)

    try:
        with TestClient(api.app) as client:
            with factory() as session:
                session.add_all(
                    [
                        Problem(
                            slug="old-problem",
                            title="Old Problem",
                            difficulty="Easy",
                            is_premium=False,
                        ),
                        Topic(slug="array", name="Array"),
                    ]
                )
                session.flush()
                target = PracticeTarget(
                    created_at_utc=1735689600,
                    easy_count=1,
                    medium_count=0,
                    hard_count=0,
                    include_premium=False,
                    status="active",
                )
                session.add(target)
                session.flush()
                recommendation = Recommendation(
                    target_id=target.id,
                    problem_slug="old-problem",
                    concept_slug="array",
                    score=0.5,
                    score_breakdown_json="{}",
                    status="active",
                )
                session.add(recommendation)
                session.commit()
                target_id = target.id
                recommendation_id = recommendation.id

            response = client.post(
                f"/api/targets/{target_id}/recommendations/{recommendation_id}/replace"
            )
            assert response.status_code == 200
            assert response.json()["recommendations"][0]["status"] == "replaced"
    finally:
        engine.dispose()


def test_unexpected_sync_exception_sets_error(monkeypatch, tmp_path) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'sync-error.db').as_posix()}")
    factory = create_session_factory(engine)
    monkeypatch.setattr(api, "SessionFactory", factory)
    monkeypatch.setattr(api, "_read_cookies", lambda: {
        "LEETCODE_SESSION": "session",
        "csrftoken": "csrf",
    })
    from backend.app.database import create_schema
    create_schema(engine)

    class BrokenSyncService:
        def __init__(self, *_args):
            pass

        def sync(self, *_args, **_kwargs):
            raise RuntimeError("unexpected sync failure")

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    monkeypatch.setattr(api, "SyncService", BrokenSyncService)
    monkeypatch.setattr(api, "LeetCodeClient", FakeClient)

    with factory() as session:
        session.add(SyncState(id=1, username="learner", sync_status="queued"))
        session.commit()

    api._run_sync("learner", None, "Asia/Kolkata")
    with factory() as session:
        assert session.get(SyncState, 1).sync_status == "error"
    engine.dispose()


def test_start_sync_rejects_concurrent_request(monkeypatch, tmp_path) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'sync-lock.db').as_posix()}")
    factory = create_session_factory(engine)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "SessionFactory", factory)
    monkeypatch.setattr(api, "_read_cookies", lambda: {
        "LEETCODE_SESSION": "session",
        "csrftoken": "csrf",
    })
    monkeypatch.setattr(api, "_run_sync", lambda *_args: None)

    try:
        with TestClient(api.app) as client:
            first = client.post("/api/sync", json={"username": "learner"})
            second = client.post("/api/sync", json={"username": "learner"})
            assert first.status_code == 202
            assert second.status_code == 409
    finally:
        engine.dispose()


def test_startup_marks_interrupted_sync_as_error(monkeypatch, tmp_path) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'sync-restart.db').as_posix()}")
    factory = create_session_factory(engine)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "SessionFactory", factory)
    from backend.app.database import create_schema
    create_schema(engine)
    with factory() as session:
        session.add(SyncState(id=1, username="learner", sync_status="incremental"))
        session.commit()

    api.initialize_database()
    with factory() as session:
        assert session.get(SyncState, 1).sync_status == "error"
    engine.dispose()


def test_import_rejects_duplicate_ids_and_malformed_csv(monkeypatch, tmp_path) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'imports.db').as_posix()}")
    factory = create_session_factory(engine)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "SessionFactory", factory)

    try:
        with TestClient(api.app) as client:
            client.put(
                "/api/profile",
                json={"username": "learner", "account_start_date": None, "timezone_name": "Asia/Kolkata"},
            )
            duplicate = client.post(
                "/api/import",
                json={
                    "submissions": [
                        {"id": "1", "titleSlug": "one", "statusDisplay": "Accepted", "timestamp": 1735689600},
                        {"id": 1, "titleSlug": "two", "statusDisplay": "Accepted", "timestamp": 1735689601},
                    ]
                },
            )
            assert duplicate.status_code == 422
            malformed = client.post(
                "/api/import",
                headers={"Content-Type": "text/csv"},
                content="id,titleSlug,statusDisplay\n1,one,Accepted\n",
            )
            assert malformed.status_code == 422
            assert "timestamp" in malformed.text
    finally:
        engine.dispose()


def test_incomplete_import_does_not_reset_confirmed_history(monkeypatch, tmp_path) -> None:
    engine = create_database_engine(f"sqlite:///{(tmp_path / 'import-complete.db').as_posix()}")
    factory = create_session_factory(engine)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "SessionFactory", factory)
    try:
        with TestClient(api.app) as client:
            client.put(
                "/api/profile",
                json={"username": "learner", "account_start_date": None, "timezone_name": "Asia/Kolkata"},
            )
            complete = client.post(
                "/api/import",
                json={
                    "history_complete": True,
                    "submissions": [
                        {"id": "1", "titleSlug": "one", "statusDisplay": "Accepted", "timestamp": 1735689600}
                    ],
                    "problems": [
                        {"slug": "one", "title": "One", "difficulty": "Easy", "is_premium": False}
                    ],
                },
            )
            assert complete.status_code == 200
            incomplete = client.post(
                "/api/import",
                json={
                    "history_complete": False,
                    "submissions": [
                        {"id": "2", "titleSlug": "two", "statusDisplay": "Wrong Answer", "timestamp": "2025-01-02T00:00:00Z"}
                    ],
                    "problems": [
                        {"slug": "two", "title": "Two", "difficulty": "Easy", "is_premium": False}
                    ],
                },
            )
            assert incomplete.status_code == 200
            status = client.get("/api/sync/status").json()
            assert status["history_complete"] is True
    finally:
        engine.dispose()
