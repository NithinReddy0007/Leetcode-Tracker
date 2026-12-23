from __future__ import annotations

import json
import math
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

from ortools.sat.python import cp_model
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database import (
    PatternLabel,
    Problem,
    ProblemTextFeatures,
    ProblemTopic,
    PracticeTarget,
    Recommendation,
    SimilarQuestionLink,
    Submission,
    TargetConcept,
    Topic,
)
from backend.app.difficulty import DIFFICULTIES, normalize_difficulty
from backend.app.leetcode_client import LeetCodeAPIError, LeetCodeClient

CONFIG_PATH = Path(__file__).with_name("recommendation_config.json")
FEATURE_BATCH_QUERY_FIELDS = "titleSlug content similarQuestions acRate"
STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to",
    "with", "you", "your",
}


class CandidateShortage(ValueError):
    def __init__(self, shortages: dict[str, dict[str, int]]) -> None:
        self.shortages = shortages
        super().__init__("Not enough eligible unsolved problems for the exact target.")


@dataclass(frozen=True)
class ScoredCandidate:
    slug: str
    title: str
    difficulty: str
    concept_slugs: tuple[str, ...]
    topic_slugs: tuple[str, ...]
    score: float
    score_breakdown: dict[str, float]
    reason_problem_slug: str | None
    similarity: float


@dataclass(frozen=True)
class ChosenCandidate:
    candidate: ScoredCandidate
    concept_slug: str


class _VisibleTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self.hidden_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self.hidden_depth:
            self.hidden_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self.hidden_depth:
            self.parts.append(data)


def statement_terms(content: str | None) -> dict[str, int]:
    parser = _VisibleTextParser()
    parser.feed(content or "")
    words = re.findall(r"[a-z0-9]+", " ".join(parser.parts).lower())
    return dict(Counter(word for word in words if len(word) > 1 and word not in STOP_WORDS))


def cosine_tfidf(
    left: dict[str, int],
    right: dict[str, int],
    document_frequencies: dict[str, int],
    document_count: int,
) -> float:
    if not left or not right or document_count <= 0:
        return 0.0
    idf = {
        term: math.log((document_count + 1) / (frequency + 1)) + 1
        for term, frequency in document_frequencies.items()
    }
    left_weights = {term: count * idf.get(term, 1.0) for term, count in left.items()}
    right_weights = {term: count * idf.get(term, 1.0) for term, count in right.items()}
    common = left_weights.keys() & right_weights.keys()
    dot = sum(left_weights[term] * right_weights[term] for term in common)
    left_norm = math.sqrt(sum(value * value for value in left_weights.values()))
    right_norm = math.sqrt(sum(value * value for value in right_weights.values()))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)


def weighted_score(
    components: dict[str, float],
    weights: dict[str, float],
) -> float:
    return sum(
        weights[name] * min(max(components.get(name, 0.0), 0.0), 1.0)
        for name in weights
    )


def load_recommendation_config() -> dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


