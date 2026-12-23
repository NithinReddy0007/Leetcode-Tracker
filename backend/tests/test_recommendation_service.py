from collections import Counter

import pytest

from backend.app.database import create_database_engine, create_schema, create_session_factory
from backend.app.recommendation_service import (
    CandidateShortage,
    RecommendationService,
    ScoredCandidate,
    cosine_tfidf,
    weighted_score,
)


def candidate(
    slug: str,
    difficulty: str,
    concepts: tuple[str, ...],
    score: float = 0.5,
    topics: tuple[str, ...] | None = None,
) -> ScoredCandidate:
    return ScoredCandidate(
        slug=slug,
        title=slug,
        difficulty=difficulty,
        concept_slugs=concepts,
        topic_slugs=topics if topics is not None else concepts,
        score=score,
        score_breakdown={},
        reason_problem_slug=None,
        similarity=0.0,
    )


def test_weighted_score_clamps_components_and_cosine_is_bounded() -> None:
    assert weighted_score({"pattern": 2, "topic": -1}, {"pattern": 0.5, "topic": 0.5}) == 0.5
    score = cosine_tfidf({"array": 2, "sum": 1}, {"array": 1}, {"array": 1}, 2)
    assert 0 < score <= 1
    assert cosine_tfidf({}, {"array": 1}, {"array": 1}, 2) == 0


def test_selection_preserves_exact_uneven_difficulty_counts() -> None:
    candidates = [
        candidate("easy-a", "Easy", ("array",)),
        candidate("easy-b", "Easy", ("hash-table",)),
        candidate("medium-a", "Medium", ("array",)),
        candidate("hard-a", "Hard", ("hash-table",)),
    ]
    choices = RecommendationService._select(
        candidates,
        {"Easy": 2, "Medium": 1, "Hard": 1},
        ["array", "hash-table"],
        2,
        set(),
    )
    assert Counter(choice.candidate.difficulty for choice in choices) == {
        "Easy": 2,
        "Medium": 1,
        "Hard": 1,
    }


def test_selection_balances_overlapping_concepts_without_duplicate_problems() -> None:
    candidates = [
        candidate("easy-a", "Easy", ("array", "hash-table"), topics=("array", "hash-table")),
        candidate("easy-b", "Easy", ("array", "hash-table"), topics=("array", "hash-table")),
        candidate("medium-a", "Medium", ("array", "hash-table"), topics=("array", "hash-table")),
        candidate("medium-b", "Medium", ("array", "hash-table"), topics=("array", "hash-table")),
    ]
    choices = RecommendationService._select(
        candidates,
        {"Easy": 2, "Medium": 2, "Hard": 0},
        ["array", "hash-table"],
        2,
        set(),
    )
    assert len({choice.candidate.slug for choice in choices}) == 4
    assert Counter(choice.concept_slug for choice in choices) == {
        "array": 2,
        "hash-table": 2,
    }
    for difficulty in ("Easy", "Medium"):
        loads = Counter(
            choice.concept_slug
            for choice in choices
            if choice.candidate.difficulty == difficulty
        )
        assert loads["array"] == loads["hash-table"] == 1


def test_selection_reports_shortage_instead_of_relaxing_counts() -> None:
    with pytest.raises(CandidateShortage) as error:
        RecommendationService._select(
            [candidate("only-problem", "Easy", ("array",))],
            {"Easy": 2, "Medium": 0, "Hard": 0},
            ["array"],
            2,
            set(),
        )
    assert error.value.shortages["Easy"] == {"requested": 2, "available": 1}


def test_empty_history_yields_no_default_concepts() -> None:
    engine = create_database_engine("sqlite:///:memory:")
    create_schema(engine)
    factory = create_session_factory(engine)
    service = RecommendationService(factory, client=object())  # type: ignore[arg-type]
    with factory() as session:
        assert service._effective_concepts(session, [], {}, {}) == []
    engine.dispose()


def test_preview_counts_uppercase_catalog_difficulties() -> None:
    from backend.app.database import Problem, ProblemTopic, Topic

    engine = create_database_engine("sqlite:///:memory:")
    create_schema(engine)
    factory = create_session_factory(engine)
    service = RecommendationService(factory, client=object())  # type: ignore[arg-type]
    with factory() as session:
        session.add(Topic(slug="array", name="Array"))
        session.add(
            Problem(
                slug="medium-array",
                title="Medium Array",
                difficulty="MEDIUM",
                is_premium=False,
            )
        )
        session.flush()
        session.add(ProblemTopic(problem_slug="medium-array", topic_slug="array"))
        session.commit()

        preview = service.preview(
            selected_concepts=["array"],
            difficulty_counts={"Easy": 0, "Medium": 1, "Hard": 0},
        )

    assert preview["available"]["Medium"]["available"] == 1
    assert preview["shortages"]["Medium"] == 0
    engine.dispose()


def test_candidate_pool_caps_each_difficulty_before_cp_sat() -> None:
    from backend.app.database import Problem, ProblemTopic, Topic

    class FakeClient:
        def query(self, _query, variables):
            return {
                f"q{index}": {
                    "content": "<p>Return the array result.</p>",
                    "similarQuestions": "[]",
                    "acRate": 50,
                }
                for index, _ in enumerate(variables.values())
            }

    engine = create_database_engine("sqlite:///:memory:")
    create_schema(engine)
    factory = create_session_factory(engine)
    service = RecommendationService(factory, FakeClient())  # type: ignore[arg-type]
    with factory() as session:
        session.add(Topic(slug="array", name="Array"))
        session.flush()
        problem_rows = []
        for index in range(200):
            slug = f"problem-{index}"
            problem_rows.append(
                Problem(
                    slug=slug,
                    title=f"Problem {index}",
                    difficulty="EASY",
                    is_premium=False,
                )
            )
        session.add_all(problem_rows)
        session.flush()
        session.add_all(
            [
                ProblemTopic(problem_slug=problem.slug, topic_slug="array")
                for problem in problem_rows
            ]
        )
        session.commit()
        candidates, available, _, _ = service._fetch_profile_data(
            session,
            ["array"],
            {"Easy": 1, "Medium": 0, "Hard": 0},
            False,
            set(),
        )
    assert len(candidates) == 120
    assert available["Easy"]["available"] == 200
    assert {candidate.difficulty for candidate in candidates} == {"Easy"}
    engine.dispose()
