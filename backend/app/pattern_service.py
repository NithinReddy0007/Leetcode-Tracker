from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.database import (
    PatternCorrection,
    PatternLabel,
    Problem,
    ProblemTopic,
)

TAXONOMY_PATH = Path(__file__).with_name("pattern_taxonomy.json")


def load_taxonomy() -> list[dict[str, Any]]:
    data = json.loads(TAXONOMY_PATH.read_text(encoding="utf-8"))
    patterns = data.get("patterns")
    if not isinstance(patterns, list):
        raise ValueError("Pattern taxonomy must contain a patterns list")
    return patterns


def refresh_auto_labels(session: Session) -> None:
    taxonomy = load_taxonomy()
    corrections = set(session.scalars(select(PatternCorrection.problem_slug)))
    session.execute(delete(PatternLabel).where(PatternLabel.source != "user"))

    problem_tags: dict[str, set[str]] = {}
    for problem_slug, topic_slug in session.execute(
        select(ProblemTopic.problem_slug, ProblemTopic.topic_slug)
    ):
        problem_tags.setdefault(problem_slug, set()).add(topic_slug)

    for problem in session.scalars(select(Problem)):
        if problem.slug in corrections:
            continue
        topics = problem_tags.get(problem.slug, set())
        for pattern in taxonomy:
            pattern_slug = pattern.get("slug")
            if not isinstance(pattern_slug, str):
                continue
            mapped_tags = set(pattern.get("topic_tags", []))
            slug_rules = pattern.get("slug_contains", [])
            matched_tag = bool(topics & mapped_tags)
            matched_rule = any(
                isinstance(rule, str) and rule in problem.slug for rule in slug_rules
            )
            if matched_tag or matched_rule:
                session.add(
                    PatternLabel(
                        problem_slug=problem.slug,
                        pattern_slug=pattern_slug,
                        source="curated_topic_tag" if matched_tag else "curated_slug_rule",
                        confidence=0.95 if matched_tag else 0.85,
                    )
                )
    session.commit()


def correct_patterns(
    session: Session,
    problem_slug: str,
    pattern_slugs: list[str],
) -> list[PatternLabel]:
    if session.get(Problem, problem_slug) is None:
        raise ValueError("Problem was not found")
    valid_slugs = {pattern.get("slug") for pattern in load_taxonomy()}
    if any(pattern_slug not in valid_slugs for pattern_slug in pattern_slugs):
        raise ValueError("Pattern list contains an unknown taxonomy slug")

    correction = session.get(PatternCorrection, problem_slug)
    if correction is None:
        session.add(PatternCorrection(problem_slug=problem_slug))
    session.execute(
        delete(PatternLabel).where(PatternLabel.problem_slug == problem_slug)
    )
    labels = [
        PatternLabel(
            problem_slug=problem_slug,
            pattern_slug=pattern_slug,
            source="user",
            confidence=1.0,
        )
        for pattern_slug in dict.fromkeys(pattern_slugs)
    ]
    session.add_all(labels)
    session.commit()
    return labels