class RecommendationService:
    def __init__(
        self,
        session_factory: sessionmaker,
        client: LeetCodeClient,
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.session_factory = session_factory
        self.client = client
        self.sleep = sleep
        self.config = load_recommendation_config()

    def _query(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(5):
            try:
                return self.client.query(query, variables)
            except LeetCodeAPIError as exc:
                if exc.status_code != 429 or attempt == 4:
                    raise
                self.sleep(min(exc.retry_after or 2**attempt, 60))
        raise RuntimeError("Rate-limit retry loop exited unexpectedly")

    def _fetch_missing_features(
        self,
        session: Session,
        slugs: set[str],
    ) -> None:
        cached = set(
            session.scalars(
                select(ProblemTextFeatures.problem_slug).where(
                    ProblemTextFeatures.problem_slug.in_(slugs)
                )
            )
        ) if slugs else set()
        missing = sorted(slugs - cached)
        batch_size = int(self.config["text_batch_size"])

        known_slugs = set(session.scalars(select(Problem.slug)))
        for start in range(0, len(missing), batch_size):
            batch = missing[start : start + batch_size]
            declarations = ", ".join(f"$s{i}: String!" for i in range(len(batch)))
            fields = "\n".join(
                f"q{i}: question(titleSlug: $s{i}) {{ {FEATURE_BATCH_QUERY_FIELDS} }}"
                for i in range(len(batch))
            )
            query = f"query questionFeatures({declarations}) {{ {fields} }}"
            variables = {f"s{i}": slug for i, slug in enumerate(batch)}
            data = self._query(query, variables)
            feature_rows: list[dict[str, Any]] = []
            links: set[tuple[str, str]] = set()
            acceptance_updates: dict[str, float] = {}

            for index, slug in enumerate(batch):
                question = data.get(f"q{index}")
                content = question.get("content") if isinstance(question, dict) else None
                terms = statement_terms(content if isinstance(content, str) else None)
                feature_rows.append(
                    {
                        "problem_slug": slug,
                        "term_counts_json": json.dumps(terms, separators=(",", ":")),
                        "content_available": bool(terms),
                        "fetched_at_utc": int(datetime.now(timezone.utc).timestamp()),
                    }
                )
                if isinstance(question, dict):
                    rate = question.get("acRate")
                    try:
                        normalized_rate = float(rate)
                    except (TypeError, ValueError):
                        normalized_rate = -1
                    if normalized_rate >= 0:
                        if normalized_rate > 1:
                            normalized_rate /= 100
                        acceptance_updates[slug] = min(normalized_rate, 1.0)
                    similar = question.get("similarQuestions")
                    if isinstance(similar, str):
                        try:
                            similar = json.loads(similar)
                        except json.JSONDecodeError:
                            similar = []
                    if isinstance(similar, list):
                        for item in similar:
                            similar_slug = (
                                item.get("titleSlug") if isinstance(item, dict) else None
                            )
                            if (
                                isinstance(similar_slug, str)
                                and similar_slug in known_slugs
                                and similar_slug != slug
                            ):
                                links.add((slug, similar_slug))

            statement = sqlite_insert(ProblemTextFeatures).values(feature_rows)
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[ProblemTextFeatures.problem_slug],
                    set_={
                        "term_counts_json": statement.excluded.term_counts_json,
                        "content_available": statement.excluded.content_available,
                        "fetched_at_utc": statement.excluded.fetched_at_utc,
                    },
                )
            )
            for slug, rate in acceptance_updates.items():
                session.execute(
                    update(Problem)
                    .where(Problem.slug == slug)
                    .values(acceptance_rate=rate)
                )
            session.execute(
                delete(SimilarQuestionLink).where(
                    SimilarQuestionLink.problem_slug.in_(batch)
                )
            )
            if links:
                session.execute(
                    sqlite_insert(SimilarQuestionLink)
                    .values(
                        [
                            {"problem_slug": source, "similar_slug": target}
                            for source, target in links
                        ]
                    )
                    .on_conflict_do_nothing(
                        index_elements=[
                            SimilarQuestionLink.problem_slug,
                            SimilarQuestionLink.similar_slug,
                        ]
                    )
                )
            session.commit()

    def _effective_concepts(
        self,
        session: Session,
        requested: list[str],
        solved_times: dict[str, int],
        tags_by_problem: dict[str, set[str]],
    ) -> list[str]:
        if requested:
            known = set(session.scalars(select(Topic.slug)))
            unknown = sorted(set(requested) - known)
            if unknown:
                raise ValueError(f"Unknown concepts: {', '.join(unknown)}")
            return list(dict.fromkeys(requested))

        now = int(datetime.now(timezone.utc).timestamp())
        recent = [
            slug
            for slug, timestamp in solved_times.items()
            if timestamp >= now - 30 * 86400
        ]
        if not recent:
            recent = sorted(solved_times, key=solved_times.get, reverse=True)[:30]
        concepts = {
            topic
            for slug in recent
            for topic in tags_by_problem.get(slug, set())
        }
        return sorted(concepts)

    def _fetch_profile_data(
        self,
        session: Session,
        concepts: list[str],
        difficulty_counts: dict[str, int],
        include_premium: bool,
        exclude_slugs: set[str],
    ) -> tuple[
        list[ScoredCandidate],
        dict[str, dict[str, int]],
        list[str],
        set[tuple[str, str]],
    ]:
        accepted_rows = session.execute(
            select(Submission.problem_slug, func.min(Submission.submitted_at_utc))
            .where(Submission.status == "Accepted")
            .group_by(Submission.problem_slug)
        ).all()
        solved_times = {slug: timestamp for slug, timestamp in accepted_rows}
        solved_slugs = set(solved_times)
        solved_order = sorted(solved_times, key=solved_times.get, reverse=True)
        problem_rows = list(session.scalars(select(Problem)))
        tags_by_problem: dict[str, set[str]] = defaultdict(set)
        for slug, tag in session.execute(
            select(ProblemTopic.problem_slug, ProblemTopic.topic_slug)
        ):
            tags_by_problem[slug].add(tag)

        concepts = self._effective_concepts(
            session, concepts, solved_times, tags_by_problem
        )
        eligible = [
            problem
            for problem in problem_rows
            if problem.slug not in solved_slugs
            and problem.slug not in exclude_slugs
            and (include_premium or not problem.is_premium)
            and any(tag in concepts for tag in tags_by_problem.get(problem.slug, set()))
        ]
        available: dict[str, dict[str, int]] = {}
        for difficulty in DIFFICULTIES:
            available[difficulty] = {
                "requested": difficulty_counts[difficulty],
                "available": sum(
                    normalize_difficulty(problem.difficulty) == difficulty
                    for problem in eligible
                ),
            }
        shortages = {
            difficulty: counts
            for difficulty, counts in available.items()
            if counts["available"] < counts["requested"]
        }
        if shortages:
            raise CandidateShortage(shortages)
        if sum(difficulty_counts.values()) and not concepts:
            raise CandidateShortage(
                {
                    difficulty: {
                        "requested": count,
                        "available": 0,
                    }
                    for difficulty, count in difficulty_counts.items()
                    if count
                }
            )

        labels_by_problem: dict[str, set[str]] = defaultdict(set)
        for label in session.scalars(select(PatternLabel)):
            labels_by_problem[label.problem_slug].add(label.pattern_slug)

        config = self.config
        half_life = float(config["pattern_half_life_days"])
        now = int(datetime.now(timezone.utc).timestamp())
        pattern_profile: dict[str, float] = defaultdict(float)
        for slug, timestamp in solved_times.items():
            age_days = max(0, (now - timestamp) / 86400)
            recency = 0.5 ** (age_days / half_life)
            for pattern_slug in labels_by_problem.get(slug, set()):
                pattern_profile[pattern_slug] += recency
        max_pattern_weight = max(pattern_profile.values(), default=0.0)
        feedback_by_slug: dict[str, str] = {}
        for slug, feedback in session.execute(
            select(Recommendation.problem_slug, Recommendation.feedback)
            .where(Recommendation.feedback.isnot(None))
            .order_by(Recommendation.id)
        ):
            feedback_by_slug[slug] = feedback

        solved_topics = {
            topic for slug in solved_slugs for topic in tags_by_problem.get(slug, set())
        }
        document_frequency: dict[str, int] = defaultdict(int)
        all_tag_rows = list(session.execute(select(ProblemTopic.topic_slug)))
        total_problems = max(len(problem_rows), 1)
        for row in all_tag_rows:
            document_frequency[row[0]] += 1
        idf = {
            concept: math.log((total_problems + 1) / (count + 1)) + 1
            for concept, count in document_frequency.items()
        }

        difficulty_rates: dict[str, list[float]] = defaultdict(list)
        for problem in problem_rows:
            difficulty = normalize_difficulty(problem.difficulty)
            if (
                problem.slug in solved_slugs
                and problem.acceptance_rate is not None
                and difficulty is not None
            ):
                difficulty_rates[difficulty].append(problem.acceptance_rate)
        median_rates = {
            difficulty: sorted(rates)[len(rates) // 2]
            for difficulty, rates in difficulty_rates.items()
            if rates
        }

        prelim_by_slug: dict[str, float] = {}
        for problem in eligible:
            tags = tags_by_problem.get(problem.slug, set())
            overlap = tags & solved_topics
            topic_weight = sum(idf.get(tag, 1.0) for tag in tags)
            topic_score = (
                sum(idf.get(tag, 1.0) for tag in overlap) / topic_weight
                if topic_weight
                else 0
            )
            pattern_score = (
                min(
                    sum(
                        pattern_profile.get(pattern, 0.0)
                        for pattern in labels_by_problem.get(problem.slug, set())
                    )
                    / max_pattern_weight,
                    1.0,
                )
                if max_pattern_weight
                else 0
            )
            median_rate = median_rates.get(normalize_difficulty(problem.difficulty))
            difficulty_score = (
                min(
                    max(
                        0.5
                        + (median_rate - problem.acceptance_rate) / 2,
                        0.0,
                    ),
                    1.0,
                )
                if median_rate is not None and problem.acceptance_rate is not None
                else 0.5
            )
            weights = config["weights"]
            prelim_by_slug[problem.slug] = weighted_score(
                {
                    "pattern": pattern_score,
                    "topic": topic_score,
                    "difficulty": difficulty_score,
                },
                {
                    key: weights[key]
                    for key in ("pattern", "topic", "difficulty")
                },
            )

        shortlist: set[str] = set()
        for difficulty, requested in difficulty_counts.items():
            if requested <= 0:
                continue
            groups = []
            for concept in concepts:
                group = [
                    problem
                    for problem in eligible
                    if normalize_difficulty(problem.difficulty) == difficulty
                    and concept in tags_by_problem.get(problem.slug, set())
                ]
                group.sort(key=lambda problem: prelim_by_slug[problem.slug], reverse=True)
                groups.append(group)
            pool_limit = max(
                int(config["candidate_pool_per_difficulty"]), requested * 4
            )
            selected_for_difficulty: set[str] = set()
            for rank in range(max((len(group) for group in groups), default=0)):
                for group in groups:
                    if len(selected_for_difficulty) >= pool_limit:
                        break
                    if rank < len(group):
                        selected_for_difficulty.add(group[rank].slug)
            shortlist.update(selected_for_difficulty)

        selected_problems = [p for p in eligible if p.slug in shortlist]
        required_features = set(solved_slugs) | shortlist
        self._fetch_missing_features(session, required_features)
        refreshed_rates = dict(
            session.execute(
                select(Problem.slug, Problem.acceptance_rate).where(
                    Problem.slug.in_([problem.slug for problem in selected_problems])
                )
            ).all()
        ) if selected_problems else {}
        for problem in selected_problems:
            problem.acceptance_rate = refreshed_rates.get(problem.slug)

        feature_rows = {
            row.problem_slug: json.loads(row.term_counts_json)
            for row in session.scalars(
                select(ProblemTextFeatures).where(
                    ProblemTextFeatures.problem_slug.in_(required_features)
                )
            )
        }
        documents = list(feature_rows.values())
        document_count = max(len(documents), 1)
        term_df: dict[str, int] = defaultdict(int)
        for document in documents:
            for term in document:
                term_df[term] += 1

        similar_link_rows = {
            tuple(sorted((source, target)))
            for source, target in session.execute(
                select(
                    SimilarQuestionLink.problem_slug,
                    SimilarQuestionLink.similar_slug,
                ).where(
                    SimilarQuestionLink.problem_slug.in_(shortlist),
                    SimilarQuestionLink.similar_slug.in_(shortlist),
                )
            )
        } if shortlist else set()
        link_sources = {
            source
            for source, target in session.execute(
                select(
                    SimilarQuestionLink.problem_slug,
                    SimilarQuestionLink.similar_slug,
                ).where(SimilarQuestionLink.problem_slug.in_(shortlist))
            )
            if target in solved_slugs
        }
        problem_by_slug = {problem.slug: problem for problem in selected_problems}
        candidates: list[ScoredCandidate] = []
        for slug, problem in problem_by_slug.items():
            tags = tags_by_problem.get(slug, set())
            matched_tags = tags & solved_topics
            topic_denominator = sum(idf.get(tag, 1.0) for tag in tags)
            topic_score = (
                sum(idf.get(tag, 1.0) for tag in matched_tags) / topic_denominator
                if topic_denominator
                else 0
            )
            pattern_slugs = labels_by_problem.get(slug, set())
            pattern_score = (
                min(
                    sum(pattern_profile.get(pattern, 0.0) for pattern in pattern_slugs)
                    / max_pattern_weight,
                    1.0,
                )
                if max_pattern_weight
                else 0
            )
            median_rate = median_rates.get(normalize_difficulty(problem.difficulty))
            difficulty_score = (
                min(
                    max(0.5 + (median_rate - problem.acceptance_rate) / 2, 0.0),
                    1.0,
                )
                if median_rate is not None and problem.acceptance_rate is not None
                else 0.5
            )
            candidate_terms = feature_rows.get(slug, {})
            similarities = [
                (
                    cosine_tfidf(
                        candidate_terms,
                        feature_rows.get(solved_slug, {}),
                        term_df,
                        document_count,
                    ),
                    solved_slug,
                )
                for solved_slug in solved_slugs
            ]
            similarities.sort(reverse=True)
            closest = similarities[:3]
            text_score = (
                sum(score for score, _ in closest) / len(closest) if closest else 0.0
            )
            reason_slug = next(
                (solved_slug for score, solved_slug in similarities if score > 0),
                None,
            )
            similar_score = 1.0 if slug in link_sources else 0.0
            if reason_slug is None:
                related_solved = [
                    solved_slug
                    for solved_slug in solved_order
                    if tags_by_problem.get(solved_slug, set()) & tags
                ]
                reason_slug = related_solved[0] if related_solved else None

            breakdown = {
                "pattern": pattern_score,
                "topic": topic_score,
                "text": text_score,
                "similar": similar_score,
                "difficulty": difficulty_score,
            }
            feedback_adjustment = float(
                config.get("feedback_adjustments", {}).get(
                    feedback_by_slug.get(slug), 0.0
                )
            )
            breakdown["feedback_adjustment"] = feedback_adjustment
            candidates.append(
                ScoredCandidate(
                    slug=slug,
                    title=problem.title,
                    difficulty=normalize_difficulty(problem.difficulty) or "Unknown",
                    concept_slugs=tuple(
                        sorted(tags & set(concepts))
                    ),
                    topic_slugs=tuple(sorted(tags)),
                    score=min(
                        max(weighted_score(breakdown, config["weights"]) + feedback_adjustment, 0.0),
                        1.0,
                    ),
                    score_breakdown=breakdown,
                    reason_problem_slug=reason_slug,
                    similarity=text_score,
                )
            )

        return candidates, available, concepts, similar_link_rows

    @staticmethod
    def _select(
        candidates: list[ScoredCandidate],
        difficulty_counts: dict[str, int],
        concepts: list[str],
        time_limit: float,
        similar_pairs: set[tuple[str, str]],
    ) -> list[ChosenCandidate]:
        model = cp_model.CpModel()
        variables: dict[tuple[int, str], Any] = {}
        selected_variables: list[Any] = []
        for index, candidate in enumerate(candidates):
            candidate_vars = []
            for concept in candidate.concept_slugs:
                variable = model.NewBoolVar(f"pick_{index}_{concept}")
                variables[(index, concept)] = variable
                candidate_vars.append(variable)
            if candidate_vars:
                model.Add(sum(candidate_vars) <= 1)
                selected = model.NewBoolVar(f"selected_{index}")
                model.Add(selected == sum(candidate_vars))
                selected_variables.append(selected)

        for difficulty, required in difficulty_counts.items():
            model.Add(
                sum(
                    variable
                    for (index, _), variable in variables.items()
                    if candidates[index].difficulty == difficulty
                )
                == required
            )

        loads = []
        total_required = sum(difficulty_counts.values())
        for concept in concepts:
            load = model.NewIntVar(0, total_required, f"load_{concept}")
            model.Add(
                load
                == sum(
                    variable
                    for (index, assigned_concept), variable in variables.items()
                    if assigned_concept == concept
                )
            )
            loads.append(load)

        if loads:
            maximum = model.NewIntVar(0, total_required, "max_concept_load")
            minimum = model.NewIntVar(0, total_required, "min_concept_load")
            for load in loads:
                model.Add(maximum >= load)
                model.Add(minimum <= load)
            spread = maximum - minimum
        else:
            spread = 0

        difficulty_spreads = []
        for difficulty in DIFFICULTIES:
            difficulty_loads = []
            for concept in concepts:
                load = model.NewIntVar(
                    0, difficulty_counts[difficulty], f"load_{difficulty}_{concept}"
                )
                model.Add(
                    load
                    == sum(
                        variable
                        for (index, assigned_concept), variable in variables.items()
                        if assigned_concept == concept
                        and candidates[index].difficulty == difficulty
                    )
                )
                difficulty_loads.append(load)
            if difficulty_loads:
                maximum = model.NewIntVar(
                    0, difficulty_counts[difficulty], f"max_{difficulty}"
                )
                minimum = model.NewIntVar(
                    0, difficulty_counts[difficulty], f"min_{difficulty}"
                )
                for load in difficulty_loads:
                    model.Add(maximum >= load)
                    model.Add(minimum <= load)
                difficulty_spreads.append(maximum - minimum)

        score_terms = [
            int(round(candidate.score * 10000)) * variable
            for (index, _), variable in variables.items()
            for candidate in [candidates[index]]
        ]
        score_total = sum(score_terms)
        max_pairs = total_required * max(total_required - 1, 0) // 2
        score_weight = max_pairs + 1
        lower_priority_bound = total_required * 10000 * score_weight + max_pairs
        difficulty_balance_weight = lower_priority_bound + 1
        total_balance_weight = (
            len(DIFFICULTIES) * total_required * difficulty_balance_weight
            + lower_priority_bound
            + 1
        )

        selected_by_index: dict[int, Any] = {}
        for index, candidate in enumerate(candidates):
            assigned = [
                variables[(index, concept)]
                for concept in candidate.concept_slugs
                if (index, concept) in variables
            ]
            if assigned:
                selected_by_index[index] = model.NewBoolVar(f"any_{index}")
                model.Add(selected_by_index[index] == sum(assigned))

        near_pairs = []
        for left in range(len(candidates)):
            if left not in selected_by_index:
                continue
            for right in range(left + 1, len(candidates)):
                if right not in selected_by_index:
                    continue
                left_candidate = candidates[left]
                right_candidate = candidates[right]
                same_difficulty = left_candidate.difficulty == right_candidate.difficulty
                left_topics = set(left_candidate.topic_slugs)
                right_topics = set(right_candidate.topic_slugs)
                union = left_topics | right_topics
                topic_similarity = (
                    len(left_topics & right_topics) / len(union) if union else 0
                )
                linked = tuple(
                    sorted((left_candidate.slug, right_candidate.slug))
                ) in similar_pairs
                if (
                    not same_difficulty
                    or not linked and topic_similarity < 0.85
                ):
                    continue
                pair = model.NewBoolVar(f"near_{left}_{right}")
                model.Add(pair <= selected_by_index[left])
                model.Add(pair <= selected_by_index[right])
                model.Add(
                    pair
                    >= selected_by_index[left] + selected_by_index[right] - 1
                )
                near_pairs.append(pair)

        model.Minimize(
            spread * total_balance_weight
            + sum(difficulty_spreads) * difficulty_balance_weight
            - score_total * score_weight
            + sum(near_pairs)
        )
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = time_limit
        solver.parameters.num_search_workers = 8
        status = solver.Solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            counts = {
                difficulty: {
                    "requested": count,
                    "available": sum(
                        candidate.difficulty == difficulty for candidate in candidates
                    ),
                }
                for difficulty, count in difficulty_counts.items()
                if count
            }
            raise CandidateShortage(counts)

        choices = [
            ChosenCandidate(candidates[index], concept)
            for (index, concept), variable in variables.items()
            if solver.Value(variable)
        ]
        return choices

    def generate_for_target(
        self,
        target_id: int,
        *,
        selected_concepts: list[str],
        difficulty_counts: dict[str, int],
        include_premium: bool = False,
        exclude_slugs: set[str] | None = None,
    ) -> list[ChosenCandidate]:
        with self.session_factory() as session:
            candidates, _, concepts, similar_pairs = self._fetch_profile_data(
                session,
                selected_concepts,
                difficulty_counts,
                include_premium,
                exclude_slugs or set(),
            )
            choices = self._select(
                candidates,
                difficulty_counts,
                concepts,
                float(self.config["cp_sat_time_limit_seconds"]),
                similar_pairs,
            )
            session.execute(
                delete(Recommendation).where(Recommendation.target_id == target_id)
            )
            session.add_all(
                [
                    Recommendation(
                        target_id=target_id,
                        problem_slug=choice.candidate.slug,
                        concept_slug=choice.concept_slug,
                        score=choice.candidate.score,
                        score_breakdown_json=json.dumps(
                            choice.candidate.score_breakdown
                        ),
                        reason_problem_slug=choice.candidate.reason_problem_slug,
                        status="active",
                    )
                    for choice in choices
                ]
            )
            existing_concepts = set(
                session.scalars(
                    select(TargetConcept.topic_slug).where(
                        TargetConcept.target_id == target_id
                    )
                )
            )
            for concept in concepts:
                if concept not in existing_concepts:
                    session.add(TargetConcept(target_id=target_id, topic_slug=concept))
            session.commit()
            return choices

    def replace_recommendation(
        self, target_id: int, recommendation_id: int
    ) -> ChosenCandidate:
        with self.session_factory() as session:
            target = session.get(PracticeTarget, target_id)
            recommendation = session.get(Recommendation, recommendation_id)
            if (
                target is None
                or recommendation is None
                or recommendation.target_id != target_id
            ):
                raise ValueError("Target recommendation was not found")
            problem = session.get(Problem, recommendation.problem_slug)
            problem_difficulty = (
                normalize_difficulty(problem.difficulty) if problem is not None else None
            )
            if problem is None or problem_difficulty is None:
                raise ValueError("Recommendation has an unsupported difficulty")
            excluded = set(
                session.scalars(
                    select(Recommendation.problem_slug).where(
                        Recommendation.target_id == target_id
                    )
                )
            )
            difficulty_counts = {
                difficulty: int(difficulty == problem_difficulty)
                for difficulty in DIFFICULTIES
            }
            candidates, _, concepts, similar_pairs = self._fetch_profile_data(
                session,
                [recommendation.concept_slug],
                difficulty_counts,
                target.include_premium,
                excluded,
            )
            choices = self._select(
                candidates,
                difficulty_counts,
                concepts,
                float(self.config["cp_sat_time_limit_seconds"]),
                similar_pairs,
            )
            choice = choices[0]
            recommendation.status = "replaced"
            session.add(
                Recommendation(
                    target_id=target_id,
                    problem_slug=choice.candidate.slug,
                    concept_slug=choice.concept_slug,
                    score=choice.candidate.score,
                    score_breakdown_json=json.dumps(
                        choice.candidate.score_breakdown
                    ),
                    reason_problem_slug=choice.candidate.reason_problem_slug,
                    status="active",
                )
            )
            session.commit()
            return choice

    def preview(
        self,
        *,
        selected_concepts: list[str],
        difficulty_counts: dict[str, int],
        include_premium: bool = False,
    ) -> dict[str, Any]:
        with self.session_factory() as session:
            accepted_rows = session.execute(
                select(Submission.problem_slug, func.min(Submission.submitted_at_utc))
                .where(Submission.status == "Accepted")
                .group_by(Submission.problem_slug)
            ).all()
            solved_times = {slug: timestamp for slug, timestamp in accepted_rows}
            tags_by_problem: dict[str, set[str]] = defaultdict(set)
            for slug, topic in session.execute(
                select(ProblemTopic.problem_slug, ProblemTopic.topic_slug)
            ):
                tags_by_problem[slug].add(topic)
            concepts = self._effective_concepts(
                session, selected_concepts, solved_times, tags_by_problem
            )
            solved_slugs = set(solved_times)
            problems = list(session.scalars(select(Problem)))
            available = {
                difficulty: {
                    "requested": difficulty_counts[difficulty],
                    "available": sum(
                        normalize_difficulty(problem.difficulty) == difficulty
                        and problem.slug not in solved_slugs
                        and (include_premium or not problem.is_premium)
                        and bool(
                            tags_by_problem.get(problem.slug, set()) & set(concepts)
                        )
                        for problem in problems
                    ),
                }
                for difficulty in DIFFICULTIES
            }
        split = {concept: {difficulty: 0 for difficulty in DIFFICULTIES} for concept in concepts}
        if concepts:
            for difficulty, requested in difficulty_counts.items():
                base, remainder = divmod(requested, len(concepts))
                for index, concept in enumerate(concepts):
                    split[concept][difficulty] = base + (index < remainder)
        return {
            "concepts": concepts,
            "available": available,
            "preview_split": split,
            "shortages": {
                difficulty: max(0, counts["requested"] - counts["available"])
                for difficulty, counts in available.items()
            },
        }
