from fastapi.testclient import TestClient

from backend.app import api
from backend.app.database import (
    PracticeTarget,
    Problem,
    Recommendation,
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
